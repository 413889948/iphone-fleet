import asyncio, secrets, hashlib
from aiohttp.test_utils import TestClient, TestServer
from relay import create
from wire import seal, unseal, Fernet


def digest(s):
    return hashlib.sha256(s.encode()).hexdigest()


async def main():
    tokens = {n: secrets.token_hex(24) for n in ("mac", "a", "b")}
    keys = {n: Fernet.generate_key().decode() for n in ("a", "b")}
    app = create(dict(admin=digest(tokens["mac"]), devices={d: digest(tokens[d]) for d in keys}))
    async with TestClient(TestServer(app)) as cli:

        async def post(op, who, device, body=None, expect=200):
            r = await cli.post(
                "/v1/" + op,
                headers={"Authorization": "Bearer " + tokens[who], "X-Device": device},
                json=body or {},
            )
            assert r.status == expect, (op, expect, r.status)
            if expect == 200:
                return await r.json()

        await post("poll", "a", "b", expect=401)
        await post("list", "b", "a", expect=401)

        async def cycle(d):
            poll = asyncio.create_task(post("poll", d, d))
            for i in range(60):
                if (await post("list", "mac", ""))[d]["waiting"]:
                    break
                await asyncio.sleep(0.02)
            uid = secrets.token_hex(16)
            data = dict(id=uid, box=seal(keys[d], {"device": d, "id": uid, "op": "status"}))
            run = asyncio.create_task(post("run", "mac", d, data))
            wire = await asyncio.wait_for(poll, 3)
            assert unseal(keys[d], wire["box"], 5)["device"] == d and wire["id"] == uid
            await post("run", "mac", d, data, 409)
            await post("reply", d, d, {"id": "wrong"}, 409)
            await post("reply", d, d, dict(id=uid, box=seal(keys[d], {"from": d})))
            assert unseal(keys[d], (await run)["box"], 5) == {"from": d}
            await post("reply", d, d, wire, 409)

        await asyncio.gather(cycle("a"), cycle("b"))
    print(
        "PASS two simultaneous devices, identity separation, one in flight, wrong and duplicate reply rejection"
    )


asyncio.run(main())
