from site_config import ORIGIN
import re, asyncio, aiohttp
from pathlib import Path


async def main():
    base = ORIGIN
    async with aiohttp.ClientSession() as s:
        url = base + "/fleet/"
        async with s.get(url) as r:
            nonce = re.search('name="panel" content="([^"]+)"', await r.text())[1]
        for path, origin, status in [
            ("device-ws", None, 401),
            ("feed", None, 401),
            ("native-agent", None, 401),
            ("native", "https://example.org", 403),
            ("control", "https://example.org", 403),
        ]:
            try:
                await s.ws_connect(url + path, origin=origin)
            except aiohttp.WSServerHandshakeError as ex:
                assert ex.status == status, (ex.status, status)
            else:
                raise AssertionError(path)
        async with s.ws_connect(url + "control", origin=base) as ws:
            await ws.send_json(dict(session="invalid", nonce=nonce))
            assert (await ws.receive()).type == aiohttp.WSMsgType.CLOSE
        async with s.post(
            url + "api/video",
            headers={"Origin": base, "X-Panel": nonce},
            json={"action": "generate", "device": "phone-01"},
        ) as r:
            assert r.status == 401
        print(
            "PASS invalid device and feed credentials, foreign origin, invalid session and anonymous video blocked"
        )


asyncio.run(main())
