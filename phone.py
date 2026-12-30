# Executed as a user-visible AScript project. Stop in AScript to disconnect.
from ascript.ios import action, screen, system
import io, collections

_geometry = None


def fleet_socket(config, route):
    return "wss://" + config["ip"] + ":" + str(config.get("port", 18868)) + "/fleet/" + route


def remember(im):
    global _geometry
    _geometry = (time.monotonic(), im.size)
    return im


def sample(previous):
    from PIL import ImageChops
    import struct

    if system.is_locked():
        raise RuntimeError("locked")
    src = remember(screen.capture())
    w, h = src.size
    width = 360 if w < h else 780
    height = round(width * h / w / 2) * 2
    im = src.resize((width, height), 2).convert("RGB")
    if previous and im.size == previous.size:
        area = ImageChops.difference(previous, im).getbbox()
        if not area:
            return im, b"="
    else:
        area = (0, 0, width, height)
    x, y, x2, y2 = area
    buf = io.BytesIO()
    im.crop(area).save(buf, format="JPEG", quality=64)
    return im, b"F" + struct.pack("!HHHH", width, height, x, y) + buf.getvalue()


async def sendfeed(code):
    import asyncio, websockets, certifi

    ctx = ssl.create_default_context(cafile=certifi.where())
    try:
        async with websockets.connect(
            fleet_socket(DEVICE, "feed"),
            extra_headers={"Authorization": "Bearer " + code},
            ssl=ctx,
            compression=None,
            open_timeout=7,
            close_timeout=1,
            max_size=256,
            ping_interval=9,
            ping_timeout=10,
        ) as ws:
            previous = None
            # Keep the freshest frame during congestion. Separate ACKs from capture.
            flight = collections.deque()

            async def drain():
                async for ack in ws:
                    if flight:
                        flight.popleft()

            receiver = asyncio.create_task(drain())
            last = 0
            try:
                while not receiver.done():
                    start = time.monotonic()
                    if flight and start - flight[0] > 4:
                        break
                    if len(flight) >= 8 or flight and start - flight[0] > 0.95:
                        await asyncio.sleep(0.022)
                        continue
                    current, data = await asyncio.get_running_loop().run_in_executor(
                        None, sample, previous
                    )
                    if data != b"=" or start - last > 0.27:
                        flight.append(time.monotonic())
                        await ws.send(data)
                        previous = current
                        last = start
                    await asyncio.sleep(max(0.004, 0.082 - (time.monotonic() - start)))
            finally:
                receiver.cancel()
                await asyncio.gather(receiver, return_exceptions=True)
    except Exception as e:
        print("Preview ended", type(e).__name__)


def lan_frame():
    if system.is_locked():
        raise RuntimeError("device locked")
    im = remember(screen.capture())
    w, h = im.size
    if w >= h:
        raise RuntimeError("portrait only")
    buf = io.BytesIO()
    im.resize((432, round(432 * h / w)), 2).convert("RGB").save(buf, format="JPEG", quality=72)
    return buf.getvalue()


async def wifi_link(a):
    import asyncio, websockets, fcntl, struct, ipaddress

    if system.is_locked():
        raise RuntimeError("device locked")
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        host = socket.inet_ntoa(
            fcntl.ioctl(probe.fileno(), 0xC0206921, struct.pack("32s", b"en0"))[20:24]
        )
    for addr in (host, a["client"]):
        if not any(
            ipaddress.IPv4Address(addr) in ipaddress.IPv4Network(n)
            for n in ("192.168.0.0/16", "10.0.0.0/8", "172.16.0.0/12")
        ):
            raise ValueError()
    key = a["key"]
    cipher = Fernet(key.encode())
    used = asyncio.Event()

    async def handle(ws):
        if ws.remote_address[0] != a["client"] or ws.request_headers.get("Origin"):
            return
        try:
            hello = unseal(key, await asyncio.wait_for(ws.recv(), 3), 6)
            if used.is_set() or "hello" not in hello:
                return
            used.set()
            await ws.send(seal(key, dict(accepted=hello["hello"])))
            recent = collections.deque(maxlen=128)

            async def frames():
                try:
                    while not ws.closed:
                        before = time.monotonic()
                        raw = await asyncio.get_running_loop().run_in_executor(None, lan_frame)
                        await asyncio.wait_for(ws.send(cipher.encrypt(raw)), 1.5)
                        await asyncio.sleep(max(0.004, 0.082 - (time.monotonic() - before)))
                finally:
                    await ws.close()

            capture = asyncio.create_task(frames())
            try:
                async for msg in ws:
                    req = unseal(key, msg, 4)
                    uid = req["id"]
                    if uid in recent or req["op"] not in (
                        "tap",
                        "swipe",
                        "home",
                        "keys",
                        "launch",
                        "status",
                    ):
                        break
                    recent.append(uid)
                    try:
                        t = time.monotonic()
                        data = await asyncio.get_running_loop().run_in_executor(
                            None, perform, req["op"], req["args"]
                        )
                        data["elapsed_ms"] = round(1000 * (time.monotonic() - t))
                        reply = dict(id=uid, ok=True, data=data)
                    except Exception:
                        reply = dict(id=uid, ok=False)
                    await ws.send(seal(key, reply))
            finally:
                capture.cancel()
                await asyncio.gather(capture, return_exceptions=True)
        except Exception:
            pass

    server = await websockets.serve(
        handle,
        host,
        0,
        compression=None,
        open_timeout=3,
        close_timeout=1,
        ping_interval=5,
        ping_timeout=6,
        max_size=8000,
    )
    port = server.sockets[0].getsockname()[1]

    async def expire():
        try:
            await asyncio.wait_for(used.wait(), 8)
        except asyncio.TimeoutError:
            pass
        finally:
            server.close(close_connections=False)

    asyncio.create_task(expire())
    w, h = screen.size()
    return dict(host=host, port=port, width=w, height=h)


