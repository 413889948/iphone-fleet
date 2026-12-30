"""Loopback only. Live image data stays in memory; plans require explicit confirmation."""

import time, asyncio, secrets, base64, sqlite3, contextlib
from aiohttp import web
from client import command
import web_access as auth
from site_config import REPOSITORY
import gateway
from planner import validate
from planner import PRIVATE, ROOT, config, parse, make_plan
from collections import defaultdict
from pathlib import Path
import os

os.umask(0o077)
PORT = 17461
HOST = f"127.0.0.1:{PORT}"
NONCE = secrets.token_urlsafe(32)
db = sqlite3.connect(PRIVATE / "tasks.db")
db.row_factory = sqlite3.Row
db.execute(
    "create table if not exists tasks(id text primary key,device text,kind text,title text,started int,total int,done int,state text,result text)"
)
db.execute(
    "update tasks set state='中断',result='管理台重启，检查手机后再操作' where state='执行中'"
)
db.commit()
locks = defaultdict(asyncio.Lock)
frames = {}
jobs = {}
plans = {}
fleet = {}
updated = 0
planning = asyncio.Lock()
refresh_lock = asyncio.Lock()
labels = dict(
    launch="打开应用",
    tap="点击屏幕",
    swipe="滑动屏幕",
    home="返回主屏幕",
    keys="输入文字",
    status="检查设备",
    screen="查看画面",
)


def fault(exc):
    msg = str(exc)
    if "locked" in msg:
        return "设备已锁定，请在手机上解锁"
    if "409" in msg:
        return "设备正忙，稍后再试"
    if "503" in msg:
        return "手机暂时离线"
    if "401" in msg:
        return "云端身份验证失败"
    if isinstance(exc, ValueError):
        return "请核对任务和操作参数"
    if isinstance(exc, RuntimeError) and msg.startswith("Codex"):
        return msg
    return "未收到完整回执，请先刷新画面核对结果"


async def invoke(op, dev, **args):
    try:
        return await asyncio.to_thread(command, op, dev, **args)
    except Exception as ex:
        raise RuntimeError(fault(ex)) from None


async def devices(force=False):
    global fleet, updated
    async with refresh_lock:
        if force or time.time() - updated > 3:
            fleet = await invoke("list", "")
            updated = time.time()
    return fleet


def record(job, **updates):
    job.update(updates)
    db.execute(
        "replace into tasks values(:id,:device,:kind,:title,:started,:total,:done,:state,:result)",
        job,
    )
    db.execute(
        "delete from tasks where id not in (select id from tasks order by started desc limit 120)"
    )
    db.commit()


def view(dev):
    f = frames.get(dev)
    if f and time.time() - f["at"] > 90:
        frames.pop(dev, None)
        f = None
    return {k: v for k, v in f.items() if k != "jpeg"} if f else None


async def step(dev, st):
    op = st["op"]
    args = parse(op, st["value"])
    if op == "wait":
        await asyncio.sleep(args["seconds"])
        return ""
    if op not in ("status", "screen"):
        frames.pop(dev, None)
    data = await invoke(op, dev, **args)
    if op == "screen":
        frames[dev] = {**data, "id": secrets.token_hex(8), "at": time.time()}
        return "已更新画面"
    if op == "status":
        return (
            "iOS "
            + str(data["version"])
            + " · "
            + ("已锁定" if data["locked"] else "已解锁")
            + f" · {data['width']} × {data['height']}"
        )
    return "已执行"


async def run(dev, job, steps, stop):
    try:
        async with locks[dev]:
            for i, st in enumerate(steps):
                if stop.is_set():
                    break
                result = await step(dev, st)
                record(job, done=i + 1, result=result or job["result"])
            record(
                job, state="已停止" if stop.is_set() and job["done"] < job["total"] else "已完成"
            )
    except Exception as e:
        record(job, state="未完成", result=str(e) if isinstance(e, RuntimeError) else fault(e))
    finally:
        jobs.pop(dev, None)


def schedule(t, kind):
    dev = t["device"]
    job = dict(
        id=secrets.token_hex(8),
        device=dev,
        title=t["title"][:64],
        kind=kind,
        started=int(time.time() * 1000),
        total=len(t["steps"]),
        done=0,
        state="执行中",
        result="",
    )
    record(job)
    stop = asyncio.Event()
    jobs[dev] = (job, stop, asyncio.create_task(run(dev, job, t["steps"], stop)))
    return job["id"]


