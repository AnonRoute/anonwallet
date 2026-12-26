"""Address book management dialog backed by the encrypted local vault."""

from __future__ import annotations

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gtk  # noqa: E402

from ..core import amount as amount_mod
from . import util


class ContactsDialog(Gtk.Dialog):
    def __init__(self, main):
        super().__init__(title="Address book", transient_for=main, modal=True)
        self.main = main
        self.vault = main.vault
        self.set_default_size(640, 540)

        content = self.get_content_area()
        content.set_border_width(14)
        content.set_spacing(8)
        content.pack_start(util.heading("Address book"), False, False, 0)
        content.pack_start(
            util.dim(
                "Contacts are stored in the encrypted local vault (AES-256-GCM, key "
                "derived from your wallet password)."
            ),
            False, False, 0,
        )

        self.list_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroll.set_min_content_height(200)
        scroll.add(self.list_box)
        content.pack_start(scroll, True, True, 0)

        content.pack_start(Gtk.Separator(), False, False, 4)
        form = Gtk.Grid(column_spacing=8, row_spacing=6)
        self.name_entry = Gtk.Entry()
        self.name_entry.set_width_chars(28)
        self.name_entry.set_placeholder_text("Name (e.g. Alice)")
        self.address_entry = Gtk.Entry()
        self.address_entry.set_width_chars(50)
        self.address_entry.get_style_context().add_class("mono")
        self.address_entry.set_placeholder_text("4… or 8… Monero address")
        self.note_entry = Gtk.Entry()
        self.note_entry.set_width_chars(40)
        self.note_entry.set_placeholder_text("Note (optional)")
        form.attach(util.label("Name"), 0, 0, 1, 1)
        form.attach(self.name_entry, 1, 0, 1, 1)
        form.attach(util.label("Address"), 0, 1, 1, 1)
        form.attach(self.address_entry, 1, 1, 1, 1)
        form.attach(util.label("Note"), 0, 2, 1, 1)
        form.attach(self.note_entry, 1, 2, 1, 1)
        add_button = Gtk.Button(label="Add contact")
        add_button.get_style_context().add_class("suggested-action")
        add_button.set_halign(Gtk.Align.START)
        add_button.connect("clicked", self._add)
        form.attach(add_button, 1, 3, 1, 1)
        content.pack_start(form, False, False, 0)

        self.error = util.label("")
        self.error.set_line_wrap(True)
        self.error.get_style_context().add_class("warning")
        content.pack_start(self.error, False, False, 0)

        self.add_button("Close", Gtk.ResponseType.CLOSE)
        self._rebuild()

    def _rebuild(self) -> None:
        util.clear_children(self.list_box)
        contacts = self.vault.contacts() if self.vault is not None else []
        if not contacts:
            self.list_box.pack_start(util.dim("No contacts saved yet."), False, False, 0)
        for contact in contacts:
            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            row.get_style_context().add_class("card")
            info = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            name = util.label(str(contact.get("name") or "Contact"))
            name.get_style_context().add_class("title-large")
            info.pack_start(name, False, False, 0)
            address = util.label(str(contact.get("address") or ""), wrap=True, selectable=True)
            address.get_style_context().add_class("mono")
            info.pack_start(address, False, False, 0)
            if contact.get("note"):
                info.pack_start(util.dim(str(contact.get("note"))), False, False, 0)
            row.pack_start(info, True, True, 0)
            use_button = Gtk.Button(label="Use")
            use_button.set_valign(Gtk.Align.CENTER)
            use_button.connect("clicked", lambda _b, c=contact: self._use(c))
            delete_button = Gtk.Button(label="Delete")
            delete_button.set_valign(Gtk.Align.CENTER)
            delete_button.connect("clicked", lambda _b, c=contact: self._delete(c))
            row.pack_start(use_button, False, False, 0)
            row.pack_start(delete_button, False, False, 0)
            self.list_box.pack_start(row, False, False, 0)
        self.list_box.show_all()

    def _add(self, _button) -> None:
        self.error.set_text("")
        if self.vault is None:
            self.error.set_text("The encrypted vault is unavailable.")
            return
        try:
            address = amount_mod.validate_address(self.address_entry.get_text().strip())
            self.vault.add_contact(
                self.name_entry.get_text(), address, self.note_entry.get_text()
            )
        except Exception as exc:  # noqa: BLE001
            self.error.set_text(str(exc))
            return
        self.name_entry.set_text("")
        self.address_entry.set_text("")
        self.note_entry.set_text("")
        self._rebuild()
        self.main._refresh_contacts_combo()

    def _delete(self, contact: dict) -> None:
        if self.vault is None:
            return
        try:
            self.vault.remove_contact(
                str(contact.get("name") or ""), str(contact.get("address") or "")
            )
        except Exception as exc:  # noqa: BLE001
            self.error.set_text(str(exc))
            return
        self._rebuild()
        self.main._refresh_contacts_combo()

    def _use(self, contact: dict) -> None:
        self.main.address_entry.set_text(str(contact.get("address") or ""))
        self.main._set_send_status(
            f"Recipient filled from address book: {contact.get('name', '')}", "dim"
        )
        self.response(Gtk.ResponseType.CLOSE)
