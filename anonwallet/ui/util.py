"""Small GTK helpers shared by the windows."""

from __future__ import annotations

import threading
from datetime import datetime
from typing import Any, Callable

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, Gio, GLib, Gtk, Pango  # noqa: E402


def run_async(
    task: Callable[[], Any],
    on_success: Callable[[Any], None] | None = None,
    on_error: Callable[[BaseException], None] | None = None,
) -> None:
    """Run *task* off the GTK thread and deliver the result on it."""

    def worker() -> None:
        try:
            result = task()
        except BaseException as exc:  # noqa: BLE001 - reported to the UI
            if on_error is not None:
                GLib.idle_add(on_error, exc)
        else:
            if on_success is not None:
                GLib.idle_add(on_success, result)

    threading.Thread(target=worker, daemon=True).start()


def show_message(
    parent: Gtk.Window | None,
    kind: Gtk.MessageType,
    title: str,
    secondary: str = "",
) -> None:
    dialog = Gtk.MessageDialog(
        transient_for=parent,
        modal=True,
        message_type=kind,
        buttons=Gtk.ButtonsType.CLOSE,
        text=title,
    )
    if secondary:
        dialog.format_secondary_text(secondary)
    dialog.run()
    dialog.destroy()


def show_error(parent: Gtk.Window | None, title: str, secondary: str = "") -> None:
    show_message(parent, Gtk.MessageType.ERROR, title, secondary)


def show_info(parent: Gtk.Window | None, title: str, secondary: str = "") -> None:
    show_message(parent, Gtk.MessageType.INFO, title, secondary)


def copy_text(widget: Gtk.Widget, text: str, clear_after: int | None = None) -> None:
    """Copy text to the clipboard, optionally clearing it later if unchanged."""
    clipboard = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
    clipboard.set_text(text, -1)
    clipboard.store()
    if clear_after:
        def _clear():
            try:
                if clipboard.wait_for_text() == text:
                    clipboard.clear()
                    clipboard.store()
            except Exception:  # noqa: BLE001 - clipboard may be gone
                pass
            return False

        GLib.timeout_add_seconds(clear_after, _clear)


def notify(app, title: str, body: str = "") -> None:
    """Send a desktop notification if the session supports it."""
    try:
        note = Gio.Notification.new(title)
        if body:
            note.set_body(body)
        app.send_notification("anonwallet", note)
    except Exception:  # noqa: BLE001 - notifications are best-effort
        pass


def add_class(widget: Gtk.Widget, *names: str) -> None:
    context = widget.get_style_context()
    for name in names:
        context.add_class(name)


def make_monospace(widget: Gtk.Widget) -> None:
    attr = Pango.AttrList()
    attr.insert(Pango.attr_family_new("Monospace"))
    widget.set_attributes(attr) if hasattr(widget, "set_attributes") else None


def label(
    text: str = "",
    *,
    xalign: float = 0.0,
    wrap: bool = False,
    selectable: bool = False,
) -> Gtk.Label:
    widget = Gtk.Label(label=text, xalign=xalign)
    if wrap:
        widget.set_line_wrap(True)
        widget.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
        widget.set_max_width_chars(80)
    if selectable:
        widget.set_selectable(True)
    return widget


def heading(text: str) -> Gtk.Label:
    widget = label(text)
    add_class(widget, "heading")
    return widget


def dim(text: str = "", *, wrap: bool = True) -> Gtk.Label:
    widget = label(text, wrap=wrap)
    add_class(widget, "dim")
    return widget


def full_width(widget: Gtk.Widget) -> Gtk.Widget:
    widget.set_hexpand(True)
    return widget


def format_timestamp(value: Any) -> str:
    try:
        stamp = int(value or 0)
    except (TypeError, ValueError):
        return "—"
    if stamp <= 0:
        return "Pending"
    return datetime.fromtimestamp(stamp).strftime("%Y-%m-%d %H:%M")


def short_txid(txid: str) -> str:
    if len(txid) <= 20:
        return txid
    return txid[:10] + "…" + txid[-8:]


def confirm(
    parent: Gtk.Window | None,
    title: str,
    secondary: str,
    accept_label: str = "Continue",
    destructive: bool = False,
) -> bool:
    dialog = Gtk.MessageDialog(
        transient_for=parent,
        modal=True,
        message_type=Gtk.MessageType.QUESTION,
        buttons=Gtk.ButtonsType.NONE,
        text=title,
    )
    if secondary:
        dialog.format_secondary_text(secondary)
    dialog.add_button("Cancel", Gtk.ResponseType.CANCEL)
    button = dialog.add_button(accept_label, Gtk.ResponseType.OK)
    if destructive:
        add_class(button, "destructive-action")
    response = dialog.run()
    dialog.destroy()
    return response == Gtk.ResponseType.OK


def clear_children(container: Gtk.Container) -> None:
    for child in container.get_children():
        container.remove(child)

def run_seed_quiz(parent: Gtk.Window | None, seed: str, count: int = 6) -> bool:
    """Ask for random seed words to confirm the written backup."""
    words = (seed or "").split()
    if len(words) != 25:
        return False
    import random

    positions = sorted(random.sample(range(25), min(count, 25)))
    dialog = Gtk.Dialog(title="Confirm your recovery seed", transient_for=parent, modal=True)
    dialog.set_default_size(520, -1)
    content = dialog.get_content_area()
    content.set_border_width(16)
    content.set_spacing(10)
    content.pack_start(heading("Verify your written seed"), False, False, 0)
    content.pack_start(
        dim(
            f"Enter the {len(positions)} words at these positions exactly as you wrote "
            "them down. This confirms your backup is usable."
        ),
        False, False, 0,
    )
    grid = Gtk.Grid(column_spacing=10, row_spacing=8)
    entries: list[Gtk.Entry] = []
    for row_index, position in enumerate(positions):
        entry = Gtk.Entry()
        entry.set_width_chars(18)
        add_class(entry, "mono")
        grid.attach(label(f"Word #{position + 1}"), 0, row_index, 1, 1)
        grid.attach(entry, 1, row_index, 1, 1)
        entries.append(entry)
    content.pack_start(grid, False, False, 0)
    dialog.add_button("Cancel", Gtk.ResponseType.CANCEL)
    confirm = dialog.add_button("Confirm backup", Gtk.ResponseType.OK)
    add_class(confirm, "suggested-action")
    dialog.show_all()
    entries[0].grab_focus()
    verified = False
    while True:
        response = dialog.run()
        if response != Gtk.ResponseType.OK:
            break
        given = [entry.get_text().strip().lower() for entry in entries]
        if all(given[i] == words[positions[i]].lower() for i in range(len(positions))):
            verified = True
            break
        show_error(
            dialog,
            "That does not match",
            "Check the words at those positions in your written seed and try again.",
        )
    dialog.destroy()
    return verified
