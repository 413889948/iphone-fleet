"""Headless regression. Only control commands are stubbed. Never touches the phone."""

import os
from playwright.sync_api import sync_playwright

with sync_playwright() as p:
    browser = p.chromium.launch(
        channel="chrome",
        headless=True,
        args=["--disk-cache-dir=" + os.environ["TMPDIR"] + "/cache"],
    )
    page = browser.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.add_init_script("window.addEventListener('DOMContentLoaded',()=>{paused=true})")
    page.goto("http://127.0.0.1:17461/")
    page.wait_for_selector(".dev", timeout=10000)
    page.evaluate("""()=>{paused=false;window.calls=[];manual=(...a)=>calls.push(a);
       next[selected]=Date.now()+30000;cache[selected]={id:'mock',width:1125,height:2436,time:Date.now(),url:'./brand.svg'};
       paint();}""")
    box = page.locator("#phone").bounding_box()
    x = box["x"] + box["width"] / 2
    y = box["y"] + box["height"] / 3
    mouse = page.mouse
    mouse.move(x, y)
    mouse.down()
    mouse.move(x - 40, y + 30, steps=8)
    assert page.evaluate("trace.getAttribute('points').split(' ').length>=8 && !calls.length")
    mouse.up()
    assert page.evaluate(
        "calls.length===1 && calls[0][0]==='swipe'&&!marker.classList.contains('show')"
    )
    mouse.move(x, y)
    mouse.down()
    mouse.move(x + 40, y)
    mouse.move(x, y)
    mouse.up()
    assert page.evaluate("calls.length===1")
    mouse.down()
    mouse.move(x, y + 75)
    page.evaluate("window.dispatchEvent(new Event('blur'))")
    mouse.up()
    assert page.evaluate("!start && calls.length===1 && !trace.getAttribute('points')")
    mouse.click(x, y)
    assert page.evaluate("calls.length===2&&calls[1][0]==='tap'")
    assert not errors, errors
    print("PASS pointer trail, one release, return-to-origin, blur and tap")
    browser.close()
