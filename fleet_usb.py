"""Opt-in USB recovery on a Fleet management Mac. Keep device identifiers private."""
import argparse
import asyncio
import fcntl
import hashlib
import http.client
import json
import logging
import os
from pathlib import Path
import re
import sys
import tempfile

ROOT = Path.home() / ".config/iphone-cloud"
FILE = ROOT / "usb-recovery.json"
APP = "com.aojoy.ascript.ios"
MUX = "/var/run/usbmuxd"
PROJECT = re.compile(r"CodexCloud_[a-f0-9]{8}")
DEVICE = re.compile(r"[a-z0-9][a-z0-9_-]{0,47}")


class Stop(Exception):
    """A fixed, display-safe recovery hint."""


def require(ok, message):
    if not ok:
        raise Stop(message)


def fingerprint(d):
    return hashlib.sha256(d.serial.encode()).hexdigest()


def hashes(folder):
    paths = [folder / ("DeveloperDiskImage.dmg" + ext) for ext in ("", ".signature")]
    return paths, [hashlib.sha256(p.read_bytes()).hexdigest() for p in paths]


def records():
    data = json.loads(FILE.read_text()) if FILE.exists() else {}
    ids, projects = set(), set()
    for key, item in data.items():
        name, project = item["id"], item["project"]
        require(re.fullmatch("[a-f0-9]{64}", key) and DEVICE.fullmatch(name)
                and PROJECT.fullmatch(project) and name not in ids and project not in projects,
                "USB 登记冲突，请检查本机配置")
        ids.add(name)
        projects.add(project)
    return data


def save(data):
    with tempfile.NamedTemporaryFile("w", dir=ROOT, delete=False) as f:
        json.dump(data, f, indent=2)
        f.flush()
        os.fsync(f.fileno())
    os.replace(f.name, FILE)


async def devices():
    from pymobiledevice3.usbmux import list_devices
    items = await asyncio.wait_for(list_devices(usbmux_address=MUX), 5)
    return {fingerprint(d): d for d in items if d.connection_type == "USB" and d.serial}


async def connect(d):
    from pymobiledevice3.lockdown import create_using_usbmux
    return await create_using_usbmux(serial=d.serial, connection_type="USB",
                                      usbmux_address=MUX, autopair=False)


def identify(ld, d):
    require(ld.paired and ld.udid == d.serial, "请解锁手机并在 Finder 确认信任，再重试")
    model = ld.all_values["ProductType"]
    version = ld.product_version
    require(model.startswith("iPhone") and re.fullmatch(r"16[.]7(?:[.]\d+)?", version),
            "仅支持 iOS 16.7.x 的 iPhone，请按对应系统手动激活")
    return model, version


async def register(args):
    import client
    entries = records()
    require(DEVICE.fullmatch(args.device) and args.device in client.config()["devices"],
            "请先按部署手册登记此 Fleet ID")
    require(PROJECT.fullmatch(args.project), "请指定该机现有的云控工程名")
    attached = await devices()
    require(len(attached) == 1, "首次登记请只连接一台已核对的 iPhone")
    key, d = next(iter(attached.items()))
    require(key not in entries and all(x["id"] != args.device and x["project"] != args.project
                                       for x in entries.values()), "已登记，请勿重复绑定")
    async with await connect(d) as ld:
        model, version = identify(ld, d)
    folder = args.image_dir.resolve(strict=True)
    _, actual = hashes(folder)
    require(actual == [args.dmg_sha256, args.signature_sha256], "镜像或签名摘要不匹配")
    entries[key] = dict(id=args.device, project=args.project, model=model, version=version,
                        folder=str(folder), hashes=actual)
    save(entries)
    print("已在本机登记", args.device, model, version)


async def mount(ld, item, notify):
    from pymobiledevice3.services.mobile_image_mounter import DeveloperDiskImageMounter
    async with DeveloperDiskImageMounter(ld) as m:
        if await m.is_image_mounted("Developer"):
            notify("开发者镜像已挂载")
            return
        notify("正在校验并挂载开发者镜像")
        try:
            paths, actual = await asyncio.to_thread(hashes, Path(item["folder"]))
        except OSError:
            raise Stop("请接入存有开发者镜像的磁盘，再重试")
        require(actual == item["hashes"], "镜像或签名已变化，已停止")
        await m.mount(*paths)
        require(await m.is_image_mounted("Developer"), "挂载未确认，请检查镜像与系统版本")
        notify("开发者镜像挂载成功")


