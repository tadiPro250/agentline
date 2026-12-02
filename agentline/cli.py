"""agentline: a private phone line between you and your AI coding agent. Local, private, free.
Runs on macOS, Windows and Linux; the phone app on Android or iPhone.

  agentline install [--agent claude,codex,gemini,antigravity] [--talk <preset>] [--no-model]
                                 run the daemon at login, fetch the speech model, and give each agent the phone
                                 tools (MCP server + skill). --talk picks who answers when you call (default: the
                                 first agent listed that has a command-line tool)
  agentline doctor [--quick]     check everything, including one real test turn with your agent
  agentline pair                 show a pairing code for the phone app
  agentline status               is the daemon up, is the phone connected, away mode
  agentline network              how the phone reaches this computer (Wi-Fi, Tailscale, your relay)
  agentline network tailscale on|off
  agentline relay deploy <user@host> [-i key] | set <host> <secret> [port] | off | status | secret
  agentline agent [set <preset> | name <Name> | test]
                                 the agent that answers calls (presets: claude, codex, gemini, custom)
  agentline away on|off          away mode: your agent may call you without being told to
  agentline call "text"          test call (waits for a reply and prints it)
  agentline tasks                jobs you handed off on calls       (stop <id> to stop one)
  agentline saved [show <id>]    results saved for you (also in the app's Saved tab)
  agentline voice [list | set <name> | auto | try ["text"]]
  agentline prs [on | off | review]
                                 optional recipe: batch reviews of pull requests waiting on you (needs gh)
  agentline devices | unpair <id>
  agentline update [--check]     update AgentLine: new code, skill and phone app (--check: just look)
  agentline version              this computer's AgentLine version
  agentline uninstall            undo install (keeps ~/.agentline)
  agentline test                 end-to-end test with a simulated phone (no phone or network needed)
  agentline iphone [push <AuthKey.p8> --key-id ID --team-id ID | off]   ring the iPhone app while it's closed
                                 iPhone: ring even when the app is closed (Apple push; see ios/README.md)
  agentline daemon | mcp [--as Name] | hook stop|notify      (used by the service and your agents)
"""
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from . import agents, config, proto, service, system

BIN = config.REPO / "bin" / "agentline"
SETTINGS = Path.home() / ".claude" / "settings.json"
HOOK_TAG = "agentline hook"
MODEL_URL = "https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-small.en.bin"
TARGETS = ("claude", "codex", "gemini", "antigravity")
CALLER = {"claude": "Claude", "codex": "Codex", "gemini": "Gemini", "antigravity": "Gemini"}


def _api(op, **kw):
    try:
        return proto.api(op, **kw)
    except ConnectionError as e:
        print(e)
        sys.exit(1)


def cmd_status():
    try:
        st = proto.api("status")
    except ConnectionError:
        print("daemon=DOWN (run: agentline install)")
        return 1
    print(f"daemon=up mac='{st['mac']}' phone={'connected:' + st['device'] if st['phone_connected'] else 'not-connected'} "
          f"away={'on' if st['away'] else 'off'} call={'open' if st['call_open'] else 'none'}")
    return 0


def lan_ips():
    return system.lan_ips()


def cmd_pair():
    r = _api("pair")
    print("On the phone: open the app → Pair → pick this computer (or type its address) → enter the code.\n")
    print(f"   Code         {r['code'][:4]} {r['code'][4:]}      (valid 5 minutes)")
    addrs = ", ".join(f"{ip}:{r['port']}" for ip in lan_ips()) or "?"
    print(f"   Address      {addrs}")
    from . import tailnet
    if ts := tailnet.address(max_age=0):
        print(f"   Tailscale    {ts}:{r['port']}   (the phone uses it from other networks)")
    print(f"   Safety code  {r['safety']}   ← the app shows the same; if not, don't pair")
    return 0


def cmd_devices():
    for d in _api("devices")["devices"]:
        print(f"{d['id'][:12]}  {d['name']}  paired {time.strftime('%Y-%m-%d', time.localtime(d['paired_at']))}")
    return 0


def cmd_unpair(dev):
    devices = _api("devices")["devices"]
    match = [d for d in devices if d["id"].startswith(dev)]
    if len(match) != 1:
        print("no unique device matches", dev)
        return 1
    _api("unpair", id=match[0]["id"])
    print("unpaired", match[0]["name"])
    return 0


def cmd_away(arg):
    if arg in ("on", "off"):
        try:
            proto.api("away", on=arg == "on")
        except ConnectionError:
            config.set_away(arg == "on")
    print("away mode", "ON: your agent will call you when it needs you" if config.away() else "off")
    return 0


