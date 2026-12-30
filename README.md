# Codex Net

**简体中文** | [English](README.en.md)

[![Tests](https://github.com/touensan/codex-net/actions/workflows/test.yml/badge.svg)](https://github.com/touensan/codex-net/actions/workflows/test.yml)

原生 Codex 的 Linux 专用代理启动器。Python 3.8+，运行时只用标准库，支持 CLI 和桌面端 SSH。

**原生 Codex、自有代理、统一数据目录。** 支持 HTTP(S) CONNECT 和 SOCKS 上游，不转译模型 API，不修改系统全局代理。这是独立项目，并非 OpenAI 官方产品。

适合已有授权代理/SSH 出口、需要给 Codex 单独配置网络的 Linux 服务器。包括受限网络中的部署，但网络可达不等于账号、地区、组织或服务授权可用。项目不改变这些要求，也不承诺某个国家/地区一定可用。

## 原理

```mermaid
flowchart LR
  A[Windows / macOS Codex] -->|SSH| B[Linux codex 启动器]
  B --> C[官方原生 Codex]
  C -->|带随机认证的回环 CONNECT| D[临时代理转发器]
  D -->|HTTP / HTTPS / SOCKS| E[用户授权的代理出口]
  E -->|TLS 加密流量| F[模型及登录服务]
```

- 不重写官方 Codex，不转译模型 API，不解密目标 TLS。
- 原生程序、参数、标准输入输出及退出码保留，包括 `app-server` 和 `app-server proxy`。
- 每次启动创建仅监听 `127.0.0.1` 的随机认证代理，只给子进程设置代理变量；失败不由本转发器回退直连。
- 默认只允许 OpenAI/ChatGPT 及相关静态资源域名的 443 CONNECT。
- Shell 工具通过 Codex 的 `shell_environment_policy.filters."*proxy"="exclude"` 过滤继承的代理变量。MCP、浏览器、插件以及手工配置代理的子程序需单独检查。这不是强制隔离沙箱，同用户进程仍可能读取进程环境。
- **统一使用一个 `CODEX_HOME`**：默认 `~/.codex`；显式继承的 `CODEX_HOME` 优先，避免桌面端找不到另一个目录里的控制套接字。

## 支持的协议

| 节点 URL | 认证 | 目标域名解析 | 说明 |
|---|---|---|---|
| `http://host:port` | 可选 Basic | 代理端 | HTTP CONNECT；远程明文链路请置于 SSH/VPN 等受保护通道 |
| `https://host:port` | 可选 Basic | 代理端 | 到代理也使用 TLS，验证证书及主机名 |
| `socks5://host:port` | 无认证 / 用户名密码 | 代理端 | 为兼容 v0.1，与 socks5h 行为相同 |
| `socks5h://host:port` | 无认证 / 用户名密码 | 代理端 | 推荐明确写出 `h`；支持 IPv4/IPv6 地址编码 |
| `socks4://host:port` | 可选 USERID，无密码 | 本地 | 仅 IPv4；建议优先使用 SOCKS5h |
| `socks4a://host:port` | 可选 USERID，无密码 | 代理端 | SOCKS4 的远端域名解析扩展 |

含特殊字符的用户名/密码需 URL 百分号编码。SOCKS5 配置认证后拒绝降级为无认证。SOCKS4/5 本身不加密代理认证信息，请使用回环客户端或受保护链路。

**SSH**：用 OpenSSH `ssh -D` 提供本地 SOCKS5，再接入本程序，见后文。

**Shadowsocks、VMess、VLESS、Trojan、Hysteria2、TUIC 等**：本程序不解析这些分享链接，也没有实现其线协议。若已有支持相应协议的客户端，将其本地 HTTP/SOCKS 监听地址作为节点即可；具体协议、版本、授权与 TLS 配置由该客户端管理。这样无需给本项目增加一个代理内核依赖。

## 准备一台服务器

已有可用的 Linux 主机可以直接开始部署。

**如果还没买服务器，我们极力推荐[雨云](https://www.rainyun.com/awa_?s=codexnet)。**

[![雨云新人优惠，邀请码 awa](docs/images/rainyun-offer.png)](https://www.rainyun.com/awa_?s=codexnet)

[前往雨云注册](https://www.rainyun.com/awa_?s=codexnet)（推广链接），邀请码 **`awa`**。注册未满 3 个月并绑定微信的用户可按[活动规则](https://www.rainyun.com/docs/platform/reward/agent)领取首月五折券，适用产品和实际折扣以结算页为准。

## 快速部署

以下命令在**目标 Linux 服务器、实际使用 Codex 的同一个用户**下执行。无需 root，不改系统 DNS、路由、代理或已有 Codex 登录配置。

### 1. 准备官方二进制与源码

从 [OpenAI Codex Releases](https://github.com/openai/codex/releases) 获取适合服务器架构的 Linux 独立可执行文件，核对所选版本的发布说明及可用校验材料。`uname -m` 查看架构。将解压得到的原生文件放在例如 `~/Downloads/codex-linux`，赋予执行权限。

安装器不会下载、更新或在本仓库分发官方二进制。`--binary` 必须指向 Linux ELF 文件，不能是 npm 的 JS 包装脚本、Shell 脚本或本项目的启动器。如果已通过 npm 安装，需找到包内对应平台的原生文件，或另行下载官方独立版本。

```sh
git clone https://github.com/touensan/codex-net.git
cd codex-net
python3 -m unittest discover -s tests -v
python3 install.py --binary "$HOME/Downloads/codex-linux"
```

如果在中国大陆访问 GitHub 时下载缓慢或连接不稳定，可改用[夸克网盘备用下载](https://pan.quark.cn/s/78e7ee5f27a1)。解压到对应目录后，跳过 `git clone` 这一步。

默认安装位置：

| 内容 | 路径 |
|---|---|
| 两个命令入口（同一启动器） | `~/.local/bin/codex`、`~/.local/bin/codex-net` |
| 启动器和它调用的原生文件 | `~/.local/share/codex-net/` |
| 私有节点配置，权限 600 | `~/.config/codex-net/config.json` |
| Codex 登录、配置、会话 | `~/.codex`，保留现有内容 |

如果命令入口已存在，安装器会停止；确认要接管后加 `--replace`，原入口会自动备份，卸载时还原。不会自动切换已有模型提供商或迁移两套会话数据库。

确保 `~/.local/bin` 在 SSH **登录 Shell** 的 PATH 前面。当前终端可先运行 `export PATH="$HOME/.local/bin:$PATH"`；持久配置按你的 Shell 处理。桌面端必须找到此启动器，不能找到另一个 npm/系统入口。安装器不擅自修改 Shell 配置。

### 2. 配置已有代理

```sh
codex-net node primary
# 在隐藏输入提示中粘贴代理 URL，回车保存
codex-net use primary
codex-net status
codex-net doctor
```

第一次添加的节点自动启用。示例（虚构地址）：`https://user:password@proxy.example.com:8443` 或本地客户端 `socks5h://127.0.0.1:1080`。

无人值守时用 mode-600 的私有文件：`codex-net node primary < /private/path/node-url`。不要把真实含密码 URL 写进命令参数、共享终端、Shell 历史或 Git。`status` 隐藏账号密码。

可重复运行 `node NAME` 更新同名节点，用 `use NAME` 切换。切换只影响新启动的 Codex；已有服务需要重连/重启。

### 3. 登录与验收

```sh
codex --version
codex login status
# 尚未登录时：
codex login --device-auth
# 最后在一个测试目录内实际对话：
codex
```

设备登录需要账号/组织允许。若不可用，使用[官方无桌面环境登录流程](https://learn.chatgpt.com/docs/auth#login-on-headless-devices)。不要把登录文件提交到 Git。

`doctor` 检查有效数据目录、原生版本、代理握手和目标 TLS；不调用模型、不消耗模型请求，也不证明账号授权成功。完整验收需要实际登录并完成一条小的模型对话。

### 4. Windows / macOS 桌面 SSH

在本机 SSH 配置中添加你的服务器，例如：

```sshconfig
Host codex-server
    HostName server.example.com
    User deploy
    IdentityFile ~/.ssh/id_ed25519
    ServerAliveInterval 30
    ServerAliveCountMax 3
```

先验证 `ssh -o BatchMode=yes codex-server 'hostname'`，再按[官方 SSH 远程连接说明](https://learn.chatgpt.com/docs/remote-connections#connect-to-an-ssh-host)在桌面端选择该主机。

确保登录 Shell 的 `command -v codex` 指向安装入口；用同一 Linux 用户登录。自定义 `CODEX_HOME` 必须在 SSH 登录环境与 CLI 中一致。没有特殊需要就保留标准 `~/.codex`，不要为了代理新建另一套登录/会话目录。

## 用现有 SSH 主机作出口

在运行 Codex 的 Linux 主机上，用自己的 `~/.ssh/config` 定义 `codex-egress`，验证密钥登录及主机指纹后运行：

```sh
ssh -N -T -D 127.0.0.1:1080 -o BatchMode=yes \
  -o ExitOnForwardFailure=yes -o ConnectTimeout=10 \
  -o ServerAliveInterval=30 -o ServerAliveCountMax=3 codex-egress
```

另开终端把节点设为 `socks5h://127.0.0.1:1080`。SSH 链路加密，目标 DNS 在出口解析。此方式需要目标服务器可连接到你授权的 SSH 出口，并允许 TCP 转发。

需自动重连时，在已配置好的用户 systemd 环境中：

```sh
mkdir -p ~/.config/systemd/user
cp examples/codex-net-ssh.service ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now codex-net-ssh
systemctl --user status codex-net-ssh
```

模板使用既有 SSH 别名 `codex-egress`，无地址或密钥内嵌。无人登录时运行取决于该系统的 user manager/linger 设置。停用：`systemctl --user disable --now codex-net-ssh`。

## 可选：认证 CONNECT 出口

已有 HTTP/SOCKS 节点时不需要这部分。`serve-exit` 用于在你自己的出口主机上提供仅回环监听、仅指定域名 443 的认证 CONNECT 代理：

```sh
umask 077
python3 -c 'import secrets; print(secrets.token_urlsafe(32))' > /private/path/exit-token
python3 codex_net.py serve-exit --token-file /private/path/exit-token --port 18790
```

`/private/path` 是示意路径，需替换为自己已创建、权限正确的目录。用 SSH 本地或反向转发把出口回环端口带到 Codex 主机；节点用户名为 `codex`，密码为该令牌，通过私有输入配置。不要把服务或转发监听改为 `0.0.0.0`。程序不会自动部署 SSH 账户或共享令牌。

默认出口也检查目标解析结果，拒绝非公网地址。`--audit` 只输出 CONNECT 域名、端口与建连耗时，不记录 TLS 内容。

## 自定义、卸载与升级

- `CODEX_NET_CONFIG` 可指定私有配置文件；必须在 CLI 和 SSH 登录环境中一致。
- `allowed_domains` 是 JSON 域名模式列表；`[]` 表示全部拒绝。自定义提供商需要加入自己的 HTTPS 域名；用本项目出口时，还需通过 `serve-exit --domains-file /private/path/domains.json` 对齐出口名单。只支持 443 CONNECT，不转发任意 HTTP 请求。
- HTTPS 代理使用系统信任库；企业 CA 可通过 Python 的 `SSL_CERT_FILE` 配置到启动器环境，不提供跳过证书验证的选项。原生 Codex 对目标 CA 的设置按其官方文档单独配置。
- 安装器支持 `--bin-dir` 和 `--data-dir`，重装时需使用相同路径。升级前停止相关 Codex 服务，备份配置，运行下述卸载命令，再用新源码/原生版本重新安装；已有节点配置保留。尚不提供自动更新。

```sh
# 先退出正在使用这套安装的 Codex / 桌面 SSH 连接
python3 install.py --uninstall
```

卸载还原之前的命令入口，将安装目录归档，保留代理配置、所有 Codex 会话和凭据。若手工改过入口，卸载器会拒绝覆盖。可按需停用上面的 SSH 转发服务。

## 快捷部署 Skill

仓库附带 [`skills/codex-net-deploy`](skills/codex-net-deploy/SKILL.md)。把这个目录放入**负责部署的 Codex 所在电脑**的 `~/.codex/skills/`（Windows 为 `%USERPROFILE%\.codex\skills\`），按客户端要求刷新技能。

然后可以说：

> 使用 $codex-net-deploy，把 SSH 别名 codex-server 配置为原生 Codex，使用该服务器上已有的 SOCKS5 端口 1080，保留原有会话。

Skill 是部署和排障操作说明；它仍调用本项目与系统工具，不代替实际网络程序、不保存节点凭据。

## 排障

| 现象 | 检查 |
|---|---|
| SSH 登录失败 | 地址、端口、主机密钥、用户、IdentityFile；先单独跑 BatchMode SSH |
| 长时间“正在重启”/bootstrap timeout | SSH 登录环境和启动器的 `CODEX_HOME`、PATH 是否一致；查看对应目录下 `app-server-control/app-server.log` |
| `login-required` | 同一 Linux 用户运行 `codex login status`；完成授权后重连桌面端 |
| `doctor` 失败 | 检查 `status`、节点端口、认证、出口可达性、目标名单与证书 |
| TLS 成功但无法调用模型 | 检查账号、组织权限、模型权限、客户端版本及提供商响应；不能仅凭出口判定 |
| 旧第三方提供商配置干扰 | 备份后检查 `~/.codex/config.toml`；安装器不会替你重写它 |

## 测试与边界

```sh
python3 -m unittest discover -s tests -v
```

Linux 本地测试覆盖代理握手、认证拒绝、TLS 证书验证、透明双向字节转发、配置权限及脱敏、不回退直连、目录一致性、安装/卸载和入口备份还原。TLS 测试使用 OpenSSL 临时生成测试证书；若没有 OpenSSL，该测试会跳过，运行时不依赖它。CI 测试 Python 3.8、3.10、3.13。

曾在 Linux x86_64 / 原生 Codex 0.153.3 上验证 CLI 登录与桌面 SSH；这不代替其他版本、架构、代理服务或真实模型请求的验收。代理转发最多 64 个并发连接，空闲连接 10 分钟超时；仅支持 TCP CONNECT，没有 UDP、PAC、NTLM、订阅解析或自动节点测速。原生 Codex/插件是否遵循代理环境需按版本验证。

MIT 许可只覆盖本仓库代码。官方 Codex 由用户自行下载，遵循其自身许可证与服务条款。

协议依据：[SOCKS5 RFC 1928](https://www.rfc-editor.org/rfc/rfc1928)、[SOCKS4](https://www.openssh.org/txt/socks4.protocol)、[SOCKS4a](https://www.openssh.org/txt/socks4a.protocol)。

问题反馈：[wsygxb@qq.com](mailto:wsygxb@qq.com)

<details>
<summary>微信</summary>

<img src="docs/contact/wechat-feedback.jpg" width="240" alt="微信二维码">

</details>
