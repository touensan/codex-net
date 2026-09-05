import base64
from contextlib import contextmanager
import importlib.util
import json
import os
from pathlib import Path
import socket
import ssl
import shutil
import subprocess
import struct
import tempfile
import threading
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location("codex_net", Path(__file__).parents[1]/"codex_net.py")
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)


class ProxyTests(unittest.TestCase):
    def setUp(self):
        self.token = "a" * 32
        self.server = m.ProxyServer(0, self.token)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()

    def request(self, target, auth=True):
        s = socket.create_connection(self.server.server_address, timeout=3)
        header = ""
        if auth:
            header = "Proxy-Authorization: Basic " + base64.b64encode(("codex:"+self.token).encode()).decode()+"\r\n"
        s.sendall(("CONNECT "+target+" HTTP/1.1\r\n"+header+"\r\n").encode())
        return s

    def test_auth_and_domain_restrictions(self):
        for target, auth, status in [("api.openai.com:443", False, b"407"),
                                    ("example.com:443", True, b"403"),
                                    ("api.openai.com:80", True, b"403"),
                                    ("127.0.0.1:443", True, b"403"),
                                    ("openai.com.evil.test:443", True, b"403")]:
            with self.request(target, auth) as s:
                self.assertIn(status, m.read_headers(s).encode())

    def test_connect_is_opaque_bidirectional_tunnel(self):
        a, b = socket.socketpair()
        with patch.object(m, "connect_public", return_value=a):
            with self.request("api.openai.com:443") as client:
                self.assertIn("200", m.read_headers(client))
                client.sendall(b"opaque TLS bytes")
                self.assertEqual(b.recv(100), b"opaque TLS bytes")
                b.sendall(b"streamed response")
                self.assertEqual(client.recv(100), b"streamed response")
        b.close()

    def test_failed_node_never_falls_back_to_direct(self):
        self.server.node = "http://127.0.0.1:1"
        with patch.object(m, "connect_public") as direct:
            with self.request("api.openai.com:443") as s:
                self.assertIn("502", m.read_headers(s))
            direct.assert_not_called()


class ConfigurationTests(unittest.TestCase):
    def test_bad_urls_fail_before_connecting(self):
        for url in ['http://localhost:0', 'http://localhost:99999', 'http://localhost:abc',
                    'http://localhost/a', 'http://localhost\n', 'socks4://user:pass@localhost',
                    'socks5://user@localhost', 'http://user%00:pass@localhost', 'http://local host',
                    'ss://secret@example.com']:
            with self.subTest(url=url), self.assertRaises(ValueError):
                m.parse_node(url)

    def test_explicit_empty_allowlist_denies_everything(self):
        with m.ProxyServer(0, 'a'*32, domains=[]) as server:
            self.assertEqual(server.domains, [])

    def test_private_config_and_redaction(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d)/"config.json"
            m.save_config(path, {"node":"http://codex:secret@localhost:123"})
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            self.assertNotIn("secret", json.dumps(m.node_summary(json.loads(m.read_private(path))["node"])))
            path.chmod(0o644)
            with self.assertRaises(ValueError):
                m.read_private(path)

    def test_launcher_does_not_mutate_parent_and_adds_tool_filter(self):
        with tempfile.TemporaryDirectory() as d:
            binary = Path(d)/"native"
            binary.write_text("#!/bin/sh\nexit 0\n")
            binary.chmod(0o700)
            config = {"binary":str(binary), "codex_home":d, "active_node":"test",
                      "nodes":{"test":"http://127.0.0.1:1"}}
            before = dict(os.environ)
            with patch.object(m.subprocess, "Popen") as spawn:
                spawn.return_value.wait.return_value = 0
                spawn.return_value.poll.return_value = 0
                self.assertEqual(m.launch(config, ["app-server", "--stdio"]), 0)
                command = spawn.call_args[0][0]
                env = spawn.call_args[1]["env"]
                self.assertEqual(command[-2:], ["app-server", "--stdio"])
                self.assertIn('shell_environment_policy.filters."*proxy"="exclude"', command)
                self.assertIn("127.0.0.1", env["HTTPS_PROXY"])
                self.assertEqual(env["HTTPS_PROXY"], env["WSS_PROXY"])
            self.assertEqual(dict(os.environ), before)

    def test_caller_codex_home_wins_for_desktop_socket_alignment(self):
        config = {'binary': '/bin/echo', 'codex_home': '/wrong-home', 'active_node': 'test',
                  'nodes': {'test': 'socks5h://localhost:1080'}}
        with tempfile.TemporaryDirectory() as d, patch.dict(os.environ, {'CODEX_HOME': d}):
            with patch.object(m.subprocess, 'Popen') as spawn:
                spawn.return_value.wait.return_value = 0
                spawn.return_value.poll.return_value = 0
                m.launch(config, ['app-server', 'proxy'])
                self.assertEqual(spawn.call_args[1]['env']['CODEX_HOME'], d)

    def test_private_destination_rejected(self):
        with patch.object(socket, "getaddrinfo", return_value=[(socket.AF_INET,socket.SOCK_STREAM,6,"",("127.0.0.1",443))]):
            with self.assertRaises(OSError):
                m.connect_public("api.openai.com", 443)