def cmd_iphone(args):
    """iPhones only ring while the app is closed through an Apple VoIP push, sent with your own key."""
    from . import push
    sub = args[0] if args else "status"
    if sub == "push":
        opts = dict(zip(args[2::2], args[3::2])) if len(args) > 1 else {}
        key, kid, team = (args[1] if len(args) > 1 else None), opts.get("--key-id"), opts.get("--team-id")
        if not (key and kid and team):
            print("usage: agentline iphone push <AuthKey_XXXX.p8> --key-id XXXX --team-id YOURTEAMID\n"
                  "  Make the key at developer.apple.com → Certificates, IDs & Profiles → Keys → + → Apple Push "
                  "Notifications service (APNs). The Key ID is in the file name; the Team ID is at the top right.")
            return 2
        from . import ecc
        try:
            text = Path(key).expanduser().read_text()
            ecc.private_key_from_pem(text)
        except (OSError, ValueError) as e:
            print(f"couldn't read that key: {e}")
            return 1
        push.KEY_FILE.parent.mkdir(parents=True, exist_ok=True)
        push.KEY_FILE.write_text(text)
        try:
            os.chmod(push.KEY_FILE, 0o600)
        except OSError:
            pass
        _edit_config(iphone_push={"key_id": kid.strip(), "team_id": team.strip()})
        cfg = config.load()
        # a made-up device token: Apple answers BadDeviceToken when the key and team are right
        ok, why = push.send(cfg, {"token": "0" * 64, "topic": "agentline.check.voip", "env": "sandbox"}, {})
        if why in ("InvalidProviderToken", "ExpiredProviderToken"):
            print("Apple didn't accept that key: check the Key ID and Team ID (and that the key has APNs enabled).")
            return 1
        print(f"push key saved and checked with Apple ({why}). The iPhone app now rings even when it's closed.")
        _restart_daemon()
        return 0
    if sub == "off":
        _edit_config(iphone_push={})
        try:
            push.KEY_FILE.unlink()
        except OSError:
            pass
        _restart_daemon()
        print("iPhone push off: the iPhone app only rings while it's open")
        return 0
    cfg = config.load()
    p = push.settings(cfg)
    print("push key:", f"{p['key_id']} (team {p['team_id']})" if p else "not set up (agentline iphone push …)")
    phones = [d for d in proto.read_json(config.DEVICES_FILE, {}).values() if d.get("platform") == "ios"]
    for d in phones:
        info = d.get("push") or {}
        print(f"  {d['name']}: " + (f"can ring while closed ({info.get('env', 'production')}, {info.get('topic')})"
                                    if info.get("token") else "rings only while the app is open (no push token)"))
    if not phones:
        print("  no iPhone paired yet")
    return 0


def cmd_call(text):
    from .line import PhoneError, one_shot
    print("ringing...", flush=True)
    try:
        name = agents.name(config.load())
        reply = one_shot(text or f"Hi, it's {name}. This is a test call. Say something after the tone.",
                         subtitle="test call")
    except PhoneError as e:
        print("failed:", e)
        return 1
    print("you said:", repr(reply))
    return 0


def cmd_tasks(args):
    from . import tasks
    if args[:1] == ["stop"] and len(args) > 1:
        print("stopped" if tasks.stop(args[1]) else "no running headless job with that id")
        return 0
    for t in tasks.recent(20):
        when = time.strftime("%m-%d %H:%M", time.localtime(t["started"]))
        print(f"{when}  {t['state']:8} {t['project'] or '-':16} {t['id'] or '-':16} {t['text'][:60]}")
    print(f"\nClaude Code jobs: claude agents / claude attach <id>.  Others: logs in {config.HOME / 'jobs'}/")
    return 0


def cmd_prs(arg):
    from . import prs
    cfg = config.load()
    if arg in ("on", "off", "enable", "disable"):
        on = arg in ("on", "enable")
        config.update(prs={"enabled": on})
        _restart_daemon()
        print("PR reviews " + ("on: your agent watches for pull requests waiting on you (needs `gh auth login`)"
                               if on else "off"))
        return 0
    if not cfg["prs"]["enabled"]:
        print("PR reviews are off. Turn them on with:  agentline prs on")
        return 0
    if arg == "review":
        print(prs.start_batch(cfg, "started from the terminal"))
        try:
            proto.api("state_changed")
        except ConnectionError:
            pass
        return 0
    prs.poll_and_maybe_batch(cfg) if arg == "poll" else None
    s = prs.summary(cfg)
    print(f"{s['queued']} waiting for your review" + ("  (a batch is running)" if s["batch_running"] else ""))
    for it in s["items"]:
        print(f"  {it['key']:40} {it['author']:16} {it['title'][:70]}")
    print(f"\nRule: {s['rule']}.  Drafts land in {config.REVIEWS_DIR}/")
    return 0


def _edit_config(**changes):
    """Change only the given keys in config.json (don't freeze every default into the file)."""
    saved = json.loads(config.CONFIG_FILE.read_text()) if config.CONFIG_FILE.exists() else {}
    saved.update(changes)
    config.save(saved)


def cmd_voice(args):
    from . import audio
    cfg = config.load()
    sub = args[0] if args else "list"
    if sub == "list":
        cur = audio.best_voice(cfg["voice"])
        print(f"Speaking with: {cur}" + ("  (automatic)" if not cfg["voice"] else ""))
        for v in audio.voices():
            mark = "→" if v["name"] == cur else " "
            print(f" {mark} {v['name']:28} {v['locale']}  {v['quality']}")
        print(f"\nengine: {audio.engine()}")
        if not any(v["quality"] in ("siri", "premium") for v in audio.voices()):
            hint = audio.voice_hint()
            if hint:
                print("\n" + hint)
        return 0
    if sub in ("set", "auto"):
        name = None if sub == "auto" else " ".join(args[1:])
        if name and not any(name in (v["name"], v["name"].split(" (")[0]) for v in audio.voices()):
            print(f"No installed voice called {name!r}. See: agentline voice list")
            return 1
        config.update(voice=name)
        _restart_daemon()
        print(f"voice: {audio.best_voice(name)}" + ("  (automatic)" if not name else ""))
        return 0
    if sub == "try":
        text = " ".join(args[1:]) or f"Hey, it's {agents.name(cfg)}. I found three flights that fit. Want me to save them for you?"
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            wav = Path(td) / "try.wav"
            audio.speak_to_wav(text, wav, cfg["voice"], cfg.get("speech_rate"), beep=False)
            if not system.play_wav(wav):
                print("no audio player found (install pulseaudio-utils or alsa-utils)")
        return 0
    print(__doc__)
    return 2


