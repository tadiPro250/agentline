"""End-to-end tests: the real daemon + a simulated phone speaking the real protocol. No phone, no network.

    python3 tests/e2e.py          (or: agentline test)

Runs against a throwaway AGENTLINE_HOME on another port with stand-in `claude`, `codex`, `gemini`, `gh` and
`tailscale` commands, so it never touches your real line, your GitHub, or starts real agent sessions.
"""
import asyncio
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):        # Windows consoles default to a legacy code page
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
ROOT = Path(__file__).resolve().parent.parent
TMP = Path(tempfile.mkdtemp(prefix="agentline-e2e-"))
os.environ["AGENTLINE_HOME"] = str(TMP)
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from agentline import agents, audio, config, proto, tailnet  # noqa: E402
from fake_apns import FakeAPNs  # noqa: E402
from fake_phone import FakePhone  # noqa: E402

# This Mac's real Tailscale address, if it has one: the tailnet scenario then dials it for real.
REAL_TAILNET = tailnet._from_cli() or tailnet._from_interfaces()
TAILNET_IP = REAL_TAILNET or "100.101.102.103"

PORT = 7466
RELAY_PORT = 7471
RELAY_SECRET = "test-relay-secret-0123456789abcdef"
RELEASES_PORT = 7472
APNS_PORT = 7473
APNS = {}               # the stand-in for Apple's push service, and the push key the computer signs with
RELEASE = {}            # what the stand-in GitHub serves: path -> bytes
PROCS = []
BIN = ROOT / "bin" / "agentline"
MODELS = Path(os.environ.get("AGENTLINE_MODELS", Path.home() / ".agentline" / "models"))
RESULTS = {}
VOICE = "Rishi" if sys.platform == "darwin" else None      # the test caller's voice; elsewhere the default


def _test_voice():
    """A voice to pick in the settings test: Samantha on macOS, else the second installed one (not the default)."""
    audio.configure(config.load())
    names = [v["name"] for v in audio.voices()]
    if "Samantha" in names:
        return "Samantha"
    return names[1] if len(names) > 1 else (names[0] if names else "none")


TEST_VOICE = _test_voice()


def check(name, ok, detail=""):
    RESULTS[name] = bool(ok)
    print(("  PASS " if ok else "  FAIL ") + name + (f"   [{detail}]" if detail and not ok else ""), flush=True)


def voice(text):
    return audio.speak(text, voice=VOICE).tobytes()


TOOLS = {}


def tool(name, code):
    """A stand-in command-line tool written in Python: a shell launcher on macOS/Linux; on Windows a real .exe
    launcher (as pip makes for console scripts), so arguments with newlines arrive intact like with real CLIs."""
    (TMP / "bin" / f"tool_{name}.py").write_text(code)
    if os.name == "nt":
        from pip._vendor.distlib.scripts import ScriptMaker
        m = ScriptMaker(None, str(TMP / "bin"))
        m.executable = sys.executable
        m.variants = {""}
        m.make(f"{name} = tool_{name}:main")
        TOOLS[name] = str(TMP / "bin" / f"{name}.exe")
    else:
        launcher = TMP / "bin" / name
        launcher.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{TMP / "bin" / f"tool_{name}.py"}" "$@"\n')
        (TMP / "bin" / f"tool_{name}.py").write_text(code + "\nimport sys\nsys.exit(main())\n")
        os.chmod(launcher, 0o755)
        TOOLS[name] = str(launcher)
    return TOOLS[name]


