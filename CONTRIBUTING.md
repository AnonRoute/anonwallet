# Contributing to AnonWallet

Thanks for helping make AnonWallet better. Security and honesty come first:
never overstate privacy or security guarantees, and never commit real wallet
files, seeds, keys, passwords or personal data.

## Repository layout

- `anonwallet/` — Linux desktop app (Python 3.12 + GTK 3), MIT.
- `android/` — native Android app (Kotlin + Jetpack Compose), GPL-3.0.
- `packaging/` — Linux AppImage/`.deb` builders, desktop entry, icon,
  third-party notices and release signing public key.
- `tests/` — headless smoke and UI tests for the desktop app.
- `vendor/qrcode` — vendored pure-Python QR encoder (BSD-3-Clause).

## Development

Desktop (Ubuntu 24.04 or similar):

```bash
./run.sh                                  # run from checkout
python3 -m compileall -q anonwallet tests
pyflakes3 anonwallet tests
python3 tests/core_smoke.py               # needs verified Monero binaries
python3 tests/advanced_smoke.py
```

Android (JDK 17, Android SDK platform 35 + build-tools 35.0.0):

```bash
cd android
./gradlew :app:testDebugUnitTest :app:assembleDebug
```

UI tests need Xvfb (`tests/ui_flow.py`, `tests/ui_smoke.py`); screenshots go to
`$TMPDIR/anonwallet-screenshots`.

## Pull requests

- Keep changes focused and update `README.md` / `CHANGELOG.md` when behavior
  changes.
- Do not add telemetry, analytics, hidden network calls, or spending limits.
- Never commit build outputs, `local.properties`, `release/`, `android/dist/`,
  `android/app/build/`, or any keystore/passphrase.
- Desktop code is MIT; Android code is GPL-3.0 (required by the Monero Wallet
  SDK). By contributing you agree your changes are licensed under the license
  of the component you modify.
- UI text: plain language, correct spelling/capitalization, no hype or
  "unhackable" claims.

## Release process

See [`RELEASING.md`](RELEASING.md). Release signing keys and passphrases live
outside the repository and must never be committed or shared in issues/chat.
