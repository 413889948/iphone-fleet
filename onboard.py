"""Pairing helper for this Mac's existing Fleet. No silent action retries."""

import argparse, base64, fcntl, hashlib, ipaddress, json, os, re, secrets, shutil, subprocess, sys, tempfile, time
from pathlib import Path
from cryptography.fernet import Fernet

os.umask(0o077)
PROJECT = Path(__file__).resolve().parent
ROOT = Path.home() / ".config/iphone-cloud"
sys.path.insert(0, str(PROJECT))
import client, enroll
from site_config import IP as SERVER


def require(ok, reason):
    if not ok:
        raise SystemExit(reason)


def sha(b):
    return hashlib.sha256(b).hexdigest()


def auth():
    return Fernet((ROOT / "访问密钥.txt").read_bytes().strip())


def digest(c):
    return {
        "admin": sha(c["admin"].encode()),
        "devices": {k: sha(v["token"].encode()) for k, v in c["devices"].items()},
    }


def check(c):
    require(c.get("ip") == SERVER and c.get("devices"), "不是本机既有的云控配置")
    require(json.loads((ROOT / "relay.json").read_bytes()) == digest(c), "本机摘要有差异，先核对")
    require(json.loads(auth().decrypt((ROOT / "vault").read_bytes())) == c, "本机密封配置不一致")


def lan(ip):
    addr = ipaddress.IPv4Address(ip)
    require(
        any(
            addr in ipaddress.ip_network(n)
            for n in ["10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"]
        ),
        "只允许可信私网地址",
    )
    route = subprocess.check_output(["/sbin/route", "-n", "get", str(addr)], text=True)
    require(
        re.search(r"interface:\s+en\d+", route) and "GATEWAY" not in route,
        "目标必须在直连局域网，排除 VPN 虚拟 IP",
    )
    enroll.ip = str(addr)
    s = enroll.req("POST", "status")
    require(s["app"]["package"] == "com.aojoy.ascript.ios", "不是 AScript iOS")
    r = s["runtime"]
    name = (r.get("current_script") or {}).get("name", "")
    print(
        json.dumps(
            dict(
                ios=s["system"]["ios_version"],
                app=s["app"]["version"],
                mode=s["run_mode"]["code"],
                ready=s["automation"]["ready"],
                running=r["is_script_running"],
                project=name if re.fullmatch("CodexCloud_[a-f0-9]{8}", name) else None,
            )
        )
    )
    return s


def idle(s):
    require(s["automation"]["ready"] and s["run_mode"]["code"] == "agent", "先完成 Agent 激活")
    require(not s["runtime"]["is_script_running"], "手机已有运行中的工程，未停止或覆盖")


def stage(d, c):
    check(c)
    require(d not in c["devices"], "设备 ID 已存在，请核对旧配对，禁止复用")
    folder = ROOT / "pending" / d
    require(not folder.exists(), "已有待接入记录，请先核对进度")
    with tempfile.TemporaryDirectory(dir=ROOT) as tmp:
        path = Path(tmp) / ".config/iphone-cloud"
        path.mkdir(parents=True)
        for n in ("controller.json", "访问密钥.txt", "worker.key"):
            shutil.copyfile(ROOT / n, path / n)
        for args in (["provision.py", d], ["seal_config.py"]):
            subprocess.run(
                [sys.executable, "-B", *args],
                cwd=PROJECT,
                env=dict(os.environ, HOME=tmp),
                check=True,
                stdout=subprocess.DEVNULL,
            )
        new = json.loads(auth().decrypt((path / "vault").read_bytes()))
        require(
            set(new["devices"]) - set(c["devices"]) == {d}
            and json.loads((path / "relay.json").read_bytes()) == digest(new),
            "新配置校验失败",
        )
        folder.mkdir(mode=0o700, parents=True)
        for n in ("relay.json", "vault"):
            shutil.copyfile(ROOT / n, folder / ("prior-" + n))
            shutil.copyfile(path / n, folder / n)
    print("已生成独立的待接入配置，现有配置未变", d)


def versions(folder, prefix=""):
    return {n: sha((folder / (prefix + n)).read_bytes()) for n in ("relay.json", "vault")}


def promote(folder, d):
    old = json.loads(auth().decrypt((folder / "prior-vault").read_bytes()))
    new = auth().decrypt((folder / "vault").read_bytes())
    c = json.loads(new)
    require(
        d in c["devices"]
        and d not in old["devices"]
        and json.loads((folder / "relay.json").read_bytes()) == digest(c),
        "新设备校验失败",
    )
    c["devices"].pop(d)
    require(c == old, "存在非目标设备或管理员配置变更")
    return new