def setup_env():
    (TMP / "bin").mkdir()
    os.environ["PYTHONPATH"] = str(TMP / "bin")   # the Windows .exe stand-ins import their tool_*.py from there
    tool("claude", f"""
import json, os, subprocess, sys
def main():
    a = sys.argv[1:]
    if a[:1] == ["agents"]:
        print("[]")
        return 0
    if a[:1] == ["-p"]:
        return subprocess.call([sys.executable, {str(ROOT / 'tests' / 'fake_brain.py')!r}, *a])
    with open({str(TMP / 'claude-calls.jsonl')!r}, "a") as f:
        f.write(json.dumps({{"cwd": os.getcwd(), "args": a}}) + "\\n")
    print("Started background session 1a2b3c4d")
    return 0
""")
    tool("gh", "def main():\n    print(open(" + repr(str(TMP / "gh.json")) + ").read())\n")
    (TMP / "gh.json").write_text(json.dumps([
        {"number": 815, "title": "test(sync): cover offline edits", "url": "https://github.com/acme/notes-app/pull/815",
         "repository": {"nameWithOwner": "acme/notes-app"}, "author": {"login": "alex"},
         "updatedAt": "2026-11-29T10:00:00Z", "isDraft": False},
        {"number": 816, "title": "fix(ui): keep the cursor after autosave",
         "url": "https://github.com/acme/notes-app/pull/816", "repository": {"nameWithOwner": "acme/notes-app"},
         "author": {"login": "sam"}, "updatedAt": "2026-11-29T11:00:00Z", "isDraft": False}]))
    tool("tailscale", f"""
import sys
def main():
    if sys.argv[1:2] == ["ip"]:
        print({TAILNET_IP!r})
""")
    for kind in ("codex", "gemini"):
        tool(kind, f"""
import subprocess, sys
def main():
    return subprocess.call([sys.executable, {str(ROOT / 'tests' / 'fake_agent.py')!r}, {kind!r}, *sys.argv[1:]])
""")
    for proj in ("garden-bot", "notesApp", "trip-planner"):   # stand-in projects
        (TMP / "projects" / proj / ".git").mkdir(parents=True)
    (TMP / "projects" / "notesApp" / ".git" / "config").write_text(
        '[remote "origin"]\n\turl = https://github.com/acme/notes-app.git\n')
    cfg = config.load()
    cfg["agent"] = dict(cfg["agent"], preset="claude", bin=TOOLS["claude"])
    cfg.update(port=PORT, name="Test Mac", reply_start_timeout=4,
               whisper_model=str(MODELS / "ggml-small.en.bin"), whisper_fallback_model=str(MODELS / "ggml-base.en.bin"),
               project_roots=[str(TMP / "projects")], workspace=str(TMP / "workspace"))
    cfg["prs"] = dict(cfg["prs"], enabled=True, batch_min=10, batch_times=[], poll_minutes=60)
    cfg["relay"] = {"host": "127.0.0.1", "port": RELAY_PORT, "secret": RELAY_SECRET}
    cfg["updates"] = {"check": False, "repo": "x/y", "api": f"http://127.0.0.1:{RELEASES_PORT}/releases/latest"}
    cfg["app_build_dir"] = str(TMP / "no-local-build")
    from agentline import ecc
    cert, key = ecc.self_signed("127.0.0.1")
    (TMP / "apns-cert.pem").write_text(cert)
    (TMP / "apns-key.pem").write_text(key)
    APNS["push_key"] = ecc.self_signed("push")[1]
    (TMP / "AuthKey_TESTKEY123.p8").write_text(APNS["push_key"])
    cfg["iphone_push"] = {"key_id": "TESTKEY123", "team_id": "TEAM123456",
                          "key_file": str(TMP / "AuthKey_TESTKEY123.p8")}
    config.save(cfg)
    env = dict(os.environ, PATH=f"{TMP / 'bin'}{os.pathsep}{os.environ['PATH']}",
               PYTHONPATH=str(TMP / "bin"),      # the Windows .exe stand-ins import their tool_*.py from there
               AGENTLINE_APNS_HOST=f"127.0.0.1:{APNS_PORT}", AGENTLINE_APNS_CA=str(TMP / "apns-cert.pem"))
    relay = subprocess.Popen([sys.executable, str(ROOT / "relay" / "relay.py"), "--port", str(RELAY_PORT),
                              "--host", "127.0.0.1"], env=dict(env, RELAY_SECRET=RELAY_SECRET),
                             stdout=open(TMP / "relay.log", "w"), stderr=subprocess.STDOUT)
    PROCS.append(relay)
    daemon = subprocess.Popen([sys.executable, str(BIN), "daemon"], env=env, stdout=open(TMP / "daemon.log", "w"),
                              stderr=subprocess.STDOUT)
    for _ in range(300):
        if proto.api_ready():
            break
        time.sleep(0.1)
    return daemon, env


def transcribe(pcm):
    import array
    a = array.array("h")
    a.frombytes(bytes(pcm))
    w = audio.Whisper(config.load())
    return w.transcribe(a)


async def scenario_pairing():
    print("\n[1] Pairing and authentication")
    code = proto.api("pair")["code"]
    bad = FakePhone("127.0.0.1", PORT)
    check("wrong code is refused", (await bad.pair(code, wrong=True)).get("t") == "denied")
    ph = FakePhone("127.0.0.1", PORT)
    r = await ph.pair(code)
    check("right code pairs and returns a token", r.get("t") == "paired" and len(r.get("token", "")) > 30)
    check("pairing tells the app the agent's name", r.get("agent") == "Claude", str(r.get("agent")))
    check("pairing hands the phone the Mac's Tailscale route",
          r.get("tailnet") == {"host": TAILNET_IP, "port": PORT}, str(r.get("tailnet")))
    check("code is single-use", (await FakePhone("127.0.0.1", PORT).pair(code)).get("t") == "denied")
    impostor = FakePhone("127.0.0.1", PORT)
    impostor.id = ph.id
    await impostor.connect(token="not-the-token")
    await asyncio.wait_for(impostor.welcome.wait(), 5)
    check("bad token is denied", any(e.startswith("denied") for e in impostor.events))
    impostor.close()
    devices = json.loads(config.DEVICES_FILE.read_text())
    check("only a hash of the token is stored", ph.token not in json.dumps(devices))
    return ph


