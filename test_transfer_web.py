"""Browser mock by default. --live needs an authorized test device and explicit input folder."""

import os, sys, time
from pathlib import Path
from playwright.sync_api import sync_playwright
from site_config import ORIGIN

live = "--live" in sys.argv
url = ORIGIN + "/fleet/" if live else "http://127.0.0.1:17461/"
with sync_playwright() as p:
    browser = p.chromium.launch(
        channel="chrome",
        headless=True,
        args=["--disk-cache-dir=" + os.environ["TMPDIR"] + "/cache"],
    )
    t = browser.new_page(viewport={"width": 1420, "height": 900})
    errors = []
    t.on("pageerror", lambda e: errors.append(str(e)[:64]))
    t.add_init_script("window.addEventListener('DOMContentLoaded',()=>{paused=true})")
    t.on("dialog", lambda dlg: dlg.accept())
    if not live:
        t.route(
            "**/api/board",
            lambda route: route.fulfill(
                json={
                    "worker": True,
                    "history": [],
                    "devices": {
                        "demo-1": {"online": True},
                        "demo-2": {"online": True},
                        "demo-3": {"online": False},
                    },
                }
            ),
        )
        t.route("**/transfer", lambda route: route.abort())
    t.goto(url)
    if live:
        t.fill("#password", (Path.home() / ".config/iphone-cloud/访问密钥.txt").read_text().strip())
        t.click("#signin button")
    t.wait_for_selector(".dev", timeout=12000)
    t.click("nav [data-page=transfer]")
    assert t.locator("#transfer").is_visible()
    if live:
        devices = t.locator("#txDevices input:checked").evaluate_all(
            "els=>els.map(x=>x.dataset.tx)"
        )
        assert devices == [os.environ["FLEET_DEVICE"]]
        folder = Path(os.environ["FLEET_UPLOAD_DIR"])
        t.set_input_files(
            "#txFiles",
            [folder / name for name in ["Fleet-web.png", "Fleet-web.mp4", "Fleet-web.txt"]],
        )
    else:
        t.click("#txAll")
        assert t.locator("#txDevices input:checked").count() == 2
        assert t.locator("#txDevices input:disabled").count() == 1
        t.evaluate("""()=>{window.sent=[];window.baseAPI=api;api=async(path,j,...rest)=>{
        if(path!=='transfer')return baseAPI(path,j,...rest);
        const a=j.args;sent.push([j.device,a.kind,a.offset]);await new Promise(r=>setTimeout(r,80));
        const offset=a.offset+atob(a.data).length;
        return {state:offset<a.size?'receiving':({file:'files',video:'photos',image:'photos',text:'clipboard'})[a.kind],offset,name:a.name}
        }}""")
        t.set_input_files(
            "#txFiles",
            [
                dict(name="演示图片.png", mimeType="image/png", buffer=b"img"),
                dict(name="介绍视频.mp4", mimeType="video/mp4", buffer=b"x" * 390000),
                dict(name="说明.txt", mimeType="text/plain", buffer=b"txt"),
            ],
        )
    t.fill("#txText", "Fleet · 网页传输测试 ✅")
    for w in [1440, 1024, 930, 390, 320]:
        t.set_viewport_size({"width": w, "height": 920})
        overflow = t.evaluate(
            "[document.documentElement.scrollWidth-innerWidth,document.querySelector('#transfer').scrollWidth-document.querySelector('#transfer').clientWidth]"
        )
        print("layout", w, overflow)
    t.set_viewport_size({"width": 1360, "height": 880})
    t.click("#txSend")
    t.wait_for_selector("#txStop", state="hidden", timeout=75000)
    print(
        "success",
        t.locator(".txResult.ok").count(),
        "errors",
        errors,
        t.locator(".txResult.bad small").all_text_contents(),
    )
    assert t.locator(".txResult.ok").count() == (4 if live else 8)
    if not live:
        assert len(t.evaluate("sent")) == 10
        t.set_input_files(
            "#txFiles", [dict(name="cancel.txt", mimeType="text/plain", buffer=b"x" * 900000)]
        )
        t.click("#txSend")
        t.click("#txStop")
        t.wait_for_selector("#txStop", state="hidden")
        assert "已停止" in t.inner_text("#txSummary")
    else:
        t.click("#logout")
    assert not errors
    browser.close()
