"""Filesystem locations used by the wallet.

Everything sensitive lives under a 0700 directory; wallet files themselves are
created by Monero with 0600 permissions.
"""

from __future__ import annotations

import os
from pathlib import Path

APP_ID = "anonwallet"
LEGACY_APP_ID = "xmr-wallet"  # pre-rename data directory, migrated on startup


def _xdg(var: str, fallback: str) -> Path:
    value = os.environ.get(var)
    base = Path(value).expanduser() if value else Path.home() / fallback
    return base


DATA_HOME = _xdg("XDG_DATA_HOME", ".local/share")
CONFIG_HOME = _xdg("XDG_CONFIG_HOME", ".config")
STATE_HOME = _xdg("XDG_STATE_HOME", ".local/state")

APP_DATA = DATA_HOME / APP_ID
CONFIG_DIR = CONFIG_HOME / APP_ID
STATE_DIR = STATE_HOME / APP_ID

BIN_DIR = APP_DATA / "bin"
WALLET_DIR = APP_DATA / "wallets"
NODE_DIR = APP_DATA / "node"
DOWNLOAD_DIR = APP_DATA / "downloads"
LOG_DIR = STATE_DIR / "logs"

CONFIG_FILE = CONFIG_DIR / "config.json"

# Directories that must exist before anything else runs.
_REQUIRED = (APP_DATA, CONFIG_DIR, STATE_DIR, BIN_DIR, WALLET_DIR, LOG_DIR)
_PRIVATE = _REQUIRED + (DOWNLOAD_DIR,)


def _migrate_legacy() -> None:
    """Move data, config and state from the pre-rename directory name."""
    for base in (DATA_HOME, CONFIG_HOME, STATE_HOME):
        old = base / LEGACY_APP_ID
        new = base / APP_ID
        if old.is_dir() and not new.exists():
            try:
                old.rename(new)
            except OSError:
                pass


def ensure_dirs() -> None:
    _migrate_legacy()
    for path in _REQUIRED:
        path.mkdir(parents=True, exist_ok=True)
    for path in _PRIVATE:
        path.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(path, 0o700)
        except OSError:
            pass
    # Remove password files left behind by an interrupted restore.
    try:
        for stale in WALLET_DIR.glob(".pw-*"):
            try:
                stale.unlink()
            except OSError:
                pass
    except OSError:
        pass
