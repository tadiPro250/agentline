"""MCP server (stdio, no dependencies) that lets any MCP-capable agent phone the user.

Works with Claude Code, Codex, Gemini CLI, Antigravity, Cursor and anything else that speaks MCP over stdio.
`agentline mcp --as Codex` makes the calls introduce themselves as Codex (default: the configured agent's name).
"""
import json
import os
import re
import sys
import threading
import time
import traceback

from . import __version__, config
from .line import Line, PhoneError, status as line_status

PROTOCOL = "2025-06-18"
CALLER = "your assistant"          # set in main() from --as or the configured agent
OUT_LOCK = threading.Lock()


def send(msg):
    with OUT_LOCK:
        sys.stdout.write(json.dumps(msg) + "\n")
        sys.stdout.flush()


def spoken(text):
    """Make text sound right on a phone: no markdown, no URLs, no code fences."""
    text = re.sub(r"```.*?```", " (some code, see the terminal) ", text, flags=re.S)
    text = re.sub(r"https?://\S+", "a link", text)
    text = re.sub(r"[`*_#>|]", "", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    return re.sub(r"\s+", " ", text).strip()


def project_name():
    cwd = os.getcwd()
    return "" if cwd in (os.path.expanduser("~"), "/") else os.path.basename(cwd)


def hints(title, read_only=False, idempotent=False, open_world=False):
    """MCP tool annotations (spec 2025-03-26+). No AgentLine tool deletes or overwrites anything."""
    a = {"title": title, "readOnlyHint": read_only, "openWorldHint": open_world}
    if not read_only:
        a.update(destructiveHint=False, idempotentHint=idempotent)
    return a


GATE_NOTE = ("Away mode is OFF, so the user is assumed to be at the computer: ask in the chat instead. "
             "Only set user_requested=true if the user explicitly asked to be phoned in this conversation. "
             "(They can turn on away mode in the AgentLine app or with `agentline away on`.)")

TOOLS = [
    {
        "name": "call_user",
        "annotations": hints("Phone the user", open_world=True),
        "description": (
            "Ring the user's phone (a private, on-device line: nothing leaves their network) and speak a message. "
            "Use when you are blocked on a decision only they can make, need approval, or have urgent news, AND "
            "they are away (away mode on) or they asked you to call. By default it waits for their spoken reply and "
            "returns the transcript, and the line STAYS OPEN: follow up with phone_say, then phone_hang_up. "
            "Write for the ear: 1-3 short sentences, no markdown, code, or paths read character-by-character; "
            "end with one clear question. The transcript is speech recognition and may mis-hear names; confirm "
            "anything risky. If the reply is empty they said nothing."),
        "inputSchema": {
            "type": "object",
            "properties": {
                "message": {"type": "string", "description": "What to say. Plain spoken English."},
                "expect_reply": {"type": "boolean", "default": True,
                                 "description": "false = just tell them something and hang up."},
                "user_requested": {"type": "boolean", "default": False,
                                   "description": "true only if the user explicitly asked to be phoned."},
            },
            "required": ["message"],
        },
    },
    {
        "name": "phone_say",
        "annotations": hints("Say something on the open call", open_world=True),
        "description": "On an open call: say something and (by default) wait for the reply transcript.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "message": {"type": "string"},
                "expect_reply": {"type": "boolean", "default": True},
            },
            "required": ["message"],
        },
    },
    {
        "name": "phone_hang_up",
        "annotations": hints("Hang up the call", idempotent=True, open_world=True),
        "description": "End the open call, optionally with a short goodbye. Always hang up when the conversation is done.",
        "inputSchema": {
            "type": "object",
            "properties": {"goodbye": {"type": "string", "description": "e.g. 'Thanks, I'll get on with it.'"}},
        },
    },
    {
        "name": "save_result",
        "annotations": hints("Save a result to the phone app"),
        "description": (
            "Save something the user will want to read later (findings, a list, a summary, a draft) to their phone: it "
            "appears in the AgentLine app's Saved tab and as a Markdown file on the computer. Use it for results of jobs "
            "they phoned in. Write the body in Markdown; it is read, not spoken."),
        "inputSchema": {
            "type": "object",
            "properties": {
                "title": {"type": "string", "description": "Short title, e.g. 'Flights to Goa, 12-15 Jan'."},
                "body": {"type": "string", "description": "The full content in Markdown."},
            },
            "required": ["title", "body"],
        },
    },
    {
        "name": "phone_status",
        "annotations": hints("Phone line status", read_only=True),
        "description": "Is away mode on, is the user's phone reachable, and is a call open?",
        "inputSchema": {"type": "object", "properties": {}},
    },
]


