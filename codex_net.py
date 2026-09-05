#!/usr/bin/env python3
"""Codex-only proxy launcher and loopback CONNECT exit. Python 3.8+, stdlib only."""
import argparse
import base64
import fnmatch
import getpass
import ipaddress
import json
import os
from pathlib import Path
import secrets
import select
import signal
import socket
import socketserver
import ssl
import struct
import subprocess
import sys
import threading
import time
from urllib.parse import unquote, urlsplit

VERSION = "0.2.0"
DOMAINS = ["openai.com", "*.openai.com", "chatgpt.com", "*.chatgpt.com",
           "oaistatic.com", "*.oaistatic.com", "oaiusercontent.com", "*.oaiusercontent.com"]
PROXY_KEYS = ["HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "WS_PROXY", "WSS_PROXY", "NO_PROXY"]


def read_private(path):
    path = Path(path).expanduser()
    if path.stat().st_mode & 0o077:
        raise ValueError("Private configuration must have mode 600: " + str(path))
    return path.read_text()


def save_config(path, data):
    path = Path(path).expanduser()
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    temp = path.with_name(path.name + "." + secrets.token_hex(6))
    fd = os.open(str(temp), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(data, f, indent=2)
        f.write("\n")
    os.replace(str(temp), str(path))


def recv_exact(sock, length):
    data = b""
    while len(data) < length:
        part = sock.recv(length - len(data))
        if not part:
            raise OSError("Proxy closed connection")
        data += part
    return data


def read_headers(sock):
    data = bytearray()
    while not data.endswith(b"\r\n\r\n"):
        if len(data) >= 16384:
            raise ValueError("Headers too large")
        data.extend(recv_exact(sock, 1))
    return bytes(data).decode("iso-8859-1")


def parse_node(url):
    if not isinstance(url, str) or len(url) > 8192 or any(ord(c) <= 32 or ord(c) == 127 for c in url):
        raise ValueError("Invalid proxy URL")
    p = urlsplit(url)
    if p.scheme not in ("http", "https", "socks4", "socks4a", "socks5", "socks5h") or not p.hostname:
        raise ValueError("Unsupported proxy URL scheme")
    if p.path not in ("", "/") or p.query or p.fragment:
        raise ValueError("Proxy URL cannot contain a path, query or fragment")
    if p.port is not None and not 1 <= p.port <= 65535:
        raise ValueError("Invalid proxy port")
    user, password = unquote(p.username or ""), unquote(p.password or "")
    if any(ord(c) < 32 or ord(c) == 127 for c in user + password) or ":" in user:
        raise ValueError("Invalid proxy credentials")
    if p.scheme.startswith("socks4") and p.password is not None:
        raise ValueError("SOCKS4 supports a user ID, not a password")
    if p.scheme.startswith("socks5") and p.username is not None:
        if not (1 <= len(user.encode()) <= 255 and 1 <= len(password.encode()) <= 255):
            raise ValueError("SOCKS5 username and password must each contain 1-255 bytes")
    return p


def node_summary(url):
    p = parse_node(url)
    return {"scheme": p.scheme, "host": p.hostname, "port": p.port or
            (443 if p.scheme == "https" else 1080 if p.scheme.startswith("socks") else 80),
            "authenticated": p.username is not None}


def connect_upstream(url, host, port):
    host = host.encode("idna").decode("ascii")
    if not host or len(host) > 253 or any(c not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789.-:" for c in host):
        raise ValueError("Invalid destination host")
    if not 1 <= port <= 65535:
        raise ValueError("Invalid destination port")
    p = parse_node(url)
    info = node_summary(url)
    conn = socket.create_connection((p.hostname, info["port"]), timeout=12)
    try:
        if p.scheme == "https":
            conn = ssl.create_default_context().wrap_socket(conn, server_hostname=p.hostname)
        if p.scheme in ("http", "https"):
            auth = ""
            if p.username is not None:
                raw = unquote(p.username) + ":" + unquote(p.password or "")
                auth = "Proxy-Authorization: Basic " + base64.b64encode(raw.encode()).decode() + "\r\n"
            authority = "[%s]" % host if ":" in host else host
            conn.sendall(("CONNECT %s:%d HTTP/1.1\r\nHost: %s:%d\r\n%s\r\n" %
                          (authority, port, authority, port, auth)).encode())
            status = read_headers(conn).split("\r\n", 1)[0].split()
            if len(status) < 2 or status[1] != "200":
                raise OSError("Upstream proxy rejected CONNECT")
        elif p.scheme in ("socks4", "socks4a"):
            user = unquote(p.username or "").encode()
            if len(user) > 255:
                raise ValueError("SOCKS4 user ID too long")
            if p.scheme == "socks4a":
                address, suffix = b"\x00\x00\x00\x01", host.encode() + b"\x00"
            else:
                address, suffix = socket.inet_aton(socket.gethostbyname(host)), b""
            conn.sendall(b"\x04\x01" + struct.pack("!H", port) + address + user + b"\x00" + suffix)
            if recv_exact(conn, 8)[:2] != b"\x00\x5a":
                raise OSError("SOCKS4 CONNECT failed")
        else:
            methods = b"\x02" if p.username is not None else b"\x00"
            conn.sendall(b"\x05" + bytes([len(methods)]) + methods)
            version, method = recv_exact(conn, 2)
            if version != 5 or method not in methods:
                raise OSError("SOCKS5 authentication negotiation failed")
            if method == 2:
                user = unquote(p.username or "").encode()
                password = unquote(p.password or "").encode()
                if not user or len(user) > 255 or len(password) > 255:
                    raise ValueError("Invalid SOCKS5 credentials")
                conn.sendall(b"\x01" + bytes([len(user)]) + user + bytes([len(password)]) + password)
                if recv_exact(conn, 2) != b"\x01\x00":
                    raise OSError("SOCKS5 authentication failed")
            # ponytail: both SOCKS5 URL aliases use proxy DNS for compatibility with v0.1.
            try:
                ip = ipaddress.ip_address(host)
                address = bytes([1 if ip.version == 4 else 4]) + ip.packed
            except ValueError:
                domain = host.encode("idna")
                address = b"\x03" + bytes([len(domain)]) + domain
            conn.sendall(b"\x05\x01\x00" + address + struct.pack("!H", port))
            version, reply, reserved, atyp = recv_exact(conn, 4)
            if version != 5 or reply != 0 or reserved != 0:
                raise OSError("SOCKS5 CONNECT failed")
            length = {1: 4, 4: 16}.get(atyp)
            if atyp == 3:
                length = recv_exact(conn, 1)[0]
            if length is None:
                raise OSError("Invalid SOCKS5 reply")
            recv_exact(conn, length + 2)
        return conn
    except BaseException:
        conn.close()
        raise


def connect_public(host, port):
    last = None
    for family, kind, proto, _, addr in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM):
        if not ipaddress.ip_address(addr[0]).is_global:
            raise OSError("Destination resolves to a non-public address")
        conn = socket.socket(family, kind, proto)
        conn.settimeout(12)
        try:
            conn.connect(addr)
            return conn
        except OSError as e:
            last = e
            conn.close()
    raise last or OSError("No destination address")


def relay(a, b):
    a.settimeout(30)
    b.settimeout(30)
    reading = [a, b]
    while reading:
        # HTTPS proxy connections may already have decrypted bytes buffered,
        # even when the underlying TCP descriptor is no longer readable.
        buffered = [s for s in reading if isinstance(s, ssl.SSLSocket) and s.pending()]
        ready, _, _ = select.select(reading, [], [], 0 if buffered else 600)
        ready = list(dict.fromkeys(buffered + ready))
        if not ready:
            return
        for source in ready:
            target = b if source is a else a
            data = source.recv(65536)
            if data:
                target.sendall(data)
            else:
                reading.remove(source)
                try:
                    target.shutdown(socket.SHUT_WR)
                except OSError:
                    pass


class ProxyHandler(socketserver.BaseRequestHandler):
    def handle(self):
        if not self.server.slots.acquire(False):
            return
        upstream = None
        connected = False
        try:
            self.request.settimeout(12)
            lines = read_headers(self.request).split("\r\n")
            fields = lines[0].split()
            headers = {}
            for line in lines[1:]:
                if ":" in line:
                    key, value = line.split(":", 1)
                    headers[key.lower()] = value.strip()
            expected = "Basic " + base64.b64encode(("codex:" + self.server.token).encode()).decode()
            if not secrets.compare_digest(headers.get("proxy-authorization", ""), expected):
                self.request.sendall(b'HTTP/1.1 407 Proxy Authentication Required\r\nProxy-Authenticate: Basic realm="codex-net"\r\nContent-Length: 0\r\nConnection: close\r\n\r\n')
                return
            if len(fields) != 3 or fields[0] != "CONNECT":
                self.request.sendall(b"HTTP/1.1 405 Method Not Allowed\r\nContent-Length: 0\r\n\r\n")
                return
            host, port = fields[1].rsplit(":", 1)
            host, port = host.lower().rstrip("."), int(port)
            if (port != 443 or not host or any(c not in "abcdefghijklmnopqrstuvwxyz0123456789.-" for c in host)
                    or not any(fnmatch.fnmatchcase(host, pattern) for pattern in self.server.domains)):
                self.request.sendall(b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\n\r\n")
                return
            start = time.monotonic()
            upstream = (connect_upstream(self.server.node, host, port) if self.server.node
                        else connect_public(host, port))
            if self.server.audit:
                print("CONNECT %s:%d upstream_ms=%d" % (host, port, (time.monotonic()-start)*1000),
                      file=sys.stderr, flush=True)
            self.request.sendall(b"HTTP/1.1 200 Connection Established\r\n\r\n")
            connected = True
            relay(self.request, upstream)
        except (OSError, ValueError, UnicodeError, TypeError):
            if not connected:
                try:
                    self.request.sendall(b"HTTP/1.1 502 Bad Gateway\r\nContent-Length: 0\r\n\r\n")
                except OSError:
                    pass
        finally:
            if upstream:
                upstream.close()
            self.server.slots.release()


class ProxyServer(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True
    request_queue_size = 64

    def __init__(self, port, token, node=None, domains=None, audit=False):
        if len(token) < 24:
            raise ValueError("Proxy token must contain at least 24 characters")
        self.token, self.node = token, node
        self.domains = DOMAINS if domains is None else domains
        if not isinstance(self.domains, list) or not all(isinstance(d, str) and d for d in self.domains):
            raise ValueError("allowed_domains must be a list of nonempty domain patterns")
        self.audit = audit
        # ponytail: cap relay workers at 64; use an event loop if higher concurrency is needed.
        self.slots = threading.BoundedSemaphore(64)
        super().__init__(("127.0.0.1", port), ProxyHandler)


def launch(config, args):
    binary = Path(config["binary"]).expanduser().resolve()
    if binary == Path(__file__).resolve() or not os.access(str(binary), os.X_OK):
        raise ValueError("Native Codex binary is missing or points to this launcher")
    node = config["nodes"][config["active_node"]]
    parse_node(node)
    token = secrets.token_urlsafe(32)
    with ProxyServer(0, token, node, config.get("allowed_domains")) as server:
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        env = dict(os.environ)
        # Clear inherited proxy choices; only the selected node is used. No direct fallback.
        for key in list(env):
            if key.upper() in PROXY_KEYS:
                env.pop(key)
        url = "http://codex:%s@127.0.0.1:%d" % (token, server.server_address[1])
        for key in PROXY_KEYS:
            value = "localhost,127.0.0.1,::1" if key == "NO_PROXY" else url
            env[key] = env[key.lower()] = value
        env["CODEX_HOME"] = str(Path(os.environ.get("CODEX_HOME") or config["codex_home"]).expanduser().resolve())
        command = [str(binary), "-c", 'shell_environment_policy.filters."*proxy"="exclude"'] + args
        child = None
        old = {}
        def forward(signum, frame):
            if child is not None and child.poll() is None:
                child.send_signal(signum)
        try:
            for sig in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
                old[sig] = signal.signal(sig, forward)
            child = subprocess.Popen(command, env=env)
            returncode = child.wait()
            return returncode if returncode >= 0 else 128 - returncode
        finally:
            if child is not None and child.poll() is None:
                child.terminate()
                try:
                    child.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.wait()
            for sig, handler in old.items():
                signal.signal(sig, handler)
            server.shutdown()


def main():
    default = os.environ.get("CODEX_NET_CONFIG", str(Path.home()/".config/codex-net/config.json"))
    if Path(sys.argv[0]).name == "codex":
        return launch(json.loads(read_private(default)), sys.argv[1:])
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default=default)
    parser.add_argument("--version", action="version", version=VERSION)
    sub = parser.add_subparsers(dest="command", required=True)
    init = sub.add_parser("init", help="Create a private configuration")
    init.add_argument("--binary", required=True)
    init.add_argument("--codex-home", default=os.environ.get("CODEX_HOME", str(Path.home()/".codex")))
    node = sub.add_parser("node", help="Read proxy URL from stdin; never put credentials in arguments")
    node.add_argument("name")
    use = sub.add_parser("use")
    use.add_argument("name")
    sub.add_parser("status")
    doctor = sub.add_parser("doctor", help="Check state-directory alignment, binary, proxy and destination TLS")
    doctor.add_argument("--host", default="chatgpt.com")
    run = sub.add_parser("run")
    run.add_argument("args", nargs=argparse.REMAINDER)
    serve = sub.add_parser("serve-exit", help="Authenticated loopback-only HTTPS CONNECT exit")
    serve.add_argument("--token-file", required=True)
    serve.add_argument("--port", type=int, default=18790)
    serve.add_argument("--audit", action="store_true")
    serve.add_argument("--domains-file", help="JSON list of allowed domain patterns")
    opts = parser.parse_args()
    if opts.command == "init":
        if Path(opts.config).exists():
            raise ValueError("Configuration already exists")
        save_config(opts.config, {"binary": str(Path(opts.binary).expanduser().resolve()),
                                 "codex_home": opts.codex_home, "nodes": {}, "active_node": None,
                                 "allowed_domains": DOMAINS})
    elif opts.command == "serve-exit":
        token = read_private(opts.token_file).strip()
        domains = json.loads(Path(opts.domains_file).read_text()) if opts.domains_file else None
        with ProxyServer(opts.port, token, domains=domains, audit=opts.audit) as server:
            print("codex-net exit listening on 127.0.0.1:%d" % server.server_address[1], flush=True)
            server.serve_forever()
    else:
        config = json.loads(read_private(opts.config))
        if opts.command == "node":
            url = getpass.getpass("Proxy URL (hidden): ") if sys.stdin.isatty() else sys.stdin.readline(8194).strip()
            parse_node(url)
            config["nodes"][opts.name] = url
            if not config["active_node"]:
                config["active_node"] = opts.name
            save_config(opts.config, config)
        elif opts.command == "use":
            if opts.name not in config["nodes"]:
                raise ValueError("Unknown node")
            config["active_node"] = opts.name
            save_config(opts.config, config)
        elif opts.command == "status":
            print(json.dumps({"version": VERSION, "binary": config["binary"],
                              "codex_home": config["codex_home"], "active_node": config["active_node"],
                              "nodes": {k: node_summary(v) for k,v in config["nodes"].items()},
                              "allowed_domains": config.get("allowed_domains", DOMAINS)}, indent=2))
        elif opts.command == "doctor":
            home = Path(os.environ.get("CODEX_HOME") or config["codex_home"]).expanduser().resolve()
            desktop_home = Path(os.environ.get("CODEX_HOME") or Path.home()/".codex").expanduser().resolve()
            if home != desktop_home:
                raise ValueError("Desktop SSH and launcher CODEX_HOME differ")
            binary = Path(config["binary"]).expanduser().resolve()
            if binary == Path(__file__).resolve() or not os.access(str(binary), os.X_OK):
                raise ValueError("Native binary unavailable")
            version = subprocess.run([str(binary), "--version"], capture_output=True, timeout=15, check=True)
            print("Native binary: " + version.stdout.decode().strip())
            print("Shared CODEX_HOME: " + str(home))
            node = config["nodes"][config["active_node"]]
            parse_node(node)
            token = secrets.token_urlsafe(32)
            with ProxyServer(0, token, node, config.get("allowed_domains")) as server:
                worker = threading.Thread(target=server.serve_forever, daemon=True)
                worker.start()
                try:
                    local = "http://codex:%s@127.0.0.1:%d" % (token, server.server_address[1])
                    with connect_upstream(local, opts.host, 443) as tunnel:
                        with ssl.create_default_context().wrap_socket(tunnel, server_hostname=opts.host):
                            print("Proxy tunnel and destination TLS: OK")
                finally:
                    server.shutdown()
            print("Account authorization and a real model request must be checked separately.")
        elif opts.command == "run":
            return launch(config, opts.args[1:] if opts.args[:1] == ["--"] else opts.args)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, KeyError, OSError, subprocess.SubprocessError) as error:
        # Never echo URLs/credentials from upstream exception messages.
        print("codex-net: configuration or connection error (%s). Check private config, binary and node availability." %
              type(error).__name__, file=sys.stderr)
        sys.exit(2)