def cmd_saved(args):
    from . import notes
    if args and args[0] == "show" and len(args) > 1:
        for n in notes._load():
            if n["id"] == args[1]:
                print(f"# {n['title']}\n\n{n['body']}")
                return 0
        print("no such note")
        return 1
    items = notes.recent(30, body_limit=400)
    if not items:
        print('Nothing saved yet. On a call, try: "look that up and keep it for me".')
    for n in items:
        print(f"{time.strftime('%d %b %H:%M', time.localtime(n['at']))}  {n['id']}  {n['title']}")
    if items:
        print(f"\nFiles: {notes.NOTES_DIR}/   Full text: agentline saved show <id>")
    return 0


def cmd_relay(args):
    sub = args[0] if args else "status"
    if sub == "secret":
        import secrets
        print(secrets.token_urlsafe(32))
        return 0
    if sub == "deploy":
        return _relay_deploy(args[1:])
    if sub == "set":
        if len(args) < 3:
            print("usage: agentline relay set <host> <secret> [port]")
            return 2
        _edit_config(relay={"host": args[1], "secret": args[2], "port": int(args[3]) if len(args) > 3 else 443})
        _restart_daemon()
        print(f"relay set to {args[1]}:{args[3] if len(args) > 3 else 443}; the phone learns it on its next connect")
        time.sleep(4)
    elif sub == "off":
        _edit_config(relay={"host": None, "secret": None, "port": 443})
        _restart_daemon()
        print("relay off: calls only on the same network")
        return 0
    try:
        st = proto.api("status")
    except ConnectionError:
        print("daemon not running")
        return 1
    r = config.load()["relay"]
    print(f"relay={st.get('relay')}  {r['host'] or '(not set)'}:{r['port']}   phone={'via ' + st['via'] if st.get('via') else 'not connected'}")
    return 0


def cmd_network(args):
    """How the phone reaches this computer: every route ends in the same pinned TLS, the app tries them in order."""
    from . import relay_client, tailnet
    if args[:1] == ["tailscale"] and args[1:2] in (["on"], ["off"]):
        config.update(tailnet=args[1] == "on")
        _restart_daemon()
        print(f"Tailscale route {args[1]}; the phone learns it on its next connect")
        return 0
    if args[:1] == ["relay"]:
        return cmd_relay(args[1:])
    cfg = config.load()
    try:
        st = proto.api("status")
    except ConnectionError:
        st = {}
    ts = tailnet.address(max_age=0)
    print("How your phone reaches this computer (the app tries these in order):\n")
    print(f"  1. Same Wi-Fi     always on      {', '.join(lan_ips()) or 'no Wi-Fi address right now'}")
    if not cfg.get("tailnet", True):
        print("  2. Tailscale      off            (agentline network tailscale on)")
    elif ts:
        print(f"  2. Tailscale      on             {ts}  (keep Tailscale connected on the phone)")
    else:
        print("  2. Tailscale      not running    free, no server: install Tailscale on this computer and the phone")
    r = cfg["relay"]
    if relay_client.configured(cfg):
        print(f"  3. Your relay     {st.get('relay', '?'):14} {r['host']}:{r['port']}")
    else:
        print("  3. Your relay     not set        any small server: agentline relay deploy <user@host>")
    if st.get("via"):
        print(f"\nPhone connected via {st['via']}.")
    elif st:
        print("\nPhone not connected right now.")
    print("Details: README → Reaching your computer from anywhere")
    return 0


def _relay_deploy(args):
    """agentline relay deploy <user@host> [-i key] [--port 443]: install the relay over SSH and point the computer at it."""
    if not args:
        print("usage: agentline relay deploy <user@public-ip> [-i ~/.ssh/key] [--port 443]")
        return 2
    target, key, port = args[0], None, "443"
    if "-i" in args:
        key = os.path.expanduser(args[args.index("-i") + 1])
    if "--port" in args:
        port = args[args.index("--port") + 1]
    ssh = ["ssh", "-o", "StrictHostKeyChecking=accept-new"] + (["-i", key] if key else [])
    scp = ["scp", "-q", "-o", "StrictHostKeyChecking=accept-new"] + (["-i", key] if key else [])
    src = config.REPO / "relay"
    print(f"copying the relay to {target}…")
    subprocess.run(ssh + [target, "mkdir -p ~/agentline-relay"], check=True)
    subprocess.run(scp + [str(src / "relay.py"), str(src / "install.sh"), f"{target}:agentline-relay/"], check=True)
    print("installing the service…")
    r = subprocess.run(ssh + [target, f"sudo sh ~/agentline-relay/install.sh {port}"], capture_output=True, text=True)
    print(r.stdout.strip().replace(r.stdout.strip().split("RELAY_SECRET=")[-1], "<hidden>") if "RELAY_SECRET=" in r.stdout
          else r.stdout.strip())
    if r.returncode != 0 or "RELAY_SECRET=" not in r.stdout:
        print(r.stderr.strip()[-600:])
        return 1
    secret = r.stdout.split("RELAY_SECRET=")[-1].split()[0]
    host = target.split("@")[-1]
    return cmd_relay(["set", host, secret, port])


def _restart_daemon():
    service.restart()


# ---------------- install ----------------
def _load_settings():
    return json.loads(SETTINGS.read_text()) if SETTINGS.exists() else {}