async def scenario_outgoing(ph):
    print("\n[2] Your agent calls you (MCP server → daemon → phone)")
    ph.voice_lines = [voice("I am using my laptop, and yes, use the blue connector."), b""]
    await ph.connect()
    await asyncio.wait_for(ph.welcome.wait(), 5)
    st = proto.api("status")
    check("daemon sees the phone", st["phone_connected"] and st["device"] == "Fake Phone")
    proto.api("away", on=True)
    mcp = subprocess.Popen([sys.executable, str(BIN), "mcp", "--as", "Codex"], cwd=TMP / "projects" / "garden-bot", stdin=subprocess.PIPE,
                           stdout=subprocess.PIPE, text=True, env=dict(os.environ))

    def rpc(i, method, params):
        mcp.stdin.write(json.dumps({"jsonrpc": "2.0", "id": i, "method": method, "params": params}) + "\n")
        mcp.stdin.flush()
        while True:
            m = json.loads(mcp.stdout.readline())
            if m.get("id") == i:
                return m["result"]

    def tool(i, name, **a):
        return rpc(i, "tools/call", {"name": name, "arguments": a})["content"][0]["text"]

    await asyncio.to_thread(rpc, 1, "initialize", {"protocolVersion": "2025-06-18", "capabilities": {}})
    t = time.time()
    r1 = await asyncio.to_thread(tool, 2, "call_user", message="Which connector should I use, red or blue?")
    print(f"    call_user ({time.time() - t:.1f}s): {r1[:110]}")
    check("reply transcribed: 'laptop' + 'blue'", "laptop" in r1.lower() and "blue" in r1.lower(), r1)
    r2 = await asyncio.to_thread(tool, 3, "phone_say", message="Anything else?")
    check("silence returns 'didn't say anything'", "didn't say anything" in r2, r2)
    r3 = await asyncio.to_thread(tool, 4, "phone_hang_up", goodbye="Great, talk soon.")
    await asyncio.wait_for(ph.ended.wait(), 10)
    check("hang up reaches the phone", r3 == "Hung up." and ph.ended.is_set())
    r4 = tool(9, "save_result", title="Garden bot parts list", body="- soil moisture sensor\n- 12 V pump")
    notes = json.loads(config.NOTES_FILE.read_text())
    check("save_result keeps a note for the phone", "Saved" in r4 and notes[-1]["title"] == "Garden bot parts list"
          and Path(notes[-1]["file"]).read_text().startswith("# Garden bot parts list"), r4)
    agent_lines = [c for w, c in ph.captions if w == "agent"]
    check("the phone rings as the agent that called", ph.rings and ph.rings[-1].get("caller") == "Codex",
          str(ph.rings[-1:]))
    check("call introduces itself as the agent using the tools", agent_lines and "codex" in agent_lines[0].lower(),
          str(agent_lines[:1]))
    check("phone got live captions", any("connector" in c for c in agent_lines) and ("you", r1.split('"')[1]) in ph.captions)
    heard = await asyncio.to_thread(transcribe, ph.heard)
    print("    phone heard:", heard[:160])
    check("phone heard the intro, question and goodbye",
          "garden" in heard.lower() and "connector" in heard.lower() and "talk soon" in heard.lower(), heard)
    mcp.stdin.close()
    mcp.wait(10)
    calls = json.loads(config.CALLS_FILE.read_text())
    check("call is logged with its transcript", calls[-1]["answered"] and len(calls[-1]["transcript"]) >= 4)


async def scenario_decline(ph):
    print("\n[3] You decline")
    from agentline.line import PhoneError, one_shot
    ph.decline = True
    try:
        await asyncio.to_thread(one_shot, "Are you there?", True, "test")
        check("declined call raises", False)
    except PhoneError as e:
        check("declined call is reported as declined", "declined" in str(e).lower(), str(e))
    ph.decline = False


def _brain_runs():
    f = TMP / "claude-p.jsonl"
    return [json.loads(l) for l in f.read_text().splitlines()] if f.exists() else []


def _bg_runs():
    return [json.loads(l) for l in (TMP / "claude-calls.jsonl").read_text().splitlines()]


async def _call(ph, lines, timeout=120):
    ph.captions = []
    ph.voice_lines = [voice(l) for l in lines]
    ph.ended.clear()
    await ph.dial()
    await asyncio.wait_for(ph.ended.wait(), timeout)
    said = [c for w, c in ph.captions if w == "agent"]
    print("    agent said:", " | ".join(said))
    return said


