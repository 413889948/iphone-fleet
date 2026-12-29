import os, hashlib, secrets
from cryptography.fernet import Fernet
from pathlib import Path

os.umask(0o077)
base = Path.home() / ".config/iphone-cloud"


def create(name, content):
    p = base / name
    if not p.exists():
        with p.open("xb") as f:
            f.write(content)
    return p.read_bytes().strip()


key = create("访问密钥.txt", Fernet.generate_key())
worker = create("worker.key", secrets.token_urlsafe(36).encode())
(base / "vault").write_bytes(Fernet(key).encrypt((base / "controller.json").read_bytes()))
(base / "worker.digest").write_text(hashlib.sha256(worker).hexdigest())
