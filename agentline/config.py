"""Paths and settings. Everything lives in ~/.agentline (override with AGENTLINE_HOME)."""
import json
import os
import shutil
from pathlib import Path

HOME = Path(os.environ.get("AGENTLINE_HOME", Path.home() / ".agentline"))
REPO = Path(__file__).resolve().parent.parent
CONFIG_FILE = HOME / "config.json"
AWAY_FLAG = HOME / "away"               # exists => your agent may ring you without being told to
DEVICES_FILE = HOME / "devices.json"    # paired phones (token hashes only)
TASKS_FILE = HOME / "tasks.json"        # tasks you phoned in
PRS_FILE = HOME / "prs.json"            # PR review queue
CALLS_FILE = HOME / "calls.json"        # recent call log (shown in the app)
NOTES_FILE = HOME / "notes.json"        # results your agent saved for you (shown in the app)
REVIEWS_DIR = HOME / "reviews"          # PR review drafts
LOG_DIR = HOME / "logs"

_H = Path.home()


def find_whisper(name):
    """whisper.cpp's program `name`: on PATH, downloaded by `agentline install` (Windows, Linux), or Homebrew's."""
    found = shutil.which(name)
    if found:
        return found
    exe = name + (".exe" if os.name == "nt" else "")
    local = HOME / "whisper"
    if local.is_dir():
        for p in sorted(local.rglob(exe)):
            return str(p)
    for d in ("/opt/homebrew/bin", "/usr/local/bin"):
        if Path(d, exe).exists():
            return str(Path(d, exe))
    return str(local / exe)


DEFAULTS = {
    "port": 7465,                       # TCP+TLS; the phone app connects here
    "name": None,                       # how this computer shows up in the app; default: its name
    "tts": "auto",                      # say (macOS) | sapi (Windows) | espeak (Linux) | piper (any); see audio.py
    "piper": {"bin": None, "model": None},  # Piper neural voice: path to a .onnx voice; used when set
    "voice": None,                      # voice name; None = most natural installed (macOS: Siri > Premium > Enhanced)
    "speech_rate": None,                # words per minute; None = the voice's own natural pace
    "turn_tone": True,                  # soft chime when it's your turn to talk
    "whisper_model": str(HOME / "models" / "ggml-small.en.bin"),
    "whisper_fallback_model": str(HOME / "models" / "ggml-base.en.bin"),
    "whisper_bin": find_whisper("whisper-cli"),
    "whisper_server_bin": find_whisper("whisper-server"),
    "vocabulary": "computer, Mac, Windows, Linux, GitHub, pull request, repo, branch, commit, push, deploy, email, calendar.",
    "ring_timeout": 45,                 # seconds to ring before giving up
    "reply_start_timeout": 15,          # seconds to wait for you to start talking
    "reply_max": 120,                   # hard cap on one reply
    "reply_end_silence": 1.6,           # this much quiet after you speak = done (or tap "Done")
    "hold_timeout": 180,                # line open but the agent silent this long => polite hang-up
    "agent": {                          # the AI agent that answers (see agentline/agents.py and the README)
        "preset": "claude",             # claude | codex | gemini | custom
        "name": None,                   # what it's called on the phone; None = the preset's ("Claude", "Codex"...)
        "bin": None,                    # its command-line tool; None = found on PATH
        "talk_model": None,             # None = the preset's default (a fast model for conversation)
        "research_model": None,
        "talk_cmd": None,               # custom command templates; None = the preset's
        "research_cmd": None,
        "job_cmd": None,
        "job_permission": None,         # Claude Code only: permission mode for jobs (preset: auto)
    },
    "assistant": {                      # the conversation when you call
        "enabled": True,                # False = a simple built-in flow (say a job, confirm, it starts)
        "turn_timeout": 45,
        "research_timeout": 150,
    },
    "workspace": str(HOME / "workspace"),   # where general (non-project) jobs run
    "project_roots": [str(_H / p) for p in ("projects", "Projects", "code", "Code", "src", "dev", "Developer",
                                            "repos", "git")] + [str(_H)],
    "projects": {},                     # extra {"name": "/path"}; git repos under project_roots are found automatically
    "updates": {                        # new releases: see updates.py
        "check": True,                  # ask GitHub twice a day for the latest release (False = never)
        "repo": "tadiPro250/agentline", # where releases come from (change it if you run a fork)
        "api": None,                    # override the releases URL (tests, mirrors)
    },
    "app_build_dir": None,              # where your own app builds land; None = android/app/build/outputs/apk/release
    "tailnet": True,                    # offer the computer's Tailscale address to the phone when Tailscale is running
    "relay": {                          # your own relay (relay/relay.py) for calls from any network
        "host": None, "port": 443, "secret": None,
    },
    "prs": {                            # optional recipe: batch-review PRs that wait on you (needs `gh`, Claude Code)
        "enabled": False,
        "query": "review-requested:@me",   # GitHub search qualifier for "PRs waiting on me"
        "repos": [],                       # limit to these "owner/name"; empty = any repo
        "poll_minutes": 10,
        "batch_min": 3,                    # start a review batch once this many are waiting...
        "batch_max_wait_hours": 6,         # ...or the oldest has waited this long...
        "batch_times": ["21:00"],          # ...or at these times if anything is waiting
        "local_paths": {},                 # {"owner/name": "/path/to/clone"}; found automatically when possible
    },
}


def _merge(base, over):
    out = dict(base)
    for k, v in over.items():
        out[k] = _merge(base[k], v) if isinstance(v, dict) and isinstance(base.get(k), dict) else v
    return out


def load():
    HOME.mkdir(parents=True, exist_ok=True)
    os.chmod(HOME, 0o700)
    cfg = dict(DEFAULTS)
    if CONFIG_FILE.exists():
        cfg = _merge(cfg, json.loads(CONFIG_FILE.read_text()))
    if not Path(cfg["whisper_model"]).exists():
        cfg["whisper_model"] = cfg["whisper_fallback_model"]
    if not cfg.get("name"):
        from . import system
        cfg["name"] = system.computer_name()
    return cfg


def save(cfg):
    HOME.mkdir(parents=True, exist_ok=True)
    tmp = CONFIG_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")
    os.chmod(tmp, 0o600)
    tmp.replace(CONFIG_FILE)


def update(**changes):
    """Change saved settings (nested dicts merge), keeping everything else as the user wrote it."""
    saved = json.loads(CONFIG_FILE.read_text()) if CONFIG_FILE.exists() else {}
    for k, v in changes.items():
        saved[k] = _merge(saved.get(k) or {}, v) if isinstance(v, dict) else v
    save(saved)


def away():
    return AWAY_FLAG.exists()


def set_away(on):
    if on:
        AWAY_FLAG.touch()
    else:
        AWAY_FLAG.unlink(missing_ok=True)
