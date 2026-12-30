"""One authenticated long poll per device. No persistent command queue or media files."""

import asyncio, hashlib, hmac, json, re, sys, time, sqlite3, os
from aiohttp import web
from pathlib import Path


class Device:
    def __init__(self, digest):
        self.digest = digest
        self.last = None
        self.polling = False
        self.ws = None
        self.job = None
        self.wake = asyncio.Event()

    def info(self):
        age = None if self.last is None else round(time.monotonic() - self.last, 1)
        live = self.ws is not None and not self.ws.closed
        return dict(
            online=live or age is not None and age < 24,
            waiting=self.polling or live,
            transport="wss" if live else "poll",
            busy=self.job is not None,
            seconds_since_poll=age,
        )


def create(config, registry=":memory:"):
    devices = {k: Device(v) for k, v in config["devices"].items()}

    db = sqlite3.connect(registry)
    db.execute("CREATE TABLE IF NOT EXISTS enrolled(id TEXT PRIMARY KEY, digest TEXT, grant TEXT)")
    for name, digest in db.execute("SELECT id,digest FROM enrolled"):
        if name in devices:
            raise RuntimeError("duplicate Fleet identity")
        devices[name] = Device(digest)

    async def cleanup(app):
        db.close()

    async def enroll(r):
        # Local-only endpoint, deliberately outside all public proxy locations.
        if r.remote not in ("127.0.0.1", "::1"):
            raise web.HTTPForbidden()
        verify(r, config["admin"])
        a = await r.json()
        dev = a["device"]
        if not re.fullmatch("usb-[0-9a-f]{16}", dev) or dev in config["devices"]:
            raise web.HTTPForbidden()
        d = devices.get(dev)
        if a["action"] == "add":
            digest, grant = a["digest"], a["grant"]
            if not re.fullmatch("[0-9a-f]{64}", digest) or len(grant) > 2048:
                raise web.HTTPBadRequest()
            if d and d.digest != digest:
                raise web.HTTPConflict()
            with db:
                db.execute("INSERT OR IGNORE INTO enrolled VALUES(?,?,?)", (dev, digest, grant))
            if not d:
                devices[dev] = Device(digest)
        elif a["action"] == "remove":
            with db:
                db.execute("DELETE FROM enrolled WHERE id=?", (dev,))
            if d:
                devices.pop(dev)
                d.wake.set()
                if d.ws is not None:
                    await d.ws.close()
        else:
            raise web.HTTPBadRequest()
        return web.json_response({"ok": True})

    def verify(r, digest):
        token = r.headers.get("Authorization", "")
        if not token.startswith("Bearer ") or not hmac.compare_digest(
            hashlib.sha256(token[7:].encode()).hexdigest(), digest
        ):
            raise web.HTTPUnauthorized()

    async def ws_device(r):
        d = devices.get(r.headers.get("X-Device", ""))
        if not d:
            raise web.HTTPUnauthorized()
        verify(r, d.digest)
        if d.ws is not None or d.polling or d.job:
            raise web.HTTPConflict()
        ws = web.WebSocketResponse(heartbeat=10, compress=False, max_msg_size=3100000)
        d.ws = ws
        try:
            await ws.prepare(r)
            d.last = time.monotonic()
            async for m in ws:
                if m.type != web.WSMsgType.TEXT:
                    break
                d.last = time.monotonic()
                body = m.json()
                job = d.job
                if (
                    job
                    and job.get("ws") is ws
                    and not job["future"].done()
                    and body.get("id") == job["wire"]["id"]
                    and isinstance(body.get("box"), str)
                ):
                    job["future"].set_result(dict(id=body["id"], box=body["box"]))
        finally:
            d.ws = None
            d.last = None
            if d.job and d.job.get("ws") is ws and not d.job["future"].done():
                d.job["future"].set_exception(ConnectionError())
        return ws

    async def api(r):
        op = r.match_info["op"]
        device = r.headers.get("X-Device", "")
        d = devices.get(device)
        if op in ("poll", "reply"):
            if d is None:
                raise web.HTTPUnauthorized()
            verify(r, d.digest)
        else:
            verify(r, config["admin"])
            if op == "list":
                if device.startswith("usb-"):
                    row = db.execute("SELECT grant FROM enrolled WHERE id=?", (device,)).fetchone()
                    if not row:
                        raise web.HTTPNotFound()
                    return web.json_response({"grant": row[0]})
                return web.json_response({k: v.info() for k, v in devices.items()})
            if d is None:
                raise web.HTTPNotFound()
        if op == "poll":
            if d.polling or d.ws is not None:
                raise web.HTTPConflict()
            d.polling = True
            try:
                d.last = time.monotonic()
                if d.job is None or d.job["sent"]:
                    d.wake.clear()
                    try:
                        await asyncio.wait_for(d.wake.wait(), 12)
                    except asyncio.TimeoutError:
                        pass
                job = d.job
                if job and not job["sent"] and time.monotonic() < job["deadline"]:
                    job["sent"] = True
                    return web.json_response(job["wire"])
                return web.json_response({})
            finally:
                d.polling = False
        try:
            body = await r.json()
        except (ValueError, UnicodeError):
            raise web.HTTPBadRequest()
        if not isinstance(body, dict):
            raise web.HTTPBadRequest()
        if op == "reply":
            job = d.job
            if (
                not job
                or job.get("ws") is not None
                or not job["sent"]
                or job["future"].done()
                or body.get("id") != job["wire"]["id"]
            ):
                raise web.HTTPConflict()
            if not isinstance(body.get("box"), str):
                raise web.HTTPBadRequest()
            job["future"].set_result(dict(id=body["id"], box=body["box"]))
            return web.json_response({"accepted": True})
        if (
            op != "run"
            or not isinstance(body.get("box"), str)
            or len(body["box"]) > 600000
            or not re.fullmatch("[a-f0-9]{32}", str(body.get("id")))
        ):
            raise web.HTTPBadRequest()
        if d.job:
            raise web.HTTPConflict(text="device busy")
        if not d.info()["online"]:
            raise web.HTTPServiceUnavailable(text="device offline")
        wire = dict(id=body["id"], box=body["box"])
        fut = asyncio.get_running_loop().create_future()
        d.job = dict(wire=wire, future=fut, sent=False, deadline=time.monotonic() + 9)
        d.wake.set()
        try:
            if d.ws is not None:
                d.job.update(sent=True, ws=d.ws)
                await asyncio.wait_for(d.ws.send_json(wire), 3)
            result = await asyncio.wait_for(fut, 20)
            return web.json_response(result, headers={"Cache-Control": "no-store"})
        except (asyncio.TimeoutError, ConnectionError):
            raise web.HTTPGatewayTimeout(
                text=(
                    "result unknown; inspect device before retrying"
                    if d.job["sent"]
                    else "not delivered"
                )
            )
        finally:
            d.job = None

    app = web.Application(client_max_size=3 * 1024 * 1024)
    app.on_cleanup.append(cleanup)
    app.router.add_post("/internal/enroll", enroll)
    app.router.add_get("/v1/ws", ws_device)
    app.router.add_post("/v1/{op:list|poll|reply|run}", api)
    return app


if __name__ == "__main__":
    cfg = json.loads(Path(sys.argv[1]).read_text())
    state = Path(os.environ["STATE_DIRECTORY"]) / "enrolled.db" if "STATE_DIRECTORY" in os.environ else ":memory:"
    web.run_app(create(cfg, state), host="127.0.0.1", port=19096, access_log=None, shutdown_timeout=3)
