"""Wallet lifecycle: supervise ``monero-wallet-rpc`` and perform operations."""

from __future__ import annotations

import os
import re
import socket
import ssl
import subprocess
import time
from pathlib import Path
from typing import Any

from .amount import to_atomic, validate_address
from . import sandbox
from .daemon import log_tail
from .paths import LOG_DIR, STATE_DIR, WALLET_DIR
from .tor import configured_proxy
from .rpc import JsonRpcClient, RpcError
from .secure import harden_umask, random_hex, redact, secret_file, write_private
from . import amount as amount_mod

NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
RPC_LOG = LOG_DIR / "monero-wallet-rpc.log"
RPC_CONFIG = STATE_DIR / "wallet-rpc.conf"


class WalletError(Exception):
    pass


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _ca_bundle_path() -> str | None:
    try:
        paths = ssl.get_default_verify_paths()
    except Exception:  # noqa: BLE001
        paths = None
    candidates = []
    if paths is not None:
        candidates += [paths.cafile, paths.openssl_cafile]
    candidates += [
        "/etc/ssl/certs/ca-certificates.crt",
        "/etc/pki/tls/certs/ca-bundle.crt",
        "/etc/ssl/cert.pem",
    ]
    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            return str(candidate)
    return None


def _open_private_log(path: Path) -> int:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    os.chmod(LOG_DIR, 0o700)
    fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW, 0o600)
    os.fchmod(fd, 0o600)
    return fd


def _validate_name(name: str) -> str:
    name = (name or "").strip()
    if not NAME_RE.fullmatch(name) or name in (".", ".."):
        raise WalletError(
            "wallet name must be 1-64 characters: letters, digits, dot, dash "
            "or underscore, starting with a letter or digit"
        )
    return name


def _validate_password(password: str) -> str:
    if not isinstance(password, str) or len(password) < 10:
        raise WalletError("wallet password must be at least 10 characters")
    if len(password) > 256:
        raise WalletError("wallet password is too long")
    return password


