# AnonWallet for Android (early preview v0.1.3)

A native, self-custodial Monero wallet for Android — a separate mobile app from the
Linux desktop AnonWallet. The desktop app is Python + GTK3 with bundled x86_64
binaries and cannot run on Android, so this app is written from scratch in Kotlin +
Jetpack Compose and embeds Monero's `wallet2` through the
[Monero Wallet SDK](https://github.com/mollyim/monero-wallet-sdk) (v1.0.0).

> **Preview software.** Use small amounts until you have reviewed the code and
> tested it on your device. No software wallet is unhackable.

## What works in v0.1.3

- **Create wallet**: generates 32 bytes of entropy on the phone, shows the
  **25-word Monero seed**, then forces a **6-word verification quiz** before the
  wallet can be used. Unverified wallets are re-quizzed on unlock.
- **Restore from seed**: 25-word seed + optional restore height or creation date
  (`YYYY-MM-DD`); default is genesis scan with a warning. (Restore the seed into a
  fresh install only; there is no multi-wallet manager yet.)
- **Encrypted at rest**: wallet file and vault metadata (seed, subaddress labels,
  invoices) are encrypted with **AES-256-GCM** using a key derived from your
  password with **PBKDF2-HMAC-SHA256 (210,000 iterations)**. The key lives only in
  memory while unlocked. Wrong password fails AEAD verification.
- **Unlock / lock**: password unlock; the wallet UI **locks automatically whenever
  the app leaves the foreground**; screenshots and recent-app previews blocked
  (`FLAG_SECURE`). Android cloud backup and device-transfer are disabled.
- **Background sync**: checkbox next to the syncing status on Home and a matching
  option in More → Background sync (on by default). When enabled and the wallet
  is still syncing, locking the phone or leaving the app keeps the sync running
  under an ongoing foreground-service notification (with a partial wake lock),
  while the UI stays locked behind the password. The session is kept in memory
  until the sync reaches 100%, then the wallet is saved, keys are wiped and the
  notification disappears. Turning the option off restores immediate full lock.
- **Home**: total / available / pending balance, sync percentage against the
  node's chain height, node status, recent activity, quick actions (Receive,
  Send, Swap, Invoicing).
- **Sync progress is saved every 6 seconds while scanning** (and right before
  switching node/Tor), so locking the phone, leaving the app, or switching
  nodes resumes from the last saved block instead of starting over. Only one
  refresh runs at a time, and a crashed wallet engine is rebound automatically.
- **Receive**: primary address and labelled subaddresses, plain-address QR
  (generated locally with ZXing), copy address, create new labelled subaddress.
- **Send**: paste address or `monero:` link (auto-fills amount/note), strict
  amount parsing, Low Fee / Standard / Fast fee priority, exact network fee shown at
  review, then **password confirmation** before signing. Transactions only go to
  valid Monero mainnet addresses.
- **History**: incoming/outgoing transactions with confirmed/pending state, fee,
  confirmations, full txid copy, recipient.
- **Invoicing**: create an invoice with amount + description → fresh subaddress
  and `monero:` payment link/QR, stored in the encrypted vault. Incoming
  transfers to that subaddress are matched automatically and the invoice is
  marked **Paid** (amount, txid, time). Manual mark-paid, cancel/reopen, delete.
- **Node & Tor**: preset clearnet + onion nodes, custom host/port, "Test
  connection" with latency + chain height. **Route through Tor (Orbot)** toggle
  (SOCKS5 `127.0.0.1:9050`); Tor is **off by default**. Switching node or Tor
  applies to the open wallet via the SDK load balancer — **no password needed**.
- **Swap**: non-custodial XMR swaps via the AnonRoute API — asset pickers for
  supported coins, privacy-only (KYC A) filter, live quotes, route selection,
  destination/refund/memo fields, order creation, deposit address QR + copy,
  automatic status polling (WAITING → CONFIRMING → EXCHANGING → SENDING →
  FINISHED), and copy-order-ID/refresh. Uses Tor (onion mirror first) when
  "Route through Tor" is enabled, otherwise direct with an honest notice.
- **Theme**: dark security-console palette (default) and light palette, toggle
  on Home or in More.

## Not in this preview yet

- QR **scanner** for addresses (paste from clipboard works; camera scan is planned)
- Market price tab (Swap is included), swap order history beyond the active
  order, address book, encrypted backup export/import, watch-only
