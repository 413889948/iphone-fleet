"""USB enrollment helper. Receives consent and selected USB handles on stdin."""
import asyncio
import fcntl
import hashlib
import http.client
import ipaddress
import json
import logging
import os
from pathlib import Path
import re
import secrets
import ssl
import sys
import tempfile
import time
import urllib.parse

import certifi
import fleet_usb as usb
from fleet_usb import Stop, require
from pymobiledevice3.services.installation_proxy import InstallationProxyService

BASE = Path(__file__).resolve().parent
ROOT = Path.home() / "Library/Application Support/Fleet Join"
HASHES = ["6e4449ff8c751b4432934ade838382c79330b096b865eebabbc1fa42ead9c185",
          "4e82ee8aa75c5ecdd320e075b7d9e4ea2fc1915d0bb776007e8dbc5728ca5d86"]
MIRROR = "/doronz88/DeveloperDiskImage/main/DeveloperDiskImages/16.7/"


def parse_site(args):
    value = args.get("address")
    require(isinstance(value, str), "请输入 IPv4 地址和端口")
    raw, _, port = value.strip().partition(":")
    require(re.fullmatch("[1-9][0-9]{0,4}", port) and int(port) <= 65535,
            "端口应为 1 至 65535 的整数")
    try:
        ip = ipaddress.IPv4Address(raw)
    except ValueError:
        raise Stop("请输入有效的服务端 IPv4 地址") from None
    require(0 < ip.packed[0] < 224, "请输入有效的服务端 IPv4 地址")
    return dict(ip=str(ip), port=int(port))


def site_key(site, fingerprint):
    # Preserve the original enrollment namespace only for the legacy port.
    prefix = site["ip"] if site["port"] == 18868 else f'{site["ip"]}:{site["port"]}|'
    return hashlib.sha256((prefix + fingerprint).encode()).hexdigest()


def certificate_name(site, grant):
    host = grant.get("cert_host")
    if host == site["ip"]:
        return host
    require(isinstance(host, str), "证书域名无效")
    host = host.strip().lower()
    require(host, "缺少备用证书名称，请管理员升级接入服务")
    labels = host.split(".")
    require(1 < len(labels) and len(host) <= 253 and not labels[-1].isdigit() and
                all(re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label)
                    for label in labels), "服务端证书域名无效，请联系管理员")
    return host


def emit(**obj):
    print(json.dumps(obj, ensure_ascii=False), flush=True)


def save(path, obj):
    with tempfile.NamedTemporaryFile("w", dir=ROOT, delete=False) as f:
        json.dump(obj, f)
        f.flush()
        os.fsync(f.fileno())
    os.replace(f.name, path)


def https(host, port, path, limit, obj=None, proof=None):
    c = http.client.HTTPSConnection(host, port, timeout=18,
                                     context=ssl.create_default_context(cafile=certifi.where()))
    try:
        if obj is None:
            c.request("GET", path)
        else:
            c.request("POST", path, json.dumps(obj).encode(), {
                "Content-Type": "application/json", "Authorization": "Join " + proof})
        r = c.getresponse()
        data = r.read(limit + 1)
        require(len(data) <= limit, "响应超限")
        if obj is not None and r.status == 409:
            raise Stop("请核对邀请码、剩余额度及是否已有申请")
        require(r.status == 200, "服务未确认，请检查网络或联系管理员 · HTTP " + str(r.status))
        return data
    finally:
        c.close()


def image_dir(download):
    folder = ROOT / "16.7"
    xcode = Path("/Applications/Xcode.app/Contents/Developer/Platforms/iPhoneOS.platform/DeviceSupport")
    for path in [folder, *xcode.glob("16.7*")]:
        try:
            if usb.hashes(path)[1] == HASHES:
                return path
        except OSError:
            pass
    require(download, "请先用本机 Xcode 准备设备，或允许下载开发者镜像")
    folder.mkdir(mode=0o700, exist_ok=True)
    for ext, sha in zip(("", ".signature"), HASHES):
        name = "DeveloperDiskImage.dmg" + ext
        data = https("raw.githubusercontent.com", 443, MIRROR + name, 12 * 1024**2)
        require(hashlib.sha256(data).hexdigest() == sha, "镜像校验不通过，已停止")
        with tempfile.NamedTemporaryFile(dir=folder, delete=False) as f:
            f.write(data)
        os.replace(f.name, folder / name)
    return folder


