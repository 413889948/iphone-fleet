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


async def activate(ld, d, download, note):
    from pymobiledevice3.services.mobile_image_mounter import DeveloperDiskImageMounter
    require(await ld.get_developer_mode_status(), "请在 iPhone 开启开发者模式并解锁")
    async with InstallationProxyService(ld) as ip:
        require(usb.APP in await ip.get_apps(bundle_identifiers=[usb.APP]), "请先在手机安装 AScript")
    async with DeveloperDiskImageMounter(ld) as m:
        mounted = await m.is_image_mounted("Developer")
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

    note("核对 USB 信任与系统版本")
    async with await usb.wait_for_unlock(d, note) as ld:
        model, version = usb.identify(ld, d)
        if record:
            require(record["version"] == version, "系统已升级，请联系管理员")
        else:
            code = re.sub(r"[\s-]", "", args.get("code", "")).upper()
            require(re.fullmatch("[0-9A-F]{24}", code), "新设备需要有效邀请码")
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
            note("已收到真机回执 · 可拔线")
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
        site = parse_site(args)
        phones = {site_key(site, k): d
                  for k, d in (await usb.devices()).items()}
        if args.get("op") == "scan":
            for k in phones:
                emit(handle=k[:12], detail="已登记或申请中" if (ROOT / (k + ".json")).exists() else "尚未登记")
            emit(done=True, count=len(phones))
            return
        chosen = args["selected"]
        targets = [(k,d) for k,d in phones.items() if k[:12] in chosen]
        require(args.get("op") == "join" and args.get("consent") is True and
                0 < len(targets) == len(set(chosen)) <= 32, "连接已变化，请重新识别并确认")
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
                emit(handle=k[:12], detail=str(ex))
            except Exception as ex:
                emit(handle=k[:12], detail="请检查连接和授权 · " + type(ex).__name__)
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