async def foreground(ld):
    from pymobiledevice3.services.dvt.instruments.dvt_provider import DvtProvider
    from pymobiledevice3.services.dvt.instruments.process_control import ProcessControl
    async with DvtProvider(ld) as provider, ProcessControl(provider) as process:
        await process.launch(APP, kill_existing=False)


def exchange(sock, path):
    with sock:
        sock.settimeout(4)
        conn = http.client.HTTPConnection("localhost", 9096, timeout=4)
        conn.sock = sock
        try:
            conn.request("POST" if path == "status" else "GET", "/api/" + path, b"",
                         {"Content-Type": "application/x-www-form-urlencoded"})
            r = conn.getresponse()
            require(r.status == 200, "AScript 拒绝访问，请检查设备服务和已有认证")
            obj = json.loads(r.read(200000))
            require(obj.get("code") == 1, "AScript 拒绝请求，请检查授权和工程")
            return obj.get("data")
        finally:
            conn.close()


async def request(d, path="status"):
    sock = await asyncio.wait_for(d.connect(9096, usbmux_address=MUX), 4)
    return await asyncio.to_thread(exchange, sock, path)


async def probe(d):
    from pymobiledevice3.exceptions import ConnectionFailedError
    try:
        return await request(d)
    except (ConnectionFailedError, OSError, http.client.HTTPException):
        return None


def running(state, project):
    require(state["app"]["package"] == APP, "应用身份不符")
    runtime = state["runtime"]
    if runtime["is_script_running"] is True:
        require((runtime.get("current_script") or {}).get("name") == project,
                "已有其他或未知工程运行，未停止或覆盖")
        return True
    require(runtime["is_script_running"] is False, "无法确认工程状态")
    return False


async def start(d, ld, project, notify):
    state = await probe(d)
    for i in range(31):
        if state:
            active = running(state, project)
            require(state["run_mode"]["code"] == "agent", "请在 AScript 选择 Agent 模式")
            if state["automation"]["ready"] is True:
                if active:
                    notify("原工程已运行，跳过启动")
                else:
                    notify("Agent 已就绪，正在启动原工程")
                    try:
                        await request(d, "module/run?name=" + project)
                    except Stop:
                        raise
                    except Exception:
                        notify("启动回执未知，仅检查云端，不重复发送")
                return
        if i == 0:
            notify("正在打开 AScript，请解锁并确认可能的系统提示")
            await foreground(ld)
        elif i == 4:
            notify("等待 Agent，请在手机确认授权并检查 AScript 设备服务")
        await asyncio.sleep(2)
        state = await probe(d)
    raise Stop("未就绪，请检查解锁、XCTest 授权和 AScript 设备服务")


async def verify(item, notify):
    import client
    name = item["id"]
    notify("正在等待云端真机回执")
    message = "仍未上线，请检查手机网络及原工程"
    for i in range(10):
        if i:
            await asyncio.sleep(2)
        try:
            live = (await asyncio.to_thread(client.command, "list")).get(name, {})
            if not live.get("online") or live.get("busy") or not live.get("waiting"):
                continue
            reply = await asyncio.to_thread(client.command, "status", name)
            require(reply.get("version") == item["version"] and reply.get("width", 0) > 0
                    and reply.get("height", 0) > 0, "真机回执与登记不符，请核对设备")
            require(reply.get("locked") is False, "已连接，请解锁后重试")
            return ("WSS" if live.get("transport") == "wss" else "HTTPS 轮询") + " · 已收到真机回执"
        except Stop:
            raise
        except Exception:
            message = "云端验证失败，请检查管理机网络与凭据"
    raise Stop(message)


async def recover(d, item, notify):
    import client
    from pymobiledevice3.services.installation_proxy import InstallationProxyService
    require(item["id"] in client.config()["devices"], "管理机缺少此设备配置")
    notify("正在检查 USB 信任与开发者模式")
    async with await wait_for_unlock(d, notify) as ld:
        require(identify(ld, d) == (item["model"], item["version"]),
                "机型或系统版本已变，请核对后重新登记")
        require(await ld.get_developer_mode_status(), "请在手机上确认开发者模式")
        async with InstallationProxyService(ld) as ip:
            require(APP in await ip.get_apps(bundle_identifiers=[APP]), "请先安装 AScript")
        await mount(ld, item, notify)
        await start(d, ld, item["project"], notify)
    return await verify(item, notify)


async def wait_for_unlock(d, report):
    from pymobiledevice3.exceptions import PasswordRequiredError, NotPairedError
    for turn in range(31):
        try:
            ld = await connect(d)
        except (PasswordRequiredError, NotPairedError):
            ld = None
        if ld:
            if ld.paired:
                return ld
            await ld.close()
        if turn < 30:
            report("请解锁手机并确认信任，正在等待")
            await asyncio.sleep(2)
    raise Stop("请解锁手机并在 Finder 确认信任，再重试")