def install_local(folder, new):
    for n, b in [
        ("controller.json", new),
        ("relay.json", (folder / "relay.json").read_bytes()),
        ("vault", (folder / "vault").read_bytes()),
    ]:
        temp = ROOT / (".pending-" + secrets.token_hex(8))
        with temp.open("xb") as f:
            f.write(b)
        temp.replace(ROOT / n)
    check(json.loads(new))


def publish(d):
    folder = ROOT / "pending" / d
    new = promote(folder, d)
    before, after = versions(folder, "prior-"), versions(folder)
    orig = auth().decrypt((folder / "prior-vault").read_bytes())
    require((ROOT / "controller.json").read_bytes() in (orig, new), "本机设备配置已更改，停止")
    for n, h in versions(ROOT).items():
        require(h in (before[n], after[n]), "本机配置已改变，停止")
    ssh = [
        "ssh",
        "-o",
        "BatchMode=yes",
        "-o",
        "StrictHostKeyChecking=yes",
        "-o",
        "ConnectTimeout=7",
    ]
    if (ROOT / "deploy.sock").is_socket():
        ssh += ["-S", str(ROOT / "deploy.sock")]
    ssh += ["root@" + SERVER]
    require(not any(v["busy"] for v in client.command("list").values()), "设备忙，稍后再同步")
    data = dict(
        before=before,
        after=after,
        files={n: base64.b64encode((folder / n).read_bytes()).decode() for n in after},
    )
    import shlex

    code = Path(__file__).with_name("sync_config.py").read_text()
    subprocess.run(
        [*ssh, "python3 -I -B -c " + shlex.quote(code)],
        input=json.dumps(data).encode(),
        check=True,
        timeout=195,
    )
    require(
        (ROOT / "controller.json").read_bytes() in (orig, new), "同步期间本机配置变更，需人工核对"
    )
    install_local(folder, new)
    print("已核对并同步两份配置，等待手机工程启动", d)


def verify(d):
    state = client.command("list").get(d)
    require(state and state["online"], "指定设备未上线")
    state = client.command("status", d)
    print(
        "手机实时回执",
        d,
        {k: state.get(k) for k in ("width", "height", "version", "locked", "elapsed_ms")},
    )
    import requests

    base = "https://" + SERVER + ":18868"
    with requests.Session() as session:
        session.trust_env = False
        url = base + "/fleet/"
        page = session.get(url, timeout=10, allow_redirects=False)
        headers = {
            "Origin": base,
            "X-Panel": re.search('name="panel" content="([^"]+)"', page.text)[1],
        }

        def post(op, data):
            r = session.post(
                url + op, headers=headers, json=data, timeout=18, allow_redirects=False
            )
            require(r.status_code == 200, "管理台校验失败 HTTP " + str(r.status_code))
            return r.json()

        token = post("login", dict(key=(ROOT / "访问密钥.txt").read_text().strip()))["session"]
        headers["Authorization"] = "Bearer " + token
        try:
            devices = post("api/board", dict(force=True))["devices"]
            require(d in devices and devices[d]["online"], "控制台未显示在线")
            print("公网管理台在线", d, devices[d].get("transport"))
        finally:
            post("logout", {})


def run():
    p = argparse.ArgumentParser(
        description="检查、准备或接入独立设备。prepare 只写入本机待接入区。publish 重启两项云控服务。"
    )
    p.add_argument("mode", choices=["inspect", "prepare", "publish", "verify"])
    p.add_argument("device")
    p.add_argument("ip", nargs="?")
    a = p.parse_args()
    require(
        re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,47}", a.device)
        and a.device not in ("constructor", "prototype"),
        "使用新的小写设备 ID",
    )
    with (ROOT / "worker.key").open("rb") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        cfg = json.loads((ROOT / "controller.json").read_bytes())
        if a.mode == "publish":
            require(not a.ip, "publish 不需要 IP")
            return publish(a.device)
        check(cfg)
        if a.mode == "verify":
            require(not a.ip and a.device in cfg["devices"], "指定已登记 ID")
            return verify(a.device)
        require(a.ip, "需要局域网 IP")
        s = lan(a.ip)
        print("已登记" if a.device in cfg["devices"] else "未登记", a.device)
        if a.mode == "prepare":
            idle(s)
            stage(a.device, cfg)


if __name__ == "__main__":
    try:
        run()
    except Exception as ex:
        sys.exit("未确认完成，请先核对设备及部署状态。错误类型 " + type(ex).__name__)
