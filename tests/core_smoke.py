"""Headless core test: create, reopen and restore a wallet in a temp dir.

Usage: python3 tests/core_smoke.py
Requires Monero binaries either installed or already downloaded by the app.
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

TMP = Path(tempfile.mkdtemp(prefix="xmr-wallet-smoke-"))
os.environ["XDG_DATA_HOME"] = str(TMP / "data")
os.environ["XDG_STATE_HOME"] = str(TMP / "state")
os.environ["XDG_CONFIG_HOME"] = str(TMP / "config")

from anonwallet.core import amount  # noqa: E402
from anonwallet.core.binaries import find_installed  # noqa: E402
from anonwallet.core.paths import ensure_dirs, WALLET_DIR  # noqa: E402
from anonwallet.core.wallet import RPC_CONFIG, WalletService  # noqa: E402

FAILURES: list[str] = []


def check(name: str, condition: bool, detail: str = "") -> None:
    if condition:
        print(f"PASS  {name}")
    else:
        print(f"FAIL  {name} {detail}")
        FAILURES.append(name)


def main() -> int:
    ensure_dirs()
    binaries = find_installed()
    if not binaries:
        print("No Monero binaries found. Run the app once to download them.")
        return 2

    service = WalletService(binaries)
    service.start(None)  # offline: creation and keys need no node
    try:
        service.create("smoke", "correcthorse9")
        address = service.address()
        seed = service.seed()
        check("address shape", amount.validate_address(address) == address)
        check("seed words", len(seed.split()) == 25)

        service.close()
        service.open("smoke", "correcthorse9")
        check("reopen address", service.address() == address)

        service.close()
        service.restore("restored", "correcthorse9", seed, 0)
        check("restore address", service.address() == address)
        check("restore seed", service.seed() == seed)

        for name in ("smoke", "smoke.keys", "restored", "restored.keys"):
            mode = os.stat(WALLET_DIR / name).st_mode & 0o777
            check(f"mode 0600 {name}", mode == 0o600, oct(mode))
    finally:
        service.stop()

    check("rpc config removed", not RPC_CONFIG.exists())
    check("amount 1.5", amount.to_atomic("1.5") == 1_500_000_000_000)
    check("amount too precise rejected", _raises(lambda: amount.to_atomic("0.0000000000001")))
    check("comma rejected", _raises(lambda: amount.to_atomic("1,5")))
    check("address rejects short", _raises(lambda: amount.validate_address("4abc")))
    return 1 if FAILURES else 0


def _raises(func) -> bool:
    try:
        func()
    except ValueError:
        return True
    return False


if __name__ == "__main__":
    try:
        code = main()
    finally:
        shutil.rmtree(TMP, ignore_errors=True)
    raise SystemExit(code)
