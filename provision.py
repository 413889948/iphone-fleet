from site_config import IP
import hashlib, json, os, re, secrets, sys
from pathlib import Path
from cryptography.fernet import Fernet

os.umask(0o077)
root = Path.home() / ".config/iphone-cloud"
p = root / "controller.json"
cfg = (
    json.loads(p.read_text())
    if p.exists()
    else {
        "admin": secrets.token_urlsafe(32),
        "devices": {},
        "ip": IP,
        "cert": (root / "server.pem").read_text(),
    }
)
for name in sys.argv[1:]:
    if not re.fullmatch("[a-z0-9_-]{1,48}", name):
        raise ValueError("invalid device id")
    if name not in cfg["devices"]:
        cfg["devices"][name] = dict(
            token=secrets.token_urlsafe(32), key=Fernet.generate_key().decode()
        )


def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


tmp = p.with_suffix(".tmp")
tmp.write_text(json.dumps(cfg))
tmp.replace(p)
(root / "relay.json").write_text(
    json.dumps(
        dict(
            admin=digest(cfg["admin"]),
            devices={k: digest(v["token"]) for k, v in cfg["devices"].items()},
        )
    )
)