async def scenario_inbound(ph):
    print("\n[4] You call your agent (Claude Code preset): a look-up, a project job, a general job")
    ph.states.clear()
    said = await _call(ph, ["What's the weather in Testville tomorrow? Keep it for me.",
                            "In the garden bot project, add a wiring section to the README.",
                            "Also tidy up my downloads folder.",
                            "That's all, thanks."], timeout=150)
    check("greeted like a person", said and "claude" in said[0].lower() and "?" in said[0], said[:1])
    check("looked it up and spoke the answer", any("sunny" in s.lower() for s in said))
    runs = _brain_runs()
    turn = [r for r in runs if "--allowedTools" not in r["args"]]
    look = [r for r in runs if "--allowedTools" in r["args"]]
    check("conversation turns run with no tools, structured output, and the hook guard",
          turn and all("--json-schema" in r["args"] and r["args"][r["args"].index("--tools") + 1] == ""
                       and r["env"] == "1" for r in turn), str(turn[:1])[:300])
    check("look-up step may search the web but not edit", look and "WebSearch" in look[0]["args"][
        look[0]["args"].index("--allowedTools") + 1] and "Edit" not in look[0]["args"][
        look[0]["args"].index("--allowedTools") + 1])
    notes = json.loads(config.NOTES_FILE.read_text())
    check("findings saved because the caller asked", notes[-1]["title"] == "Testville weather tomorrow"
          and "24" in notes[-1]["body"])
    check("phone's state carries saved results",
          any(any(n["title"] == "Testville weather tomorrow" for n in st.get("notes", [])) for st in ph.states))
    bg = _bg_runs()
    proj = [c for c in bg if c["cwd"].endswith("garden-bot")]
    gen = [c for c in bg if c["cwd"].endswith("workspace")]
    check("project job runs in that project, in a worktree",
          proj and "--bg" in proj[-1]["args"] and "-w" in proj[-1]["args"], str(bg[-2:])[:300])
    check("job prompt carries the full request and the call-back instruction",
          proj and "wiring" in proj[-1]["args"][-1].lower() and "call_user" in proj[-1]["args"][-1])
    check("general job runs in the workspace with the home folder in reach",
          gen and "--add-dir" in gen[-1]["args"] and "save_result" in gen[-1]["args"][-1], str(bg[-1:])[:300])
    t = json.loads(config.TASKS_FILE.read_text())
    check("jobs recorded with titles", t[-1]["title"] == "☎ Tidy Downloads" and t[-2]["project"] == "garden-bot")
    check("said goodbye after 'that's all'", "bye" in said[-1].lower())


async def scenario_inbound_prs(ph):
    print("\n[5] You call and ask for a PR review batch (optional feature, on in this test)")
    said = await _call(ph, ["Review my pull requests.", "No, that's it."])
    check("confirmed the batch on the call", any("reviewing 2 pull requests" in s for s in said))
    calls = _bg_runs()
    prompt = calls[-1]["args"][-1]
    check("review session started in the local clone", calls[-1]["cwd"].endswith("notesApp"))
    check("review prompt lists both PRs and forbids posting before approval",
          "#815" in prompt and "#816" in prompt and "do NOT post" in prompt)
    state = json.loads(config.PRS_FILE.read_text())
    check("queue emptied and PRs marked reviewed", not state["queue"] and len(state["reviewed"]) == 2)


async def scenario_fallback(ph):
    print("\n[6] If the agent can't think on the call, the simple flow still takes the job")
    n = len(_bg_runs())
    said = await _call(ph, ["Fail please. In the trip planner project, fix the typo in the README.",
                            "Yes, go ahead.", "That's all."])
    check("apologised and read the job back", any("should i start" in s.lower() and "trip planner" in s.lower()
                                                   for s in said))
    bg = _bg_runs()
    check("job started after a yes", len(bg) == n + 1 and bg[-1]["cwd"].endswith("trip-planner"))


def scenario_hook_detection():
    print("\n[0] Away-mode hook: what counts as a question")
    from agentline import hooks
    check("a 'needs input:' line rings with its question",
          hooks.question("Done the setup.\n\nneeds input: Which branch should I use?") == "Which branch should I use?")
    check("bold marker works too", hooks.question("**Needs input:** red or blue?") == "red or blue?")
    check("the phrase inside a sentence or code does not ring",
          hooks.question("When a session ends with `needs input:` or is stuck, it rings you.") is None
          and hooks.question("jobs that get stuck (needs input: lines) call you") is None)


