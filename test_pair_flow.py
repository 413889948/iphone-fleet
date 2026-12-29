"""Live, consented, temporary self-test. Optional --transfer writes a test file. Always revoke."""

from pathlib import Path
import os, sys, tempfile, subprocess, hashlib, base64, json, secrets
from playwright.sync_api import sync_playwright
from connect import request
from site_config import ORIGIN
from urllib.error import HTTPError

url = os.environ["FLEET_URL"].rstrip("/") + "/"
assert url == ORIGIN + "/fleet/"
device = os.environ["FLEET_DEVICE"]
token = base64.urlsafe_b64encode(secrets.token_bytes(32)).decode()
key = hashlib.sha256(token.encode()).hexdigest()
profile = dict(token=token, url=url)
with sync_playwright() as p:
    b = p.chromium.launch(
        channel="chrome",
        headless=True,
        args=["--disk-cache-dir=" + os.environ["TMPDIR"] + "/cache"],
    )
    t = b.new_page(permissions=["clipboard-write", "clipboard-read"])
    errors = []
    t.on("pageerror", lambda e: errors.append(type(e).__name__))
    t.add_init_script("window.addEventListener('DOMContentLoaded',()=>{paused=true})")
    t.add_init_script(
        "Object.defineProperty(navigator,'clipboard',{value:{writeText:async s=>{window.copied=s},readText:()=>window.copied}})"
    )
    t.goto(url + "#pair=" + key + "&device=" + device)
    password = (Path.home() / ".config/iphone-cloud/访问密钥.txt").read_text().strip()
    t.fill("#password", password)
    t.click("#signin button")
    try:
        t.wait_for_selector("#allowClient", timeout=10000)
        assert key[:12] in t.inner_text("#body")
        t.click("#allowClient")
        t.wait_for_selector("dialog", state="hidden", timeout=6000)
        assert request(profile, "connect")["device"] == device
        t.click("#connectAI")
        for btn in ["copyMcp", "copySkill"]:
            t.click("#" + btn)
            t.wait_for_function(
                "id=>document.getElementById(id).textContent.includes('已复制')",
                arg=btn,
                timeout=3000,
            )
            prompt = t.evaluate("navigator.clipboard.readText()")
            assert (
                prompt == t.input_value("#copyText")
                and token not in prompt
                and password not in prompt
                and "connect.py" in prompt
            )
        print("PASS both clipboard instructions")
        try:
            request(profile, "status", device + "-other")
        except RuntimeError as e:
            assert "403" in str(e)
        else:
            raise AssertionError()
        try:
            request(profile, "transfer", device + "-other", id=secrets.token_hex(16), cancel=True)
        except RuntimeError as e:
            assert "403" in str(e)
        else:
            raise AssertionError("wrong transfer scope")
        print("PASS scope")
        with tempfile.TemporaryDirectory(dir=Path.home() / ".config/iphone-cloud") as d:
            f = Path(d) / "client.json"
            f.write_text(json.dumps(profile))
            cmds = [
                dict(
                    jsonrpc="2.0",
                    id=i,
                    method="tools/call",
                    params=dict(
                        name="iphone_" + op, arguments={} if i == 1 else dict(device=device)
                    ),
                )
                for i, op in enumerate(["list", "status"], 1)
            ]
            if "--transfer" in sys.argv:
                cmds.append(
                    dict(
                        jsonrpc="2.0",
                        id=3,
                        method="tools/call",
                        params=dict(
                            name="iphone_upload_file",
                            arguments=dict(device=device, path="Fleet-scope.txt"),
                        ),
                    )
                )
            output = subprocess.check_output(
                [sys.executable, "-B", "mcp_server.py", "--profile", str(f)],
                input="".join(json.dumps(x) + "\n" for x in cmds),
                text=True,
            )
            values = []
            for line in output.splitlines():
                result = json.loads(line)["result"]
                if result.get("isError"):
                    raise RuntimeError(result["content"][0]["text"])
                values.append(json.loads(result["content"][0]["text"]))
            assert list(values[0]) == [device] and values[1]["width"] > 0
            if "--transfer" in sys.argv:
                assert values[2][0]["ok"] and values[2][0]["state"] == "files"
                print("PASS scoped MCP transfer", values[2][0]["bytes"])
            print("PASS MCP list/status", values[1]["width"], values[1]["height"])
    finally:
        t.evaluate("id=>api('api/clients',{op:'remove',id})", key)
        t.evaluate("()=>api('logout')")
        b.close()
    try:
        request(profile, "connect")
    except PermissionError:
        print("PASS revoke")
    else:
        raise AssertionError()
    assert not errors, errors
