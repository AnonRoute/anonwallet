"""Best-effort sandboxing of backend processes with bubblewrap (bwrap)."""

from __future__ import annotations

import functools
import os
import shutil
import signal
import subprocess
import time
from pathlib import Path

from . import policy
from .paths import BIN_DIR

_BWRAP_CANDIDATES = ("/usr/bin/bwrap", "/usr/local/bin/bwrap", "/bin/bwrap")


def find_bwrap() -> str | None:
    which = shutil.which("bwrap")
    candidates = ([which] if which else []) + list(_BWRAP_CANDIDATES)
    for directory in sorted(BIN_DIR.glob("v*"), reverse=True):
        candidates.append(str(directory / "bwrap"))
    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            return candidate
    return None


@functools.lru_cache(maxsize=1)
def _probe(path: str) -> bool:
    try:
        result = subprocess.run(
            [
                path, "--ro-bind", "/", "/", "--dev", "/dev", "--proc", "/proc",
                "--tmpfs", "/tmp", "--unshare-pid", "--unshare-ipc", "--unshare-uts",
                "--share-net", "/bin/true",
            ],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=10,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return result.returncode == 0


def available() -> bool:
    path = find_bwrap()
    return bool(path) and _probe(path)


def summary() -> str:
    if available():
        return "available (bubblewrap)"
    if find_bwrap():
        return "installed but not usable here"
    return "not available"


def wrap(argv: list[str], writable: list[Path]) -> list[str]:
    """Wrap *argv* so it can only write to *writable* paths."""
    if not policy.sandbox():
        return argv
    bwrap = find_bwrap()
    if not bwrap or not _probe(bwrap):
        return argv
    args = [
        bwrap,
        "--ro-bind", "/", "/",
        "--dev", "/dev",
        "--proc", "/proc",
        "--tmpfs", "/tmp",
        "--unshare-pid",
        "--unshare-ipc",
        "--unshare-uts",
        "--share-net",
    ]
    seen: set[str] = set()
    for path in writable:
        text = str(Path(path))
        if text in seen:
            continue
        seen.add(text)
        try:
            Path(path).mkdir(parents=True, exist_ok=True)
        except OSError:
            continue
        args += ["--bind", text, text]
    args.append("--")
    args.extend(argv)
    return args


def terminate_process(process: subprocess.Popen | None, timeout: float = 15.0) -> None:
    """Terminate a backend process and every process in its session group.

    With bwrap the outer monitor can exit while the inner sandbox init and the
    wallet/node process are still alive in the same process group, so the whole
    group is signalled and verified after the monitor exits.
    """
    if process is None:
        return
    pid = process.pid
    try:
        own_group = os.getpgid(0)
    except OSError:
        own_group = -1
    try:
        pgid = os.getpgid(pid)
    except OSError:
        pgid = None
    if process.poll() is None:
        try:
            process.terminate()
        except OSError:
            pass
        try:
            process.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            pass
    if pgid is None or pgid == own_group or pgid != pid:
        return
    try:
        os.killpg(pgid, signal.SIGTERM)
    except OSError:
        return
    deadline = time.monotonic() + 0.35
    while time.monotonic() < deadline:
        try:
            os.killpg(pgid, 0)
        except OSError:
            return
        time.sleep(0.03)
    try:
        os.killpg(pgid, signal.SIGKILL)
    except OSError:
        pass
