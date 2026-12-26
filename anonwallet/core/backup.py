"""Encrypted .anonbackup files (scrypt + AES-256-GCM).

A backup contains the wallet seed, address, name and restore height, so it can
restore the wallet without the original wallet file or password. The backup
passphrase is independent of the wallet password.
"""

from __future__ import annotations

import base64
import json
import os
import time
import zlib
from pathlib import Path
from typing import Any

from .secure import write_private
from .vault import aesgcm, derive_key

FORMAT = "anonwallet-backup"
VERSION = 1
AAD = b"anonwallet-backup-v1"


class BackupError(Exception):
    pass


def create_backup(
    path: str | Path,
    passphrase: str,
    *,
    wallet_name: str,
    address: str,
    seed: str,
    restore_height: int = 0,
) -> None:
    if not passphrase or len(passphrase) < 8:
        raise BackupError("Choose a backup passphrase of at least 8 characters.")
    words = (seed or "").split()
    if len(words) != 25:
        raise BackupError("This wallet does not expose a 25-word seed to back up.")
    payload = {
        "app": "anonwallet",
        "version": VERSION,
        "created_at": int(time.time()),
        "wallet_name": wallet_name,
        "address": address,
        "seed": " ".join(words),
        "restore_height": int(restore_height or 0),
    }
    compressed = zlib.compress(json.dumps(payload).encode("utf-8"), 9)
    salt = os.urandom(16)
    nonce = os.urandom(12)
    key = derive_key(passphrase, salt)
    ciphertext = aesgcm()(key).encrypt(nonce, compressed, AAD)
    header = {
        "format": FORMAT,
        "version": VERSION,
        "kdf": "scrypt",
        "kdf_params": {"n": 2 ** 15, "r": 8, "p": 1},
        "salt": base64.b64encode(salt).decode("ascii"),
        "nonce": base64.b64encode(nonce).decode("ascii"),
        "ciphertext": base64.b64encode(ciphertext).decode("ascii"),
    }
    path = Path(path)
    write_private(path, json.dumps(header, indent=2).encode("utf-8"))


def read_backup(path: str | Path, passphrase: str) -> dict[str, Any]:
    try:
        header = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise BackupError("This is not a readable AnonWallet backup file.") from exc
    if not isinstance(header, dict) or header.get("format") != FORMAT:
        raise BackupError("This file is not an AnonWallet backup.")
    try:
        salt = base64.b64decode(header["salt"])
        nonce = base64.b64decode(header["nonce"])
        ciphertext = base64.b64decode(header["ciphertext"])
    except Exception as exc:  # noqa: BLE001
        raise BackupError("The backup file is damaged.") from exc
    key = derive_key(passphrase or "", salt)
    try:
        compressed = aesgcm()(key).decrypt(nonce, ciphertext, AAD)
        payload = json.loads(zlib.decompress(compressed).decode("utf-8"))
    except Exception as exc:  # noqa: BLE001
        raise BackupError("Wrong backup passphrase, or the file is corrupted.") from exc
    if not isinstance(payload, dict) or "seed" not in payload or "address" not in payload:
        raise BackupError("The backup contents are incomplete.")
    if len(str(payload.get("seed", "")).split()) != 25:
        raise BackupError("The backup seed is invalid.")
    return payload


def build_backup_sheet_html(
    *, wallet_name: str, address: str, seed: str, restore_height: int = 0,
    created: int | None = None,
) -> str:
    """Printable plain-HTML seed backup sheet (contains the plaintext seed)."""
    import html
    import time as _time

    words = (seed or "").split()
    if len(words) != 25:
        raise BackupError("This wallet has no 25-word seed to print.")
    stamp = _time.strftime("%Y-%m-%d %H:%M UTC", _time.gmtime(created or _time.time()))
    rows = []
    for i in range(5):
        cells = []
        for j in range(5):
            index = i * 5 + j
            cells.append(
                f"<td class='n'>{index + 1:02d}</td><td class='w'>{html.escape(words[index])}</td>"
            )
        rows.append("<tr>" + "".join(cells) + "</tr>")
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>AnonWallet backup - {html.escape(wallet_name)}</title>
<style>
 body {{ font-family: sans-serif; color: #111; margin: 28px; max-width: 820px; }}
 h1 {{ font-size: 22px; }} h2 {{ font-size: 15px; margin-top: 22px; }}
 .warn {{ border: 2px solid #b91c1c; color: #b91c1c; padding: 10px 12px; font-weight: 700; }}
 .box {{ border: 1px solid #333; padding: 10px 12px; font-family: monospace; font-size: 13px; word-break: break-all; }}
 table {{ border-collapse: collapse; width: 100%; margin-top: 8px; }}
 td {{ border: 1px solid #bbb; padding: 7px 8px; font-family: monospace; font-size: 15px; }}
 td.n {{ width: 36px; color: #555; text-align: right; font-size: 12px; }}
 td.w {{ font-weight: 700; }}
 ol, ul {{ line-height: 1.55; }}
 .small {{ color: #555; font-size: 12px; }}
 @media print {{ body {{ margin: 10mm; }} }}
</style></head><body>
<h1>AnonWallet recovery sheet</h1>
<p class="warn">CONFIDENTIAL: Anyone with these 25 words can spend all XMR in this wallet.
Store this paper offline, never photograph it, and never type the words into a website or chat.</p>
<p><b>Wallet name:</b> {html.escape(wallet_name)}<br>
<b>Created:</b> {stamp}<br>
<b>Restore height:</b> {int(restore_height or 0)}</p>
<h2>Receiving address (for verification only)</h2>
<div class="box">{html.escape(address)}</div>
<h2>25-word recovery seed</h2>
<table>{''.join(rows)}</table>
<h2>How to restore</h2>
<ol>
<li>Install AnonWallet (or official Monero software) from a trusted source.</li>
<li>Choose <b>Restore from seed</b>, enter the 25 words in this exact order.</li>
<li>Enter the restore height above if you know it (0 rescans the whole chain).</li>
<li>Compare the restored receiving address with the one printed above.</li>
</ol>
<h2>Safety notes</h2>
<ul>
<li>AnonWallet, Monero developers and exchanges will never ask for your seed.</li>
<li>No one can recover these words for you if this sheet is lost.</li>
<li>Consider storing a second copy in a separate secure place.</li>
</ul>
<p class="small">Generated by AnonWallet. Plain-text backup sheet — print it, then delete the HTML file.</p>
</body></html>
"""
