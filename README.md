# AgentLine

**A private phone line between you and your AI coding agent.** Call it from anywhere and ask for anything.
Hand it a job, and it phones you back when the job is done, or as soon as it needs a decision only you can make.

Works with **Claude Code, Codex, Gemini CLI and Antigravity**, and with any agent that speaks MCP. It runs on
your computer (**macOS, Windows or Linux**) with your own agent login, and the app is for **Android and iPhone**.
No API keys, no telephony provider, no accounts, no cloud speech services.

<p align="center">
  <img src="docs/screenshots/home.png" width="23%" alt="Home">
  <img src="docs/screenshots/incoming.png" width="23%" alt="Incoming call from Codex">
  <img src="docs/screenshots/on-call.png" width="23%" alt="On a call, with live captions">
  <img src="docs/screenshots/calls.png" width="23%" alt="Call history with transcripts">
</p>
<p align="center"><sub>Android</sub></p>
<p align="center">
  <img src="docs/screenshots/ios-home.png" width="19%" alt="iPhone: Home">
  <img src="docs/screenshots/ios-incoming.png" width="19%" alt="iPhone: incoming call">
  <img src="docs/screenshots/ios-on-call.png" width="19%" alt="iPhone: on a call">
  <img src="docs/screenshots/ios-calls.png" width="19%" alt="iPhone: call history">
  <img src="docs/screenshots/ios-settings.png" width="19%" alt="iPhone: settings">
</p>
<p align="center"><sub>iPhone</sub></p>

## What it does

- **Call your agent.** Tap Call and talk. *"What's the weather in Lisbon this weekend? Keep it for me."* It
  looks things up while you wait, answers out loud, and saves the details to the app.
- **Hand off work.** *"In my notes app, add a dark mode."* The job runs in the background on your computer, in that
  project, and your agent calls you when it's done.
- **Get called back.** Every agent gets a `call_user` tool. With **away mode** on, an agent that's blocked rings
  your phone, asks its question, and carries on with your spoken answer.
- **Keep results.** Look-ups, summaries and lists land in the **Saved** tab, rendered as rich text.

<p align="center">
  <img src="docs/screenshots/saved.png" width="23%" alt="Saved results">
  <img src="docs/screenshots/note.png" width="23%" alt="A saved result">
  <img src="docs/screenshots/settings.png" width="23%" alt="Settings">
</p>

## How it works

```
 Android or iPhone app ══ TLS 1.3, pinned cert ══►  agentline daemon (your macOS, Windows or Linux computer)
  call · answer · live captions                      │ speech: the computer's voices (TTS) · whisper.cpp (STT)
  saved results · jobs · away mode                   │ conversation: your agent's CLI, your login
                                                     │ jobs: a background run of your agent, which calls you back
   same Wi-Fi ─┬─ Tailscale ─┬─ your relay            │ phone tools: MCP server `phone` + a skill, for every agent
```

| | Calls you (MCP tools + skill) | Answers your calls | Background jobs |
|---|---|---|---|
| **Claude Code** | ✓ plus away-mode hooks | ✓ `claude -p` | ✓ `claude --bg` |
| **Codex** | ✓ | ✓ `codex exec` | ✓ |
| **Gemini CLI** | ✓ | ✓ `gemini -p` | ✓ |
| **Antigravity** | ✓ | via Gemini CLI, or a [custom command](docs/agents.md) | via a custom command |
| **Anything with MCP** | ✓ | ✓ with a [custom command](docs/agents.md) | ✓ with a custom command |

**You need:** a computer with Python 3.9+ and at least one agent CLI signed in, plus a phone:

| Your computer | Runs at login as | Voice | Speech to text | Found on Wi-Fi by |
|---|---|---|---|---|
| **macOS 13+** | a launchd agent | macOS voices (Siri, Premium) | whisper.cpp from [Homebrew](https://brew.sh) | Bonjour |
| **Windows 10/11** | a background process started at sign-in | Windows voices | whisper.cpp, downloaded by `install` | zeroconf, installed by `install` |
| **Linux** | a systemd user service (or desktop autostart) | espeak-ng, or a natural [Piper](#voices) voice | whisper.cpp, downloaded by `install` | Avahi, or zeroconf |

| Your phone | Get the app | Your agent can call you |
|---|---|---|
| **Android 12+** | [APK from the releases](https://github.com/tadiPro250/agentline/releases/latest), updated over the line | any time: the app keeps the line open |
| **iPhone, iOS 17+** | build it with Xcode on a Mac: [ios/README.md](ios/README.md) | while the app is open; with a paid Apple developer account, any time (Apple push) |

Every computer works with every phone.

---

## Setup

### Option A: let your agent set it up (about 10 minutes)

Paste this into Claude Code, Codex, Gemini CLI or Antigravity on your computer:

```text
Set up AgentLine for me. Read https://raw.githubusercontent.com/tadiPro250/agentline/main/docs/ai-setup.md
and follow it step by step. Ask me before anything that needs my decision, a password, or my phone.
```

Your agent installs everything and registers the phone tools and skill in itself. It asks which phone you have
and which network option you want, helps you get the app onto your phone, pairs it, and ends by phoning you to
prove it works.

### Option B: set it up yourself

**1. Get the code** (and, on macOS or Linux, the system speech pieces)

```sh
# macOS
brew install whisper-cpp
git clone https://github.com/tadiPro250/agentline.git ~/agentline

# Linux (Debian/Ubuntu; use your distro's packages elsewhere)
sudo apt install espeak-ng avahi-utils git python3
git clone https://github.com/tadiPro250/agentline.git ~/agentline
```

```powershell
# Windows (PowerShell): Python from python.org or the Microsoft Store, and Git
git clone https://github.com/tadiPro250/agentline.git $HOME\agentline
```

**2. Install.** Name the agents that should get the phone tools. The first one with a CLI answers your calls.

```sh
~/agentline/bin/agentline install --agent claude          # or: codex · gemini · antigravity · claude,codex
py $HOME\agentline\bin\agentline install --agent claude   # the same on Windows
```

This downloads the speech model (466 MB, once) and, on Windows and Linux, whisper.cpp itself. It starts the
daemon at login, puts `agentline` on your PATH, and registers the `phone` MCP server and the skill with each
agent:

| Agent | MCP server | Skill |
|---|---|---|
| Claude Code | `claude mcp add -s user`, plus Stop/Notification hooks | `~/.claude/skills/agentline/` |
| Codex | `~/.codex/config.toml` | `~/.agents/skills/agentline/` |
| Gemini CLI | `~/.gemini/settings.json` | `~/.agents/skills/agentline/` |
| Antigravity | `~/.gemini/antigravity/mcp_config.json` | `~/.gemini/skills/agentline/` |

(`~` is your user folder, `%USERPROFILE%` on Windows.) Restart any agent sessions you have open so they load
the tools.

**3. Install the app.**

*iPhone:* build it with Xcode and install it on your phone: [ios/README.md](ios/README.md) walks through it
(about 10 minutes, a free Apple ID is enough to start).

*Android:* on your phone, open
**[agentline.apk](https://github.com/tadiPro250/agentline/releases/latest/download/agentline.apk)** from the
[latest release](https://github.com/tadiPro250/agentline/releases/latest) and install it. You can also build it
yourself: `cd android && ./gradlew assembleRelease` (needs JDK 17+ and the Android SDK).

Android treats it like any app from outside the Play Store. Allow your browser to install apps when it asks.
If Play Protect offers to scan it, let it, then tap **Install**.

**4. Pair** (phone and computer on the same Wi-Fi):

```sh
agentline pair
```

In the app, pick your computer and enter the code. Check that the **safety code** matches on both. If a firewall
is on (macOS firewall, Windows Defender Firewall, ufw), `install` printed the one command that lets the phone in.
On Windows you may instead get a firewall prompt for Python the first time: allow it on **private** networks.

**5. Check it, and take a test call**

```sh
agentline doctor
agentline call "Hi, this is a test. Can you hear me?"
```

---

## Reaching your computer from anywhere

The app tries every route you've set up, in order. Each one ends in the same end-to-end TLS with the pinned
certificate, so nothing in between can listen in.

| Option | Cost | Setup | Works from | Good for |
|---|---|---|---|---|
| **1. Same Wi-Fi** | free | nothing | your home or office network | trying it out; at home |
| **2. Tailscale** | free | ~3 min | anywhere | most people |
| **3. Your own relay** | free (Oracle Always Free) or any small VPS | ~15 min | anywhere, no VPN on the phone | when you already use a VPN on the phone, or can't install one |

`agentline network` shows what's set up and how the phone is connected right now.

<details>
<summary><b>1. Same Wi-Fi (no server)</b></summary>

Nothing to set up. The app finds the computer with Bonjour/mDNS and connects directly (or type its address).
This also works when the computer joins your phone's hotspot. The daemon only accepts private (LAN) addresses.
</details>

<details>
<summary><b>2. Tailscale (no server, any network)</b></summary>

1. Install [Tailscale](https://tailscale.com/download) on the computer and sign in.
2. Install **Tailscale** on the phone (Play Store or App Store) and sign in to the **same account**. On Android,
   turn on *Always-on VPN* for it in settings; on iPhone, turn on *VPN On Demand* in the Tailscale app.
3. Run `agentline network`. It should show a Tailscale address. The app learns it on its next connect, and the
   status pill reads "MacBook · Tailscale" when it's in use.

Only your own signed-in devices can reach the computer. A phone runs one VPN at a time, so if you need a
different VPN on the phone, use the relay instead. Turn this route off with `agentline network tailscale off`.
</details>

<details>
<summary><b>3. Your own relay (Oracle Cloud Always Free, or any VPS)</b></summary>

Both the computer and the phone connect *out* to a tiny relay you run on a server with a public IP. The relay only
copies encrypted bytes, and it can't read or join a call. Full guide: [relay/README.md](relay/README.md).

1. Create a VM. On **Oracle Cloud Always Free**: Ubuntu 24.04, shape *VM.Standard.E2.1.Micro* or *Ampere A1*,
   your SSH key added. Any VPS works (Hetzner, DigitalOcean, a Raspberry Pi with a forwarded port).
2. Allow inbound **TCP 443**. On Oracle: *VCN → Security List → Add Ingress Rule*, source `0.0.0.0/0`.
3. From the computer (it needs `ssh`, built into macOS, Linux and Windows 10+):
   ```sh
   agentline relay deploy ubuntu@<public-ip> -i ~/.ssh/<your-key>
   ```

This installs a locked-down systemd service, generates a secret, and points the computer at it. Check it with
`agentline network`.
</details>

---

## Using it

- **Call:** tap **Call**, talk after the soft chime, and pause when you're done (or tap *Done talking*). You can
  ask questions, ask for look-ups ("keep it for me" saves them), say "remember that…", hand off jobs, or ask
  "what are you working on?"
- **Away mode** (in the app, or `agentline away on`): agents may ring you without being asked. Otherwise they
  only call when you tell them to ("call me when it's done").
- **Voice:** it uses the most natural voice on your computer. You can audition and pick voices in the app, or
  with `agentline voice list` and `agentline voice try`. See [Voices](#voices) for better ones.
- **Safety:** before anything that sends messages, posts, spends money or deletes things, the agent reads back
  what it'll do and waits for a clear yes. Jobs never push to main or deploy unless you ask.

## Voices

AgentLine speaks with your computer's own voices, offline:

- **macOS:** download a natural one in *System Settings → Accessibility → Spoken Content → System Voice → Manage
  Voices…* (any Siri, Premium or Enhanced English voice). It's picked automatically.
- **Windows:** the built-in voices (David, Zira, …). Add more in *Settings → Time & language → Speech*.
- **Linux:** espeak-ng works out of the box but sounds robotic.

For a natural voice on **any** computer, use [Piper](https://github.com/OHF-Voice/piper1-gpl): download the
`piper` program and a voice (an `.onnx` file plus its `.onnx.json`, e.g. `en_US-lessac-medium`) from its
releases, then add to `~/.agentline/config.json`:

```json
"piper": {"bin": "/path/to/piper", "model": "/path/to/en_US-lessac-medium.onnx"}
```

then run `agentline voice auto` (it restarts the daemon to pick the voice up). With a Piper model set, `"tts": "auto"` prefers it; set
`"tts"` to `say`, `sapi`, `espeak` or `piper` to choose an engine yourself.

## Updating

New versions come out as [GitHub releases](https://github.com/tadiPro250/agentline/releases). You don't need to
watch for them:

- **Your computer checks for you** twice a day. If a release has a newer Android app, the computer downloads it
  and offers it to your phone over the line. An **Update** card appears on the app's Home screen. Tap it, and
  Android asks you to confirm. Nothing to download on the phone, no store. (On iPhone: `git pull`, then run the
  app from Xcode again.)
- **When the computer's own code is behind**, the phone gets a one-time notice. Then, on the computer:

  ```sh
  agentline update            # new code, refreshed skill and phone tools for each agent, app download, daemon restart
  agentline update --check    # just see what's new
  ```

  Or ask your agent: *"update AgentLine"*.

On **1.0.0**, which doesn't have `update` yet, run `git -C ~/agentline pull` once, then `agentline update`.

Your settings, pairings and saved results stay as they are. If you build the Android app yourself, your own builds
are what the computer offers (a release APK is signed with a different key, and Android would refuse it as an update):
`git pull`, then `cd android && ./gradlew assembleRelease`.

## Make it yours

Everything an agent does on a call is plain prompts and small Python modules. That makes it easy to add your
own workflows. One example ships with the repo:

**Recipe: batch pull-request reviews** (the author's own setup, off by default). With the GitHub CLI signed in,
`agentline prs on` makes the daemon collect PRs that wait on your review. It hands them to your agent in
batches, which writes review drafts to `~/.agentline/reviews/` and calls you with a summary. Nothing is posted
until you approve it on the call. See `agentline/prs.py` and use it as a template for your own recipes: triage
your inbox, watch a deploy, chase a flaky test.

## Commands

```
agentline install [--agent …]       set up (re-run any time)       agentline uninstall
agentline doctor                     check everything               agentline status
agentline pair | devices | unpair    phones                         agentline network
agentline agent [set|name|test]      who answers your calls         agentline relay deploy|set|off
agentline away on|off                agentline call "text"          agentline tasks [stop <id>]
agentline saved [show <id>]          agentline voice [list|set|try] agentline prs on|off|review
agentline update [--check]           agentline version              agentline iphone [push …|off]
```

Settings live in `~/.agentline/config.json`. More on presets and custom agents: [docs/agents.md](docs/agents.md).

## Privacy and security

| | |
|---|---|
| **Audio** | Phone ⇄ computer over TLS 1.3 with a pinned certificate. Never stored. A relay sees only ciphertext. |
| **Speech** | Text-to-speech (the computer's voices, or Piper) and speech-to-text (whisper.cpp) run on the computer, offline after the one model download. |
| **Thinking** | What you say goes to your agent through your own login, exactly as if you typed it. |
| **Pairing** | An 8-digit code HMAC-bound to the computer's certificate fingerprint, so a man-in-the-middle can't relay it. The computer stores only a hash of the phone's token. |
| **Apps** | No analytics, no accounts, no third-party code. They talk only to your computer, never to the internet. |
| **iPhone push** | Optional. Your computer sends Apple a VoIP push signed with your own key, carrying only a call id and the caller's name. No server of ours is involved. |
| **Updates** | Twice a day the computer asks GitHub for the latest release, one HTTPS request with nothing about you in it. Downloads are checked against the release's SHA-256, and Android only installs an update signed with the same key. Turn it off with `"updates": {"check": false}` in `~/.agentline/config.json`. |

## Project layout

```
agentline/   daemon.py (the line, calls) · agents.py (presets, any CLI) · brain.py (the conversation)
             inbound.py (when you call) · tasks.py (jobs) · mcp_server.py (phone tools) · hooks.py (Claude Code)
             audio.py (voices, whisper, VAD) · system.py + service.py (macOS, Windows, Linux) · mdns.py
             push.py (iPhone VoIP push) · ecc.py (P-256, no dependencies) · notes.py · tailnet.py · cli.py
skills/      agentline/SKILL.md, the skill each agent gets
android/     Kotlin + Jetpack Compose app
ios/         SwiftUI app (iPhone)
relay/       the optional blind relay
docs/        ai-setup.md (setup for agents) · agents.md (presets, custom agents) · releasing.md · screenshots
scripts/     release.py (maintainers: publish a release)
tests/       e2e.py: real daemon + simulated phone + stand-in agents (agentline test)
```

The wire protocol is TLS over TCP. Frames are `kind(1) | length(4) | payload`: `J` carries JSON control
messages, and `A` carries 16 kHz mono PCM in 20 ms chunks. See `agentline/proto.py`.

`agentline test` runs the end-to-end checks with simulated Android and iPhone apps, a stand-in for Apple's push
service, and stand-in Claude, Codex and Gemini CLIs. It needs no phone, no network and no agent login. CI runs it
on macOS, Windows and Linux.

## License

MIT. See [LICENSE](LICENSE).

[![M8ven Score](https://m8ven.ai/badge/mcp/tadipro250-agentline-gz69uw?v=a755a02372bb5d68590c32b6d66c8375)](https://m8ven.ai/mcp/tadipro250-agentline-gz69uw?s=readme)
