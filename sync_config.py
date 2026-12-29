"""Executed over authenticated SSH. Receive only relay digests and the sealed vault."""

import base64, fcntl, hashlib, json, os, shutil, sqlite3, subprocess, sys, tempfile, time
from pathlib import Path


def digest(b):
    return hashlib.sha256(b).hexdigest()


def guard(test):
    if not test:
        raise RuntimeError("configuration conflict or service busy")


def sync(root, data, check_idle, restart):
    paths = {"relay.json": root / "relay.json", "vault": root / "dashboard/vault"}

    def state():
        return {k: digest(p.read_bytes()) for k, p in paths.items()}

    def write(p, b):
        fd, name = tempfile.mkstemp(dir=p.parent, prefix=".pair-")
        with os.fdopen(fd, "wb") as f:
            f.write(b)
        os.replace(name, p)

    wanted = {k: base64.b64decode(data["files"][k], validate=True) for k in paths}
    guard({k: digest(b) for k, b in wanted.items()} == data["after"])
    with (root / ".pair.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if state() == data["after"]:
            print("remote configuration already present")
            return
        guard(state() == data["before"])
        old = {k: p.read_bytes() for k, p in paths.items()}
        relay = json.loads(old["relay.json"])
        new = json.loads(wanted["relay.json"])
        guard(
            new["admin"] == relay["admin"]
            and len(new["devices"]) == len(relay["devices"]) + 1
            and all(new["devices"].get(k) == v for k, v in relay["devices"].items())
        )
        check_idle()
        backup = Path(tempfile.mkdtemp(prefix="prior-pair-", dir=root))
        for n, b in old.items():
            write(backup / n, b)
        print("remote backup", backup, flush=True)
        guard(state() == data["before"])
        try:
            for n, p in paths.items():
                write(p, wanted[n])
            guard(state() == data["after"])
            restart()
        except BaseException:
            for n, p in paths.items():
                write(p, old[n])
            restart()
            raise


def active():
    for unit in ("iphone-cloud", "fleet-dashboard"):
        subprocess.run(["systemctl", "is-active", "--quiet", unit], check=True)


def check_idle():
    active()
    with sqlite3.connect("file:/var/lib/fleet-dashboard/tasks.db?mode=ro", uri=True) as db:
        guard(db.execute("select count(*) from tasks where state='执行中'").fetchone()[0] == 0)
    import urllib.request

    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(
        "http://127.0.0.1:9997/v3/webrtcsessions/list", timeout=3
    ) as resp:
        guard(json.load(resp)["itemCount"] == 0)


def restart():
    subprocess.run(["systemctl", "restart", "iphone-cloud", "fleet-dashboard"], check=True)
    time.sleep(2)
    active()


if __name__ == "__main__":
    os.umask(0o077)
    guard(os.geteuid() == 0)
    sync(Path("/opt/iphone-cloud"), json.load(sys.stdin), check_idle, restart)
    active()
