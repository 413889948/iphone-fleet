import argparse, base64, sys, json, os, secrets
from pathlib import Path
from client import command, config
from planner import parse

p = argparse.ArgumentParser(
    prog="control", description="Use the paired Fleet relay. Pixel coordinates, no blind retries."
)
p.add_argument("op", choices=["list", "status", "screen", "launch", "tap", "swipe", "home", "keys"])
p.add_argument("device", nargs="?", help="exact device ID")
p.add_argument(
    "params",
    nargs="*",
    help="bundle ID | x y | x1 y1 x2 y2 duration_ms | keys reads standard input",
)
a = p.parse_args()
if a.op == "list":
    if a.device:
        p.error("list does not take a device")
    print(json.dumps(command("list"), ensure_ascii=False))
    sys.exit()
if a.device not in config()["devices"]:
    p.error("check device ID with list")
if a.op == "keys" and a.params:
    p.error("use stdin")
if a.op == "screen":
    if not os.environ.get("FLEET_SCREEN_DIR"):
        p.error("set FLEET_SCREEN_DIR to a private screenshot directory")
    folder = Path(os.environ["FLEET_SCREEN_DIR"]).expanduser()
    if not folder.is_absolute():
        p.error("FLEET_SCREEN_DIR must be absolute")
    folder.mkdir(exist_ok=True, parents=True)
v = sys.stdin.read().rstrip("\n") if a.op == "keys" else ",".join(a.params)
try:
    res = command(a.op, a.device, **parse(a.op, v))
except Exception as e:
    sys.exit("未确认设备结果，请先核实再重试。" + type(e).__name__)
if a.op == "screen":
    dest = folder / (a.device + "-" + secrets.token_hex(6) + ".jpg")
    with dest.open("xb") as out:
        out.write(base64.b64decode(res["jpeg"]))
    print(dest)
else:
    print(json.dumps(res, ensure_ascii=False))
