"""Download and verify the official Monero CLI binaries.

Trust chain:

1. ``hashes.txt`` is fetched and its OpenPGP signature is verified against the
   binaryFate key, whose fingerprint is pinned below.
2. The downloaded archive's SHA-256 must match the entry for its filename in
   that signed document.
3. Only the three executables the wallet needs are extracted.

If the signed hashes file cannot be fetched (e.g. offline), a previously pinned
hash for the exact archive name is accepted; anything else is refused.
"""

from __future__ import annotations

import hashlib
import hmac
import os
import platform
import posixpath
import re
import shutil
import subprocess
import tarfile
import tempfile
from pathlib import Path
from typing import Callable
from urllib.parse import urlsplit

from .net import FetchError, fetch_bytes, fetch_to_file
from .paths import BIN_DIR, DOWNLOAD_DIR
from .secure import write_private

HASHES_URL = "https://www.getmonero.org/downloads/hashes.txt"
CLI_BASE = "https://downloads.getmonero.org/cli/"

SIGNING_KEY_FPR = "81AC591FE9C4B65C5806AFC3F0AF4D462A0BDF92"
SIGNING_KEY_ASC = """-----BEGIN PGP PUBLIC KEY BLOCK-----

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
lmE0kDaYQqoBKXNXcybElBID8Q==
=tkJZ
-----END PGP PUBLIC KEY BLOCK-----
"""

# SHA-256 of v0.18.5.5 archives, taken from the signed hashes.txt at release
# time. Used only as an offline fallback for that exact filename.
PINNED_HASHES = {
    "monero-linux-x64-v0.18.5.5.tar.bz2": "143522112e46ff2a878e96986302da732fa51a34411e4a3a75e75c3775f82978",
    "monero-linux-armv8-v0.18.5.5.tar.bz2": "c306baca2b9d7aba723ce8091f88439cb521000b7c330704fff48cacb91da47b",
    "monero-linux-armv7-v0.18.5.5.tar.bz2": "2094a84dea46f0787671ba58e48370a75d399b509a12b3b3ed4f53f7352b133f",
    "monero-linux-riscv64-v0.18.5.5.tar.bz2": "cf9721709278d81ad5147eeb3f3e02ef7153c79c9b4cee9575669bbe826d1325",
    "monero-linux-x86-v0.18.5.5.tar.bz2": "ff287c4c60f238085f9524f336f76915dc856cfb2a90ef10dabb8ee4b62b25ac",
}

WANTED_BINARIES = ("monerod", "monero-wallet-rpc", "monero-wallet-cli")


class VerificationError(Exception):
    pass


def _arch_suffix() -> str:
    machine = platform.machine().lower()
    mapping = {
        "x86_64": "linux64",
        "amd64": "linux64",
        "aarch64": "linuxarm8",
        "arm64": "linuxarm8",
        "armv7l": "linuxarm7",
        "armv6l": "linuxarm7",
        "i386": "linux32",
        "i686": "linux32",
        "riscv64": "linuxriscv64",
    }
    if machine not in mapping:
        raise VerificationError(f"unsupported CPU architecture: {machine}")
    return mapping[machine]


def cli_download_url() -> str:
    return CLI_BASE + _arch_suffix()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _valid_signature_status(output: bytes) -> bool:
    for line in output.decode(errors="replace").splitlines():
        if not line.startswith("[GNUPG:] VALIDSIG "):
            continue
        fields = line.split()
        if SIGNING_KEY_FPR in fields:
            return True
    return False


