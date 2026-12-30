from pathlib import Path
import json, secrets, hashlib, base64
from cryptography.fernet import Fernet
from wire import post, seal, unseal
from web_access import config, PUBLIC


def grant_cipher(cfg):
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(
        b"fleet/enrolled/v1/" + cfg["admin"].encode()).digest()))


def command(op, device="", **args):
    cfg = config()
    # Only the management client can resolve dynamic IDs. Never expand scoped clients.
    if not PUBLIC and op != "list" and device.startswith("usb-") and device not in cfg["devices"]:
        result = post(cfg, device, "list", cfg["admin"])
        record = json.loads(grant_cipher(cfg).decrypt(result["grant"].encode()))
        if record["id"] != device:
            raise RuntimeError("Unexpected device grant")
        cfg["devices"][device] = {"key": record["key"]}
    return scoped_command(cfg, op, device, **args)


def scoped_command(cfg, op, device, **args):
    c = dict(cfg, loopback=PUBLIC)
    if op == "list":
        return post(c, "", "list", c["admin"])
    key = c["devices"][device]["key"]
    uid = secrets.token_hex(16)
    box = seal(key, dict(id=uid, device=device, op=op, args=args))
    res = post(c, device, "run", c["admin"], dict(id=uid, box=box))
    reply = unseal(key, res["box"], 30)
    if reply["id"] != uid or reply["device"] != device or res["id"] != uid:
        raise RuntimeError("Unexpected device reply")
    if not reply["ok"]:
        raise RuntimeError("Device: " + reply["error"])
    return reply["data"]


if __name__ == "__main__":
    print(command("list"))
