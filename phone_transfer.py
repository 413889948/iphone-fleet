"""Bundled into the visible AScript project by enroll.py. No network listeners."""

import os, re, base64, hashlib, tempfile, shutil, time, threading
from pathlib import Path

_CHUNK = 256 * 1024
_LIMIT = 256 * 1024 * 1024
_active_files = {}
_file_lock = threading.Lock()


def _photos():
    import ctypes

    ctypes.CDLL("/System/Library/Frameworks/Photos.framework/Photos")
    from rubicon.objc import ObjCClass

    lib = ObjCClass("PHPhotoLibrary")
    if not ObjCClass("NSBundle").mainBundle.objectForInfoDictionaryKey_(
        "NSPhotoLibraryAddUsageDescription"
    ):
        return "unsupported"
    return {0: "ask", 1: "restricted", 2: "denied", 3: "allowed", 4: "allowed"}.get(
        int(lib.authorizationStatusForAccessLevel_(1)), "unsupported"
    )


def _save_media(path, kind):
    from rubicon.objc import ObjCClass, Block
    import ctypes

    auth = _photos()
    lib = ObjCClass("PHPhotoLibrary")
    if auth == "ask":
        # Never request read access. The owner resolves the iOS prompt.
        system._fleet_permission_cb = Block(lambda status: None, None, ctypes.c_long)
        lib.requestAuthorizationForAccessLevel_handler_(1, system._fleet_permission_cb)
        return "photo_permission"
    if auth != "allowed":
        return "photo_permission"
    url = ObjCClass("NSURL").fileURLWithPath_(str(path))
    request = ObjCClass("PHAssetChangeRequest")
    created = []

    def changes():
        try:
            if kind == "image":
                item = request.creationRequestForAssetFromImageAtFileURL_(url)
            else:
                item = request.creationRequestForAssetFromVideoAtFileURL_(url)
            created.append(bool(item and item.placeholderForCreatedAsset))
        except Exception:
            created.append(False)

    callback = Block(changes, None)
    ok = lib.sharedPhotoLibrary.performChangesAndWait_error_(callback, None)
    return "photos" if ok and created == [True] else "photo_rejected"


def _commit_transfer(path, kind, name, uid):
    if kind in ("image", "video"):
        return _save_media(path, kind), None
    if kind == "text":
        content = path.read_text(encoding="utf-8")
        from ascript.ios import system

        system.set_clipboard(content)
        if system.get_clipboard() != content:
            return "clipboard_unconfirmed", None
        return "clipboard", None
    dest = Path.home() / "Documents" / "Fleet"
    if dest.is_symlink():
        raise ValueError()
    dest.mkdir(exist_ok=True, mode=0o700)
    # Never overwrite an existing document or accept a caller-supplied path.
    final = dest / name
    if final.exists() or final.is_symlink():
        final = dest / (uid[:10] + "-" + name)
    try:
        with final.open("xb") as out:
            try:
                with path.open("rb") as src:
                    shutil.copyfileobj(src, out, 256 * 1024)
            except Exception:
                final.unlink(missing_ok=True)
                raise
    except FileExistsError:
        return "file_exists", None
    return "files", final.name


def _drop_transfer(uid):
    state = _active_files.pop(uid, None)
    if state:
        state["path"].unlink(missing_ok=True)


def _prune_transfers():
    for uid, state in list(_active_files.items()):
        if time.monotonic() - state["ts"] > 600:
            _drop_transfer(uid)


def _transfer(a):
    uid = a["id"]
    if not isinstance(uid, str) or not re.fullmatch("[a-f0-9]{32}", uid):
        raise ValueError()
    with _file_lock:
        _prune_transfers()
        if a.get("cancel") is True:
            _drop_transfer(uid)
            return {"state": "cancelled"}
        kind, name, size, pos = (a[k] for k in ("kind", "name", "size", "offset"))
        if kind not in ("file", "text", "image", "video") or type(size) != int or type(pos) != int:
            raise ValueError()
        if not 0 <= pos < size <= (_CHUNK if kind == "text" else _LIMIT):
            raise ValueError()
        if (
            not isinstance(name, str)
            or name.startswith(".")
            or not name.strip()
            or len(name.encode()) > 180
            or re.search(r"[/\\:\x00-\x1f\x7f\u202a-\u202e\u2066-\u2069]", name)
        ):
            raise ValueError()
        suffix = Path(name).suffix.lower()
        if kind == "image" and suffix not in (
            ".png",
            ".jpg",
            ".jpeg",
            ".heic",
            ".heif",
            ".gif",
            ".webp",
        ):
            raise ValueError()
        if kind == "video" and suffix not in (".mp4", ".mov", ".m4v"):
            raise ValueError()
        data = base64.b64decode(a["data"], validate=True)
        if len(data) != min(_CHUNK, size - pos) or hashlib.sha256(data).hexdigest() != a["digest"]:
            raise ValueError()
        if pos == 0:
            if uid in _active_files or len(_active_files) >= 4:
                raise ValueError()
            tmp = Path(tempfile.gettempdir()) / "fleet-incoming"
            tmp.mkdir(exist_ok=True, mode=0o700)
            if shutil.disk_usage(tmp).free < size * 2 + 32 * 1024 * 1024:
                return {"state": "no_space"}
            path = tmp / (uid + (suffix if kind in ("image", "video") else ".part"))
            path.touch(mode=0o600, exist_ok=False)
            _active_files[uid] = dict(
                path=path,
                meta=(name, kind, size),
                offset=0,
                ts=time.monotonic(),
                sha=hashlib.sha256(),
            )
        item = _active_files.get(uid)
        if not item or item["meta"] != (name, kind, size) or item["offset"] != pos:
            raise ValueError()
        path = item["path"]
        try:
            with path.open("ab") as out:
                out.write(data)
            item["sha"].update(data)
            item["offset"] += len(data)
            item["ts"] = time.monotonic()
            if item["offset"] < size:
                return {"state": "receiving", "offset": item["offset"]}
            from ascript.ios import system

            if system.is_locked():
                return {"state": "locked"}
            state, saved = _commit_transfer(path, kind, name, uid)
            return dict(state=state, offset=size, sha256=item["sha"].hexdigest(), name=saved)
        except Exception:
            _drop_transfer(uid)
            raise
        finally:
            if item["offset"] == size:
                _drop_transfer(uid)


def _sweep_files():
    tmp = Path(tempfile.gettempdir()) / "fleet-incoming"
    while True:
        try:
            with _file_lock:
                _prune_transfers()
                if tmp.is_dir():
                    for path in tmp.iterdir():
                        if (
                            re.fullmatch(r"[0-9a-f]{32}\.[a-z0-9]+", path.name)
                            and time.time() - path.stat().st_mtime > 600
                        ):
                            path.unlink(missing_ok=True)
        except Exception:
            pass
        time.sleep(60)
