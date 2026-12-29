import asyncio, secrets, hashlib
from aiohttp.test_utils import TestClient, TestServer
from relay import create


def digest(s):
    return hashlib.sha256(s.encode()).hexdigest()


def headers(t):
    return {"Authorization": "Bearer " + t, "X-Device": "x"}


async def main():
    app = create(dict(admin=digest("admin"), devices={"x": digest("phone")}))
    async with TestClient(TestServer(app)) as cli:
        async with cli.ws_connect("/v1/ws", headers=headers("phone")) as ws:
            uid = secrets.token_hex(16)
            r = asyncio.create_task(
                cli.post("/v1/run", headers=headers("admin"), json=dict(id=uid, box="cmd"))
            )
            assert (await ws.receive_json())["box"] == "cmd"
            await ws.send_json(dict(id="wrong", box="wrong"))
            await ws.send_json(dict(id=uid, box="ack"))
            assert (await (await r).json())["box"] == "ack"
    print("PASS websocket roundtrip, invalid reply ignored")


asyncio.run(main())
