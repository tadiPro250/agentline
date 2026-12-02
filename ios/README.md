# AgentLine for iPhone

The iPhone app does what the Android app does: call your agent, get called back, live captions, saved results,
jobs, away mode, voice picker. It talks to the same `agentline` daemon on your computer (macOS, Windows or Linux),
over the same pinned-certificate TLS line, through the same routes (same Wi-Fi, Tailscale, or your relay).

It's SwiftUI for iOS 17 or newer, with no third-party code.

## What's different on iPhone

iOS suspends apps in the background, so the line can't stay open all day as it does on Android. How an incoming
call reaches you depends on your Apple account:

| | Free Apple ID | Paid Apple Developer Program ($99/year) |
|---|---|---|
| Install from Xcode | ✓ (re-install every 7 days) | ✓ (lasts a year) |
| You call your agent | ✓ | ✓ |
| Your agent calls you while the app is open | ✓ | ✓ |
| Your agent calls you while the app is **closed** or the phone is locked | ✗ | ✓ through Apple push, with your own key |

With push set up, your computer sends a VoIP push **directly to Apple** (no server in between, signed with your
key). iOS wakes the app and shows the call on the lock screen like a normal call (CallKit). The app connects back
while it rings. The push carries only the call id and the caller's name.

There's no in-app update on iPhone: to update, `git pull` and run the app from Xcode again.

## Build and install

You need a Mac with **Xcode 16 or newer** (to build it; your AgentLine computer can be any OS) and an iPhone on
iOS 17 or newer.

1. Edit `ios/Signing.xcconfig`:
   - `AGENTLINE_TEAM`: your Team ID. In Xcode, open *Settings → Accounts*, add your Apple ID, and note the team
     ID (a free "Personal Team" works). It's also at the top right of developer.apple.com/account.
   - `AGENTLINE_BUNDLE_ID`: an ID that's yours, for example `com.yourname.agentline`.
2. Open `ios/AgentLine.xcodeproj` in Xcode.
3. Connect your iPhone with a cable. On the phone, turn on *Settings → Privacy & Security → Developer Mode* (it
   restarts), and trust the computer.
4. Pick your iPhone as the run destination and press **Run** (⌘R).
5. The first time, iOS blocks an app from an unknown developer: open *Settings → General → VPN & Device
   Management*, tap your Apple ID, then **Trust**.

From the command line instead:

```sh
cd ios
xcodebuild -project AgentLine.xcodeproj -scheme AgentLine -destination 'generic/platform=iOS' \
  -allowProvisioningUpdates build
```

## Pair

Same as Android. On the computer:

```sh
agentline pair
```

In the app, pick your computer (or type the address it shows), enter the 8-digit code, and check that the
**safety code** matches. Allow **Local Network** access when iOS asks; without it the app can't find or reach
your computer on Wi-Fi.

## Ring while the app is closed (paid membership)

1. **Turn on push in the app.** In `ios/Signing.xcconfig`, set
   `AGENTLINE_ENTITLEMENTS = AgentLine.entitlements` and run the app from Xcode again. Xcode adds the Push
   Notifications capability to your App ID.
2. **Make a push key.** On [developer.apple.com](https://developer.apple.com/account/resources/authkeys/list):
   *Certificates, IDs & Profiles → Keys → +*, tick **Apple Push Notifications service (APNs)**, then *Continue →
   Register → Download*. You get `AuthKey_XXXXXXXXXX.p8` (you can download it only once). The ten characters
   are the **Key ID**.
3. **Give the key to your computer:**

   ```sh
   agentline iphone push ~/Downloads/AuthKey_XXXXXXXXXX.p8 --key-id XXXXXXXXXX --team-id YOURTEAMID
   ```

   This copies the key to `~/.agentline/apns/` (readable only by you) and checks it with Apple right away.
4. Open the app once so it tells the computer where to send calls, then check:

   ```sh
   agentline iphone          # "iPhone: can ring while closed"
   ```

   Then close the app, lock the phone, and run `agentline call "Testing the lock screen"`.

One key works for all your apps and doesn't expire. `agentline iphone off` removes it. Builds from Xcode use
Apple's development push service and App Store or TestFlight builds use production: the app tells the computer
which one, so there's nothing to choose.

**If it doesn't ring:** a Focus or Do Not Disturb mode may silence it. The app also needs to reach your computer
from wherever the phone is (Tailscale or your relay when you're out). Apple delivers the push, and then the call
itself goes over your own line.

## Testing in the Simulator

The app runs in the iOS Simulator (calls use the Mac's microphone and speakers). There's no push or CallKit in
the Simulator, so calls ring inside the app. Debug builds take a pairing link at launch and respond to a few test
signals:

```sh
xcrun simctl launch booted <bundle id> -agentlineURL "agentline://pair?host=<ip>&port=7465&code=<code>"
xcrun simctl spawn booted notifyutil -p io.github.agentline.debug.answer     # also: hangup, done, call, decline
```

## Layout

```
AgentLine/
  AgentLineApp.swift   app entry, links (agentline://pair, agentline://call)
  LineStore.swift      the line: connect (Wi-Fi → Tailscale → relay), pairing, calls, settings
  Transport.swift      TLS with a pinned certificate (Network.framework), relay handshake, frames
  Wire.swift           the frame format, pairing proof, safety code
  AudioIO.swift        microphone and speaker at 16 kHz with echo cancellation
  CallCenter.swift     CallKit (system call screen) and PushKit (VoIP pushes)
  Discovery.swift      finds your computer on Wi-Fi (Bonjour)
  Screens.swift        Home, Saved, Calls, Settings, pairing
  CallView.swift       the call screen
  Theme.swift          colours and shared views
```