class Phone:
    def __init__(self):
        self.line = None
        self.lock = threading.RLock()

    def _reply_text(self, reply):
        if reply is None:
            return "Said it. "
        if reply == "":
            return "The user didn't say anything (no speech detected). "
        return f'User replied (speech-to-text, may contain mis-hearings): "{reply}". '

    def call_user(self, message, expect_reply=True, user_requested=False):
        if not config.away() and not user_requested:
            return GATE_NOTE, False
        with self.lock:
            if self.line and self.line.connected:
                return self.phone_say(message, expect_reply)
            try:
                proj = project_name()
                ln = self.line = Line()
                ln.dial(subtitle=f"{proj} · needs you" if proj else "needs you", caller=CALLER)
                intro = f"Hi, it's {CALLER}{', from ' + proj if proj else ''}. "
                reply = ln.say(intro + spoken(message), listen=expect_reply)
                if not expect_reply:
                    ln.hangup("Bye.")
                    self.line = None
                    return "Delivered the message and hung up.", False
                return self._reply_text(reply) + "The line is still open: use phone_say to follow up or phone_hang_up to finish.", False
            except PhoneError as e:
                if self.line:
                    self.line.hangup()
                    self.line = None
                return f"Couldn't reach the user by phone: {e}", True

    def phone_say(self, message, expect_reply=True):
        with self.lock:
            if not (self.line and self.line.connected):
                self.line = None
                return "No call is open. Use call_user to ring them.", True
            try:
                reply = self.line.say(spoken(message), listen=expect_reply)
                return self._reply_text(reply) + "Line still open.", False
            except PhoneError as e:
                self.line.hangup()
                self.line = None
                return f"The call dropped: {e}", True

    def phone_hang_up(self, goodbye=None):
        with self.lock:
            if not self.line:
                return "No call was open.", False
            self.line.hangup(spoken(goodbye) if goodbye else None)
            self.line = None
            return "Hung up.", False

    def save_result(self, title, body):
        from . import notes, proto
        try:
            r = proto.api("note", title=title, body=body, source=project_name() or "job")
            if not r.get("ok"):
                raise ConnectionError(r.get("error"))
        except (ConnectionError, OSError):
            notes.add(title, body, project_name() or "job")     # the daemon is down: keep it anyway
        return "Saved. It's in the Saved tab of their phone app.", False

    def phone_status(self):
        st = line_status()
        return json.dumps({
            "away_mode": config.away(),
            "phone_reachable": bool(st.get("phone_connected")),
            "device": st.get("device"),
            "call_open": bool(self.line and self.line.connected),
            **({"problem": st["error"]} if not st.get("ok") else {}),
        }), False

    def shutdown(self):
        with self.lock:
            if self.line:
                self.line.hangup("I have to go now. Bye.")
                self.line = None


def main(argv=()):
    global CALLER
    argv = list(argv)
    if "--as" in argv and argv.index("--as") + 1 < len(argv):
        CALLER = argv[argv.index("--as") + 1]
    else:
        from . import agents
        CALLER = agents.name(config.load())
    phone = Phone()

    def handle(req):
        mid, method, params = req.get("id"), req.get("method"), req.get("params") or {}
        try:
            if method == "initialize":
                result = {"protocolVersion": params.get("protocolVersion", PROTOCOL),
                          "capabilities": {"tools": {}},
                          "serverInfo": {"name": "agentline", "version": __version__},
                          "instructions": ("AgentLine: a private phone line to the user. Use call_user to phone them when "
                                           "you need them and they're away (away mode on) or they asked you to "
                                           "call. Use save_result to put results in their phone app.")}
            elif method == "tools/list":
                result = {"tools": TOOLS}
            elif method == "tools/call":
                name, args = params.get("name"), params.get("arguments") or {}
                fn = {"call_user": phone.call_user, "phone_say": phone.phone_say,
                      "phone_hang_up": phone.phone_hang_up, "phone_status": phone.phone_status,
                      "save_result": phone.save_result}.get(name)
                if not fn:
                    raise ValueError(f"unknown tool {name}")
                text, is_err = fn(**args)
                result = {"content": [{"type": "text", "text": text}], "isError": is_err}
            elif method == "ping":
                result = {}
            elif mid is None:
                return  # notification (initialized, cancelled, ...)
            else:
                send({"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"no method {method}"}})
                return
            send({"jsonrpc": "2.0", "id": mid, "result": result})
        except Exception as e:
            traceback.print_exc(file=sys.stderr)
            if mid is not None:
                send({"jsonrpc": "2.0", "id": mid, "result": {
                    "content": [{"type": "text", "text": f"agentline error: {e}"}], "isError": True}})

    try:
        sys.stdout.reconfigure(newline="\n")           # Windows: no \r\n in the JSON-RPC stream
        for raw in sys.stdin:
            raw = raw.strip()
            if not raw:
                continue
            try:
                req = json.loads(raw)
            except ValueError:
                continue
            threading.Thread(target=handle, args=(req,), daemon=True).start()
    finally:
        phone.shutdown()


if __name__ == "__main__":
    main()
