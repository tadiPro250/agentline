"""Client side of a call: what the MCP server, hooks and CLI use. The daemon does the real work.

The call belongs to this client's socket: if the process exits mid-call, the daemon says goodbye and hangs up.
"""
from . import proto


class PhoneError(Exception):
    """Something the calling agent should be told in plain words."""


class Line:
    def __init__(self):
        self.c = None
        self.connected = False

    def _req(self, op, **kw):
        if self.c is None:
            try:
                self.c = proto.ApiClient()
            except ConnectionError as e:
                raise PhoneError(str(e))
        try:
            r = self.c.request(op, **kw)
        except (ConnectionError, OSError) as e:
            self.connected = False
            raise PhoneError(f"Lost the line daemon: {e}")
        if not r.get("ok"):
            raise PhoneError(r.get("error", "unknown error"))
        return r

    def dial(self, subtitle="", caller=None):
        self._req("ring", subtitle=subtitle, **({"caller": caller} if caller else {}))
        self.connected = True
        return "answered"

    def say(self, text, listen=True):
        try:
            return self._req("say", text=text, listen=listen).get("reply")
        except PhoneError:
            self.connected = False
            raise

    def hangup(self, goodbye=None):
        try:
            if self.c:
                self._req("hangup", goodbye=goodbye)
        except PhoneError:
            pass
        finally:
            self.connected = False
            if self.c:
                self.c.close()
                self.c = None


def one_shot(message, listen=True, subtitle=""):
    """Ring, say `message`, optionally get one reply, hang up. Returns the reply text (or None)."""
    line = Line()
    try:
        line.dial(subtitle)
        reply = line.say(message, listen=listen)
        line.hangup("Thanks. Bye." if listen else None)
        return reply
    finally:
        line.hangup()


def status():
    try:
        return proto.api("status")
    except ConnectionError as e:
        return {"ok": False, "error": str(e)}
