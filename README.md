# AgentLine

**A private phone line between you and your AI coding agent.** Call it from anywhere and ask for anything.
Hand it a job, and it phones you back when the job is done, or as soon as it needs a decision only you can make.

Works with **Claude Code, Codex, Gemini CLI and Antigravity**, and with any agent that speaks MCP. It runs on
your Mac with your own agent login: no API keys, no telephony provider, no accounts, no cloud speech services.

<p align="center">
  <img src="docs/screenshots/home.png" width="23%" alt="Home">
  <img src="docs/screenshots/incoming.png" width="23%" alt="Incoming call from Codex">
  <img src="docs/screenshots/on-call.png" width="23%" alt="On a call, with live captions">
  <img src="docs/screenshots/calls.png" width="23%" alt="Call history with transcripts">
</p>

## What it does

- **Call your agent.** Tap Call and talk. *"What's the weather in Lisbon this weekend? Keep it for me."* It
  looks things up while you wait, answers out loud, and saves the details to the app.
- **Hand off work.** *"In my notes app, add a dark mode."* The job runs in the background on your Mac, in that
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
 Android app ══ TLS 1.3, pinned cert ══►  agentline daemon (your Mac)
  call · answer · live captions            │ speech: macOS voices (TTS) · whisper.cpp (STT), on the Mac
  saved results · jobs · away mode         │ conversation: your agent's CLI, your login
                                           │ jobs: a background run of your agent, which calls you back
   same Wi-Fi ─┬─ Tailscale ─┬─ your relay  │ phone tools: MCP server `phone` + a skill, for every agent
```

| | Calls you (MCP tools + skill) | Answers your calls | Background jobs |
|---|---|---|---|
| **Claude Code** | ✓ plus away-mode hooks | ✓ `claude -p` | ✓ `claude --bg` |
| **Codex** | ✓ | ✓ `codex exec` | ✓ |
| **Gemini CLI** | ✓ | ✓ `gemini -p` | ✓ |
| **Antigravity** | ✓ | via Gemini CLI, or a [custom command](docs/agents.md) | via a custom command |
| **Anything with MCP** | ✓ | ✓ with a [custom command](docs/agents.md) | ✓ with a custom command |

**You need:** a Mac (macOS 13+) with [Homebrew](https://brew.sh) and Python 3.9+, at least one agent CLI
signed in, and an Android phone (Android 12+).

---

## Setup

### Option A: let your agent set it up (about 10 minutes)

Paste this into Claude Code, Codex, Gemini CLI or Antigravity on your Mac:

```text
Set up AgentLine for me. Read https://raw.githubusercontent.com/tadiPro250/agentline/main/docs/ai-setup.md
and follow it step by step. Ask me before anything that needs my decision, a password, or my phone.
```

Your agent installs everything and registers the phone tools and skill in itself. It asks which network option
you want, helps you get the app onto your phone, pairs it, and ends by phoning you to prove it works.

### Option B: set it up yourself

**1. Install the speech engine and get the code**

```sh
brew install whisper-cpp
git clone https://github.com/tadiPro250/agentline.git ~/agentline
```

**2. Install.** Name the agents that should get the phone tools. The first one with a CLI answers your calls.

```sh
~/agentline/bin/agentline install --agent claude          # or: codex · gemini · antigravity · claude,codex
```

This downloads the speech model (466 MB, once), starts the daemon at login, puts `agentline` on your PATH,
and registers the `phone` MCP server and the skill with each agent:

| Agent | MCP server | Skill |
|---|---|---|
| Claude Code | `claude mcp add -s user`, plus Stop/Notification hooks | `~/.claude/skills/agentline/` |
| Codex | `~/.codex/config.toml` | `~/.agents/skills/agentline/` |
| Gemini CLI | `~/.gemini/settings.json` | `~/.agents/skills/agentline/` |
| Antigravity | `~/.gemini/antigravity/mcp_config.json` | `~/.gemini/skills/agentline/` |

Restart any agent sessions you have open so they load the tools.

**3. Install the app.** On your phone, open
**[agentline.apk](https://github.com/tadiPro250/agentline/releases/latest/download/agentline.apk)** from the
[latest release](https://github.com/tadiPro250/agentline/releases/latest) and install it. You can also build it
yourself: `cd android && ./gradlew assembleRelease` (needs JDK 17+ and the Android SDK).

Android treats it like any app from outside the Play Store. Allow your browser to install apps when it asks.
If Play Protect offers to scan it, let it, then tap **Install**.

**4. Pair** (phone and Mac on the same Wi-Fi):

```sh
agentline pair
```

In the app, pick your Mac and enter the code. Check that the **safety code** matches on both. If the macOS
firewall is on, `install` printed the one command that lets the phone in.

**5. Check it, and take a test call**

```sh
agentline doctor
agentline call "Hi, this is a test. Can you hear me?"
```

---

## Reaching your Mac from anywhere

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

Nothing to set up. The app finds the Mac with Bonjour and connects directly. This also works when the Mac joins
your phone's hotspot. The daemon only accepts private (LAN) addresses.
</details>

<details>
<summary><b>2. Tailscale (no server, any network)</b></summary>

1. Install [Tailscale](https://tailscale.com/download) on the Mac (`brew install --cask tailscale`) and sign in.
2. Install **Tailscale** from the Play Store on the phone and sign in to the **same account**. In Android
   settings, turn on *Always-on VPN* for it.
3. Run `agentline network`. It should show a Tailscale address. The app learns it on its next connect, and the
   status pill reads "MacBook · Tailscale" when it's in use.

Only your own signed-in devices can reach the Mac. Android allows one VPN at a time, so if you need a different
VPN on the phone, use the relay instead. Turn this route off with `agentline network tailscale off`.
</details>

<details>
<summary><b>3. Your own relay (Oracle Cloud Always Free, or any VPS)</b></summary>

Both the Mac and the phone connect *out* to a tiny relay you run on a server with a public IP. The relay only
copies encrypted bytes, and it can't read or join a call. Full guide: [relay/README.md](relay/README.md).

1. Create a VM. On **Oracle Cloud Always Free**: Ubuntu 24.04, shape *VM.Standard.E2.1.Micro* or *Ampere A1*,
   your SSH key added. Any VPS works (Hetzner, DigitalOcean, a Raspberry Pi with a forwarded port).
2. Allow inbound **TCP 443**. On Oracle: *VCN → Security List → Add Ingress Rule*, source `0.0.0.0/0`.
3. From the Mac:
   ```sh
   agentline relay deploy ubuntu@<public-ip> -i ~/.ssh/<your-key>
   ```

This installs a locked-down systemd service, generates a secret, and points the Mac at it. Check it with
`agentline network`.
</details>

---

## Using it

- **Call:** tap **Call**, talk after the soft chime, and pause when you're done (or tap *Done talking*). You can
  ask questions, ask for look-ups ("keep it for me" saves them), say "remember that…", hand off jobs, or ask
  "what are you working on?"
- **Away mode** (in the app, or `agentline away on`): agents may ring you without being asked. Otherwise they
  only call when you tell them to ("call me when it's done").
- **Voice:** it uses the most natural voice installed on your Mac. For a better one, open *System Settings →
  Accessibility → Spoken Content → System voice → Manage Voices*. You can audition and pick voices in the app.
- **Safety:** before anything that sends messages, posts, spends money or deletes things, the agent reads back
  what it'll do and waits for a clear yes. Jobs never push to main or deploy unless you ask.

## Updating

New versions come out as [GitHub releases](https://github.com/tadiPro250/agentline/releases). You don't need to
watch for them:

- **The Mac checks for you** twice a day. If a release has a newer phone app, the Mac downloads it and offers it
  to your phone over the line. An **Update** card appears on the app's Home screen. Tap it, and Android asks you
  to confirm. Nothing to download on the phone, no store.
- **When the Mac's own code is behind**, the phone gets a one-time notice. Then, on the Mac:

  ```sh
  agentline update            # new code, refreshed skill and phone tools for each agent, app download, daemon restart
  agentline update --check    # just see what's new
  ```

  Or ask your agent: *"update AgentLine"*.

On **1.0.0**, which doesn't have `update` yet, run `git -C ~/agentline pull` once, then `agentline update`.

Your settings, pairings and saved results stay as they are. If you build the app yourself, your own builds are
what the Mac offers (a release APK is signed with a different key, and Android would refuse it as an update):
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
agentline update [--check]           agentline version
```

