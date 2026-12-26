"""Tiny pure-Python chart helpers (no cairo or Pillow needed)."""

from __future__ import annotations

import struct
import zlib


def _chunk(tag: bytes, data: bytes) -> bytes:
    return (
        struct.pack(">I", len(data))
        + tag
        + data
        + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
    )


def sparkline_png(
    prices: list[float],
    width: int = 620,
    height: int = 130,
    positive: bool = True,
) -> bytes | None:
    """Render a 7-day price line as a transparent RGBA PNG."""
    if not prices or len(prices) < 2:
        return None
    lo, hi = min(prices), max(prices)
    span = (hi - lo) or 1.0
    pad = 6
    plot_w = max(1, width - 1 - 2 * pad)
    plot_h = max(1, height - 1 - 2 * pad)
    count = len(prices)

    column_y: list[float] = []
    for x in range(width):
        t = min(1.0, max(0.0, (x - pad) / plot_w))
        pos = t * (count - 1)
        index = int(pos)
        frac = pos - index
        if index >= count - 1:
            value = prices[-1]
        else:
            value = prices[index] + (prices[index + 1] - prices[index]) * frac
        column_y.append(pad + (1.0 - (value - lo) / span) * plot_h)

    if positive:
        color = (38, 162, 105)
    else:
        color = (224, 27, 36)
    r, g, b = color

    rows: list[bytes] = []
    for y in range(height):
        row = bytearray(width * 4)
        for x in range(width):
            line_y = column_y[x]
            offset = x * 4
            if abs(y - line_y) <= 1.2:
                row[offset:offset + 4] = bytes((r, g, b, 255))
            elif y > line_y:
                row[offset:offset + 4] = bytes((r, g, b, 34))
        rows.append(bytes(row))

    raw = b"".join(b"\x00" + row for row in rows)
    header = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + _chunk(b"IHDR", header)
        + _chunk(b"IDAT", zlib.compress(raw, 6))
        + _chunk(b"IEND", b"")
    )