async def scenario_settings(ph):
    print("\n[7] Settings from the app")
    ph.states.clear()
    await ph.send({"t": "set_voice", "voice": TEST_VOICE})
    await ph.send({"t": "set_prs", "on": False})
    note = json.loads(config.NOTES_FILE.read_text())[-1]
    await ph.send({"t": "delete_note", "id": note["id"]})
    await asyncio.sleep(1.5)
    saved = json.loads(config.CONFIG_FILE.read_text())
    check("voice and PR choices saved to config", saved.get("voice") == TEST_VOICE
          and saved["prs"]["enabled"] is False and saved["prs"].get("batch_min") == 10)
    st = ph.states[-1] if ph.states else {}
    check("state reports the chosen voice and the options", st.get("voice", {}).get("current") == TEST_VOICE
          and any(v["name"] == TEST_VOICE for v in st.get("voice", {}).get("options", [])))
    check("deleted note is gone (and its file)", all(n["id"] != note["id"] for n in st.get("notes", []))
          and not Path(note["file"]).exists())
    await ph.send({"t": "set_voice", "voice": None})
    await asyncio.sleep(0.5)

    ph.samples.clear()
    ph.sample_msgs.clear()
    await ph.send({"t": "voice_sample", "voice": TEST_VOICE})
    for _ in range(100):
        if ph.samples:
            break
        await asyncio.sleep(0.1)
    pcm = ph.samples[0] if ph.samples else b""
    check("voice preview: the app gets a playable sample in that voice",
          ph.sample_msgs and ph.sample_msgs[0]["voice"] == TEST_VOICE and ph.sample_msgs[0]["ok"]
          and 3 < len(pcm) / 32000 < 20 and "flights" in transcribe(pcm).lower(),
          f"{ph.sample_msgs} {len(pcm)} bytes")
    t0 = time.time()
    await ph.send({"t": "voice_sample", "voice": TEST_VOICE})
    for _ in range(100):
        if len(ph.samples) > 1:
            break
        await asyncio.sleep(0.05)
    check("voice preview: replaying a sample is instant (cached)", len(ph.samples) > 1 and time.time() - t0 < 1.0
          and ph.samples[1] == pcm)


async def scenario_relay(ph):
    print("\n[8] From another network: through your relay")
    from agentline.line import one_shot
    # a Mac without the secret can't take over the line
    r, w = await asyncio.open_connection("127.0.0.1", RELAY_PORT)
    w.write(b"CLR1 MAC " + b"a" * 32 + b"\n")
    await w.drain()
    await r.readline()
    w.write(b"AUTH " + b"0" * 64 + b"\n")
    await w.drain()
    check("relay refuses a Mac with the wrong secret", (await r.readline()) != b"OK\n")
    w.close()
    for _ in range(60):
        if proto.api("status").get("relay") == "up":
            break
        await asyncio.sleep(0.5)
    check("daemon holds a control link to the relay", proto.api("status").get("relay") == "up")
    info = ph.welcome_msg.get("relay") or {}
    check("phone learned the relay route at connect", info.get("host") == "127.0.0.1" and len(info.get("line", "")) == 32)
    lost = FakePhone("127.0.0.1", PORT, relay=("127.0.0.1", RELAY_PORT, "f" * 32))
    try:
        await lost.connect(token="x")
        refused = False
    except (ConnectionError, OSError):
        refused = True
    check("relay refuses an unknown line", refused)

    ph.close()                                       # leave the "Wi-Fi"…
    away = FakePhone("127.0.0.1", PORT, relay=("127.0.0.1", RELAY_PORT, info["line"]))
    away.id, away.token, away.fp = ph.id, ph.token, ph.fp   # …same paired phone, now on "mobile data"
    away.voice_lines = [voice("Yes, I can hear you fine from outside.")]
    await away.connect()
    await asyncio.wait_for(away.welcome.wait(), 10)
    st = proto.api("status")
    check("same pinned certificate and token work through the relay", st["phone_connected"] and st["via"] == "relay")
    reply = await asyncio.to_thread(one_shot, "Can you hear me through the relay?", True, "relay test")
    print("    reply via relay:", repr(reply))
    check("a whole call works through the relay", reply and "outside" in reply.lower(), str(reply))
    away.close()


async def scenario_tailnet(ph):
    print("\n[9] From another network: over Tailscale (no server)")
    from agentline.line import one_shot
    check("Tailscale peers are told apart from Wi-Fi",
          tailnet.is_tailnet_peer("100.66.1.2") and not tailnet.is_tailnet_peer("192.168.1.5")
          and not tailnet.is_tailnet_peer("127.0.0.1"))
    if not REAL_TAILNET:
        print("    (Tailscale isn't up on this Mac: skipping the real tailnet call)")
        return
    t = FakePhone(REAL_TAILNET, PORT)
    t.id, t.token, t.fp = ph.id, ph.token, ph.fp
    t.voice_lines = [voice("Yes, loud and clear over Tailscale.")]
    await t.connect()
    await asyncio.wait_for(t.welcome.wait(), 10)
    check("welcome keeps the Tailscale route fresh", t.welcome_msg.get("tailnet", {}).get("host") == REAL_TAILNET)
    st = proto.api("status")
    check("same pinned certificate and token work over Tailscale", st["phone_connected"] and st["via"] == "tailnet",
          str(st.get("via")))
    reply = await asyncio.to_thread(one_shot, "Can you hear me over Tailscale?", True, "tailnet test")
    print("    reply via Tailscale:", repr(reply))
    check("a whole call works over Tailscale", reply and "tailscale" in reply.lower(), str(reply))
    t.close()


