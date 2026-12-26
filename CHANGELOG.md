# Changelog

## Desktop 0.2.0 — 2026-12-26

### Highlights
- Self-custodial Monero wallet for Linux (AppImage + `.deb`) driving the
  official `monero-wallet-rpc` / `monerod` binaries, verified with OpenPGP-signed
  checksums.
- **Local or remote nodes**: one-click pruned local node, curated clearnet and
  onion nodes, live `monero.fail` node list, "Auto-pick fastest".
- **Fast, reliable connections**: login no longer waits on an unreachable node;
  switching node or Tor uses Monero's live `set_daemon` RPC and never asks for
  the password again. Tor is off by default and strictly follows its checkbox;
  a Tor-only kill switch blocks direct leaks when enabled.
- **Invoicing tab**: fresh subaddress per invoice, `monero:` link/QR, encrypted
  storage and automatic paid detection with notifications.
- **Receive tab**: labelled subaddresses, plain-address QR and copy.
- **Send**: address validation, `monero:` links, first-recipient check, fiat
  estimate, fee priorities, watch-only and file-based air-gapped signing,
  payment proofs.
- **Swap** via AnonRoute (onion mirror via Tor when enabled) with quotes,
  order tracking, order history and spread-vs-spot; **Market** prices from
  CoinGecko.
- **Security**: encrypted vault and `.anonbackup` backups (scrypt +
  AES-256-GCM), bubblewrap sandbox, non-dumpable processes, RPC credentials
  unlinked after startup, auto-lock on idle/screen-lock/suspend, Ctrl+Shift+L
  panic lock, clipboard clearing, minimum 10-character password, forced 6-word
  seed quiz after creation and on unverified unlock, printable backup sheet and
  recovery drill.
- **UI**: larger rounded window with adaptive sizing, redesigned dark
  "security console" theme with light toggle, sync percentage (100% when
  done), simple/advanced modes, glossary and scam checklist.
- **Release engineering**: MIT desktop license, GPL-3.0 Android app, GPG-signed
  release checksums, signed git tags, CI workflow.

## Android preview 0.1.3 — 2026-12-26

Native Kotlin + Jetpack Compose app built on the Monero Wallet SDK (GPL-3.0).

- Create wallet with on-device entropy, 25-word seed, forced 6-word quiz;
  restore from seed with optional restore height or creation date.
- AES-256-GCM wallet/vault encryption with PBKDF2-HMAC-SHA256 (210k rounds);
  password re-entry required to send or reveal the seed.
- Home with balances, sync percentage, node status and recent activity.
- Receive with subaddresses and locally rendered QR; Send with Low Fee /
  Standard / Fast, exact fee review, password confirmation and `monero:` links;
  History with details; Invoicing with automatic paid detection.
- Swap via AnonRoute with quotes, route selection, order creation and status
  polling; Tor via Orbot (off by default).
- **Sync reliability**: progress saved every 6 seconds during scanning and
  before node/Tor switches; single refresh loop; automatic wallet-engine
  reconnection; node switching no longer cancels an in-progress refresh.
- **Background sync**: checkbox next to sync status and option in More; keeps
  scanning while the phone is locked or app backgrounded with a foreground
  notification, then closes the session and removes the notification at 100%.
- UI locks when backgrounded, screenshots and cloud backups blocked, dark/light
  themes, custom bottom bar and single-line fee chips that fit large font sizes,
  "A" launcher/app icon.
