"""Speech in and out, all on this computer. 16 kHz wideband throughout.

Text to speech (pick with "tts" in config.json; "auto" chooses per OS):
  say     macOS voices (Siri, Premium and Enhanced voices sound the most natural)
  sapi    Windows voices, through a small PowerShell helper that stays running (System.Speech)
  espeak  espeak-ng on Linux (robotic but everywhere: apt install espeak-ng)
  piper   Piper neural voices on any OS: set "piper": {"model": "/path/en_US-lessac-medium.onnx"}
Speech to text: whisper.cpp (whisper-server kept warm, whisper-cli as the fallback).
"""
import array
import json
import math
import os
import re
import shutil
import socket
import subprocess
import tempfile
import threading
import time
import urllib.request
import uuid
import wave
from pathlib import Path

from . import system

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


def resample(samples, src, dst=RATE):
    """Linear-interpolation resampling of 16-bit mono samples (speech only, so this is plenty)."""
    if src == dst or not samples:
        return samples
    n = int(len(samples) * dst / src)
    step = src / dst
    out = array.array("h", bytes(2 * n))
    last = len(samples) - 1
    for i in range(n):
        x = i * step
        j = int(x)
        f = x - j
        a = samples[j]
        b = samples[j + 1] if j < last else a
        out[i] = int(a + (b - a) * f)
    return out


# ---------- text to speech ----------
_VOICE_CACHE = {}
_ENGINE = {"cfg": {}, "name": None}


def configure(cfg):
    """Use these settings ("tts", "piper", "espeak_bin") from now on."""
    _ENGINE["cfg"], _ENGINE["name"] = cfg or {}, None
    _VOICE_CACHE.clear()


def _piper():
    p = _ENGINE["cfg"].get("piper") or {}
    model = p.get("model")
    exe = p.get("bin") or system.which("piper")
    return (exe, model) if exe and model and Path(model).exists() else (None, None)


def _espeak():
    return _ENGINE["cfg"].get("espeak_bin") or system.which("espeak-ng") or system.which("espeak")


def engine():
    """say | sapi | espeak | piper"""
    if not _ENGINE["name"]:
        want = (_ENGINE["cfg"].get("tts") or "auto").lower()
        if want == "auto":
            want = ("piper" if _piper()[0] else "say" if system.IS_MAC else "sapi" if system.IS_WIN
                    else "espeak")
        _ENGINE["name"] = want
    return _ENGINE["name"]


def voice_hint():
    """Where to get a more natural voice on this computer ("" when it already has one, e.g. Piper)."""
    e = engine()
    if e == "say":
        return ("For a far more natural voice, download one on your Mac: System Settings → Accessibility → "
                "Spoken Content → System Voice → Manage Voices… (any Siri, Premium or Enhanced English voice).")
    if e == "sapi":
        return ("More voices: on your PC, Settings → Time & language → Speech → Add voices. For a far more natural "
                "voice, set up a Piper voice (AgentLine README → Voices).")
    if e == "espeak":
        return ("espeak-ng sounds robotic: for a natural voice, set up a Piper voice on your computer "
                "(AgentLine README → Voices).")
    return ""


LOCALE_ORDER = ("en_US", "en_GB", "en_AU", "en_IE", "en_IN", "en_ZA")
QUALITY_RANK = {"siri": 0, "premium": 1, "enhanced": 2, "standard": 3}
# Novelty and 1980s-style voices: never what you want on a call.
NOVELTY = {"Albert", "Bad News", "Bahh", "Bells", "Boing", "Bubbles", "Cellos", "Wobble", "Fred", "Good News",
           "Jester", "Junior", "Kathy", "Organ", "Superstar", "Ralph", "Trinoids", "Whisper", "Zarvox",
           "Eddy", "Flo", "Grandma", "Grandpa", "Reed", "Rocko", "Sandy", "Shelley"}


def voices():
    """Installed English voices worth using on a call, most natural first: [{"name", "locale", "quality"}]."""
    if "list" not in _VOICE_CACHE:
        e = engine()
        try:
            _VOICE_CACHE["list"] = (_say_voices() if e == "say" else _sapi_voices() if e == "sapi"
                                    else _piper_voices() if e == "piper" else _espeak_voices())
        except (OSError, subprocess.SubprocessError, ValueError):
            _VOICE_CACHE["list"] = []
    return _VOICE_CACHE["list"]


def _say_voices():
    """macOS voices.

    `name` is what `say -v` accepts; when a voice is installed in several qualities, `say` uses the best one.
    Voices downloaded in System Settings → Accessibility → Spoken Content (Siri, Premium, Enhanced) sound far
    more like a person than the built-in compact ones.
    """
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
    return sorted(best.values(), key=_rank)


def _rank(v):
    return (QUALITY_RANK.get(v["quality"], 9), LOCALE_ORDER.index(v["locale"]) if v["locale"] in LOCALE_ORDER else 9,
            v["name"])


def _espeak_voices():
    exe = _espeak()
    if not exe:
        return []
    out = subprocess.run([exe, "--voices=en"], capture_output=True, text=True, timeout=10).stdout
    vs = []
    for line in out.splitlines()[1:]:
        cols = line.split()
        if len(cols) >= 4 and cols[1].startswith("en"):
            loc = cols[1].replace("-", "_")
            loc = loc[:3] + loc[3:].upper() if len(loc) > 3 else loc
            vs.append({"name": cols[1], "locale": loc, "quality": "standard"})
    return sorted(vs, key=_rank)


def _piper_voices():
    exe, model = _piper()
    return [{"name": Path(model).stem, "locale": Path(model).stem.split("-")[0], "quality": "premium"}] if exe else []


