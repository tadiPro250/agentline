"""Ring an iPhone whose app is closed: a VoIP push straight to Apple (APNs), signed with your own key.

iOS suspends apps in the background, so the line can't stay open the way it does on Android. When your agent calls
and the iPhone isn't connected, the computer sends Apple a VoIP push for your app; iOS wakes it, shows the incoming
call on the lock screen (CallKit), and the app connects back over the usual line while it rings.

Set up once with your Apple Developer push key (see ios/README.md):
    agentline iphone push ~/Downloads/AuthKey_ABC123.p8 --key-id ABC123 --team-id TEAM123456

Nothing goes through anyone else's server: the computer talks to Apple directly. The push carries only the call id
and who is calling. Dependency-free: ES256 tokens come from ecc.py, HTTP/2 from the small client below.
"""
import json
import os
import socket
import ssl
import struct
import time
from pathlib import Path

from . import config, ecc

HOSTS = {"production": "api.push.apple.com", "sandbox": "api.sandbox.push.apple.com"}
KEY_FILE = config.HOME / "apns" / "AuthKey.p8"
_JWT = {"token": None, "at": 0.0, "kid": None}


def settings(cfg):
    p = cfg.get("iphone_push") or {}
    return p if p.get("key_id") and p.get("team_id") and Path(p.get("key_file") or KEY_FILE).exists() else None


def configured(cfg):
    return settings(cfg) is not None


def _jwt(p):
    """APNs wants a fresh token at most every hour and at least every 20 minutes apart: reuse one for 40 min."""
    if _JWT["token"] and _JWT["kid"] == p["key_id"] and time.time() - _JWT["at"] < 40 * 60:
        return _JWT["token"]
    d = ecc.private_key_from_pem(Path(p.get("key_file") or KEY_FILE).read_text())
    now = int(time.time())
    _JWT.update(token=ecc.jwt_es256(d, {"alg": "ES256", "kid": p["key_id"]}, {"iss": p["team_id"], "iat": now}),
                at=now, kid=p["key_id"])
    return _JWT["token"]


def send(cfg, device_push, payload):
    """Send one VoIP push. Returns (ok, reason). device_push = {"token", "topic", "env"} as the app reported it."""
    p = settings(cfg)
    if not p:
        return False, "no push key set up (agentline iphone push …)"
    host = os.environ.get("AGENTLINE_APNS_HOST") or HOSTS["sandbox" if device_push.get("env") == "sandbox" else "production"]
    body = json.dumps({"aps": {}, **payload}, separators=(",", ":")).encode()
    headers = [("authorization", "bearer " + _jwt(p)), ("apns-push-type", "voip"),
               ("apns-topic", device_push["topic"]), ("apns-priority", "10"), ("apns-expiration", "0"),
               ("content-type", "application/json")]
    status, resp = h2_post(host, f"/3/device/{device_push['token']}", headers, body)
    if status in (200, None) and not resp:          # errors always carry a JSON reason
        return True, "sent"
    try:
        reason = json.loads(resp or b"{}").get("reason") or f"HTTP {status}"
    except ValueError:
        reason = f"HTTP {status}"
    if reason in ("ExpiredProviderToken", "InvalidProviderToken"):
        _JWT["token"] = None
    return False, reason


# ---------------------------------------------------------------- a minimal HTTP/2 client (one POST)
def _frame(ftype, flags, stream, payload=b""):
    return struct.pack(">I", len(payload))[1:] + bytes([ftype, flags]) + struct.pack(">I", stream) + payload


def _hpack_int(value, prefix_bits, first=0):
    limit = (1 << prefix_bits) - 1
    if value < limit:
        return bytes([first | value])
    out = [first | limit]
    value -= limit
    while value >= 128:
        out.append((value & 0x7F) | 0x80)
        value >>= 7
    out.append(value)
    return bytes(out)


def _hpack_literal(name, value):
    """Literal header field without indexing, new name, no Huffman coding (always valid HPACK)."""
    n, v = name.encode(), value.encode()
    return b"\x00" + _hpack_int(len(n), 7) + n + _hpack_int(len(v), 7) + v


_STATIC_STATUS = {8: 200, 9: 204, 10: 206, 11: 304, 12: 400, 13: 404, 14: 500}


def _status(block):
    """:status from the response headers when it's a static-table entry (200 for every APNs success)."""
    if block and block[0] & 0x80:
        return _STATIC_STATUS.get(block[0] & 0x7F)
    return None


def h2_post(host, path, headers, body, timeout=15):
    """POST over HTTP/2 + TLS. Returns (status or None, response body)."""
    ctx = ssl.create_default_context()
    if os.environ.get("AGENTLINE_APNS_CA"):            # tests: a local stand-in for Apple, trusted by its own cert
        ctx = ssl.create_default_context(cafile=os.environ["AGENTLINE_APNS_CA"])
        ctx.check_hostname = False
    ctx.set_alpn_protocols(["h2"])
    host, _, port = host.partition(":")
    with socket.create_connection((host, int(port or 443)), timeout=timeout) as raw, \
            ctx.wrap_socket(raw, server_hostname=host) as s:
        if s.selected_alpn_protocol() != "h2":
            raise OSError(f"{host} didn't agree to HTTP/2")
        block = b"".join(_hpack_literal(k, v) for k, v in
                         [(":method", "POST"), (":scheme", "https"), (":path", path), (":authority", host)] + headers)
        s.sendall(b"PRI * HTTP/2.0\r\n\r\nSM\r\n\r\n" + _frame(4, 0, 0) +
                  _frame(1, 0x4, 1, block) + _frame(0, 0x1, 1, body))
        buf, status, data = b"", None, b""
        while True:
            while len(buf) < 9:
                chunk = s.recv(65536)
                if not chunk:
                    return status, data
                buf += chunk
            length = int.from_bytes(buf[:3], "big")
            ftype, flags, stream = buf[3], buf[4], int.from_bytes(buf[5:9], "big") & 0x7FFFFFFF
            while len(buf) < 9 + length:
                chunk = s.recv(65536)
                if not chunk:
                    return status, data
                buf += chunk
            payload, buf = buf[9:9 + length], buf[9 + length:]
            if ftype == 4 and not flags & 1:                     # SETTINGS: acknowledge
                s.sendall(_frame(4, 1, 0))
            elif ftype == 6 and not flags & 1:                   # PING: answer
                s.sendall(_frame(6, 1, 0, payload))
            elif ftype == 7:                                     # GOAWAY
                return status, data
            elif stream == 1 and ftype == 1:                     # HEADERS
                pad = payload[0] if flags & 0x8 else 0
                start = (1 if flags & 0x8 else 0) + (5 if flags & 0x20 else 0)
                status = _status(payload[start:len(payload) - pad] if pad else payload[start:])
                if flags & 0x1:
                    return status, data
            elif stream == 1 and ftype == 0:                     # DATA
                pad = payload[0] if flags & 0x8 else 0
                data += payload[1:len(payload) - pad] if flags & 0x8 else payload
                if payload:
                    s.sendall(_frame(8, 0, 0, struct.pack(">I", len(payload))) +
                              _frame(8, 0, 1, struct.pack(">I", len(payload))))
                if flags & 0x1:
                    return status, data
            elif stream == 1 and ftype == 3:                     # RST_STREAM
                return status, data
