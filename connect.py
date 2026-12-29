"""Portable stdlib-only client. Browser confirms this computer's public request ID."""

import argparse, base64, hashlib, json, os, re, secrets, shutil, subprocess, sys, time, urllib.request, urllib.error, urllib.parse, webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent
BASE = Path.home() / ".config/iphone-fleet"


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a):
        return None


def request(profile, op, device="", **args):
    req = urllib.request.Request(
        profile["url"] + ("transfer" if op == "transfer" else "connect"),
        json.dumps(dict(op=op, device=device, args=args)).encode(),
        headers={"Content-Type": "application/json", "Authorization": "Bearer " + profile["token"]},
    )
    try:
        with urllib.request.build_opener(NoRedirect()).open(req, timeout=33) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        if e.code == 401:
            raise PermissionError("授权未完成、已过期或已撤销") from None
        raise RuntimeError("Fleet HTTP " + str(e.code)) from None


def command(op, device="", **args):
    try:
        return request(json.loads(Path(sys.argv[2]).read_text()), op, device, **args)
    except PermissionError as exc:
        raise RuntimeError(str(exc)) from None


def setup_skill():
    target = Path(os.getenv("CODEX_HOME", str(Path.home() / ".codex"))) / "skills/iphone-fleet"
    target.mkdir(parents=True, exist_ok=True)
    path = target / "SKILL.md"
    source = (ROOT / "skill/iphone-fleet/SKILL.md").read_bytes()
    if path.exists() and path.read_bytes() != source:
        raise SystemExit("Skill 已存在且内容不同，请先对比 " + str(path))
    path.write_bytes(source)
    print("Skill", path)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--url")
    p.add_argument("--device")
    p.add_argument("--skill", action="store_true")
    p.add_argument("--codex", action="store_true")
    a = p.parse_args()
    os.umask(0o077)
    if a.skill:
        setup_skill()
    if not a.url:
        if a.skill:
            return
        p.error("--url required")
    url = a.url.rstrip("/") + "/"
    parts = urllib.parse.urlsplit(url)
    if (
        parts.scheme != "https"
        or not parts.hostname
        or parts.username
        or parts.query
        or parts.fragment
        or parts.path != "/fleet/"
    ):
        p.error("需要 HTTPS 的 /fleet/ 地址")
    if not re.fullmatch("[a-z0-9_-]{1,48}", a.device or ""):
        p.error("--device")
    BASE.mkdir(parents=True, exist_ok=True, mode=0o700)
    name = "fleet-" + a.device
    path = BASE / (name + ".json")
    reg = [sys.executable, "-B", str(ROOT / "mcp_server.py"), "--profile", str(path)]
    if path.exists():
        profile = json.loads(path.read_text())
        if profile["url"] != url:
            raise SystemExit("同名设备已有其他站点配置，请核对后移动旧文件")
        try:
            result = request(profile, "connect")
        except PermissionError:
            result = None
    else:
        result = None
    if not result:
        token = base64.urlsafe_b64encode(secrets.token_bytes(32)).decode()
        profile = dict(url=url, token=token)
        key = hashlib.sha256(token.encode()).hexdigest()
        link = url + "#pair=" + key + "&device=" + a.device
        print("请机主在浏览器登录并核对请求编号", key[:12], link, flush=True)
        webbrowser.open(link)
        for _ in range(90):
            time.sleep(2)
            try:
                result = request(profile, "connect")
                break
            except PermissionError:
                continue
        if not result:
            raise SystemExit("授权超时，请重新运行")
        if result["device"] != a.device:
            raise SystemExit("设备不匹配，请在云控台撤销")
        tmp = path.with_suffix("." + secrets.token_hex(6))
        with tmp.open("x") as f:
            json.dump(profile, f)
        tmp.replace(path)
    if result["device"] != a.device:
        raise SystemExit("已授权设备不匹配")
    print(
        "MCP stdio",
        json.dumps({"mcpServers": {name: dict(command=reg[0], args=reg[1:])}}, ensure_ascii=False),
    )
    if a.codex:
        if subprocess.run(["codex", "mcp", "get", name], capture_output=True).returncode == 0:
            print("保留已有配置，请核对 codex mcp get", name)
        else:
            subprocess.run(["codex", "mcp", "add", name, "--", *reg], check=True)
    print("授权成功", a.device, "请在新会话使用 iphone_list、iphone_status 验证")


if __name__ == "__main__":
    main()
