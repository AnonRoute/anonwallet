"""Headless tests for AnonWallet's advanced security features.

Covers: encrypted vault, encrypted backups, monero: URIs, watch-only wallets,
subaddresses, sandboxed wallet-rpc, private Tor start and Tor-only enforcement.
"""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "vendor"))

TMP = Path(tempfile.mkdtemp(prefix="anonwallet-advanced-"))
os.environ["XDG_DATA_HOME"] = str(TMP / "data")
os.environ["XDG_STATE_HOME"] = str(TMP / "state")
os.environ["XDG_CONFIG_HOME"] = str(TMP / "config")

from anonwallet.core import backup, policy, sandbox, tor, uri  # noqa: E402
from anonwallet.core.binaries import find_installed  # noqa: E402
from anonwallet.core.paths import ensure_dirs  # noqa: E402
from anonwallet.core.vault import Vault, VaultError  # noqa: E402
from anonwallet.core.wallet import WalletError, WalletService  # noqa: E402

FAILURES: list[str] = []


def check(name: str, condition: bool, detail: str = "") -> None:
    print(("PASS  " if condition else "FAIL  ") + name + ("" if condition else f"  {detail}"))
    if not condition:
        FAILURES.append(name)


def raises(func, exc_type, contains: str = "") -> bool:
    try:
        func()
    except exc_type as exc:
        return contains.lower() in str(exc).lower() if contains else True
    except Exception:  # noqa: BLE001
        return False
    return False


