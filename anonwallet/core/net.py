"""Small HTTPS client with optional SOCKS5 support.

Using the standard library directly lets the wallet download binaries and
query the daemon through Tor without a browser engine or extra dependencies.
TLS certificates are always verified with the system trust store.
"""

from __future__ import annotations

import json
import os
import socket
import ssl
import struct
from pathlib import Path
from typing import Callable
from urllib.parse import urljoin, urlsplit

USER_AGENT = "anonwallet/0.2"
MAX_REDIRECTS = 5


class FetchError(Exception):
    pass


def tor_proxy(timeout: float = 0.6) -> tuple[str, int] | None:
    """Return the active Tor SOCKS5 endpoint, if Tor is available."""
    from .tor import configured_proxy

    return configured_proxy()


def _recv_exact(sock: socket.socket, count: int) -> bytes:
    chunks = []
    remaining = count
    while remaining > 0:
        chunk = sock.recv(remaining)
        if not chunk:
            raise FetchError("connection closed unexpectedly")
        chunks.append(chunk)
        remaining -= len(chunk)
    return b"".join(chunks)


def _socks5_connect(
    proxy_host: str,
    proxy_port: int,
    host: str,
    port: int,
    timeout: float,
) -> socket.socket:
    sock = socket.create_connection((proxy_host, proxy_port), timeout=timeout)
    try:
        sock.sendall(b"\x05\x01\x00")
        if _recv_exact(sock, 2) != b"\x05\x00":
            raise FetchError("SOCKS proxy rejected authentication")
        host_bytes = host.encode("idna")
        request = (
            b"\x05\x01\x00\x03"
            + bytes([len(host_bytes)])
            + host_bytes
            + struct.pack(">H", port)
        )
        sock.sendall(request)
        head = _recv_exact(sock, 4)
        if head[0] != 5 or head[1] != 0:
            raise FetchError(f"SOCKS proxy refused connection (code {head[1]})")
        atyp = head[3]
        if atyp == 1:
            _recv_exact(sock, 4)
        elif atyp == 3:
            _recv_exact(sock, _recv_exact(sock, 1)[0])
        elif atyp == 4:
            _recv_exact(sock, 16)
        else:
            raise FetchError("SOCKS proxy sent an unknown address type")
        _recv_exact(sock, 2)
        return sock
    except BaseException:
        sock.close()
        raise


def _connect(host: str, port: int, socks: tuple[str, int] | None, timeout: float) -> socket.socket:
    if socks:
        return _socks5_connect(socks[0], socks[1], host, port, timeout)
    return socket.create_connection((host, port), timeout=timeout)


def _read_head(stream) -> tuple[int, dict[str, str]]:
    status_line = stream.readline(65536)
    if not status_line:
        raise FetchError("empty response")
    parts = status_line.decode("iso-8859-1").split(" ", 2)
    if len(parts) < 2:
        raise FetchError("malformed HTTP status line")
    try:
        code = int(parts[1])
    except ValueError:
        raise FetchError("malformed HTTP status code")
    headers: dict[str, str] = {}
    while True:
        line = stream.readline(65536)
        if not line or line in (b"\r\n", b"\n"):
            break
        name, _, value = line.partition(b":")
        headers[name.decode("iso-8859-1").strip().lower()] = value.decode(
            "iso-8859-1"
        ).strip()
    return code, headers


def _iter_body(stream, headers: dict[str, str], chunk_size: int = 65536):
    if headers.get("transfer-encoding", "").lower() == "chunked":
        while True:
            size_line = stream.readline(65536)
            if not size_line:
                break
            try:
                size = int(size_line.split(b";")[0].strip(), 16)
            except ValueError:
                raise FetchError("malformed chunked response")
            if size == 0:
                # Consume trailers.
                while True:
                    trailer = stream.readline(65536)
                    if not trailer or trailer in (b"\r\n", b"\n"):
                        break
                break
            while size > 0:
                data = stream.read(min(size, chunk_size))
                if not data:
                    raise FetchError("truncated chunked response")
                size -= len(data)
                yield data
            stream.read(2)  # trailing CRLF
        return
    length = headers.get("content-length")
    if length is not None:
        remaining = int(length)
        while remaining > 0:
            data = stream.read(min(remaining, chunk_size))
            if not data:
                raise FetchError("truncated response")
            remaining -= len(data)
            yield data
        return
    while True:
        data = stream.read(chunk_size)
        if not data:
            break
        yield data


