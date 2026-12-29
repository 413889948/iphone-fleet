# 实验性原生通道

原生通道的机型校验支持 iPhone10,3 和 iPhone10,6，要求竖屏 1125 × 2436。启用前在管理机及服务器的 `site.json` 设置相同的 `native_device`，填入已登记的目标 ID，重启面板。多设备管理、跨网控制和 MCP 通过 AScript 工作。不能把同一个蓝牙指针同时分给多台手机。本通道需在手机附近放一台 Mac，远端浏览器可通过云端查看和操作。

- 画面由系统屏幕镜像经 AWDL 发送，独立接收器核对来源 IPv6、一次性码及机型，Mac 用 PyAV 解码和重新编码为 H.264。前端 WebCodecs 按需播放二进制 WebSocket 帧。此通道与 MediaMTX 互相独立。
- 蓝牙输入由 Mac 的 Manina 提供。这里只把拖动分解为定位、按下、移动和释放。点按、应用启动、文字、主屏幕及 MCP 继续使用 AScript。蓝牙未连接时使用松手滑动。
- 只在独占且已核对的 Mac 和 iPhone 组合上启用。Manina 的输入订阅状态无法单独证明订阅者身份，使用前先确认没有其他手机连接它。相对指针有加速度和边缘误差，不能用于关键操作。长拖有自动释放保护，失焦或切换通道时取消。
- Mac 网关主动连接本机和公网面板，复用受保护的 worker 凭据。网页令牌和网关身份分开校验。不暴露 Manina 本机接口，不把 9096 映射到公网。浏览器停止观看后仍需本人停止 iOS 镜像。

## 从源码构建接收器

构建参考环境为 macOS Apple Silicon、Python 3.12、Command Line Tools、libplist 2.9.1、OpenSSL 3.5.10 和 PyAV 19.1.0。通过 [Manina](https://github.com/Manina-AI/manina) 安装 0.2.60，保留其本机服务与蓝牙能力。单独构建实验接收器，勿替换已安装的原版程序。

在有足够空间的工作盘上设置一个全新目录 `WORK`。用可信来源准备依赖，核实版本和许可。示例使用 Homebrew 提供的静态库。构建目录内的 `current` 为 [UxPlay](https://github.com/FDH2/UxPlay/tree/026f9ba0a59d41002958e32f594c50d4be12c687)，上一级 `src` 为 [Manina 固定版本](https://github.com/Manina-AI/manina/tree/e826acd8690e274ebd8e27a9565d891167d8027a)。

```bash
PROJECT="$PWD"
WORK="/path/to/fresh-build"
mkdir -p "$WORK/build" "$WORK/tmp"
export TMPDIR="$WORK/tmp" PIP_CACHE_DIR="$WORK/pip-cache"
git clone https://github.com/Manina-AI/manina.git "$WORK/src"
git -C "$WORK/src" checkout --detach e826acd8690e274ebd8e27a9565d891167d8027a
git clone https://github.com/FDH2/UxPlay.git "$WORK/build/current"
git -C "$WORK/build/current" checkout --detach 026f9ba0a59d41002958e32f594c50d4be12c687
cd "$WORK/build"
ln -s "$(brew --prefix openssl@3)" openssl@3
ln -s "$(brew --prefix libplist)" libplist
bash "$PROJECT/native/build.sh"
python3 -m pip install --target video-lib av==19.1.0
```

`native/build.sh` 核对 Manina 接收器源码并应用上游 peer.patch 中的两处来源检查，`adapt.py` 启用 AWDL 限制、临时授权和系统 PIN 对话框，并禁用接收器的临时 GOP 文件。上游项目、生成的接收器及其修改应遵守相应 GPL 等许可。此仓库不发布第三方二进制。

## 连接和验证

1. 手机与管理 Mac 同一可信 Wi-Fi，保留原 VPN，建议拔掉手机 USB 以免 AirPlay 选错接口。手机近距离、解锁并保持 AScript 工程在线。Mac 需要本机管理配置和 `worker.key`。本机面板和公网面板分别可用。
2. 若需要连续拖动，在 Mac 运行 `manina iphone pair`，允许蓝牙。机主在手机「辅助功能 → 触控 → 辅助触控 → 设备 → 蓝牙设备」核对自己的 Mac，出现配对码时两端由本人确认。旧配对可先重连，勿直接忽略设备。保持原跟踪速度和缩放，先用秒表校准。如果不使用蓝牙，选择普通 AScript 或原生画面下的松手滑动。
3. 核对编译输出和程序来源后，将构建时记录的 SHA-256 作为本次允许的接收器版本。不要在每次启动时从未经核对的文件直接生成信任值。

```bash
cd "$PROJECT"
export FLEET_RECEIVER_SHA256='替换为已核对的构建摘要'
python3 -B native_agent.py "$WORK/build"
```

4. iPhone 控制中心 → 屏幕镜像 → **Fleet Air**。在手机输入 Mac「Fleet Air · AirPlay」窗口的一次性码。不要把码发送给 AI。看到 `decoded`、`accepted True`、`model True` 才算收到可信视频。网页选「自动」或「原生 · AirPlay」，确认出现实际画面和当前输入模式。
5. 机主在场、确认是无数据的数字秒表页后，可运行 `FLEET_URL=https://自己的IP:18868/fleet/ python test_native_live.py` 测 15.1 秒。加 `--drag` 会真实按下和回拖，仅在已校准、秒表静止且确认目标正确时使用。测试需要 Chrome、Playwright、可写的 TMPDIR 和管理机凭据。
6. 结束时在手机停止屏幕镜像，确认网页回退 AScript。接收器随镜像结束退出，必要时用 Ctrl+C 停止。临时会话时限 4 小时。重连需重新启动，AWDL 地址会变化。不要把旧码、地址或其他手机的配对记录复用。

## 实测边界

不要用接收端解码速度推算浏览器帧率。让手机显示无隐私信息的动态秒表，分别记录网关解码帧数、接收间隔和浏览器绘制帧数。再在同网入口与公网入口使用相同测试时长比较。网关采样最新帧，成批到达的画面可能合并，静态画面也可能有重复帧。要测触控到显示的延迟，需要将实际输入与屏幕内容的对应变化单独对齐。
