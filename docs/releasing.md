# Releasing a new version (maintainers)

Users get releases automatically:

1. Within 12 hours, each user's computer sees the new GitHub release.
2. The computer downloads the phone app from it, checks the SHA-256, and offers it over the line. An **Update** card
   appears on the phone.
3. The phone also gets a one-time "run `agentline update`" notice for the computer side.

So a release has to be a **GitHub release** with two assets, `agentline.apk` and `agentline.json`, and the APK
has to be **signed with the release key**. Otherwise installed apps can't update in place. The script does all
of that.

## Release

```sh
git checkout main && git pull
python3 scripts/release.py 1.2.0 --notes "Faster look-ups; fixes a dropped call on mobile data"
```

It checks that you're on a clean `main`, then:

1. Bumps `agentline/__init__.py`, plus the app's `versionName` and `versionCode` (+1).
2. Builds a signed APK and verifies it was signed with the release certificate (SHA-256 `d657a15d…fec1fd`).
3. Writes `dist/agentline.apk` and `dist/agentline.json` (`versionCode`, `versionName`, `sha256`, `size`).
4. Commits "Release 1.2.0", tags `v1.2.0`, pushes, and creates the GitHub release with both assets.

Try it first without publishing: `python3 scripts/release.py 1.2.0 --dry-run`.

**Versioning:** use a patch release (1.1.1) for fixes and a minor release (1.2.0) for features. Bump the major
version only if the wire protocol changes incompatibly. In that case the computer and the phone must update together,
so say so in the notes.

**Computer-only changes** (no app changes) still go through the script. The app's `versionCode` goes up anyway. That's
harmless: phones get a quick identical update, and every computer is told to run `agentline update`.

## The release key

`android/keystore.properties` points at the release keystore. It's never committed (see `.gitignore`).

- **Back it up** (for example in a password manager), together with its password. If it's lost, no future APK can
  update installed apps: everyone would have to uninstall and reinstall, and re-pair.
- To build on another machine, copy the `.jks` file and `keystore.properties` there.

## Android developer verification (plan for 2027)

Google is rolling out *developer verification* for Android apps installed outside the Play Store:

- **Since 30 September 2026:** enforced in Brazil, Indonesia, Singapore and Thailand, for installs through
  participating app stores.
- **2027:** planned for all certified Android devices worldwide. Apps from unregistered developers will then only
  install through adb or Android's "advanced flow".

Some recent Google Play emulator images already enforce it, and refuse an in-app update with
`INSTALL_FAILED_VERIFICATION_FAILURE`.

To keep the in-app updates one tap for everyone, register AgentLine before the global rollout:

1. Verify your identity in the
   [Android Developer Console](https://developer.android.com/developer-verification) (free).
2. Register the package name `io.github.tadipro250.agentline` together with the **release signing key**
   (certificate SHA-256 above).

Registering doesn't need the Play Store, and doesn't change how releases are published. The release flow above
stays the same.

## Forks

If you publish your own fork:

- Generate your own key, and set `RELEASE_CERT` in `scripts/release.py` to its certificate.
- Change the default `updates.repo` in `agentline/config.py` to your repo, so your users' Macs watch your
  releases. Users can also set it in their own config.