def _open_request(
    method: str,
    url: str,
    data: bytes | None,
    socks: tuple[str, int] | None,
    timeout: float,
    extra_headers: dict[str, str] | None,
):
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https"):
        raise FetchError(f"unsupported URL scheme: {parts.scheme}")
    host = parts.hostname
    if not host:
        raise FetchError("URL has no host")
    if host.endswith(".onion") and not socks:
        raise FetchError("onion address requires a Tor SOCKS proxy")
    port = parts.port or (443 if parts.scheme == "https" else 80)
    path = parts.path or "/"
    if parts.query:
        path += "?" + parts.query

    sock = _connect(host, port, socks, timeout)
    try:
        if parts.scheme == "https":
            context = ssl.create_default_context()
            sock = context.wrap_socket(sock, server_hostname=host)
        headers = {
            "Host": host if port in (80, 443) else f"{host}:{port}",
            "User-Agent": USER_AGENT,
            "Accept": "*/*",
            "Accept-Encoding": "identity",
            "Connection": "close",
        }
        if extra_headers:
            headers.update(extra_headers)
        if data is not None:
            headers["Content-Length"] = str(len(data))
        request = [f"{method} {path} HTTP/1.1"]
        request += [f"{name}: {value}" for name, value in headers.items()]
        request.append("")
        request.append("")
        sock.sendall("\r\n".join(request).encode("iso-8859-1") + (data or b""))
        stream = sock.makefile("rb")
        code, response_headers = _read_head(stream)
        return sock, stream, code, response_headers
    except BaseException:
        sock.close()
        raise


def fetch_bytes(
    url: str,
    *,
    method: str = "GET",
    data: bytes | None = None,
    socks: tuple[str, int] | None = None,
    timeout: float = 20.0,
    max_bytes: int = 4 * 1024 * 1024,
    headers: dict[str, str] | None = None,
) -> tuple[str, bytes]:
    """Fetch a small resource, following redirects. Returns (final_url, body)."""
    current = url
    for _ in range(MAX_REDIRECTS + 1):
        sock, stream, code, response_headers = _open_request(
            method, current, data, socks, timeout, headers
        )
        try:
            if code in (301, 302, 303, 307, 308):
                location = response_headers.get("location")
                if not location:
                    raise FetchError("redirect without Location header")
                current = urljoin(current, location)
                if code == 303:
                    method, data = "GET", None
                continue
            if code != 200:
                raise FetchError(f"HTTP {code} for {current}")
            buffer = bytearray()
            for chunk in _iter_body(stream, response_headers):
                buffer.extend(chunk)
                if len(buffer) > max_bytes:
                    raise FetchError("response larger than expected")
            return current, bytes(buffer)
        finally:
            stream.close()
            sock.close()
    raise FetchError("too many redirects")


def fetch_to_file(
    url: str,
    destination: Path,
    *,
    socks: tuple[str, int] | None = None,
    timeout: float = 60.0,
    progress: Callable[[int, int | None], None] | None = None,
) -> tuple[str, int]:
    """Download *url* to *destination* atomically. Returns (final_url, size)."""
    current = url
    for _ in range(MAX_REDIRECTS + 1):
        sock, stream, code, response_headers = _open_request(
            "GET", current, None, socks, timeout, None
        )
        try:
            if code in (301, 302, 303, 307, 308):
                location = response_headers.get("location")
                if not location:
                    raise FetchError("redirect without Location header")
                current = urljoin(current, location)
                continue
            if code != 200:
                raise FetchError(f"HTTP {code} for {current}")
            total: int | None = None
            if "content-length" in response_headers:
                try:
                    total = int(response_headers["content-length"])
                except ValueError:
                    total = None
            part = destination.with_name(destination.name + ".part")
            destination.parent.mkdir(parents=True, exist_ok=True)
            done = 0
            fd = os.open(str(part), os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
            try:
                with os.fdopen(fd, "wb") as handle:
                    for chunk in _iter_body(stream, response_headers):
                        handle.write(chunk)
                        done += len(chunk)
                        if progress:
                            progress(done, total)
                    handle.flush()
                    os.fsync(handle.fileno())
                os.replace(part, destination)
                os.chmod(destination, 0o600)
            except BaseException:
                try:
                    os.unlink(part)
                except FileNotFoundError:
                    pass
                raise
            return current, done
        finally:
            stream.close()
            sock.close()
    raise FetchError("too many redirects")


def post_json(
    url: str,
    payload: dict,
    *,
    socks: tuple[str, int] | None = None,
    timeout: float = 15.0,
) -> dict:
    body = json.dumps(payload).encode("utf-8")
    _, raw = fetch_bytes(
        url,
        method="POST",
        data=body,
        socks=socks,
        timeout=timeout,
        headers={"Content-Type": "application/json"},
    )
    try:
        return json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise FetchError("invalid JSON response")
