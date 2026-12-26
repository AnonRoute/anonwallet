"""QR code rendering without Cairo or Pillow.

The matrix comes from the vendored ``qrcode`` library; a minimal RGB PNG is
encoded with the standard library and loaded into a pixbuf.
"""

from __future__ import annotations

import struct
import zlib

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("GdkPixbuf", "2.0")
from gi.repository import GdkPixbuf, Gtk  # noqa: E402

import qrcode  # noqa: E402


def _png(width: int, height: int, rows: list[bytes]) -> bytes:
    raw = b"".join(b"\x00" + row for row in rows)

    def chunk(tag: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data))
            + tag
            + data
            + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
        )

    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(raw, 9))
        + chunk(b"IEND", b"")
    )


class QRCodeWidget(Gtk.Image):
    def __init__(self, size: int = 238):
        super().__init__()
        self._size = size
        self.set_size_request(size, size)
        self.set_halign(Gtk.Align.CENTER)

    def set_text(self, text: str) -> None:
        if not text:
            self.clear()
            return
        code = qrcode.QRCode(
            error_correction=qrcode.constants.ERROR_CORRECT_M,
            box_size=1,
            border=0,
        )
        code.add_data(text)
        code.make(fit=True)
        matrix = code.get_matrix()
        modules = len(matrix)
        quiet = 4
        total = modules + quiet * 2
        box = max(2, self._size // total)
        pixel_count = total * box

        white_row = b"\xff" * (pixel_count * 3)
        rows: list[bytes] = [white_row] * (quiet * box)
        for row in matrix:
            line = bytearray(b"\xff" * (pixel_count * 3))
            for col, value in enumerate(row):
                if not value:
                    continue
                start = (quiet + col) * box * 3
                line[start:start + box * 3] = b"\x00" * (box * 3)
            for _ in range(box):
                rows.append(bytes(line))
        rows.extend([white_row] * (quiet * box))

        loader = GdkPixbuf.PixbufLoader()
        loader.write(_png(pixel_count, len(rows), rows))
        loader.close()
        pixbuf = loader.get_pixbuf()
        self.set_from_pixbuf(pixbuf)
