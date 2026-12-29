"""Mac only. Negotiate temporary encrypted LAN preview via the paired controller."""

import asyncio, ipaddress, secrets, time, json, contextlib
from aiohttp import ClientSession, WSMsgType
from wire import Fernet, seal, unseal


async def interface(option):
    p = await asyncio.create_subprocess_exec(
        "/usr/sbin/ipconfig",
        *option,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
    )
    out, _ = await p.communicate()
    if p.returncode:
        raise RuntimeError("Mac 的 Wi-Fi 接口未就绪")
    return out.decode().strip()


class Direct:
    def __init__(self, dev, browser):
        self.dev = dev
        self.browser = browser
        self.sid = secrets.token_hex(16)
        self.key = Fernet.generate_key().decode()
        self.crypt = Fernet(self.key.encode())
        self.last = 0
        self.pending = {}
        self.task = self.client = self.link = None

    async def start(self, invoke):
        host = await interface(["getifaddr", "en0"])
        mask = await interface(["getoption", "en0", "subnet_mask"])
        network = ipaddress.IPv4Network((host, mask), strict=False)
        info = await invoke("wifi", self.dev, client=host, key=self.key)
        addr = ipaddress.IPv4Address(info["host"])
        port = info["port"]
        if (
            addr not in network
            or not addr.is_private
            or addr.is_loopback
            or addr.is_link_local
            or str(addr) == host
            or not 1024 < port < 65536
        ):
            raise RuntimeError("手机不在 Mac 的 Wi-Fi 网段，请使用公网入口")
        self.client = ClientSession()
        self.link = await asyncio.wait_for(
            self.client.ws_connect(f"ws://{addr}:{port}/", max_msg_size=600000, compress=0), 3
        )
        challenge = secrets.token_hex(16)
        await self.link.send_str(seal(self.key, dict(hello=challenge)))
        reply = unseal(self.key, await self.link.receive_str(timeout=3), 6)
        if reply.get("accepted") != challenge:
            raise RuntimeError("设备身份不匹配")
        self.task = asyncio.create_task(self.read())
        return dict(id=self.sid, width=info["width"], height=info["height"])

    async def read(self):
        try:
            while True:
                m = await self.link.receive(timeout=5)
                if m.type == WSMsgType.BINARY:
                    frame = self.crypt.decrypt(m.data, ttl=4)
                    if not frame.startswith(b"\xff\xd8"):
                        break
                    self.last = time.monotonic()
                    await self.browser.send_bytes(frame)
                elif m.type == WSMsgType.TEXT:
                    value = unseal(self.key, m.data, 10)
                    f = self.pending.get(value.get("id"))
                    if f and not f.done():
                        f.set_result(value)
                else:
                    break
        except Exception:
            pass
        finally:
            self.last = 0
            for f in self.pending.values():
                if not f.done():
                    f.set_exception(RuntimeError("直连中断，请核对手机后再操作"))
            if self.client:
                await self.client.close()
            if not self.browser.closed:
                with contextlib.suppress(Exception):
                    await self.browser.send_json({"ended": self.sid})

    async def command(self, op, params):
        if time.monotonic() - self.last > 1.6 or self.link.closed:
            raise RuntimeError("直连画面过期")
        uid = secrets.token_hex(16)
        f = self.pending[uid] = asyncio.get_running_loop().create_future()
        try:
            await self.link.send_str(seal(self.key, dict(id=uid, op=op, args=params)))
            res = await asyncio.wait_for(f, 12)
            if not res.get("ok"):
                raise RuntimeError("手机未执行，请核对画面")
            return res["data"]
        except (ConnectionError, asyncio.TimeoutError) as e:
            raise RuntimeError("直连回执中断，请先核对结果") from e
        finally:
            self.pending.pop(uid, None)

    async def close(self):
        if self.task:
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)
        if self.client:
            await self.client.close()
