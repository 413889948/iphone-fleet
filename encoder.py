"""One on-demand JPEG to WebRTC publisher. No frame persistence."""

import json
from pathlib import Path
IP = json.loads(Path(__file__).with_name('site.json').read_text())['ip']
import asyncio, struct, sys, time, fractions, contextlib, re
from urllib.parse import urljoin
from aiortc import RTCPeerConnection, RTCConfiguration, RTCSessionDescription, VideoStreamTrack
import av, aiohttp, io
from PIL import Image


class Feed(VideoStreamTrack):
    def __init__(self):
        super().__init__()
        self.image = None
        self.buffer = asyncio.Queue(maxsize=1)
        self.base = time.monotonic()

    async def recv(self):
        raw = await self.buffer.get()
        frame = av.VideoFrame.from_image(raw).reformat(format="yuv420p")
        frame.pts = int(90000 * (time.monotonic() - self.base))
        frame.time_base = fractions.Fraction(1, 90000)
        return frame


async def run(name):
    assert re.fullmatch("fleet_[0-9a-f]{32}", name)
    track = Feed()
    pc = RTCPeerConnection(RTCConfiguration(iceServers=[]))
    pc.addTransceiver(track, direction="sendonly")
    stream = asyncio.StreamReader()
    await asyncio.get_running_loop().connect_read_pipe(
        lambda: asyncio.StreamReaderProtocol(stream), sys.stdin.buffer
    )
    url = "http://127.0.0.1:8889/" + name + "/whip"
    target = None
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=7)) as http:
        try:
            await pc.setLocalDescription(await pc.createOffer())
            async with http.post(
                url,
                data=pc.localDescription.sdp.encode(),
                headers={"Content-Type": "application/sdp"},
            ) as r:
                if r.status != 201:
                    raise RuntimeError("WHIP " + str(r.status))
                target = urljoin(url, r.headers["Location"])
                answer = (await r.text()).replace(IP, "127.0.0.1")
            await pc.setRemoteDescription(RTCSessionDescription(sdp=answer, type="answer"))
            while pc.connectionState not in ("failed", "closed"):
                n = struct.unpack("!I", await asyncio.wait_for(stream.readexactly(4), 10))[0]
                if not 0 < n < 350000:
                    break
                data = await asyncio.wait_for(stream.readexactly(n), 4)
                if data == b"=":
                    if track.image is None:
                        break
                else:
                    if data.startswith(b"F"):
                        w, h, x, y = struct.unpack("!HHHH", data[1:9])
                        data = data[9:]
                    else:
                        w, h, x, y = 432, 936, 0, 0
                    patch = Image.open(io.BytesIO(data), formats=["JPEG"])
                    if not (
                        0 < w <= 1024
                        and 0 < h <= 1024
                        and x + patch.width <= w
                        and y + patch.height <= h
                    ):
                        break
                    if track.image is None or track.image.size != (w, h):
                        track.image = Image.new("RGB", (w, h))
                    track.image.paste(patch, (x, y))
                if track.buffer.full():
                    track.buffer.get_nowait()
                track.buffer.put_nowait(track.image.copy())
        except asyncio.IncompleteReadError:
            pass
        finally:
            await pc.close()
            if target:
                with contextlib.suppress(Exception):
                    await http.delete(target)


asyncio.run(run(sys.argv[1]))
