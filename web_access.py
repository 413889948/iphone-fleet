import os, base64, json, time, secrets, asyncio, hashlib, hmac
from pathlib import Path
from cryptography.fernet import Fernet, InvalidToken
from aiohttp import web

PUBLIC = bool(os.getenv("FLEET_PUBLIC"))
from site_config import ORIGIN, BIND

ROOT = Path(__file__).resolve().parent
VAULT = Path(os.getenv("CREDENTIALS_DIRECTORY", "/nonexistent"))
sessions = {}
active = None
worker_seen = 0
queue = asyncio.Queue(1)
waiting = {}


def config():
    if not PUBLIC:
        return json.loads((Path.home() / ".config/iphone-cloud/controller.json").read_text())
    if not active:
        raise RuntimeError("尚未解锁")
    return active


def age_out():
    for key in list(sessions):
        if sessions[key] < time.time():
            sessions.pop(key)


def logged(r):
    age_out()
    return r.headers.get("Authorization", "").removeprefix("Bearer ") in sessions


async def identity(r):
    global active
    if not PUBLIC:
        raise web.HTTPNotFound()
    age_out()
    if r.path == "/logout":
        sessions.pop(r.headers.get("Authorization", "").removeprefix("Bearer "), None)
        return web.json_response({})
    try:
        key = (await r.json())["key"].strip()
        if len(key) != 44:
            raise ValueError()
        unlocked = json.loads(Fernet(key.encode()).decrypt((VAULT / "vault").read_bytes()))
    except Exception:
        await asyncio.sleep(0.7)
        return web.json_response({"error": "访问密钥不正确"}, status=401)
    if "load_enrolled" in r.app:
        r.app["load_enrolled"](unlocked)
    active = unlocked
    token = secrets.token_urlsafe(32)
    if len(sessions) >= 12:
        sessions.pop(next(iter(sessions)))
    sessions[token] = time.time() + 8 * 3600
    return web.json_response({"session": token})


async def worker(r):
    global worker_seen
    if not PUBLIC:
        raise web.HTTPNotFound()
    digest = hashlib.sha256(r.headers.get("Authorization", "").encode()).hexdigest()
    if not hmac.compare_digest(digest, (VAULT / "worker.digest").read_text().strip()):
        raise web.HTTPUnauthorized()
    worker_seen = time.time()
    if r.path == "/claim":
        try:
            item = await asyncio.wait_for(queue.get(), 18)
            if item["id"] in waiting:
                return web.json_response(item)
        except asyncio.TimeoutError:
            pass
        return web.json_response({})
    a = await r.json()
    fut = waiting.get(a["id"])
    if fut and not fut.done():
        fut.set_result(a.get("result"))
    return web.json_response({})


async def remote_plan(text, targets):
    if time.time() - worker_seen > 45:
        raise RuntimeError("本机 Codex 未连接，请唤醒 Mac 后再试")
    key = secrets.token_hex(12)
    fut = waiting[key] = asyncio.get_running_loop().create_future()
    try:
        if queue.full():
            raise RuntimeError("规划队列繁忙")
        queue.put_nowait({"id": key, "text": text, "targets": targets})
        result = await asyncio.wait_for(fut, 117)
        if not result:
            raise RuntimeError("本机 Codex 规划失败，请检查登录与网络")
        return result
    finally:
        waiting.pop(key, None)
