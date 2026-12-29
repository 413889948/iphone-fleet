from site_config import ORIGIN
from playwright.sync_api import sync_playwright
from pathlib import Path
import os

base = ORIGIN + "/fleet/"
with sync_playwright() as p:
    browser = p.chromium.launch(
        channel="chrome",
        headless=True,
        args=["--disk-cache-dir=" + os.environ["TMPDIR"] + "/cache"],
    )
    page = browser.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)[:60]))
    page.add_init_script("""window.addEventListener('DOMContentLoaded',()=>{paused=true})""")
    page.goto(base)
    key = (Path.home() / ".config/iphone-cloud/访问密钥.txt").read_text().strip()
    page.locator("#password").fill(key)
    page.locator("#signin button").click()
    for n in range(3):
        if n:
            page.reload()
        page.wait_for_selector(".dev", timeout=13000)
        assert page.locator("#login").is_hidden()
        assert page.evaluate("(s)=>!JSON.stringify([sessionStorage,localStorage]).includes(s)", key)
        assert page.evaluate("!!token && token===sessionStorage.getItem('fleet.session.v1')")
        print("reload", n, "OK")
    page.click("#logout")
    page.wait_for_selector("#login")
    assert page.evaluate("!sessionStorage.getItem('fleet.session.v1')")
    page.reload()
    page.wait_for_selector("#login")
    print("logout stays logged out")
    page.evaluate("sessionStorage.setItem('fleet.session.v1','expired')")
    page.reload()
    page.wait_for_selector("#login")
    assert page.evaluate("!sessionStorage.getItem('fleet.session.v1')")
    print("invalid session cleared, errors", errors)
    assert not errors
    browser.close()