- Multi-wallet manager, hardware wallets (Ledger), change password / rename
- Background sync after the wallet is fully synced or after the app is swiped from recents (background sync only continues an active scan)
- Notification permission is requested once for the background-sync notification (Android 13+)
- Reproducible builds and 16 KB-page native library alignment (the upstream SDK
  1.0.0 alpha ships 4 KB-aligned `.so`s; `targetSdk` is 34)
- Pin/biometric unlock (password only for now)

## Install

Build output: `android/dist/AnonWallet-0.1.3-android.apk` (signed with the
AnonWallet release key; distributed via GitHub Releases and not published on
any app store).

On a phone with USB debugging:

```bash
adb install -r android/dist/AnonWallet-0.1.3-android.apk
```

Or copy the APK to the phone and open it (allow "install unknown apps" for your
file manager). Requires **Android 8.0 (API 26)** or newer; native wallet libraries
are included for `arm64-v8a`, `armeabi-v7a` and `x86_64` emulators.

Tor users: install [Orbot](https://orbot.app/) (or any app providing a SOCKS5
proxy on `127.0.0.1:9050`) and turn on "Route through Tor (Orbot)" in More or in
the node dialog. Onion nodes require Tor and are blocked otherwise.

## Build

Requirements: JDK 17, Android SDK platform 35 + build-tools 35.0.0, Gradle 8.11.1
(or let the Gradle wrapper download it; Android Studio Meerkat+ also works).

```bash
cd android
# sdk.dir=... in local.properties or ANDROID_HOME in the environment
./gradlew :app:testDebugUnitTest :app:assembleDebug
```

Signed release APK (release keystore is kept **outside** the repository):

```bash
cd android
export ANONWALLET_KEYSTORE="$HOME/.config/anonwallet-release/android-release.jks"
export ANONWALLET_KEYSTORE_PASSFILE="$HOME/.config/anonwallet-release/android-keystore.pass"
export ANDROID_HOME=/path/to/android-sdk   # or sdk.dir in local.properties
./packaging/build-apk.sh                  # tests + signed release APK into dist/
```

Never commit the keystore or passphrase. The release certificate is
`SHA-256: 3B:12:82:6C:E0:F4:F8:67:71:A3:7C:CA:FA:F3:D2:C9:AA:8E:2B:AB:19:95:B7:16:76:89:54:64:CA:6B:69:2D`;
verify a downloaded APK with `apksigner verify --print-certs <file>.apk`.
Release checksums are signed with the AnonWallet Releases GPG key
`D3A0 2FA4 551F FA37 66DB D97D 6D73 474B B90B 3FF3` (see `../SECURITY.md`).

Unit tests (`app/src/test/.../CoreLogicTest.kt`) cover amount parsing, `monero:`
URI parsing/validation, AES-GCM/PBKDF2, encrypted wallet storage and vault
encryption/wrong-password handling. CI runs them and builds the APK.

## Security notes and honest limits

- Your **password** encrypts the wallet on the phone. It is not recoverable.
  Your **25-word seed** is the only way to recover funds; it is stored inside the
  encrypted vault so "Show recovery seed" works after password re-entry.
- Spending and revealing the seed require re-entering the wallet password, but
  the wallet process itself is unlocked while the app is in the foreground.
  Malware with root access on the phone can still compromise a running wallet.
- The wallet uses the sandboxed isolated-process mode of the Monero Wallet SDK
  for the native C++ `wallet2` code. App-level key derivation and file
  encryption run in the main app process.
- Remote nodes can see your IP address (unless Tor is on) and your view key. Use
  a node you trust or your own.
- The UI locks immediately when the app leaves the foreground. With "Sync in
  background (or if the phone locks)" enabled (default on), a foreground-service
  notification keeps an active scan running while the phone is locked and the
  unlocked wallet session stays in memory until the scan reaches 100%, then the
  session is closed and keys are wiped. Turning the option off restores full lock.
- Android 15 devices booted with 16 KB memory pages may reject the upstream
  SDK's 4 KB-aligned native libraries; test before relying on it.
- Preview software: **not independently audited**. Use small amounts until you
  have reviewed the code and tested it on your device.

## License

The Android app is **GPL-3.0** (see `LICENSE`) because it links against the
GPL-3.0 Monero Wallet SDK. The Linux desktop app in the parent directory remains
MIT-licensed. Third-party acknowledgements: Monero Wallet SDK / MollyIM (GPL-3.0),
Monero Project (BSD-3-Clause), ZXing core (Apache-2.0), OkHttp (Apache-2.0),
Jetpack Compose / AndroidX (Apache-2.0).