async def prerequisites(ld):
    from pymobiledevice3.services.mobile_image_mounter import DeveloperDiskImageMounter
    dev = bool(await ld.get_developer_mode_status())
    async with InstallationProxyService(ld) as ip:
        installed = usb.APP in await ip.get_apps(bundle_identifiers=[usb.APP])
    mounted = False
    if dev:
        async with DeveloperDiskImageMounter(ld) as m:
            mounted = await m.is_image_mounted("Developer")
    return dev, installed, mounted


async def inspect_phone(key, d, site):
    """Local checks only. Do not pair, launch, mount, download or submit."""
    path = ROOT / (key + ".json")
    record = json.loads(path.read_text()) if site and path.is_file() else {}
    result = dict(handle=key[:12], checks=["usb"], detail="请解锁并确认信任这台 Mac", guide=1,
                  enrolled=bool(record), installed=bool(record.get("installed")),
                  request=record.get("id", ""), blocked=False)
    checks = result["checks"]
    async with await usb.connect(d) as ld:
        if not ld.paired or ld.udid != d.serial:
            return result
        checks.append("trust")
        try:
            model, version = usb.identify(ld, d)
        except Stop as exc:
            return dict(result, blocked=True, detail=str(exc))
        checks.append("ios")
        result["version"] = version
        if record and record.get("version") != version:
            return dict(result, blocked=True, detail="系统版本已变化，请联系管理员", guide=5)
        dev, installed, mounted = await prerequisites(ld)
        if dev:
            checks.append("developer")
        if mounted:
            checks.append("image")
        if not installed:
            return dict(result, guide=0, detail="需先安装并信任 AScript")
        checks.append("app")
        if not dev:
            return dict(result, guide=2, detail="请开启开发者模式并确认重启")
        try:
            s = await usb.probe(d)
        except Stop:
            return dict(result, guide=3, detail="设备服务拒绝访问，请检查 AScript 授权")
        if s and s["app"]["package"] == usb.APP:
            checks.append("service")
            if s["run_mode"]["code"] == "agent" and s["automation"]["ready"] is True:
                checks.append("agent")
            if s["runtime"]["is_script_running"]:
                name = (s["runtime"].get("current_script") or {}).get("name")
                if not name or record.get("project") != name:
                    return dict(result, blocked=True, guide=5, detail="已有其他工程运行，已保护原连接，勿重复接入")
        if not mounted:
            return dict(result, guide=3, detail="激活时将准备开发者镜像")
        if "agent" not in checks:
            return dict(result, guide=3, detail="激活时将打开 AScript，请确认设备服务与 Agent")
        return dict(result, guide=4, detail="准备就绪 · " + ("可恢复" if record.get("installed") else
                    "可继续申请" if record else "等待接入"))


async def selected_connection(d, note, manual):
    if not manual:
        return await usb.wait_for_unlock(d, note)
    from pymobiledevice3.lockdown import create_using_usbmux
    from pymobiledevice3.exceptions import PasswordRequiredError
    note("请解锁手机，如出现信任提示，请机主在手机上确认")
    for _ in range(30):
        try:
            return await create_using_usbmux(serial=d.serial, usbmux_address=usb.MUX,
                                               autopair=True, pair_timeout=60)
        except PasswordRequiredError:
            await asyncio.sleep(2)
        except Exception as exc:
            raise Stop("未取得 USB 信任，请解锁并在 Finder 和手机上确认") from exc
    raise Stop("等待解锁超时，请重新检测")


async def activate(ld, d, download, note):
    dev, installed, mounted = await prerequisites(ld)
    require(installed, "请先安装并信任 AScript，再重新检测")
    require(dev, "请在 iPhone 开启开发者模式并解锁")
    if not mounted:
        note("正在准备 iOS 16.7 开发者镜像")
        folder = await asyncio.to_thread(image_dir, download)
        await usb.mount(ld, dict(folder=folder, hashes=HASHES), note)
    for i in range(31):
        try:
            s = await usb.probe(d)
        except Stop:
            # AScript can briefly reject read-only status during its launch.
            # Never retry an upload or run request.
            if i == 0 or i > 5:
                raise
            await asyncio.sleep(2)
            continue
        if s and s["app"]["package"] == usb.APP and s["run_mode"]["code"] == "agent" and s["automation"]["ready"]:
            return s
        if not i:
            note("等待 AScript，请在手机确认系统提示并启用设备服务")
            await usb.foreground(ld)
        await asyncio.sleep(2)
    raise Stop("请检查 AScript 的 Agent 和设备服务")