@contextmanager
def node_server(handler, tls=None):
    errors = []
    with socket.socket() as listener:
        listener.bind(('127.0.0.1', 0))
        listener.listen(1)
        listener.settimeout(5)
        def work():
            try:
                client, _ = listener.accept()
                with client:
                    client.settimeout(5)
                    if tls:
                        with tls.wrap_socket(client, server_side=True) as secure:
                            handler(secure)
                    else:
                        handler(client)
            except Exception as exc:
                errors.append(exc)
        thread = threading.Thread(target=work, daemon=True)
        thread.start()
        try:
            yield listener.getsockname()[1]
        finally:
            thread.join(6)
            if thread.is_alive():
                raise AssertionError('Proxy test server did not terminate')
            if errors:
                raise errors[0]


class ProtocolTests(unittest.TestCase):
    def http_handler(self, conn):
        headers = m.read_headers(conn)
        self.assertIn('CONNECT api.openai.com:443 HTTP/1.1', headers)
        expected = base64.b64encode(b'user:p@ss').decode()
        self.assertIn('Proxy-Authorization: Basic '+expected, headers)
        # Coalesce payload and headers: the CONNECT parser must not discard bytes.
        conn.sendall(b'HTTP/1.1 200 OK\r\n\r\npayload')
        self.assertEqual(m.recv_exact(conn, 4), b'ping')

    def test_http_connect_auth_and_stream(self):
        with node_server(self.http_handler) as port:
            with m.connect_upstream('http://user:p%40ss@127.0.0.1:'+str(port), 'api.openai.com', 443) as conn:
                self.assertEqual(m.recv_exact(conn, 7), b'payload')
                conn.sendall(b'ping')

    @unittest.skipUnless(shutil.which('openssl'), 'openssl needed only to generate an ephemeral TLS test certificate')
    def test_https_proxy_validates_certificate_and_streams(self):
        with tempfile.TemporaryDirectory() as d:
            key, cert = str(Path(d)/'key.pem'), str(Path(d)/'cert.pem')
            subprocess.run(['openssl', 'req', '-x509', '-newkey', 'rsa:2048', '-nodes',
                            '-keyout', key, '-out', cert, '-days', '1', '-subj', '/CN=localhost',
                            '-addext', 'subjectAltName=IP:127.0.0.1'], check=True, capture_output=True)
            server = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            server.load_cert_chain(cert, key)
            with patch.dict(os.environ, {'SSL_CERT_FILE': cert}):
                with node_server(self.http_handler, server) as port:
                    with m.connect_upstream('https://user:p%40ss@127.0.0.1:'+str(port), 'api.openai.com', 443) as conn:
                        self.assertEqual(m.recv_exact(conn, 7), b'payload')
                        conn.sendall(b'ping')
            def rejected(conn):
                try:
                    server.wrap_socket(conn, server_side=True)
                except ssl.SSLError:
                    pass
            with node_server(rejected) as port:
                with self.assertRaises(ssl.SSLCertVerificationError):
                    m.connect_upstream('https://127.0.0.1:'+str(port), 'api.openai.com', 443)

    def test_socks4_and_4a(self):
        for scheme in ('socks4', 'socks4a'):
            def handler(conn):
                address = b'\0\0\0\1' if scheme == 'socks4a' else socket.inet_aton('192.0.2.10')
                request = b'\4\1'+struct.pack('!H',443)+address+b'alice\0'
                if scheme == 'socks4a':
                    request += b'api.openai.com\0'
                self.assertEqual(m.recv_exact(conn,len(request)), request)
                conn.sendall(b'\0\x5a'+b'\0'*6+b'OK')
            with node_server(handler) as port:
                with patch.object(socket,'gethostbyname',return_value='192.0.2.10') as dns:
                    with m.connect_upstream(scheme+'://alice@127.0.0.1:'+str(port),'api.openai.com',443) as conn:
                        self.assertEqual(m.recv_exact(conn,2),b'OK')
                    self.assertEqual(dns.call_count, 0 if scheme=='socks4a' else 1)

    def test_socks5_auth_and_remote_dns(self):
        for scheme, auth in [('socks5',False),('socks5h',True)]:
            def handler(conn):
                method = b'\2' if auth else b'\0'
                self.assertEqual(m.recv_exact(conn,3), b'\5\1'+method)
                conn.sendall(b'\5'+method)
                if auth:
                    self.assertEqual(m.recv_exact(conn,11), b'\1\4user\4pass')
                    conn.sendall(b'\1\0')
                host = b'api.openai.com'
                request = b'\5\1\0\3'+bytes([len(host)])+host+struct.pack('!H',443)
                self.assertEqual(m.recv_exact(conn,len(request)),request)
                conn.sendall(b'\5\0\0\1'+b'\0'*6+b'OK')
            credentials = 'user:pass@' if auth else ''
            with node_server(handler) as port, patch.object(socket,'gethostbyname',side_effect=AssertionError('DNS leak')):
                with m.connect_upstream(scheme+'://'+credentials+'127.0.0.1:'+str(port),'api.openai.com',443) as conn:
                    self.assertEqual(m.recv_exact(conn,2),b'OK')

    def test_proxy_rejections(self):
        for scheme, response in [('http', b'HTTP/1.1 407 Denied\r\n\r\n'),
                                 ('socks4a', b'\0\x5b'+b'\0'*6), ('socks5', b'\5\xff')]:
            def handler(conn):
                conn.recv(4096)
                conn.sendall(response)
            with node_server(handler) as port, self.assertRaises(OSError):
                m.connect_upstream(scheme+'://127.0.0.1:'+str(port),'api.openai.com',443)

    def test_socks5_refuses_authentication_downgrade(self):
        def handler(conn):
            self.assertEqual(m.recv_exact(conn,3),b'\5\1\2')
            conn.sendall(b'\5\0')
        with node_server(handler) as port, self.assertRaises(OSError):
            m.connect_upstream('socks5://user:pass@127.0.0.1:'+str(port),'api.openai.com',443)