def perform(op, a):
    if op == "status":
        w, h = screen.size()
        return {
            "width": w,
            "height": h,
            "locked": bool(system.is_locked()),
            "transfer": 1,
            "version": system.get_ios_version(),
        }
    if system.is_locked():
        raise RuntimeError("device locked")
    if op == "transfer":
        return _transfer(a)
    if op in ("tap", "swipe"):
        geometry = _geometry
        w, h = geometry[1] if geometry and time.monotonic() - geometry[0] < 0.55 else screen.size()
    if op == "cast":
        import asyncio

        asyncio.get_running_loop().create_task(sendfeed(a["ticket"]))
        return dict(started=True)
    if op == "launch":
        bundle = a["bundle"]
        if (
            not isinstance(bundle, str)
            or not 2 < len(bundle) < 160
            or not all(c.isalnum() or c in ".-" for c in bundle)
        ):
            raise ValueError()
        system.app_start(bundle_id=bundle)
        time.sleep(0.8)
    elif op in ("screen", "preview"):
        im = remember(screen.capture())
        w, h = im.size
        if op == "preview":
            im = im.resize((432, round(432 * h / w)), 2)
        buf = io.BytesIO()
        im.convert("RGB").save(buf, format="JPEG", quality=60 if op == "preview" else 74)
        if len(buf.getvalue()) > 1490000:
            raise ValueError("image too large")
        return dict(
            width=w,
            height=h,
            scaled=op == "preview",
            jpeg=base64.b64encode(buf.getvalue()).decode(),
        )
    elif op == "tap":
        pts = a["points"]
        if not 1 <= len(pts) <= 16 or not all(
            type(x) == type(y) == int and 0 <= x < w and 0 <= y < h for x, y in pts
        ):
            raise ValueError()
        for x, y in pts:
            action.click(x, y)
            if len(pts) > 1:
                time.sleep(0.12)
    elif op == "swipe":
        x, y, u, v, t = (a[k] for k in ("x1", "y1", "x2", "y2", "ms"))
        if not (0 <= x < w and 0 <= u < w and 0 <= y < h and 0 <= v < h and 100 <= t <= 2000):
            raise ValueError()
        action.slide(x, y, u, v, t)
    elif op == "keys":
        if not 1 <= len(a["text"]) <= 300:
            raise ValueError()
        action.keys(a["text"], interval=25)
    elif op == "home":
        action.home()
    else:
        raise ValueError("unsupported action")
    if op != "launch":
        return dict(action=op)
    return dict(action=op, front=str(getattr(system.app_current(), "bundle_id", "")))


async def respond(c, job, recent):
    msg = unseal(c["key"], job["box"], 12)
    uid = job["id"]
    if msg.get("id") != uid or msg.get("device") != c["name"] or uid in recent:
        raise ValueError()
    recent.append(uid)
    result = {"device": c["name"], "id": uid}
    try:
        started = time.monotonic()
        import asyncio

        if msg["op"] == "wifi":
            data = await wifi_link(msg["args"])
        elif msg["op"] == "cast":
            data = perform(msg["op"], msg["args"])
        else:
            data = await asyncio.get_running_loop().run_in_executor(
                None, perform, msg["op"], msg["args"]
            )
        data["elapsed_ms"] = round((time.monotonic() - started) * 1000)
        result.update(ok=True, data=data)
    except Exception as e:
        result.update(
            ok=False, error=type(e).__name__ + (" (locked)" if str(e) == "device locked" else "")
        )
    return dict(id=uid, box=seal(c["key"], result))


async def stream(c, recent):
    import websockets, certifi

    ctx = ssl.create_default_context(cafile=certifi.where())
    headers = {"Authorization": "Bearer " + c["token"], "X-Device": c["name"]}
    async with websockets.connect(
        fleet_socket(c, "device-ws"),
        extra_headers=headers,
        ssl=ctx,
        compression=None,
        open_timeout=6,
        close_timeout=2,
        ping_interval=9,
        ping_timeout=10,
        max_size=640000,
    ) as ws:
        while True:
            job = json.loads(await ws.recv())
            await ws.send(json.dumps(await respond(c, job, recent)))


def loop(c):
    import asyncio

    recent = collections.deque(maxlen=128)
    delay = 1
    while True:
        try:
            asyncio.run(stream(c, recent))
        except Exception as e:
            print("WS reconnect", type(e).__name__)
        try:
            job = post(c, c["name"], "poll", c["token"])
            delay = 1
            if job:
                post(c, c["name"], "reply", c["token"], asyncio.run(respond(c, job, recent)))
        except Exception as e:
            print("Relay reconnect", type(e).__name__)
            time.sleep(delay)
            delay = min(15, delay * 2)


threading.Thread(target=_sweep_files,daemon=True).start()
loop(DEVICE)
