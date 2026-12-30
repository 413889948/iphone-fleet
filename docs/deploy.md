# 首次部署与首台手机

本流程面向独立的 Linux 主机、Nginx、systemd、Python 3.11，以及一台装有 Python 3.12 的管理 Mac。现有站点只合并需要的 location、map 和限流配置，保留原证书和虚拟主机。示例使用保留地址 `192.0.2.10`，执行前换成自己的公网 IPv4。下文以控制台端口 18868 为例。使用其他端口时，同步调整站点 `port`、反向代理监听和防火墙，以及管理机配置。备用 HTTPS 通道仍需 443。切换端口不会迁移已有手机工程或登记记录。

## 1. 准备管理机和服务器

先从 GitHub 的「Code → HTTPS」复制仓库地址并赋给环境变量 `REPO_URL`。在 Mac 上进入独立目录。新建配置前检查 `~/.config/iphone-cloud`。如果已有登记的设备，改看[新增手机](operations.md)，不要初始化第二套凭据。

```bash
git clone "$REPO_URL" iphone-fleet
cd iphone-fleet
umask 077
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r web-requirements.lock requests Pillow
mkdir -p "$HOME/.config/iphone-cloud"
cp site.example.json site.json
```

编辑被 Git 忽略的 `site.json`。把 `repository` 换成项目的公开 GitHub HTTPS 地址，去掉末尾的 `.git`，用于网页复制接入指令。可选的 `native_device` 默认为空，按需在管理机和面板配置相同的目标设备 ID。`ip` 为服务器 IPv4，`port` 为控制台对外 TCP 端口（整数，默认 18868），`cert_host` 为 443 默认公有证书的验证名称。Fleet Join 1.2 在管理员批准后自动读取该名称。`bind` 为服务器上面板的监听地址。同机 Nginx 用 `127.0.0.1`。若使用容器代理，使用只允许代理访问的服务器私网地址，并相应修改 `fleet-location.conf` 的所有上游地址。面板公网 TLS 证书必须受手机和客户端信任且覆盖该 **IP**，仅有域名证书无法通过目前的 WSS 校验。

以下命令继续在 Mac 的仓库根运行，假设已有经核对主机指纹的 SSH 管理通道，脚本默认使用 root 和非交互 SSH。可按权限策略调整为部署账号。不得复制私钥到仓库。

```bash
IP="$(python -c 'from site_config import IP; print(IP)')"
HOST="root@$IP"
D="$HOME/.config/iphone-cloud"
ssh "$HOST" 'install -d -m755 /opt/iphone-cloud/dashboard /opt/iphone-cloud/media'
scp relay.py iphone-cloud.service web-requirements.lock "$HOST:/opt/iphone-cloud/"
ssh "$HOST" 'set -e
cd /opt/iphone-cloud
chmod 644 relay.py
python3.11 -m venv venv
venv/bin/pip install -r web-requirements.lock
install -m644 iphone-cloud.service /etc/systemd/system/
systemctl daemon-reload'
```

## 2. 证书和控制凭据

准备两种 TLS 身份。默认 443 和 18868 使用机主自行取得、可续期的公信证书。在服务器上准备 `/etc/iphone-fleet/fullchain.pem` 和 `privkey.pem`，或改用现有证书路径。443 的独立虚拟主机使用管理机固定信任的 `iphone-cloud.internal` 证书。首次在空目录生成，已有凭据不要覆盖。

```bash
ssh "$HOST" 'set -e
cd /opt/iphone-cloud
test ! -e server.key && test ! -e server.pem || exit 1
umask 077
openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:prime256v1 -nodes -days 365 \
  -subj /CN=iphone-cloud.internal -addext subjectAltName=DNS:iphone-cloud.internal \
  -keyout server.key -out server.pem'
scp "$HOST:/opt/iphone-cloud/server.pem" "$D/server.pem"
python provision.py phone-01
python seal_config.py
scp "$D/relay.json" "$HOST:/opt/iphone-cloud/relay.json"
ssh "$HOST" 'chmod 600 /opt/iphone-cloud/relay.json && systemctl enable --now iphone-cloud'
bash push-panel.sh
```

`provision.py` 生成管理凭据、每机独立令牌和加密密钥。`seal_config.py` 创建或复用本机访问密钥和 worker 凭据，生成密封配置。`push-panel.sh` 上传面板代码、站点设置、`vault` 和 `worker.digest`，重启面板。中继只收摘要。**不要上传** `controller.json`、`worker.key`、`访问密钥.txt` 或已注入凭据的手机工程。密钥加密备份，管理机目录权限 700，私密文件 600。监控公有和固定证书过期，轮换固定证书时同步更新管理机信任副本与控制配置后重新密封。

## 3. Nginx 和端口

专用主机示例需要支持 `http2 on` 的 Nginx。已有默认 443 或同名限流区时先合并，不要覆盖现网配置。`fleet-nginx.conf` 里的公网 IP 和证书路径均需核对。

```bash
scp fleet-location.conf "$HOST:/opt/iphone-cloud/dashboard/"
scp zz-iphone-cloud.conf "$HOST:/etc/nginx/conf.d/"
sed "s/192\.0\.2\.10/$IP/g" fleet-nginx.conf | ssh "$HOST" 'cat >/etc/nginx/conf.d/fleet.conf'
ssh "$HOST" 'nginx -t && systemctl reload nginx'
curl --fail "https://$IP:18868/fleet/" >/dev/null
python client.py
```

