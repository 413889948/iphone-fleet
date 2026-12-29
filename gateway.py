"""WebSocket tunnel for authenticated phones, restricted WHIP and WHEP signaling."""

import asyncio, time, secrets, re, contextlib
from urllib.parse import urlsplit
from aiohttp import web, ClientSession, ClientTimeout, WSMsgType, WSServerHandshakeError
import web_access as auth
from collections import namedtuple

MTX = "http://127.0.0.1:8889"
tickets = {}
sessions = {}
Ticket = namedtuple("Ticket", "dev stream expires")
Session = namedtuple("Session", "path owner dev expires")


async def device(r):
    if not auth.PUBLIC or "Origin" in r.headers:
        raise web.HTTPForbidden()
    headers = {k: r.headers.get(k, "") for k in ("Authorization", "X-Device")}
    async with ClientSession() as client:
        try:
            upstream = await client.ws_connect(
                "http://127.0.0.1:19096/v1/ws", headers=headers, heartbeat=10
            )
        except WSServerHandshakeError as e:
            return web.Response(status=e.status)
        async with upstream:
            ws = web.WebSocketResponse(heartbeat=10, compress=False, max_msg_size=3100000)
            await ws.prepare(r)

            async def pipe(src, dst):
                async for msg in src:
                    if msg.type != WSMsgType.TEXT:
                        break
                    await dst.send_str(msg.data)

            tasks = [asyncio.create_task(pipe(*p)) for p in ((ws, upstream), (upstream, ws))]
            try:
                await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            finally:
                for t in tasks:
                    t.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)
            return ws


def owner(r):
    return r.headers.get("Authorization", "").removeprefix("Bearer ")


async def stop(sid):
    s = sessions.pop(sid, None)
    if s:
        with contextlib.suppress(Exception):
            async with ClientSession(timeout=ClientTimeout(total=3)) as c:
                async with c.delete(MTX + s.path):
                    pass


async def clean():
    for token, f in list(feeds.items()):
        if f["owner"] not in auth.sessions or f["expiry"] < time.time():
            await endfeed(token)
    for sid, s in list(sessions.items()):
        if time.time() > s.expires or (s.owner and s.owner not in auth.sessions):
            await stop(sid)
    for key, t in list(tickets.items()):
        if time.time() > t.expires:
            tickets.pop(key, None)
            for sid, s in list(sessions.items()):
                if s.path.startswith("/" + t.stream + "/"):
                    await stop(sid)


async def offer(t, mode, sdp, who=""):
    if not isinstance(sdp, str) or not sdp.startswith("v=0") or len(sdp) > 22000:
        raise web.HTTPBadRequest()
    path = "/" + t.stream + "/" + mode
    if sum(s.dev == t.dev and bool(s.owner) == bool(who) for s in sessions.values()) >= (
        4 if who else 1
    ):
        raise RuntimeError("连接数量已达上限，请先断开旧连接")
    async with ClientSession(timeout=ClientTimeout(total=10)) as c:
        async with c.post(
            MTX + path,
            data=sdp.encode(),
            headers={"Content-Type": "application/sdp"},
            allow_redirects=False,
        ) as resp:
            if resp.status != 201:
                raise RuntimeError("未收到推流，请检查广播与网络")
            loc = urlsplit(resp.headers["Location"]).path
            if not re.fullmatch(re.escape(path) + r"/[a-zA-Z0-9_-]+", loc):
                raise RuntimeError("媒体服务响应异常")
            sid = secrets.token_urlsafe(24)
            sessions[sid] = Session(loc, who, t.dev, time.time() + 8 * 3600)
            return dict(id=sid, sdp=await resp.text(), etag=resp.headers.get("ETag", "*"))


async def publish(r):
    if not auth.PUBLIC:
        raise web.HTTPNotFound()
    key = r.match_info["key"]
    sid = r.match_info.get("sid")
    t = tickets.get(key)
    if not t:
        raise web.HTTPNotFound()
    if r.method == "OPTIONS":
        return web.Response(
            headers={
                "Accept-Post": "application/sdp",
                "Accept-Patch": "application/trickle-ice-sdpfrag",
            }
        )
    if sid:
        s = sessions.get(sid)
        if not s or s.dev != t.dev or s.owner or not s.path.startswith("/" + t.stream + "/whip/"):
            raise web.HTTPNotFound()
        if r.method == "DELETE":
            await stop(sid)
            return web.Response(status=204)
        if r.method != "PATCH" or r.content_type != "application/trickle-ice-sdpfrag":
            raise web.HTTPBadRequest()
        async with ClientSession(timeout=ClientTimeout(total=5)) as c:
            async with c.patch(
                MTX + s.path,
                data=await r.read(),
                headers={
                    "Content-Type": r.content_type,
                    "If-Match": r.headers.get("If-Match", "*"),
                },
            ) as a:
                return web.Response(status=a.status)
    if r.method != "POST" or r.content_type != "application/sdp" or t.expires < time.time():
        raise web.HTTPForbidden()
    res = await offer(t, "whip", await r.text())
    return web.Response(
        status=201,
        text=res["sdp"],
        content_type="application/sdp",
        headers={
            "Location": auth.ORIGIN + "/fleet/publish/" + key + "/whip/" + res["id"],
            "ETag": res["etag"],
            "Accept-Patch": "application/trickle-ice-sdpfrag",
        },
    )