def _strip_our_hooks(settings):
    hooks = settings.get("hooks", {})
    for event in list(hooks):
        groups = []
        for g in hooks[event]:
            g = dict(g)
            g["hooks"] = [h for h in g.get("hooks", []) if HOOK_TAG not in h.get("command", "")]
            if g["hooks"]:
                groups.append(g)
        if groups:
            hooks[event] = groups
        else:
            del hooks[event]
    if not hooks:
        settings.pop("hooks", None)
    return settings


def _write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        shutil.copy2(path, path.with_name(path.name + ".bak-agentline"))
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=2) + "\n")
    tmp.replace(path)


def _mcp_argv(target):
    return system.python_argv() + [str(BIN), "mcp", "--as", CALLER[target]]


def _hook_cmd(which):
    """The hook command line Claude Code runs (forward slashes: fine on Windows, and in Git Bash)."""
    argv = system.python_argv()
    py = Path(argv[0]).as_posix()
    return f'"{py}"{" -X utf8" if system.IS_WIN else ""} "{BIN.as_posix()}" hook {which}  # {HOOK_TAG}'


def _skill_dirs(target):
    h = Path.home()
    return {"claude": [h / ".claude" / "skills"], "codex": [h / ".agents" / "skills"],
            "gemini": [h / ".agents" / "skills"], "antigravity": [h / ".gemini" / "skills"]}[target]


def _antigravity_configs():
    h = Path.home() / ".gemini"
    found = [p for p in (h / "antigravity" / "mcp_config.json", h / "config" / "mcp_config.json") if p.exists()]
    return found or [h / "antigravity" / "mcp_config.json", h / "config" / "mcp_config.json"]


def _codex_config():
    return Path(os.environ.get("CODEX_HOME", Path.home() / ".codex")) / "config.toml"


def _toml_str(v):
    return json.dumps(str(v))          # a JSON string is a valid TOML basic string


def _codex_strip(text):
    out, skip = [], False
    for line in text.splitlines():
        head = line.strip()
        if head.startswith("["):
            skip = head in ("[mcp_servers.phone]", "[mcp_servers.phone.env]")
        if not skip:
            out.append(line)
    return "\n".join(out).rstrip() + ("\n" if out else "")


def _register(target, remove=False):
    """Give one agent the phone: MCP server `phone` + the AgentLine skill (+ hooks for Claude Code)."""
    argv = _mcp_argv(target)
    done = []
    if target == "claude":
        claude = agents.resolve_bin("claude")
        if not Path(claude).exists():
            if remove:
                return done
            raise RuntimeError("Claude Code isn't installed (no `claude` command)")
        subprocess.run([claude, "mcp", "remove", "-s", "user", "phone"], capture_output=True)
        if not remove:
            r = subprocess.run([claude, "mcp", "add", "-s", "user", "phone", "--", *argv], capture_output=True,
                               text=True)
            if r.returncode != 0:
                raise RuntimeError(f"claude mcp add failed: {r.stderr.strip()[-200:]}")
        s = _strip_our_hooks(_load_settings())
        if not remove:
            hooks = s.setdefault("hooks", {})
            hooks.setdefault("Stop", []).append({"hooks": [
                {"type": "command", "command": _hook_cmd("stop"), "timeout": 600}]})
            hooks.setdefault("Notification", []).append({"hooks": [
                {"type": "command", "command": _hook_cmd("notify"), "timeout": 120}]})
        if SETTINGS.exists() or not remove:
            _write_json(SETTINGS, s)
        done.append("MCP (claude mcp, user scope)")
        done.append("away-mode hooks in ~/.claude/settings.json")
    elif target == "codex":
        path = _codex_config()
        text = _codex_strip(path.read_text()) if path.exists() else ""
        if not remove:
            text += ("\n[mcp_servers.phone]\n"
                     f"command = {_toml_str(argv[0])}\n"
                     f"args = [{', '.join(_toml_str(a) for a in argv[1:])}]\n"
                     "startup_timeout_sec = 20\n"
                     "tool_timeout_sec = 600   # a call can ring and wait for your answer for minutes\n")
        if path.exists() or not remove:
            path.parent.mkdir(parents=True, exist_ok=True)
            if path.exists():
                shutil.copy2(path, path.with_name("config.toml.bak-agentline"))
            path.write_text(text.lstrip("\n"))
        done.append(f"MCP in {path}")
    elif target in ("gemini", "antigravity"):
        paths = [Path.home() / ".gemini" / "settings.json"] if target == "gemini" else _antigravity_configs()
        for path in paths:
            data = json.loads(path.read_text() or "{}") if path.exists() else {}
            servers = data.setdefault("mcpServers", {})
            servers.pop("phone", None)
            if not remove:
                servers["phone"] = {"command": argv[0], "args": argv[1:], "timeout": 600000}
            if path.exists() or not remove:
                _write_json(path, data)
            done.append(f"MCP in {path}")
    for d in _skill_dirs(target):
        dest = d / "agentline"
        if dest.exists():
            shutil.rmtree(dest)
        if not remove:
            d.mkdir(parents=True, exist_ok=True)
            shutil.copytree(config.REPO / "skills" / "agentline", dest)
            done.append(f"skill in {dest}")
    return done


