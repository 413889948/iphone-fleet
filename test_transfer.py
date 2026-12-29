"""Synthetic devices and sandboxed file stores only. Does not contact a phone."""

import base64, hashlib, os, tempfile, time, secrets, threading, types, sys
from pathlib import Path
from unittest.mock import patch
import phone_transfer as agent
from transfer_client import batch, CHUNK, source


def rejected(fn):
    try:
        fn()
    except (RuntimeError, ValueError, OSError):
        return
    raise AssertionError("unexpected acceptance")


def test(root):
    local = root / "outbox"
    local.mkdir()
    os.environ["FLEET_UPLOAD_DIR"] = str(local)
    payload = os.urandom(CHUNK * 2 + 117)
    (local / "demo.bin").write_bytes(payload)
    (root / "outside.txt").write_text("private")
    (local / "link").symlink_to(root / "outside.txt")
    rejected(lambda: source("file", "../outside.txt"))
    rejected(lambda: source("file", "link"))
    rejected(lambda: source("text", "A" * (CHUNK + 1)))
    items = [dict(kind="file", value="demo.bin"), dict(kind="text", value="一段文字 ✓")]
    stores = {}
    calls = []
    tx = threading.local()
    enabled = ["demo-a", "demo-b"]
    for d in enabled:
        (root / d / "Documents").mkdir(parents=True)

    class Sys:
        @staticmethod
        def is_locked():
            return False

        @staticmethod
        def set_clipboard(t):
            stores[tx.dev] = t

        @staticmethod
        def get_clipboard():
            return stores[tx.dev]

    def command(op, device=None, **args):
        if op == "list":
            return {d: {} for d in enabled}
        if op == "status":
            return dict(transfer=1, locked=False)
        assert op == "transfer"
        tx.dev = device
        calls.append((device, args["id"]))
        return agent._transfer(args)

    def home():
        return root / getattr(tx, "dev", "client")

    ios = types.ModuleType("ascript.ios")
    ios.system = Sys
    with patch.dict(sys.modules, {"ascript.ios": ios}), patch.object(
        Path, "home", home
    ), patch.object(tempfile, "gettempdir", lambda: str(root)):
        rejected(lambda: batch(command, ["demo-a", "unknown"], items))
        assert not calls
        rows = batch(command, enabled, items)
        assert len(rows) == 4 and all(v["ok"] for v in rows)
        assert len(calls) == 8 and len({uid for d, uid in calls}) == 4
        for d in enabled:
            assert (root / d / "Documents/Fleet/demo.bin").read_bytes() == payload
            assert stores[d] == items[1]["value"]
        again = batch(command, ["demo-a"], items[:1])
        assert again[0]["ok"] and again[0]["saved_name"] != "demo.bin"
        packet = dict(
            id=secrets.token_hex(16),
            kind="file",
            name="a.dat",
            size=len(payload),
            offset=0,
            data=base64.b64encode(payload[:CHUNK]).decode(),
            digest=hashlib.sha256(payload[:CHUNK]).hexdigest(),
        )
        for updates in [
            {"name": "../escape"},
            {"digest": "x"},
            {"offset": CHUNK},
            {"kind": "script"},
            {"size": agent._LIMIT + 1},
        ]:
            rejected(lambda: agent._transfer({**packet, **updates}))
        assert agent._transfer(packet)["offset"] == CHUNK
        rejected(lambda: agent._transfer(packet))
        assert agent._transfer(dict(id=packet["id"], cancel=True))["state"] == "cancelled"
        agent._transfer(packet)
        agent._active_files[packet["id"]]["ts"] -= 650
        agent._prune_transfers()
        assert not agent._active_files and not any((root / "fleet-incoming").iterdir())
    print(
        "PASS multi-device delivery, integrity, target rejection, outbox boundaries, cancellation, expiry, collision"
    )


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as d:
        test(Path(d))