def _verify_with_gpgv(hashes_path: Path, keyring: str) -> bool | None:
    """Verify with gpgv and a bundled keyring. None means gpgv is unavailable."""
    gpgv = shutil.which("gpgv")
    if not gpgv or not keyring or not Path(keyring).is_file():
        return None
    try:
        verified = subprocess.run(
            [gpgv, "--keyring", keyring, "--status-fd", "1", str(hashes_path)],
            capture_output=True,
            timeout=60,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if verified.returncode != 0:
        return False
    return _valid_signature_status(verified.stdout)


def _verify_signature(hashes_path: Path) -> bool:
    """Return True if the hashes file carries a valid binaryFate signature."""
    bundled_keyring = (
        os.environ.get("ANONWALLET_GPGV_KEYRING")
        or os.environ.get("XMR_WALLET_GPGV_KEYRING", "")
    )
    if bundled_keyring:
        result = _verify_with_gpgv(hashes_path, bundled_keyring)
        if result is not None:
            return result
    try:
        with tempfile.TemporaryDirectory(prefix="xmr-wallet-gpg-") as home:
            os.chmod(home, 0o700)
            imported = subprocess.run(
                ["gpg", "--batch", "--quiet", "--homedir", home, "--import", "-"],
                input=SIGNING_KEY_ASC.encode(),
                capture_output=True,
                timeout=60,
            )
            if imported.returncode != 0:
                return False
            verified = subprocess.run(
                [
                    "gpg", "--batch", "--homedir", home,
                    "--status-fd", "1", "--verify", str(hashes_path),
                ],
                capture_output=True,
                timeout=60,
            )
            if verified.returncode != 0:
                return False
            return _valid_signature_status(verified.stdout)
    except (OSError, subprocess.SubprocessError):
        return False


def parse_hashes(text: str) -> dict[str, str]:
    entries: dict[str, str] = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or line.startswith("-"):
            continue
        parts = line.split()
        if len(parts) == 2 and re.fullmatch(r"[0-9a-fA-F]{64}", parts[0]):
            entries[parts[1]] = parts[0].lower()
    return entries


def _extract(tarball: Path, version: str) -> dict[str, str]:
    destination = BIN_DIR / version
    destination.mkdir(parents=True, exist_ok=True)
    os.chmod(destination, 0o700)
    found: set[str] = set()
    try:
        archive = tarfile.open(tarball, "r:bz2")
    except (tarfile.TarError, OSError) as exc:
        raise VerificationError(f"cannot open archive: {exc}") from exc
    with archive:
        for member in archive.getmembers():
            if not member.isfile():
                continue
            base = posixpath.basename(member.name)
            if base not in WANTED_BINARIES:
                continue
            if member.name.startswith("/") or ".." in member.name.split("/"):
                raise VerificationError("archive contains an unsafe path")
            if member.size > 300 * 1024 * 1024:
                raise VerificationError("archive member is unexpectedly large")
            source = archive.extractfile(member)
            if source is None:
                raise VerificationError("cannot read archive member")
            target = destination / base
            fd = os.open(
                str(target),
                os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW,
                0o700,
            )
            with os.fdopen(fd, "wb") as handle:
                shutil.copyfileobj(source, handle, 1024 * 1024)
                handle.flush()
                os.fsync(handle.fileno())
            os.chmod(target, 0o755)
            found.add(base)
    missing = set(WANTED_BINARIES) - found
    if missing:
        raise VerificationError("archive is missing: " + ", ".join(sorted(missing)))
    return {name: str(destination / name) for name in WANTED_BINARIES}


def _is_executable(path: Path) -> bool:
    return path.is_file() and os.access(path, os.X_OK)


def _version_ok(path: str) -> bool:
    try:
        result = subprocess.run(
            [path, "--version"], capture_output=True, timeout=15, text=True
        )
    except (OSError, subprocess.SubprocessError):
        return False
    match = re.search(r"v(\d+)\.(\d+)\.(\d+)", result.stdout + result.stderr)
    if not match:
        return False
    return tuple(int(x) for x in match.groups()) >= (0, 18, 0)


def find_installed() -> dict[str, str] | None:
    """Locate a complete set of binaries, preferring app-owned copies."""
    candidates: list[Path] = []
    for directory in sorted(BIN_DIR.glob("v*"), reverse=True):
        for name in WANTED_BINARIES:
            candidates.append(directory / name)
    local_bin = Path.home() / ".local" / "bin"
    system = Path("/usr/bin")
    for name in WANTED_BINARIES:
        for directory in (local_bin, system):
            candidates.append(directory / name)
        which = shutil.which(name)
        if which:
            candidates.append(Path(which))

    found: dict[str, str] = {}
    for candidate in candidates:
        if candidate.name in found:
            continue
        if candidate.name not in WANTED_BINARIES:
            continue
        if _is_executable(candidate) and _version_ok(str(candidate)):
            found[candidate.name] = str(candidate)
        if len(found) == len(WANTED_BINARIES):
            return found
    return None


def installed_version() -> str | None:
    """Return the version directory name of app-owned binaries."""
    binaries = find_installed()
    if not binaries:
        return None
    path = Path(binaries["monerod"])
    if BIN_DIR in path.parents:
        return path.parent.name
    return "system"


def download_and_install(
    progress: Callable[[str, int, int | None], None],
    socks: tuple[str, int] | None = None,
) -> dict[str, str]:
    """Download, verify and install the official binaries."""
    DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)
    os.chmod(DOWNLOAD_DIR, 0o700)
    tarball = DOWNLOAD_DIR / "monero-cli.tar.bz2"

    try:
        final_url, _ = fetch_to_file(
            cli_download_url(),
            tarball,
            socks=socks,
            timeout=120,
            progress=lambda done, total: progress("download", done, total),
        )
    except FetchError as exc:
        raise VerificationError(f"download failed: {exc}") from exc

    filename = posixpath.basename(urlsplit(final_url).path)
    version_match = re.search(r"-(v\d+\.\d+\.\d+\.\d+)\.tar\.bz2$", filename)
    if not version_match:
        raise VerificationError(f"unexpected archive name: {filename}")
    version = version_match.group(1)

    progress("verify", 0, None)
    expected: str | None = None
    try:
        _, raw = fetch_bytes(HASHES_URL, socks=socks, timeout=30)
        hashes_path = DOWNLOAD_DIR / "hashes.txt"
        write_private(hashes_path, raw)
        try:
            if _verify_signature(hashes_path):
                expected = parse_hashes(raw.decode("utf-8", errors="replace")).get(filename)
        finally:
            try:
                os.unlink(hashes_path)
            except FileNotFoundError:
                pass
    except (FetchError, OSError):
        expected = None

    if expected is None:
        expected = PINNED_HASHES.get(filename)
        if expected is None:
            raise VerificationError(
                "could not verify the download: signed hashes unavailable and "
                "no pinned hash for this archive"
            )

    actual = sha256_file(tarball)
    if not hmac.compare_digest(actual, expected):
        try:
            os.unlink(tarball)
        except FileNotFoundError:
            pass
        raise VerificationError(
            "SHA-256 mismatch; the download was rejected and has been deleted"
        )

    progress("extract", 0, None)
    try:
        binaries = _extract(tarball, version)
    finally:
        try:
            os.unlink(tarball)
        except FileNotFoundError:
            pass
    progress("done", 1, 1)
    return binaries
