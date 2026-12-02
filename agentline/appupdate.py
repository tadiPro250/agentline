"""Updates for the phone app, delivered over the private line itself (no store, no adb).

The daemon offers the newest APK built in android/ (or `apk_path` in config); the app downloads it in
chunks, checks the SHA-256, and Android asks you to confirm the install. Same signing key = in-place update.
"""
import hashlib
import json
from pathlib import Path

from . import config

CHUNK = 64 * 1024
_cache = {}


def _paths():
    cfg = config.load()
    if cfg.get("apk_path"):
        apk = Path(cfg["apk_path"]).expanduser()
        return apk, apk.with_name("output-metadata.json")
    out = config.REPO / "android" / "app" / "build" / "outputs" / "apk" / "release"
    return out / "app-release.apk", out / "output-metadata.json"


def latest():
    apk, meta = _paths()
    try:
        st = apk.stat()
        info = json.loads(meta.read_text())["elements"][0]
    except (OSError, ValueError, KeyError, IndexError):
        return None
    key = (str(apk), st.st_mtime, st.st_size)
    if _cache.get("key") != key:
        _cache["key"] = key
        _cache["sha"] = hashlib.sha256(apk.read_bytes()).hexdigest()
    return {"version": info["versionCode"], "name": info.get("versionName", ""), "size": st.st_size,
            "sha256": _cache["sha"]}


async def send_apk(conn):
    info = latest()
    if not info:
        await conn.send("J", {"t": "toast", "text": "No app build found on the Mac."})
        return
    apk, _ = _paths()
    data = apk.read_bytes()
    await conn.send("J", {"t": "apk_begin", **info})
    for i in range(0, len(data), CHUNK):
        await conn.send("F", data[i:i + CHUNK])
    await conn.send("J", {"t": "apk_end"})