def main() -> int:
    ensure_dirs()

    # monero: URIs
    address = "49zMUEL2oAVP6FG4CXXV2kVLoCQ4bR4RibRobB9UFJe5JXcv8oiZ6HWcsgDfTSyB9WSZQxgSoofU2dMgrAkRZuY12S67MaB"
    link = uri.build_monero_uri(address, "1.25", "Rent payment")
    parsed = uri.parse_monero_uri(link)
    check("uri roundtrip", parsed["address"] == address and parsed["amount"] == "1.25" and parsed["recipient_name"] == "Rent payment", link)
    check("uri plain", uri.build_monero_uri(address) == "monero:" + address)
    check("uri rejects garbage", raises(lambda: uri.parse_monero_uri("https://x"), ValueError))

    # encrypted vault
    vault = Vault.open("correcthorse9")
    vault.add_contact("Alice", address, "rent")
    reopened = Vault.open("correcthorse9")
    check("vault contact persisted", len(reopened.contacts()) == 1 and reopened.contacts()[0]["name"] == "Alice")
    check("vault wrong password rejected", raises(lambda: Vault.open("wrongpassword"), VaultError))
    raw_vault = vault.path.read_bytes()
    check("vault encrypted at rest", address.encode() not in raw_vault and b"Alice" not in raw_vault)
    reopened.remove_contact("Alice", address)
    check("vault contact removed", len(Vault.open("correcthorse9").contacts()) == 0)

    # encrypted backup
    seed = " ".join(["abbey"] * 24 + ["abbey"])
    backup_path = TMP / "wallet.anonbackup"
    backup.create_backup(backup_path, "backup-pass-1", wallet_name="smoke", address=address, seed=seed, restore_height=1234)
    loaded = backup.read_backup(backup_path, "backup-pass-1")
    check("backup roundtrip", loaded["seed"] == seed and loaded["restore_height"] == 1234 and loaded["wallet_name"] == "smoke")
    check("backup wrong passphrase rejected", raises(lambda: backup.read_backup(backup_path, "nope-nope"), backup.BackupError))
    check("backup encrypted at rest", seed.split()[0].encode() not in backup_path.read_bytes() and address.encode() not in backup_path.read_bytes())
    tampered = TMP / "tampered.anonbackup"
    data = bytearray(backup_path.read_bytes())
    data[-20] = ord("A") if data[-20] != ord("A") else ord("B")
    tampered.write_bytes(bytes(data))
    check("backup tamper detected", raises(lambda: backup.read_backup(tampered, "backup-pass-1"), backup.BackupError))

    # wallet: sandbox, subaddress, watch-only, offline signing surface
    binaries = find_installed()
    if not binaries:
        print("No Monero binaries found.")
        return 2
    check("sandbox available", sandbox.available(), sandbox.summary())
    policy.set_sandbox(True)
    service = WalletService(binaries)
    service.start(None)
    try:
        cmdline = Path(f"/proc/{service.process.pid}/cmdline").read_bytes().decode(errors="replace")
        check("wallet-rpc runs inside bwrap", "bwrap" in cmdline and "monero-wallet-rpc" in cmdline)
        service.create("full", "correcthorse9")
        full_address = service.address()
        view_key = service.rpc.query_key("view_key")["key"]
        check("full wallet has seed", len(service.seed().split()) == 25)
        service.close()

        service.generate_watch_only("watch", "correcthorse9", full_address, view_key, 0)
        check("watch-only flag after generate", service.watch_only)
        check("watch-only address matches", service.address() == full_address)
        check("watch-only has no seed", raises(lambda: service.seed(), WalletError, "watch-only"))
        sub = service.create_subaddress("rent")
        addresses = service.addresses()
        check("subaddress created", sub["index"] == 1 and sub["address"][0] == "8" and len(addresses) == 2, str(sub.get("index")))
        check("subaddress labelled", any(a["label"] == "rent" for a in addresses))
        service.close()

        service.open("watch", "correcthorse9")
        check("watch-only detected on reopen", service.watch_only)
        check("watch-only cannot sign", raises(lambda: service.sign_transfer("00" * 16), WalletError))
        service.close()

        service.open("full", "correcthorse9")
        check("full wallet reopen not watch-only", not service.watch_only)
        check("invalid unsigned tx rejected", raises(lambda: service.sign_transfer("00" * 16), WalletError))
        check("invalid proof rejected", raises(lambda: service.check_tx_proof("00" * 32, full_address, "", "00" * 8), WalletError))
        service.close()

        # A failed creation attempt must not leave files that block a retry.
        from anonwallet.core.paths import WALLET_DIR

        def partial_create(name, password, restore_height=0):
            (WALLET_DIR / name).write_bytes(b"partial")
            (WALLET_DIR / (name + ".keys")).write_bytes(b"partial")
            raise WalletError("simulated failure after writing wallet files")

        service._create_with_cli = partial_create
        check(
            "failed create rolls back partial files",
            raises(lambda: service.create("partialtest", "correcthorse9"), WalletError, "simulated")
            and not (WALLET_DIR / "partialtest").exists()
            and not (WALLET_DIR / "partialtest.keys").exists(),
        )
        del service._create_with_cli
        service.create("partialtest", "correcthorse9", restore_height=50)
        check("retry with the same name works", service.address().startswith("4"))
        # live node switch on the open wallet via set_daemon (no reopen)
        try:
            service.set_daemon("127.0.0.1:1", use_tor=False, trusted=False)
            check("set_daemon local switch", service.daemon_address == "127.0.0.1:1")
        except Exception as exc:  # noqa: BLE001
            check("set_daemon local switch", False, str(exc))
        service.close()
    finally:
        service.stop()

    # Tor-only kill switch (simulate no Tor available)
    policy.set_tor_only(True)
    original_detect = tor.detect_external
    tor.clear_endpoint()
    tor.detect_external = lambda: None  # type: ignore[assignment]
    try:
        from anonwallet.core import market, swap

        check("tor-only blocks market", raises(lambda: market.fetch_market("usd"), market.MarketError, "tor-only"))
        check("tor-only blocks swaps", raises(lambda: swap.get_coins(), swap.SwapError, "tor-only"))

        # bundled/system Tor can be started privately when no external Tor runs
        tor_svc = tor.TorService()
        endpoint = tor_svc.start(wait=45)
        try:
            check("private Tor started", endpoint is not None and tor.endpoint() == endpoint, str(endpoint))
            check("private Tor discovered by clients", tor.configured_proxy() == endpoint)
        finally:
            tor_svc.stop()
        check("private Tor stopped", tor.endpoint() is None)
    finally:
        tor.detect_external = original_detect  # type: ignore[assignment]
        tor.clear_endpoint()
        policy.set_tor_only(True)

    public_endpoint = tor.configured_proxy()
    check("external Tor still available", public_endpoint == ("127.0.0.1", 9050), str(public_endpoint))
    return 1 if FAILURES else 0


if __name__ == "__main__":
    try:
        code = main()
    finally:
        shutil.rmtree(TMP, ignore_errors=True)
    raise SystemExit(code)
