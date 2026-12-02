"""Keeps the computer reachable through your relay (relay/relay.py) when the phone is on another network.

The relay only forwards bytes: every relayed connection is piped into this computer's own TLS server, so the
phone still checks the pinned certificate and its device token exactly as it does on Wi-Fi.
"""
import asyncio
import hashlib
import hmac
import secrets
import time

from . import config

STATE = {"state": "off", "since": time.time(), "error": None}


def _set(state, error=None):
    if STATE["state"] != state:
        STATE.update(state=state, since=time.time())
    STATE["error"] = error


def line_id():
    p = config.HOME / "relay_line"
    try:
        v = p.read_text().strip()
        if len(v) == 32:
            return v
    except OSError:
        pass
    v = secrets.token_hex(16)
    p.write_text(v + "\n")
    p.chmod(0o600)
    return v


def configured(cfg):
    r = cfg.get("relay") or {}
    return bool(r.get("host") and r.get("secret"))


def public_info(cfg):
    """What the phone needs to reach us via the relay (never the secret)."""
    if not configured(cfg):
        return None
    r = cfg["relay"]
    return {"host": r["host"], "port": int(r.get("port") or 443), "line": line_id()}


def _hmac(secret, kind, line, value):
    return hmac.new(secret.encode(), f"{kind}|{line}|{value}".encode(), hashlib.sha256).hexdigest()


async def _pipe(src, dst):
    try:
        while True:
            data = await src.read(65536)
            if not data:
                break
            dst.write(data)
            await dst.drain()
    except (ConnectionError, OSError, asyncio.CancelledError):
        pass
    finally:
        try:
            dst.close()
        except Exception:
            pass


async def _open_data(cfg, line, conn):
    r = cfg["relay"]
    try:
        rr, rw = await asyncio.wait_for(asyncio.open_connection(r["host"], int(r.get("port") or 443)), 10)
        rw.write(f"CLR1 DATA {line} {conn} {_hmac(r['secret'], 'data', line, conn)}\n".encode())
        await rw.drain()
        lr, lw = await asyncio.open_connection("127.0.0.1", cfg["port"])
    except (OSError, asyncio.TimeoutError):
        return
    await asyncio.gather(_pipe(rr, lw), _pipe(lr, rw))


async def run(log):
    """Forever: hold a control link to the relay, open a data link for each phone that arrives."""
    backoff = 2
    while True:
        cfg = config.load()
        if not configured(cfg):
            _set("off")
            await asyncio.sleep(15)
            continue
        r = cfg["relay"]
        line = line_id()
        writer = None
        try:
            _set("connecting")
            reader, writer = await asyncio.wait_for(asyncio.open_connection(r["host"], int(r.get("port") or 443)), 15)
            writer.write(f"CLR1 MAC {line}\n".encode())
            await writer.drain()
            chal = (await asyncio.wait_for(reader.readline(), 10)).decode().split()
            if len(chal) != 2 or chal[0] != "CHAL":
                raise ConnectionError("relay didn't challenge")
            writer.write(f"AUTH {_hmac(r['secret'], 'mac', line, chal[1])}\n".encode())
            await writer.drain()
            if (await asyncio.wait_for(reader.readline(), 10)).strip() != b"OK":
                raise ConnectionError("relay refused the secret")
            _set("up")
            log(f"relay connected: {r['host']}:{r.get('port') or 443}")
            backoff = 2
            while True:
                msg = await asyncio.wait_for(reader.readline(), 90)
                if not msg:
                    raise ConnectionError("relay closed the link")
                parts = msg.decode().split()
                if parts[:1] == ["OPEN"] and len(parts) == 2:
                    asyncio.create_task(_open_data(cfg, line, parts[1]))
                elif parts[:1] == ["PING"]:
                    writer.write(b"PONG\n")
                    await writer.drain()
        except asyncio.CancelledError:
            raise
        except (OSError, asyncio.TimeoutError, ConnectionError, UnicodeError) as e:
            if STATE["state"] == "up":
                log("relay link lost:", e)
            _set("down", str(e))
        finally:
            if writer:
                writer.close()
        await asyncio.sleep(backoff)
        backoff = min(backoff * 2, 60)
