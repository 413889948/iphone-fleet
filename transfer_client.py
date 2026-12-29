"""Bounded, device-scoped transfers. Never return a local path or clipboard content."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import base64, hashlib, io, os, re, secrets, stat

CHUNK = 256 * 1024
LIMIT = 256 * 1024 * 1024
KINDS = ("image", "video", "file", "text")
FINISHED = {"image": "photos", "video": "photos", "file": "files", "text": "clipboard"}


def source(kind, value):
    if not isinstance(value, str) or not value:
        raise ValueError("empty item")
    if kind == "text":
        raw = value.encode("utf-8")
        if len(raw) > CHUNK:
            raise ValueError("text too long")
        return io.BytesIO(raw), len(raw), "text.txt"
    root = (
        Path(os.environ.get("FLEET_UPLOAD_DIR", Path.home() / "FleetUpload"))
        .expanduser()
        .resolve(strict=True)
    )
    if not root.is_dir() or root == Path(root.anchor):
        raise ValueError("invalid upload directory")
    path = Path(value).expanduser()
    path = path if path.is_absolute() else root / path
    if path.is_symlink():
        raise ValueError("no links")
    path = path.resolve(strict=True)
    if not path.is_relative_to(root) or any(
        part.startswith(".") for part in path.relative_to(root).parts
    ):
        raise ValueError("outside upload directory")
    if not path.is_file() or not 0 < path.stat().st_size <= LIMIT:
        raise ValueError("invalid size or type")
    f = path.open("rb")
    info = os.fstat(f.fileno())
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or not 0 < info.st_size <= LIMIT:
        f.close()
        raise ValueError("invalid file")
    return f, info.st_size, path.name


def send(command, dev, kind, value):
    uid = secrets.token_hex(16)
    try:
        stream, size, name = source(kind, value)
    except (OSError, ValueError):
        return dict(
            ok=False, state="invalid_source", hint="Check FleetUpload directory, filename and size"
        )
    pos = 0
    digest = hashlib.sha256()
    with stream:
        try:
            while pos < size:
                buf = stream.read(min(size - pos, CHUNK))
                if len(buf) != min(size - pos, CHUNK):
                    raise ValueError("file changed")
                digest.update(buf)
                ack = command(
                    "transfer",
                    dev,
                    id=uid,
                    kind=kind,
                    name=name,
                    size=size,
                    offset=pos,
                    data=base64.b64encode(buf).decode("ascii"),
                    digest=hashlib.sha256(buf).hexdigest(),
                )
                pos += len(buf)
                if ack.get("state") != "receiving":
                    if ack.get("state") != FINISHED[kind]:
                        return dict(ok=False, state=ack.get("state", "unconfirmed"))
                    if pos != size or ack["offset"] != size or ack["sha256"] != digest.hexdigest():
                        return dict(ok=False, state="unconfirmed")
                    return dict(ok=True, state=ack["state"], bytes=size, saved_name=ack.get("name"))
                if ack.get("offset") != pos:
                    raise ValueError("position mismatch")
        except Exception:
            if pos and pos < size:
                try:
                    command("transfer", dev, id=uid, cancel=True)
                except Exception:
                    pass
    return dict(ok=False, state="unconfirmed", hint="Check device before repeating")


def batch(command, devices, items):
    if (
        not isinstance(devices, list)
        or not 1 <= len(devices) <= 16
        or len(set(devices)) != len(devices)
    ):
        raise ValueError("select 1-16 unique devices")
    if not all(isinstance(d, str) and re.fullmatch("[a-z0-9_-]{1,48}", d) for d in devices):
        raise ValueError("invalid device")
    if (
        not isinstance(items, list)
        or not 1 <= len(items) <= 32
        or any(
            not isinstance(i, dict)
            or set(i) != {"kind", "value"}
            or i["kind"] not in KINDS
            or not isinstance(i["value"], str)
            for i in items
        )
    ):
        raise ValueError("invalid items")
    if sum(i["kind"] == "text" for i in items) > 1:
        raise ValueError("only one clipboard value per batch")
    allowed = command("list")
    if not set(devices) <= set(allowed):
        raise RuntimeError("Unknown or unauthorized destination")

    def per_device(dev):
        try:
            status = command("status", dev)
        except Exception:
            return [dict(device=dev, ok=False, state="unavailable")]
        if status.get("locked") or not status.get("transfer"):
            return [
                dict(
                    device=dev, ok=False, state="locked" if status.get("locked") else "update_agent"
                )
            ]
        results = []
        for index, item in enumerate(items):
            result = send(command, dev, item["kind"], item["value"])
            results.append(dict(device=dev, index=index, kind=item["kind"], **result))
        return results

    with ThreadPoolExecutor(max_workers=3) as pool:
        return [row for rows in pool.map(per_device, devices) for row in rows]