async def video(r, a):
    if not auth.PUBLIC:
        raise web.HTTPNotFound()
    dev = a["device"]
    action = a["action"]
    if action in ("closefeed", "keep", "join"):
        token = next(
            (
                k
                for k, f in feeds.items()
                if f["dev"] == dev and f["owner"] == owner(r) and f["ticket"].stream == a["channel"]
            ),
            None,
        )
        if not token:
            raise RuntimeError("预览已停止")
        f = feeds[token]
        if action == "closefeed":
            await endfeed(token)
        elif action == "join":
            for _ in range(35):
                async with ClientSession(timeout=ClientTimeout(total=2)) as c:
                    async with c.get(
                        "http://127.0.0.1:9997/v3/paths/get/" + f["ticket"].stream
                    ) as res:
                        if res.status == 200 and (await res.json()).get("ready"):
                            break
                if token not in feeds:
                    raise RuntimeError("手机预览中断")
                await asyncio.sleep(0.2)
            return await offer(f["ticket"], "whep", a["sdp"], owner(r))
        else:
            f["expiry"] = time.time() + 15
        return {}
    if action == "stop":
        s = sessions.get(a["id"])
        if s and s.owner == owner(r) and s.dev == dev:
            await stop(a["id"])
        return {}
    if action in ("generate", "revoke"):
        for k, t in list(tickets.items()):
            if t.dev == dev:
                tickets.pop(k)
        for sid, s in list(sessions.items()):
            if s.dev == dev and not any(
                s.path.startswith("/" + f["ticket"].stream + "/") for f in feeds.values()
            ):
                await stop(sid)
        if action == "revoke":
            return {}
        key = secrets.token_urlsafe(32)
        tickets[key] = Ticket(dev, "fleet_" + secrets.token_hex(16), time.time() + 28800)
        return {"url": auth.ORIGIN + "/fleet/publish/" + key + "/whip"}
    t = next((v for v in tickets.values() if v.dev == dev and v.expires > time.time()), None)
    if action == "read" and t:
        return await offer(t, "whep", a["sdp"], owner(r))
    raise RuntimeError("请先生成地址并在手机启动广播")


# Optional AScript uplink for devices without a native WHIP publisher.
# Session-specific capabilities are sent only in an authenticated device command.
import struct, sys
from pathlib import Path

feeds = {}


async def endfeed(token):
    f = feeds.pop(token, None)
    if f and f.get("ws"):
        await f["ws"].close()


async def feed(r):
    if not auth.PUBLIC or "Origin" in r.headers:
        raise web.HTTPForbidden()
    token = owner(r)
    f = feeds.get(token)
    if not f or f.get("ws") or f["expiry"] < time.time() or f["owner"] not in auth.sessions:
        raise web.HTTPUnauthorized()
    ws = web.WebSocketResponse(heartbeat=10, compress=False, max_msg_size=350000, receive_timeout=8)
    f["ws"] = ws
    proc = None
    try:
        await ws.prepare(r)
        proc = await asyncio.create_subprocess_exec(
            "/opt/iphone-cloud/media/rtc-test/bin/python",
            "-IB",
            str(Path(__file__).with_name("encoder.py")),
            f["ticket"].stream,
            stdin=asyncio.subprocess.PIPE,
        )
        async for msg in ws:
            if (
                msg.type != WSMsgType.BINARY
                or f["owner"] not in auth.sessions
                or f["expiry"] < time.time()
            ):
                break
            if not msg.data.startswith((b"F", b"=", b"\xff\xd8")):
                break
            proc.stdin.write(struct.pack("!I", len(msg.data)) + msg.data)
            await proc.stdin.drain()
            await ws.send_str("ok")
    except (ConnectionError, asyncio.TimeoutError):
        pass
    finally:
        feeds.pop(token, None)
        if proc:
            proc.stdin.close()
            try:
                await asyncio.wait_for(proc.wait(), 3)
            except asyncio.TimeoutError:
                proc.kill()
                await proc.wait()
    return ws


async def startfeed(r, dev, invoke):
    if len(feeds) >= 2 or any(x["dev"] == dev for x in feeds.values()):
        raise RuntimeError("已有预览连接，请先停止")
    key = secrets.token_urlsafe(32)
    t = Ticket(dev, "fleet_" + secrets.token_hex(16), time.time() + 1800)
    feeds[key] = dict(owner=owner(r), ticket=t, dev=dev, expiry=time.time() + 15)
    try:
        result = await invoke("cast", dev, ticket=key)
        if not result.get("started"):
            raise RuntimeError("请更新手机脚本")
        return {"channel": t.stream}
    except BaseException:
        await endfeed(key)
        raise