# Windows: one PowerShell process renders every sentence (starting PowerShell takes ~0.5 s each time).
_SAPI_PS1 = r"""
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Speech
$out = [Console]::Out
while ($true) {
  $line = [Console]::In.ReadLine()
  if ($line -eq $null) { break }
  try {
    $req = $line | ConvertFrom-Json
    $s = New-Object System.Speech.Synthesis.SpeechSynthesizer
    if ($req.op -eq 'voices') {
      $list = @($s.GetInstalledVoices() | Where-Object { $_.Enabled } |
                ForEach-Object { @{ name = $_.VoiceInfo.Name; locale = $_.VoiceInfo.Culture.Name } })
      $out.WriteLine((ConvertTo-Json -Compress -Depth 4 -InputObject @{ ok = $true; voices = $list }))
    } else {
      if ($req.voice) { $s.SelectVoice([string]$req.voice) }
      $s.Rate = [int]$req.rate
      $fmt = New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo(16000,
               [System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen, [System.Speech.AudioFormat.AudioChannel]::Mono)
      $s.SetOutputToWaveFile([string]$req.out, $fmt)
      $s.Speak([string]$req.text)
      $out.WriteLine('{"ok":true}')
    }
    $s.Dispose()
  } catch {
    $out.WriteLine((ConvertTo-Json -Compress -InputObject @{ ok = $false; error = $_.Exception.Message }))
  }
  $out.Flush()
}
"""
_SAPI = {"proc": None, "lock": threading.Lock()}


def _sapi(req):
    from . import config
    with _SAPI["lock"]:
        p = _SAPI["proc"]
        if not p or p.poll() is not None:
            script = config.HOME / "sapi.ps1"
            script.parent.mkdir(parents=True, exist_ok=True)
            script.write_text(_SAPI_PS1, encoding="utf-8")
            p = _SAPI["proc"] = subprocess.Popen(
                ["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(script)],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
                encoding="utf-8", errors="replace", bufsize=1, **system.no_window())
        p.stdin.write(json.dumps(req) + "\n")            # ASCII-only JSON: no code page trouble
        p.stdin.flush()
        line = p.stdout.readline()
    if not line:
        _SAPI["proc"] = None
        raise OSError("the Windows speech helper stopped")
    r = json.loads(line)
    if not r.get("ok"):
        raise OSError("Windows speech: " + str(r.get("error")))
    return r


def _sapi_voices():
    vs = _sapi({"op": "voices"}).get("voices") or []
    vs = [vs] if isinstance(vs, dict) else vs
    out = [{"name": v["name"], "locale": str(v.get("locale", "")).replace("-", "_"), "quality": "standard"}
           for v in vs if str(v.get("locale", "")).startswith("en")]
    return sorted(out, key=_rank)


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
    return next((n for n in ("Samantha", "Daniel", "Karen", "Moira", "Microsoft Zira Desktop", "en-us") if n in names),
                vs[0]["name"] if vs else None)


def _render(text, voice, rate, path):
    """Write `text` as a mono 16-bit WAV at `path` with the current engine; returns nothing."""
    e = engine()
    v = best_voice(voice)
    if e == "say":
        cmd = ["say", "-o", str(path), "--file-format=WAVE", f"--data-format=LEI16@{RATE}"]
        cmd += (["-r", str(rate)] if rate else []) + (["-v", v] if v else [])
        subprocess.run(cmd + ["--", text], check=True, capture_output=True)
    elif e == "sapi":
        sapi_rate = max(-10, min(10, round((int(rate) - 175) / 15))) if rate else 0
        _sapi({"op": "speak", "text": text, "voice": v, "rate": sapi_rate, "out": str(path)})
    elif e == "piper":
        exe, model = _piper()
        if not exe:
            raise OSError("piper isn't set up: see \"piper\" in config.json")
        args = [exe, "--model", model, "--output_file", str(path)]
        if rate:
            args += ["--length_scale", f"{max(0.5, min(2.0, 175 / int(rate))):.2f}"]
        subprocess.run(args, input=text.encode(), check=True, capture_output=True, **system.no_window())
    else:
        exe = _espeak()
        if not exe:
            raise OSError("no text-to-speech engine: install espeak-ng (or set up piper)")
        args = [exe, "-v", v or "en-us", "-s", str(int(rate) if rate else 165), "-w", str(path), "--stdin"]
        subprocess.run(args, input=text.encode(), check=True, capture_output=True, **system.no_window())


def speak(text, voice=None, rate=None, beep=False):
    """Render `text` to 16 kHz mono samples, optionally ending with a soft 'your turn' chime."""
    with tempfile.TemporaryDirectory() as td:
        raw = Path(td) / "say.wav"
        _render(text, voice, rate, raw)
        speech, sr = _read_wav(raw)
    out = resample(speech, sr)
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


def whisper_env(exe):
    """The downloaded Linux build keeps its libraries next to the programs."""
    env = dict(os.environ)
    if system.IS_LINUX:
        d = str(Path(exe).parent)
        env["LD_LIBRARY_PATH"] = d + (os.pathsep + env["LD_LIBRARY_PATH"] if env.get("LD_LIBRARY_PATH") else "")
    return env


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
        log = open(Path(self.cfg.get("log_dir") or tempfile.gettempdir()) / "whisper-server.log", "w")
        self.proc = subprocess.Popen([self.cfg["whisper_server_bin"], "-m", self.cfg["whisper_model"], "--host",
                                      "127.0.0.1", "--port", str(self.port), "-l", "en", "-nt"],
                                     stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                     env=whisper_env(self.cfg["whisper_server_bin"]), **system.no_window())
        for _ in range(300):                    # slow machines take a while to load the model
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
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=180, encoding="utf-8", errors="replace",
                               env=whisper_env(cmd[0]), **system.no_window())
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
