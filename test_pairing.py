"""No network, personal config or connected device is used."""

import tempfile, base64, json, subprocess, sys
from pathlib import Path
import onboard as o
from sync_config import sync


def main():
    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp)
        local = o.ROOT = home / ".config/iphone-cloud"
        local.mkdir(parents=True)
        (local / "server.pem").write_text("fixture")
        for args in (["provision.py", "unit-01"], ["seal_config.py"]):
            subprocess.run(
                [sys.executable, "-B", *args], cwd=o.PROJECT, env={"HOME": tmp}, check=True
            )
        c = json.loads((local / "controller.json").read_bytes())
        o.check(c)
        old = o.versions(local)
        o.stage("unit-02", c)
        assert o.versions(local) == old
        for duplicate in ("unit-01", "unit-02"):
            try:
                o.stage(duplicate, c)
            except SystemExit:
                pass
            else:
                raise AssertionError("duplicate accepted")
        pending = local / "pending/unit-02"
        new = o.promote(pending, "unit-02")
        cfg = json.loads(new)
        assert cfg["devices"]["unit-01"] == c["devices"]["unit-01"]
        for field in ("token", "key"):
            assert cfg["devices"]["unit-01"][field] != cfg["devices"]["unit-02"][field]
        remote = home / "mock"
        (remote / "dashboard").mkdir(parents=True)
        files = {"vault": remote / "dashboard/vault", "relay.json": remote / "relay.json"}
        for n, p in files.items():
            p.write_bytes((local / n).read_bytes())

        def hashes():
            return {n: o.sha(p.read_bytes()) for n, p in files.items()}

        data = {
            "files": {n: base64.b64encode((pending / n).read_bytes()).decode() for n in files},
            "before": old,
            "after": o.versions(pending),
        }

        def fail():
            raise RuntimeError("simulated error")

        def ok():
            pass

        attempts = []

        def restarted():
            attempts.append(1)
            if len(attempts) == 1:
                fail()

        for checker, restart in ((fail, ok), (ok, restarted)):
            try:
                sync(remote, data, checker, restart)
            except RuntimeError:
                pass
            else:
                raise AssertionError()
            assert hashes() == old
        assert len(attempts) == 2
        files["vault"].write_bytes(b"server changed")
        try:
            sync(remote, data, ok, ok)
        except RuntimeError:
            pass
        else:
            raise AssertionError()
        assert files["vault"].read_bytes() == b"server changed"
        files["vault"].write_bytes((local / "vault").read_bytes())
        sync(remote, data, ok, ok)
        sync(remote, data, fail, fail)
        assert hashes() == data["after"]
        o.install_local(pending, new)
        o.check(cfg)
        assert o.versions(local) == hashes()
        print(
            "PASS isolated staging, ID collision, key isolation, busy guard, drift, rollback and recovery"
        )


if __name__ == "__main__":
    main()