class InstallerTests(unittest.TestCase):
    def test_partial_install_failure_restores_existing_launcher(self):
        import sys
        sys.path.insert(0,str(Path(__file__).parents[1]))
        import install
        with tempfile.TemporaryDirectory() as d:
            root=Path(d); bins=root/'bin'; data=root/'data'; config=root/'config.json'
            bins.mkdir(); (bins/'codex').write_text('keep me')
            symlink=Path.symlink_to
            def fail_second(entry, target, *args, **kwargs):
                if entry.name=='codex-net':
                    raise OSError('simulated filesystem failure')
                return symlink(entry,target,*args,**kwargs)
            with patch.object(Path,'symlink_to',fail_second), self.assertRaises(OSError):
                install.install('/bin/echo',bins,data,config,replace=True)
            self.assertEqual((bins/'codex').read_text(),'keep me')
            self.assertFalse(data.exists())
            self.assertFalse(config.exists())

    def test_uninstall_does_not_overwrite_a_changed_entrypoint(self):
        import sys
        sys.path.insert(0,str(Path(__file__).parents[1]))
        import install
        with tempfile.TemporaryDirectory() as d:
            root=Path(d); bins=root/'bin'; data=root/'data'; config=root/'config.json'
            install.install('/bin/echo',bins,data,config)
            (bins/'codex').unlink(); (bins/'codex').write_text('a different install')
            with self.assertRaises(ValueError):
                install.uninstall(data)
            self.assertEqual((bins/'codex').read_text(),'a different install')
            self.assertTrue((bins/'codex-net').is_symlink())

    def test_install_restore_and_retain_user_data(self):
        import sys
        sys.path.insert(0,str(Path(__file__).parents[1]))
        import install
        with tempfile.TemporaryDirectory() as d:
            root = Path(d); bins = root/'bin'; data = root/'data'; config = root/'config.json'
            bins.mkdir(); original = bins/'codex'; original.write_text('original executable')
            with self.assertRaises(ValueError):
                install.install('/bin/echo', bins, data, config)
            self.assertFalse(data.exists())
            install.install('/bin/echo', bins, data, config, replace=True)
            self.assertTrue(original.is_symlink())
            settings = json.loads(m.read_private(config))
            settings['nodes']={'local':'http://127.0.0.1:1080'}; settings['active_node']='local'
            m.save_config(config,settings)
            with patch.dict(os.environ,{'CODEX_NET_CONFIG':str(config)}):
                result=subprocess.run([str(bins/'codex-net'),'status'],capture_output=True,text=True,check=True)
                self.assertIn('local',result.stdout)
            install.uninstall(data)
            self.assertEqual(original.read_text(),'original executable')
            self.assertEqual(json.loads(m.read_private(config)),settings)
            self.assertTrue(list(root.glob('data.uninstalled-*')))


if __name__ == '__main__':
    unittest.main()
