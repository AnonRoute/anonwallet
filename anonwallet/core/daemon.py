"""Connecting to a Monero daemon and supervising a local ``monerod``."""

from __future__ import annotations

import os
import socket
import subprocess
import time
from pathlib import Path
from typing import Any

from .net import FetchError, post_json
from . import sandbox
from .paths import LOG_DIR, NODE_DIR
from .secure import harden_umask


class NodeError(Exception):
    pass


def tor_available(timeout: float = 0.6) -> bool:
    from .tor import configured_proxy

    return configured_proxy() is not None


def parse_node_address(value: str) -> tuple[str, int]:
    value = value.strip()
    if not value:
        raise ValueError("empty node address")
    if value.startswith("["):
        host, _, rest = value[1:].partition("]")
        port_text = rest.lstrip(":")
    else:
        host, separator, port_text = value.rpartition(":")
        if not separator:
            raise ValueError("node address must be host:port")
    if not host:
        raise ValueError("node address has no host")
    try:
        port = int(port_text)
    except ValueError:
        raise ValueError("node port must be a number") from None
    if not 1 <= port <= 65535:
        raise ValueError("node port out of range")
    return host, port


def get_info(
    host: str,
    port: int,
    socks: tuple[str, int] | None = None,
    timeout: float = 8.0,
) -> dict[str, Any] | None:
    """Ask a daemon for chain status. Returns None when unreachable."""
    if host.endswith(".onion") and not socks:
        return None
    schemes = ("https", "http") if port == 443 else ("http", "https")
    for scheme in schemes:
        url = f"{scheme}://{host}:{port}/json_rpc"
        try:
            reply = post_json(
                url,
                {"jsonrpc": "2.0", "id": "0", "method": "get_info"},
                socks=socks,
                timeout=timeout,
            )
        except (FetchError, OSError, TimeoutError, ValueError):
            continue
        result = reply.get("result") if isinstance(reply, dict) else None
        if isinstance(result, dict) and "height" in result:
            return result
    return None


class NodeService:
    """Runs a pruned local node in the user's data directory."""

    def __init__(self, monerod_path: str, rpc_port: int = 0, p2p_port: int = 0):
        self.path = monerod_path
        self.rpc_port = rpc_port or _free_port()
        self.p2p_port = p2p_port or _free_port()
        self.process: subprocess.Popen | None = None
        self.log_path = LOG_DIR / "monerod.log"

    def start(self, prune: bool = True, wait: float = 40.0, offline: bool = False) -> None:
        if self.process and self.process.poll() is None:
            return
        NODE_DIR.mkdir(parents=True, exist_ok=True)
        os.chmod(NODE_DIR, 0o700)
        args = [
            self.path,
            "--data-dir", str(NODE_DIR),
            "--rpc-bind-ip", "127.0.0.1",
            "--rpc-bind-port", str(self.rpc_port),
            "--p2p-bind-ip", "127.0.0.1",
            "--p2p-bind-port", str(self.p2p_port),
            "--non-interactive",
            "--no-igd",
            "--no-zmq",
            "--log-file", str(self.log_path),
            "--log-level", "1",
            "--max-log-file-size", "10485760",
            "--max-log-files", "2",
        ]
        if prune:
            args += ["--prune-blockchain", "--sync-pruned-blocks"]
        if offline:
            args.append("--offline")
        log_fd = _open_log(self.log_path)
        try:
            self.process = subprocess.Popen(
                sandbox.wrap(args, [NODE_DIR, LOG_DIR]),
                stdin=subprocess.DEVNULL,
                stdout=log_fd,
                stderr=subprocess.STDOUT,
                start_new_session=True,
                preexec_fn=harden_umask,
            )
        finally:
            os.close(log_fd)

        deadline = time.monotonic() + wait
        while time.monotonic() < deadline:
            if self.process.poll() is not None:
                raise NodeError(
                    "monerod exited during startup; see " + str(self.log_path)
                )
            if get_info("127.0.0.1", self.rpc_port, timeout=2) is not None:
                return
            time.sleep(0.5)
        raise NodeError("monerod did not become ready in time")

    def info(self) -> dict[str, Any] | None:
        return get_info("127.0.0.1", self.rpc_port, timeout=3)

    @property
    def running(self) -> bool:
        return self.process is not None and self.process.poll() is None

    def stop(self) -> None:
        if not self.process:
            return
        sandbox.terminate_process(self.process, timeout=2.0)
        self.process = None

    @property
    def address(self) -> str:
        return f"127.0.0.1:{self.rpc_port}"


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _open_log(path: Path) -> int:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    os.chmod(LOG_DIR, 0o700)
    fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW, 0o600)
    os.fchmod(fd, 0o600)
    return fd


def log_tail(path: Path, lines: int = 8) -> str:
    try:
        data = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return ""
    return "\n".join(data[-lines:])
