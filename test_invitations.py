"""Isolated multi-device approval, persistence, privilege and revocation tests."""
import asyncio
from collections import defaultdict
import json
import secrets
import sqlite3
import tempfile
from pathlib import Path
from unittest.mock import patch
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
import client
import invitations as iv
import relay
import web_access as auth
from wire import unseal, seal


async def test(folder):
    cfg = dict(admin=secrets.token_urlsafe(32), devices={})
    admin = {"Authorization": "Bearer " + secrets.token_urlsafe(32)}
    auth.sessions[admin["Authorization"][7:]] = 10**11
    auth.PUBLIC = True
    auth.active = cfg
    static = dict(admin=iv.digest(cfg["admin"]), devices={"first": iv.digest("test")})
    reg = folder / "registry"
    db = sqlite3.connect(folder / "db")
    db.row_factory = sqlite3.Row
    db.execute("CREATE TABLE clients(id TEXT, device TEXT)")
    app = web.Application()
    iv.register(app, db, defaultdict(asyncio.Lock), {})
    async with TestClient(TestServer(relay.create(static,reg))) as server, TestClient(TestServer(app)) as panel:
        iv.REGISTRY = str(server.make_url("/internal/enroll"))

        async def post(fields, cred=admin, expected=200, route="/api/invitations"):
            async with panel.post(route, json=fields, headers=cred) as r:
                assert r.status == expected, (r.status, expected, route)
                if expected == 200:
                    return await r.json()

        def join(index, op, expected=200, **params):
            return post(dict(op=op, **params), guests[index], expected, "/join")

        guests = [{"Authorization": "Join "+secrets.token_urlsafe(32)} for _ in range(4)]
        assert await join(0, "info") == {"protocol": "fleet-join/1.2"}
        await post({}, guests[0], 401)
        row = await post(dict(op="create",count=2,minutes=30))
        code = row["code"].replace("-","")
        params = dict(code=code,model="iPhone1,1",ios="16.7")
        first = await join(0,"apply",tag="a"*64,**params)
        await join(1,"apply",409,tag="a"*64,**params)
        second = await join(1,"apply",tag="b"*64,**params)
        await join(2,"apply",409,tag="c"*64,**params)
        await join(2,"poll",401)
        assert {"device", "cert_host"}.isdisjoint(await join(0,"poll"))
        assert "code" not in await post({})
        dev = first["id"]
        await post(dict(op="approve",id=dev))
        await post(dict(op="reject",id=second["id"]))
        assert (await join(1,"poll"))["state"] == "denied"
        with patch.object(iv, "CERT_HOST", "relay.example.org"):
            ticket = (await join(0,"poll"))["device"]
            assert ticket["cert_host"] == "relay.example.org"
        assert ticket["id"] == dev and "admin" not in ticket
        await join(0,"tap",403)
        await join(0,"ack")
        assert {"device", "cert_host"}.isdisjoint(await join(0,"poll"))
        with patch("client.scoped_command",return_value={"version":"16.7","locked":False}) as call:
            assert (await join(0,"verify",device="first"))["state"] == "online"
            assert call.call_args.args[2] == dev
        token = {"Authorization":"Bearer "+ticket["token"],"X-Device":dev}
        for endpoint in ("/v1/list","/v1/run","/internal/enroll"):
            r = await server.post(endpoint,headers=token,json={})
            assert r.status == 401, endpoint
        r = await server.post("/v1/poll",headers={**token,"X-Device":"first"},json={})
        assert r.status == 401
        owner = {"Authorization":"Bearer "+cfg["admin"]}
        r = await server.post("/v1/list",headers={**owner,"X-Device":dev},json={})
        result = json.loads(client.grant_cipher(cfg).decrypt((await r.json())["grant"].encode()))
        assert result == {"key":ticket["key"], "id":dev}
        clean = dict(admin=cfg["admin"],devices={})
        app["load_enrolled"](clean)
        assert clean["devices"][dev]["key"] == ticket["key"]
        async with TestClient(TestServer(relay.create(static,reg))) as restarted:
            r = await restarted.post("/v1/list",headers=owner)
            assert dev in await r.json()
        ws = await server.ws_connect("/v1/ws",headers=token)
        uid = secrets.token_hex(16)
        msg = dict(id=uid,box=seal(ticket["key"],dict(id=uid,device=dev,op="status")))
        job = asyncio.create_task(server.post("/v1/run",headers={**owner,"X-Device":dev},json=msg))
        pkt = await ws.receive_json(timeout=4)
        assert unseal(ticket["key"],pkt["box"],30)["device"] == dev
        await ws.send_json(dict(id=uid,box="received"))
        assert (await (await job).json())["box"] == "received"
        await ws.close()
        await post(dict(op="revoke",id=dev))
        assert (await join(0,"poll"))["state"] == "revoked"
        assert (await server.post("/v1/poll",headers=token)).status == 401
        assert list(await (await server.post("/v1/list",headers=owner)).json()) == ["first"]
        row = await post(dict(op="create",count=1,minutes=30))
        await post(dict(op="disable",id=row["invites"][0]["id"]))
        await join(3,"apply",409,tag="d"*64,**dict(params,code=row["code"].replace("-","")))
        print("PASS quotas, isolation, owner grants, restart, WSS, revoke, disable")
    db.close()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        asyncio.run(test(Path(tmp)))
