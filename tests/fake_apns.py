"""A stand-in for Apple's push service (APNs): HTTP/2 over TLS on localhost, for the e2e test.

It decodes the requests AgentLine sends (literal, non-Huffman HPACK headers) and answers like Apple does:
200 with no body, or 400 with {"reason": "..."}.
"""
import asyncio
import json
import ssl
import struct


def _int(buf, i, prefix):
    limit = (1 << prefix) - 1
    v = buf[i] & limit
    i += 1
    if v < limit:
        return v, i
    m = 0
    while True:
        b = buf[i]
        i += 1
        v += (b & 0x7F) << m
        m += 7
        if not b & 0x80:
            return v, i


def decode_literals(block):
    out, i = {}, 0
    while i < len(block):
        if block[i] != 0x00:
            raise ValueError("unexpected HPACK representation")
        n, i = _int(block, i + 1, 7)
        name, i = block[i:i + n].decode(), i + n
        n, i = _int(block, i, 7)
        out[name], i = block[i:i + n].decode(), i + n
    return out


def _frame(ftype, flags, stream, payload=b""):
    return struct.pack(">I", len(payload))[1:] + bytes([ftype, flags]) + struct.pack(">I", stream) + payload


class FakeAPNs:
    def __init__(self, cert_file, key_file):
        self.ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self.ctx.load_cert_chain(cert_file, key_file)
        self.ctx.set_alpn_protocols(["h2"])
        self.requests = asyncio.Queue()
        self.reasons = {}                        # device token -> error reason to answer with

    async def start(self, port):
        self.server = await asyncio.start_server(self._conn, "127.0.0.1", port, ssl=self.ctx)

    async def _conn(self, reader, writer):
        try:
            if await reader.readexactly(24) != b"PRI * HTTP/2.0\r\n\r\nSM\r\n\r\n":
                return
            writer.write(_frame(4, 0, 0))
            block, body = b"", b""
            while True:
                head = await reader.readexactly(9)
                length, ftype, flags = int.from_bytes(head[:3], "big"), head[3], head[4]
                payload = await reader.readexactly(length)
                if ftype == 4 and not flags & 1:
                    writer.write(_frame(4, 1, 0))
                elif ftype == 1:
                    block += payload
                    if flags & 1:
                        break
                elif ftype == 0:
                    body += payload
                    if flags & 1:
                        break
            headers = decode_literals(block)
            token = headers.get(":path", "").rsplit("/", 1)[-1]
            await self.requests.put({"headers": headers, "token": token, "body": json.loads(body or b"{}")})
            reason = self.reasons.get(token)
            if reason is None:
                writer.write(_frame(1, 0x5, 1, b"\x88"))                       # :status 200, end of stream
            else:
                data = json.dumps({"reason": reason}).encode()
                writer.write(_frame(1, 0x4, 1, b"\x08\x03400") + _frame(0, 0x1, 1, data))
            await writer.drain()
            await asyncio.sleep(0.2)
        except (asyncio.IncompleteReadError, ConnectionError, ValueError):
            pass
        finally:
            writer.close()