def upload(sock, project, content):
    boundary = secrets.token_hex(20)
    body = (f'--{boundary}\r\nContent-Disposition: form-data; name="files"; filename="__init__.py"\r\n'
            f'Content-Type: application/octet-stream\r\n\r\n{content}\r\n--{boundary}--\r\n').encode()
    path = urllib.parse.urlencode(dict(path=f"~/modules/{project}/__init__.py", overwrite="false"))
    with sock:
        sock.settimeout(20)
        c = http.client.HTTPConnection("localhost", 9096, timeout=20)
        c.sock = sock
        try:
            c.request("POST", "/api/file/upload?" + path, body,
                      {"Content-Type": "multipart/form-data; boundary=" + boundary})
            r = c.getresponse()
            require(r.status == 200 and json.loads(r.read(200000)).get("code") == 1,
                    "工程写入未确认，请检查手机，不覆盖原文件")
        finally:
            c.close()


def render(site, grant):
    project = grant["project"]
    require(usb.PROJECT.fullmatch(project), "工程名无效")
    data = dict(**site, cert_host=certificate_name(site, grant), public_cert=True, name=grant["id"],
                token=grant["token"], key=grant["key"])
    text = (BASE / "template.txt").read_text().replace("# DEVICE_CONFIG", "DEVICE=" + repr(data))
    compile(text, "__init__.py", "exec")
    return text


async def process(key, d, site, args):
    path = ROOT / (key + ".json")
    record = json.loads(path.read_text()) if path.exists() else {}
    proof = record.get("proof") or secrets.token_urlsafe(32)

    def note(message):
        emit(handle=key[:12], detail=message, request=record.get("id", ""))

    async def call(op, **kwargs):
        raw = await asyncio.to_thread(https, site["ip"], site["port"], "/fleet/join", 8192,
                                      dict(op=op, **kwargs), proof)
        result = json.loads(raw)
        require(re.fullmatch("usb-[a-f0-9]{16}", result["id"]) and
                record.get("id", result["id"]) == result["id"], "设备编号不匹配")
        return result

    op = args["op"]
    if op == "resume":
        require(record.get("installed") and record.get("project") and record.get("proof"),
                "只可自动恢复本机已登记的设备")
    async with await selected_connection(d, note, op != "resume") as ld:
        model, version = usb.identify(ld, d)
        if op == "prepare":
            await activate(ld, d, args.get("download") is True, note)
            note("Agent 已就绪 · 仅本机激活，未申请或改写工程")
            return
        if record:
            require(record["version"] == version, "系统已升级，请联系管理员")
        else:
            code = re.sub(r"[\s-]", "", args.get("code", "")).upper()
            require(re.fullmatch("[0-9A-F]{24}", code), "新设备需要有效邀请码")
            note("先检查并激活 Agent，尚未提交申请")
            current = await activate(ld, d, args.get("download") is True, note)
            require(current["runtime"]["is_script_running"] is False,
                    "已有工程运行，未消耗邀请码，请勿重复接入")
            result = await call("apply", code=code, tag=key, ios=version, model=model)
            record.update(id=result["id"], proof=proof, version=version)
            save(path, record)
        note("正在核对登记" if record.get("installed") else "等待管理员核对申请编号并批准")
        for _ in range(400):
            result = await call("poll")
            state = result["state"]
            if state not in ("pending", "adding"):
                break
            await asyncio.sleep(3)
        if state in ("denied", "revoked", "expired"):
            path.unlink(missing_ok=True)
            raise Stop("申请已拒绝、撤销或过期，请联系管理员后重新登记")
        require(state in ("approved", "active"), "等待审核或管理员解锁，请稍后继续")
        require(op != "resume" or state == "active", "自动恢复仅适用于已完成审核与写入的设备")
        note("已获批准，检查 AScript")
        s = await activate(ld, d, args.get("download") is True, note)
        if state == "approved":
            grant = result["device"]
            require(grant["id"] == record["id"], "设备编号不符")
            project = grant["project"]
            content = render(site, grant)
            if not usb.running(s, project) and not record.get("installed"):
                require(not record.get("writing"), "上次写入中断，请核对手机上的工程，勿重复上传")
                note("通过 USB 写入此机专属工程")
                sock = await d.connect(9096, usbmux_address=usb.MUX)
                record.update(writing=True, project=project)
                save(path, record)
                await asyncio.to_thread(upload, sock, project, content)
            record.update(installed=True, project=project, writing=False)
            save(path, record)
            await call("ack")
        project = record["project"]
        require(usb.PROJECT.fullmatch(project), "未找到本机工程")
        await usb.start(d, ld, project, note)
    note("等待云端验证")
    for _ in range(6):
        state = (await call("verify"))["state"]
        if state == "online":
            emit(handle=key[:12], detail="已收到真机回执 · 可拔线", request=record["id"],
                 online=True, enrolled=True, installed=True)
            return
        require(state != "locked", "工程已运行，请管理员登录云控台验证")
        await asyncio.sleep(6)
    raise Stop("请在云控台检查设备网络与工程状态")