def response(x):
    return web.json_response(x)


@web.middleware
async def check(r, handler):
    if auth.PUBLIC:
        if r.host != auth.ORIGIN[8:]:
            raise web.HTTPForbidden()
    elif r.host != HOST:
        raise web.HTTPForbidden()
    if (
        r.method == "POST"
        and r.path not in ("/claim", "/finish", "/connect", "/join")
        and not (auth.PUBLIC and r.path == "/transfer" and "Origin" not in r.headers)
        and not r.path.startswith("/publish/")
    ):
        if (
            r.headers.get("Origin") != (auth.ORIGIN if auth.PUBLIC else "http://" + HOST)
            or r.headers.get("X-Panel") != NONCE
            or r.content_type != "application/json"
        ):
            raise web.HTTPForbidden()
    if auth.PUBLIC and r.path.startswith("/api/") and not auth.logged(r):
        raise web.HTTPUnauthorized()
    try:
        if r.path == "/transfer":
            if r.content_type != "application/json" or r.headers.get("Content-Encoding"):
                raise web.HTTPBadRequest()
            r = r.clone(client_max_size=400 * 1024)
        res = await handler(r)
    except web.HTTPException:
        raise
    except (ValueError, KeyError, TypeError, IndexError):
        res = web.json_response({"error": "请检查请求参数"}, status=400)
    except RuntimeError as e:
        res = web.json_response({"error": str(e)}, status=409)
    except asyncio.TimeoutError:
        res = web.json_response({"error": "请求超时，请核对设备状态"}, status=504)
    if r.path == "/logout":
        await gateway.clean()
    if res.prepared:
        return res
    res.headers.update(
        {
            "Cache-Control": "no-store",
            "X-Frame-Options": "DENY",
            "Referrer-Policy": "no-referrer",
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "default-src 'self'; connect-src 'self' wss://"
            + auth.ORIGIN[8:]
            + " ws://127.0.0.1:17461; media-src 'self' blob:; style-src 'self' 'unsafe-inline'; img-src 'self' blob:; frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
        }
    )
    return res


async def page(r):
    name = r.match_info.get("path") or "index.html"
    if name not in [
        "index.html",
        "app.js",
        "gestures.js",
        "transfer.js",
        "transfer.css",
        "connect.js",
        "join.js",
        "join.css",
        "native.js",
        "app.css",
        "sprite.svg",
        "brand.svg",
    ]:
        raise web.HTTPNotFound()
    content = (
        (ROOT / "static" / name)
        .read_text()
        .replace("%%NONCE%%", NONCE)
        .replace("%%ORIGIN%%", auth.ORIGIN)
        .replace("%%REPOSITORY%%", REPOSITORY)
        .replace("%%PUBLIC%%", str(int(auth.PUBLIC)))
    )
    return web.Response(
        text=content,
        content_type={
            "html": "text/html",
            "js": "application/javascript",
            "css": "text/css",
            "svg": "image/svg+xml",
        }[name.split(".")[-1]],
    )


