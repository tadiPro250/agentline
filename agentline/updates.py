"""New releases reach everyone: the computer checks GitHub Releases, and the phone app updates over the private line.

Twice a day the daemon asks GitHub for the latest release of AgentLine (one HTTPS request; nothing about you is
sent). If the release has a newer phone app, the computer downloads it, checks its SHA-256 against the release's
agentline.json, and offers it to the phone the same way it offers your own builds: the app shows an update
card, downloads the APK over the line, and Android asks you to confirm. If the computer's own code is older than the
release, your phone gets a one-time notice: run `agentline update` on the computer.

Built the app yourself? Then your own builds win (a release APK is signed with a different key and Android
would refuse it as an update): `git pull`, rebuild, and the computer offers it.
"""
import hashlib
import json
import re
import time
import urllib.request

from . import __version__, config

APP_DIR = config.HOME / "app"
APK = APP_DIR / "agentline.apk"
META = APP_DIR / "agentline.json"
STATE_FILE = config.HOME / "update.json"


def _api(cfg):
    u = cfg.get("updates") or {}
    return u.get("api") or f"https://api.github.com/repos/{u.get('repo') or 'tadiPro250/agentline'}/releases/latest"


def _get(url, timeout=20):
    req = urllib.request.Request(url, headers={"User-Agent": "agentline-updater",
                                               "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def vtuple(v):
    nums = [int(n) for n in re.findall(r"\d+", str(v or ""))[:3]]
    return tuple(nums + [0] * (3 - len(nums)))


def state():
    try:
        return json.loads(STATE_FILE.read_text())
    except (OSError, ValueError):
        return {}


def _save_state(s):
    STATE_FILE.write_text(json.dumps(s, indent=2))


def check(cfg):
    """Ask GitHub for the latest release. Returns {latest, current, mac_outdated, url, assets}."""
    rel = json.loads(_get(_api(cfg)))
    latest = str(rel.get("tag_name", "")).lstrip("v")
    info = {"latest": latest, "current": __version__, "mac_outdated": vtuple(latest) > vtuple(__version__),
            "url": rel.get("html_url"), "checked": time.time(),
            "assets": {a["name"]: a["browser_download_url"] for a in rel.get("assets", [])}}
    s = state()
    s.update({k: v for k, v in info.items() if k != "assets"})
    _save_state(s)
    return info


def downloaded():
    """(versionCode, versionName) of the release APK on this computer, or None."""
    try:
        m = json.loads(META.read_text())
        return (int(m["versionCode"]), m.get("versionName", "")) if APK.exists() else None
    except (OSError, ValueError, KeyError):
        return None


def fetch_app(info):
    """Download the release's phone app if it's newer than the one here. Returns its version name, or None."""
    meta_url, apk_url = info["assets"].get("agentline.json"), info["assets"].get("agentline.apk")
    if not (meta_url and apk_url):
        return None
    meta = json.loads(_get(meta_url))
    have = downloaded()
    if have and int(meta["versionCode"]) <= have[0]:
        return None
    data = _get(apk_url, timeout=180)
    if hashlib.sha256(data).hexdigest() != meta["sha256"]:
        raise ValueError("downloaded app doesn't match the release checksum; not offering it")
    APP_DIR.mkdir(parents=True, exist_ok=True)
    tmp = APK.with_suffix(".part")
    tmp.write_bytes(data)
    tmp.replace(APK)
    META.write_text(json.dumps(meta, indent=2))
    return meta.get("versionName") or str(meta["versionCode"])


def run(cfg):
    """One check: returns (info, new app version downloaded or None). Raises OSError/ValueError on failure."""
    from . import appupdate
    info = check(cfg)
    got = None if appupdate.local_build(cfg) else fetch_app(info)
    return info, got


def should_notify_mac(info):
    """True once per release that is newer than this computer's code."""
    if not info.get("mac_outdated"):
        return False
    s = state()
    if s.get("notified") == info["latest"]:
        return False
    s["notified"] = info["latest"]
    _save_state(s)
    return True
