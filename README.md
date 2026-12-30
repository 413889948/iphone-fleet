# Fleet · iPhone 云控台

在浏览器里看多台已授权 iPhone 的状态和画面，手动点击、滑动，或让本地 AI 通过 **MCP** 操作指定手机。手机运行可见的 AScript 工程，主动连出到自己的服务器。日常跨网控制可拔掉 USB、关闭蓝牙并保留 VPN。

| 你要做什么 | 从哪里开始 |
| --- | --- |
| 已有控制台，给另一台电脑的 AI 接手机 | [复制 MCP 指令](#把手机接给本地-ai) |
| 给多台手机发送素材、文档或文字 | [文件传输](#文件传输) |
| 首次部署自己的服务 | [服务器和第一台手机](docs/deploy.md) |
| 新增手机、重启恢复、升级或撤销 | [运维手册](docs/operations.md) |
| 请远端协助者用邀请码接入多台手机 | [Fleet Join 安装、审核、撤销](docs/fleet-join.md) |
| Mac 插线自动恢复已登记手机 | [Fleet USB 安装与登记](docs/mac-usb.md) |
| 在附近的 Mac 上使用原生投屏和蓝牙拖动 | [实验性原生通道](docs/native.md) |

公开仓库提供代码、示例配置和 [Codex Skill](skill/iphone-fleet/SKILL.md)。每位机主自建服务、自行管理密钥。仓库本身不提供可登录的手机或公共控制服务。

## 邀请远端朋友接入手机

在公网管理台选择 **设备接入 → 生成邀请码**，可设置 1–32 台及 30 分钟、2 小时或 24 小时有效期。点 **复制地址**，将 Fleet Join 安装包、校验值、服务器地址和邀请码私下交付。协助者输入 `IPv4:端口`，点击 **识别设备**，勾选经机主同意的手机并提交。管理员逐台核对申请编号后批准，接入版通过 USB 写入专属工程并验证云端回执。朋友无需管理员密钥，不能使用接入凭据查看设备列表或控制其他手机。恢复使用原服务器地址（含端口） 和同一 Mac 账号，不用重新输入邀请码。

Fleet Join 1.3 内置六步图文向导和 AScript 官方安装页二维码。插线后自动检查设备，可先点 **仅激活** 在本地准备 Agent。首次接入只需要填写 **服务器地址** 和 **邀请码**。邀请码限制可提交的申请数量和有效期，不授予控制权限。同一安装包可用于多个站点，检测后在本机记住最近的地址。勾选手机并取得机主同意后点 **一键激活并接入**。机主须亲自确认系统授权。可选插线自动恢复仅对已成功接入并单独授权的登记生效。审核通过后，客户端通过已验证的 HTTPS 连接自动获取备用通道的证书验证名称。请先升级云控台。当前支持 Apple 芯片 Mac 与已安装 AScript 的 iOS 16.7.x 手机。管理版与接入版各自保留独立的本机登记。见 [部署和使用说明](docs/fleet-join.md)。

## Mac 一键恢复

已登记的 iOS 16.7.x 手机重启后，打开 **Fleet USB**，插线并解锁。应用逐台检查配对和镜像，按需挂载、打开 AScript，等待 Agent 就绪，恢复各自的原工程。看到真机回执后可以拔线。支持一次接入多台，陌生设备只提示，其他脚本不会被停止。窗口关闭后停止监听。首次使用须在管理 Mac 上逐台登记，系统信任和密码由机主确认。详见[安装、验证和故障恢复](docs/mac-usb.md)。

## 把手机接给本地 AI

1. 打开自己部署的 `https://公网IP:18868/fleet/`，登录，先在设备列表选中要授权的手机。
2. 点右上角 **接入 AI → 复制 MCP 接入指令**，粘贴给具备终端权限的本地 AI。文本会带上仓库、当前站点、设备 ID 和安装步骤。只想安装操作说明时选 **只复制 Skill 安装指令**。浏览器禁止剪贴板时可展开查看并手动复制。
3. 安装程序在本机生成随机凭据，打开授权页。核对终端与网页的 **12 位请求编号**、站点和设备 ID。只有确实由你发起、三者一致时才点「确认授权此设备」。不把登录密钥或客户端凭据粘贴给 AI。安装程序每 2 秒检查一次，约 3 分钟超时。
4. 在新会话让 AI 先调用 `iphone_list`，再调用 `iphone_status`。列表只说明最近有连接。看到正确设备返回的分辨率、iOS 版本和锁屏状态，才能确认控制链路畅通。
5. 每台设备单独授权。网页 **接入 AI → 已授权的电脑** 可按设备和编号撤销。授权默认 30 天，网页登录最长 8 小时，退出网页不会撤销已授权电脑。授权包含看屏和控制权，请只给信任的电脑。

### 手动安装

从当前 GitHub 页面「Code → HTTPS」复制仓库地址，赋给环境变量 `REPO_URL`。下文设备名、服务器地址均为示例。

本地 MCP 客户端只使用 Python 3.10+ 标准库。Codex 需要已安装且可调用的 `codex` 命令。示例 IP 是文档占位符，换成自己的 HTTPS 入口和设备 ID。

```bash
git clone "$REPO_URL" iphone-fleet
cd iphone-fleet
python3 connect.py --url https://192.0.2.10:18868/fleet/ --device phone-01 --codex --skill
codex mcp get fleet-phone-01
```

- **MCP** 用本地标准输入输出传输 JSON-RPC，服务名为 `fleet-设备ID`。`connect.py` 负责安装和授权，后续由 AI 客户端按需启动 `mcp_server.py --profile …`。不要将网页网址直接填入远程 MCP URL。
- **其他 MCP 客户端** 执行同一命令，去掉 `--codex --skill`。将终端输出的 `mcpServers` 配置添加到客户端。保持项目路径稳定。配置中只有程序路径和参数，凭据存在 `~/.config/iphone-fleet/fleet-设备ID.json`。不要共享该文件。
- **Skill** 只安装操作规范。单独执行 `python3 connect.py --skill`，安装至 `$CODEX_HOME/skills/iphone-fleet`，默认 `~/.codex/skills/iphone-fleet`。已有不同内容时会停止，先对比再更新。移除 Skill 不会撤销 MCP。
- **管理机** 也可以用 `iphone-cloud` 全设备 MCP，或 `python3 control.py status phone-01` 做命令行诊断。使用 CLI 截图前请将 `FLEET_SCREEN_DIR` 指向私密目录的绝对路径。已有管理机不需要重复授权。其他电脑优先用上面的单机 MCP。
- 网页「AI 任务分配」由管理机上已登录的 Codex 规划，可能使用该账户额度。控制台访问密钥仅用于解锁。连接到其他 AI 时，模型及费用由那个 AI 客户端决定。

## 实际链路

```mermaid
flowchart LR
  A[本地 AI] -->|stdio MCP| M[mcp_server.py]
  M -->|HTTPS 单机授权| C[云端 Fleet]
  B[浏览器] -->|HTTPS / WSS| C
  C --> R[设备中继]
  P[iPhone 上的 AScript] <-->|主动连出 WSS 或 HTTPS 轮询| R
  C <-->|计划与回执| W[管理机 Codex worker]
  P -. 同网临时加密直连 .-> L[Mac 本机网页]
  I[iPhone 系统镜像] -->|AirPlay| N[附近 Mac 原生网关]
  N <-->|H.264 与手势 WSS| C
  N -->|蓝牙 HID| I
```

默认 MCP 走 AScript。已授权的新电脑只访问单设备 HTTPS 接口，管理机 MCP 使用独立的中继凭据。原生网关由机主按需启动，网页选择通道不会把手机凭据发给 AI。

## 手动控制与分配任务

| 网页通道 | 使用条件 | 拖动行为 |
| --- | --- | --- |
| 自动 | 已登录，手机在线 | 优先可解码的原生画面，失联回到 AScript |
| AScript · 截图 | 手机工程在线 | 跟随指针画轨迹，松手按起终点和时长滑一次。回到原点取消 |
| Wi-Fi 直连 | 管理机 `http://127.0.0.1:17461/`，首次协商需要云端在线 | 同网预览和输入，松手执行 |
| WebRTC | 另配 MediaMTX 和 AScript 转码，或外部 WHIP 推流 | 视频与输入分离，触控仍走 AScript |
| 原生 · AirPlay | 附近的 Mac、已确认镜像、浏览器支持 H.264 WebCodecs | 蓝牙就绪时可按住连续移动，否则松手执行。点按仍走 AScript |

轨迹是本地预览。AScript 只执行起终点直线滑动，不回放整条曲线。蓝牙在此实现中用于连续按住拖动，画面流畅度还取决于投屏、编码和网络。原生通道仅支持指定机型，实际帧率受无线环境及编码策略限制。详见[测量方法](docs/native.md#实测边界)。

多台手机可用「多屏监看」。在「AI 任务分配」中勾选目标，写明每台的任务，例如“phone-01 打开计算器并截图，phone-02 检查设备状态”。确认计划后才运行，停止只影响未派发步骤。依赖画面判断时，用 MCP 逐步观察和操作。

## 文件传输

在网页打开 **文件传输**，勾选已授权的在线手机，拖入多个文件或填写剪贴板文字。核对设备、项目和去向后点 **开始传输**。保持页面打开、手机解锁和 AScript 工程在线。各手机独立显示进度，停止后续传输不会撤销已写入的项目。在途数据仍可能送达。

| 内容 | 手机上的去向 |
| --- | --- |
| 图片、视频 | 默认保存到系统相册。首次在手机允许 AScript「仅添加照片」，若出现权限提示，只重发未保存项。无需读取相册 |
| 普通文件、取消自动存相册的媒体 | AScript 的 `Documents/Fleet`，可在「文件 → 我的 iPhone → AScript → Fleet」查找。同名文件会加前缀 |
| 文字 | 覆盖系统剪贴板，不会自动粘贴或发送。写后由手机核对，不回传原内容 |

相册支持尝试导入 PNG、JPEG、HEIC、HEIF、GIF、WebP、MP4、MOV、M4V，最终取决于 iOS 解码能力。若被拒绝，可改作普通文件保存。单文件须非空且不超过 256 MiB。每批最多 32 项，其中最多一段 UTF-8 文字，限 256 KiB。不要发送密码、验证码或私钥。

### 通过本地 AI 批量发送

先创建 MCP 所在电脑的 `~/FleetUpload`，只放本次允许发送的普通文件。可在 MCP 进程环境变量 `FLEET_UPLOAD_DIR` 指定其他专用目录。网页选择本地文件不需要这个目录。用 `iphone_list` 和 `iphone_status` 确认授权范围、解锁状态和 `transfer: 1`。下面是管理机调用 `iphone_transfer` 的参数示例。

```json
{
  "devices": ["phone-01", "phone-02"],
  "items": [
    {"kind": "image", "value": "cover.png"},
    {"kind": "video", "value": "clip.mp4"},
    {"kind": "file", "value": "guide.pdf"},
    {"kind": "text", "value": "今日素材已送达"}
  ]
}
```

同一批内容按顺序送到每台指定手机，MCP 每批最多 16 台，最多 3 台并行。网页授权的单机客户端仅能发给获准的那一台。检查每项回执，`photos`、`files`、`clipboard` 分别表示相册写入、文档落盘、剪贴板核对成功。超时先检查手机，避免重复导入。旧版本见[升级指南](docs/operations.md#升级文件传输)。

## MCP 工具

| 工具 | 用途和主要参数 |
| --- | --- |
| `iphone_list` | 列出授权范围内的设备 |
| `iphone_status` | `device`，验证在线、尺寸和锁屏状态 |
| `iphone_screen` | `device`，获取 JPEG 和原始像素尺寸 |
| `iphone_launch` | `device, bundle`，例如 `com.apple.mobiletimer` |
| `iphone_tap` | `device, points`，例如 `[[300,500]]`，最多 16 点 |
| `iphone_swipe` | `device, x1, y1, x2, y2, ms`，100–2000 毫秒 |
| `iphone_keys` | `device, text`，仅在已聚焦的普通输入框中使用 |
| `iphone_home` | `device`，回到主屏幕 |
| `iphone_upload_image` | `device, path`，图片存入相册 |
| `iphone_upload_video` | `device, path`，视频存入相册 |
| `iphone_upload_file` | `device, path`，原文件存入 AScript 文档目录 |
| `iphone_set_clipboard` | `device, text`，替换剪贴板 |
| `iphone_transfer` | `devices, items`，多机批量传输，逐项返回结果 |

用截图的物理像素定位。跨页面先重新读屏，超时先核对结果。口令、验证码、系统信任由机主处理。截图可能进入所选 AI 的上下文，请在授权前评估隐私。禁止把手机开发端口 9096 或管理机回环端口直接映射到公网。

## 维护入口

- `relay.py`、`wire.py`、`phone.py` 和 `enroll.py` 负责设备中继、封装和手机端工程。
- `dashboard.py`、`static/`、`gateway.py` 和 `web_access.py` 负责管理网页、登录与媒体。`pairing.py` 和 `connect.py` 负责客户端授权。
- `planner.py`、`plan.schema.json`、`ai_worker.py` 负责生成和校验计划。
- `native_agent.py`、`native_link.py` 和 `native/` 负责可选的 Mac 原生通道。
- [部署](docs/deploy.md) · [排查与测试](docs/operations.md) · [原生构建](docs/native.md)

本仓库不附带 AScript、Manina、开发者镜像、设备签名或第三方安装包。各依赖遵循其上游许可和分发条件。
