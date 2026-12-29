"""Opt-in Mac gateway. AirPlay -> H.264 -> authenticated binary WebSocket."""

import asyncio, ast, hashlib, ipaddress, json, os, secrets, signal, struct, sys, time, urllib.parse
from fractions import Fraction
from pathlib import Path
import aiohttp
from cryptography.fernet import Fernet
import enroll, wifi
from client import command
from web_access import ORIGIN
from site_config import NATIVE_DEVICE

ROOT = Path.home() / ".config/iphone-cloud"
MANINA = Path.home() / "Library/Application Support/manina"
clock = time.monotonic
IOSAW = 'import ctypes as c,socket\nclass IF(c.Structure):pass\nP=c.POINTER(IF)\nIF._fields_=[("n",P),("name",c.c_char_p),("flags",c.c_uint32),("addr",c.c_void_p)]\nlib=c.CDLL(None)\np=P()\na=[]\nif lib.getifaddrs(c.byref(p))==0:\n try:\n  t=p\n  while t:\n   i=t.contents\n   if i.name==b\'awdl0\' and i.addr and c.string_at(i.addr,2)[1]==socket.AF_INET6:\n    raw=c.string_at(i.addr+8,16)\n    a.append(socket.inet_ntop(socket.AF_INET6,raw[:2]+b\'\\0\\0\'+raw[4:]))\n   t=i.n\n finally:lib.freeifaddrs(p)\n_result=str(a)'


async def address():
    if not NATIVE_DEVICE:
        raise RuntimeError("Configure native_device in site.json")
    host = await wifi.interface(["getifaddr", "en0"])
    mask = await wifi.interface(["getoption", "en0", "subnet_mask"])
    device = await asyncio.to_thread(
        command, "wifi", NATIVE_DEVICE, client=host, key=Fernet.generate_key().decode()
    )
    addr = ipaddress.IPv4Address(device["host"])
    if (
        not addr.is_private
        or str(addr) == host
        or addr not in ipaddress.IPv4Network((host, mask), strict=False)
    ):
        raise RuntimeError("请核对同网 Wi-Fi")
    if (device["width"], device["height"]) != (1125, 2436):
        raise RuntimeError("请确认目标设备的型号和竖屏分辨率")
    enroll.ip = str(addr)
    result = await asyncio.to_thread(
        enroll.req, "POST", "gp/eval", urllib.parse.urlencode(dict(code=IOSAW, image=""))
    )
    ip = ipaddress.IPv6Address(ast.literal_eval(result)[0])
    if not ip.is_link_local:
        raise ValueError("AWDL")
    return str(ip)


