"""The phone protocol: TLS over TCP, length-prefixed frames. Simple enough to implement anywhere.

Frame   = kind (1 byte) + length (4 bytes, big-endian) + payload
kind    = b"J" JSON control message (UTF-8 object with a "t" field)
        | b"A" audio: PCM 16-bit little-endian, mono, 16 kHz, normally 20 ms (640 bytes)

Trust   = the phone pins the computer's self-signed certificate (SHA-256 of its DER) learned at pairing.
Pairing = the computer shows an 8-digit code; the phone proves it knows the code *for the certificate it sees*:
          proof = HMAC-SHA256(key=code, msg=cert_sha256)   (a man-in-the-middle sees a different cert,
          so its proof can't be relayed). The computer answers with a long random device token.
"""
import asyncio
import hashlib
import hmac
import json
import os
import ssl
import struct
from pathlib import Path

from . import config

RATE = 16000
FRAME_MS = 20
FRAME_SAMPLES = RATE * FRAME_MS // 1000      # 320
FRAME_BYTES = FRAME_SAMPLES * 2              # 640
MAX_FRAME = 1 << 20
SERVICE_TYPE = "_agentline._tcp"
VERSION = 1


async def read_frame(reader):
    head = await reader.readexactly(5)
    kind, n = struct.unpack(">cI", head)
    if n > MAX_FRAME:
        raise ValueError("frame too large")
    payload = await reader.readexactly(n)
    if kind == b"J":
        return "J", json.loads(payload)
    return kind.decode("latin-1"), payload


def encode(kind, payload):
    if kind == "J":
        payload = json.dumps(payload, separators=(",", ":")).encode()
    return struct.pack(">cI", kind.encode(), len(payload)) + payload


# ---------- certificate ----------
TLS_DIR = config.HOME / "tls"
CERT = TLS_DIR / "cert.pem"
KEY = TLS_DIR / "key.pem"


def ensure_cert():
    """Self-signed P-256 certificate, created once (in pure Python: no openssl needed on any OS)."""
    if CERT.exists() and KEY.exists():
        return
    from . import ecc
    TLS_DIR.mkdir(parents=True, exist_ok=True)
    os.chmod(TLS_DIR, 0o700)
    cert, key = ecc.self_signed("agentline")
    KEY.write_text(key)
    os.chmod(KEY, 0o600)
    CERT.write_text(cert)


def fingerprint():
    der = ssl.PEM_cert_to_DER_cert(CERT.read_text())
    return hashlib.sha256(der).digest()


def safety_words(fp=None):
    """Short human-checkable form of the fingerprint, shown on both the computer and the phone."""
    h = (fp or fingerprint()).hex().upper()
    return " ".join(h[i:i + 4] for i in range(0, 16, 4))


def server_context():
    ensure_cert()
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    ctx.load_cert_chain(CERT, KEY)
    return ctx


def pair_proof(code, fp):
    return hmac.new(code.encode(), fp, hashlib.sha256).hexdigest()


def token_hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


# ---------- local API (JSON lines) ----------
# macOS/Linux: a unix socket only you can open. Windows: 127.0.0.1 on a random port, and every request carries a
# token from ~/.agentline/api.json (readable only by your user account).
SOCK = config.HOME / "daemon.sock"
API_FILE = config.HOME / "api.json"


def api_over_tcp():
    return os.name == "nt" or os.environ.get("AGENTLINE_API") == "tcp"


def api_ready():
    """True once the daemon's API is reachable (the socket or api.json exists)."""
    return (API_FILE if api_over_tcp() else SOCK).exists()


class ApiClient:
    """Blocking client for the daemon's local API (used by the MCP server, hooks and CLI)."""

    def __init__(self, timeout=None):
        import socket
        self.token = None
        try:
            if api_over_tcp():
                ep = json.loads(API_FILE.read_text())
                self.token = ep["token"]
                self.s = socket.create_connection(("127.0.0.1", int(ep["port"])), timeout=5)
            else:
                self.s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                self.s.settimeout(5)
                self.s.connect(str(SOCK))
            self.s.settimeout(timeout)
        except (OSError, ValueError, KeyError) as e:
            raise ConnectionError("The phone line daemon isn't running (agentline install / agentline daemon).") from e
        self.f = self.s.makefile("rwb")

    def request(self, op, **kw):
        if self.token:
            kw["token"] = self.token
        self.f.write(json.dumps({"op": op, **kw}).encode() + b"\n")
        self.f.flush()
        line = self.f.readline()
        if not line:
            raise ConnectionError("daemon closed the connection")
        return json.loads(line)

    def close(self):
        try:
            self.f.close()
            self.s.close()
        except OSError:
            pass


def api(op, timeout=10, **kw):
    c = ApiClient(timeout)
    try:
        return c.request(op, **kw)
    finally:
        c.close()


def write_json(path, data):
    path = Path(path)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2) + "\n")
    os.chmod(tmp, 0o600)
    tmp.replace(path)


def read_json(path, default):
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return default


async def drain_quietly(writer):
    try:
        await writer.drain()
    except (ConnectionError, asyncio.CancelledError):
        pass
