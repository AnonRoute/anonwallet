"""Headless UI smoke test: launch the app, screenshot windows, quit.

Run under Xvfb:
    DISPLAY=:99 XDG_DATA_HOME=... python3 tests/ui_smoke.py setup|unlock|main
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "vendor"))

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GLib  # noqa: E402

from anonwallet.ui.app import WalletApplication  # noqa: E402

MODE = sys.argv[1] if len(sys.argv) > 1 else "setup"
OUT = Path(sys.argv[2]) if len(sys.argv) > 2 else Path(tempfile.gettempdir()) / "anonwallet-screenshots"


def screenshot(app) -> bool:
    for window in app.get_windows():
        if not window.get_mapped():
            continue
        gdk_window = window.get_window()
        if gdk_window is None:
            continue
        width = gdk_window.get_width()
        height = gdk_window.get_height()
        pixbuf = Gdk.pixbuf_get_from_window(gdk_window, 0, 0, width, height)
        if pixbuf is None:
            continue
        title = (window.get_title() or "window").replace(" ", "_").replace("/", "_")
        path = OUT / f"{MODE}-{title}.png"
        pixbuf.savev(str(path), "png", [], [])
        print("SHOT", path, width, height)
    app.quit()
    return False


app = WalletApplication()
if MODE == "main":
    # Assumes a wallet service is already prepared by the caller.
    pass
GLib.timeout_add(2800, screenshot, app)
app.run([sys.argv[0]])
