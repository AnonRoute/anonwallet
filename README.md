# AnonWallet

A private, self-custodial **Monero (XMR)** desktop wallet for Linux with a
local-node dashboard, live market data, built-in non-custodial swaps via
[AnonRoute](https://anonroute.to), encrypted local storage, opt-in Tor privacy
controls and an air-gapped signing workflow. Free and open source (MIT).

It is aimed at people who do not have Monero installed: on first run it
downloads the official Monero binaries, verifies the project's OpenPGP-signed
checksums, and runs them locally (sandboxed with bubblewrap when available).
The application never implements Monero cryptography itself — keys are created,
stored and used exclusively by the official `monero-wallet-rpc` process.

```
GTK3 UI ──HTTP digest──▶ monero-wallet-rpc (127.0.0.1, bwrap sandbox)
                              ├─▶ remote node (direct by default, Tor opt-in)
                              └─▶ local pruned monerod (bwrap sandbox)
Market tab ──▶ CoinGecko API        (Tor when enabled, Tor-only kill switch)
Swap tab   ──▶ AnonRoute API        (onion mirror first when Tor is enabled)
Vault      ──▶ AES-256-GCM (scrypt) ── address book + swap order history
Backups    ──▶ .anonbackup files (scrypt + AES-256-GCM)
```

> **Android preview:** a separate native Android app lives in [`android/`](android/README.md)
> (Kotlin + Jetpack Compose, GPL-3.0, built on the Monero Wallet SDK). The Linux
> desktop app below cannot run on Android, so the mobile app is its own project.

**Project documents:** [Security policy](SECURITY.md) · [Changelog](CHANGELOG.md) ·
[Contributing](CONTRIBUTING.md) · [Releasing](RELEASING.md) ·
[Third-party notices](packaging/THIRD-PARTY) · [Android preview](android/README.md)

## Download and verify

Release artifacts are attached to GitHub Releases (and built from the tagged
commit):

| File | Platform |
| --- | --- |
| `AnonWallet-0.2.0-x86_64.AppImage` | Linux x86_64 (glibc 2.39+, Ubuntu 24.04+) |
| `anonwallet_0.2.0_all.deb` | Debian/Ubuntu package |
| `AnonWallet-0.1.3-android.apk` | Android 8.0+ preview (arm64-v8a, armeabi-v7a, x86_64) |
| `SHA256SUMS`, `SHA256SUMS.asc` | Checksums and GPG signature |

Always verify before installing:

```bash
gpg --import packaging/anonwallet-release-key.asc
gpg --verify SHA256SUMS.asc SHA256SUMS
sha256sum -c SHA256SUMS
apksigner verify --print-certs AnonWallet-0.1.3-android.apk   # Android
```

- Release signing key **AnonWallet Releases**:
  `D3A0 2FA4 551F FA37 66DB D97D 6D73 474B B90B 3FF3`
  (`packaging/anonwallet-release-key.asc`).
- Android APK certificate SHA-256:
  `3B:12:82:6C:E0:F4:F8:67:71:A3:7C:CA:FA:F3:D2:C9:AA:8E:2B:AB:19:95:B7:16:76:89:54:64:CA:6B:69:2D`.
- **This software has not been independently audited. No wallet is unhackable.**
  See [SECURITY.md](SECURITY.md) for the threat model and known limitations.

## Features

- **Wallet setup**: create, restore from a 25-word seed, create a **watch-only**
  wallet from address + view key, or restore an **encrypted `.anonbackup`**.
- **Forced seed backup**: after creating a wallet the 25-word seed is shown and
  the user must re-enter **6 random words** before continuing. If setup is
  closed without verifying, the backup screen is forced again on the next
  unlock before the wallet opens.
- **Newcomer safeguards**: Simple/Advanced interface toggle (Menu), live fiat
  estimate under the Send amount, plain fee names (Economy / Standard / Fast),
  **first-time recipient check** with address fingerprint and confirmation
  checkbox (remembered per wallet), Safety & Scam checklist, Monero jargon
  glossary, **Security dashboard** with a protection checklist, **printable
  backup sheet** (HTML with numbered seed grid and restore steps), and a
  **recovery drill** that restores your typed seed into a temporary wallet,
  compares the address and deletes it.
- **Wallet creation is transactional**: if creation fails for any reason
  (timeout, Tor hiccup, seed verification failure), partial wallet files are
  rolled back so retrying the same name works. Existing wallet names offer to
  open the wallet instead; incomplete leftovers can be removed.
- **Send**: two-phase send with fee review; `monero:` payment links are parsed
  from the address field; address book autofill; watch-only wallets produce an
  unsigned transaction file instead of broadcasting.
- **Receive**: labelled **subaddresses**, per-address QR and copy address —
  plain receiving only.
- **Invoicing**: dedicated tab. Create an invoice with an amount and optional
  description; it gets a fresh subaddress, a `monero:` payment link/QR, and is
  stored in the encrypted vault. Invoices are marked **paid automatically** when
  matching incoming funds arrive on that subaddress (desktop notification), can
  be marked paid/cancelled/reopened manually, and deleted.
- **History**: transaction details, create transaction proofs, copy tx key.
- **Proofs**: create and verify transaction proofs (txid, address, message,
  signature) from the menu or History.
- **Air-gapped signing**: watch-only wallet builds an unsigned file
  (`.xmrunsigned`), offline full wallet signs it (`.xmrsigned`), online wallet
  submits it (Menu → Sign offline transaction… / Submit signed transaction…).
- **Node tab**: local-node dashboard (sync progress, peers, disk usage,
  version, data/log paths, Start/Stop/Restart, folder shortcuts) and one-click
  switching between local and remote nodes.
- **Node auto-pick**: "Auto-pick fastest" probes a sample of onion + clearnet nodes
  concurrently through Tor and selects a fast, up-to-date one.
- **Swap rate context**: XMR/BTC routes show the quote rate as a percentage
  versus the live spot price.
- **Themes**: refined dark "security console" palette and a clean light theme,
  toggled from Menu → Toggle light / dark theme. Both are pure GTK CSS (no extra
  libraries or GPU cost).
- **Change node from anywhere**: Menu → Connection details & node… and the Node
  tab's **Change node…** button open one dialog where you can pick a preset
  (remote), type a custom host/port, toggle Tor, or switch local ↔ remote. The
  change is applied to the open wallet via Monero's `set_daemon` RPC — **no
  password or re-login needed** — and switching takes under a second. Backend
  shutdown uses process-group kill with short timeouts so quitting is fast.
- **Login never depends on the node**: wallet-rpc starts detached from any node,
  opens the wallet immediately (even if the configured node is down or
  unreachable through Tor), then attaches the node at runtime. Wallet creation
  uses the official CLI offline with the current chain height as restore height.
- **Seed hidden during verification**: while the 6-word backup quiz is open the
  seed text is removed from the window behind it (restored only if cancelled),
  so moving the dialog cannot reveal or copy it.
- **Recommended nodes**: select from a curated list of public remote nodes
  (onion entries first) plus clearnet nodes from
  [monero.fail](https://monero.fail/) (refreshed live over Tor and cached, with
  a bundled snapshot fallback), or type a custom host/port — in both the setup
  wizard and the switch-node dialog. Curated list source:
  [cebulka.in](https://cebulka.in/en/posts/monero-recommended-remote-nodes/)
  (May 2026).
- **Market tab**: XMR price in USD/EUR/GBP/BTC, 24h change, market cap, 24h
  volume, 7-day change/range, 7-day sparkline, and fiat value of the balance.
- **Swap tab**: AnonRoute quotes (privacy-only KYC filter, KYC/log ratings,
  rate, ETA, limits, spread), order creation, deposit-address panel with
  copy/exact-amount helper, "Send XMR in wallet…" hand-off pre-filling the
  exact deposit amount, automatic order tracking, **order history** in the
  encrypted vault, tracking by order ID, and desktop notifications on status
  changes.
- **Security settings**: auto-lock after inactivity (Off/1/5/10/15/30/60 min),
  Tor-only kill switch, backend sandbox toggle.
- **Tor bundled**: the AppImage includes Tor. Tor is **off by default**; enable
  "Route through Tor" in setup or in Connection details / Change node. If no
  external Tor listens on 9050/9150, AnonWallet starts its own private Tor
  client with a separate data directory. With the Tor-only kill switch enabled
  (Security settings; off by default), market, swaps, remote-node connections
  and downloads are refused rather than sent directly when Tor is unavailable.
- **Encrypted local vault**: address book and swap order history are stored in
  `vault.enc` using AES-256-GCM with a key derived from the wallet password via
  scrypt (the key exists only while unlocked).
- **Encrypted backups**: Menu → Create encrypted backup… writes a `.anonbackup`
  file (seed + address + restore height, compressed and encrypted with
  scrypt + AES-256-GCM).
- **Notifications**: desktop notifications for incoming transactions and swap
  order status changes; seeds and transaction keys are auto-cleared from the
  clipboard after 90–120 seconds.

## Security model

| Concern | How it is handled |
| --- | --- |
| Key material | Generated and used only inside official Monero binaries. Never sent to the node, never stored by this app. |
| Wallet file | Written by Monero with mode `0600` in a `0700` directory. |
| Wallet password | Passed to Monero only; never written to disk by the app, never put on a command line. |
| Wallet RPC | Binds to `127.0.0.1` on a random port with random per-session digest credentials stored in a `0600` config file, not in argv. |
| Backend sandbox | `monero-wallet-rpc` and `monerod` run inside **bubblewrap** when available: whole filesystem read-only, writable only wallet/node/log/state directories, own PID/IPC/UTS namespaces. The bundled AppImage includes `bwrap`. |
| Binary authenticity | `hashes.txt` verified with `gpg`/`gpgv` against the pinned binaryFate fingerprint `81AC 591F E9C4 B65C 5806 AFC3 F0AF 4D46 2A0B DF92`; archive must match its SHA-256. Without a valid signature only the pinned release archive is accepted. |
| Downloads | TLS with system certificate verification, through Tor when Tor is enabled (required in Tor-only mode). |
| Node trust | Remote nodes use `--untrusted-daemon`. Onion nodes are preferred. When Tor is enabled, clearnet nodes are reached through Tor with the system CA bundle supplied to Monero. |
| Tor routing | **Off by default.** The “Route through Tor” checkbox in setup and in Connection details / Change node is the single source of truth: checked routes that node through Tor, unchecked connects directly. Unchecking Tor also turns off Tor-only mode; enabling Tor-only in Security settings turns Tor on. With Tor on and the Tor-only kill switch enabled, market/swap/remote-node/download requests fail with a clear message instead of leaking a direct connection. Local-node P2P traffic is not routed through Tor. |
| Encrypted vault & backups | AES-256-GCM + scrypt (n=2^15, r=8, p=1). Wrong passphrases and tampered files are rejected. |
| Clipboard | Seed copies clear after 90 s, transaction keys after 120 s (if unchanged). |
| Process memory | App, `monero-wallet-rpc`, `monerod` and Tor run non-dumpable (`PR_SET_DUMPABLE=0`) with core dumps disabled, blocking same-UID `ptrace`/`/proc/<pid>/mem` reads and crash dumps containing keys. |
| RPC credentials | The `0600` credential file is deleted as soon as the wallet RPC has read it at startup, so a same-user infostealer cannot harvest RPC credentials from disk while the wallet runs. |
| Session locking | Auto-lock on idle (default 5 min), `Ctrl+Shift+L` panic lock, and automatic lock on desktop screen-lock or suspend (D-Bus login1/ScreenSaver monitors). Locking clears the clipboard, closes the wallet in RPC (unloading keys) and drops the vault key. |
| Password policy | New wallets require at least 10 characters. Password entry fields are cleared after use. |
| Logs | `0600` inside `0700`; the seed is never logged. |
| Seed exposure | Shown only during setup, forced backup verification, and Menu → Show recovery seed (with confirmation). Only held in memory. |

### Threat model boundaries

- A remote node can see your IP address (unless you use Tor) and learns your
  view key, which lets it see your transactions. It cannot spend funds.
- **No software wallet is "unhackable".** While the wallet is unlocked, keys
  must exist in the memory of `monero-wallet-rpc`; a stealer/keylogger already
  running as your user can capture your password as you type it or act while
  the wallet is open. Non-dumpable processes and deleted RPC credentials stop
  simple credential/memory scraping, but they are mitigations, not a force
  field. For high-value funds use full-disk encryption, a strong password,
  lock/panic immediately, keep the machine clean, and ideally a hardware wallet
  or the air-gapped watch-only workflow (offline wallet signs, online machine
  submits). If an adversary has physical access while unlocked, memory
  extraction or evil-maid attacks are out of scope.
- Swaps: AnonRoute routes trades to independent third-party providers with
  their own KYC, limits and logging policies (ratings shown per route).
  AnonWallet is not affiliated with AnonRoute, CoinGecko or any node operator.
- Sandboxing depends on unprivileged user namespaces (bubblewrap) and is
  skipped with a visible note if unavailable. Tor-only mode does not route
  local-node peer traffic through Tor.
- This is mainnet-only; hardware wallets and multisig are not supported yet.

## Requirements

- Linux with Python 3.10+, GTK 3 (`python3-gi`, `gir1.2-gtk-3.0`).
- `python3-cryptography` (encrypted vault/backups; bundled in the AppImage).
- `gpg`/`gpgv` and `ca-certificates` for verifying downloads.
- Recommended: `tor` (bundled in the AppImage) and `bubblewrap` (bundled in the
  AppImage) for sandboxing.
- Local-node option: roughly 80–100 GB free disk space (pruned) and time to sync.

On Debian/Ubuntu/Pop!_OS:

```bash
sudo apt install python3-gi gir1.2-gtk-3.0 python3-cryptography gpg ca-certificates
sudo apt install tor bubblewrap   # recommended
```

## Run from the source tree

```bash
./run.sh
```

The vendored QR library is loaded automatically; no pip install is needed.

## Install for the current user (no root)

```bash
./install.sh
```

Installs to `~/.local/opt/anonwallet` with `~/.local/bin/anonwallet`, a desktop
entry and icons.

## Build / install an AppImage

```bash
./packaging/build-appimage.sh      # -> packaging/dist/AnonWallet-0.2.0-x86_64.AppImage
./packaging/install-appimage.sh    # installs to ~/Applications + menu entry
```

The AppImage bundles Python 3.12, GTK 3, PyGObject, typelibs, `cryptography`,
`gpgv` + the binaryFate keyring, `tor` and `bwrap`, so no Python, GTK, Tor or
bubblewrap packages are needed on the target machine. The launcher falls back
to `APPIMAGE_EXTRACT_AND_RUN=1` when FUSE 2 is missing.

Notes: built on Ubuntu 24.04 (requires glibc 2.39+: Ubuntu 24.04+, Fedora 40+,
Debian 13+). Monero CLI binaries are still downloaded, verified and stored under
`~/.local/share/anonwallet/bin` on first run.

## Build a .deb

```bash
./packaging/build-deb.sh
sudo apt install ./packaging/dist/anonwallet_0.2.0_all.deb
```

## First run

1. Choose **remote node** (pick a recommended node or enter your own; tick
   "Route through Tor" if you want Tor — off by default) or **local node**.
2. Choose **Create a new wallet**, **Restore from seed**, or **Watch-only**.
3. Set a wallet password (at least 10 characters).
4. Write the 25-word seed on paper, tick the box, and re-enter **6 random seed
   words** to verify the backup.
5. Use Receive for addresses, Send to transfer XMR, Invoicing for payment
   requests, History for transactions/proofs, Market for prices, Swap for
   swaps, and Node for the dashboard. Menu lets you toggle simple/advanced mode
   and light/dark theme.

If a backup step is interrupted, the next unlock forces the seed backup screen
again before the wallet opens.

Data locations (pre-rename `xmr-wallet` directories are migrated on first start):

```
~/.local/share/anonwallet/wallets/          wallet files (0600)
~/.local/share/anonwallet/vault.enc         encrypted address book + swap history
~/.local/share/anonwallet/monero_fail_nodes.json  cached clearnet node list
~/.local/share/anonwallet/bin/              verified Monero binaries
~/.local/share/anonwallet/node/             local blockchain data
~/.local/state/anonwallet/logs/             logs (0600)
~/.local/state/anonwallet/tor/              AnonWallet-managed Tor data (if used)
~/.local/state/anonwallet/wallet-rpc.conf   ephemeral RPC credentials
~/.config/anonwallet/config.json            non-secret settings
```

If you forget the wallet password: restore from the encrypted `.anonbackup`, or
from the 25-word seed under a new name. The old encrypted wallet file cannot be
opened without the password.

## Tests

Core tests (no display needed, isolated temp directories):

```bash
python3 tests/core_smoke.py       # create/reopen/restore, amounts, permissions
python3 tests/advanced_smoke.py   # vault, backups, watch-only, subaddresses,
                                  # sandbox, private Tor start, Tor-only, rollback
```

UI tests under a headless X server:

```bash
Xvfb :99 -screen 0 1280x960x24 &
DISPLAY=:99 python3 tests/ui_flow.py pages   # wizard pages incl. watch-only
DISPLAY=:99 python3 tests/ui_flow.py create  # create wallet through the UI
DISPLAY=:99 python3 tests/ui_flow.py flow    # unlock + main window
DISPLAY=:99 python3 tests/ui_flow.py node    # local node dashboard + switching
DISPLAY=:99 python3 tests/ui_flow.py tabs    # market + swap tabs (needs network/Tor)
DISPLAY=:99 python3 tests/ui_flow.py backup  # forced seed backup on unlock
```

Screenshots are written to `$TMPDIR/anonwallet-screenshots` by default.

## Project layout

```
anonwallet/
  core/        RPC client, wallet/node supervisors, verified downloads,
               Tor manager, bubblewrap sandbox, encrypted vault, backups,
               monero: URIs, market client, AnonRoute client, node presets
  ui/          setup wizard, unlock, forced seed backup, main window, market
               and swap pages, contacts, QR widget, sparkline renderer
vendor/qrcode  Vendored pure-Python QR encoder (BSD-3-Clause)
android/       native Android app (Kotlin + Jetpack Compose, GPL-3.0)
packaging/     .deb and AppImage builders, installers, desktop entry, icon,
               third-party notices, release key and release assembly script
tests/         headless smoke and UI tests
.github/       CI workflow (desktop static checks + Android unit tests/build)
```

## Ideas for future releases

- Address book groups, per-subaddress balance breakdowns.
- Payment proof export bundles and accounting CSV.
- Multisig wallets and hardware-wallet support (Ledger/Trezor).
- Duress/decoy wallets and an app-level vault passphrase (separate from the
  wallet password).
- Price alerts; swap notifications when the window is closed via tray.
- I2P support, Tor onion P2P hidden service for the local node.
- Reproducible builds and an independent security audit.
- Android: QR scanner, market prices, address book, hardware-wallet support.

## License

Desktop application code: MIT. The Android app in `android/` is GPL-3.0 because
it links the GPL-3.0 Monero Wallet SDK (full text in `android/LICENSE`).
Vendored `qrcode`: BSD-3-Clause. See `packaging/THIRD-PARTY` for all
third-party components. Monero is BSD-3-Clause and is downloaded separately.
Release checksums are signed with the AnonWallet Releases GPG key; the public
key is in `packaging/anonwallet-release-key.asc`.