Settings live in `~/.agentline/config.json`. More on presets and custom agents: [docs/agents.md](docs/agents.md).

## Privacy and security

| | |
|---|---|
| **Audio** | Phone ⇄ Mac over TLS 1.3 with a pinned certificate. Never stored. A relay sees only ciphertext. |
| **Speech** | Text-to-speech (macOS) and speech-to-text (whisper.cpp) run on the Mac, offline after the one model download. |
| **Thinking** | What you say goes to your agent through your own login, exactly as if you typed it. |
| **Pairing** | An 8-digit code HMAC-bound to the Mac's certificate fingerprint, so a man-in-the-middle can't relay it. The Mac stores only a hash of the phone's token. |
| **App** | No analytics, no Google services, no accounts. About 2 MB. It talks only to your Mac, never to the internet. |
| **Updates** | Twice a day the Mac asks GitHub for the latest release, one HTTPS request with nothing about you in it. Downloads are checked against the release's SHA-256, and Android only installs an update signed with the same key. Turn it off with `"updates": {"check": false}` in `~/.agentline/config.json`. |

## Project layout

```
agentline/   daemon.py (the line, calls) · agents.py (presets, any CLI) · brain.py (the conversation)
             inbound.py (when you call) · tasks.py (jobs) · mcp_server.py (phone tools) · hooks.py (Claude Code)
             audio.py (voices, whisper, VAD) · notes.py · tailnet.py · relay_client.py · proto.py · cli.py
skills/      agentline/SKILL.md, the skill each agent gets
android/     Kotlin + Jetpack Compose app
relay/       the optional blind relay
docs/        ai-setup.md (setup for agents) · agents.md (presets, custom agents) · releasing.md · screenshots
scripts/     release.py (maintainers: publish a release)
tests/       e2e.py: real daemon + simulated phone + stand-in agents (agentline test)
```

The wire protocol is TLS over TCP. Frames are `kind(1) | length(4) | payload`: `J` carries JSON control
messages, and `A` carries 16 kHz mono PCM in 20 ms chunks. See `agentline/proto.py`.

`agentline test` runs 80 end-to-end checks with a simulated phone and stand-in Claude, Codex and Gemini CLIs.
It needs no phone, no network and no agent login.

## License

MIT. See [LICENSE](LICENSE).
