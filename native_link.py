"""On-demand AirPlay video relay. One station, one supported phone, one drag owner."""

import asyncio, hashlib, hmac, secrets, time
from aiohttp import web, WSMsgType
import web_access as auth
from planner import PRIVATE

from site_config import NATIVE_DEVICE as DEVICE


class Native:
    def __init__(self, app, nonce, host, locks, jobs):
        self.nonce, self.host, self.locks, self.jobs = nonce, host, locks, jobs
        self.station = self.owner = None
        self.views = {}
        self.seen = 0
        self.video = self.hid = False
        app.router.add_get("/native-agent", self.agent)
        app.router.add_get("/native", self.view)

    def state(self, dev):
        live = bool(DEVICE) and dev == DEVICE and self.station is not None and time.monotonic() - self.seen < 3
        return dict(online=live, video=live and self.video, hid=live and self.hid)

    def valid(self, key, user, dev):
        return (
            dev == DEVICE
            and key in self.views
            and self.views[key][1] == user
            and self.state(dev)["video"]
        )

    async def release(self, key, op="cancel", **pos):
        if self.owner != key:
            return
        self.owner = None
        self.locks[DEVICE].release()
        if self.station is not None and not self.station.closed:
            await self.station.send_json(dict(op=op, **pos))

    async def agent(self, r):
        digest = hashlib.sha256(r.headers.get("Authorization", "").encode()).hexdigest()
        expected = ((auth.VAULT if auth.PUBLIC else PRIVATE) / "worker.digest").read_text().strip()
        if r.headers.get("Origin") or not hmac.compare_digest(digest, expected):
            raise web.HTTPUnauthorized()
        if self.station is not None:
            raise web.HTTPConflict()
        ws = web.WebSocketResponse(heartbeat=6, compress=False, max_msg_size=1200000)
        await ws.prepare(r)
        self.station = ws
        try:
            while True:
                m = await ws.receive(timeout=4)
                if m.type == WSMsgType.TEXT:
                    data = m.json()
                    self.video, self.hid = bool(data["video"]), bool(data["hid"])
                    self.seen = time.monotonic()
                    if self.owner and (not self.video or not self.hid or data.get("abort")):
                        await self.release(self.owner)
                elif m.type != WSMsgType.BINARY:
                    break
                for key, (client, user) in list(self.views.items()):
                    if client.closed:
                        continue
                    try:
                        if auth.PUBLIC and auth.sessions.get(user, 0) <= time.time():
                            await client.close(code=1008)
                        elif m.type == WSMsgType.TEXT:
                            await client.send_json(
                                dict(self.state(DEVICE), abort=data.get("abort", False))
                            )
                        elif self.video:
                            await asyncio.wait_for(client.send_bytes(m.data), 0.22)
                    except (ConnectionError, TimeoutError):
                        asyncio.create_task(client.close())
        except (ConnectionError, TimeoutError, ValueError, KeyError):
            pass
        finally:
            self.station = None
            self.video = self.hid = False
            for client, _ in list(self.views.values()):
                asyncio.create_task(client.close())
            await ws.close()
        return ws

    async def view(self, r):
        if r.headers.get("Origin") != (auth.ORIGIN if auth.PUBLIC else "http://" + self.host):
            raise web.HTTPForbidden()
        ws = web.WebSocketResponse(heartbeat=10, compress=False, max_msg_size=2048)
        await ws.prepare(r)
        key = secrets.token_hex(18)
        try:
            hello = await ws.receive_json(timeout=5)
            user = hello.get("session", "")
            if (
                hello.get("nonce") != self.nonce
                or auth.PUBLIC
                and auth.sessions.get(user, 0) <= time.time()
            ):
                return ws
            if not self.state(hello["device"])["video"] or len(self.views) >= 4:
                return ws
            self.views[key] = ws, user
            await ws.send_json(dict(self.state(DEVICE), id=key))
            await self.station.send_json(dict(op="watch"))
            while True:
                m = await ws.receive(timeout=1 if key == self.owner else 25)
                if m.type != WSMsgType.TEXT:
                    break
                if auth.PUBLIC and auth.sessions.get(user, 0) <= time.time():
                    break
                a = m.json()
                op = a["op"]
                if op == "ping":
                    continue
                if not self.state(DEVICE)["hid"] or not self.video:
                    break
                if op == "cancel":
                    await self.release(key)
                    continue
                x, y = a["x"], a["y"]
                if type(x) != int or type(y) != int or not 0 <= x < 1125 or not 0 <= y < 2436:
                    break
                if op == "down":
                    if self.locks[DEVICE].locked() or DEVICE in self.jobs:
                        await ws.send_json(dict(error="设备正忙"))
                        continue
                    await self.locks[DEVICE].acquire()
                    self.owner = key
                if key != self.owner:
                    continue
                if op == "up":
                    await self.release(key, "up", x=x, y=y)
                elif op in ("down", "move", "hold"):
                    await self.station.send_json(dict(op=op, x=x, y=y))
                else:
                    break
        except (ConnectionError, TimeoutError, ValueError, KeyError, TypeError, AttributeError):
            pass
        finally:
            self.views.pop(key, None)
            await self.release(key)
            if not self.views and self.station is not None and not self.station.closed:
                await self.station.send_json(dict(op="stop"))
            await ws.close()
        return ws
