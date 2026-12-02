"""Claude Code hooks (installed only for Claude Code). They do nothing unless away mode is on.

Stop:          a turn ends with a "needs input:" line -> ring, ask, feed the spoken answer back so Claude continues.
Notification:  Claude is stuck on a permission prompt  -> ring with a heads-up (approval stays on the computer).

Other agents get the same behaviour from the AgentLine skill instead (skills/agentline/SKILL.md): when away mode
is on and they're blocked, they call you with the call_user tool.
"""
import json
import os
import re
import sys
import time

from . import config

LIMITS = {"stop": (4, 3600), "notify": (1, 600)}   # max calls per window (seconds), per session


def _allowed(kind, session):
    state_file = config.HOME / "hook-state.json"
    try:
        state = json.loads(state_file.read_text())
    except (OSError, ValueError):
        state = {}
    n, window = LIMITS[kind]
    key = f"{kind}:{session}"
    now = time.time()
    recent = [t for t in state.get(key, []) if now - t < window]
    if len(recent) >= n:
        return False
    state = {k: [t for t in v if now - t < 3600 * 6] for k, v in state.items()}
    state[key] = recent + [now]
    state_file.write_text(json.dumps(state))
    return True


def _last_assistant_text(inp):
    if inp.get("last_assistant_message"):
        return inp["last_assistant_message"]
    path = inp.get("transcript_path")
    if not path or not os.path.exists(path):
        return ""
    with open(path, encoding="utf-8", errors="replace") as f:
        lines = f.readlines()[-400:]
    texts = []
    for raw in reversed(lines):
        try:
            e = json.loads(raw)
        except ValueError:
            continue
        msg = e.get("message") or {}
        content = msg.get("content")
        if e.get("type") == "user":
            if isinstance(content, str) or any(isinstance(c, dict) and c.get("type") == "text" for c in content or []):
                break   # reached the human's message: this turn is done
            continue
        if e.get("type") == "assistant" and isinstance(content, list):
            texts[:0] = [c.get("text", "") for c in content if isinstance(c, dict) and c.get("type") == "text"]
    return "\n".join(texts)


def _project(inp):
    cwd = inp.get("cwd") or ""
    return "" if cwd in ("", os.path.expanduser("~")) else os.path.basename(cwd.rstrip("/"))


def _shorten(text, limit=420):
    from .mcp_server import spoken
    text = spoken(text)
    if len(text) <= limit:
        return text
    cut = text[:limit]
    return cut[:max(cut.rfind(". "), cut.rfind("? "), 200) + 1] + " There's more detail on the screen."


def stop_message(question, proj):
    return (f"Hi, it's Claude{', working on ' + proj if proj else ''}. I'm blocked and need your input. "
            f"{_shorten(question)} Say your answer after the beep, then pause or press pound.")


QUESTION = re.compile(r"^[ \t]*(?:\*\*|__)?needs input:(?:\*\*|__)?[ \t]*(\S.*)", re.I | re.M | re.S)


def question(text):
    """The question in a 'needs input:' line, or None. Only a line that *starts* with the marker counts: the
    phrase inside a sentence or `code` (say, a message explaining this very hook) must not ring the phone."""
    m = QUESTION.search(text or "")
    return m.group(1).strip().split("\n\n")[0] if m else None


def stop(inp):
    q = question(_last_assistant_text(inp))
    if not q:
        return 0
    if not _allowed("stop", inp.get("session_id", "?")):
        return 0
    from .line import PhoneError, one_shot
    try:
        reply = one_shot(stop_message(q, _project(inp)), listen=True)
    except PhoneError as e:
        print(f"agentline: couldn't reach you ({e})", file=sys.stderr)
        return 0
    if not reply:
        return 0
    print(json.dumps({
        "decision": "block",
        "reason": ("The user answered your 'needs input' question by phone (speech-to-text, may contain "
                   f'mis-hearings): "{reply}". Carry on using that answer; if it is ambiguous or risky, '
                   "you can call back with the call_user tool to confirm."),
    }))
    return 0


def notify(inp):
    kind = inp.get("notification_type", "")
    message = inp.get("message", "")
    if kind not in ("permission_prompt", "elicitation_dialog") and "permission" not in message.lower():
        return 0
    if not _allowed("notify", inp.get("session_id", "?")):
        return 0
    from .line import PhoneError, one_shot
    proj = _project(inp)
    msg = (f"Hi, it's Claude{', in ' + proj if proj else ''}. I'm waiting on you at the computer. "
           f"{_shorten(message, 200)} I'll wait until you can get to it.")
    try:
        one_shot(msg, listen=False)
    except PhoneError as e:
        print(f"agentline: couldn't reach you ({e})", file=sys.stderr)
    return 0


def run(kind):
    if not config.away():          # the cheap check first: zero cost when you're at your desk
        return 0
    if os.environ.get("AGENTLINE_ASSISTANT"):   # the voice on a live call: never ring the phone from inside a call
        return 0
    try:
        inp = json.load(sys.stdin)
    except ValueError:
        return 0
    return {"stop": stop, "notify": notify}[kind](inp)
