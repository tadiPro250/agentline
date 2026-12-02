"""Speech in and out, all on-device: macOS `say` for TTS, whisper.cpp for STT. 16 kHz wideband throughout."""
import array
import json
import math
import re
import socket
import subprocess
import tempfile
import time
import urllib.request
import uuid
import wave
from pathlib import Path

RATE = 16000
FRAME = RATE // 50   # 20 ms


def _write_wav(path, samples, rate=RATE):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(samples.tobytes())


def _read_wav(path):
    with wave.open(str(path), "rb") as w:
        assert w.getsampwidth() == 2 and w.getnchannels() == 1, "expected mono 16-bit"
        a = array.array("h")
        a.frombytes(w.readframes(w.getnframes()))
        return a, w.getframerate()


def tone(freq=880, ms=160, vol=0.18, rate=RATE):
    n = rate * ms // 1000
    fade = rate * 12 // 1000
    return array.array("h", (int(32767 * vol * min(1.0, i / fade, (n - i) / fade) *
                                 math.sin(2 * math.pi * freq * i / rate)) for i in range(n)))


def chime(rate=RATE):
    """A soft two-note 'your turn' cue: quieter and rounder than a beep."""
    return tone(660, 90, 0.07, rate) + silence(30, rate) + tone(880, 120, 0.06, rate)


