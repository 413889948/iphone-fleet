# Fleet USB · 在管理 Mac 上恢复云控

适用于已接入 Fleet、已信任这台 Mac 的 iOS 16.7.x iPhone。工具使用系统 USB 服务和本机已有管理凭据。首次安装 AScript、信任、开发者模式、系统授权和每台手机的专属工程仍需按[部署手册](deploy.md#4-激活-ascript-并接入第一台-iphone)完成。其他 iOS 版本会停在版本检查，尤其不要把经典镜像用于 iOS 17 或更高版本。

## 日常操作

1. 在 Mac 打开 **Fleet USB**。如果依赖和镜像存放在移动盘，先接入原盘并确认磁盘来源。应用只在窗口打开时监听 USB，不安装登录项。
2. 用数据线插入并解锁已登记的手机，可一次连接多台。开机后先用密码解锁。手机如提示 XCTest、信任或自动化权限，机主本人在手机确认。VPN、Wi-Fi 和蓝牙保持原样。
3. 等待对应设备出现 **已收到真机回执** 再拔线。绿色表示本次验证成功。WSS 为实时通道，HTTPS 轮询表示已恢复但在降级运行。继续保留手机上的 AScript 工程。
4. 已经连着的设备在应用打开时也会检查一次。若先插线后解锁、网络暂不可用或系统授权较慢，处理提示后点 **重新检查**。按钮检查所有已连接且上一轮已结束的登记设备，不重启运行中的工程。关闭窗口只停止 Mac 监听。

状态是本次恢复的结果。持续在线状态请看云控台，或通过已授权的 MCP 调用 `iphone_list` 和指定 ID 的 `iphone_status`。本工具不通过 MCP 激活手机，也无需打开云端入站端口。

## 在另一台管理 Mac 安装

需要 macOS 13+、带 Swift 编译器及 macOS SDK 的命令行工具、Python 3.12 及[管理机配置](deploy.md)。应用使用本地临时签名，依赖本机源码和 Python 环境，不要把编译后的应用直接分发。示例在仓库根目录运行。

```bash
python3.12 -m venv .venv-usb
source .venv-usb/bin/activate
python -m pip install 'pymobiledevice3==11.84.0' aiohttp cryptography
python -B -m unittest -q test_fleet_usb
PYTHON="$VIRTUAL_ENV/bin/python" bash mac/build.sh
```

构建会在 `~/Applications/Fleet USB.app` 安装窗口程序。升级前退出旧窗口，构建脚本为上版保留一个 `.previous` 备份。若把可信依赖单独放在外部目录，构建时设置相同的 `PYTHONPATH` 和 `FLEET_USB_MODULES` 为绝对路径列表。移动源码或 Python 位置后需要重建。源码和依赖必须受管理机所有者控制。

## 每台手机只登记一次

先按[新增手机](operations.md)完成独立的云端身份和工程安装。核实工程属于该设备，记录其实际名称。退出 Fleet USB，登记时只插当前一台手机。准备来自可信渠道、与设备匹配的 `DeveloperDiskImage.dmg` 及 `DeveloperDiskImage.dmg.signature`。先独立核实两份文件的 SHA-256，切勿直接信任下载文件自报的值。将下列示例参数替换为自己的值。

```bash
python -B fleet_usb.py register phone-01 CodexCloud_XXXXXXXX /path/to/16.7 \
  '<镜像 SHA-256>' '<签名文件 SHA-256>'
open "$HOME/Applications/Fleet USB.app"
```

登记只将 USB 标识的摘要、设备 ID、工程名、机型、精确系统版本、镜像位置和摘要写入本机 `~/.config/iphone-cloud/usb-recovery.json`，文件权限为 600。不要提交或分享该文件。不会创建云端凭据、下载工程或更改手机。登记关系由机主核对，程序拒绝重复 ID、重复 USB 标识和重复工程名。系统版本或工程更换时请核实后先移除旧登记，再登记新版本。

退出窗口后也可用 CLI。退出码为零表示目标全部验证通过。命令行和图形界面共用进程锁，避免两次启动。

```bash
python -B fleet_usb.py once phone-01    # 仅恢复指定的已登记设备
python -B fleet_usb.py once             # 检查全部 USB 设备，陌生设备只提示
python -B fleet_usb.py forget phone-01  # 仅移除本机自动恢复登记
```

## 恢复过程和边界

- 每两秒枚举本机 USB 连接，按设备并行处理。拔线取消该连接的后续步骤。重新接入再次检查。发往手机的请求可能已经执行，重新启动前会读取运行状态。
- 只对登记设备检查配对、机型、系统、开发者模式及 AScript 安装。镜像未挂载时才校验并挂载，随后读回挂载状态。镜像就绪并不保证 Agent 可用。
- 通过 USB 访问该机的 AScript 设备服务。需要时通过 Instruments 打开 AScript，不强退现有应用。等待 Agent 就绪，空闲时只发一次启动原工程的请求。发现其他工程或未知状态时停止。已有工程不需要重新上传。
- 管理端通过现有加密链路请求实时状态，核对请求 ID、设备 ID、系统版本、尺寸与解锁状态。激活成功但网络不通时只提示检查网络，保留 VPN，不重发密钥。服务受认证保护时请使用其原有授权流程，不关闭认证。
- 请在可信网络中使用，禁止把 AScript 的 9096 端口暴露到公网。本工具不做网段扫描，不操作路由，不读取屏幕、相册或剪贴板。
- 已有镜像时的恢复和重复检查可在单台设备上验证。多机隔离、镜像缺失与校验失败有模拟测试，仍应对每种硬件、系统版本做现场验收。重启测试会中断连接，请先征得机主同意。

参考 [AScript 官方 Agent 激活流程](https://www.ascript.cn/docs/ios/download/wda-mode/) 与 [pymobiledevice3](https://github.com/doronz88/pymobiledevice3)。
