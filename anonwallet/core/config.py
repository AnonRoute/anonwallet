"""Non-secret application configuration (JSON, mode 0600).

No key material, passwords or seeds are ever stored here.
"""

from __future__ import annotations

import json
from typing import Any

from .paths import CONFIG_FILE
from .secure import write_private

DEFAULTS: dict[str, Any] = {
    "version": 2,
    "onboarded": False,
    "wallet_name": None,
    "network": "mainnet",
    "node_mode": "remote",          # "remote" | "local"
    "remote_host": "cakexmrl7bonq7ovjka5kuwuyd3f7qnkz6z6s6dmsy3uckwra7bvggyd.onion",
    "remote_port": 18081,
    "use_tor": False,
    "local_prune": True,
    "binaries_version": None,       # directory name under bin/
    "last_wallet": None,
    "fiat_currency": "usd",         # market tab display currency
    "swap_order": None,             # {"id": "..."} for tracking a swap order
    "auto_lock_seconds": 300,       # 0 disables idle auto-lock
    "tor_only": False,              # kill switch: never go direct when Tor is unavailable
    "sandbox": True,                # wrap wallet-rpc/monerod with bubblewrap when possible
    "wallet_restore_height": 0,     # restore height recorded for encrypted backups
    "backup_verified_wallets": [],  # wallet names whose seed backup was verified
    "theme": "dark",                # "dark" | "light"
    "advanced_mode": True,          # False hides power-user features
}


def load() -> dict[str, Any]:
    cfg = dict(DEFAULTS)
    try:
        raw = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return cfg
    except (OSError, ValueError):
        # A corrupt config must never prevent access to funds.
        return cfg
    if isinstance(raw, dict):
        cfg.update({k: v for k, v in raw.items() if k in DEFAULTS})
        try:
            legacy = int(raw.get("version", 1) or 1) < 2
        except (TypeError, ValueError):
            legacy = True
        if legacy:
            # v1 defaulted to Tor for everything; stop forcing Tor.
            cfg["use_tor"] = False
            cfg["tor_only"] = False
            cfg["version"] = 2
            try:
                save(cfg)
            except OSError:
                pass
    return cfg


def save(cfg: dict[str, Any]) -> None:
    data = {key: cfg.get(key, default) for key, default in DEFAULTS.items()}
    payload = json.dumps(data, indent=2, sort_keys=True).encode("utf-8")
    write_private(CONFIG_FILE, payload)


def get_node_address(cfg: dict[str, Any]) -> str:
    host = str(cfg.get("remote_host", "")).strip()
    port = int(cfg.get("remote_port") or 18089)
    return f"{host}:{port}"