async def api(r):
    method = r.match_info["op"]
    a = await r.json()
    dev = a.get("device", "")
    if method == "board":
        data = await devices(a.get("force") is True)
        return response(
            dict(
                worker=not auth.PUBLIC or time.time() - auth.worker_seen < 45,
                devices={
                    k: {
                        **v,
                        "native": native.state(k),
                        "frame": view(k),
                        "job": jobs[k][0] if k in jobs else None,
                    }
                    for k, v in data.items()
                },
                history=[
                    dict(x)
                    for x in db.execute("select * from tasks order by started desc limit 80")
                ],
                now=time.time(),
            )
        )
    if method == "plan":
        if planning.locked():
            raise RuntimeError("另一个分配计划生成中")
        targets = a["targets"]
        text = a["text"].strip()
        data = await devices()
        if not 0 < len(text) <= 900 or not targets or not all(data[x]["online"] for x in targets):
            raise RuntimeError("请选择在线手机并输入任务")
        async with planning:
            plan = validate(
                await (auth.remote_plan if auth.PUBLIC else make_plan)(text, targets), targets
            )
        key = secrets.token_urlsafe(20)
        for k in list(plans):
            if plans[k][0] < time.time():
                plans.pop(k)
        if plan["tasks"]:
            plans[key] = (time.time() + 300, plan)
        return response(dict(plan=plan, key=key))
    if method == "commit":
        data = await devices(True)
        expiry, p = plans.get(a["key"], (0, None))
        if expiry < time.time():
            raise RuntimeError("计划已执行或已过期，请重新生成")
        if any(t["device"] in jobs or not data[t["device"]]["online"] for t in p["tasks"]):
            raise RuntimeError("目标设备离线或正在执行，请稍后确认")
        plans.pop(a["key"])
        return response([schedule(t, "AI") for t in p["tasks"]])
    if dev not in config()["devices"]:
        raise web.HTTPNotFound()
    if method == "video" and auth.PUBLIC:
        if a["action"] == "start":
            if dev in jobs:
                raise RuntimeError("设备正在执行任务")
            async with locks[dev]:
                return response(await gateway.startfeed(r, dev, invoke))
        return response(await gateway.video(r, a))
    if method == "stop":
        if dev in jobs and jobs[dev][0]["id"] == a["id"]:
            jobs[dev][1].set()
        return response({})
    if method == "frame":
        f = view(dev)
        if f and f["id"] == a.get("id"):
            return web.Response(
                body=base64.b64decode(frames[dev]["jpeg"]), content_type="image/jpeg"
            )
        raise web.HTTPNotFound()
    if method == "watch":
        if any(f["dev"] == dev for f in gateway.feeds.values()):
            return response({"busy": True})
        if dev in jobs or locks[dev].locked():
            return response({"busy": True})
        async with locks[dev]:
            if not view(dev) or time.time() - frames[dev]["at"] > 1 or a.get("full"):
                if not a.get("full") and fleet.get(dev, {}).get("transport") == "wss":
                    preview = await invoke("preview", dev)
                    if preview.get("scaled"):
                        frames[dev] = {**preview, "id": secrets.token_hex(8), "at": time.time()}
                    else:
                        await step(dev, {"op": "screen", "value": ""})
                else:
                    await step(dev, {"op": "screen", "value": ""})
        return response(view(dev))
    if method == "manual":
        if dev in jobs:
            raise RuntimeError("设备已有任务")
        op = a["op"]
        val = a.get("value", "")
        if op not in labels:
            raise ValueError()
        parse(op, val)
        if op in ("tap", "swipe") and (
            not view(dev)
            or a.get("frame") != frames[dev]["id"]
            or time.time() - frames[dev]["at"] > 35
        ):
            raise RuntimeError("画面已变化或过期，请核对后再操作")
        return response(
            {
                "id": schedule(
                    dict(device=dev, title=labels[op], steps=[dict(op=op, value=val)]), "手动"
                )
            }
        )
    raise web.HTTPNotFound()