class Station:
    def __init__(self, av, session):
        self.av, self.http = av, session
        self.links = {}
        self.raw = self.frame = None
        self.watch = set()
        self.valid = self.subscribed = self.force = False
        self.pulse = self.last = 0
        self.owner = self.target = None
        self.decode = av.CodecContext.create("h264", "r")
        self.decode.thread_count = 1
        enc = self.encode = av.CodecContext.create("libx264", "w")
        enc.width, enc.height = 432, 936
        enc.pix_fmt = "yuv420p"
        enc.time_base = Fraction(1, 30)
        enc.options = {
            "preset": "ultrafast",
            "tune": "zerolatency",
            "profile": "baseline",
            "x264-params": "keyint=30:scenecut=0:bframes=0:repeat-headers=1:vbv-maxrate=1800:vbv-bufsize=600",
        }
        self.tick = 0

    def alive(self):
        return self.valid and self.frame is not None and clock() - self.pulse < 4.5

    async def manina(self, line=None):
        cfg = json.loads((MANINA / "server.json").read_text())
        url = "http://127.0.0.1:" + str(int(cfg["port"])) + "/iphone"
        async with self.http.request(
            "POST" if line else "GET",
            url + ("/input" if line else ""),
            json={"line": line} if line else None,
            headers={"Authorization": "Bearer " + cfg["token"]},
            allow_redirects=False,
            timeout=aiohttp.ClientTimeout(total=1.7),
        ) as res:
            if res.status != 200:
                raise ConnectionError()
            return None if line else await res.json(content_type=None)

    async def status(self):
        while True:
            try:
                x = await self.manina()
                self.subscribed = (
                    x.get("keyboard") is True
                    and x.get("touch") == "available"
                    and x.get("paired") is True
                )
            except Exception:
                self.subscribed = False
            for ws in list(self.links):
                try:
                    await ws.send_json(dict(video=self.alive(), hid=self.subscribed))
                except ConnectionError:
                    pass
            await asyncio.sleep(0.65)

    async def drag(self, ws):
        # Relative HID acceleration is specific to the tested phone and tracking speed.
        try:
            x, y = self.pos
            await self.manina("home 5 35")
            dx, dy = round((x - 116) / 2.23), round(y / 2.23)
            if dx or dy:
                await self.manina(f"move {dx} {dy} 12")
            if self.cancel or clock() - self.heartbeat > 0.85:
                raise TimeoutError()
            await self.manina("press_for 5200")
            begin = clock()
            while (
                self.alive()
                and self.subscribed
                and not self.cancel
                and clock() - self.heartbeat < 0.85
                and clock() - begin < 5
            ):
                tx, ty = self.target
                dx, dy = round((tx - x) / 1.5), round((ty - y) / 1.5)
                if not dx and not dy:
                    if self.up:
                        break
                    await asyncio.sleep(0.01)
                    continue
                scale = max(1, (dx * dx + dy * dy) ** 0.5 / 54)
                dx, dy = round(dx / scale), round(dy / scale)
                await self.manina(f"move {dx} {dy} 6")
                x += dx * 1.5
                y += dy * 1.5
        except Exception:
            pass
        finally:
            try:
                await self.manina("release")
            except Exception:
                pass
            self.owner = None
            if not self.up and not ws.closed:
                await ws.send_json(dict(video=self.alive(), hid=self.subscribed, abort=True))

    async def send(self, ws, q):
        while True:
            data = await q.get()
            await asyncio.wait_for(ws.send_bytes(data), 0.45)

    async def link(self, url):
        while True:
            try:
                async with self.http.ws_connect(
                    url,
                    headers={"Authorization": (ROOT / "worker.key").read_text().strip()},
                    heartbeat=8,
                    compress=0,
                ) as ws:
                    print("gateway connected", url.split(":")[0], flush=True)
                    q = self.links[ws] = asyncio.Queue(4)
                    sender = asyncio.create_task(self.send(ws, q))
                    sender.add_done_callback(
                        lambda task, conn=ws: (
                            asyncio.create_task(conn.close()) if not conn.closed else None
                        )
                    )
                    try:
                        async for msg in ws:
                            if msg.type != aiohttp.WSMsgType.TEXT:
                                break
                            a = msg.json()
                            op = a["op"]
                            if op == "watch":
                                self.watch.add(ws)
                                self.force = True
                            elif op == "stop":
                                self.watch.discard(ws)
                            elif op == "down":
                                if (
                                    self.owner is not None
                                    or not self.alive()
                                    or not self.subscribed
                                ):
                                    await ws.send_json(
                                        dict(video=self.alive(), hid=self.subscribed, abort=True)
                                    )
                                    continue
                                self.pos = self.target = a["x"], a["y"]
                                self.up = self.cancel = False
                                self.heartbeat = clock()
                                self.owner = ws
                                self.gesture = asyncio.create_task(self.drag(ws))
                            elif self.owner is ws:
                                self.heartbeat = clock()
                                if op in ("move", "up"):
                                    self.target = a["x"], a["y"]
                                if op == "up":
                                    self.up = True
                                if op == "cancel":
                                    self.cancel = True
                    finally:
                        if self.owner is ws:
                            self.cancel = True
                        self.links.pop(ws, None)
                        self.watch.discard(ws)
                        sender.cancel()
                        await asyncio.gather(sender, return_exceptions=True)
            except Exception as e:
                print("gateway retry", type(e).__name__, flush=True)
            await asyncio.sleep(3)

    async def video(self):
        last = None
        while True:
            await asyncio.sleep(0.008)
            if not self.watch or not self.alive():
                continue
            now = clock()
            if last is self.frame and not self.force and now - self.last < 0.75:
                continue
            last = self.frame
            image = last.reformat(width=432, height=936, format="yuv420p")
            image.pts = self.tick
            self.tick += 1
            image.pict_type = (
                self.av.video.frame.PictureType.I
                if self.force
                else self.av.video.frame.PictureType.NONE
            )
            self.force = False
            self.last = now
            for packet in self.encode.encode(image):
                data = bytes([int(packet.is_keyframe)]) + bytes(packet)
                for ws in list(self.watch):
                    q = self.links[ws]
                    if q.full():
                        while not q.empty():
                            q.get_nowait()
                        self.force = True
                        if not packet.is_keyframe:
                            continue
                    q.put_nowait(data)

    async def receive(self, binary, ip):
        key = MANINA / ("fleet-" + secrets.token_hex(8) + ".pem")
        mac = "02:" + ":".join("%02x" % n for n in secrets.token_bytes(5))
        p = await asyncio.create_subprocess_exec(
            str(binary),
            "Fleet Air",
            mac,
            str(key),
            "480",
            "1040",
            "30",
            env=dict(os.environ, MANINA_PHONE_AWDL=ip),
            stdin=-1,
            stdout=-1,
            stderr=-3,
        )
        dlg = None
        accepted = model = False
        count = 0
        start = clock()
        gap = last = 0
        try:
            while True:
                kind, n, _ = struct.unpack("<cII", await p.stdout.readexactly(9))
                if n > 6000000:
                    break
                data = await p.stdout.readexactly(n)
                if kind == b"K" and data.isdigit() and len(data) == 4:
                    if dlg and dlg.returncode is None:
                        dlg.terminate()
                    dlg = await asyncio.create_subprocess_exec(
                        "/usr/bin/osascript", "-", stdin=-1, stdout=-3, stderr=-3
                    )
                    dlg.stdin.write(
                        (
                            'display dialog "请在目标手机上输入此次投屏码\\n\\n'
                            + data.decode()
                            + '" with title "Fleet Air · AirPlay" buttons {"关闭"} default button "关闭" giving up after 110'
                        ).encode()
                    )
                    dlg.stdin.close()
                    print("PIN dialog opened", flush=True)
                elif kind == b"A":
                    accepted = True
                elif kind == b"M":
                    model = data in (b"iPhone10,3", b"iPhone10,6")
                elif kind == b"E":
                    break
                elif kind == b"B" and dlg and dlg.returncode is None:
                    dlg.terminate()
                elif kind == b"F":
                    self.pulse = clock()
                elif kind == b"V":
                    self.pulse = clock()
                    try:
                        frames = self.decode.decode(self.av.Packet(data))
                    except self.av.error.InvalidDataError:
                        continue
                    for frame in frames:
                        self.valid = (
                            accepted
                            and model
                            and abs(frame.width / frame.height - 1125 / 2436) < 0.025
                        )
                        self.frame = frame
                        count += 1
                        now = clock()
                        if last:
                            gap = max(gap, now - last)
                        last = now
                        if (count == 1 and not gap) or now - start > 10:
                            print(
                                "decoded",
                                frame.width,
                                frame.height,
                                "accepted",
                                accepted,
                                "model",
                                model,
                                "frames",
                                count,
                                "period",
                                round(now - start, 1),
                                "peak gap",
                                round(gap, 3),
                                flush=True,
                            )
                            start = now
                            count = 0
                            gap = 0
                elif kind in (b"R", b"M", b"B", b"A", b"X"):
                    print("event", kind, flush=True)
        finally:
            if dlg and dlg.returncode is None:
                dlg.terminate()
            if p.returncode is None:
                p.terminate()
            await p.wait()
            key.unlink(missing_ok=True)


async def main():
    os.umask(0o077)
    path = Path(sys.argv[1]).resolve()
    sys.path.insert(0, str(path / "video-lib"))
    import av

    binary = path / "receiver-current"
    if hashlib.sha256(binary.read_bytes()).hexdigest() != os.getenv(
        "FLEET_RECEIVER_SHA256", ""
    ):
        raise ValueError("receiver checksum mismatch")
    ip = await address()
    async with aiohttp.ClientSession() as session:
        station = Station(av, session)
        stop = asyncio.Event()
        for signum in (signal.SIGINT, signal.SIGTERM):
            asyncio.get_running_loop().add_signal_handler(signum, stop.set)
        tasks = [
            asyncio.create_task(c)
            for c in (
                station.receive(binary, ip),
                station.video(),
                station.status(),
                station.link(ORIGIN.replace("https:", "wss:") + "/fleet/native-agent"),
                station.link("ws://127.0.0.1:17461/native-agent"),
                stop.wait(),
            )
        ]
        done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED, timeout=4 * 3600)
        for t in tasks:
            t.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        if station.owner is not None:
            station.cancel = True
            await station.gesture
        for t in done:
            t.result()


if __name__ == "__main__":
    asyncio.run(main())