def _download(url, dest, what):
    """Download with a progress line, to dest.part then into place."""
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    req = urllib.request.Request(url, headers={"User-Agent": "agentline-installer"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r, open(part, "wb") as f:
            total = int(r.headers.get("Content-Length") or 0)
            got, shown = 0, -1
            while True:
                chunk = r.read(1 << 20)
                if not chunk:
                    break
                f.write(chunk)
                got += len(chunk)
                pct = got * 100 // total if total else -1
                if pct != shown and sys.stdout.isatty():
                    print(f"\r  {what}: {got >> 20} MB" + (f" ({pct}%)" if total else ""), end="", flush=True)
                    shown = pct
        if sys.stdout.isatty():
            print()
    except OSError as e:
        part.unlink(missing_ok=True)
        raise RuntimeError(f"download failed ({e}); retry, or fetch {url} into {dest.parent} yourself")
    part.replace(dest)
    return dest


def _download_model():
    model = Path(config.DEFAULTS["whisper_model"])
    if model.exists():
        return f"speech model: {model.name} (already here)"
    print(f"downloading the speech-to-text model (466 MB, once) to {model} …", flush=True)
    _download(MODEL_URL, model, model.name)
    return f"speech model: {model.name}"


WHISPER_REPO = "ggml-org/whisper.cpp"


def _whisper_asset():
    import platform
    arm = platform.machine().lower() in ("arm64", "aarch64")
    if system.IS_WIN:
        return "whisper-bin-win-cpu-arm64.zip" if arm else "whisper-bin-x64.zip"
    if system.IS_LINUX:
        return "whisper-bin-ubuntu-arm64.tar.gz" if arm else "whisper-bin-ubuntu-x64.tar.gz"
    return None


def _whisper_works(exe):
    from . import audio
    try:
        r = subprocess.run([exe, "--help"], capture_output=True, timeout=30, env=audio.whisper_env(exe),
                           **system.no_window())
        return r.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def _install_whisper():
    """whisper.cpp: Homebrew's on macOS; on Windows and Linux, the official prebuilt release, into ~/.agentline."""
    cli = config.find_whisper("whisper-cli")
    if Path(cli).exists() and _whisper_works(cli):
        return f"whisper.cpp: {cli}"
    if system.IS_MAC:
        raise RuntimeError("whisper.cpp is missing: run  brew install whisper-cpp  and then install again")
    asset = _whisper_asset()
    req = urllib.request.Request(f"https://api.github.com/repos/{WHISPER_REPO}/releases?per_page=20",
                                 headers={"User-Agent": "agentline-installer"})
    with urllib.request.urlopen(req, timeout=30) as r:
        releases = json.loads(r.read())
    found = next(((rel["tag_name"], a) for rel in releases for a in rel.get("assets", []) if a["name"] == asset),
                 None)
    if not found:
        raise RuntimeError(f"no {asset} in whisper.cpp's releases; build it yourself (README → Linux) and put "
                           "whisper-cli on PATH")
    tag, a = found
    root = config.HOME / "whisper"
    print(f"downloading whisper.cpp {tag} ({a['size'] >> 20} MB) …", flush=True)
    archive = _download(a["browser_download_url"], config.HOME / "downloads" / asset, asset)
    digest = (a.get("digest") or "").removeprefix("sha256:")
    if digest:
        import hashlib
        if hashlib.sha256(archive.read_bytes()).hexdigest() != digest:
            archive.unlink()
            raise RuntimeError("whisper.cpp download doesn't match its checksum; try again")
    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True)
    if asset.endswith(".zip"):
        import zipfile
        with zipfile.ZipFile(archive) as z:
            z.extractall(root)
    else:
        import tarfile
        with tarfile.open(archive) as t:
            if hasattr(tarfile, "data_filter"):
                t.extractall(root, filter="data")
            else:
                t.extractall(root)
    archive.unlink()
    cli = config.find_whisper("whisper-cli")
    if not (Path(cli).exists() and _whisper_works(cli)):
        raise RuntimeError(f"the downloaded whisper.cpp doesn't run here ({cli}); build it yourself "
                           "(README → Linux) and put whisper-cli on PATH")
    return f"whisper.cpp {tag}: {cli}"


def _link_cli():
    """Put `agentline` on PATH: a link (macOS, Linux) or a .cmd launcher (Windows) in a folder on PATH."""
    norm = lambda p: os.path.normcase(os.path.normpath(str(p)))
    path_dirs = {norm(d) for d in os.environ.get("PATH", "").split(os.pathsep) if d}
    if system.IS_WIN:
        local = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
        for d in (Path.home() / ".local" / "bin", local / "Microsoft" / "WindowsApps"):
            if norm(d) in path_dirs and d.is_dir():
                launcher = d / "agentline.cmd"
                py = " ".join(f'"{a}"' if " " in a or "\\" in a else a for a in system.python_argv())
                launcher.write_text(f'@echo off\r\n{py} "{BIN}" %*\r\n', encoding="utf-8")
                return f"command: {launcher}"
        return f"command: run it as  py \"{BIN}\"  (or add a folder on PATH)"
    for d in (Path.home() / ".local" / "bin", Path("/opt/homebrew/bin"), Path("/usr/local/bin")):
        if norm(d) not in path_dirs or not d.is_dir() or not os.access(d, os.W_OK):
            continue
        link = d / "agentline"
        if link.is_symlink() or not link.exists():
            link.unlink(missing_ok=True)
            link.symlink_to(BIN)
            return f"command: {link}"
    return f"command: run it as {BIN} (or add {BIN.parent} to your PATH)"


def _unlink_cli():
    local = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
    for d in (Path.home() / ".local" / "bin", Path("/opt/homebrew/bin"), Path("/usr/local/bin"),
              local / "Microsoft" / "WindowsApps"):
        link = d / "agentline"
        if link.is_symlink() and os.path.realpath(link) == os.path.realpath(BIN):
            link.unlink()
        cmd = d / "agentline.cmd"
        if cmd.exists() and str(BIN) in cmd.read_text(errors="replace"):
            cmd.unlink()


def _discovery_setup():
    """Make sure the phone can find this computer on the network (see mdns.py)."""
    if system.IS_MAC:
        return "network discovery: Bonjour (dns-sd)"
    if system.IS_LINUX and shutil.which("avahi-publish-service"):
        return "network discovery: Avahi"
    try:
        import zeroconf  # noqa: F401
        return "network discovery: zeroconf"
    except ImportError:
        pass
    r = subprocess.run([sys.executable, "-m", "pip", "install", "--user", "--quiet", "zeroconf"],
                       capture_output=True, text=True)
    if r.returncode == 0:
        return "network discovery: zeroconf (installed with pip)"
    hint = "sudo apt install avahi-utils" if system.IS_LINUX else "py -m pip install --user zeroconf"
    return f"network discovery: off; the app can still pair by address (to turn it on: {hint})"


def _firewall_hint(py):
    if system.IS_MAC:
        fw = subprocess.run(["/usr/libexec/ApplicationFirewall/socketfilterfw", "--getglobalstate"],
                            capture_output=True, text=True).stdout
        if "enabled" in fw:
            real = os.path.realpath(py)
            app = Path(real).parent.parent / "Resources" / "Python.app"
            app = str(app) if app.exists() else real
            print("\nmacOS firewall is on; if the phone can't connect, allow the daemon once:")
            print(f"  sudo /usr/libexec/ApplicationFirewall/socketfilterfw --add '{app}' --unblockapp '{app}'")
    elif system.IS_WIN:
        print("\nWindows may ask whether Python can accept connections: allow it on Private networks.")
        print("If the phone can't connect, mark your Wi-Fi as Private (Settings → Network → Wi-Fi → your network),"
              f" or run in an admin terminal:\n  netsh advfirewall firewall add rule name=AgentLine dir=in "
              f"action=allow protocol=TCP localport={config.load()['port']} profile=private")
    elif shutil.which("ufw"):
        st = subprocess.run(["ufw", "status"], capture_output=True, text=True).stdout
        if "active" in st and "inactive" not in st:
            print(f"\nufw is on; let the phone in:  sudo ufw allow {config.load()['port']}/tcp")


def _parse_install(args):
    opts = {"agents": [], "talk": None, "model": True}
    it = iter(args)
    for a in it:
        if a in ("--agent", "--agents"):
            opts["agents"] += [x.strip().lower() for x in next(it, "").split(",") if x.strip()]
        elif a.startswith("--agent="):
            opts["agents"] += [x.strip().lower() for x in a.split("=", 1)[1].split(",") if x.strip()]
        elif a == "--talk":
            opts["talk"] = next(it, None)
        elif a == "--no-model":
            opts["model"] = False
    bad = [a for a in opts["agents"] if a not in TARGETS]
    if bad:
        raise SystemExit(f"unknown agent {bad[0]!r}; choose from {', '.join(TARGETS)}")
    return opts


def cmd_install(args=()):
    opts = _parse_install(list(args))
    cfg = config.load()
    targets = opts["agents"]
    if not targets:                              # default: every agent found on this computer, else Claude Code
        targets = [t for t in ("claude", "codex", "gemini") if Path(agents.resolve_bin(t)).exists()] or ["claude"]
    talk = opts["talk"] or next((t for t in targets if t in ("claude", "codex", "gemini")
                                 and Path(agents.resolve_bin(t)).exists()), None)
    if talk:
        if talk not in agents.PRESETS:
            raise SystemExit(f"--talk: choose from {', '.join(agents.PRESETS)}")
        current = (cfg.get("agent") or {}).get("preset")
        if current != talk or opts["talk"]:
            config.update(agent={"preset": talk, "bin": agents.resolve_bin(agents.PRESETS[talk]["bin"]) or None})

    print(f"AgentLine install ({system.NAME})\n")
    try:
        print("✓", _install_whisper())
    except (OSError, RuntimeError, ValueError) as e:
        print("✗", e)
        return 1
    if opts["model"]:
        try:
            print("✓", _download_model())
        except RuntimeError as e:
            print("✗", e)
            return 1

    py = sys.executable
    config.LOG_DIR.mkdir(parents=True, exist_ok=True)
    bins = [agents.resolve_bin(t) for t in ("claude", "codex", "gemini")] + [agents.settings(config.load())["bin"]]
    try:
        print("✓ daemon:", service.install(bins))
    except (OSError, RuntimeError) as e:
        print("✗ daemon:", e)
        return 1
    print("✓", _link_cli())

    done = []
    for t in targets:
        try:
            for line in _register(t):
                print(f"✓ {t}: {line}")
            done.append(t)
        except (OSError, RuntimeError, ValueError) as e:
            print(f"✗ {t}: {e}")
    known = config.load().get("installed_agents") or []
    config.update(installed_agents=sorted(set(known) | set(done)))
    a = agents.settings(config.load())
    print(f"✓ who answers your calls: {a['name']} ({a['preset']}"
          + (f", {a['bin']})" if a["bin"] else ")")
          + ("" if agents.available(config.load()) else "   ← not usable yet: see  agentline agent"))
    print("✓", _discovery_setup())
    for _ in range(60):
        if proto.api_ready():
            break
        time.sleep(0.25)
    print()
    cmd_status()
    _firewall_hint(py)
    print("\nNext: restart your agent(s) so they load the phone tools, install the phone app (Android or iPhone),"
          " then run  agentline pair")
    return 0


def cmd_uninstall():
    service.uninstall()
    _unlink_cli()
    for t in TARGETS:
        try:
            _register(t, remove=True)
        except (OSError, RuntimeError, ValueError):
            pass
    print("removed the daemon, the phone tools from every agent, the skill and the hooks "
          "(pairings, saved results and the speech model stay in ~/.agentline)")
    return 0


def _registered_targets():
    """Agents that have the phone MCP server registered right now."""
    found = []
    claude = agents.resolve_bin("claude")
    if Path(claude).exists():
        r = subprocess.run([claude, "mcp", "get", "phone"], capture_output=True, text=True)
        if r.returncode == 0:
            found.append("claude")
    if _codex_config().exists() and "[mcp_servers.phone]" in _codex_config().read_text():
        found.append("codex")

    def has_phone(p):
        try:
            return p.exists() and "phone" in (json.loads(p.read_text() or "{}").get("mcpServers") or {})
        except ValueError:
            return False
    if has_phone(Path.home() / ".gemini" / "settings.json"):
        found.append("gemini")
    if any(has_phone(p) for p in _antigravity_configs()):
        found.append("antigravity")
    return found


# ---------------- updates ----------------
def cmd_version():
    from . import __version__
    print(f"AgentLine {__version__}")
    return 0


def _check_updates_now():
    """Ask the daemon (it also offers a new app to the phone); without a daemon, check here."""
    from . import updates
    try:
        r = proto.api("check_updates")
        if not r.get("ok"):
            raise OSError(r.get("error"))
        return r
    except ConnectionError:
        info, got = updates.run(config.load())
        return {"latest": info["latest"], "current": info["current"], "mac_outdated": info["mac_outdated"],
                "app_downloaded": got}


def cmd_update(args):
    from . import __version__
    try:
        r = _check_updates_now()
    except (OSError, ValueError) as e:
        print(f"couldn't check for updates: {e}")
        return 1
    print(f"this computer: AgentLine {r['current']}   latest release: {r['latest'] or '?'}")
    if "--check" in args:
        print("an update is available: run  agentline update" if r["mac_outdated"] else "you're up to date")
        return 0
    if (config.REPO / ".git").exists():
        print("pulling the new code…")
        p = subprocess.run(["git", "-C", str(config.REPO), "pull", "--ff-only"], capture_output=True, text=True)
        print("  " + (p.stdout.strip().splitlines() or [""])[-1])
        if p.returncode != 0:
            print("✗ git pull failed (local changes?):", p.stderr.strip()[-300:])
            print(f"  fix it in {config.REPO}, then run  agentline update  again")
            return 1
    else:
        print(f"{config.REPO} isn't a git checkout: download the latest release into it, then run  agentline update")
    # finish with the *new* code
    return subprocess.call([sys.executable, str(BIN), "post-update", __version__])


def cmd_post_update(old):
    from . import __version__, appupdate, updates
    cfg = config.load()
    print(f"✓ code: {old} → {__version__}" if old != __version__ else f"✓ code: {__version__}")
    for t in cfg.get("installed_agents") or _registered_targets():
        try:
            _register(t)
            print(f"✓ {t}: phone tools and skill refreshed")
        except (OSError, RuntimeError, ValueError) as e:
            print(f"✗ {t}: {e}")
    if appupdate.local_build(cfg):
        print("· Android app: you build it yourself; rebuild it to update  (cd android && ./gradlew assembleRelease)")
    else:
        try:
            got = updates.fetch_app(updates.check(cfg))
            print(f"✓ phone app {got} downloaded" if got else "✓ phone app: already the latest")
        except (OSError, ValueError) as e:
            print(f"✗ phone app: {e}")
    _restart_daemon()
    print("✓ daemon restarted")
    print("\nThe app offers its update the next time the phone connects: tap Update on the Home screen.")
    print("Restart open agent sessions so they load the refreshed skill.")
    return 0


# ---------------- agent + doctor ----------------
def cmd_agent(args):
    sub = args[0] if args else "show"
    if sub == "set" and len(args) > 1:
        preset = args[1]
        if preset not in agents.PRESETS:
            print(f"presets: {', '.join(agents.PRESETS)}")
            return 2
        b = agents.resolve_bin(agents.PRESETS[preset]["bin"])
        config.update(agent={"preset": preset, "bin": b if b and Path(b).exists() else None})
        _restart_daemon()
    elif sub == "name" and len(args) > 1:
        config.update(agent={"name": " ".join(args[1:])})
        _restart_daemon()
    elif sub == "test":
        return _talk_test()
    cfg = config.load()
    a = agents.settings(cfg)
    print(f"answers your calls: {a['name']}  (preset {a['preset']})")
    print(f"command-line tool:  {a['bin'] or '(none)'}" + ("" if a["bin"] and Path(a["bin"]).exists() else "  ← not found"))
    if a["preset"] == "claude" and not a.get("talk_cmd"):
        print(f"talk / look-ups:    claude -p (models {a['talk_model']} / {a['research_model']})")
        print("jobs:               claude --bg")
    else:
        for step in ("talk", "research", "job"):
            cmd = a.get(f"{step}_cmd")
            print(f"{step + ':':19} {' '.join(cmd) if cmd else '(not set)'}")
    print("\nChange it:  agentline agent set claude|codex|gemini|custom   ·   agentline agent name <Name>")
    print(f"Fine-tune:  \"agent\" in {config.CONFIG_FILE}   ·   check it:  agentline agent test")
    return 0


def _talk_test():
    import asyncio
    cfg = config.load()
    a = agents.settings(cfg)
    print(f"asking {a['name']} for one test reply…", flush=True)
    ok, secs, detail = asyncio.run(agents.selftest(cfg))
    print(("✓ " if ok else "✗ ") + f"{secs:.1f} s: {detail}")
    if ok and secs > 12:
        print("  that's slow for a phone call: pick a faster talk_model in config.json")
    return 0 if ok else 1


def cmd_doctor(args):
    from . import tailnet, relay_client
    cfg = config.load()
    bad = 0

    def line(ok, text, fix=""):
        nonlocal bad
        bad += 0 if ok else 1
        print(("✓ " if ok else "✗ ") + text + (f"\n    → {fix}" if fix and not ok else ""))

    print("AgentLine doctor\n")
    from . import __version__, updates
    st_u = updates.state()
    behind = st_u.get("latest") and updates.vtuple(st_u["latest"]) > updates.vtuple(__version__)
    line(not behind, f"AgentLine {__version__}" + (f" (latest {st_u['latest']})" if st_u.get("latest") else ""),
         "agentline update")
    line(sys.version_info >= (3, 9), f"Python {sys.version.split()[0]}", "needs Python 3.9 or newer")
    print(f"· {system.NAME}, computer name '{cfg['name']}'")
    wb = Path(cfg["whisper_bin"])
    line(wb.exists(), f"whisper.cpp: {wb}", "brew install whisper-cpp" if system.IS_MAC else "agentline install")
    from . import audio
    audio.configure(cfg)
    vs = audio.voices()
    line(bool(vs), f"voice: {audio.engine()}, {audio.best_voice(cfg['voice']) or 'none found'}",
         "install espeak-ng, or set up a Piper voice (README → Voices)")
    wm = Path(cfg["whisper_model"])
    line(wm.exists(), f"speech model: {wm.name}", "agentline install (downloads it), or see README")
    try:
        st = proto.api("status")
        line(True, "daemon running")
    except ConnectionError:
        st = None
        line(False, "daemon running", "agentline install")
    devices = json.loads(config.DEVICES_FILE.read_text()) if config.DEVICES_FILE.exists() else {}
    line(bool(devices), f"phone paired ({len(devices)})", "install the app, then: agentline pair")
    if st:
        print(("✓ " if st["phone_connected"] else "· ") + "phone " + (
            f"connected via {st['via']}" if st["phone_connected"] else "not connected right now (fine if it's away)"))
    a = agents.settings(cfg)
    found = bool(a["bin"]) and Path(a["bin"]).exists()
    line(found, f"agent: {a['name']} ({a['preset']}) at {a['bin'] or '?'}", "agentline agent set <preset>")
    if a["preset"] != "claude":
        line(bool(a.get("talk_cmd")) and bool(a.get("job_cmd")), "agent command templates set",
             f"set talk_cmd / research_cmd / job_cmd under \"agent\" in {config.CONFIG_FILE}")
    registered = _registered_targets()
    line(bool(registered), "phone tools (MCP) registered in: " + (", ".join(registered) or "none"),
         "agentline install --agent <claude|codex|gemini|antigravity>")
    ts = tailnet.address(max_age=0)
    routes = ["Wi-Fi"] + (["Tailscale " + ts] if ts else []) + (
        [f"relay {cfg['relay']['host']}"] if relay_client.configured(cfg) else [])
    print("· reachable via: " + ", ".join(routes) + ("" if len(routes) > 1 else "  (same network only)"))
    if "--quick" not in args and found:
        print()
        bad += _talk_test()
    print("\n" + ("All good." if not bad else f"{bad} thing(s) to fix."))
    return 0 if not bad else 1


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    cmd = argv.pop(0) if argv else "help"
    arg = argv[0] if argv else ""
    if cmd == "hook":                       # hot path: keep it import-light
        from . import hooks
        return hooks.run(arg or "stop")
    if cmd == "mcp":
        from . import mcp_server
        return mcp_server.main(argv)
    if cmd == "daemon":
        from . import daemon
        return daemon.main()
    if cmd == "service-run":
        return service.run_supervised()
    if cmd == "job-run":
        return agents.job_run(argv)
    handlers = {
        "status": cmd_status, "info": cmd_status, "pair": cmd_pair, "devices": cmd_devices,
        "unpair": lambda: cmd_unpair(arg), "away": lambda: cmd_away(arg), "call": lambda: cmd_call(" ".join(argv)),
        "tasks": lambda: cmd_tasks(argv), "jobs": lambda: cmd_tasks(argv), "prs": lambda: cmd_prs(arg),
        "voice": lambda: cmd_voice(argv), "saved": lambda: cmd_saved(argv), "notes": lambda: cmd_saved(argv),
        "install": lambda: cmd_install(argv), "uninstall": cmd_uninstall, "relay": lambda: cmd_relay(argv),
        "network": lambda: cmd_network(argv), "iphone": lambda: cmd_iphone(argv), "agent": lambda: cmd_agent(argv), "doctor": lambda: cmd_doctor(argv),
        "update": lambda: cmd_update(argv), "post-update": lambda: cmd_post_update(arg or "?"),
        "version": cmd_version, "--version": cmd_version,
        "test": lambda: subprocess.call([sys.executable, str(config.REPO / "tests" / "e2e.py")]),
    }
    if cmd in handlers:
        return handlers[cmd]()
    print(__doc__)
    return 0 if cmd in ("help", "-h", "--help") else 2
