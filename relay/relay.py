#!/usr/bin/env python3
"""agentline relay: lets your phone reach your Mac from any network. Blind by design.

Run it on any machine with a public IP (a free cloud VM is plenty). It never sees plaintext:
the phone and the Mac run TLS *through* it with the Mac's pinned certificate. It only matches
connections by line ID and copies bytes.

    RELAY_SECRET=<long random> python3 relay.py [--port 443]

Wire (one ASCII line, then raw bytes):
  Mac control:  "CLR1 MAC <line>\n"            <- "CHAL <nonce>\n"  -> "AUTH <hmac>\n"  <- "OK\n"
                then relay sends "OPEN <conn>\n" per waiting phone, and "PING\n" (Mac answers "PONG\n")
  Mac data:     "CLR1 DATA <line> <conn> <hmac>\n"      (spliced to that phone)
  Phone:        "CLR1 PHONE <line>\n"           <- "OK\n" once the Mac's data link is attached, then bytes
  hmac = HMAC-SHA256(RELAY_SECRET, "<kind>|<line>|<nonce or conn>") as hex.
"""
import argparse
import asyncio
import hashlib
import hmac
import os
import re
import secrets
import sys
import time

LINE_RE = re.compile(r"^[0-9a-f]{32}$")
MAX_LINES = 32
MAX_PENDING = 4
IDLE_PING = 25


def log(*a):
    print(time.strftime("%Y-%m-%d %H:%M:%S"), *a, flush=True)


def mac_ok(secret, kind, line, value, given):
    want = hmac.new(secret, f"{kind}|{line}|{value}".encode(), hashlib.sha256).hexdigest()
    return hmac.compare_digest(want, given)


class Relay:
    def __init__(self, secret):
        self.secret = secret
        self.macs = {}          # line -> (reader, writer) of the Mac's control link
        self.pending = {}       # conn id -> Future resolved with the Mac's data link

    async def handle(self, reader, writer):
        peer = writer.get_extra_info("peername")
        try:
            head = await asyncio.wait_for(reader.readline(), 10)
            parts = head.decode("ascii", "replace").split()
            if len(parts) < 3 or parts[0] != "CLR1" or not LINE_RE.match(parts[2]):
                return writer.close()
            kind, line = parts[1], parts[2]
            if kind == "MAC":
                await self.mac_control(line, reader, writer, peer)
            elif kind == "DATA" and len(parts) == 5:
                await self.mac_data(line, parts[3], parts[4], reader, writer)
            elif kind == "PHONE":
                await self.phone(line, reader, writer)
            else:
                writer.close()
        except (asyncio.TimeoutError, ConnectionError, OSError, UnicodeError):
            writer.close()

    async def mac_control(self, line, reader, writer, peer):
        nonce = secrets.token_hex(16)
        writer.write(f"CHAL {nonce}\n".encode())
        await writer.drain()
        resp = (await asyncio.wait_for(reader.readline(), 10)).decode().split()
        if len(resp) != 2 or resp[0] != "AUTH" or not mac_ok(self.secret, "mac", line, nonce, resp[1]):
            log("rejected Mac (bad secret) from", peer[0])
            return writer.close()
        if line not in self.macs and len(self.macs) >= MAX_LINES:
            return writer.close()
        old = self.macs.get(line)
        if old:
            old[1].close()
        self.macs[line] = (reader, writer)
        writer.write(b"OK\n")
        await writer.drain()
        log(f"Mac online for line {line[:8]}… from {peer[0]}")
        try:
            while True:
                try:
                    msg = await asyncio.wait_for(reader.readline(), IDLE_PING * 3)
                except asyncio.TimeoutError:
                    break
                if not msg:
                    break
                if msg.strip() == b"PING":
                    writer.write(b"PONG\n")
                    await writer.drain()
        finally:
            if self.macs.get(line, (None, None))[1] is writer:
                del self.macs[line]
                log(f"Mac offline for line {line[:8]}…")
            writer.close()

    async def mac_data(self, line, conn, given, reader, writer):
        fut = self.pending.get(conn)
        if not fut or fut.done() or not mac_ok(self.secret, "data", line, conn, given):
            return writer.close()
        fut.set_result((reader, writer))

    async def phone(self, line, reader, writer):
        mac = self.macs.get(line)
        if not mac or sum(1 for c in self.pending if c.startswith(line[:8])) >= MAX_PENDING:
            return writer.close()            # Mac not connected: the phone tries again later
        conn = f"{line[:8]}{secrets.token_hex(12)}"
        fut = asyncio.get_running_loop().create_future()
        self.pending[conn] = fut
        try:
            mac[1].write(f"OPEN {conn}\n".encode())
            await mac[1].drain()
            mreader, mwriter = await asyncio.wait_for(fut, 10)
        except (asyncio.TimeoutError, ConnectionError, OSError):
            return writer.close()
        finally:
            self.pending.pop(conn, None)
        writer.write(b"OK\n")
        await writer.drain()
        await splice(reader, writer, mreader, mwriter)

    async def ping_macs(self):
        while True:
            await asyncio.sleep(IDLE_PING)
            for line, (_, w) in list(self.macs.items()):
                try:
                    w.write(b"PING\n")
                    await w.drain()
                except (ConnectionError, OSError):
                    w.close()


async def pipe(src, dst):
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


async def splice(r1, w1, r2, w2):
    await asyncio.gather(pipe(r1, w2), pipe(r2, w1))


async def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--port", type=int, default=int(os.environ.get("RELAY_PORT", 443)))
    ap.add_argument("--host", default=os.environ.get("RELAY_HOST", "0.0.0.0"))
    args = ap.parse_args()
    secret = os.environ.get("RELAY_SECRET", "")
    if len(secret) < 24:
        sys.exit("Set RELAY_SECRET to a long random string (24+ chars).")
    relay = Relay(secret.encode())
    srv = await asyncio.start_server(relay.handle, args.host, args.port)
    asyncio.create_task(relay.ping_macs())
    log(f"agentline relay listening on {args.host}:{args.port}")
    async with srv:
        await srv.serve_forever()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
