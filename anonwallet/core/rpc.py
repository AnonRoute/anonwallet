"""Minimal JSON-RPC client for the official ``monero-wallet-rpc``.

The daemon is only ever bound to 127.0.0.1 and protected with HTTP digest
authentication using credentials generated at startup. No external HTTP
library is required.
"""

from __future__ import annotations

import base64
import hashlib
import http.client
import json
import re
import secrets
import threading
from typing import Any


class RpcError(Exception):
    def __init__(self, code: int, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


_PARAM_RE = re.compile(r'([A-Za-z0-9_-]+)=(?:"([^"]*)"|([^,\s]+))')


def _parse_digest_challenge(header_value: str) -> dict[str, str]:
    scheme, _, rest = header_value.partition(" ")
    if scheme.lower() != "digest":
        return {}
    params: dict[str, str] = {}
    for match in _PARAM_RE.finditer(rest):
        params[match.group(1).lower()] = match.group(2) if match.group(2) is not None else match.group(3)
    return params


def _digest_authorization(
    challenge: dict[str, str],
    method: str,
    uri: str,
    username: str,
    password: str,
) -> str:
    realm = challenge.get("realm", "")
    nonce = challenge.get("nonce", "")
    algorithm = challenge.get("algorithm", "MD5")
    qop = challenge.get("qop", "")
    if qop:
        qop = qop.split(",")[0].strip()

    ha1 = hashlib.md5(f"{username}:{realm}:{password}".encode()).hexdigest()
    cnonce = secrets.token_hex(8)
    nc = "00000001"
    if algorithm.lower() == "md5-sess":
        ha1 = hashlib.md5(f"{ha1}:{nonce}:{cnonce}".encode()).hexdigest()
    ha2 = hashlib.md5(f"{method}:{uri}".encode()).hexdigest()

    if qop in ("auth", "auth-int"):
        response = hashlib.md5(
            f"{ha1}:{nonce}:{nc}:{cnonce}:{qop}:{ha2}".encode()
        ).hexdigest()
    else:
        response = hashlib.md5(f"{ha1}:{nonce}:{ha2}".encode()).hexdigest()

    parts = [
        f'username="{username}"',
        f'realm="{realm}"',
        f'nonce="{nonce}"',
        f'uri="{uri}"',
        f'response="{response}"',
    ]
    # Monero's compact digest parser is happiest with the RFC default; only
    # send the algorithm token when it is not MD5.
    if algorithm and algorithm.upper() != "MD5":
        parts.append(f"algorithm={algorithm}")
    if qop:
        parts.extend([f"qop={qop}", f"nc={nc}", f'cnonce="{cnonce}"'])
    return "Digest " + ", ".join(parts)


class JsonRpcClient:
    """Authenticated JSON-RPC client bound to one localhost port."""

    def __init__(
        self,
        host: str,
        port: int,
        username: str,
        password: str,
        path: str = "/json_rpc",
        timeout: float = 30.0,
    ):
        self.host = host
        self.port = port
        self.username = username
        self.password = password
        self.path = path
        self.timeout = timeout
        self._lock = threading.Lock()
        self._id = 0

    def _next_id(self) -> str:
        with self._lock:
            self._id += 1
            return str(self._id)

    def _post(
        self,
        conn: http.client.HTTPConnection,
        body: bytes,
        auth_header: str | None,
    ) -> tuple[int, list[str], bytes]:
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json",
            "Connection": "keep-alive",
            "User-Agent": "anonwallet/0.2",
        }
        if auth_header:
            headers["Authorization"] = auth_header
        conn.request("POST", self.path, body=body, headers=headers)
        response = conn.getresponse()
        data = response.read()
        challenges = response.msg.get_all("WWW-Authenticate") or []
        return response.status, challenges, data

    def call(self, method: str, params: dict[str, Any] | None = None, timeout: float | None = None) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "jsonrpc": "2.0",
            "id": self._next_id(),
            "method": method,
        }
        if params is not None:
            payload["params"] = params
        body = json.dumps(payload).encode("utf-8")

        old_timeout = self.timeout
        if timeout is not None:
            self.timeout = timeout
        conn = http.client.HTTPConnection(self.host, self.port, timeout=self.timeout)
        try:
            # The digest nonce is validated per connection, so the retry must
            # reuse the same TCP connection as the initial 401 response.
            status, challenges, data = self._post(conn, body, None)
            if status == 401:
                digest = None
                basic = None
                for header in challenges:
                    lowered = header.lower()
                    if lowered.startswith("digest") and digest is None:
                        digest = header
                    elif lowered.startswith("basic") and basic is None:
                        basic = header
                if digest:
                    auth = _digest_authorization(
                        _parse_digest_challenge(digest),
                        "POST",
                        self.path,
                        self.username,
                        self.password,
                    )
                elif basic:
                    token = base64.b64encode(
                        f"{self.username}:{self.password}".encode()
                    ).decode()
                    auth = "Basic " + token
                else:
                    raise RpcError(-1, "RPC authentication required")
                status, _, data = self._post(conn, body, auth)
        finally:
            conn.close()
            self.timeout = old_timeout

        if status == 401:
            raise RpcError(-1, "Wallet RPC authentication failed")
        try:
            reply = json.loads(data.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            raise RpcError(-1, f"Invalid response from wallet RPC (HTTP {status})")
        if not isinstance(reply, dict):
            raise RpcError(-1, "Unexpected response from wallet RPC")
        error = reply.get("error")
        if isinstance(error, dict):
            message = str(error.get("message") or "").strip()
            if not message:
                message = "wallet RPC error: " + json.dumps(reply)[:300]
            raise RpcError(int(error.get("code", -1)), message)
        result = reply.get("result")
        if result is None:
            raise RpcError(-1, "Empty response from wallet RPC")
        return result

    # -- convenience wrappers -------------------------------------------------

    def get_version(self) -> dict[str, Any]:
        return self.call("get_version", timeout=5)

    def create_wallet(self, filename: str, password: str, language: str = "English") -> None:
        self.call("create_wallet", {
            "filename": filename,
            "password": password,
            "language": language,
        }, timeout=120)

    def open_wallet(self, filename: str, password: str, autosave_current: bool = True) -> None:
        self.call("open_wallet", {
            "filename": filename,
            "password": password,
            "autosave_current": autosave_current,
        }, timeout=120)

    def close_wallet(self) -> None:
        self.call("close_wallet", {"autosave_current": True}, timeout=8)

    def stop_wallet(self) -> None:
        self.call("stop_wallet", timeout=30)

    def get_address(self, account_index: int = 0) -> dict[str, Any]:
        return self.call("get_address", {"account_index": account_index})

    def get_balance(self, account_index: int = 0) -> dict[str, Any]:
        return self.call("get_balance", {
            "account_index": account_index,
            "all_accounts": False,
        })

    def get_height(self) -> dict[str, Any]:
        return self.call("get_height")

    def query_key(self, key_type: str = "mnemonic") -> dict[str, Any]:
        return self.call("query_key", {"key_type": key_type})

    def get_transfers(self) -> dict[str, Any]:
        return self.call("get_transfers", {
            "in": True,
            "out": True,
            "pending": True,
            "failed": True,
            "pool": True,
        })

    def build_transfer(
        self,
        address: str,
        amount_atomic: int,
        priority: int = 0,
        account_index: int = 0,
    ) -> dict[str, Any]:
        return self.call("transfer", {
            "destinations": [{"amount": amount_atomic, "address": address}],
            "account_index": account_index,
            "priority": priority,
            "do_not_relay": True,
            "get_tx_key": True,
            "get_tx_hex": True,
            "get_tx_metadata": False,
        }, timeout=300)

    def relay_transfer(self, tx_blob: str) -> dict[str, Any]:
        return self.call("relay_tx", {"hex": tx_blob}, timeout=120)

    def get_tx_key(self, txid: str) -> dict[str, Any]:
        return self.call("get_tx_key", {"txid": txid})

    def get_tx_proof(self, txid: str, address: str, message: str = "") -> dict[str, Any]:
        return self.call("get_tx_proof", {
            "txid": txid,
            "address": address,
            "message": message,
        })

    def refresh(self) -> dict[str, Any]:
        return self.call("refresh", timeout=300)

    def create_address(self, account_index: int = 0, label: str = "") -> dict[str, Any]:
        return self.call("create_address", {
            "account_index": account_index,
            "label": label,
            "count": 1,
        })

    def label_address(self, minor_index: int, label: str, major_index: int = 0) -> dict[str, Any]:
        return self.call("label_address", {
            "index": {"major": major_index, "minor": minor_index},
            "label": label,
        })

    def check_tx_proof(self, txid: str, address: str, message: str, signature: str) -> dict[str, Any]:
        return self.call("check_tx_proof", {
            "txid": txid,
            "address": address,
            "message": message,
            "signature": signature,
        }, timeout=60)

    def generate_from_keys(self, filename: str, password: str, address: str, viewkey: str,
                           restore_height: int = 0, spendkey: str = "") -> dict[str, Any]:
        return self.call("generate_from_keys", {
            "filename": filename,
            "address": address,
            "viewkey": viewkey,
            "spendkey": spendkey,
            "password": password,
            "restore_height": restore_height,
            "language": "English",
        }, timeout=300)

    def build_unsigned_transfer(self, address: str, amount_atomic: int,
                                priority: int = 0, account_index: int = 0) -> dict[str, Any]:
        return self.call("transfer", {
            "destinations": [{"amount": amount_atomic, "address": address}],
            "account_index": account_index,
            "priority": priority,
            "do_not_relay": True,
            "get_tx_key": False,
            "get_tx_hex": False,
            "get_tx_metadata": False,
        }, timeout=300)

    def sign_transfer(self, unsigned_txset: str, export_raw: bool = False,
                      get_tx_keys: bool = True) -> dict[str, Any]:
        return self.call("sign_transfer", {
            "unsigned_txset": unsigned_txset,
            "export_raw": export_raw,
            "get_tx_keys": get_tx_keys,
        }, timeout=300)

    def submit_transfer(self, tx_data_hex: str) -> dict[str, Any]:
        return self.call("submit_transfer", {"tx_data_hex": tx_data_hex}, timeout=180)
