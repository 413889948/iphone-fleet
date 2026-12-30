# 日常维护

## Mac 自动恢复

对已部署的 iOS 16.7.x 手机，可在管理机逐台完成 [Fleet USB 本机登记](mac-usb.md)。日常恢复打开应用并接线解锁即可。升级手机工程后同步更新本机登记，避免启动旧版本。撤销设备时也要移除本机自动恢复登记。

## 邀请接入

远端协助者使用 [Fleet Join](fleet-join.md) 批量申请，管理员逐台审批。动态 ID 不要再走下面的静态 prepare/publish 流程。停用邀请不会撤销已批准设备。撤销前先结束相关任务、停掉画面和手机上的工程。

## 新增手机

每台实体手机只使用一个独立 ID，不能复制已注入凭据的工程。先按[首次部署](deploy.md#4-激活-ascript-并接入第一台-iphone)完成激活，再在管理 Mac 上的项目目录操作。先等所有手动操作、AI 任务和视频会话结束。将示例地址换为机主已核实的同网地址。

```bash
ID=phone-02
LAN=192.168.1.101
python onboard.py inspect "$ID" "$LAN"
python onboard.py prepare "$ID" "$LAN"
python onboard.py publish "$ID"
python enroll.py "$ID" "$LAN" tls
python enroll.py "$ID" "$LAN" upload
# 用 upload 输出的本机工程名替代占位符
python enroll.py "$ID" "$LAN" start CodexCloud_XXXXXXXX
python onboard.py verify "$ID"
```

`inspect` 检查直连网卡、应用身份、Agent 和工程状态。`prepare` 在管理机的 `~/.config/iphone-cloud/pending/设备ID` 暂存新配置，保留旧设备身份。`publish` 使用 SSH，检查本机与服务器摘要、运行中的任务和 MediaMTX 会话，备份并更新中继摘要及密封配置，重启两个服务，成功后再更新本机。检查媒体状态要求安装 MediaMTX。若未安装，先确认没有活动任务，备份并按首次部署的 `provision.py 新ID`、`seal_config.py`、上传 relay.json、重启 iphone-cloud、`bash push-panel.sh` 流程人工更新。更新会令网页会话失效，手机工程自行重连。

若连接中断，先核对本地 pending、服务状态和部署版本。不要重新生成同一设备凭据。已有设备用 `verify` 或 `python control.py status 设备ID` 恢复验证。机主单独记录设备 ID、系统版本、工程名、激活方式、测试结果和改过的设置，不把私密资料写进公开仓库。

## 排查顺序

| 现象 | 检查 |
| --- | --- |
| 列表在线，操作没有回执 | 暂停其他页面监看，确认解锁、Agent 就绪、该机工程仍在运行。请求超时先查当前画面，避免重复操作 |
| 换网或重启后离线 | 等待 WSS 重连和 HTTPS 轮询。先保持原 VPN，查时间、路由、证书、18868 与 443。手机重启后按系统版本恢复开发镜像并启动原工程 |
| 刷新要求登录 | 同标签会话在 sessionStorage，最长 8 小时。标签关闭、服务重启、主动退出或会话失效后重新登录 |
| 新电脑 MCP 返回 401 / 403 / 409 | 依次查授权是否过期或撤销、设备范围、任务占用或未知回执。授权窗口超时重新运行 connect.py |
| 网页 AI 离线 | 确认管理机在线、Codex 已登录，ai_worker 正常，worker.key 与服务器摘要匹配。手动控制和 MCP 不依赖规划器 |
| 蓝牙可用但画面卡顿 | 先看当前通道，再分开测 AirPlay 接收、Mac 编码和浏览器绘制。切回 AScript 可独立验证控制 |
| 原生画面中断 | 确认机型、竖屏、手机靠近 Mac 和系统镜像是否仍在。失联后不重放拖动；使用自动或手动选 AScript |

## 更新、停止和撤销

- 上线前检查服务器 `systemctl is-active iphone-cloud fleet-dashboard fleet-media`，备份代码、站点设置、密封配置、摘要与状态库。面板部署用 `bash push-panel.sh`，只上传面板及密封配置，不更新 Nginx、中继、MediaMTX 或手机工程。若使用容器反向代理，请保留现网的私网绑定和白名单。不要直接用示例配置替换现网。
- 回滚时恢复匹配的代码和配置，再重启相关服务。若凭据曾经泄露，优先轮换，不能通过回滚使已泄露的凭据重新有效。
- 网页「接入 AI」可以撤销某台电脑。撤销后清理对应的 `codex mcp remove fleet-设备ID` 注册和该机的授权文件。客户端凭据默认有效 30 天。已发到手机的操作无法撤回。轮换网页密钥时，应检查历史客户端授权并按需撤销。
- 停止某台手机的 AScript 可见工程可断开该机。永久移除还需同步管理配置、摘要、密封配置和对应的客户端授权。原生镜像在 iPhone 控制中心单独停止。不要把网页退出视为系统停止投屏。
- 控制台数据库保存任务摘要及授权记录，保护服务器与备份。设备命令由设备密钥封装，服务器上的面板可在授权后处理明文结果，原生视频也经服务器转发。只使用信任的主机。注意截图和任务内容可能暴露敏感信息。

## 升级文件传输

1. 核对所有设备空闲，备份当前服务、反向代理配置和本机工程记录。更新管理机和 MCP 客户端源码，保留现有站点、密钥及设备身份。按[部署手册](deploy.md)设置 `HOST`。用 `scp relay.py "$HOST:/opt/iphone-cloud/"` 更新中继，确保服务可读，然后执行 `ssh "$HOST" 'systemctl restart iphone-cloud && systemctl is-active iphone-cloud'`。新版允许最大 600000 字符的加密命令。
2. 从 `fleet-location.conf` 合并精确路径 `/fleet/transfer`，仅此处放宽到 400k，保留私网上游、认证和其他路径的 25k 限制。测试 Nginx 配置后重载。运行 `bash push-panel.sh`，本地也运行面板时同步重启。刷新网页，必要时重新登录。
3. 每台旧手机回到管理机所在的可信局域网。确认 AScript Agent 已激活，核对 ID、地址及当前工程，保留并停止对应旧工程。用本页的 `enroll.py` 命令依次执行 tls、upload、start，使用本次返回的工程名。无需重新 prepare 或 publish。新工程已包含 `phone_transfer.py`。出现问题时停止新工程，单独恢复原工程。
4. 重启 MCP 客户端并新开会话，应有 13 个工具。已有 Skill 先对比并合并更新，再按 README 安装。逐机确认 `iphone_status` 返回 `transfer: 1`。先用非敏感的小文件核对保存结果，按需由机主确认添加照片权限。

网页与单设备 MCP 经 HTTPS 面板转发，管理机 MCP 可直接走中继。只在可信服务器部署，避免记录请求体。每块 256 KiB，校验顺序和 SHA-256。大文件耗时受往返延迟和带宽影响。中断后不自动续传，运行中的手机工程每分钟清理超过 10 分钟未更新的临时片段。

遇到 413 先查精确路径及上游代理的请求体限制。`update_agent` 检查手机工程版本，`invalid_source` 检查 MCP 待发目录和文件类型，`photo_permission` 检查仅添加照片权限，`photo_rejected` 检查编码或改存文件。`unconfirmed` 和 `clipboard_unconfirmed` 需要先核实手机结果，避免重复发送。

## 回归测试

在管理机虚拟环境执行。离线测试使用临时目录，不对真实设备发命令。

```bash
python test_relay.py
python test_ws.py
python test_pairing.py
python test_transfer.py
```

已部署环境需要本机 Chrome 与 Python Playwright。指定可写临时目录供浏览器缓存使用。以下测试使用本机已配置的站点，确认是自己的服务器后运行。`test_pair_flow.py` 创建一个短暂的测试授权，检查两条复制文本、设备范围和真机只读状态，最后撤销。使用浏览器剪贴板替身，避免覆盖系统剪贴板。`test_gestures.py` 用本地网页和模拟操作检查轨迹、松手、取消和点按。

```bash
python -m pip install playwright
export TMPDIR=/path/to/writable/tmp
export FLEET_URL="$(python -c 'from site_config import ORIGIN;print(ORIGIN)')/fleet/"
export FLEET_DEVICE=phone-01
python test_access.py
python test_refresh.py
python test_pair_flow.py
python test_gestures.py
python test_transfer_web.py
```

`test_transfer_web.py` 默认使用本机 17461 面板，模拟两台在线、一台离线及取消。仅在机主明确授权写入后进行真机验收，预先设置 `FLEET_UPLOAD_DIR` 和 `FLEET_DEVICE`。`test_transfer_web.py --live` 会发送该目录的 `Fleet-web.png`、`Fleet-web.mp4`、`Fleet-web.txt` 并覆盖手机剪贴板。`test_pair_flow.py --transfer` 会用临时授权发送 `Fleet-scope.txt`。手机会保留成功写入的样本。

真实原生验证脚本见[原生手册](native.md)。清理测试会话，不保存包含机主信息的画面。
