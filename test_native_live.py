"""Owner-supervised test on an idle digital Stopwatch. Default read only."""

import os, time, sys
from site_config import ORIGIN, NATIVE_DEVICE

assert os.environ["FLEET_URL"] in (ORIGIN + "/fleet/", "http://127.0.0.1:17461/")
from pathlib import Path
from playwright.sync_api import sync_playwright

with sync_playwright() as p:
    b = p.chromium.launch(
        channel="chrome",
        headless=True,
        args=["--disk-cache-dir=" + os.environ["TMPDIR"] + "/cache"],
    )
    t = b.new_page(viewport={"width": 1440, "height": 960})
    t.on("pageerror", lambda e: print("err", str(e)[:90]))
    t.add_init_script(
        """window.times=[];window.packets=0;window.bytes=0;window.WebSocket=class extends WebSocket{constructor(...args){super(...args);this.addEventListener('message',e=>{if(e.data instanceof ArrayBuffer){packets++;bytes+=e.data.byteLength}})}};const proto=CanvasRenderingContext2D.prototype,draw=proto.drawImage;
 proto.drawImage=function(...args){const r=draw.apply(this,args);if(this.canvas.id==='lan'&&args[0] instanceof VideoFrame) times.push(performance.now());return r}"""
    )
    t.goto(os.environ["FLEET_URL"])
    if "https:" in t.url:
        t.fill("#password", (Path.home() / ".config/iphone-cloud/访问密钥.txt").read_text().strip())
        t.click("#signin button")
    t.wait_for_selector(".dev", timeout=12000)
    t.wait_for_timeout(4100)
    print(
        t.evaluate(
            "[selected,ready,source.value,ds[selected].native,rtc?.kind,rtc?.hid,times.length,document.querySelector('#toast').textContent,document.querySelector('#age').textContent]"
        ),
        flush=True,
    )
    assert t.evaluate("rtc?.kind==='native'&&!!drawable()")
    if "--drag" in sys.argv:
        assert NATIVE_DEVICE and t.evaluate("id=>rtc.hid&&selected===id", NATIVE_DEVICE)
        r = t.locator("#phone").bounding_box()

        def move(x):
            t.mouse.move(r["x"] + x * r["width"], r["y"] + 0.36 * r["height"], steps=6)

        def check():
            print(
                t.evaluate(
                    """()=>{const data=lanCanvas.getContext('2d').getImageData(0,223,66,84).data;
        return [times.length, data.filter((v,i)=>i%4===0&&v>205).length,!!start?.hid,(trace.getAttribute('points')||'').split(' ').length,document.querySelector('#toast').textContent]}"""
                ),
                flush=True,
            )

        move(0.62)
        check()
        t.mouse.down()
        move(0.57)
        t.wait_for_timeout(800)
        move(0.34)
        t.wait_for_timeout(550)
        check()
        move(0.50)
        t.wait_for_timeout(380)
        check()
        move(0.62)
        t.wait_for_timeout(500)
        check()
        t.mouse.up()
        t.wait_for_timeout(700)
        check()
    else:
        t.evaluate("times.length=packets=bytes=0")
        t.wait_for_timeout(15100)
        print(
            "rendered",
            t.evaluate(
                """()=>[packets,bytes,times.length,Math.round(Math.max(...times.slice(1).map((x,i)=>x-times[i]))),lanCanvas.width,lanCanvas.height]"""
            ),
        )
    t.select_option("#source", "still")
    t.wait_for_timeout(100)
    assert t.evaluate("!rtc")
    print("manual still", t.evaluate("source.value"))
    t.select_option("#source", "auto")
    t.wait_for_timeout(2400)
    assert t.evaluate("rtc?.kind==='native'&&!!drawable()")
    print("auto native ok")
    if "https:" in t.url:
        t.click("#logout")
    b.close()