def _runs(kind):
    f = TMP / f"{kind}-runs.jsonl"
    return [json.loads(l) for l in f.read_text().splitlines()] if f.exists() else []


async def scenario_other_agents(ph):
    print("\n[10] Other agents: Codex and Gemini presets, a custom command, headless jobs")
    from agentline import brain, tasks
    base = config.load()
    for kind in ("codex", "gemini"):
        cfg = dict(base, agent={"preset": kind, "bin": TOOLS[kind]})
        check(f"{kind}: preset is usable and named", agents.available(cfg) and agents.name(cfg) == kind.title())
        a = brain.Assistant(cfg)
        a.heard("Hi there, can you hear me?")
        r = await a.turn()
        check(f"{kind}: a conversation turn comes back as a reply", "line works" in r["say"] and r["action"] == "none",
              str(r))
        found = await a.research("Weather tomorrow")
        check(f"{kind}: a look-up comes back with findings", "sunny" in found["say"].lower(), str(found))
        runs = _runs(kind)
        check(f"{kind}: prompt on stdin, guard env set, calls are read-only",
              runs and all(r["env"] == "1" for r in runs) and "Caller: Hi there" in runs[0]["prompt"]
              and (kind != "codex" or all("read-only" in r["args"] for r in runs)), str(runs[:1])[:300])
    cfg = dict(base, agent={"preset": "custom", "name": "Robo", "bin": sys.executable,
                            "talk_cmd": ["{bin}", "-c", "import sys; sys.stdin.read(); "
                                         "print('thinking... {\"say\": \"custom works\", \"action\": \"none\"}')"]})
    r = await agents.run_structured(cfg, "talk", "sys", "prompt", {"type": "object"})
    check("custom: any command that prints JSON works", r["say"] == "custom works" and agents.name(cfg) == "Robo")
    ok, secs, detail = await agents.selftest(dict(base, agent={"preset": "codex", "bin": TOOLS["codex"]}))
    check("agent self-test (doctor) passes against a working agent", ok, detail)

    # a headless job: launched, tracked across processes, finished; the daemon saves its result to the phone
    cfg = dict(base, agent={"preset": "codex", "bin": TOOLS["codex"]})
    ph.toasts = []
    job = await asyncio.to_thread(tasks.launch, cfg, "add a wiring section to the README", "garden-bot",
                                  str(TMP / "projects" / "garden-bot"), None, "task", "☎ Wiring section")
    check("codex: job starts detached with a pid", job["state"] == "running" and job["pid"], str(job))
    run = None
    for _ in range(30):
        run = next((r for r in _runs("codex") if r["job"] == job["id"]), None)
        if run:
            break
        await asyncio.sleep(0.2)
    check("codex: job runs in the project with write access and gets the call-back prompt",
          run and run["args"][run["args"].index("-C") + 1].endswith("garden-bot") and "workspace-write" in run["args"]
          and "call_user" in run["prompt"], str(run)[:300])
    note = None
    for _ in range(60):
        notes = json.loads(config.NOTES_FILE.read_text())
        note = next((n for n in notes if n["title"] == "Finished: Wiring section"), None)
        if note:
            break
        await asyncio.sleep(0.5)
    check("finished job: daemon saves its final message to the phone", note and "wiring" in note["body"].lower(),
          str(note))
    t = [x for x in json.loads(config.TASKS_FILE.read_text()) if x["id"] == job["id"]][0]
    check("finished job: marked done", t["state"] == "done", t["state"])


def serve_releases():
    """A stand-in for GitHub's releases API and download URLs."""
    import http.server
    import threading

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            body = RELEASE.get(self.path)
            self.send_response(200 if body is not None else 404)
            self.end_headers()
            self.wfile.write(body or b"")

        def log_message(self, *a):
            pass
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", RELEASES_PORT), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()


def publish(version, code, apk, sha=None):
    import hashlib
    base = f"http://127.0.0.1:{RELEASES_PORT}"
    RELEASE["/releases/latest"] = json.dumps({"tag_name": f"v{version}", "html_url": base, "assets": [
        {"name": "agentline.apk", "browser_download_url": f"{base}/{version}/agentline.apk"},
        {"name": "agentline.json", "browser_download_url": f"{base}/{version}/agentline.json"}]}).encode()
    RELEASE[f"/{version}/agentline.apk"] = apk
    RELEASE[f"/{version}/agentline.json"] = json.dumps({"versionCode": code, "versionName": version, "size": len(apk),
                                                        "sha256": sha or hashlib.sha256(apk).hexdigest()}).encode()


