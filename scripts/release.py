#!/usr/bin/env python3
"""Publish a new AgentLine release (maintainers only).

    python3 scripts/release.py 1.2.0 --notes "What changed, in a sentence or two"
    python3 scripts/release.py 1.2.0 --notes-file notes.md
    python3 scripts/release.py 1.2.0 --dry-run          (build and check, publish nothing)

It bumps the version (agentline/__init__.py, the Android app's versionName + versionCode, and the iPhone app's
MARKETING_VERSION + CURRENT_PROJECT_VERSION), builds the APK signed
with the release key, checks the signature, then commits, tags, pushes and creates the GitHub release with two
assets: agentline.apk and agentline.json (version + SHA-256). Every user's computer picks the release up within
12 hours; the Android app updates over the line and the computer is told to run `agentline update`. iPhone users
update by running the app from Xcode again.

Needs: a clean main branch, android/keystore.properties (the release key, never committed), JDK 17+, the
Android SDK, and `gh` signed in.
"""
import argparse
import glob
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GRADLE = ROOT / "android" / "app" / "build.gradle.kts"
INIT = ROOT / "agentline" / "__init__.py"
PBXPROJ = ROOT / "ios" / "AgentLine.xcodeproj" / "project.pbxproj"
APK = ROOT / "android" / "app" / "build" / "outputs" / "apk" / "release" / "app-release.apk"
DIST = ROOT / "dist"
# SHA-256 of the release signing certificate. Every release must match it, or installed apps can't update.
RELEASE_CERT = "d657a15d6725eb4fabf1add3de40f6a4792f5b1bf67adf02c80b0eb478fec1fd"


def run(*cmd, **kw):
    print("  $", " ".join(str(c) for c in cmd))
    return subprocess.run([str(c) for c in cmd], check=True, **kw)


def out(*cmd):
    return subprocess.run([str(c) for c in cmd], check=True, capture_output=True, text=True).stdout.strip()


def die(msg):
    print("✗", msg)
    sys.exit(1)


def java_home():
    if os.environ.get("JAVA_HOME"):
        return os.environ["JAVA_HOME"]
    try:
        return out("/usr/libexec/java_home", "-v", "17+")
    except (subprocess.CalledProcessError, FileNotFoundError):
        return None


def apksigner():
    sdk = os.environ.get("ANDROID_HOME") or os.path.expanduser("~/Library/Android/sdk")
    found = sorted(glob.glob(f"{sdk}/build-tools/*/apksigner"))
    return found[-1] if found else shutil.which("apksigner")


def main():
    ap = argparse.ArgumentParser(description="Publish a new AgentLine release.")
    ap.add_argument("version", help="new version, e.g. 1.2.0")
    ap.add_argument("--notes", default="")
    ap.add_argument("--notes-file")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    if not re.fullmatch(r"\d+\.\d+\.\d+", a.version):
        die("version must look like 1.2.0")
    notes = Path(a.notes_file).read_text() if a.notes_file else a.notes
    if not notes and not a.dry_run:
        die("say what changed: --notes '…' or --notes-file notes.md")

    os.chdir(ROOT)
    print("checking…")
    if out("git", "branch", "--show-current") != "main":
        die("release from the main branch")
    if out("git", "status", "--porcelain"):
        die("commit or stash your changes first")
    if not (ROOT / "android" / "keystore.properties").exists():
        die("android/keystore.properties (the release key) is missing; see docs/releasing.md")
    cur = re.search(r'__version__ = "([^"]+)"', INIT.read_text()).group(1)
    if tuple(map(int, a.version.split("."))) <= tuple(map(int, cur.split("."))):
        die(f"{a.version} isn't newer than the current {cur}")
    if not a.dry_run:
        out("gh", "auth", "status")

    print(f"bumping {cur} → {a.version}…")
    INIT.write_text(re.sub(r'__version__ = "[^"]+"', f'__version__ = "{a.version}"', INIT.read_text()))
    g = GRADLE.read_text()
    code = int(re.search(r"versionCode = (\d+)", g).group(1)) + 1
    g = re.sub(r"versionCode = \d+", f"versionCode = {code}", g)
    g = re.sub(r'versionName = "[^"]+"', f'versionName = "{a.version}"', g)
    GRADLE.write_text(g)
    x = PBXPROJ.read_text()
    x = re.sub(r"MARKETING_VERSION = [^;]+;", f"MARKETING_VERSION = {a.version};", x)
    x = re.sub(r"CURRENT_PROJECT_VERSION = \d+;", f"CURRENT_PROJECT_VERSION = {code};", x)
    PBXPROJ.write_text(x)

    print("building the app…")
    env = dict(os.environ)
    if java_home():
        env["JAVA_HOME"] = java_home()
    run("./gradlew", "--no-daemon", "-q", "assembleRelease", cwd=ROOT / "android", env=env)
    signer = apksigner()
    if signer:
        certs = out(signer, "verify", "--print-certs", APK)
        if RELEASE_CERT not in certs:
            die("the APK isn't signed with the release key: installed apps couldn't update to it")
        print("✓ signed with the release key")
    else:
        print("· apksigner not found: skipped the signature check")

    DIST.mkdir(exist_ok=True)
    shutil.copy2(APK, DIST / "agentline.apk")
    data = (DIST / "agentline.apk").read_bytes()
    meta = {"versionCode": code, "versionName": a.version, "sha256": hashlib.sha256(data).hexdigest(),
            "size": len(data)}
    (DIST / "agentline.json").write_text(json.dumps(meta, indent=2) + "\n")
    print(f"✓ dist/agentline.apk ({len(data) // 1024} KB, versionCode {code})")

    if a.dry_run:
        run("git", "checkout", "--", str(INIT), str(GRADLE), str(PBXPROJ))
        print("dry run: nothing committed or published (version bump undone)")
        return
    print("publishing…")
    run("git", "commit", "-q", "-am", f"Release {a.version}")
    run("git", "tag", f"v{a.version}")
    run("git", "push", "-q", "origin", "main", f"v{a.version}")
    run("gh", "release", "create", f"v{a.version}", DIST / "agentline.apk", DIST / "agentline.json",
        "--title", f"AgentLine {a.version}", "--notes",
        notes + "\n\n**Update:** on your computer run `agentline update`. The Android app then offers its update "
        "over the line (Home → Update). iPhone: `git pull`, then run the app from Xcode again. New install: see the "
        "README.\n\n"
        f"APK signing certificate SHA-256: {RELEASE_CERT}")
    print(f"✓ released {a.version}. Computers pick it up within 12 hours (or now, with: agentline update)")


if __name__ == "__main__":
    main()
