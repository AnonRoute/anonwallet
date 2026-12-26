# Releasing AnonWallet

Release artifacts are built locally from a clean checkout and attached to a
GitHub Release. Signing material is kept outside the repository:

- GPG release key (`AnonWallet Releases`):
  `D3A0 2FA4 551F FA37 66DB D97D 6D73 474B B90B 3FF3`
- Passphrase files (mode `0600`):
  - `~/.config/anonwallet-release/gpg.pass`
  - `~/.config/anonwallet-release/android-keystore.pass`
- Android release keystore:
  `~/.config/anonwallet-release/android-release.jks`
  Certificate SHA-256:
  `3B:12:82:6C:E0:F4:F8:67:71:A3:7C:CA:FA:F3:D2:C9:AA:8E:2B:AB:19:95:B7:16:76:89:54:64:CA:6B:69:2D`

Back these up offline (encrypted). Losing the Android keystore means existing
Android installs can never be updated in place; losing the GPG key means a new
signing key/fingerprint must be announced.

## Checklist

1. Ensure the working tree is clean and tests pass (`CONTRIBUTING.md`).
2. Bump versions if needed:
   - desktop: `anonwallet/__init__.py` (`__version__`)
   - Android: `android/app/build.gradle.kts` (`versionCode`, `versionName`)
   - update `CHANGELOG.md`, then commit.
3. Build the desktop artifacts:
   ```bash
   ./packaging/build-appimage.sh
   ./packaging/build-deb.sh
   ```
4. Build the signed Android APK:
   ```bash
   cd android
   ANDROID_HOME=/path/to/sdk ./packaging/build-apk.sh
   ```
   (`ANONWALLET_KEYSTORE`, `ANONWALLET_KEYSTORE_PASSFILE` or
   `ANONWALLET_KEYSTORE_PASS`, and `ANONWALLET_KEY_ALIAS` override the defaults.)
5. Assemble the release directory and checksums:
   ```bash
   ./packaging/make-release.sh
   ```
   Outputs to `release/` (gitignored): AppImage, `.deb`, APK, public key,
   `SHA256SUMS`, `SHA256SUMS.asc`.
6. Tag the release (signed):
   ```bash
   git tag -s -u "AnonWallet Releases" v0.2.0 -m "AnonWallet 0.2.0 desktop + Android 0.1.3 preview"
   git tag -s -u "AnonWallet Releases" android-v0.1.3 -m "Android preview 0.1.3"
   ```
7. Create the GitHub release for `v0.2.0`, paste the relevant `CHANGELOG.md`
   section, attach everything in `release/`, and mention the GPG fingerprint and
   Android certificate SHA-256 in the notes. Never upload keystores or signing
   passphrases.

## Verifying a release

```bash
gpg --import packaging/anonwallet-release-key.asc
gpg --verify SHA256SUMS.asc SHA256SUMS
sha256sum -c SHA256SUMS
apksigner verify --print-certs AnonWallet-<version>-android.apk
```