async def scenario_updates(ph):
    print("\n[12] Updates: a new release reaches the computer and, over the line, the phone app")
    import hashlib
    from agentline import __version__, updates
    serve_releases()
    p = FakePhone("127.0.0.1", PORT)
    p.id, p.token, p.fp = ph.id, ph.token, ph.fp
    await p.connect()
    await asyncio.wait_for(p.welcome.wait(), 10)
    check("no app update offered before a release", not p.welcome_msg.get("app"), str(p.welcome_msg.get("app")))

    apk = b"PK-fake-apk-" + os.urandom(200_000)
    publish("9.9.0", 99, apk)
    p.welcome.clear()
    r = proto.api("check_updates")
    check("the Mac finds the new release and knows its own code is behind",
          r.get("ok") and r["latest"] == "9.9.0" and r["current"] == __version__ and r["mac_outdated"], str(r))
    check("it downloads the release's phone app and verifies it", r.get("app_downloaded") == "9.9.0"
          and updates.APK.read_bytes() == apk)
    await asyncio.wait_for(p.welcome.wait(), 10)
    check("the phone is offered the new app right away", (p.welcome_msg.get("app") or {}).get("version") == 99
          and p.welcome_msg["app"]["sha256"] == hashlib.sha256(apk).hexdigest(), str(p.welcome_msg.get("app")))
    await asyncio.sleep(0.3)
    check("the phone is told to update the Mac, once", sum("agentline update" in t for t in p.toasts) == 1, str(p.toasts))
    await p.send({"t": "get_apk"})
    await asyncio.wait_for(p.apk_done.wait(), 20)
    check("the app downloads the update over the line, byte for byte", p.apk == apk and p.apk_info["version"] == 99)

    r = proto.api("check_updates")
    await asyncio.sleep(0.3)
    check("checking again downloads nothing and doesn't nag", r.get("app_downloaded") is None
          and sum("agentline update" in t for t in p.toasts) == 1, str(r))
    publish("9.9.1", 100, b"tampered" * 1000, sha="0" * 64)
    r = proto.api("check_updates")
    check("a download that fails its checksum is refused and the good app stays",
          not r.get("ok") and "checksum" in r.get("error", "") and updates.APK.read_bytes() == apk, str(r))
    p.close()


async def scenario_iphone_push(ph):
    print("\n[13] iPhone with the app closed: the computer rings it through an Apple VoIP push")
    import base64
    from agentline import ecc
    from agentline.line import PhoneError, one_shot
    ph.close()
    iphone = FakePhone("127.0.0.1", PORT)
    iphone.platform = "ios"
    iphone.push = {"token": "ab" * 32, "topic": "io.example.agentline.voip", "env": "sandbox"}
    check("an iPhone pairs", (await iphone.pair(proto.api("pair")["code"])).get("t") == "paired")
    await iphone.connect()
    await asyncio.wait_for(iphone.welcome.wait(), 5)
    dev = json.loads(config.DEVICES_FILE.read_text())[iphone.id]
    check("the computer keeps the iPhone's platform and push token",
          dev.get("platform") == "ios" and dev.get("push") == iphone.push, str(dev.get("push")))
    check("an iPhone isn't offered the Android app, and learns the computer's OS",
          iphone.welcome_msg.get("app") is None and bool(iphone.welcome_msg.get("os")))

    async def offline():
        iphone.close()
        for _ in range(100):
            if not proto.api("status")["phone_connected"]:
                return
            await asyncio.sleep(0.1)
    await offline()                                  # iOS suspends the app: the line drops

    call = asyncio.create_task(asyncio.to_thread(one_shot, "Did the push wake you up?", True, "push test"))
    req = await asyncio.wait_for(APNS["server"].requests.get(), 15)
    h, body = req["headers"], req["body"]
    check("it's a VoIP push to the app's topic, sent right away",
          h.get("apns-push-type") == "voip" and h.get("apns-topic") == iphone.push["topic"]
          and h.get("apns-priority") == "10" and req["token"] == iphone.push["token"], str(h))
    check("the push carries the call and who's calling", body.get("caller") == "Claude" and bool(body.get("call")))
    jwt = h.get("authorization", " ").split()[-1].split(".")
    unb64 = lambda x: base64.urlsafe_b64decode(x + "=" * (-len(x) % 4))      # noqa: E731
    sig = unb64(jwt[2]) if len(jwt) == 3 else b""
    pub = ecc.mul(ecc.private_key_from_pem(APNS["push_key"]))
    check("signed with your key (ES256 token for your Key ID and Team ID)",
          len(sig) == 64 and ecc.verify(pub, f"{jwt[0]}.{jwt[1]}".encode(),
                                        (int.from_bytes(sig[:32], "big"), int.from_bytes(sig[32:], "big")))
          and json.loads(unb64(jwt[0])).get("kid") == "TESTKEY123" and json.loads(unb64(jwt[1])).get("iss") == "TEAM123456")
    woken = FakePhone("127.0.0.1", PORT, voice_lines=[voice("Yes, the push woke me up.")])
    woken.id, woken.token, woken.fp, woken.platform, woken.push = (iphone.id, iphone.token, iphone.fp, "ios",
                                                                   iphone.push)
    await woken.connect()                            # iOS woke the app: it connects back while CallKit rings
    reply = await call
    check("the woken iPhone gets that same call and the conversation works",
          bool(woken.rings) and woken.rings[0]["call"] == body.get("call") and "woke" in (reply or "").lower(),
          str(reply))
    iphone = woken
    await offline()

    APNS["server"].reasons[iphone.push["token"]] = "BadDeviceToken"      # e.g. the app was deleted
    try:
        await asyncio.to_thread(one_shot, "Are you there?", True, "dead token")
        check("an unreachable iPhone fails the call", False)
    except PhoneError as e:
        check("an unreachable iPhone fails the call cleanly", "iPhone" in str(e), str(e))
    check("a push token Apple rejects is forgotten",
          not json.loads(config.DEVICES_FILE.read_text())[iphone.id].get("push"))


