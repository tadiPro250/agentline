"""The line daemon: owns the connection to your phone and every call on it.

  phone app  ══TLS (pinned cert)══►  daemon  ◄══local API══  MCP server / hooks / CLI
  (Android or iPhone)                 │ voices (TTS) · whisper (STT) · your agent (agents.py) · jobs

Runs on macOS, Windows and Linux; system.py, service.py and mdns.py hold the differences.
"""
import asyncio
import ipaddress
import itertools
import json
import os
import re
import secrets
import signal
import subprocess
import sys
import time
import uuid

from . import agents, appupdate, audio, config, proto, push, system

ALLOWED_NETS = [ipaddress.ip_network(n) for n in (
    "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "100.64.0.0/10", "127.0.0.0/8", "169.254.0.0/16")]


def log(*a):
    print(time.strftime("%Y-%m-%d %H:%M:%S"), *a, flush=True)


class PhoneError(Exception):
    pass


def _platform(msg):
    return "ios" if str(msg.get("platform", "")).lower() in ("ios", "iphone", "ipados") else "android"


class PhoneConn:
    def __init__(self, reader, writer, device):
        self.reader, self.writer, self.device = reader, writer, device
        self.lock = asyncio.Lock()
        self.alive = True
        self.via = "wifi"

    async def send(self, kind, payload):
        if not self.alive:
            return
        try:
            async with self.lock:
                self.writer.write(proto.encode(kind, payload))
                await self.writer.drain()
        except (ConnectionError, OSError):
            self.alive = False

    def close(self):
        self.alive = False
        try:
            self.writer.close()
        except Exception:
            pass


class Call:
    _ids = itertools.count(1)

    def __init__(self, direction, owner, subtitle=""):
        self.id = f"c{int(time.time())}-{next(self._ids)}"
        self.direction = direction          # "out" = the agent rang you, "in" = you rang it
        self.owner = owner                  # API client id, or "inbound"
        self.subtitle = subtitle
        self.state = "ringing"
        self.answered = asyncio.get_running_loop().create_future()
        self.ended = asyncio.Event()
        self.end_reason = None
        self.rx = asyncio.Queue(maxsize=3000)
        self.rx_bytes = 0                       # microphone audio received from the phone (for the log)
        self.listening = False
        self.done_talking = asyncio.Event()
        self.busy = False
        self.started = time.time()
        self.connected_at = None
        self.last_activity = time.time()
        self.transcript = []                # [{"who": "agent"|"you", "text": ...}]
        self.caller = None                  # the agent's name on this call


class Daemon:
    def __init__(self):
        self.cfg = config.load()
        self.cfg["log_dir"] = str(config.LOG_DIR)
        self.phone = None
        self.phone_up = asyncio.Event()     # set while a phone is connected (an iPhone woken by a push waits on it)
        self.call = None
        self._warming = False
        self.samples = {}                       # voice name -> rendered preview (PCM bytes), for the app's voice picker
        self.whisper = audio.Whisper(self.cfg)
        self.pairing = None                 # {"code", "expires", "fails"}
        self.mdns = None
        self.clients = itertools.count(1)
        self.fp = None
        self.api_token = None
        self.stop = None
        audio.configure(self.cfg)

    # ================= phone side =================
    async def handle_phone(self, reader, writer):
        peer = writer.get_extra_info("peername")[0]
        if not any(ipaddress.ip_address(peer) in n for n in ALLOWED_NETS):
            writer.close()
            return
        conn = None
        try:
            kind, msg = await asyncio.wait_for(proto.read_frame(reader), 15)
            if kind != "J":
                return
            if msg.get("t") == "pair":
                device = await self._pair(msg, writer)
                if not device:
                    return
            elif msg.get("t") == "hello":
                device = self._auth(msg)
                if not device:
                    writer.write(proto.encode("J", {"t": "denied", "why": "unknown device; pair again"}))
                    await writer.drain()
                    return
            else:
                return
            conn = PhoneConn(reader, writer, device)
            from . import tailnet
            # relayed links arrive via localhost; Tailscale peers come from 100.64.0.0/10
            conn.via = "relay" if peer.startswith("127.") else "tailnet" if tailnet.is_tailnet_peer(peer) else "wifi"
            if self.phone:
                self.phone.close()
            self.phone = conn
            self.phone_up.set()
            log(f"phone connected: {device['name']} via {conn.via} ({peer})")
            await conn.send("J", self._welcome())
            await self.push_state()
            beat = asyncio.create_task(self._heartbeat(conn))
            try:
                await self._phone_loop(conn)
            finally:
                beat.cancel()
        except (asyncio.IncompleteReadError, ConnectionError, asyncio.TimeoutError, ValueError, OSError):
            pass
        finally:
            if conn:
                conn.close()
                if self.phone is conn:
                    self.phone = None
                    self.phone_up.clear()
                    log("phone disconnected")
                    if self.call:
                        self.end_call("phone disconnected")
            else:
                writer.close()

    async def _pair(self, msg, writer):
        p = self.pairing
        ok = p and time.time() < p["expires"] and proto.pair_proof(p["code"], self.fp) == msg.get("proof")
        if not ok:
            if p:
                p["fails"] += 1
                if p["fails"] >= 5:
                    self.pairing = None
            writer.write(proto.encode("J", {"t": "denied", "why": "wrong or expired code"}))
            await writer.drain()
            return None
        self.pairing = None
        token = secrets.token_urlsafe(32)
        devices = proto.read_json(config.DEVICES_FILE, {})
        dev_id = msg.get("id") or uuid.uuid4().hex
        devices[dev_id] = {"id": dev_id, "name": msg.get("device", "phone")[:60],
                           "platform": _platform(msg), "token_hash": proto.token_hash(token), "paired_at": time.time()}
        proto.write_json(config.DEVICES_FILE, devices)
        from . import relay_client, tailnet
        writer.write(proto.encode("J", {"t": "paired", "token": token, "id": dev_id, "mac": self.cfg["name"],
                                        "agent": agents.name(self.cfg), "relay": relay_client.public_info(self.cfg),
                                        "tailnet": tailnet.public_info(self.cfg)}))
        await writer.drain()
        log("paired new device:", devices[dev_id]["name"])
        return devices[dev_id]

    def _auth(self, msg):
        import hmac
        devices = proto.read_json(config.DEVICES_FILE, {})
        dev = devices.get(msg.get("id", ""))
        if dev and hmac.compare_digest(dev["token_hash"], proto.token_hash(msg.get("token", ""))):
            changed = False
            if msg.get("platform") and dev.get("platform") != _platform(msg):
                dev["platform"], changed = _platform(msg), True
            if "push" in msg and dev.get("push") != msg.get("push"):       # iPhone: where to send incoming calls
                dev["push"], changed = msg.get("push"), True
            if changed:
                proto.write_json(config.DEVICES_FILE, devices)
            return dev
        return None

    def _save_push(self, dev_id, info):
        devices = proto.read_json(config.DEVICES_FILE, {})
        if dev_id in devices and devices[dev_id].get("push") != info:
            devices[dev_id]["push"] = info
            proto.write_json(config.DEVICES_FILE, devices)

    def _iphones_to_wake(self):
        """Paired iPhones that can be rung while their app is closed, most recently used first."""
        if not push.configured(self.cfg):
            return []
        devs = [d for d in proto.read_json(config.DEVICES_FILE, {}).values()
                if d.get("platform") == "ios" and (d.get("push") or {}).get("token")]
        return sorted(devs, key=lambda d: d.get("paired_at", 0), reverse=True)

    async def _wake_iphone(self, call):
        """Ring a closed iPhone app with a VoIP push, then wait for it to connect back (it rings meanwhile)."""
        devs = self._iphones_to_wake()
        if not devs:
            return False
        sent = []
        for d in devs:
            try:
                ok, why = await asyncio.to_thread(push.send, self.cfg, d["push"], {
                    "call": call.id, "caller": call.caller, "subtitle": call.subtitle})
            except OSError as e:
                ok, why = False, f"couldn't reach Apple: {e}"
            log(f"push to {d['name']}: {why}")
            if ok:
                sent.append(d)
            elif why in ("BadDeviceToken", "Unregistered", "DeviceTokenNotForTopic"):
                self._save_push(d["id"], None)                 # the app was deleted or reinstalled: forget it
        if not sent:
            return False
        try:
            await asyncio.wait_for(self.phone_up.wait(), self.cfg.get("push_wait", 25))
            return True
        except asyncio.TimeoutError:
            return False

    async def _heartbeat(self, conn):
        """The computer pings, not the phone: packets arriving wake a dozing phone, its own timers don't.
        Also keeps campus/NAT firewalls from silently dropping an idle connection."""
        while conn.alive:
            await asyncio.sleep(20)
            await conn.send("J", {"t": "ping"})

    def _welcome(self):
        from . import relay_client, system, tailnet
        android = not self.phone or self.phone.device.get("platform", "android") == "android"
        return {"t": "welcome", "mac": self.cfg["name"], "agent": agents.name(self.cfg), "away": config.away(),
                "v": proto.VERSION, "relay": relay_client.public_info(self.cfg), "os": system.NAME,
                "tailnet": tailnet.public_info(self.cfg), "app": appupdate.latest() if android else None}

    async def _phone_loop(self, conn):
        while True:
            # a healthy phone sends something (pong, audio) at least every ~20 s
            kind, msg = await asyncio.wait_for(proto.read_frame(conn.reader), 90)
            call = self.call
            if kind == "A":
                if call:
                    call.rx_bytes += len(msg)
                if call and call.state == "active" and call.listening:
                    try:
                        call.rx.put_nowait(msg)
                    except asyncio.QueueFull:
                        pass
                continue
            t = msg.get("t")
            if t == "ping":
                await conn.send("J", {"t": "pong"})
            elif t == "pong":
                pass
            elif t == "get_apk":
                asyncio.create_task(appupdate.send_apk(conn))
            elif t == "answer" and call and call.id == msg.get("call") and not call.answered.done():
                call.answered.set_result(True)
            elif t == "decline" and call and call.id == msg.get("call") and not call.answered.done():
                call.answered.set_result(False)
            elif t == "hangup" and call and call.id == msg.get("call"):
                self.end_call("you hung up")
            elif t == "done" and call and call.id == msg.get("call"):
                call.done_talking.set()
            elif t == "push":                                  # the iPhone's VoIP push token changed
                self._save_push(conn.device["id"], msg.get("push"))
            elif t == "dial":
                asyncio.create_task(self.inbound_call(msg.get("intent")))
            elif t == "away":
                config.set_away(bool(msg.get("on")))
                await self.push_state()
            elif t == "state_req":
                await self.push_state()
            elif t == "review_prs":
                from . import prs
                r = (await asyncio.to_thread(prs.start_batch, self.cfg, "requested from the app")
                     if self.cfg["prs"]["enabled"] else "Pull request reviews are off. Turn them on in Settings.")
                await conn.send("J", {"t": "toast", "text": r})
                await self.push_state()
            elif t == "set_voice":
                v = msg.get("voice") or None             # None = automatic (most natural installed)
                self.cfg["voice"] = v
                config.update(voice=v)
                await self.push_state()
            elif t == "voice_sample":
                asyncio.create_task(self.send_voice_sample(conn, msg.get("voice") or None))
            elif t == "set_prs":
                on = bool(msg.get("on"))
                self.cfg["prs"]["enabled"] = on
                config.update(prs={"enabled": on})
                await self.push_state()
            elif t == "delete_note":
                from . import notes
                notes.delete(str(msg.get("id")))
                await self.push_state()

    async def push_state(self):
        if not self.phone:
            return
        from . import brain, notes, prs, tasks
        calls = proto.read_json(config.CALLS_FILE, [])[-30:]
        await self.phone.send("J", {
            "t": "state", "away": config.away(), "mac": self.cfg["name"], "agent": agents.name(self.cfg),
            "tasks": tasks.recent(20), "prs": prs.summary(self.cfg),
            "calls": list(reversed(calls)), "notes": notes.recent(),
            "voice": {"current": audio.best_voice(self.cfg["voice"]), "auto": not self.cfg["voice"],
                      "options": audio.voices()[:40], "hint": audio.voice_hint()},
            "assistant": brain.available(self.cfg),
        })

    VOICE_SAMPLE = ("Hi, it's {agent}. I found three flights that fit your dates, and the cheapest one leaves at "
                    "nine fifteen. Want me to save them for you?")

    async def send_voice_sample(self, conn, voice):
        """Let the app audition a voice: render a short sample in it and send it as one 'S' frame (16 kHz PCM)."""
        name = audio.best_voice(voice)
        if self.call:
            await conn.send("J", {"t": "toast", "text": "Voice previews pause while you're on a call."})
            await conn.send("J", {"t": "sample", "voice": name, "ok": False})
            return
        try:
            if name not in self.samples:
                pcm = await asyncio.to_thread(audio.speak, self.VOICE_SAMPLE.format(agent=agents.name(self.cfg)), name, self.cfg.get("speech_rate"))
                self.samples[name] = (audio.silence(80) + pcm).tobytes()
            await conn.send("J", {"t": "sample", "voice": name, "ok": True})
            await conn.send("S", self.samples[name])
            if not self._warming:                       # they're auditioning: get the rest ready so each plays at once
                self._warming = True
                asyncio.create_task(self._warm_samples())
        except (OSError, subprocess.SubprocessError) as e:
            log("voice sample failed:", name, repr(e))
            await conn.send("J", {"t": "sample", "voice": name, "ok": False})

    async def _warm_samples(self):
        for v in audio.voices()[:12]:
            if self.call:                                # never compete with a live call for the CPU
                break
            if v["name"] not in self.samples:
                try:
                    pcm = await asyncio.to_thread(audio.speak, self.VOICE_SAMPLE.format(agent=agents.name(self.cfg)), v["name"], self.cfg.get("speech_rate"))
                    self.samples[v["name"]] = (audio.silence(80) + pcm).tobytes()
                except (OSError, subprocess.SubprocessError):
                    pass
        self._warming = False

    # ================= calls =================
    async def ring(self, owner, subtitle="", caller=None):
        if self.call:
            raise PhoneError("The line is busy with another call. Try again in a minute.")
        if not self.phone and not self._iphones_to_wake():
            raise PhoneError("Your phone isn't connected to the computer right now (app closed, off Wi-Fi, or asleep).")
        call = Call("out", owner, subtitle)
        call.caller = (caller or agents.name(self.cfg))[:40]
        self.call = call
        if not self.phone and not await self._wake_iphone(call):
            if self.call is call:
                self.call = None
            raise PhoneError("Your iPhone didn't connect after the push (no internet, or Focus/Do Not Disturb). "
                             "Open AgentLine on it once and try again.")
        if call.ended.is_set():
            raise PhoneError(f"The call ended ({call.end_reason}).")
        await self.phone.send("J", {"t": "ring", "call": call.id, "caller": call.caller,
                                    "subtitle": subtitle})
        try:
            answered = await asyncio.wait_for(asyncio.shield(call.answered), self.cfg["ring_timeout"])
        except asyncio.TimeoutError:
            self.end_call("no answer")
            raise PhoneError(f"No answer after {self.cfg['ring_timeout']} s.")
        if call.ended.is_set():
            raise PhoneError(f"The call ended ({call.end_reason}).")
        if not answered:
            self.end_call("declined")
            raise PhoneError("The user declined the call.")
        await self._connect(call)
        return call

    async def _connect(self, call):
        call.state = "active"
        call.connected_at = time.time()
        call.last_activity = time.time()
        await self.phone.send("J", {"t": "connected", "call": call.id})
        await asyncio.sleep(0.35)   # let the phone open its audio path

    def end_call(self, reason):
        call = self.call
        if not call or call.ended.is_set():
            return
        call.end_reason = reason
        call.state = "ended"
        call.ended.set()
        if not call.answered.done():
            call.answered.set_result(False)
        self.call = None
        if self.phone:
            asyncio.create_task(self.phone.send("J", {"t": "ended", "call": call.id, "reason": reason}))
        self._log_call(call)
        log(f"call {call.id} ended: {reason} (heard {call.rx_bytes / 32000:.1f} s of phone audio)")
        asyncio.create_task(self.push_state())

    def _log_call(self, call):
        calls = proto.read_json(config.CALLS_FILE, [])
        calls.append({
            "id": call.id, "dir": call.direction, "subtitle": call.subtitle, "at": call.started,
            "caller": call.caller or agents.name(self.cfg),
            "secs": int(time.time() - call.connected_at) if call.connected_at else 0,
            "answered": call.connected_at is not None, "reason": call.end_reason,
            "transcript": call.transcript[-12:],
        })
        proto.write_json(config.CALLS_FILE, calls[-50:])

    async def caption(self, call, who, text):
        call.transcript.append({"who": who, "text": text})
        if self.phone:
            await self.phone.send("J", {"t": "caption", "call": call.id, "who": who, "text": text})

    async def phase(self, call, phase):
        if self.phone:
            await self.phone.send("J", {"t": "phase", "call": call.id, "phase": phase})

    async def say(self, call, text, listen=True):
        """Speak `text`; if listen, return what the user said ('' = nothing). Raises PhoneError if the call drops."""
        if call.ended.is_set():
            raise PhoneError(f"The call has ended ({call.end_reason}).")
        call.busy = True
        call.last_activity = time.time()
        try:
            await self.caption(call, "agent", text)
            await self.phase(call, "speaking")
            await self._speak(call, text, chime=listen and self.cfg.get("turn_tone", True))
            if call.ended.is_set():
                raise PhoneError(f"The user hung up while you were speaking ({call.end_reason}).")
            if not listen:
                return None
            pcm = await self._listen(call)
            await self.phase(call, "thinking")
            reply = await asyncio.to_thread(self.whisper.transcribe, pcm, self._hints(text)) if pcm is not None else ""
            if reply:
                await self.caption(call, "you", reply)
            if call.ended.is_set() and not reply:
                raise PhoneError("The user hung up without replying.")
            return reply
        finally:
            call.busy = False
            call.last_activity = time.time()

    def _hints(self, said):
        """Words the caller is likely to say: their project names, then what the agent just asked."""
        from . import tasks
        names = sorted(tasks.discover_projects(self.cfg))[:40]
        spoken = ", ".join(re.sub(r"[-_]+", " ", re.sub(r"(?<=[a-z])(?=[A-Z])", " ", n)) for n in names)
        return f"{spoken}. {said}" if spoken else said

    async def _speak(self, call, text, chime):
        """Voice `text` sentence by sentence: the next part renders while the current one plays."""
        parts = audio.chunks(text)
        render = lambda i: asyncio.to_thread(audio.speak, parts[i], self.cfg["voice"], self.cfg.get("speech_rate"),
                                             chime and i == len(parts) - 1)
        nxt = asyncio.ensure_future(render(0))
        try:
            for i in range(len(parts)):
                samples = await nxt
                if i == 0:
                    samples = audio.silence(120) + samples
                nxt = asyncio.ensure_future(render(i + 1)) if i + 1 < len(parts) else None
                await self._stream(call, samples, drain=nxt is None)   # no gap between sentences
                if call.ended.is_set():
                    return
        finally:
            if nxt and not nxt.done():
                nxt.cancel()

    async def _stream(self, call, samples, drain=True):
        data = samples.tobytes()
        loop = asyncio.get_running_loop()
        t0 = loop.time()
        n = 0
        for i in range(0, len(data), proto.FRAME_BYTES):
            if call.ended.is_set() or not self.phone:
                return
            frame = data[i:i + proto.FRAME_BYTES]
            if len(frame) < proto.FRAME_BYTES:
                frame += bytes(proto.FRAME_BYTES - len(frame))
            await self.phone.send("A", frame)
            n += 1
            ahead = t0 + n * 0.02 - loop.time() - 0.12      # keep ~120 ms queued on the phone
            if ahead > 0:
                await asyncio.sleep(ahead)
        rest = t0 + n * 0.02 - loop.time()                    # wait until it has actually been heard
        if drain and rest > 0:
            await asyncio.sleep(rest)

    async def _listen(self, call):
        while not call.rx.empty():
            call.rx.get_nowait()
        call.done_talking.clear()
        call.listening = True
        await self.phase(call, "listening")
        vad = audio.VAD()
        pcm = bytearray()
        c = self.cfg
        t_start = time.time()
        try:
            while not (call.ended.is_set() or call.done_talking.is_set()):
                try:
                    frame = await asyncio.wait_for(call.rx.get(), 0.25)
                    pcm += frame
                    vad.feed(frame)
                except asyncio.TimeoutError:
                    pass
                elapsed = time.time() - t_start
                if vad.started and vad.silent_ms >= c["reply_end_silence"] * 1000:
                    break
                if not vad.started and elapsed >= c["reply_start_timeout"]:
                    break
                if elapsed >= c["reply_max"]:
                    break
        finally:
            call.listening = False
        if not (vad.started or call.done_talking.is_set()) or len(pcm) < proto.FRAME_BYTES * 10:
            return None
        import array
        a = array.array("h")
        a.frombytes(bytes(pcm[:len(pcm) - len(pcm) % 2]))
        return a

    async def hangup(self, call, goodbye=None):
        if goodbye and not call.ended.is_set():
            try:
                await self.say(call, goodbye, listen=False)
            except PhoneError:
                pass
        if self.call is call:
            self.end_call("finished")

    async def inbound_call(self, intent=None):
        if self.call:
            if self.phone:
                await self.phone.send("J", {"t": "busy"})
            return
        call = Call("in", "inbound", f"You called {agents.name(self.cfg)}")
        self.call = call
        call.answered.set_result(True)
        await self._connect(call)
        from . import inbound
        try:
            await inbound.converse(self, call, intent)
        except PhoneError as e:
            log("inbound call:", e)
        except Exception as e:  # never leave the line hanging on a bug
            log("inbound call crashed:", repr(e))
            if not call.ended.is_set():
                try:
                    await self.say(call, "Sorry, something went wrong on my side. Please try again.", listen=False)
                except PhoneError:
                    pass
        finally:
            if self.call is call:
                self.end_call("finished")

    # ================= local API =================
    async def handle_api(self, reader, writer):
        client = f"api{next(self.clients)}"
        try:
            while True:
                line = await reader.readline()
                if not line:
                    break
                try:
                    req = json.loads(line)
                    if self.api_token and not secrets.compare_digest(str(req.pop("token", "")).encode(),
                                                                     self.api_token.encode()):
                        writer.write(b'{"ok": false, "error": "bad API token"}\n')
                        await writer.drain()
                        break
                    resp = await self.api(client, req)
                except PhoneError as e:
                    resp = {"ok": False, "error": str(e)}
                except Exception as e:
                    log("api error:", repr(e))
                    resp = {"ok": False, "error": f"internal error: {e}"}
                writer.write(json.dumps(resp).encode() + b"\n")
                await writer.drain()
        except (ConnectionError, OSError):
            pass
        finally:
            call = self.call
            if call and call.owner == client and not call.ended.is_set():   # the session went away mid-call
                await self.hangup(call, "Sorry, I have to go now. Bye.")
            writer.close()

    def _owned(self, client):
        call = self.call
        if not call or call.owner != client or call.state != "active":
            raise PhoneError("No call is open from this session." + (
                f" (Last call ended.)" if not call else ""))
        return call

    async def api(self, client, req):
        op = req.get("op")
        if op == "status":
            from . import relay_client
            return {"ok": True, "away": config.away(), "phone_connected": bool(self.phone),
                    "device": self.phone.device["name"] if self.phone else None,
                    "via": self.phone.via if self.phone else None,
                    "call_open": bool(self.call), "mac": self.cfg["name"],
                    "relay": relay_client.STATE["state"]}
        if op == "ring":
            await self.ring(client, req.get("subtitle", ""), req.get("caller"))
            return {"ok": True}
        if op == "say":
            reply = await self.say(self._owned(client), req["text"], req.get("listen", True))
            return {"ok": True, "reply": reply}
        if op == "hangup":
            call = self.call
            if call and call.owner == client:
                await self.hangup(call, req.get("goodbye"))
            return {"ok": True}
        if op == "away":
            config.set_away(bool(req.get("on")))
            await self.push_state()
            return {"ok": True, "away": config.away()}
        if op == "pair":
            code = f"{secrets.randbelow(10 ** 8):08d}"
            self.pairing = {"code": code, "expires": time.time() + 300, "fails": 0}
            return {"ok": True, "code": code, "safety": proto.safety_words(self.fp), "port": self.cfg["port"],
                    "expires_in": 300}
        if op == "devices":
            return {"ok": True, "devices": list(proto.read_json(config.DEVICES_FILE, {}).values())}
        if op == "unpair":
            devices = proto.read_json(config.DEVICES_FILE, {})
            devices.pop(req.get("id"), None)
            proto.write_json(config.DEVICES_FILE, devices)
            if self.phone and self.phone.device["id"] == req.get("id"):
                self.phone.close()
            return {"ok": True}
        if op == "note":
            from . import notes
            note = notes.add(req.get("title", ""), req.get("body", ""), req.get("source", "job"))
            await self.push_state()
            if self.phone:
                await self.phone.send("J", {"t": "saved", "id": note["id"], "title": note["title"]})
            return {"ok": True, "id": note["id"]}
        if op == "check_updates":
            try:
                info, got = await self.check_updates()
            except (OSError, ValueError) as e:
                return {"ok": False, "error": f"couldn't check for updates: {e}"}
            from . import appupdate
            return {"ok": True, "latest": info["latest"], "current": info["current"],
                    "mac_outdated": info["mac_outdated"], "app_downloaded": got, "offering": appupdate.latest()}
        if op == "state_changed":
            await self.push_state()
            return {"ok": True}
        if op == "shutdown":                        # `agentline` restarting us; the service manager starts us again
            asyncio.get_running_loop().call_later(0.2, self.stop.set)
            return {"ok": True}
        raise PhoneError(f"unknown op {op!r}")

    # ================= housekeeping =================
    async def watchdog(self):
        while True:
            await asyncio.sleep(5)
            call = self.call
            if call and call.state == "active" and call.owner != "inbound" and not call.busy \
                    and time.time() - call.last_activity > self.cfg["hold_timeout"]:
                await self.hangup(call, "Sorry, I have to drop off. I'll call back if I need anything else. Bye.")

    async def background_jobs(self):
        from . import prs, tasks
        tick, last_prs = 0, 0.0
        while True:
            try:
                changed, finished = await asyncio.to_thread(tasks.refresh, self.cfg)
                for t in finished:
                    await self._job_finished(t)
                if time.time() - last_prs >= self.cfg["prs"]["poll_minutes"] * 60 and self.cfg["prs"]["enabled"]:
                    last_prs = time.time()
                    changed = await asyncio.to_thread(prs.poll_and_maybe_batch, self.cfg) or changed
                if changed:
                    await self.push_state()
            except Exception as e:
                log("background job error:", repr(e))
            tick += 1
            await asyncio.sleep(10 if tasks.headless_running() else 30)

    async def check_updates(self):
        """Ask GitHub for the latest release; fetch a newer phone app and offer it; tell the phone if the computer is behind."""
        from . import updates
        info, got = await asyncio.to_thread(updates.run, self.cfg)
        if got:
            log(f"phone app {got} downloaded from the latest release; offering it to the phone")
            if self.phone:
                await self.phone.send("J", self._welcome())          # the app shows its update card
                await self.phone.send("J", {"t": "toast", "text": f"AgentLine app {got} is ready to install"})
        if updates.should_notify_mac(info):
            log(f"AgentLine {info['latest']} is out (this computer runs {info['current']}): run `agentline update`")
            if self.phone:
                await self.phone.send("J", {"t": "toast", "text": f"AgentLine {info['latest']} is out. "
                                                                  "On your computer, run: agentline update"})
        return info, got

    async def update_loop(self):
        await asyncio.sleep(60)
        while True:
            if (self.cfg.get("updates") or {}).get("check", True):
                try:
                    await self.check_updates()
                except Exception as e:                 # offline, rate-limited, GitHub down: try again later
                    log("update check failed:", repr(e))
            await asyncio.sleep(12 * 3600)

    async def _job_finished(self, t):
        """A headless job ended. Its agent normally phones you itself; make sure the result reaches the app anyway."""
        from . import notes
        title = (t.get("title") or "Job").lstrip("☎ ").strip()
        saved = [n for n in notes._load() if n.get("at", 0) >= t["started"]]
        if t.get("result") and not saved:
            head = "Finished" if t["state"] == "done" else "Stopped"
            notes.add(f"{head}: {title}"[:80], t["result"], "job")
        log(f"job {t['id']} {t['state']}: {title}")
        if self.phone:
            await self.phone.send("J", {"t": "toast", "text": f"{title}: {'done' if t['state'] == 'done' else 'stopped'}"})
        await self.push_state()

    def start_mdns(self):
        from . import mdns
        try:
            self.mdns = mdns.advertise(self.cfg["name"], proto.SERVICE_TYPE, self.cfg["port"],
                                       {"v": str(proto.VERSION), "fp": self.fp.hex()[:16]})
        except Exception as e:
            log("network discovery unavailable:", repr(e))
        if not self.mdns:
            log("network discovery off (the app can still pair by address; see README for avahi/zeroconf)")

    async def run(self):
        config.LOG_DIR.mkdir(parents=True, exist_ok=True)
        ctx = proto.server_context()
        self.fp = proto.fingerprint()
        await asyncio.to_thread(self.whisper.start)
        log("speech-to-text:", "whisper-server" if self.whisper.proc else "whisper-cli",
            os.path.basename(self.cfg["whisper_model"]), "| voice:", audio.best_voice(self.cfg["voice"]))
        phone_srv = await asyncio.start_server(self.handle_phone, "0.0.0.0", self.cfg["port"], ssl=ctx)
        if proto.api_over_tcp():
            self.api_token = secrets.token_urlsafe(32)
            api_srv = await asyncio.start_server(self.handle_api, "127.0.0.1", 0)
            port = api_srv.sockets[0].getsockname()[1]
            proto.write_json(proto.API_FILE, {"port": port, "token": self.api_token, "pid": os.getpid()})
        else:
            proto.SOCK.unlink(missing_ok=True)
            api_srv = await asyncio.start_unix_server(self.handle_api, path=str(proto.SOCK))
            os.chmod(proto.SOCK, 0o600)
        self.start_mdns()
        log(f"line daemon up on {system.NAME}: tls/{self.cfg['port']} as '{self.cfg['name']}', "
            f"safety {proto.safety_words(self.fp)}")
        stop = self.stop = asyncio.Event()
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGTERM, signal.SIGINT):
            try:
                loop.add_signal_handler(sig, stop.set)
            except (NotImplementedError, RuntimeError, ValueError):     # Windows: Ctrl+C / the "shutdown" op
                pass
        from . import relay_client
        jobs = [asyncio.create_task(self.watchdog()), asyncio.create_task(self.background_jobs()),
                asyncio.create_task(self.update_loop()),
                asyncio.create_task(relay_client.run(log))]
        await stop.wait()
        for j in jobs:
            j.cancel()
        if self.call:
            self.end_call("computer line shutting down")
        phone_srv.close()
        api_srv.close()
        if self.mdns:
            self.mdns.stop()
        self.whisper.stop()
        if proto.api_over_tcp():
            proto.API_FILE.unlink(missing_ok=True)
        else:
            proto.SOCK.unlink(missing_ok=True)


def main():
    try:
        asyncio.run(Daemon().run())
    except KeyboardInterrupt:
        sys.exit(0)
