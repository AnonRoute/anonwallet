"""Invoicing tab: payment requests on fresh subaddresses with auto-paid detection."""

from __future__ import annotations

import time

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gtk  # noqa: E402

from ..core import amount as amount_mod
from ..core.secure import random_hex
from ..core.uri import build_monero_uri
from . import util
from .qr import QRCodeWidget

STATUS_LABELS = {"open": "Open", "paid": "Paid", "cancelled": "Cancelled"}


class InvoicePage(Gtk.ScrolledWindow):
    def __init__(self, main):
        super().__init__()
        self.main = main
        self.app = main.app
        self.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)

        self._busy = False
        self._selected_id = ""

        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        page.set_margin_start(20)
        page.set_margin_end(20)
        page.set_margin_top(12)
        page.set_margin_bottom(14)
        self.add(page)

        page.pack_start(util.heading("Invoicing"), False, False, 0)
        page.pack_start(
            util.dim(
                "Create payment requests on fresh subaddresses. Invoices are stored in the "
                "encrypted vault and marked paid automatically when matching funds arrive."
            ),
            False, False, 0,
        )

        # -- new invoice form --
        form = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        form.get_style_context().add_class("card")
        title = util.label("New invoice")
        title.get_style_context().add_class("title-large")
        form.pack_start(title, False, False, 0)
        grid = Gtk.Grid(column_spacing=10, row_spacing=8)
        self.amount_entry = Gtk.Entry()
        self.amount_entry.set_width_chars(18)
        self.amount_entry.set_placeholder_text("0.000000000000")
        self.note_entry = Gtk.Entry()
        self.note_entry.set_width_chars(34)
        self.note_entry.set_placeholder_text("Description / payer (optional)")
        self.note_entry.connect("activate", lambda *_: self._on_create())
        self.amount_entry.connect("activate", lambda *_: self._on_create())
        grid.attach(util.label("Amount (XMR)"), 0, 0, 1, 1)
        grid.attach(self.amount_entry, 1, 0, 1, 1)
        grid.attach(util.label("Description"), 0, 1, 1, 1)
        grid.attach(self.note_entry, 1, 1, 1, 1)
        form.pack_start(grid, False, False, 0)
        create_button = Gtk.Button(label="Create invoice")
        create_button.get_style_context().add_class("suggested-action")
        create_button.set_halign(Gtk.Align.START)
        create_button.connect("clicked", lambda *_: self._on_create())
        form.pack_start(create_button, False, False, 0)
        form.pack_start(
            util.dim("Each invoice gets its own fresh subaddress so payments are isolated and "
                     "can be matched automatically."),
            False, False, 0,
        )
        page.pack_start(form, False, False, 0)

        self.status = util.label("")
        self.status.set_line_wrap(True)
        page.pack_start(self.status, False, False, 0)

        # -- selected invoice detail --
        self.detail_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.detail_box.get_style_context().add_class("card")
        page.pack_start(self.detail_box, False, False, 0)
        self.detail_box.set_no_show_all(False)
        self.detail_box.hide()

        list_title = util.label("Saved invoices")
        list_title.get_style_context().add_class("title-large")
        page.pack_start(list_title, False, False, 4)
        self.list_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        page.pack_start(self.list_box, False, False, 0)

        self.refresh()

    # -- helpers ------------------------------------------------------------

    def _set_status(self, text: str, kind: str | None = None) -> None:
        context = self.status.get_style_context()
        for name in ("warning", "success", "dim"):
            context.remove_class(name)
        if kind:
            context.add_class(kind)
        self.status.set_text(text)

    def _invoices(self) -> list[dict]:
        vault = getattr(self.main, "vault", None)
        return vault.invoices() if vault is not None else []

    def _selected(self) -> dict | None:
        for invoice in self._invoices():
            if isinstance(invoice, dict) and str(invoice.get("id")) == self._selected_id:
                return invoice
        return None

    def refresh(self) -> None:
        if getattr(self.main, "_destroyed", False):
            return
        self._render_detail()
        self._render_list()

    def tick(self, ticks: int) -> None:
        if getattr(self.main, "_destroyed", False):
            return
        if ticks and ticks % 2 == 0:
            if any(inv.get("status") == "open" for inv in self._invoices()):
                self.main.refresh_history()

    # -- create -------------------------------------------------------------

    def _on_create(self, *_args) -> None:
        if self._busy:
            return
        if getattr(self.main, "vault", None) is None:
            self._set_status(
                "The encrypted vault is unavailable, so invoices cannot be saved.", "warning"
            )
            return
        text = self.amount_entry.get_text().strip()
        try:
            atomic = amount_mod.to_atomic(text)
        except ValueError as exc:
            self._set_status(str(exc), "warning")
            return
        amount_text = amount_mod.format_atomic(atomic)
        note = self.note_entry.get_text().strip()[:120]
        invoice_id = random_hex(3)
        label = f"invoice-{invoice_id}"
        self._busy = True
        self._set_status("Creating a fresh subaddress for this invoice…", "dim")

        def work():
            return self.main.service.create_subaddress(label)

        def done(result) -> None:
            self._busy = False
            if self.main._destroyed:
                return
            vault = self.main.vault
            if vault is None:
                return
            invoice = {
                "id": invoice_id,
                "address": str(result.get("address") or ""),
                "address_index": int(result.get("index") or 0),
                "amount": amount_text,
                "note": note,
                "created_at": int(time.time()),
                "status": "open",
                "paid_txid": "",
                "paid_amount": "",
                "paid_at": 0,
            }
            try:
                vault.set_invoices([invoice] + vault.invoices())
            except Exception as exc:  # noqa: BLE001
                self._set_status(f"Could not save the invoice: {exc}", "warning")
                return
            self._selected_id = invoice_id
            self.amount_entry.set_text("")
            self.note_entry.set_text("")
            self._set_status(
                f"Invoice {invoice_id} created on subaddress #{invoice['address_index']}.",
                "success",
            )
            self.refresh()
            self.main.refresh_state()
            self.main.refresh_history()

        def failed(exc: BaseException) -> None:
            self._busy = False
            if self.main._destroyed:
                return
            self._set_status(str(exc) or "Could not create the invoice.", "warning")

        util.run_async(work, done, failed)

    # -- rendering ----------------------------------------------------------

    def _render_detail(self) -> None:
        util.clear_children(self.detail_box)
        invoice = self._selected()
        if invoice is None:
            self.detail_box.hide()
            return
        status = str(invoice.get("status") or "open")
        address = str(invoice.get("address") or "")
        amount_text = str(invoice.get("amount") or "")
        note = str(invoice.get("note") or "")
        link = build_monero_uri(address, amount_text or None, note or None)

        head = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        title = util.label(f"Invoice {invoice.get('id') or ''}")
        title.get_style_context().add_class("title-large")
        head.pack_start(title, False, False, 0)
        badge = util.label(STATUS_LABELS.get(status, status.title()))
        badge.get_style_context().add_class("title-large")
        if status == "paid":
            badge.get_style_context().add_class("success")
        elif status == "cancelled":
            badge.get_style_context().add_class("warning")
        head.pack_end(badge, False, False, 0)
        self.detail_box.pack_start(head, False, False, 0)

        body = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=14)

        grid = Gtk.Grid(column_spacing=10, row_spacing=5)
        rows: list[tuple[str, str]] = [
            ("Amount", f"{amount_text} XMR"),
            ("Description", note or "—"),
            ("Created", util.format_timestamp(invoice.get("created_at"))),
            ("Address", address),
            ("Payment link", link),
        ]
        if status == "paid":
            rows.append(("Paid amount", f"{invoice.get('paid_amount') or amount_text} XMR"))
            rows.append(("Transaction ID", str(invoice.get("paid_txid") or "manual")))
            if invoice.get("paid_at"):
                rows.append(("Paid at", util.format_timestamp(invoice.get("paid_at"))))
        for row, (name, value) in enumerate(rows):
            grid.attach(util.label(name), 0, row, 1, 1)
            value_label = util.label(value, wrap=True, selectable=True)
            value_label.set_max_width_chars(48)
            if name in ("Address", "Payment link", "Transaction ID"):
                value_label.get_style_context().add_class("mono")
            grid.attach(value_label, 1, row, 1, 1)
        body.pack_start(grid, True, True, 0)

        qr_wrap = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        qr_wrap.set_valign(Gtk.Align.START)
        qr = QRCodeWidget(168)
        qr.set_halign(Gtk.Align.CENTER)
        qr.set_text(link)
        qr_wrap.pack_start(qr, False, False, 0)
        body.pack_start(qr_wrap, False, False, 0)
        self.detail_box.pack_start(body, False, False, 0)

        buttons = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        copy_link = Gtk.Button(label="Copy payment link")
        copy_link.connect("clicked", lambda *_: util.copy_text(self, link))
        buttons.pack_start(copy_link, False, False, 0)
        copy_addr = Gtk.Button(label="Copy address")
        copy_addr.connect("clicked", lambda *_: util.copy_text(self, address))
        buttons.pack_start(copy_addr, False, False, 0)
        if status == "open":
            mark_paid = Gtk.Button(label="Mark paid")
            mark_paid.connect("clicked", lambda *_: self._mark_paid(invoice))
            buttons.pack_start(mark_paid, False, False, 0)
            cancel = Gtk.Button(label="Cancel")
            cancel.connect("clicked", lambda *_: self._toggle_cancel(invoice))
            buttons.pack_start(cancel, False, False, 0)
        elif status == "cancelled":
            reopen = Gtk.Button(label="Reopen")
            reopen.connect("clicked", lambda *_: self._toggle_cancel(invoice))
            buttons.pack_start(reopen, False, False, 0)
        self.detail_box.pack_start(buttons, False, False, 2)
        self.detail_box.show_all()

    def _render_list(self) -> None:
        util.clear_children(self.list_box)
        invoices = self._invoices()
        if not invoices:
            self.list_box.pack_start(
                util.dim("No invoices yet. Create one above and share its link or QR code."),
                False, False, 0,
            )
            self.list_box.show_all()
            return
        for invoice in invoices:
            if not isinstance(invoice, dict):
                continue
            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            row.get_style_context().add_class("card")
            info = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            status = str(invoice.get("status") or "open")
            note = str(invoice.get("note") or "")
            title_text = f"{invoice.get('amount') or '0'} XMR"
            if note:
                title_text += f" — {note}"
            title = util.label(title_text)
            title.get_style_context().add_class("title-large")
            info.pack_start(title, False, False, 0)
            detail = (
                f"{STATUS_LABELS.get(status, status.title())} · "
                f"{util.format_timestamp(invoice.get('created_at'))} · "
                f"subaddress #{invoice.get('address_index')}"
            )
            info.pack_start(util.dim(detail), False, False, 0)
            addr = util.label(str(invoice.get("address") or ""), selectable=True)
            addr.get_style_context().add_class("mono")
            info.pack_start(addr, False, False, 0)
            row.pack_start(info, True, True, 0)

            view_button = Gtk.Button(label="View")
            view_button.set_valign(Gtk.Align.CENTER)
            view_button.connect("clicked", lambda _b, inv=invoice: self._select(inv))
            row.pack_start(view_button, False, False, 0)
            delete_button = Gtk.Button(label="Delete")
            delete_button.set_valign(Gtk.Align.CENTER)
            delete_button.connect("clicked", lambda _b, inv=invoice: self._delete(inv))
            row.pack_start(delete_button, False, False, 0)
            self.list_box.pack_start(row, False, False, 0)
        self.list_box.show_all()

    # -- mutations ----------------------------------------------------------

    def _select(self, invoice: dict) -> None:
        self._selected_id = str(invoice.get("id") or "")
        self._render_detail()
        self._render_list()

    def _persist(self) -> None:
        vault = getattr(self.main, "vault", None)
        if vault is not None:
            try:
                vault.set_invoices(self._invoices())
            except Exception:  # noqa: BLE001
                pass

    def _mark_paid(self, invoice: dict) -> None:
        invoice["status"] = "paid"
        if not invoice.get("paid_amount"):
            invoice["paid_amount"] = str(invoice.get("amount") or "")
        invoice["paid_txid"] = str(invoice.get("paid_txid") or "manual")
        invoice["paid_at"] = int(time.time())
        self._persist()
        self.refresh()

    def _toggle_cancel(self, invoice: dict) -> None:
        if invoice.get("status") == "open":
            invoice["status"] = "cancelled"
        else:
            invoice["status"] = "open"
            invoice["paid_txid"] = ""
            invoice["paid_amount"] = ""
            invoice["paid_at"] = 0
        self._persist()
        self.refresh()

    def _delete(self, invoice: dict) -> None:
        if not util.confirm(
            self.main,
            "Delete invoice?",
            f"Delete invoice {invoice.get('id')} ({invoice.get('amount')} XMR)? "
            "The subaddress remains in your wallet.",
            accept_label="Delete",
            destructive=True,
        ):
            return
        remaining = [
            inv for inv in self._invoices()
            if str(inv.get("id")) != str(invoice.get("id"))
        ]
        vault = getattr(self.main, "vault", None)
        if vault is not None:
            try:
                vault.set_invoices(remaining)
            except Exception:  # noqa: BLE001
                pass
        if self._selected_id == str(invoice.get("id")):
            self._selected_id = ""
        self.refresh()