async def attempt(d, item, report):
    try:
        detail = await asyncio.wait_for(recover(d, item, lambda msg: report("working", msg)), 150)
        report("ok", detail)
    except Stop as exc:
        report("help", str(exc))
    except TimeoutError:
        report("help", "等待超时，请检查手机和网络，再重试")
    except Exception as exc:
        report("help", "请检查解锁、信任和 USB 连接 · " + type(exc).__name__)


class Monitor:
    def __init__(self, entries, emit):
        self.entries, self.emit = entries, emit
        self.rows, self.tasks, self.ports = {}, {}, {}

    def update(self, key, kind, detail):
        self.rows[key] = dict(name=self.entries.get(key, {}).get("id", "未登记的设备"),
                              state=kind, detail=detail)
        self.emit(list(self.rows.values()))

    async def scan(self, attached, retry=False):
        for key, port in list(self.ports.items()):
            if key not in attached or attached[key].devid != port:
                task = self.tasks.pop(key, None)
                if task:
                    task.cancel()
                    await asyncio.gather(task, return_exceptions=True)
                del self.rows[key], self.ports[key]
                self.emit(list(self.rows.values()))
        for key, d in attached.items():
            if key in self.ports:
                if not retry or key not in self.tasks or not self.tasks[key].done():
                    continue
            self.ports[key] = d.devid
            if key not in self.entries:
                self.update(key, "skip", "已跳过 · 请先在管理机登记")
                continue
            self.update(key, "working", "已识别，准备检查")
            self.tasks[key] = asyncio.create_task(attempt(
                d, self.entries[key], lambda state, msg, k=key: self.update(k, state, msg)))


def emit(rows):
    print(json.dumps(rows, ensure_ascii=False), flush=True)


async def run(args):
    if args.action == "register":
        await asyncio.wait_for(register(args), 25)
        return
    entries = records()
    if args.action == "forget":
        reduced = {k: v for k, v in entries.items() if v["id"] != args.device}
        require(len(reduced) < len(entries), "未找到该设备")
        save(reduced)
        return
    from pymobiledevice3 import usbmux  # Fail early if the dependency volume is absent.
    monitor = Monitor(entries, emit)
    if args.action == "once":
        attached = await devices()
        if args.device:
            attached = {k: d for k, d in attached.items() if entries.get(k, {}).get("id") == args.device}
        require(attached, "没有匹配的 USB 设备")
        await monitor.scan(attached)
        await asyncio.gather(*monitor.tasks.values())
        if any(row["state"] != "ok" for row in monitor.rows.values()):
            sys.exit(1)
        return
    event = asyncio.Event()
    loop = asyncio.get_running_loop()

    def receive():
        if not os.read(0, 1024):
            loop.remove_reader(0)
            closed.set()
        event.set()

    closed = asyncio.Event()
    loop.add_reader(0, receive)
    emit([])
    errors = 0
    while not closed.is_set():
        retry = event.is_set()
        event.clear()
        try:
            attached = await devices()
        except Exception:
            errors += 1
            require(errors < 3, "USB 服务无法连接，请重新打开工具")
        else:
            errors = 0
            await monitor.scan(attached, retry)
        try:
            await asyncio.wait_for(event.wait(), 2)
        except TimeoutError:
            pass


def main():
    logging.disable(logging.CRITICAL)
    os.umask(0o077)
    os.environ.pop("USBMUXD_SOCKET_ADDRESS", None)
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    commands.add_parser("watch")
    commands.add_parser("once").add_argument("device", nargs="?")
    commands.add_parser("forget").add_argument("device")
    add = commands.add_parser("register")
    add.add_argument("device")
    add.add_argument("project")
    add.add_argument("image_dir", type=Path)
    add.add_argument("dmg_sha256")
    add.add_argument("signature_sha256")
    args = parser.parse_args()
    try:
        ROOT.mkdir(exist_ok=True, parents=True, mode=0o700)
        with (ROOT / "usb-recovery.lock").open("a") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise Stop("另一个恢复工具正在运行，请先退出")
            asyncio.run(run(args))
        return
    except Stop as exc:
        message = str(exc)
    except Exception as exc:
        message = "请检查依赖、磁盘和本机登记 · " + type(exc).__name__
    emit([dict(name="无法启动", state="help", detail=message)])
    sys.exit(1)


if __name__ == "__main__":
    main()
