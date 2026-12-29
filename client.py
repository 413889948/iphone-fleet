from pathlib import Path
import json, secrets
from wire import post, seal, unseal
from web_access import config, PUBLIC


def command(op, device="", **args):
    return scoped_command(config(), op, device, **args)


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
