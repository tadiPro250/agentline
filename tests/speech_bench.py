"""Speech-to-text benchmark: how well does the line understand you?

Synthesizes test phrases with several on-device voices, degrades them the way a call would
(8 kHz G.711 mu-law vs 16 kHz wideband), transcribes with each whisper model, and reports word error rate.

    python3 tests/speech_bench.py [model.bin ...]
"""
import array
import math
import re
import subprocess
import sys
import tempfile
import time
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from agentline import audio  # noqa: E402

PHRASES = [
    "I am using my laptop right now.",
    "I'm currently doing some mock examinations.",
    "Review the pull requests on NotesApp and merge the sync fix.",
    "Push the branch and open a draft PR for the gazette check.",
    "Yes, use the blue connector on COM five.",
    "Run the tests in the API service and tell me what fails.",
]
VOICES = ["Rishi", "Aman", "Tara", "Samantha", "Daniel"]
VOCAB = "NotesApp, PR, pull request, sync, API, branch, merge, commit, Claude."


def words(s):
    s = s.lower().replace("-", " ")
    s = re.sub(r"\bcom\s*5\b", "com five", s)
    return re.findall(r"[a-z0-9']+", s.replace("notesapp", "notes app"))


def wer(ref, hyp):
    r, h = words(ref), words(hyp)
    d = list(range(len(h) + 1))
    for i in range(1, len(r) + 1):
        prev, d[0] = d[0], i
        for j in range(1, len(h) + 1):
            cur = min(d[j] + 1, d[j - 1] + 1, prev + (r[i - 1] != h[j - 1]))
            prev, d[j] = d[j], cur
    return d[len(h)] / max(1, len(r))


def mulaw_roundtrip(samples):
    """What G.711 does to the audio (8-bit companding)."""
    out = array.array("h")
    for s in samples:
        sign = -1 if s < 0 else 1
        x = min(abs(s) / 32768.0, 1.0)
        y = math.log1p(255 * x) / math.log1p(255)
        q = round(y * 127) / 127
        out.append(int(sign * (math.expm1(q * math.log1p(255)) / 255) * 32767))
    return out


def render(text, voice, rate, td):
    p = Path(td) / f"src-{rate}.wav"
    subprocess.run(["say", "-v", voice, "-o", str(p), "--file-format=WAVE", f"--data-format=LEI16@{rate}", "--", text],
                   check=True, capture_output=True)
    return audio._read_wav(p)[0]


def transcribe16(samples, model, prompt):
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / "x.wav"
        audio._write_wav(p, samples, rate=16000)
        cmd = ["whisper-cli", "-m", model, "-f", str(p), "-nt", "-np", "-l", "en"]
        if prompt:
            cmd += ["--prompt", prompt]
        return subprocess.run(cmd, capture_output=True, text=True).stdout.strip()


def upsample2(a):
    out = array.array("h")
    for i in range(len(a) - 1):
        out.append(a[i])
        out.append((a[i] + a[i + 1]) // 2)
    return out


def main():
    models = sys.argv[1:] or [str(Path.home() / ".agentline/models/ggml-base.en.bin")]
    configs = []
    for m in models:
        name = Path(m).stem.replace("ggml-", "")
        configs += [(f"{name} 8k-g711", m, "8k", None), (f"{name} 16k", m, "16k", None),
                    (f"{name} 16k+vocab", m, "16k", VOCAB)]
    totals = {c[0]: [] for c in configs}
    secs = {c[0]: 0.0 for c in configs}
    worst = {c[0]: (0, "", "") for c in configs}
    with tempfile.TemporaryDirectory() as td:
        for voice in VOICES:
            for text in PHRASES:
                s8 = upsample2(mulaw_roundtrip(render(text, voice, 8000, td)))
                s16 = render(text, voice, 16000, td)
                for label, model, band, prompt in configs:
                    t = time.time()
                    hyp = transcribe16(s8 if band == "8k" else s16, model, prompt)
                    secs[label] += time.time() - t
                    e = wer(text, hyp)
                    totals[label].append(e)
                    if e > worst[label][0]:
                        worst[label] = (e, f"{voice}: {text}", hyp)
    n = len(VOICES) * len(PHRASES)
    print(f"{'config':24} {'WER':>6} {'perfect':>8} {'s/clip':>7}")
    for label in totals:
        w = totals[label]
        print(f"{label:24} {100 * sum(w) / len(w):5.1f}% {sum(1 for x in w if x == 0):>4}/{n} {secs[label] / n:6.2f}")
    print("\nworst miss per config:")
    for label, (e, ref, hyp) in worst.items():
        if e:
            print(f"  {label}: [{ref}] -> {hyp!r}")


if __name__ == "__main__":
    main()
