# Codex Net

[简体中文](README.md) | **English**

[![Tests](https://github.com/touensan/codex-net/actions/workflows/test.yml/badge.svg)](https://github.com/touensan/codex-net/actions/workflows/test.yml)

A dedicated Linux proxy launcher for native Codex. Python 3.8+, standard library only at runtime, with support for the CLI and desktop SSH connections.

**Native Codex, your own proxy, one state directory.** HTTP(S) CONNECT and SOCKS upstreams, without model API translation or system-wide proxy changes. This is an independent project, not an OpenAI product.

For Linux servers that already have an authorized proxy or SSH egress host and need separate network settings for Codex. This includes restricted networks, but connectivity does not establish account, regional, organizational or service eligibility. This project does not change those requirements or guarantee availability in any country or region.

## How it works

```mermaid
flowchart LR
  A[Windows / macOS Codex] -->|SSH| B[Linux codex launcher]
  B --> C[Official native Codex]
  C -->|Authenticated loopback CONNECT| D[Temporary proxy relay]
  D -->|HTTP / HTTPS / SOCKS| E[Your authorized proxy]
  E -->|TLS encrypted traffic| F[Model and authentication services]
```

- Does not modify official Codex, translate model APIs or decrypt destination TLS.
- Preserves the native program, arguments, standard input/output and exit codes, including `app-server` and `app-server proxy`.
- Each launch creates a proxy bound only to `127.0.0.1` with random authentication. Proxy environment variables apply to the child process; the relay does not fall back to a direct connection on failure.
- By default, permits CONNECT only to port 443 on OpenAI/ChatGPT domains and related static resource domains.
- Shell tools filter inherited proxy variables through Codex's `shell_environment_policy.filters."*proxy"="exclude"`. MCP servers, browsers, plugins and programs with their own proxy settings require separate checks. This is not an enforced security sandbox; processes under the same user may still read process environments.
- **One shared `CODEX_HOME`**: defaults to `~/.codex`. An explicitly inherited `CODEX_HOME` takes precedence so the desktop client does not look in a different directory for the control socket.

## Supported protocols

| Node URL | Authentication | Destination DNS | Notes |
|---|---|---|---|
| `http://host:port` | Optional Basic | Proxy | HTTP CONNECT; protect remote plaintext links with SSH, VPN or an equivalent transport |
| `https://host:port` | Optional Basic | Proxy | TLS to the proxy too, with certificate and hostname verification |
| `socks5://host:port` | None / username and password | Proxy | Same behavior as socks5h for compatibility with v0.1 |
| `socks5h://host:port` | None / username and password | Proxy | Explicit `h` recommended; supports IPv4/IPv6 address encoding |
| `socks4://host:port` | Optional USERID, no password | Local | IPv4 only; prefer SOCKS5h where possible |
| `socks4a://host:port` | Optional USERID, no password | Proxy | SOCKS4 extension for remote domain resolution |

Percent-encode special characters in usernames and passwords. When SOCKS5 credentials are configured, unauthenticated downgrade is rejected. SOCKS4/5 do not themselves encrypt proxy authentication; use a loopback client or protected transport.

**SSH**: expose a local SOCKS5 endpoint using OpenSSH `ssh -D`, then configure it as a node. See below.

**Shadowsocks, VMess, VLESS, Trojan, Hysteria2, TUIC and similar protocols**: this launcher does not parse their share links or implement their wire protocols. If you already use a client supporting the desired protocol, configure its local HTTP/SOCKS listener as a node. That client manages protocol support, versions, authorization and TLS settings. This avoids adding a proxy engine dependency to this project.

## Linux server

If you already have a Linux host, skip to [Quick start](#quick-start). If you need a server, we highly recommend [RainYun](https://www.rainyun.com/awa_?s=codexnet).

[![RainYun welcome offer, invitation code awa](docs/images/rainyun-offer.png)](https://www.rainyun.com/awa_?s=codexnet)

[Register with RainYun](https://www.rainyun.com/awa_?s=codexnet) using invitation code **`awa`**. We may earn a referral commission. Check the [offer terms](https://www.rainyun.com/docs/platform/reward/agent) and the final price at checkout.

## Quick start

Run these commands **on the target Linux server, as the same user who will run Codex**. Root is not required. The installer does not change system DNS, routing, proxy settings or existing Codex authentication configuration.

### 1. Prepare the official executable and source

Download a standalone Linux executable matching your server architecture from [OpenAI Codex Releases](https://github.com/openai/codex/releases). Review the selected version's release notes and available verification materials. Use `uname -m` to check the architecture. Put the extracted native executable somewhere such as `~/Downloads/codex-linux` and make it executable.

The installer does not download or update the official binary, and this repository does not distribute it. `--binary` must point to a Linux ELF executable, not an npm JavaScript wrapper, shell script or this project's launcher. If Codex was installed through npm, locate the package's platform-specific native executable or download an official standalone release separately.

```sh
git clone https://github.com/touensan/codex-net.git
cd codex-net
python3 -m unittest discover -s tests -v
python3 install.py --binary "$HOME/Downloads/codex-linux"
```

Default installation paths:

| Content | Path |
|---|---|
| Two commands pointing to the same launcher | `~/.local/bin/codex`, `~/.local/bin/codex-net` |
| Launcher and the native executable it invokes | `~/.local/share/codex-net/` |
| Private node configuration, mode 600 | `~/.config/codex-net/config.json` |
| Codex authentication, settings and sessions | `~/.codex`, preserving existing content |

If a command entrypoint already exists, installation stops. Add `--replace` when you intend to take over that entrypoint; the original is backed up and restored during uninstall. Installation does not automatically switch an existing model provider or merge separate session databases.

Ensure `~/.local/bin` comes first in the SSH **login shell's** PATH. For the current terminal, start with `export PATH="$HOME/.local/bin:$PATH"`; persistent configuration depends on your shell. The desktop client must find this launcher rather than a different npm/system entrypoint. The installer does not edit shell profiles.

### 2. Configure an existing proxy

```sh
codex-net node primary
# Paste the proxy URL at the hidden-input prompt and press Enter
codex-net use primary
codex-net status
codex-net doctor
```

The first node is activated automatically. Example placeholders: `https://user:password@proxy.example.com:8443`, or a local client at `socks5h://127.0.0.1:1080`.

For unattended setup, use a private mode-600 file: `codex-net node primary < /private/path/node-url`. Do not put real credential-bearing URLs in command arguments, shared terminals, shell history or Git. `status` hides usernames and passwords.

Run `node NAME` again to update a node and `use NAME` to switch. Changes affect newly launched Codex processes only; reconnect or restart existing services.

### 3. Authenticate and verify

```sh
codex --version
codex login status
# If not yet authenticated:
codex login --device-auth
# Finally, try an actual conversation in a test directory:
codex
```

Device login must be enabled for your account/organization. If unavailable, follow the [official headless login instructions](https://learn.chatgpt.com/docs/auth#login-on-headless-devices). Never commit authentication files to Git.

`doctor` checks the effective state directory, native version, proxy handshake and destination TLS. It makes no model request and does not prove account authorization. Full verification requires authentication and one small real model conversation.

### 4. Desktop SSH from Windows / macOS

Add your server to the local SSH configuration, for example:

```sshconfig
Host codex-server
    HostName server.example.com
    User deploy
    IdentityFile ~/.ssh/id_ed25519
    ServerAliveInterval 30
    ServerAliveCountMax 3
```

First verify `ssh -o BatchMode=yes codex-server 'hostname'`, then select the host in the desktop app using the [official SSH remote connection instructions](https://learn.chatgpt.com/docs/remote-connections#connect-to-an-ssh-host).

Ensure `command -v codex` in the login shell points to the installed launcher, and authenticate as the same Linux user. A custom `CODEX_HOME` must match between the SSH login environment and CLI. Prefer the standard `~/.codex` unless you need a custom location; do not create a second authentication/session directory just for proxying.

## Use an existing SSH host for egress

On the Linux host running Codex, define `codex-egress` in your own `~/.ssh/config`. Verify key-based login and the host fingerprint, then run:

```sh
ssh -N -T -D 127.0.0.1:1080 -o BatchMode=yes \
  -o ExitOnForwardFailure=yes -o ConnectTimeout=10 \
  -o ServerAliveInterval=30 -o ServerAliveCountMax=3 codex-egress
```

In another terminal, configure `socks5h://127.0.0.1:1080` as the node. The SSH link is encrypted, and destination DNS is resolved at the egress host. The Codex server must be able to reach your authorized SSH egress host, which must permit TCP forwarding.

For automatic reconnection, in an already configured user systemd environment:

```sh
mkdir -p ~/.config/systemd/user
cp examples/codex-net-ssh.service ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now codex-net-ssh
systemctl --user status codex-net-ssh
```

The template uses the existing SSH alias `codex-egress` without embedded addresses or keys. Running without a logged-in user depends on the system's user manager/linger settings. Stop it with `systemctl --user disable --now codex-net-ssh`.

## Optional authenticated CONNECT exit

Skip this if you already have an HTTP/SOCKS node. `serve-exit` provides an authenticated, loopback-only CONNECT proxy on your own egress host, restricted to allowed domains on port 443:

```sh
umask 077
python3 -c 'import secrets; print(secrets.token_urlsafe(32))' > /private/path/exit-token
python3 codex_net.py serve-exit --token-file /private/path/exit-token --port 18790
```

`/private/path` is a placeholder: replace it with an existing directory with appropriate permissions. Use SSH local or reverse forwarding to expose the exit's loopback port to the Codex host. Configure the node through private input with username `codex` and the generated token as its password. Do not change the service or forwarded listener to `0.0.0.0`. The program does not automatically provision SSH accounts or share tokens.

The default exit also checks resolved destination addresses and rejects non-public addresses. `--audit` outputs only CONNECT domains, ports and connection time, never TLS contents.

## Customization, uninstall and upgrades

- `CODEX_NET_CONFIG` selects a private configuration file. It must match in the CLI and SSH login environment.
- `allowed_domains` is a JSON list of domain patterns; `[]` denies everything. Add your custom provider's HTTPS domain if needed. When using this project's exit, align its list using `serve-exit --domains-file /private/path/domains.json`. Only port 443 CONNECT is supported, not arbitrary HTTP requests.
- HTTPS proxies use the system trust store. For a corporate CA, configure Python's `SSL_CERT_FILE` in the launcher environment. There is no option to disable certificate verification. Configure native Codex's destination CA settings separately according to its official documentation.
- The installer supports `--bin-dir` and `--data-dir`; reuse the same paths when reinstalling. Before upgrading, stop the relevant Codex services, back up configuration, uninstall with the command below, then reinstall using the new source/native version. Existing node configuration is retained. Automatic updates are not provided.

```sh
# First exit Codex / desktop SSH connections using this installation
python3 install.py --uninstall
```

Uninstall restores previous command entrypoints, archives the installation directory and retains proxy configuration, all Codex sessions and credentials. If an entrypoint has been manually changed, the uninstaller refuses to overwrite it. Stop the SSH forwarding service separately if no longer needed.

## Deployment Skill

The repository includes [`skills/codex-net-deploy`](skills/codex-net-deploy/SKILL.md). Place that directory in `~/.codex/skills/` on the **computer running the Codex instance responsible for deployment** (`%USERPROFILE%\.codex\skills\` on Windows). Refresh skills as required by the client.

Then you can ask:

> Use $codex-net-deploy to set up native Codex on SSH alias codex-server, using its existing SOCKS5 listener on port 1080. Preserve existing sessions.

The Skill provides deployment and troubleshooting instructions. It still uses this project and system tools; it neither replaces the networking program nor stores node credentials.

## Troubleshooting

| Symptom | Check |
|---|---|
| SSH login fails | Address, port, host key, user and IdentityFile; test BatchMode SSH independently first |
| Persistent “Restarting” / bootstrap timeout | Check that SSH login and launcher `CODEX_HOME` and PATH agree; inspect `app-server-control/app-server.log` in that home |
| `login-required` | Run `codex login status` as the same Linux user; authenticate, then reconnect the desktop client |
| `doctor` fails | Check `status`, node port, authentication, egress connectivity, allowed domains and certificates |
| TLS works but model requests fail | Check account, organization/model permissions, client version and provider responses; do not infer availability from egress alone |
| Old third-party provider settings interfere | Back up and inspect `~/.codex/config.toml`; the installer does not rewrite it |

## Tests and limitations

```sh
python3 -m unittest discover -s tests -v
```

Linux tests cover proxy handshakes, authentication rejection, TLS certificate verification, transparent bidirectional byte transfer, private configuration permissions and redaction, no direct fallback, state-directory alignment, installation/uninstall and entrypoint backup restoration. The TLS test uses OpenSSL to generate an ephemeral certificate; it is skipped if OpenSSL is unavailable. OpenSSL is not a runtime dependency. CI tests Python 3.8, 3.10 and 3.13.

CLI authentication and desktop SSH have been verified on Linux x86_64 with native Codex 0.153.3. This does not replace verification for other versions, architectures, proxy services or real model requests. The relay supports at most 64 concurrent connections and a 10-minute idle timeout. TCP CONNECT only: no UDP, PAC, NTLM, subscription parsing or automatic node benchmarking. Verify whether native Codex and plugins honor the proxy environment for each version.

The MIT license covers this repository's code only. Users download official Codex separately, subject to its own license and service terms.

Protocol references: [SOCKS5 RFC 1928](https://www.rfc-editor.org/rfc/rfc1928), [SOCKS4](https://www.openssh.org/txt/socks4.protocol), [SOCKS4a](https://www.openssh.org/txt/socks4a.protocol).

Feedback · [wsygxb@qq.com](mailto:wsygxb@qq.com)

<details>
<summary>WeChat</summary>

<img src="docs/contact/wechat-feedback.jpg" width="240" alt="WeChat QR code">

</details>
