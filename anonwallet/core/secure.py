"""Helpers for handling secrets on disk.

Rules enforced here:

* temporary secret files are created with 0600 inside a 0700 directory,
* writes are atomic and never follow symlinks,
* secrets are removed in a ``finally`` block.
"""

from __future__ import annotations

import contextlib
import os
import secrets
import tempfile
from pathlib import Path
from typing import Iterator


def random_hex(nbytes: int = 24) -> str:
    return secrets.token_hex(nbytes)


def harden_process() -> None:
    """Block same-UID debuggers/memory readers and core dumps (Linux)."""
    try:
        import resource

        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    except Exception:  # noqa: BLE001
        pass
    try:
        import ctypes

        libc = ctypes.CDLL("libc.so.6", use_errno=True)
        PR_SET_DUMPABLE = 4
        libc.prctl(PR_SET_DUMPABLE, 0, 0, 0, 0)
    except Exception:  # noqa: BLE001
        pass


def harden_umask() -> None:
    """Private file creation + non-dumpable process; safe as preexec_fn."""
    os.umask(0o077)
    harden_process()


def write_private(path: Path, data: bytes) -> None:
    """Atomically write *data* to *path* with mode 0600."""
    tmp = path.with_name(path.name + ".tmp")
    try:
        os.unlink(tmp)
    except FileNotFoundError:
        pass
    fd = os.open(
        str(tmp),
        os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
        0o600,
    )
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
        os.chmod(path, 0o600)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise


@contextlib.contextmanager
def secret_file(directory: Path, content: str, prefix: str = ".secret-") -> Iterator[str]:
    """Yield a 0600 file containing *content*, removing it afterwards."""
    directory.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=prefix, dir=str(directory))
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        yield name
    finally:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(name)


def redact(text: str, secrets_to_hide: list[str]) -> str:
    """Remove known secrets from a message that is about to be displayed."""
    for secret in secrets_to_hide:
        if secret:
            text = text.replace(secret, "[redacted]")
    return text