async def control(r):
    direct = None
    if r.headers.get("Origin") != (auth.ORIGIN if auth.PUBLIC else "http://" + HOST):
        raise web.HTTPForbidden()
    ws = web.WebSocketResponse(heartbeat=15, compress=False, max_msg_size=6000)
    await ws.prepare(r)
    try:
        hello = await ws.receive_json(timeout=6)
        user = hello.get("session", "")
        if hello.get("nonce") != NONCE or auth.PUBLIC and auth.sessions.get(user, 0) < time.time():
            await ws.close(code=1008)
            return ws
        await ws.send_json({"ready": True})
        async for msg in ws:
            if msg.type != web.WSMsgType.TEXT:
                break
            if auth.PUBLIC and auth.sessions.get(user, 0) < time.time():
                break
            a = msg.json()
            dev = a["device"]
            op = a["op"]
            val = a.get("value", "")
            job = None
            try:
                if not auth.PUBLIC and op in ("wifi", "close-wifi"):
                    if direct:
                        await direct.close()
                        direct = None
                    info = {}
                    if op == "wifi":
                        import wifi

                        if dev not in config()["devices"] or dev in jobs:
                            raise RuntimeError("设备不可用")
                        direct = wifi.Direct(dev, ws)
                        try:
                            async with locks[dev]:
                                info = await direct.start(invoke)
                        except Exception:
                            await direct.close()
                            direct = None
                            raise RuntimeError(
                                "直连未建立，请确认同一 Wi-Fi 且手机已解锁"
                            ) from None
                    await ws.send_json(dict(id=a["id"], data=info))
                    continue
                via_lan = direct and direct.dev == dev and a.get("video") == direct.sid
                if a.get("video") and not auth.PUBLIC and not via_lan:
                    raise RuntimeError("直连会话已结束，请重新连接")
                if dev not in config()["devices"] or op not in labels or op == "screen":
                    raise ValueError()
                args = parse(op, val)
                if dev in jobs:
                    raise RuntimeError("设备正在执行任务")
                async with locks[dev]:
                    if dev in jobs:
                        raise RuntimeError("设备正在执行任务")
                    if auth.PUBLIC and auth.sessions.get(user, 0) < time.time():
                        break
                    if op in ("tap", "swipe") and not via_lan:
                        video = gateway.sessions.get(a.get("video"))
                        if not native.valid(a.get("video"), user, dev) and not (
                            video
                            and video.owner
                            and video.owner == user
                            and video.dev == dev
                            and video.expires > time.time()
                        ):
                            if (
                                not view(dev)
                                or a.get("frame") != frames[dev]["id"]
                                or time.time() - frames[dev]["at"] > 35
                            ):
                                raise RuntimeError("画面已过期，请刷新")
                    job = dict(
                        id=secrets.token_hex(8),
                        device=dev,
                        title=labels[op],
                        kind="手动",
                        started=int(time.time() * 1000),
                        total=1,
                        done=0,
                        state="执行中",
                        result="",
                    )
                    record(job)
                    if op != "status":
                        frames.pop(dev, None)
                    data = (
                        await direct.command(op, args) if via_lan else await invoke(op, dev, **args)
                    )
                    result = (
                        "已执行"
                        if op != "status"
                        else f"iOS {data['version']} · {data['width']} × {data['height']} · "
                        + ("已锁定" if data["locked"] else "已解锁")
                    )
                    record(job, state="已完成", done=1, result=result)
                    await ws.send_json(dict(id=a["id"], data=data))
            except (ValueError, RuntimeError, KeyError, TypeError) as e:
                error = str(e) if isinstance(e, RuntimeError) else fault(e)
                if job:
                    record(job, state="未完成", result=error)
                await ws.send_json(dict(id=a.get("id"), error=error))
    except (ValueError, AttributeError, TypeError, KeyError, ConnectionError, asyncio.TimeoutError):
        pass
    finally:
        if direct:
            await direct.close()
        await ws.close()
    return ws


async def expire(app):
    async def task():
        while True:
            await asyncio.sleep(15)
            auth.age_out()
            await gateway.clean()
            if auth.PUBLIC and not auth.sessions and not jobs:
                auth.active = None
                frames.clear()
                plans.clear()
            for d in list(frames):
                view(d)
            for k in list(plans):
                if plans[k][0] < time.time():
                    plans.pop(k)

    t = asyncio.create_task(task())
    yield
    t.cancel()
    for _, stop, _ in jobs.values():
        stop.set()


app = web.Application(middlewares=[check], client_max_size=24000)
for path in ("/login", "/logout"):
    app.router.add_post(path, auth.identity)
for path in ("/claim", "/finish"):
    app.router.add_post(path, auth.worker)
import pairing, native_link

native = native_link.Native(app, NONCE, HOST, locks, jobs)
pairing.register(app, db, locks, jobs)
if auth.PUBLIC:
    import invitations
    invitations.register(app, db, locks, jobs)
app.cleanup_ctx.append(expire)
app.router.add_get("/control", control)
app.router.add_get("/device-ws", gateway.device)
app.router.add_get("/feed", gateway.feed)
app.router.add_route("*", "/publish/{key}/whip", gateway.publish)
app.router.add_route("*", "/publish/{key}/whip/{sid}", gateway.publish)
app.router.add_get("/{path:.*}", page)
app.router.add_post("/api/{op}", api)
if __name__ == "__main__":
    web.run_app(
        app,
        host=auth.BIND if auth.PUBLIC else "127.0.0.1",
        port=PORT,
        access_log=None,
        print=None,
        shutdown_timeout=3,
    )
