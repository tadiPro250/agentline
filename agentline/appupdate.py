"""Updates for the phone app, delivered over the private line itself (no store, no adb).

The daemon offers one APK, in this order: `apk_path` in config; else your own build in android/ (if you build the
app yourself); else the latest release APK, which updates.py downloads from GitHub Releases. The app downloads
it in chunks, checks the SHA-256, and Android asks you to confirm. Same signing key = in-place update.
"""
import hashlib
import json
from pathlib import Path

from . import config

CHUNK = 64 * 1024
_cache = {}


def local_build(cfg=None):
    """Your own build of the app (android/app/build/...), or None."""
    cfg = cfg or config.load()
    out = Path(cfg.get("app_build_dir") or config.REPO / "android" / "app" / "build" / "outputs" / "apk" / "release")
    apk = out.expanduser() / "app-release.apk"
    return apk if apk.exists() else None


def _gradle_meta(path):
    info = json.loads(path.read_text())["elements"][0]
    return int(info["versionCode"]), info.get("versionName", "")


def _source():
    """(apk path, (versionCode, versionName)) of the APK to offer, or (None, None)."""
    from . import updates
    cfg = config.load()
    try:
        if cfg.get("apk_path"):
            apk = Path(cfg["apk_path"]).expanduser()
            return apk, _gradle_meta(apk.with_name("output-metadata.json"))
        apk = local_build(cfg)
        if apk:
            return apk, _gradle_meta(apk.with_name("output-metadata.json"))
        got = updates.downloaded()
        if got:
            return updates.APK, got
    except (OSError, ValueError, KeyError, IndexError):
        pass
    return None, None


def latest():
    apk, ver = _source()
    if not apk:
        return None
    try:
        st = apk.stat()
    except OSError:
        return None
    key = (str(apk), st.st_mtime, st.st_size)
    if _cache.get("key") != key:
        _cache["key"] = key
        _cache["sha"] = hashlib.sha256(apk.read_bytes()).hexdigest()
    return {"version": ver[0], "name": ver[1], "size": st.st_size,
            "sha256": _cache["sha"]}


async def send_apk(conn):
    info = latest()
    if not info:
        await conn.send("J", {"t": "toast", "text": "No app build found on the computer."})
        return
    apk, _ = _source()
    data = apk.read_bytes()
    await conn.send("J", {"t": "apk_begin", **info})
    for i in range(0, len(data), CHUNK):
        await conn.send("F", data[i:i + CHUNK])
    await conn.send("J", {"t": "apk_end"})
