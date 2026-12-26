"""Encrypted local vault (address book, swap order history).

Encrypted with AES-256-GCM using a key derived from the wallet password with
scrypt. The key lives only while the wallet is unlocked.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
from pathlib import Path
from typing import Any

from .paths import APP_DATA
from .secure import write_private

VAULT_FILE = APP_DATA / "vault.enc"
AAD = b"anonwallet-vault-v1"


class VaultError(Exception):
    pass


def derive_key(password: str, salt: bytes) -> bytes:
    try:
        return hashlib.scrypt(
            password.encode("utf-8"), salt=salt, n=2 ** 15, r=8, p=1, dklen=32,
            maxmem=96 * 1024 * 1024,
        )
    except (ValueError, MemoryError) as exc:
        raise VaultError("Could not derive an encryption key.") from exc


def aesgcm():
    try:
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    except Exception as exc:  # noqa: BLE001
        raise VaultError(
            "Encrypted storage needs the Python 'cryptography' package."
        ) from exc
    return AESGCM


class Vault:
    def __init__(self, path: Path, key: bytes, salt: bytes, data: dict[str, Any]):
        self.path = Path(path)
        self._key = key
        self._salt = salt
        self.data = data

    @classmethod
    def open(cls, password: str, path: Path | None = None) -> "Vault":
        path = Path(path or VAULT_FILE)
        AESGCM = aesgcm()
        salt = os.urandom(16)
        data: dict[str, Any] = {"version": 1, "address_book": [], "swap_orders": []}
        if path.exists():
            try:
                header = json.loads(path.read_text(encoding="utf-8"))
                salt = base64.b64decode(header["salt"])
                nonce = base64.b64decode(header["nonce"])
                ciphertext = base64.b64decode(header["ciphertext"])
            except Exception as exc:  # noqa: BLE001
                raise VaultError("The encrypted vault file is damaged.") from exc
            key = derive_key(password, salt)
            try:
                plain = AESGCM(key).decrypt(nonce, ciphertext, AAD)
                data = json.loads(plain.decode("utf-8"))
            except Exception as exc:  # noqa: BLE001
                raise VaultError(
                    "Could not decrypt the local vault with this wallet password."
                ) from exc
        else:
            key = derive_key(password, salt)
        if not isinstance(data, dict):
            data = {}
        data.setdefault("address_book", [])
        data.setdefault("swap_orders", [])
        data.setdefault("known_recipients", [])
        data.setdefault("invoices", [])
        return cls(path, key, salt, data)

    def save(self) -> None:
        AESGCM = aesgcm()
        nonce = os.urandom(12)
        plain = json.dumps(self.data, ensure_ascii=False).encode("utf-8")
        ciphertext = AESGCM(self._key).encrypt(nonce, plain, AAD)
        header = {
            "version": 1,
            "kdf": "scrypt",
            "salt": base64.b64encode(self._salt).decode("ascii"),
            "nonce": base64.b64encode(nonce).decode("ascii"),
            "ciphertext": base64.b64encode(ciphertext).decode("ascii"),
        }
        self.path.parent.mkdir(parents=True, exist_ok=True)
        write_private(self.path, json.dumps(header, indent=2).encode("utf-8"))

    # -- address book helpers ---------------------------------------------

    def contacts(self) -> list[dict[str, Any]]:
        book = self.data.get("address_book")
        return book if isinstance(book, list) else []

    def add_contact(self, name: str, address: str, note: str = "") -> None:
        name = (name or "").strip()
        address = (address or "").strip()
        if not name:
            raise VaultError("Enter a contact name.")
        for contact in self.contacts():
            if contact.get("address") == address and contact.get("name") == name:
                raise VaultError("That contact already exists.")
        self.contacts().append({
            "name": name[:80],
            "address": address,
            "note": (note or "").strip()[:200],
        })
        self.save()

    def remove_contact(self, name: str, address: str) -> None:
        book = self.contacts()
        self.data["address_book"] = [
            c for c in book
            if not (c.get("name") == name and c.get("address") == address)
        ]
        self.save()

    def known_recipients(self) -> list[str]:
        items = self.data.get("known_recipients")
        return items if isinstance(items, list) else []

    def remember_recipient(self, address: str) -> None:
        address = (address or "").strip()
        if not address or address in self.known_recipients():
            return
        self.data["known_recipients"] = self.known_recipients() + [address]
        self.save()

    def invoices(self) -> list[dict[str, Any]]:
        items = self.data.get("invoices")
        return items if isinstance(items, list) else []

    def set_invoices(self, invoices: list[dict[str, Any]]) -> None:
        self.data["invoices"] = invoices
        self.save()

    # -- swap history helpers ---------------------------------------------

    def swap_orders(self) -> list[dict[str, Any]]:
        orders = self.data.get("swap_orders")
        return orders if isinstance(orders, list) else []

    def remember_swap_order(self, summary: dict[str, Any]) -> None:
        order_id = str(summary.get("id") or "")
        if not order_id:
            return
        orders = [o for o in self.swap_orders() if str(o.get("id")) != order_id]
        orders.insert(0, summary)
        self.data["swap_orders"] = orders[:100]
        self.save()