def scenario_install_targets():
    print("\n[11] Install: phone tools + skill for Codex, Gemini CLI and Antigravity (throwaway home folder)")
    home = TMP / "home"
    (home / ".gemini" / "antigravity").mkdir(parents=True)
    (home / ".codex").mkdir(parents=True)
    (home / ".codex" / "config.toml").write_text('model = "gpt-5"\n\n[mcp_servers.phone]\ncommand = "old"\n\n'
                                                 '[mcp_servers.other]\ncommand = "keep-me"\n')
    env = dict(os.environ, HOME=str(home), USERPROFILE=str(home))
    env.pop("CODEX_HOME", None)
    code = ("import sys; from agentline import cli\n"
            "for t in ('codex', 'gemini', 'antigravity'): print(cli._register(t, remove=sys.argv[1] == 'rm'))")
    r = subprocess.run([sys.executable, "-c", code, "add"], cwd=ROOT, env=env, capture_output=True, text=True)
    toml = (home / ".codex" / "config.toml").read_text()
    check("codex: MCP server in config.toml with a long tool timeout, other settings kept",
          toml.count("[mcp_servers.phone]") == 1 and "tool_timeout_sec = 600" in toml and "keep-me" in toml
          and 'model = "gpt-5"' in toml and '"--as", "Codex"' in toml and '"old"' not in toml, toml + r.stderr)
    gem = json.loads((home / ".gemini" / "settings.json").read_text())
    check("gemini: MCP server in ~/.gemini/settings.json", gem["mcpServers"]["phone"]["args"][-1] == "Gemini")
    ag = json.loads((home / ".gemini" / "antigravity" / "mcp_config.json").read_text())
    check("antigravity: MCP server in its mcp_config.json", "phone" in ag["mcpServers"])
    check("skill installed where each agent looks",
          (home / ".agents" / "skills" / "agentline" / "SKILL.md").exists()
          and (home / ".gemini" / "skills" / "agentline" / "SKILL.md").exists())
    subprocess.run([sys.executable, "-c", code, "rm"], cwd=ROOT, env=env, capture_output=True, text=True)
    toml = (home / ".codex" / "config.toml").read_text()
    check("uninstall removes only what install added", "mcp_servers.phone" not in toml and "keep-me" in toml
          and "phone" not in json.loads((home / ".gemini" / "settings.json").read_text())["mcpServers"]
          and not (home / ".agents" / "skills" / "agentline").exists())


async def main():
    daemon, env = setup_env()
    APNS["server"] = FakeAPNs(TMP / "apns-cert.pem", TMP / "apns-key.pem")
    await APNS["server"].start(APNS_PORT)
    ph = None
    try:
        scenario_hook_detection()
        scenario_install_targets()
        ph = await scenario_pairing()
        for sc in (scenario_outgoing, scenario_decline, scenario_inbound, scenario_inbound_prs, scenario_fallback,
                   scenario_settings, scenario_relay, scenario_tailnet, scenario_other_agents,
                   scenario_updates, scenario_iphone_push):
            try:
                await sc(ph)
            except Exception as e:
                import traceback
                traceback.print_exc()
                check(f"{sc.__name__} crashed: {e!r}", False)
    finally:
        if ph:
            ph.close()
        daemon.terminate()
        daemon.wait(10)
        for p in PROCS:
            p.terminate()
    failed = [k for k, v in RESULTS.items() if not v]
    print(f"\n{len(RESULTS) - len(failed)}/{len(RESULTS)} checks passed" + (f"; FAILED: {failed}" if failed else ""))
    if failed:
        print("daemon log:", TMP / "daemon.log")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