async def run():
    ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (ROOT / ".lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise Stop("已有接入任务在运行")
        args = json.loads(sys.stdin.readline(4096))
        if args.get("op") == "selftest":
            from pymobiledevice3.services.dvt.instruments.dvt_provider import DvtProvider
            from pymobiledevice3.services.dvt.instruments.process_control import ProcessControl
            from pymobiledevice3.services.mobile_image_mounter import DeveloperDiskImageMounter
            from pymobiledevice3.lockdown import create_using_usbmux
            require(ssl.create_default_context(cafile=certifi.where()).cert_store_stats()["x509_ca"] > 0,
                    "缺少证书")
            emit(done=True)
            return
        op = args.get("op")
        local = op in ("inspect", "prepare") and not args.get("address")
        site = None if local else parse_site(args)
        phones = {(site_key(site, k) if site else hashlib.sha256(("local|" + k).encode()).hexdigest()): d
                  for k, d in (await usb.devices()).items()}
        require(len({k[:12] for k in phones}) == len(phones), "设备摘要冲突，请分开连接")
        if op == "inspect":
            async def inspect_one(k, d):
                try:
                    return await asyncio.wait_for(inspect_phone(k, d, site), 15)
                except Exception:
                    return dict(handle=k[:12], checks=["usb"], guide=1, blocked=False,
                                detail="暂时无法读取，请解锁、确认信任后重新检测")
            for result in await asyncio.gather(*(inspect_one(k,d) for k,d in phones.items())):
                emit(**result)
            emit(done=True, count=len(phones))
            return
        if args.get("op") == "scan":
            for k in phones:
                emit(handle=k[:12], detail="已登记或申请中" if (ROOT / (k + ".json")).exists() else "尚未登记")
            emit(done=True, count=len(phones))
            return
        chosen = args["selected"]
        targets = [(k,d) for k,d in phones.items() if k[:12] in chosen]
        require(op in ("prepare", "join", "resume") and args.get("consent") is True and
                0 < len(targets) == len(set(chosen)) <= 32, "连接已变化，请重新识别并确认")
        if op != "prepare":
            # Do not send an invite, saved proof or device attributes during capability discovery.
            try:
                raw = await asyncio.to_thread(https, site["ip"], site["port"], "/fleet/join", 1024,
                                              {"op": "info"}, secrets.token_urlsafe(32))
                require(json.loads(raw) == {"protocol": "fleet-join/1.2"},
                        "请管理员升级 Fleet 接入服务")
            except ssl.SSLCertVerificationError:
                raise Stop("服务端证书校验失败，请核对 IP 和端口") from None
            except (OSError, http.client.HTTPException, ValueError, Stop):
                raise Stop("无法确认 Fleet 接入服务，请核对地址或联系管理员升级") from None

        async def handle(k, d):
            try:
                await process(k, d, site, args)
            except Stop as ex:
                emit(handle=k[:12], detail=str(ex), failed=True)
            except Exception as ex:
                emit(handle=k[:12], detail="请检查连接和授权 · " + type(ex).__name__, failed=True)
        await asyncio.gather(*(handle(*x) for x in targets))
        emit(done=True, count=len(targets))


if __name__ == "__main__":
    logging.disable(logging.CRITICAL)
    os.umask(0o077)
    os.environ.pop("USBMUXD_SOCKET_ADDRESS", None)
    try:
        asyncio.run(run())
    except Stop as e:
        emit(error=str(e))
        sys.exit(1)
    except Exception as e:
        emit(error="无法启动 · " + type(e).__name__)
        sys.exit(1)