class WalletService:
    """Owns exactly one local ``monero-wallet-rpc`` instance."""

    def __init__(self, binaries: dict[str, str]):
        missing = [name for name in ("monero-wallet-rpc", "monero-wallet-cli") if name not in binaries]
        if missing:
            raise WalletError("missing required binaries: " + ", ".join(missing))
        self.binaries = binaries
        self.process: subprocess.Popen | None = None
        self.rpc: JsonRpcClient | None = None
        self.port: int | None = None
        self.wallet_name: str | None = None
        self.daemon_address: str | None = None
        self._tor = False
        self._global_proxy = False
        self._pending_daemon: tuple[str, bool, bool] | None = None
        self.daemon_error = ""
        self.watch_only = False

    # -- process management -------------------------------------------------

    def start(
        self,
        node_address: str | None,
        *,
        use_tor: bool = False,
        trusted: bool = False,
        wait: float = 45.0,
        deferred: bool = False,
    ) -> None:
        if self.process and self.process.poll() is None:
            return
        tor_endpoint = configured_proxy() if use_tor else None
        if use_tor and tor_endpoint is None:
            raise WalletError(
                "Tor is enabled but no SOCKS proxy is available yet. "
                "Wait for Tor to start or disable the Tor-only mode in Security settings."
            )
        deferred_pending = bool(deferred and node_address)
        effective_address = "127.0.0.1:1" if deferred_pending else node_address
        effective_tor = False if deferred_pending else use_tor
        effective_trusted = False if deferred_pending else trusted
        self.port = _free_port()
        username = random_hex(8)
        password = random_hex(24)
        # Credentials go into a 0600 config file instead of argv so that other
        # local users cannot read them from /proc/<pid>/cmdline.
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        os.chmod(STATE_DIR, 0o700)
        write_private(RPC_CONFIG, f"rpc-login={username}:{password}\n".encode())
        args = [
            self.binaries["monero-wallet-rpc"],
            "--config-file", str(RPC_CONFIG),
            "--wallet-dir", str(WALLET_DIR),
            "--rpc-bind-ip", "127.0.0.1",
            "--rpc-bind-port", str(self.port),
            "--non-interactive",
            "--log-file", str(RPC_LOG),
            "--log-level", "1",
            "--max-log-file-size", "10485760",
            "--max-log-files", "2",
            "--shared-ringdb-dir", str(STATE_DIR / "ringdb"),
        ]
        if effective_address:
            args += [
                "--daemon-address", effective_address,
                "--daemon-ssl", "autodetect",
            ]
            args += ["--trusted-daemon"] if effective_trusted else ["--untrusted-daemon"]
        else:
            args.append("--offline")
        if effective_tor and tor_endpoint is not None:
            args += ["--proxy", f"{tor_endpoint[0]}:{tor_endpoint[1]}", "--no-dns"]
            host = ""
            if effective_address:
                host = effective_address.rsplit(":", 1)[0].strip("[]")
            if effective_address and not (host.endswith(".onion") or host.endswith(".i2p")):
                ca_bundle = _ca_bundle_path()
                if ca_bundle:
                    args += ["--daemon-ssl-ca-certificates", ca_bundle]
                else:
                    args += ["--daemon-ssl-allow-any-cert"]

        WALLET_DIR.mkdir(parents=True, exist_ok=True)
        os.chmod(WALLET_DIR, 0o700)
        log_fd = _open_private_log(RPC_LOG)
        try:
            self.process = subprocess.Popen(
                sandbox.wrap(args, [WALLET_DIR, LOG_DIR, STATE_DIR]),
                stdin=subprocess.DEVNULL,
                stdout=log_fd,
                stderr=subprocess.STDOUT,
                start_new_session=True,
                preexec_fn=harden_umask,
            )
        finally:
            os.close(log_fd)

        self.rpc = JsonRpcClient("127.0.0.1", self.port, username, password)
        self.daemon_address = node_address
        self._tor = use_tor
        self._global_proxy = bool(effective_tor and tor_endpoint is not None)
        self._pending_daemon = (node_address, use_tor, trusted) if deferred_pending else None
        try:
            self._wait_ready(wait)
        except BaseException:
            sandbox.terminate_process(self.process, timeout=10)
            self.process = None
            self.rpc = None
            self._pending_daemon = None
            try:
                os.unlink(RPC_CONFIG)
            except FileNotFoundError:
                pass
            raise

    def _wait_ready(self, timeout: float) -> None:
        assert self.process is not None and self.rpc is not None
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self.process.poll() is not None:
                raise WalletError(
                    "monero-wallet-rpc exited during startup:\n"
                    + log_tail(RPC_LOG)
                )
            try:
                self.rpc.get_version()
                # Monero parsed its credentials at startup; remove them from disk
                # so a same-user infostealer cannot read them while we run.
                try:
                    os.unlink(RPC_CONFIG)
                except OSError:
                    pass
                return
            except RpcError as exc:
                if exc.code == -1 and "authentication" in exc.message.lower():
                    raise WalletError("could not authenticate to the wallet RPC") from exc
            except OSError:
                pass
            time.sleep(0.3)
        raise WalletError("monero-wallet-rpc did not become ready in time")

    def stop(self, grace: float = 1.5) -> None:
        if self.rpc is not None:
            try:
                # Do not let a busy/hung RPC server delay exit; wallet-rpc
                # autosaves, and the process group is terminated below.
                self.rpc.call("stop_wallet", timeout=grace)
            except Exception:  # noqa: BLE001
                pass
        self.wallet_name = None
        self._pending_daemon = None
        self._global_proxy = False
        if self.process is not None:
            sandbox.terminate_process(self.process, timeout=grace)
            self.process = None
        self.rpc = None
        try:
            os.unlink(RPC_CONFIG)
        except FileNotFoundError:
            pass

    @property
    def running(self) -> bool:
        return self.process is not None and self.process.poll() is None

    # -- wallet lifecycle ---------------------------------------------------

    def _require_rpc(self) -> JsonRpcClient:
        if self.rpc is None:
            raise WalletError("wallet service is not running")
        return self.rpc

    def create(self, name: str, password: str, restore_height: int = 0) -> None:
        name = _validate_name(name)
        password = _validate_password(password)
        self._require_rpc()
        if self._wallet_exists(name):
            raise WalletError(f'a wallet named "{name}" already exists')
        if not 0 <= int(restore_height) <= 100_000_000:
            raise WalletError("restore height is out of range")
        try:
            self._create_with_cli(name, password, int(restore_height))
            self._require_rpc().open_wallet(name, password)
        except WalletError:
            self._cleanup_failed_create(name)
            raise
        except BaseException as exc:  # noqa: BLE001
            self._cleanup_failed_create(name)
            raise WalletError(f"Wallet creation failed: {exc}") from exc
        if not self._wallet_exists(name):
            self._cleanup_failed_create(name)
            raise WalletError(
                "Wallet creation failed: the wallet files were not written to disk."
            )
        self.wallet_name = name
        self.watch_only = False
        self._apply_pending_daemon()

    def _create_with_cli(self, name: str, password: str, restore_height: int) -> None:
        wallet_path = WALLET_DIR / name
        env = dict(os.environ)
        env.setdefault("LC_ALL", "C.UTF-8")
        with secret_file(WALLET_DIR, password + "\n", prefix=".pw-") as pw_file:
            create_args = [
                self.binaries["monero-wallet-cli"],
                "--generate-new-wallet", str(wallet_path),
                "--password-file", pw_file,
                "--restore-height", str(restore_height),
                "--mnemonic-language", "English",
                "--offline",
                "--log-file", str(LOG_DIR / "create.log"),
                "--log-level", "1",
            ]
            try:
                result = subprocess.run(
                    sandbox.wrap(create_args, [WALLET_DIR, LOG_DIR, STATE_DIR]),
                    input=b"exit\n",
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    timeout=180,
                    env=env,
                    preexec_fn=harden_umask,
                )
            except subprocess.TimeoutExpired:
                self._remove_wallet_files(name)
                raise WalletError("Wallet creation timed out.") from None
        if result.returncode != 0 or not self._wallet_exists(name):
            self._remove_wallet_files(name)
            detail = (result.stderr or b"").decode("utf-8", "replace")
            detail = "\n".join(detail.splitlines()[-4:]).strip()
            raise WalletError("Wallet creation failed" + (f":\n{detail}" if detail else "."))

    def _cleanup_failed_create(self, name: str) -> None:
        """Remove files left behind by a failed creation attempt."""
        try:
            if self.rpc is not None:
                self.rpc.close_wallet()
        except Exception:  # noqa: BLE001 - best effort cleanup
            pass
        self.wallet_name = None
        self.watch_only = False
        self._remove_wallet_files(name)

    def _apply_pending_daemon(self) -> None:
        pending = self._pending_daemon
        self._pending_daemon = None
        if not pending:
            return
        node_address, use_tor, trusted = pending
        try:
            self.set_daemon(node_address, use_tor=use_tor, trusted=trusted)
        except WalletError as exc:
            self.daemon_error = str(exc)

    def set_daemon(self, node_address: str, *, use_tor: bool = False, trusted: bool = False) -> None:
        """Switch the daemon of the open wallet at runtime (no password needed)."""
        rpc = self._require_rpc()
        if self.wallet_name is None:
            raise WalletError("Open a wallet before changing the node.")
        if self._global_proxy and not use_tor:
            raise WalletError(
                "This wallet backend uses a fixed Tor proxy and cannot switch to a "
                "direct or local node without reconnecting."
            )
        tor_endpoint = configured_proxy() if use_tor else None
        if use_tor and tor_endpoint is None:
            raise WalletError("Tor is enabled but not available yet.")
        proxy = ""
        if use_tor and not self._global_proxy:
            proxy = f"{tor_endpoint[0]}:{tor_endpoint[1]}"
        params: dict[str, Any] = {
            "address": node_address,
            "trusted": bool(trusted),
            "ssl_support": "autodetect",
            "proxy": proxy,
        }
        host = node_address.rsplit(":", 1)[0].strip("[]")
        if proxy and not (host.endswith(".onion") or host.endswith(".i2p")):
            ca_bundle = _ca_bundle_path()
            if ca_bundle:
                params["ssl_ca_file"] = ca_bundle
            else:
                params["ssl_allow_any_cert"] = True
        try:
            rpc.call("set_daemon", params, timeout=15)
        except RpcError as exc:
            raise WalletError(exc.message) from exc
        self.daemon_address = node_address
        self._tor = use_tor
        self.daemon_error = ""
        # Do not call the RPC "refresh" command here: the RPC server handles
        # requests one at a time and a refresh against a slow node would block
        # the UI. wallet-rpc's own background refresh thread picks up the new
        # daemon without blocking RPC calls.

    def open(self, name: str, password: str) -> None:
        name = _validate_name(name)
        if not password:
            raise WalletError("enter the wallet password")
        if not self._wallet_exists(name):
            raise WalletError(f'no wallet named "{name}" was found')
        try:
            self._require_rpc().open_wallet(name, password)
        except RpcError as exc:
            message = exc.message
            if "invalid password" in message.lower():
                raise WalletError("incorrect wallet password") from exc
            raise WalletError(message) from exc
        self.wallet_name = name
        self.watch_only = self._detect_watch_only()
        self._apply_pending_daemon()

    def _detect_watch_only(self) -> bool:
        if self.rpc is None:
            return False
        try:
            self.rpc.query_key("spend_key")
            return False
        except RpcError as exc:
            if "watch-only" in exc.message.lower() or exc.code == -29:
                return True
            return False

    def generate_watch_only(
        self,
        name: str,
        password: str,
        address: str,
        viewkey: str,
        restore_height: int = 0,
    ) -> None:
        name = _validate_name(name)
        password = _validate_password(password)
        address = validate_address(address)
        viewkey = (viewkey or "").strip().lower()
        if len(viewkey) != 64 or any(ch not in "0123456789abcdef" for ch in viewkey):
            raise WalletError("the view key must be 64 hexadecimal characters")
        if not 0 <= restore_height <= 100_000_000:
            raise WalletError("restore height is out of range")
        if self._wallet_exists(name):
            raise WalletError(f'a wallet named "{name}" already exists')
        try:
            self._require_rpc().generate_from_keys(
                name, password, address, viewkey, restore_height, spendkey=""
            )
        except RpcError as exc:
            raise WalletError(exc.message) from exc
        self.wallet_name = name
        self.watch_only = True
        self._apply_pending_daemon()

    def restore(
        self,
        name: str,
        password: str,
        seed: str,
        restore_height: int = 0,
        language: str = "English",
    ) -> None:
        name = _validate_name(name)
        password = _validate_password(password)
        words = (seed or "").split()
        if len(words) != 25:
            raise WalletError("a Monero mnemonic seed has 25 words")
        if any(len(word) > 60 or not word.isprintable() for word in words):
            raise WalletError("the seed contains invalid words")
        if not 0 <= restore_height <= 100_000_000:
            raise WalletError("restore height is out of range")
        if self._wallet_exists(name):
            raise WalletError(f'a wallet named "{name}" already exists')

        wallet_path = WALLET_DIR / name
        secret = " ".join(words)
        env = dict(os.environ)
        env.setdefault("LC_ALL", "C.UTF-8")
        try:
            with secret_file(WALLET_DIR, password + "\n", prefix=".pw-") as pw_file:
                restore_args = [
                        self.binaries["monero-wallet-cli"],
                        "--restore-deterministic-wallet",
                        "--generate-new-wallet", str(wallet_path),
                        "--password-file", pw_file,
                        "--restore-height", str(restore_height),
                        "--mnemonic-language", language,
                        "--offline",
                        "--log-file", str(LOG_DIR / "restore.log"),
                        "--log-level", "1",
                ]
                result = subprocess.run(
                    sandbox.wrap(restore_args, [WALLET_DIR, LOG_DIR, STATE_DIR]),
                    input=(secret + "\n\n\n").encode(),
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    timeout=900,
                    env=env,
                    preexec_fn=harden_umask,
                )
        except subprocess.TimeoutExpired:
            self._remove_wallet_files(name)
            raise WalletError("restoring the wallet timed out") from None

        if result.returncode != 0 or not self._wallet_exists(name):
            self._remove_wallet_files(name)
            detail = redact(
                (result.stderr or result.stdout or b"").decode("utf-8", "replace"),
                [secret],
            )
            detail = "\n".join(detail.splitlines()[-6:]).strip()
            raise WalletError(
                "could not restore the wallet; check that the seed is correct"
                + (f"\n\n{detail}" if detail else "")
            )
        try:
            self._require_rpc().open_wallet(name, password)
        except RpcError as exc:
            raise WalletError(exc.message) from exc
        self.wallet_name = name
        self.watch_only = False
        self._apply_pending_daemon()

    def close(self) -> None:
        if self.rpc is None or self.wallet_name is None:
            return
        try:
            self.rpc.close_wallet()
        except RpcError as exc:
            raise WalletError(exc.message) from exc
        self.wallet_name = None
        self.watch_only = False

    def _wallet_exists(self, name: str) -> bool:
        return (WALLET_DIR / name).exists() or (WALLET_DIR / (name + ".keys")).exists()

    def _remove_wallet_files(self, name: str) -> None:
        for path in (WALLET_DIR / name, WALLET_DIR / (name + ".keys")):
            try:
                path.unlink()
            except FileNotFoundError:
                pass

    # -- operations ---------------------------------------------------------

    def seed(self) -> str:
        try:
            return str(self._require_rpc().query_key("mnemonic")["key"])
        except RpcError as exc:
            if "watch-only" in exc.message.lower():
                raise WalletError(
                    "Watch-only wallets have no seed or spend key."
                ) from exc
            raise WalletError("could not read the wallet seed") from exc
        except KeyError as exc:
            raise WalletError("could not read the wallet seed") from exc

    def address(self) -> str:
        try:
            return str(self._require_rpc().get_address()["address"])
        except (RpcError, KeyError) as exc:
            raise WalletError("could not read the wallet address") from exc

    def addresses(self) -> list[dict[str, Any]]:
        try:
            result = self._require_rpc().get_address()
        except RpcError as exc:
            raise WalletError(exc.message) from exc
        addresses = result.get("addresses") or []
        items: list[dict[str, Any]] = []
        for entry in addresses:
            if not isinstance(entry, dict):
                continue
            items.append({
                "address": str(entry.get("address") or ""),
                "index": int(entry.get("address_index") or 0),
                "label": str(entry.get("label") or ""),
                "used": bool(entry.get("used")),
            })
        items.sort(key=lambda item: item["index"])
        if not items and result.get("address"):
            items = [{"address": str(result["address"]), "index": 0, "label": "Primary account", "used": False}]
        return items

    def create_subaddress(self, label: str) -> dict[str, Any]:
        label = (label or "").strip()
        if len(label) > 64:
            raise WalletError("label must be at most 64 characters")
        try:
            result = self._require_rpc().create_address(0, label)
        except RpcError as exc:
            raise WalletError(exc.message) from exc
        return {
            "address": str(result.get("address") or ""),
            "index": int(result.get("address_index") or 0),
            "label": label,
        }

    def balance(self) -> dict[str, int]:
        try:
            result = self._require_rpc().get_balance()
        except RpcError as exc:
            raise WalletError(exc.message) from exc
        return {
            "balance": int(result.get("balance", 0)),
            "unlocked": int(result.get("unlocked_balance", 0)),
        }

    def height(self) -> int:
        try:
            return int(self._require_rpc().get_height().get("height", 0))
        except (RpcError, ValueError) as exc:
            raise WalletError("could not read the wallet height") from exc

    def transfers(self) -> list[dict[str, Any]]:
        try:
            result = self._require_rpc().get_transfers()
        except RpcError as exc:
            raise WalletError(exc.message) from exc
        items: list[dict[str, Any]] = []
        seen_pairs: set[tuple[str, str]] = set()
        seen_tx: set[str] = set()
        directions = {
            "in": "in", "out": "out", "pending": "pending",
            "failed": "failed", "pool": "pool",
        }
        for bucket, direction in directions.items():
            for entry in result.get(bucket, []) or []:
                if not isinstance(entry, dict):
                    continue
                txid = str(entry.get("txid", ""))
                if txid:
                    if bucket in ("in", "out"):
                        if (txid, bucket) in seen_pairs:
                            continue
                        seen_pairs.add((txid, bucket))
                    elif txid in seen_tx:
                        # Pending/pool/failed copy of a listed transaction.
                        continue
                    seen_tx.add(txid)
                item = dict(entry)
                item["direction"] = direction
                items.append(item)
        items.sort(
            key=lambda item: (int(item.get("height") or 0), int(item.get("timestamp") or 0)),
            reverse=True,
        )
        return items

    def build_transfer(self, address: str, amount_text: str, priority: int = 0) -> dict[str, Any]:
        address = validate_address(address)
        atomic = to_atomic(amount_text)
        balances = self.balance()
        if atomic > balances["unlocked"]:
            raise WalletError(
                "amount exceeds the unlocked balance ("
                + amount_mod.format_atomic(balances["unlocked"])
                + " XMR)"
            )
        if self.watch_only:
            try:
                result = self._require_rpc().build_unsigned_transfer(address, atomic, priority)
            except RpcError as exc:
                raise WalletError(exc.message) from exc
            unsigned = str(result.get("unsigned_txset") or "")
            hexdigits = "0123456789abcdefABCDEF"
            if not unsigned or any(char not in hexdigits for char in unsigned):
                raise WalletError(
                    "The watch-only wallet did not return an unsigned transaction; "
                    "check that the node is reachable and synced."
                )
            return {
                "unsigned_txset": unsigned,
                "tx_blob": "",
                "tx_hash": "",
                "tx_key": "",
                "amount": int(result.get("amount") or atomic),
                "fee": int(result.get("fee") or 0),
                "address": address,
            }
        try:
            result = self._require_rpc().build_transfer(address, atomic, priority)
        except RpcError as exc:
            raise WalletError(exc.message) from exc
        blob = str(result.get("tx_blob") or "")
        if not blob or any(char not in "0123456789abcdefABCDEF" for char in blob):
            raise WalletError(
                "the wallet did not return a signed transaction; check that the "
                "node is reachable and synced"
            )
        return {
            "unsigned_txset": "",
            "tx_blob": blob,
            "tx_hash": str(result.get("tx_hash") or ""),
            "tx_key": str(result.get("tx_key") or ""),
            "amount": int(result.get("amount") or atomic),
            "fee": int(result.get("fee") or 0),
            "address": address,
        }

    def relay(self, tx_blob: str, expected_hash: str = "") -> str:
        try:
            result = self._require_rpc().relay_transfer(tx_blob)
        except RpcError as exc:
            raise WalletError(exc.message) from exc
        return str(result.get("tx_hash") or expected_hash)

    def tx_key(self, txid: str) -> str:
        try:
            return str(self._require_rpc().get_tx_key(txid).get("tx_key", ""))
        except (RpcError, KeyError) as exc:
            raise WalletError("could not read the transaction key") from exc

    def tx_proof(self, txid: str, address: str, message: str = "") -> str:
        try:
            return str(self._require_rpc().get_tx_proof(txid, address, message).get("signature", ""))
        except (RpcError, KeyError) as exc:
            raise WalletError("could not create a transaction proof") from exc

    def check_tx_proof(self, txid: str, address: str, message: str, signature: str) -> dict[str, Any]:
        txid = (txid or "").strip()
        address = (address or "").strip()
        signature = (signature or "").strip()
        if not txid or not address or not signature:
            raise WalletError("Transaction ID, address and signature are required.")
        try:
            result = self._require_rpc().check_tx_proof(txid, address, message or "", signature)
        except RpcError as exc:
            raise WalletError(exc.message) from exc
        return {
            "good": bool(result.get("good")),
            "received": int(result.get("received") or 0),
            "in_pool": bool(result.get("in_pool")),
            "confirmations": int(result.get("confirmations") or 0),
        }

    def sign_transfer(self, unsigned_hex: str) -> dict[str, Any]:
        data = "".join((unsigned_hex or "").split())
        if not data:
            raise WalletError("The unsigned transaction file is empty.")
        try:
            result = self._require_rpc().sign_transfer(data, export_raw=False, get_tx_keys=True)
        except RpcError as exc:
            raise WalletError(exc.message) from exc
        signed = str(result.get("signed_txset") or "")
        if not signed:
            raise WalletError("The wallet did not return a signed transaction.")
        return {
            "signed_txset": signed,
            "tx_hashes": [str(item) for item in (result.get("tx_hash_list") or [])],
            "tx_keys": [str(item) for item in (result.get("tx_key_list") or [])],
        }

    def submit_transfer(self, signed_hex: str) -> list[str]:
        data = "".join((signed_hex or "").split())
        if not data:
            raise WalletError("The signed transaction file is empty.")
        try:
            result = self._require_rpc().submit_transfer(data)
        except RpcError as exc:
            raise WalletError(exc.message) from exc
        return [str(item) for item in (result.get("tx_hash_list") or [])]

    def refresh(self) -> None:
        try:
            self._require_rpc().refresh()
        except RpcError as exc:
            raise WalletError(exc.message) from exc
