"""Opt-in USB enrollment. No Fleet session, shell access or control RPC for installers."""
import asyncio
import hashlib
import json
import re
import secrets
import time
from collections import deque

from aiohttp import web, ClientSession, ClientTimeout
from cryptography.fernet import Fernet
import client
import web_access as auth
from site_config import CERT_HOST

REGISTRY = "http://127.0.0.1:19096/internal/enroll"


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def valid(value, pattern):
    if not isinstance(value, str) or not re.fullmatch(pattern, value):
        raise web.HTTPBadRequest()
    return value


def invalid(reason):
    raise web.HTTPConflict(text=json.dumps({"error": reason}), content_type="application/json")


async def update(cfg, device, data=None):
    payload = {"device": device, "action": "remove"}
    if data:
        grant = client.grant_cipher(cfg).encrypt(json.dumps(dict(id=device, key=data["key"])).encode())
        payload.update(action="add", digest=digest(data["token"]), grant=grant.decode())
    try:
        async with ClientSession(timeout=ClientTimeout(total=6)) as session:
            async with session.post(REGISTRY, headers={"Authorization": "Bearer " + cfg["admin"]},
                                    json=payload, allow_redirects=False) as res:
                if res.status == 200 and (await res.json()).get("ok") is True:
                    return
    except Exception:
        pass
    invalid("中继更新未确认，请重新检查并重试相同操作")


