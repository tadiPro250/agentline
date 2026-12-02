"""A phone written in Python that speaks the line protocol exactly like the Android app. For tests and debugging."""
import asyncio
import hashlib
import ssl
import uuid

from agentline import proto


class FakePhone:
    def __init__(self, host, port, voice_lines=(), decline=False, answer_delay=0.4, relay=None):
        self.host, self.port = host, port
        self.relay = relay                        # (host, port, line) to connect through the relay instead
        self.voice_lines = list(voice_lines)     # PCM bytes to "say" at each listening phase, in order
        self.decline = decline
        self.answer_delay = answer_delay
        self.id = uuid.uuid4().hex
        self.token = None
        self.fp = None
        self.heard = bytearray()
        self.captions = []
        self.events = []
        self.toasts = []
        self.apk, self.apk_info, self.apk_done = b"", None, asyncio.Event()
        self.call = None
        self.mic = bytearray()
        self.ended = asyncio.Event()
        self.connected = asyncio.Event()
        self.welcome = asyncio.Event()
        self.states = []
        self.rings = []
        self.samples = []
        self.sample_msgs = []
        self.writer = None
        self.platform = None                      # "ios" to act as the iPhone app
        self.push = None                          # the iPhone's VoIP push info {"token", "topic", "env"}

    def _ctx(self):
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE           # trust comes from pinning the fingerprint, below
        return ctx

    async def _open(self):
        if self.relay:
            host, port, line = self.relay
            reader, writer = await asyncio.open_connection(host, port)
            writer.write(f"CLR1 PHONE {line}\n".encode())
            await writer.drain()
            ok = await asyncio.wait_for(reader.readline(), 15)
            if ok.strip() != b"OK":
                writer.close()
                raise ConnectionError("relay: Mac not reachable")
            await writer.start_tls(self._ctx())   # TLS end-to-end with the Mac, through the relay
        else:
            reader, writer = await asyncio.open_connection(self.host, self.port, ssl=self._ctx())
        der = writer.get_extra_info("ssl_object").getpeercert(binary_form=True)
        return reader, writer, hashlib.sha256(der).digest()

    async def pair(self, code, wrong=False):
        reader, writer, fp = await self._open()
        proof = proto.pair_proof(code if not wrong else "00000000", fp)
        writer.write(proto.encode("J", {"t": "pair", "proof": proof, "device": "Fake Phone", "id": self.id,
                                        **({"platform": self.platform} if self.platform else {})}))
        await writer.drain()
        _, msg = await proto.read_frame(reader)
        writer.close()
        if msg.get("t") == "paired":
            self.token, self.fp = msg["token"], fp
        return msg

    async def connect(self, token=None):
        reader, writer, fp = await self._open()
        if self.fp and fp != self.fp:
            raise RuntimeError("certificate changed: refusing to talk")
        self.writer = writer
        extra = {k: v for k, v in (("platform", self.platform), ("push", self.push)) if v}
        writer.write(proto.encode("J", {"t": "hello", "id": self.id, "token": token or self.token, **extra}))
        await writer.drain()
        self.task = asyncio.create_task(self._loop(reader))
        self.mic_task = asyncio.create_task(self._mic())

    async def send(self, obj):
        self.writer.write(proto.encode("J", obj))
        await self.writer.drain()

    async def _loop(self, reader):
        try:
            while True:
                kind, msg = await proto.read_frame(reader)
                if kind == "A":
                    self.heard += msg
                    continue
                if kind == "S":                       # a voice sample for the settings screen
                    self.samples.append(bytes(msg))
                    continue
                if kind == "F":                       # a chunk of an app update
                    self.apk += bytes(msg)
                    continue
                t = msg["t"]
                self.events.append(t)
                if t == "toast":
                    self.toasts.append(msg.get("text", ""))
                elif t == "apk_begin":
                    self.apk, self.apk_info = b"", msg
                elif t == "apk_end":
                    self.apk_done.set()
                if t == "ping":
                    await self.send({"t": "pong"})
                elif t == "welcome":
                    self.welcome_msg = msg
                    self.welcome.set()
                elif t == "denied":
                    self.events.append("denied:" + msg.get("why", ""))
                    self.welcome.set()
                elif t == "state":
                    self.states.append(msg)
                elif t == "sample":
                    self.sample_msgs.append(msg)
                elif t == "ring":
                    self.rings.append(msg)
                    self.call = msg["call"]
                    self.ended.clear()
                    await asyncio.sleep(self.answer_delay)
                    await self.send({"t": "decline" if self.decline else "answer", "call": msg["call"]})
                elif t == "connected":
                    self.call = msg["call"]
                    self.ended.clear()
                    self.connected.set()
                elif t == "caption":
                    self.captions.append((msg["who"], msg["text"]))
                elif t == "phase" and msg["phase"] == "listening":
                    asyncio.get_running_loop().call_later(0.5, self._speak_next)
                elif t == "ended":
                    self.connected.clear()
                    self.ended.set()
        except (asyncio.IncompleteReadError, ConnectionError):
            self.ended.set()

    def _speak_next(self):
        if self.voice_lines:
            self.mic += self.voice_lines.pop(0)

    async def _mic(self):
        """Like a real phone: a 20 ms frame every 20 ms while a call is up (silence unless 'talking')."""
        loop = asyncio.get_running_loop()
        t0 = loop.time()
        n = 0
        while True:
            n += 1
            await asyncio.sleep(max(0, t0 + n * 0.02 - loop.time()))
            if not self.connected.is_set():
                continue
            frame = bytes(self.mic[:proto.FRAME_BYTES]).ljust(proto.FRAME_BYTES, b"\0")
            del self.mic[:proto.FRAME_BYTES]
            try:
                self.writer.write(proto.encode("A", frame))
            except Exception:
                return

    async def dial(self):
        self.ended.clear()
        await self.send({"t": "dial"})

    def close(self):
        for t in (getattr(self, "task", None), getattr(self, "mic_task", None)):
            if t:
                t.cancel()
        if self.writer:
            self.writer.close()
