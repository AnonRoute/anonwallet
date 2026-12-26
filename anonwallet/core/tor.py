"""Tor discovery and an optional app-managed Tor process.

Preference order:
1. An already running Tor SOCKS listener (127.0.0.1:9050, then :9150).
2. A Tor binary (bundled in the AppImage, or system-installed) started by
   AnonWallet with its own data directory and a private SOCKS port.
"""

from __future__ import annotations

import os
import shutil
import socket
import subprocess
import threading
import time
from pathlib import Path

from .paths import BIN_DIR, LOG_DIR, STATE_DIR
from .secure import harden_umask

DEFAULT_PORTS = (9050, 9150)
_LOCK = threading.Lock()
_ENDPOINT: tuple[str, int] | None = None
_SOURCE = ""
_SERVICE: "TorService | None" = None


def _probe(port: int, timeout: float = 0.4) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=timeout):
            return True
    except OSError:
        return False


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def set_endpoint(host: str, port: int, source: str) -> None:
    global _ENDPOINT, _SOURCE
    with _LOCK:
        _ENDPOINT = (host, int(port))
        _SOURCE = source


def clear_endpoint() -> None:
    global _ENDPOINT, _SOURCE
    with _LOCK:
        _ENDPOINT = None
        _SOURCE = ""


def endpoint() -> tuple[str, int] | None:
    with _LOCK:
        return _ENDPOINT


def source_text() -> str:
    with _LOCK:
        return _SOURCE


def status_text() -> str:
    ep = endpoint()
    if ep is None:
        return "Tor: not available"
    kind = source_text() or "Tor"
    return f"Tor: {kind} on {ep[0]}:{ep[1]}"


def detect_external() -> tuple[str, int] | None:
    for port in DEFAULT_PORTS:
        if _probe(port):
            return ("127.0.0.1", port)
    return None


def find_tor() -> str | None:
    candidates: list[str] = []
    which = shutil.which("tor")
    if which:
        candidates.append(which)
    for path in ("/usr/bin/tor", "/usr/sbin/tor", "/usr/local/bin/tor"):
        candidates.append(path)
    for directory in sorted(BIN_DIR.glob("v*"), reverse=True):
        candidates.append(str(directory / "tor"))
    for candidate in candidates:
        if candidate and Path(candidate).is_file() and os.access(candidate, os.X_OK):
            return candidate
    return None


def configured_proxy() -> tuple[str, int] | None:
    """Return the Tor endpoint, detecting an external Tor if none is set yet."""
    ep = endpoint()
    if ep is not None:
        return ep
    external = detect_external()
    if external is not None:
        set_endpoint(external[0], external[1], "external Tor")
        return external
    return None


class TorService:
    """Starts a private Tor client when no external Tor is running."""

    def __init__(self) -> None:
        self.process: subprocess.Popen | None = None
        self.port: int | None = None
        self.owned = False
        self.log_path = LOG_DIR / "tor.log"
        self.data_dir = STATE_DIR / "tor"

    @property
    def running(self) -> bool:
        return self.process is not None and self.process.poll() is None

    def start(self, wait: float = 30.0) -> tuple[str, int] | None:
        external = detect_external()
        if external is not None:
            set_endpoint(external[0], external[1], "external Tor")
            return external
        if self.running and self.port:
            return ("127.0.0.1", self.port)
        tor_bin = find_tor()
        if not tor_bin:
            return None
        self.port = 9050 if not _probe(9050) else _free_port()
        self.data_dir.mkdir(parents=True, exist_ok=True)
        os.chmod(self.data_dir, 0o700)
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        os.chmod(LOG_DIR, 0o700)
        fd = os.open(
            str(self.log_path),
            os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW,
            0o600,
        )
        os.fchmod(fd, 0o600)
        args = [
            tor_bin,
            "--SocksPort", f"127.0.0.1:{self.port}",
            "--DataDirectory", str(self.data_dir),
            "--ClientOnly", "1",
            "--AvoidDiskWrites", "1",
            "--RunAsDaemon", "0",
            "--Log", f"notice file {self.log_path}",
        ]
        try:
            self.process = subprocess.Popen(
                args,
                stdin=subprocess.DEVNULL,
                stdout=fd,
                stderr=subprocess.STDOUT,
                start_new_session=True,
                preexec_fn=harden_umask,
            )
        finally:
            os.close(fd)
        deadline = time.monotonic() + wait
        while time.monotonic() < deadline:
            if self.process.poll() is not None:
                self.process = None
                return None
            if _probe(self.port):
                self.owned = True
                set_endpoint("127.0.0.1", self.port, "AnonWallet Tor")
                return ("127.0.0.1", self.port)
            time.sleep(0.25)
        self.stop()
        return None

    def stop(self) -> None:
        if self.process is not None:
            if self.process.poll() is None:
                self.process.terminate()
                try:
                    self.process.wait(timeout=2.0)
                except subprocess.TimeoutExpired:
                    try:
                        os.killpg(os.getpgid(self.process.pid), 9)
                    except OSError:
                        self.process.kill()
                    try:
                        self.process.wait(timeout=1.0)
                    except subprocess.TimeoutExpired:
                        pass
            self.process = None
        if self.owned:
            clear_endpoint()
            self.owned = False


def start_background() -> TorService:
    """Start Tor without blocking the caller (uses a background thread)."""
    global _SERVICE
    external = detect_external()
    if external is not None:
        set_endpoint(external[0], external[1], "external Tor")
        service = TorService()
        _SERVICE = service
        return service
    service = _SERVICE or TorService()
    _SERVICE = service

    def worker() -> None:
        try:
            service.start()
        except Exception:  # noqa: BLE001 - optional feature must not crash the app
            pass

    threading.Thread(target=worker, daemon=True, name="tor-start").start()
    return service


def managed_service() -> TorService | None:
    return _SERVICE


def stop_managed() -> None:
    global _SERVICE
    if _SERVICE is not None:
        try:
            _SERVICE.stop()
        except Exception:  # noqa: BLE001
            pass
        _SERVICE = None