- 公网只需控制面的 TCP 18868、443 和已有受限 SSH 管理入口。WebRTC 另需 TCP/UDP 8189。原生 WSS 复用 18868。
- `/fleet/` 代理时要去除前缀，保留原始 Host（含端口）和 WebSocket Upgrade。`/v1/` 通过独立虚拟主机代理给回环 19096。禁止将 17461、19096、8889、9997 或手机 9096 暴露到公网。
- 用本机私密文件 `~/.config/iphone-cloud/访问密钥.txt` 在浏览器登录。首次可看见离线设备。`python client.py` 只检查管理机到中继，最终以真机状态和画面验收。

文件传输复用上述端口。确认只有 `/fleet/transfer` 使用 400k 的请求体上限，且外层代理允许该大小。手机端由 upload 自动打包。已有站点请看[升级文件传输](operations.md#升级文件传输)。

## 4. 激活 AScript 并接入第一台 iPhone

1. 只在本人有权管理的手机和可信隔离 Wi-Fi 上进行。核对手机型号、系统和设备 ID。首次可用 USB 连接管理机，机主解锁并确认信任。保留 VPN、密码、蓝牙和锁屏偏好。需要常亮时由机主选择「设置 → 显示与亮度 → 自动锁定 → 永不」，需考虑耗电和他人接触设备的风险。
2. 按 [AScript iOS 安装说明](https://www.ascript.cn/docs/ios/download/app/) 选择适用的官方分发方式，核实签名和资格。按 [Agent 激活步骤](https://www.ascript.cn/docs/ios/download/wda-mode/) 准备匹配的开发者镜像。如系统要求，由本人开启开发者模式、确认重启并解锁确认。新系统按对应版本准备，不能照搬旧镜像或签名。系统授权和密码均由机主处理。
3. 启动 AScript，允许需要的本地网络访问，确认 Agent 就绪。使用 Wi-Fi 详情显示的真实局域网地址，避开 VPN 虚拟接口。只在可信局域网临时启用开发服务。当前上传工具依赖局域网 9096，遇到额外认证时请接入已有认证，不关闭安全措施。
4. 以下例子使用设备 `phone-01` 和局域网占位地址。先将 `LAN` 改为实机地址。确认没有其他工程运行，`tls` 用无效凭据探测，返回 HTTP 401 表示通过 TLS 到达中继。若失败先查 443 默认公信证书及 Host 路由，不跳过证书校验。

```bash
LAN=192.168.1.100
python onboard.py inspect phone-01 "$LAN"
python enroll.py phone-01 "$LAN" tls
python enroll.py phone-01 "$LAN" upload
# 将最后一项换为上一步输出的随机工程名，也可以直接在手机上运行
python enroll.py phone-01 "$LAN" start CodexCloud_XXXXXXXX
python onboard.py verify phone-01
```

5. 工程包含该设备的秘密，只在本机生成并传给目标设备。设备在线后可拔掉 USB。更换 Wi-Fi 或使用热点后重复 `verify`，结合截图和无害的操作验收。普通 AScript 通道不需要蓝牙。手机重启可能需临时重接 USB 恢复激活，优先启动原工程。

## 5. 可选组件

- **设备接入版** 请一并部署当前版本的 relay.py、iphone-cloud.service、invitations.py 和控制台。确认中继私有数据库可持久化。见 [Fleet Join](fleet-join.md)。不要反代 /internal/enroll。


- **普通 AI 客户端** 直接按 [README](../README.md#把手机接给本地-ai) 从网页授权。无需安装服务器依赖。
- **管理机全设备 MCP** 在虚拟环境执行 `codex mcp add iphone-cloud -- "$(command -v python)" -B "$PWD/mcp_server.py"`。先用 `codex mcp get iphone-cloud` 查重。此入口可控制全部已配置设备，勿分发控制配置。
- **管理机网页和规划器** 需要 Mac 上可运行的已登录 Codex。分别运行 `python dashboard.py` 和 `python ai_worker.py`，或核对 `install-local.py` 后执行 `python install-local.py` 注册两个用户 LaunchAgent。保持项目目录和虚拟环境位置不变。前者仅监听 `127.0.0.1:17461`，后者主动接收规划请求。测试时用「检查设备状态」，先看计划再确认。
- **WebRTC** 在服务器 `/opt/iphone-cloud/media/` 安装与服务器架构相符的 [MediaMTX v1.23.0](https://github.com/bluenviron/mediamtx/releases/tag/v1.23.0) 官方可执行文件为 `mediamtx`，核对上游校验值。上传 `mediamtx.yml`、`encoder-requirements.lock` 和 `fleet-media.service`。将 yml 中的示例 IP 改成自己的 IP，保持 API 与 WHIP 回环监听。执行以下服务器命令。AScript 转码改善传输，不改变手机截图源的速度。外部 WHIP 发布需额外的兼容应用和用户确认广播。

```bash
cd /opt/iphone-cloud/media
chmod 755 mediamtx
chmod 644 mediamtx.yml
python3.11 -m venv rtc-test
rtc-test/bin/pip install -r encoder-requirements.lock
install -m644 fleet-media.service /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now fleet-media
```

- **近场原生投屏与拖动** 见 [Mac 原生网关](native.md)。该功能与普通云端 AScript 控制独立。
