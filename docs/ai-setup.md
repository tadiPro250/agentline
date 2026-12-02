# Setting up AgentLine (instructions for an AI agent)

> **You are an AI coding agent** (Claude Code, Codex, Gemini CLI, Antigravity, or similar), and the user asked you
> to set up AgentLine on their computer (macOS, Windows or Linux). Follow these steps in order. Run the commands yourself. Stop and ask the
> user only where a step says **Ask**, or when something needs their hands (their phone, a sign-in, a password).
> Keep the user informed in short messages: what you're doing and what's next.

AgentLine is a private phone line between the user's phone (Android or iPhone) and you, the agent on their
computer. When it's
set up, you can phone the user (MCP tool `call_user`), and they can call you and ask for anything. The parts are:

- **The daemon** (`agentline daemon`): runs at login and holds the line to the phone. It speaks with the
  computer's own voices and listens with whisper.cpp, all on the computer.
- **The phone tools** (`agentline mcp`, an MCP server named `phone`) plus a **skill** that teaches the agent
  when and how to call.
- **The phone app**: for Android, a prebuilt APK from the GitHub releases (or built from `android/`); for
  iPhone, built from `ios/` with Xcode on a Mac.
- **Optionally, a route from other networks**: Tailscale, or the user's own relay server.

---

## 0. Know who you are

Work out which agent you are. You'll pass it to the installer as `--agent`:

| You are | `--agent` | Who answers when the user calls |
|---|---|---|
| Claude Code | `claude` | you (`claude -p`, `claude --bg` for jobs) |
| Codex CLI | `codex` | you (`codex exec`) |
| Gemini CLI | `gemini` | you (`gemini -p`) |
| Antigravity | `antigravity` | see step 4: Antigravity gets the phone tools, but a CLI agent has to answer calls |
| Anything else with MCP | (none) | see "Other agents" at the end |

If the user also uses other agents on this computer, you can give them the phone tools too
(for example `--agent claude,codex`).

## 1. Check the basics

Work out the operating system first; the steps differ a little.

**macOS** (13 or newer):

```sh
sw_vers -productVersion
python3 --version              # 3.9 or newer
brew --version                 # Homebrew (https://brew.sh) is needed for whisper.cpp
git --version
```

If Homebrew is missing, **ask** the user before installing it, because it needs their password. Then
`brew install whisper-cpp`.

**Linux:**

```sh
python3 --version              # 3.9 or newer
git --version
which espeak-ng avahi-publish-service
```

If `espeak-ng` (the voice) or `avahi-publish-service` (so the phone finds the computer) is missing, **ask** before
installing them, because it needs `sudo`: `sudo apt install espeak-ng avahi-utils` on Debian/Ubuntu (`dnf`,
`pacman` and so on elsewhere). The installer downloads whisper.cpp itself.

**Windows** (10 or 11), in PowerShell:

```powershell
py --version                   # 3.9 or newer (python.org or the Microsoft Store)
git --version
```

The installer downloads whisper.cpp itself and uses the built-in Windows voices. On Windows, run AgentLine as
`py $HOME\agentline\bin\agentline …` until `install` has put `agentline` on PATH (open a new terminal after).

## 2. Get the code

```sh
git clone https://github.com/tadiPro250/agentline.git ~/agentline   # or: git -C ~/agentline pull
# Windows: git clone https://github.com/tadiPro250/agentline.git $HOME\agentline
```

## 3. Ask about the phone and networks

**Ask** whether their phone is an **Android** phone or an **iPhone**. For an iPhone, also ask whether they have a
Mac with Xcode (needed to build the app) and a paid Apple Developer membership (needed for calls to ring while
the app is closed; a free Apple ID works while the app is open).

**Ask** the user how their phone should reach this computer when they're out. Show them this, and recommend Tailscale
if they don't know:

| Option | Cost | Setup | Works from |
|---|---|---|---|
| **Same Wi-Fi only** | free | nothing | home or the same network only |
| **Tailscale** (recommended) | free | about 3 min, an app on both devices | anywhere |
| **Your own relay** on a small server (for example Oracle Cloud Always Free) | free | about 15 min, a cloud account | anywhere, no VPN app on the phone |

Remember the answer for step 7.

## 4. Install

```sh
~/agentline/bin/agentline install --agent <you>          # e.g. --agent codex   or   --agent claude,codex
```

This command:

- downloads the speech model (466 MB, once), and whisper.cpp itself on Windows and Linux
- starts the daemon at login (launchd on macOS, a systemd user service on Linux, a sign-in entry on Windows)
- links `agentline` onto PATH
- registers the `phone` MCP server and copies the skill into each agent's config:

| Agent | MCP server goes in | Skill goes in |
|---|---|---|
| Claude Code | `claude mcp add -s user` | `~/.claude/skills/agentline/` |
| Codex | `~/.codex/config.toml` (`tool_timeout_sec = 600`) | `~/.agents/skills/agentline/` |
| Gemini CLI | `~/.gemini/settings.json` | `~/.agents/skills/agentline/` |
| Antigravity | `~/.gemini/antigravity/mcp_config.json` (and/or `~/.gemini/config/mcp_config.json`) | `~/.gemini/skills/agentline/` |

If your own MCP or skills location differs from that table (agents move these between versions), check your own
documentation. Then put the same entry where you actually read it:

```json
{"mcpServers": {"phone": {"command": "<python path>", "args": ["<home>/agentline/bin/agentline", "mcp", "--as", "<YourName>"]}}}
```

Then copy `~/agentline/skills/agentline/` into your skills folder.

**Who answers calls.** `install` makes the first CLI agent in `--agent` the one that answers. Check it with:

```sh
agentline agent          # shows the preset, the CLI it found, and the commands it will run
agentline agent test     # one real test turn
```

If the test fails, read the error, then fix the `"agent"` block in `~/.agentline/config.json` (see
`docs/agents.md` for the command templates), and run the test again. **Antigravity:** if `gemini` (Gemini CLI)
is installed, run `agentline agent set gemini`. If the user has the Antigravity CLI with a headless mode, set it
up as a `custom` preset with the three command templates. Otherwise tell the user that calls *from* AgentLine
work, and that to call *in*, they need a CLI agent (Claude Code, Codex or Gemini CLI) to answer.

## 5. Put the app on the phone

### iPhone

The app is built from source with Xcode, on a Mac. If you're on that Mac, do it with the user: follow
`ios/README.md` ("Build and install"). You can edit `ios/Signing.xcconfig` for them, but **ask** for their Team ID
and the bundle ID they want. They need to connect the phone, turn on Developer Mode and trust the developer on
the phone themselves. If you're on Windows or Linux, tell the user they need a Mac with Xcode for this one step,
and point them at `ios/README.md`.

If they have a paid membership, set up ringing while the app is closed after pairing (step 6): `ios/README.md`,
"Ring while the app is closed". They download the `.p8` key; you run
`agentline iphone push <file> --key-id … --team-id …` and then `agentline iphone` to check.

### Android

The simplest way: **ask** the user to open this link on their Android phone (Android 12 or newer):

> https://github.com/tadiPro250/agentline/releases/latest/download/agentline.apk

They tap it, allow installing from the browser when Android asks, and install it.

If `adb devices` shows their phone, you can install it for them instead:

```sh
curl -L -o agentline.apk https://github.com/tadiPro250/agentline/releases/latest/download/agentline.apk
adb install -r agentline.apk
```

(Building it yourself also works: `cd ~/agentline/android && ./gradlew assembleRelease`. This needs JDK 17+ and
the Android SDK.)

## 6. Pair

The phone should be on the **same Wi-Fi as the computer** for pairing. Run:

```sh
agentline pair
```

Tell the user the 8-digit **code** and the **safety code**. In the app they tap their computer (or type the
address shown), enter the code, and check that the safety code matches. On iPhone they must allow **Local
Network** access when asked.

If the app can't find or reach the computer, a firewall is the usual cause. `agentline install` printed the
command for this computer's firewall (macOS `socketfilterfw`, Windows `netsh`, Linux `ufw`). **Ask** before running
it, because it needs admin rights. On Windows, a "Windows Security" prompt for Python may appear instead: the user
should allow **private** networks.

## 7. Set up the network they chose

**Same Wi-Fi only:** nothing to do.

**Tailscale:**

1. **Ask** to install Tailscale on the computer (https://tailscale.com/download; on macOS
   `brew install --cask tailscale`), and have the user sign in.
2. Have the user install **Tailscale** on the phone (Play Store or App Store) and sign in to the **same
   account**. On Android, suggest *Always-on VPN* for Tailscale; on iPhone, *VPN On Demand* in the Tailscale app.
3. Run `agentline network`. It should list a Tailscale address. The phone picks the route up on its next
   connect: toggle the phone's Wi-Fi off, and the app's status pill should read "· Tailscale".

**Your own relay:** walk the user through `relay/README.md`. They create the free VM and open TCP 443. Once
they give you the VM's public IP and SSH key path, run:

```sh
agentline relay deploy ubuntu@<public-ip> -i <path-to-ssh-key>
agentline network            # "Your relay: up"
```

## 8. Check everything, then call

```sh
agentline doctor
agentline call "Hi, it's <YourName>. AgentLine is set up. Can you hear me okay?"
```

`agentline call` rings the phone, says the message, and prints what the user said back. If it works, you're
done. Tell the user:

- **To call you:** open the app and tap **Call**, then talk after the soft chime.
- **To have you call them:** turn on **Away mode** (in the app, or `agentline away on`). With it on, any agent
  session can phone them when it's blocked or finished.
- **Their results** land in the app's **Saved** tab.
- **Restart open agent sessions** so they load the phone tools.

## Later: updating

If the user later asks you to update AgentLine, run `agentline update` (on 1.0.0, run `git -C ~/agentline pull`
first). It pulls the code, refreshes the skill and phone tools in each agent, downloads the new Android app, and
restarts the daemon. An Android phone then offers the app update on its Home screen; an iPhone app is updated by
running it from Xcode again. Restart agent sessions afterwards.

## Other agents

Any agent that supports MCP over stdio can use the phone tools. Register `agentline mcp --as <Name>` as an MCP
server named `phone`, and copy the skill (or the `call_user` guidance in it) wherever that agent reads
instructions. To have it answer calls too, add it as a `custom` preset (see `docs/agents.md`).

## Don't

- Don't open ports on the user's router. The relay and Tailscale exist so nothing on the computer faces the
  internet.
- Don't print or commit secrets: the relay secret, the iPhone push key and the files in `~/.agentline/` stay on
  the computer.
- Don't skip the safety-code check when pairing.