def register(app, db, locks, jobs):
    db.executescript("""
        CREATE TABLE IF NOT EXISTS invites(
            id TEXT PRIMARY KEY, hashed TEXT UNIQUE, quota INTEGER, used INTEGER,
            expires INTEGER, disabled INTEGER DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS applicants(
            id TEXT PRIMARY KEY, invite TEXT, proof TEXT UNIQUE, tag TEXT, model TEXT,
            ios TEXT, state TEXT, created INTEGER, deadline INTEGER, box BLOB
        );
        CREATE UNIQUE INDEX IF NOT EXISTS one_active_tag ON applicants(tag)
            WHERE state IN ('pending','adding','approved','active');
    """)
    gate = asyncio.Lock()
    attempts = deque()
    last = {}

    def query(sql, *params):
        return db.execute(sql, params).fetchone()

    def restore(cfg):
        cipher = client.grant_cipher(cfg)
        for row in db.execute("SELECT id,box FROM applicants WHERE state IN ('active','approved')"):
            data = json.loads(cipher.decrypt(row["box"]))
            if data["id"] != row["id"]:
                raise ValueError()
            cfg["devices"][row["id"]] = {"key": data["key"]}

    app["load_enrolled"] = restore

    def expire(now):
        with db:
            db.execute("UPDATE applicants SET state='expired' WHERE state='pending' AND deadline<=?", (now,))
            db.execute("DELETE FROM applicants WHERE state IN ('expired','revoked','denied') AND created<?",
                       (now - 7*86400,))
            db.execute("DELETE FROM invites WHERE expires<?", (now - 7*86400,))

    async def admin(r):
        if not auth.logged(r):
            raise web.HTTPUnauthorized()
        a = await r.json()
        op = a.get("op", "list")
        result = {}
        async with gate:
            cfg = auth.config()
            now = int(time.time())
            expire(now)
            if op == "create":
                n, minutes = a["count"], a["minutes"]
                if type(n) != int or not 1 <= n <= 32 or minutes not in (30, 120, 1440):
                    raise ValueError()
                code = secrets.token_hex(12).upper()
                result["code"] = "-".join(code[i:i+6] for i in range(0, 24, 6))
                with db:
                    db.execute("INSERT INTO invites VALUES (?,?,?,0,?,0)",
                               (secrets.token_hex(6), digest(code), n, now+minutes*60))
            elif op == "disable":
                iid = valid(a["id"], "[a-f0-9]{12}")
                with db:
                    db.execute("UPDATE invites SET disabled=1 WHERE id=?", (iid,))
                    db.execute("UPDATE applicants SET state='denied' WHERE invite=? AND state='pending'", (iid,))
            elif op in ("approve", "reject", "revoke"):
                dev = valid(a["id"], "usb-[a-f0-9]{16}")
                row = query("SELECT * FROM applicants WHERE id=?", dev)
                if not row:
                    raise web.HTTPNotFound()
                state = row["state"]
                if op == "reject" and state == "pending":
                    with db:
                        db.execute("UPDATE applicants SET state='denied' WHERE id=?", (dev,))
                elif op == "approve" and state in ("pending", "adding"):
                    cipher = client.grant_cipher(cfg)
                    if state == "pending":
                        data = dict(id=dev, token=secrets.token_urlsafe(32), key=Fernet.generate_key().decode(),
                                    project="CodexCloud_" + secrets.token_hex(4))
                        with db:
                            db.execute("UPDATE applicants SET state='adding',box=?,deadline=? WHERE id=?",
                                       (cipher.encrypt(json.dumps(data).encode()), now+1800, dev))
                    else:
                        data = json.loads(cipher.decrypt(row["box"]))
                    if data["id"] != dev:
                        raise ValueError()
                    await update(cfg, dev, data)
                    with db:
                        db.execute("UPDATE applicants SET state='approved',deadline=? WHERE id=?", (now+1800, dev))
                    auth.config()["devices"][dev] = {"key": data["key"]}
                elif op == "revoke" and state in ("approved", "active", "adding", "retiring"):
                    if dev in jobs or locks[dev].locked():
                        invalid("设备正在执行任务，请稍后重试")
                    with db:
                        db.execute("UPDATE applicants SET state='retiring' WHERE id=?", (dev,))
                        db.execute("DELETE FROM clients WHERE device=?", (dev,))
                    cfg["devices"].pop(dev, None)
                    await update(cfg, dev)
                    with db:
                        db.execute("UPDATE applicants SET state='revoked',box=NULL WHERE id=?", (dev,))
                else:
                    invalid("申请状态已变化，请刷新")
            elif op != "list":
                raise ValueError()
            result["invites"] = [dict(x) for x in db.execute(
                "SELECT id,quota,used,expires,disabled FROM invites ORDER BY rowid DESC LIMIT 100")]
            result["requests"] = [dict(x) for x in db.execute(
                "SELECT id,invite,model,ios,state,created,deadline FROM applicants "
                "ORDER BY state='pending' DESC,created DESC")]
        return web.json_response(result)

    async def join(r):
        if "Origin" in r.headers or r.content_type != "application/json" or r.headers.get("Content-Encoding"):
            raise web.HTTPForbidden()
        header = valid(r.headers.get("Authorization", ""), "Join [A-Za-z0-9_-]{43}")
        proof = digest(header[5:])
        a = await r.json()
        now = int(time.time())
        op = a["op"]
        if op == "info":
            return web.json_response({"protocol": "fleet-join/1.2"})
        async with gate:
            if op == "apply":
                while attempts and attempts[0] <= now-60:
                    attempts.popleft()
                if len(attempts) >= 240:
                    raise web.HTTPTooManyRequests()
                attempts.append(now)
                expire(now)
                code = valid(a["code"], "[A-F0-9]{24}")
                tag = valid(a["tag"], "[a-f0-9]{64}")
                model = valid(a["model"], r"iPhone\d{1,3},\d{1,3}")
                ios = valid(a["ios"], r"16\.7(?:\.\d{1,3})?")
                inv = query("SELECT * FROM invites WHERE hashed=? AND expires>? AND disabled=0",
                            digest(code), now)
                if not inv or inv["used"] >= inv["quota"]:
                    invalid("邀请码无效、已过期或已用完")
                if query("SELECT 1 FROM applicants WHERE proof=? OR "
                         "(tag=? AND state IN ('pending','approved','adding','active','retiring'))", proof, tag):
                    invalid("已有登记或待处理申请，请核对原接入记录")
                dev = "usb-" + secrets.token_hex(8)
                with db:
                    db.execute("UPDATE invites SET used=used+1 WHERE id=?", (inv["id"],))
                    db.execute("INSERT INTO applicants VALUES(?,?,?,?,?,?,'pending',?,?,NULL)",
                               (dev, inv["id"], proof, tag, model, ios, now, inv["expires"]))
                return web.json_response(dict(id=dev, state="pending"))
            row = query("SELECT * FROM applicants WHERE proof=?", proof)
            if not row:
                raise web.HTTPUnauthorized()
            dev, state = row["id"], row["state"]
            if state == "pending" and row["deadline"] <= now:
                state = "expired"
            result = dict(id=dev, state=state)
            if op == "poll":
                if state == "approved":
                    if row["deadline"] <= now:
                        result["state"] = "expired"
                    elif not auth.active:
                        result["state"] = "locked"
                    else:
                        data = json.loads(client.grant_cipher(auth.config()).decrypt(row["box"]))
                        if data["id"] != dev:
                            raise ValueError()
                        result["device"] = dict(data, cert_host=CERT_HOST)
                return web.json_response(result)
            if op == "ack" and state == "approved" and row["deadline"] > now:
                with db:
                    db.execute("UPDATE applicants SET state='active' WHERE id=?", (dev,))
                return web.json_response(dict(id=dev, state="active"))
            if op != "verify" or state != "active":
                raise web.HTTPForbidden()
            if last.get(dev, 0) > now-5 or locks[dev].locked() or dev in jobs:
                raise web.HTTPTooManyRequests()
            last[dev] = now
            if not auth.active:
                return web.json_response(dict(id=dev, state="locked"))
            cfg = auth.config()
        async with locks[dev]:
            try:
                reply = await asyncio.to_thread(client.scoped_command, cfg, "status", dev)
                ok = reply.get("version") == row["ios"] and not reply["locked"]
            except Exception:
                ok = False
            return web.json_response(dict(id=dev, state="online" if ok else "waiting"))

    app.router.add_post("/api/invitations", admin)
    app.router.add_post("/join", join)
