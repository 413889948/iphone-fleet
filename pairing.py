"""Browser consent for a device-scoped stdio MCP client. No admin key in clipboard."""

import asyncio, hashlib, json, re, time
from aiohttp import web
from cryptography.fernet import Fernet
from client import scoped_command
import web_access as auth


def register(app, db, locks, jobs):
    db.execute(
        "CREATE TABLE IF NOT EXISTS clients(id TEXT PRIMARY KEY, device TEXT, expires INTEGER, box BLOB)"
    )
    pending = {}

    async def manage(r):
        if not auth.PUBLIC:
            raise web.HTTPNotFound()
        a = await r.json()
        now = int(time.time())
        for key, (_, deadline) in list(pending.items()):
            if deadline <= now:
                pending.pop(key)
        db.execute("DELETE FROM clients WHERE expires<=?", (now,))
        key, op = a.get("id", ""), a.get("op", "list")
        if op == "allow":
            dev = a["device"]
            if dev not in auth.config()["devices"] or not re.fullmatch("[0-9a-f]{64}", key):
                raise ValueError()
            if len(pending) >= 32:
                raise RuntimeError("请稍后再试")
            pending[key] = dev, now + 180
        elif op == "remove":
            pending.pop(key, None)
            db.execute("DELETE FROM clients WHERE id=?", (key,))
        db.commit()
        rows = [dict(id=k, device=d, expires=e, waiting=True) for k, (d, e) in pending.items()]
        rows.extend(
            dict(row)
            for row in db.execute("SELECT id,device,expires FROM clients ORDER BY expires DESC")
        )
        return web.json_response({"clients": rows})

    async def deliver(cfg, dev, a):
        if a.get("op") != "transfer" or dev not in cfg["devices"] or a.get("device") != dev:
            raise web.HTTPForbidden()
        packet = a["args"]
        fields = {"id", "kind", "name", "size", "offset", "data", "digest"}
        if not isinstance(packet, dict) or set(packet) not in (fields, {"id", "cancel"}):
            raise ValueError()
        if dev in jobs:
            raise RuntimeError("设备正忙")
        async with locks[dev]:
            if dev in jobs:
                raise RuntimeError("设备正忙")
            try:
                result = await asyncio.to_thread(scoped_command, cfg, "transfer", dev, **packet)
            except Exception:
                raise RuntimeError("传输未确认，请检查手机、工程版本和剩余空间") from None
        return web.json_response(result, headers={"Cache-Control": "no-store"})

    async def transfer(r):
        if auth.PUBLIC and "Origin" not in r.headers:
            return await rpc(r)
        if auth.PUBLIC and not auth.logged(r):
            raise web.HTTPUnauthorized()
        a = await r.json()
        return await deliver(auth.config(), a["device"], a)

    async def rpc(r):
        if not auth.PUBLIC:
            raise web.HTTPNotFound()
        s = r.headers.get("Authorization", "").removeprefix("Bearer ")
        if not re.fullmatch("[A-Za-z0-9_-]{43}=", s):
            raise web.HTTPUnauthorized()
        key = hashlib.sha256(s.encode()).hexdigest()
        cipher = Fernet(s.encode())
        a = await r.json()
        op = a["op"]
        now = int(time.time())
        if r.path == "/transfer" and op != "transfer":
            raise web.HTTPForbidden()
        if op == "connect" and key in pending:
            dev, deadline = pending.pop(key)
            if deadline <= now or not auth.active:
                raise web.HTTPUnauthorized()
            cfg = auth.config()
            subset = dict(admin=cfg["admin"], devices={dev: dict(key=cfg["devices"][dev]["key"])})
            with db:
                db.execute(
                    "INSERT OR REPLACE INTO clients VALUES (?,?,?,?)",
                    (key, dev, now + 30 * 86400, cipher.encrypt(json.dumps(subset).encode())),
                )
        row = db.execute("SELECT * FROM clients WHERE id=? AND expires>?", (key, now)).fetchone()
        if not row:
            raise web.HTTPUnauthorized()
        dev = row["device"]
        if op == "connect":
            return web.json_response({"device": dev, "expires": row["expires"]})
        cfg = json.loads(cipher.decrypt(row["box"]))
        if op == "transfer" and r.path == "/transfer":
            return await deliver(cfg, dev, a)
        if op not in ("list", "status", "screen", "home", "keys", "launch", "tap", "swipe"):
            raise web.HTTPForbidden()
        if op != "list" and a["device"] != dev:
            raise web.HTTPForbidden()
        args = a.get("args", {})
        if not isinstance(args, dict) or any(k in args for k in ("cfg", "device", "op")):
            raise ValueError()
        if dev in jobs or locks[dev].locked():
            raise RuntimeError("设备正忙")
        async with locks[dev]:
            try:
                result = await asyncio.to_thread(scoped_command, cfg, op, dev, **args)
            except Exception:
                raise RuntimeError("未收到回执，先核对手机再操作") from None
        if op == "list":
            result = {dev: result[dev]} if dev in result else {}
        return web.json_response(result, headers={"Cache-Control": "no-store"})

    app.router.add_post("/api/clients", manage)
    app.router.add_post("/connect", rpc)
    app.router.add_post("/transfer", transfer)