def silence(ms, rate=RATE):
    return array.array("h", bytes(2 * rate * ms // 1000))


# ---------- text to speech ----------
_VOICE_CACHE = {}


LOCALE_ORDER = ("en_US", "en_GB", "en_AU", "en_IE", "en_IN", "en_ZA")
QUALITY_RANK = {"siri": 0, "premium": 1, "enhanced": 2, "standard": 3}
# Novelty and 1980s-style voices: never what you want on a call.
NOVELTY = {"Albert", "Bad News", "Bahh", "Bells", "Boing", "Bubbles", "Cellos", "Wobble", "Fred", "Good News",
           "Jester", "Junior", "Kathy", "Organ", "Superstar", "Ralph", "Trinoids", "Whisper", "Zarvox",
           "Eddy", "Flo", "Grandma", "Grandpa", "Reed", "Rocko", "Sandy", "Shelley"}


def voices():
    """Installed English voices worth using on a call, most natural first: [{"name", "locale", "quality"}].

    `name` is what `say -v` accepts; when a voice is installed in several qualities, `say` uses the best one.
    Voices downloaded in System Settings → Accessibility → Spoken Content (Siri, Premium, Enhanced) sound far
    more like a person than the built-in compact ones.
    """
    if "list" not in _VOICE_CACHE:
        out = subprocess.run(["say", "-v", "?"], capture_output=True, text=True).stdout
        best = {}
        for line in out.splitlines():
            m = re.match(r"(.+?)\s+([a-z]{2}_[A-Z]{2})\s+#\s*(.*)", line)
            if not m or not m.group(2).startswith("en_"):
                continue
            full, loc, sample = m.group(1).strip(), m.group(2), m.group(3)
            if "(Premium)" in full:
                name, q = full, "premium"
            elif "(Enhanced)" in full:
                name, q = full, "enhanced"
            else:
                name, q = full.split(" (")[0], "siri" if "Siri" in sample else "standard"
            if name in NOVELTY:
                continue
            if name not in best or QUALITY_RANK[q] < QUALITY_RANK[best[name]["quality"]]:
                best[name] = {"name": name, "locale": loc, "quality": q}
        rank = lambda v: (QUALITY_RANK[v["quality"]],
                          LOCALE_ORDER.index(v["locale"]) if v["locale"] in LOCALE_ORDER else 9, v["name"])
        _VOICE_CACHE["list"] = sorted(best.values(), key=rank)
    return _VOICE_CACHE["list"]


def best_voice(preferred=None):
    """The preferred voice if it's installed, else the most natural installed English voice."""
    vs = voices()
    if preferred:
        for v in vs:
            if v["name"] == preferred or v["name"].split(" (")[0] == preferred:
                return v["name"]
    for v in vs:
        if v["quality"] != "standard":
            return v["name"]
    names = {v["name"] for v in vs}
    return next((n for n in ("Samantha", "Daniel", "Karen", "Moira") if n in names), vs[0]["name"] if vs else None)


def speak(text, voice=None, rate=None, beep=False):
    """Render `text` to 16 kHz mono samples, optionally ending with a soft 'your turn' chime."""
    with tempfile.TemporaryDirectory() as td:
        raw = Path(td) / "say.wav"
        cmd = ["say", "-o", str(raw), "--file-format=WAVE", f"--data-format=LEI16@{RATE}"]
        if rate:
            cmd += ["-r", str(rate)]
        v = best_voice(voice)
        if v:
            cmd += ["-v", v]
        subprocess.run(cmd + ["--", text], check=True, capture_output=True)
        speech, sr = _read_wav(raw)
    assert sr == RATE, sr
    out = speech
    if beep:
        out += silence(180) + chime()
    return out


def speak_to_wav(text, path, voice=None, rate=None, beep=True):
    s = silence(150) + speak(text, voice, rate, beep)
    _write_wav(path, s)
    return len(s) / RATE


def chunks(text, max_len=260):
    """Split speech so the voice can start early: the first sentence alone, then the rest in larger groups."""
    parts = [p.strip() for p in re.split(r"(?<=[.!?…])\s+(?=[A-Z0-9\"'(])", text.strip()) if p.strip()]
    out = []
    for p in parts:
        if len(out) >= 2 and len(out[-1]) + 1 + len(p) <= max_len:
            out[-1] += " " + p
        else:
            out.append(p)
    return out or [text]


# ---------- voice activity ----------
class VAD:
    """Decides when the caller has finished talking. Energy-based with an adaptive noise floor."""

    def __init__(self):
        self.noise = 150.0
        self.voiced_ms = 0
        self.silent_ms = 0
        self.heard_ms = 0
        self.started = False
        self.pending = b""

    def feed(self, pcm):
        self.pending += pcm
        n = len(self.pending) - len(self.pending) % (FRAME * 2)
        chunk, self.pending = self.pending[:n], self.pending[n:]
        samples = array.array("h")
        samples.frombytes(chunk)
        for i in range(0, len(samples), FRAME):
            frame = samples[i:i + FRAME]
            rms = math.sqrt(sum(s * s for s in frame) / len(frame))
            self.heard_ms += 20
            if rms > max(450.0, self.noise * 3.0):
                self.voiced_ms += 20
                self.silent_ms = 0
                if self.voiced_ms >= 250:
                    self.started = True
            else:
                self.noise = 0.95 * self.noise + 0.05 * rms
                self.silent_ms += 20
                if not self.started:
                    self.voiced_ms = max(0, self.voiced_ms - 20)


# ---------- speech to text ----------
_JUNK = re.compile(r"\[(BLANK_AUDIO|MUSIC|NOISE|SOUND|INAUDIBLE)[^\]]*\]|\((?:silence|music|noise|inaudible)[^)]*\)"
                   r"|\[[^\]]*\]", re.I)


def clean(text):
    text = _JUNK.sub("", text)
    return re.sub(r"\s+", " ", text).strip()


class Whisper:
    """whisper.cpp kept warm in a local whisper-server (127.0.0.1 only); falls back to whisper-cli."""

    def __init__(self, cfg):
        self.cfg = cfg
        self.proc = None
        self.port = None

    def start(self):
        if not Path(self.cfg["whisper_server_bin"]).exists():
            return
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        self.port = s.getsockname()[1]
        s.close()
        log = open(Path(self.cfg.get("log_dir", "/tmp")) / "whisper-server.log", "w")
        self.proc = subprocess.Popen([self.cfg["whisper_server_bin"], "-m", self.cfg["whisper_model"], "--host",
                                      "127.0.0.1", "--port", str(self.port), "-l", "en", "-nt"],
                                     stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)
        for _ in range(100):
            try:
                socket.create_connection(("127.0.0.1", self.port), timeout=0.2).close()
                return
            except OSError:
                if self.proc.poll() is not None:
                    self.proc = None
                    return
                time.sleep(0.1)

    def stop(self):
        if self.proc:
            self.proc.terminate()
            self.proc = None

    def transcribe(self, samples, prompt=None):
        if len(samples) < RATE // 3:
            return ""
        prompt = " ".join(p for p in (self.cfg.get("vocabulary"), prompt) if p)[-700:]
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "in.wav"
            _write_wav(p, samples)
            if self.proc and self.proc.poll() is None:
                try:
                    return clean(self._server(p, prompt))
                except OSError:
                    pass
            cmd = [self.cfg["whisper_bin"], "-m", self.cfg["whisper_model"], "-f", str(p), "-nt", "-np", "-l", "en"]
            if prompt:
                cmd += ["--prompt", prompt]
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
            return clean(r.stdout)

    def _server(self, wav_path, prompt):
        boundary = uuid.uuid4().hex
        parts = []
        for name, value in (("response_format", "json"), ("temperature", "0.0"), ("prompt", prompt or "")):
            parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode())
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="a.wav"\r\n'
                     f"Content-Type: audio/wav\r\n\r\n".encode() + Path(wav_path).read_bytes() + b"\r\n")
        parts.append(f"--{boundary}--\r\n".encode())
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}/inference", data=b"".join(parts),
                                     headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
        with urllib.request.urlopen(req, timeout=120) as r:
            return json.loads(r.read()).get("text", "")
