# Security Policy

AnonWallet is self-custodial software. We take security reports seriously and
prefer responsible disclosure.

## Supported versions

| Component | Version | Status |
| --- | --- | --- |
| AnonWallet for Linux (AppImage / .deb) | 0.2.0 | Supported |
| AnonWallet for Android | 0.1.3 (preview) | Supported, preview quality |
| Older versions | — | Not supported |

## Reporting a vulnerability

- **Please do not open a public issue for an exploitable vulnerability.**
- Once this repository is on GitHub, use **GitHub Security Advisories**
  ("Report a vulnerability" on the Security tab) so the report stays private
  until a fix is ready.
- Include: affected version, platform (Linux distribution or Android version and
  phone model), clear reproduction steps, and impact. Attach logs **only after
  removing seeds, private keys, wallet passwords, IP addresses and wallet
  addresses**.
- Never send a real 25-word seed, private spend/view key or wallet file. If you
  believe a wallet was compromised, move the funds to a new wallet first.
- Reports are handled on a best-effort basis. There is currently **no paid bug
  bounty** and **no third-party security audit** has been performed. We will
  credit reporters in release notes unless you prefer to remain anonymous.

Public key for encrypting sensitive reports (same key used to sign releases):
`D3A02F A4551FFA 3766DBD9 7D6D7347 4BB90B3F` —
`packaging/anonwallet-release-key.asc`.

## Release verification

Release artifacts are published on GitHub Releases together with:

- `SHA256SUMS` — SHA-256 checksums for the AppImage, `.deb` and `.apk`;
- `SHA256SUMS.asc` — detached GPG signature of `SHA256SUMS` made with the
  **AnonWallet Releases** key:
  **`D3A0 2FA4 551F FA37 66DB D97D 6D73 474B B90B 3FF3`**
  (also in `packaging/anonwallet-release-key.asc`);
- signed git tags (`v0.2.0` for the desktop release, `android-v0.1.3` for the
  Android preview at the same commit).

Verify before running anything:

```bash
gpg --import packaging/anonwallet-release-key.asc
gpg --verify SHA256SUMS.asc SHA256SUMS
sha256sum -c SHA256SUMS
```

Android APK signing certificate (SHA-256):
`3B:12:82:6C:E0:F4:F8:67:71:A3:7C:CA:FA:F3:D2:C9:AA:8E:2B:AB:19:95:B7:16:76:89:54:64:CA:6B:69:2D`

```bash
apksigner verify --print-certs AnonWallet-0.1.3-android.apk
```

The release signing private keys are kept offline and are **not** in this
repository. The Android release keystore is required to sign updates; if it is
lost, existing Android users cannot update in place.

## What AnonWallet protects against

- **Wallet files and backups at rest**: Encrypted with a password-derived key.
  Desktop uses scrypt + AES-256-GCM for vault and `.anonbackup`; Android uses
  PBKDF2-HMAC-SHA256 (210,000 rounds) + AES-256-GCM for the wallet file, seed and
  vault metadata. Wrong passwords and tampered files fail authentication.
- **Untrusted command lines / logs**: Wallet passwords are never passed in argv
  on the desktop and are never written to disk by the desktop app.
- **Backend compromise**: Desktop `monero-wallet-rpc` and `monerod` run in a
  bubblewrap sandbox with a read-only filesystem and non-dumpable processes
  where available; RPC credentials are removed from disk after startup.
- **Monero binaries (desktop)**: Downloaded only from the official project and
  verified against OpenPGP-signed checksums (pinned binaryFate key) and SHA-256.
- **Tor leaks**: Tor is off by default; when enabled, the Tor-only kill switch
  refuses sensitive requests rather than sending them directly.
- **Casual snooping on Android**: The UI locks when the app leaves the
  foreground, screenshots/recent-app previews are blocked (`FLAG_SECURE`), and
  cloud backup / device transfer are disabled.
- **Forced backup check**: A 6-word seed quiz is required after creation and on
  unlock until the backup is verified.

## Known limitations and out-of-scope threats

No software wallet is unhackable. AnonWallet does not protect against:

- A compromised computer or phone (malware, keyloggers, root, a malicious OS or
  keyboard) while the wallet is unlocked or while you type your password/seed.
- An attacker who obtains your password **and** your device or wallet file.
- A compromised release pipeline or a user installing a fake build from an
  unofficial source. Always verify the signed `SHA256SUMS` and, on Android, the
  APK certificate fingerprint above.
- Remote-node surveillance: a remote node sees your IP address unless Tor is
  enabled, and receives your view key as required by Monero light-wallet
  operation. Use a node you trust or your own local node for maximum privacy.
- Third-party services: market data comes from CoinGecko; swaps are routed via
  AnonRoute to independent providers with their own KYC, logging, limits and
  availability. AnonWallet is not affiliated with them.
- Android-specific preview limitations: the wallet engine comes from the
  Monero Wallet SDK (GPL-3.0) in an isolated process; background sync keeps the
  unlocked wallet session in memory behind the lock screen until the scan
  finishes; the upstream SDK's native libraries are 4 KB-aligned (16 KB
  page-size devices should test carefully); no independent audit yet.
- Desktop AppImage requires glibc 2.39+ (built on Ubuntu 24.04).

## Safe harbour

We will not pursue legal action against good-faith security research that
respects users' privacy, avoids data destruction, and gives us reasonable time
to fix an issue before public disclosure. Do not test on wallets or devices you
do not own.
