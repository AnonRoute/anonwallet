"""Main wallet window: balance, receive, send and history."""

from __future__ import annotations

import hashlib
import os
import time
from decimal import Decimal
from pathlib import Path

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GLib, Gtk, Pango  # noqa: E402

from ..core import amount, backup, config, market as market_core, policy, sandbox, tor
from ..core.daemon import NodeService, get_info, parse_node_address
from ..core.net import tor_proxy
from ..core.nodes import (
    all_nodes, find_preset_by_id, match_preset, node_preset_id, node_preset_label,
)
from ..core.paths import LOG_DIR, NODE_DIR
from ..core.uri import parse_monero_uri
from ..core.wallet import WalletError
from . import util
from .invoice_page import InvoicePage
from .market_page import MarketPage
from .qr import QRCodeWidget
from .swap_page import SwapPage

DIRECTION_LABELS = {
    "in": "Received",
    "out": "Sent",
    "pending": "Pending",
    "failed": "Failed",
    "pool": "In pool",
}
PRIORITIES = [("1", "Economy"), ("0", "Standard"), ("2", "Fast")]


class MainWindow(Gtk.ApplicationWindow):
    def __init__(self, app, service):
        title = f"{service.wallet_name or 'Wallet'} — AnonWallet"
        super().__init__(application=app, title=title)
        self.app = app
        self.service = service
        width, height = 1080, 960
        try:
            display = Gdk.Display.get_default()
            monitor = display.get_primary_monitor() or display.get_monitor(0)
            area = monitor.get_workarea()
            if area.width > 0 and area.height > 0:
                width = min(1140, max(780, area.width - 100))
                height = min(1010, max(600, area.height - 100))
        except Exception:  # noqa: BLE001
            pass
        self.set_default_size(width, height)
        self.set_size_request(780, 600)
        self.set_position(Gtk.WindowPosition.CENTER)

        self._destroyed = False
        self._polling = False
        self._history_busy = False
        self._ticks = 0
        self._address = ""
        self._balance_total = 0
        self._balance_unlocked = 0
        self._tx_by_id: dict[str, dict] = {}
        self._node_busy = False
        self._node_running = False
        self._watch_only = bool(getattr(service, "watch_only", False))
        self.advanced_mode = bool(app.cfg.get("advanced_mode", True))
        self._last_activity = time.monotonic()
        self._last_pointer = None
        self._auto_lock_busy = False
        self._seen_incoming = None
        self._swap_prefill: tuple[str, str] | None = None
        self._receive_addresses: list[dict] = []
        self._receive_signature = None
        self._current_uri = ""
        self._sub_busy = False
        self._contacts_updating = False
        self._backup_busy = False
        self.vault = app.vault

        self._build_header()
        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        body.pack_start(self._build_balance_card(), False, False, 0)

        switcher = Gtk.StackSwitcher()
        switcher.set_halign(Gtk.Align.CENTER)
        switcher.set_margin_top(6)
        switcher.set_margin_bottom(6)
        self.stack = Gtk.Stack()
        self.stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
        switcher.set_stack(self.stack)
        self.market_page = MarketPage(self)
        self.swap_page = SwapPage(self)
        self.invoice_page = InvoicePage(self)
        self.stack.add_titled(self._build_receive_page(), "receive", "Receive")
        self.stack.add_titled(self._build_send_page(), "send", "Send")
        self.stack.add_titled(self.invoice_page, "invoice", "Invoicing")
        self.stack.add_titled(self._build_history_page(), "history", "History")
        self.stack.add_titled(self.market_page, "market", "Market")
        self.stack.add_titled(self.swap_page, "swap", "Swap")
        self.stack.add_titled(self._build_node_page(), "node", "Node")
        body.pack_start(switcher, False, False, 0)
        body.pack_start(self.stack, True, True, 0)
        body.pack_start(self._build_statusbar(), False, False, 0)
        self.add(body)

        self.connect("destroy", self._on_destroy)
        self.show_all()
        local_mode = self.app.cfg.get("node_mode") == "local"
        self.local_node_box.set_visible(local_mode)
        self.remote_node_box.set_visible(not local_mode)
        self._refresh_node_buttons()
        self._refresh_contacts_combo()
        self._apply_ui_mode()
        self.connect("key-press-event", self._on_key_press)
        self.connect("button-press-event", self._on_user_activity)
        self.refresh_state()
        self.refresh_history()
        self._timer = GLib.timeout_add_seconds(4, self._tick)
        self._idle_timer = GLib.timeout_add_seconds(4, self._check_idle)

    # -- construction -------------------------------------------------------

    def _build_header(self) -> None:
        header = Gtk.HeaderBar()
        header.set_show_close_button(True)
        header.props.title = "AnonWallet"
        subtitle = self.service.wallet_name or ""
        if self._watch_only:
            subtitle += " · watch-only"
        header.props.subtitle = subtitle
        menu_button = Gtk.MenuButton()
        menu_button.add(Gtk.Label(label="Menu"))
        menu_button.set_tooltip_text("Menu")
        popover = Gtk.Popover.new(menu_button)
        menu_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        menu_box.set_border_width(6)
        self._menu_buttons: dict[str, Gtk.Button] = {}
        for entry in (
            ("Show recovery seed", self._on_show_seed),
            ("Create encrypted backup…", self._on_create_backup),
            ("Save printable backup sheet…", self._on_print_backup_sheet),
            ("Test recovery seed (drill)…", self._on_recovery_drill),
            None,
            ("Safety & scam checklist…", self._on_scam_checklist),
            ("Glossary / jargon buster…", self._on_glossary),
            ("Security dashboard…", self._on_security_dashboard),
            ("Security settings…", self._on_security_settings),
            ("Connection details & node…", self._on_connection_details),
            None,
            ("Verify transaction proof…", self._on_verify_proof),
            ("Sign offline transaction…", self._on_sign_offline),
            ("Submit signed transaction…", self._on_submit_signed),
            None,
            ("Switch simple / advanced interface", self._on_toggle_advanced),
            ("Toggle light / dark theme", self._on_toggle_theme),
            None,
            ("Lock wallet (Ctrl+Shift+L)", self._on_lock),
            ("Quit", lambda: self.destroy()),
        ):
            if entry is None:
                menu_box.pack_start(
                    Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL), False, False, 4
                )
                continue
            text, callback = entry
            button = Gtk.Button(label=text)
            button.set_relief(Gtk.ReliefStyle.NONE)
            button.get_style_context().add_class("menuitem")
            button.connect("clicked", lambda _b, cb=callback: (popover.popdown(), cb()))
            menu_box.pack_start(button, False, False, 0)
            self._menu_buttons[text] = button
        menu_box.show_all()
        popover.add(menu_box)
        menu_button.set_popover(popover)
        header.pack_end(menu_button)
        self.set_titlebar(header)

    def _build_balance_card(self) -> Gtk.Widget:
        wrapper = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        wrapper.set_margin_start(16)
        wrapper.set_margin_end(16)
        wrapper.set_margin_top(10)

        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        card.get_style_context().add_class("card")

        self.balance_label = Gtk.Label(label="0 XMR", xalign=0)
        self.balance_label.get_style_context().add_class("balance")
        card.pack_start(self.balance_label, False, False, 0)
        self.balance_detail = util.dim("")
        card.pack_start(self.balance_detail, False, False, 0)

        sync_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        self.sync_progress = Gtk.ProgressBar()
        self.sync_progress.set_size_request(190, -1)
        self.sync_progress.set_valign(Gtk.Align.CENTER)
        self.sync_label = util.dim("Connecting to the wallet…")
        sync_row.pack_start(self.sync_progress, False, False, 0)
        sync_row.pack_start(self.sync_label, True, True, 0)
        card.pack_start(sync_row, False, False, 6)

        wrapper.pack_start(card, False, False, 0)
        return wrapper

    def _build_receive_page(self) -> Gtk.Widget:
        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        page.set_margin_start(20)
        page.set_margin_end(20)
        page.set_margin_top(12)
        page.set_margin_bottom(14)
        scroll.add(page)

        page.pack_start(util.heading("Receive Monero"), False, False, 0)
        page.pack_start(
            util.dim("Pick an address or create a labelled subaddress. Share it to receive XMR. "
                     "Use the Invoicing tab to request a specific amount."),
            False, False, 0,
        )

        addr_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        addr_row.pack_start(util.label("Address"), False, False, 0)
        self.receive_address_combo = Gtk.ComboBoxText()
        self.receive_address_combo.connect("changed", lambda *_: self._render_receive_selected())
        addr_row.pack_start(self.receive_address_combo, True, True, 0)
        page.pack_start(addr_row, False, False, 0)

        self.address_label = Gtk.Label(label="Loading…", xalign=0)
        self.address_label.set_selectable(True)
        self.address_label.set_line_wrap(True)
        self.address_label.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
        self.address_label.set_max_width_chars(70)
        self.address_label.get_style_context().add_class("big-address")
        page.pack_start(self.address_label, False, False, 0)

        copy_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.copy_address_button = Gtk.Button(label="Copy address")
        self.copy_address_button.connect("clicked", self._on_copy_address)
        copy_row.pack_start(self.copy_address_button, False, False, 0)
        page.pack_start(copy_row, False, False, 0)

        grid = Gtk.Grid(column_spacing=10, row_spacing=6)
        self.new_sub_label = Gtk.Entry()
        self.new_sub_label.set_width_chars(26)
        self.new_sub_label.set_placeholder_text("Label, e.g. savings, rent or invoice")
        create_sub = Gtk.Button(label="Create subaddress")
        create_sub.connect("clicked", self._on_create_subaddress)
        sub_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        sub_row.pack_start(self.new_sub_label, False, False, 0)
        sub_row.pack_start(create_sub, False, False, 0)
        self.sub_label = util.label("New subaddress")
        grid.attach(self.sub_label, 0, 0, 1, 1)
        grid.attach(sub_row, 1, 0, 1, 1)
        self.sub_row = sub_row
        page.pack_start(grid, False, False, 2)

        self.receive_status = util.label("")
        self.receive_status.set_line_wrap(True)
        page.pack_start(self.receive_status, False, False, 0)

        qr_wrap = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
        qr_wrap.set_halign(Gtk.Align.CENTER)
        self.qr = QRCodeWidget(188)
        qr_wrap.pack_start(self.qr, False, False, 0)
        page.pack_start(qr_wrap, False, False, 4)

        page.pack_start(
            util.dim("Always verify an address before sending. Subaddresses belong to this "
                     "wallet and keep payers separate on-chain."),
            False, False, 0,
        )
        return scroll

    def _build_send_page(self) -> Gtk.Widget:
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        for side in ("start", "end", "top", "bottom"):
            getattr(page, f"set_margin_{side}")(20)

        page.pack_start(util.heading("Send Monero"), False, False, 0)
        self.send_available = util.dim("Available: —")
        page.pack_start(self.send_available, False, False, 0)

        contact_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.contacts_combo = Gtk.ComboBoxText()
        self.contacts_combo.append("", "Address book…")
        self.contacts_combo.set_active_id("")
        self.contacts_combo.connect("changed", self._on_contact_selected)
        contact_row.pack_start(self.contacts_combo, True, True, 0)
        manage_contacts = Gtk.Button(label="Manage contacts…")
        manage_contacts.connect("clicked", lambda *_: self._open_contacts_dialog())
        contact_row.pack_start(manage_contacts, False, False, 0)
        page.pack_start(contact_row, False, False, 2)

        grid = Gtk.Grid(column_spacing=10, row_spacing=8)
        self.address_entry = Gtk.Entry()
        self.address_entry.set_placeholder_text("Recipient address (4…) or paste a monero: link")
        self.address_entry.set_width_chars(66)
        self.address_entry.get_style_context().add_class("mono")
        self.amount_entry = Gtk.Entry()
        self.amount_entry.set_placeholder_text("0.000000000000")
        self.amount_entry.set_width_chars(24)
        self.priority_combo = Gtk.ComboBoxText()
        for priority_id, name in PRIORITIES:
            self.priority_combo.append(priority_id, name)
        self.priority_combo.set_active_id("0")
        grid.attach(util.label("To address"), 0, 0, 1, 1)
        grid.attach(self.address_entry, 1, 0, 1, 1)
        grid.attach(util.label("Amount (XMR)"), 0, 1, 1, 1)
        grid.attach(self.amount_entry, 1, 1, 1, 1)
        self.send_fiat_label = util.dim("")
        grid.attach(self.send_fiat_label, 1, 2, 1, 1)
        grid.attach(util.label("Priority"), 0, 3, 1, 1)
        grid.attach(self.priority_combo, 1, 3, 1, 1)
        self.amount_entry.connect("changed", self._on_send_amount_changed)
        page.pack_start(grid, False, False, 0)

        self.exact_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.send_helper_label = util.dim("")
        self.exact_amount_button = Gtk.Button(label="Use exact swap amount")
        self.exact_amount_button.connect("clicked", lambda *_: self._on_use_exact_amount())
        self.exact_amount_button.set_sensitive(False)
        self.exact_row.pack_start(self.send_helper_label, True, True, 0)
        self.exact_row.pack_start(self.exact_amount_button, False, False, 0)
        page.pack_start(self.exact_row, False, False, 0)

        self.send_button = Gtk.Button(label="Review transaction")
        self.send_button.get_style_context().add_class("suggested-action")
        self.send_button.set_halign(Gtk.Align.START)
        self.send_button.connect("clicked", self._on_review)
        page.pack_start(self.send_button, False, False, 4)

        self.send_status = util.label("")
        self.send_status.set_line_wrap(True)
        page.pack_start(self.send_status, False, False, 0)

        page.pack_start(
            util.dim("Priority trades fee for confirmation speed: Economy is cheapest, "
                     "Standard is balanced, Fast pays more. The exact fee is shown at review. "
                     "Watch-only wallets produce an unsigned transaction file instead."),
            False, False, 0,
        )
        return page

    def _build_history_page(self) -> Gtk.Widget:
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        for side in ("start", "end", "top", "bottom"):
            getattr(page, f"set_margin_{side}")(18)

        top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        top.pack_start(util.heading("History"), False, False, 0)
        refresh_button = Gtk.Button(label="Refresh")
        refresh_button.set_tooltip_text("Refresh history")
        refresh_button.connect("clicked", lambda *_: self.refresh_history(manual=True))
        top.pack_end(refresh_button, False, False, 0)
        page.pack_start(top, False, False, 0)

        self.history_status = util.dim("")
        page.pack_start(self.history_status, False, False, 0)

        self.history_store = Gtk.ListStore(str, str, str, str, str, str)
        self.history_view = Gtk.TreeView(model=self.history_store)
        self.history_view.set_headers_visible(True)
        columns = (
            ("Date", 0, 150),
            ("Type", 1, 100),
            ("Amount (XMR)", 2, 150),
            ("Fee", 3, 100),
            ("Height", 4, 100),
            ("Transaction ID", 5, 220),
        )
        for title, index, width in columns:
            renderer = Gtk.CellRendererText()
            renderer.set_property("ellipsize", Pango.EllipsizeMode.END)
            column = Gtk.TreeViewColumn(title, renderer, text=index)
            column.set_resizable(True)
            column.set_min_width(width)
            column.set_expand(index in (5,))
            self.history_view.append_column(column)
        self.history_view.connect("row-activated", self._on_row_activated)

        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        scroll.add(self.history_view)
        page.pack_start(scroll, True, True, 0)
        return page

    @staticmethod
    def _fmt_size(value) -> str:
        try:
            number = float(value or 0)
        except (TypeError, ValueError):
            return "—"
        if number <= 0:
            return "—"
        if number >= 1024 ** 3:
            return f"{number / 1024 ** 3:.1f} GB"
        if number >= 1024 ** 2:
            return f"{number / 1024 ** 2:.1f} MB"
        return f"{number / 1024:.0f} KB"

    def _build_node_page(self) -> Gtk.Widget:
        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        for side in ("start", "end", "top", "bottom"):
            getattr(page, f"set_margin_{side}")(22)
        scroll.add(page)

        page.pack_start(util.heading("Node"), False, False, 0)
        self.node_summary = util.dim("")
        page.pack_start(self.node_summary, False, False, 0)

        # -- local node dashboard --
        self.local_node_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        grid = Gtk.Grid(column_spacing=14, row_spacing=8)

        self.nd_status = util.label("—")
        self.nd_status.get_style_context().add_class("title-large")
        self.nd_progress = Gtk.ProgressBar()
        self.nd_progress.get_style_context().add_class("tall")
        self.nd_progress.set_hexpand(True)
        sync_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        sync_box.set_hexpand(True)
        sync_box.pack_start(self.nd_progress, False, False, 0)
        self.nd_sync = util.dim("")
        sync_box.pack_start(self.nd_sync, False, False, 0)
        self.nd_height = util.label("—")
        self.nd_peers = util.label("—")
        self.nd_disk = util.label("—")
        self.nd_version = util.label("—")
        self.nd_mode = util.label("—")
        self.nd_datadir = util.label(str(NODE_DIR), wrap=True, selectable=True)
        self.nd_datadir.get_style_context().add_class("mono")
        self.nd_log = util.label(str(LOG_DIR / "monerod.log"), wrap=True, selectable=True)
        self.nd_log.get_style_context().add_class("mono")

        local_rows = [
            ("Status", self.nd_status),
            ("Sync progress", sync_box),
            ("Block height", self.nd_height),
            ("Peers", self.nd_peers),
            ("Blockchain data", self.nd_disk),
            ("Version", self.nd_version),
            ("Configuration", self.nd_mode),
            ("Data directory", self.nd_datadir),
            ("Log file", self.nd_log),
        ]
        for row, (name, widget) in enumerate(local_rows):
            name_label = util.label(name)
            name_label.set_valign(Gtk.Align.START)
            grid.attach(name_label, 0, row, 1, 1)
            grid.attach(widget, 1, row, 1, 1)
        self.local_node_box.pack_start(grid, False, False, 0)

        buttons = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.node_start_btn = Gtk.Button(label="Start node")
        self.node_start_btn.get_style_context().add_class("suggested-action")
        self.node_start_btn.connect("clicked", lambda *_: self._node_action("start"))
        self.node_stop_btn = Gtk.Button(label="Stop node")
        self.node_stop_btn.connect("clicked", lambda *_: self._node_action("stop"))
        self.node_restart_btn = Gtk.Button(label="Restart node")
        self.node_restart_btn.connect("clicked", lambda *_: self._node_action("restart"))
        data_button = Gtk.Button(label="Open data folder")
        data_button.connect("clicked", lambda *_: self._open_node_path(NODE_DIR))
        log_button = Gtk.Button(label="Open log folder")
        log_button.connect("clicked", lambda *_: self._open_node_path(LOG_DIR))
        self.node_switch_btn = Gtk.Button(label="Change node…")
        self.node_switch_btn.connect("clicked", lambda *_: self._open_node_dialog())
        for button in (
            self.node_start_btn, self.node_stop_btn, self.node_restart_btn,
            data_button, log_button, self.node_switch_btn,
        ):
            buttons.pack_start(button, False, False, 0)
        self.local_node_box.pack_start(buttons, False, False, 4)

        self.node_error = util.label("")
        self.node_error.set_line_wrap(True)
        self.node_error.get_style_context().add_class("warning")
        self.local_node_box.pack_start(self.node_error, False, False, 0)
        self.local_node_box.pack_start(
            util.dim(
                "The node stores the blockchain in the data directory and serves the "
                "wallet on 127.0.0.1 only. A first sync can take several hours; the "
                "wallet stays usable while the node syncs. Stopping the node pauses "
                "syncing and the wallet falls back to cached data."
            ),
            False, False, 0,
        )
        page.pack_start(self.local_node_box, False, False, 0)

        # -- remote node status --
        self.remote_node_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        remote_grid = Gtk.Grid(column_spacing=14, row_spacing=8)
        self.rn_status = util.label("—")
        self.rn_status.get_style_context().add_class("title-large")
        self.rn_address = util.label("—", selectable=True)
        self.rn_address.get_style_context().add_class("mono")
        self.rn_tor = util.label("—")
        self.rn_height = util.label("—")
        self.rn_peers = util.label("—")
        self.rn_version = util.label("—")
        remote_rows = [
            ("Status", self.rn_status),
            ("Address", self.rn_address),
            ("Privacy", self.rn_tor),
            ("Block height", self.rn_height),
            ("Peers", self.rn_peers),
            ("Version", self.rn_version),
        ]
        for row, (name, widget) in enumerate(remote_rows):
            name_label = util.label(name)
            name_label.set_valign(Gtk.Align.START)
            remote_grid.attach(name_label, 0, row, 1, 1)
            remote_grid.attach(widget, 1, row, 1, 1)
        self.remote_node_box.pack_start(remote_grid, False, False, 0)
        remote_buttons = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.remote_switch_btn = Gtk.Button(label="Change node…")
        self.remote_switch_btn.get_style_context().add_class("suggested-action")
        self.remote_switch_btn.connect("clicked", lambda *_: self._open_node_dialog())
        remote_buttons.pack_start(self.remote_switch_btn, False, False, 0)
        self.remote_node_box.pack_start(remote_buttons, False, False, 4)
        self.remote_node_box.pack_start(
            util.dim(
                "A remote node stores no blockchain on this computer. The operator can "
                "see your IP address (unless Tor is on) and your view key. For maximum "
                "privacy, switch to a local node; the change is applied immediately and "
                "needs no password."
            ),
            False, False, 0,
        )
        page.pack_start(self.remote_node_box, False, False, 0)
        return scroll

    def _build_statusbar(self) -> Gtk.Widget:
        bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        bar.set_border_width(10)
        self.node_status = util.dim("")
        self.height_label = util.dim("")
        bar.pack_start(self.node_status, True, True, 0)
        bar.pack_end(self.height_label, False, False, 0)
        return bar

    # -- polling ------------------------------------------------------------

    def _tick(self):
        if self._destroyed:
            return False
        self.refresh_state()
        return True

    def _node_info(self):
        if self.app.node is not None:
            return self.app.node.info()
        try:
            host, port = parse_node_address(config.get_node_address(self.app.cfg))
        except ValueError:
            return None
        socks = None
        if self.app.cfg.get("node_mode") == "remote" and (
            self.app.cfg.get("use_tor") or policy.tor_only()
        ):
            socks = tor_proxy()
        return get_info(host, port, socks=socks, timeout=6)

    def refresh_state(self) -> None:
        if self._polling or self._destroyed:
            return
        self._polling = True

        def work():
            state = {
                "balance": self.service.balance(),
                "height": self.service.height(),
                "address": self._address or self.service.address(),
                "addresses": self.service.addresses(),
                "info": self._node_info(),
            }
            return state

        util.run_async(work, self._apply_state, self._state_failed)

    def _apply_state(self, state) -> None:
        if self._destroyed:
            return
        self._polling = False
        balance = state["balance"]
        height = int(state["height"])
        total = int(balance["balance"])
        unlocked = int(balance["unlocked"])
        pending = max(0, total - unlocked)

        self.balance_label.set_text(f"{amount.format_atomic(total)} XMR")
        detail = f"Available {amount.format_atomic(unlocked)} XMR"
        if pending:
            detail += f"  ·  Pending {amount.format_atomic(pending)} XMR"
        self.balance_detail.set_text(detail)
        self.send_available.set_text(f"Available: {amount.format_atomic(unlocked)} XMR")
        self._balance_total = total
        self._balance_unlocked = unlocked
        self.market_page.set_balance(total)
        self.swap_page.set_balance(unlocked)

        address = state.get("address") or ""
        if address:
            self._address = address
        self._update_receive_addresses(state.get("addresses") or [])

        info = state.get("info")
        local = self.app.cfg.get("node_mode") == "local"
        node_running = bool(local and self.app.node is not None and self.app.node.running)
        target = int(info.get("target_height") or 0) if info else 0
        node_height = int(info.get("height") or 0) if info else 0
        if info is None and local and not node_running:
            self.sync_label.set_text("Local node is stopped — see the Node tab")
            self.sync_progress.set_fraction(0.0)
        elif info is None:
            self.sync_label.set_text("Node unreachable — showing cached data")
            self.sync_progress.set_fraction(0.0)
        else:
            effective_target = max(target, node_height)
            if effective_target and height < effective_target:
                fraction = max(0.0, min(1.0, height / effective_target))
                percent = min(99.9, fraction * 100.0)
                self.sync_progress.set_fraction(fraction)
                self.sync_label.set_text(
                    f"Syncing wallet — {height:,} of {effective_target:,} blocks ({percent:.1f}%)"
                )
            else:
                self.sync_progress.set_fraction(1.0)
                self.sync_label.set_text(f"Synced to block {height:,} (100%)")

        mode = "local node" if self.app.cfg.get("node_mode") == "local" else "remote node"
        tor_flag = ""
        if mode == "remote node" and (self.app.cfg.get("use_tor") or policy.tor_only()):
            tor_flag = "  ·  Tor"
        node_text = f"Node: {mode}{tor_flag}"
        if local and not node_running:
            node_text += "  ·  stopped"
        elif node_height:
            node_text += f"  ·  block {node_height:,}"
        self.node_status.set_text(node_text)
        self.height_label.set_text(f"Wallet height {height:,}")
        self._update_node_tab(info, local, node_running)

        self._ticks += 1
        if self._ticks % 5 == 0 and self.stack.get_visible_child_name() == "history":
            self.refresh_history()
        self.market_page.maybe_refresh(self._ticks)
        self.swap_page.tick()
        self.invoice_page.tick(self._ticks)
        self._update_send_fiat()

    def _state_failed(self, exc: BaseException) -> None:
        self._polling = False
        if self._destroyed:
            return
        self.sync_label.set_text("Wallet connection problem")
        self.node_status.set_text(str(exc)[:140])

    # -- node dashboard -----------------------------------------------------

    def _refresh_node_buttons(self) -> None:
        busy = self._node_busy
        running = self._node_running
        self.node_start_btn.set_sensitive(not busy and not running)
        self.node_stop_btn.set_sensitive(not busy and running)
        self.node_restart_btn.set_sensitive(not busy and running)
        self.node_switch_btn.set_sensitive(not busy)
        self.remote_switch_btn.set_sensitive(not busy)

    @staticmethod
    def _node_peer_text(info: dict) -> str:
        incoming = int(info.get("incoming_connections_count") or 0)
        outgoing = int(info.get("outgoing_connections_count") or 0)
        text = f"{incoming + outgoing} ({incoming} in / {outgoing} out)"
        if info.get("offline"):
            text += " · offline"
        return text

    def _update_node_tab(self, info, local: bool, node_running: bool) -> None:
        self._node_running = bool(local and node_running)
        self.local_node_box.set_visible(local)
        self.remote_node_box.set_visible(not local)
        cfg = self.app.cfg
        if local:
            prune = bool(cfg.get("local_prune", True))
            self.node_summary.set_text(
                "Local node" + (" · pruned blockchain" if prune else " · full blockchain")
            )
            if info is not None:
                height = int(info.get("height") or 0)
                target = int(info.get("target_height") or 0)
                synced = bool(info.get("synchronized")) or (target > 0 and height >= target)
                fraction = 1.0 if not target else max(0.0, min(1.0, height / target))
                self.nd_status.set_text("Running — synced" if synced else "Running — syncing")
                self.nd_progress.set_fraction(fraction)
                if synced:
                    self.nd_sync.set_text(
                        f"{height:,} blocks" + (f" of {target:,}" if target else "") + " · up to date"
                    )
                else:
                    self.nd_sync.set_text(
                        f"{height:,} of {target:,} blocks ({fraction * 100:.1f}%) · "
                        f"{max(0, target - height):,} behind"
                    )
                self.nd_height.set_text(f"{height:,}")
                self.nd_peers.set_text(self._node_peer_text(info))
                used = self._fmt_size(info.get("database_size"))
                free = self._fmt_size(info.get("free_space"))
                self.nd_disk.set_text(f"{used} used  ·  {free} free on disk")
                version = str(info.get("version") or "—")
                nettype = str(info.get("nettype") or "mainnet")
                self.nd_version.set_text(f"monerod {version}")
                self.nd_mode.set_text(
                    ("Pruned" if prune else "Full") + f" · {nettype} · 127.0.0.1 only"
                )
            elif node_running:
                self.nd_status.set_text("Starting…")
                self.nd_progress.pulse()
                self.nd_sync.set_text("Waiting for the node RPC to become ready.")
                for widget in (self.nd_height, self.nd_peers, self.nd_disk, self.nd_version):
                    widget.set_text("—")
            else:
                self.nd_status.set_text("Stopped")
                self.nd_progress.set_fraction(0.0)
                self.nd_sync.set_text(
                    "The node is not running. Cached wallet data is still shown."
                )
                for widget in (self.nd_height, self.nd_peers, self.nd_disk, self.nd_version):
                    widget.set_text("—")
        else:
            address = config.get_node_address(cfg)
            use_tor = bool(cfg.get("use_tor")) or policy.tor_only()
            ep = tor_proxy()
            self.node_summary.set_text("Remote node · " + address)
            self.rn_address.set_text(address)
            if use_tor and ep is not None:
                self.rn_tor.set_text(f"Tor on — traffic routed via {ep[0]}:{ep[1]}")
            elif use_tor:
                self.rn_tor.set_text("Tor on — waiting for Tor to become available")
            else:
                self.rn_tor.set_text("Tor off — direct connection (the node sees your IP)")
            if info is not None:
                height = int(info.get("height") or 0)
                target = int(info.get("target_height") or 0)
                synced = bool(info.get("synchronized")) or (target > 0 and height >= target)
                self.rn_status.set_text(
                    "Reachable — synced" if synced else "Reachable — syncing"
                )
                self.rn_height.set_text(
                    f"{height:,}"
                    + (f" of {target:,} ({max(0, target - height):,} behind)" if target > height else "")
                )
                self.rn_peers.set_text(self._node_peer_text(info))
                self.rn_version.set_text("monerod " + str(info.get("version") or "—"))
            else:
                self.rn_status.set_text("Unreachable")
                for widget in (self.rn_height, self.rn_peers, self.rn_version):
                    widget.set_text("—")
        self._refresh_node_buttons()

    def _node_action(self, action: str) -> None:
        if self._node_busy:
            return
        if self.app.cfg.get("node_mode") != "local" or self.app.node is None:
            return
        node = self.app.node
        prune = bool(self.app.cfg.get("local_prune", True))
        self._node_busy = True
        self.node_error.set_text("")
        self._refresh_node_buttons()

        def work():
            if action == "stop":
                node.stop()
            elif action == "start":
                node.start(prune=prune)
            else:
                node.stop()
                node.start(prune=prune)
            return node.info() if node.running else None

        util.run_async(work, self._node_action_done, self._node_action_failed)

    def _node_action_done(self, info) -> None:
        if self._destroyed:
            return
        self._node_busy = False
        self._node_running = bool(self.app.node is not None and self.app.node.running)
        self._update_node_tab(info, True, self._node_running)
        self.refresh_state()

    def _node_action_failed(self, exc: BaseException) -> None:
        if self._destroyed:
            return
        self._node_busy = False
        self._node_running = bool(self.app.node is not None and self.app.node.running)
        self.node_error.set_text(str(exc) or "The node operation failed.")
        self._refresh_node_buttons()
        self.refresh_state()

    def _open_node_path(self, path) -> None:
        try:
            path.mkdir(parents=True, exist_ok=True)
            shown = Gtk.show_uri_on_window(
                self, path.resolve().as_uri(), Gtk.get_current_event_time()
            )
            if not shown:
                raise RuntimeError("no file manager is available")
        except Exception as exc:  # noqa: BLE001
            self.node_error.set_text(f"Could not open {path}: {exc}")

    def _on_connection_details(self) -> None:
        self._open_node_dialog()

    def _on_toggle_theme(self) -> None:
        new = self.app.toggle_theme()
        try:
            self._set_send_status(f"Switched to {new} theme.", "dim")
        except Exception:  # noqa: BLE001
            pass

    def _on_switch_to_local(self) -> None:
        self._open_node_dialog()

    def _on_switch_to_remote(self) -> None:
        self._open_node_dialog()

    def _open_node_dialog(self) -> None:
        """Connection details + change-node dialog for the current wallet."""
        if self._node_busy:
            return
        cfg = self.app.cfg
        local_mode = cfg.get("node_mode") == "local"
        ep = tor_proxy()

        dialog = Gtk.Dialog(title="Connection details & node", transient_for=self, modal=True)
        dialog.set_default_size(660, -1)
        content = dialog.get_content_area()
        content.set_border_width(16)
        content.set_spacing(10)
        content.pack_start(util.heading("Connection & node"), False, False, 0)

        if local_mode:
            address = self.app.node.address if self.app.node else "not running"
            summary = f"Current: Local node (monerod) at {address}"
        else:
            summary = "Current: Remote node at " + config.get_node_address(cfg)
            summary += " over Tor" if (cfg.get("use_tor") or policy.tor_only()) else " (direct)"
        content.pack_start(util.dim(summary), False, False, 0)
        content.pack_start(
            util.dim(
                "Wallet RPC is bound to 127.0.0.1 with a random port and a random "
                "per-session digest password. Wallet files are stored with mode 0600 "
                "in your data directory."
            ),
            False, False, 0,
        )
        content.pack_start(
            util.label(
                "Change the node for this wallet. The wallet reconnects automatically — "
                "no password needed.",
                wrap=True,
            ),
            False, False, 4,
        )

        radios = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=14)
        remote_radio = Gtk.RadioButton.new_with_label(None, "Remote node")
        local_radio = Gtk.RadioButton.new_with_label_from_widget(
            remote_radio, "Local node on this computer"
        )
        if local_mode:
            local_radio.set_active(True)
        else:
            remote_radio.set_active(True)
        radios.pack_start(remote_radio, False, False, 0)
        radios.pack_start(local_radio, False, False, 0)
        content.pack_start(radios, False, False, 0)

        remote_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        grid = Gtk.Grid(column_spacing=10, row_spacing=8)
        preset_combo = Gtk.ComboBoxText()
        preset_combo.append("custom", "Custom node (type your own host and port)")
        for node in all_nodes():
            preset_combo.append(node_preset_id(node), node_preset_label(node))
        initial_host = str(
            cfg.get("remote_host")
            or "cakexmrl7bonq7ovjka5kuwuyd3f7qnkz6z6s6dmsy3uckwra7bvggyd.onion"
        )
        initial_port = int(cfg.get("remote_port") or 18081)
        host_entry = Gtk.Entry()
        host_entry.set_text(initial_host)
        host_entry.set_width_chars(46)
        host_entry.get_style_context().add_class("mono")
        port_spin = Gtk.SpinButton.new_with_range(1, 65535, 1)
        port_spin.set_value(initial_port)
        grid.attach(util.label("Recommended node"), 0, 0, 1, 1)
        grid.attach(preset_combo, 1, 0, 1, 1)
        grid.attach(util.label("Node address"), 0, 1, 1, 1)
        grid.attach(host_entry, 1, 1, 1, 1)
        grid.attach(util.label("Port"), 0, 2, 1, 1)
        grid.attach(port_spin, 1, 2, 1, 1)
        remote_box.pack_start(grid, False, False, 0)
        tor_check = Gtk.CheckButton(label="Route through Tor")
        tor_check.set_active(bool(cfg.get("use_tor", False)))
        tor_check.set_sensitive(ep is not None)
        remote_box.pack_start(tor_check, False, False, 0)
        if ep is None:
            remote_box.pack_start(
                util.dim("Tor is not running, so the Tor option is unavailable; "
                         "the wallet will connect directly."),
                False, False, 0,
            )
        if ep is not None:
            remote_box.pack_start(
                util.dim(f"Tor is ready on {ep[0]}:{ep[1]}. With Tor on, the remote node "
                         "does not learn your IP address."),
                False, False, 0,
            )
        else:
            remote_box.pack_start(
                util.dim("Tor is not available right now. Without Tor the node can see "
                         "your IP address and view key."),
                False, False, 0,
            )
        remote_box.pack_start(
            util.dim("Presets: cebulka.in (curated onion + clearnet) and monero.fail "
                     "(clearnet, refreshed over Tor). You can type your own host/port."),
            False, False, 0,
        )
        content.pack_start(remote_box, False, False, 0)

        local_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        local_box.pack_start(
            util.dim(
                "Local node: runs monerod on this computer (maximum privacy). Syncing a "
                "pruned node takes several hours and roughly 80–100 GB of disk space. You "
                "can start/stop it and inspect it in the Node tab."
            ),
            False, False, 0,
        )
        content.pack_start(local_box, False, False, 0)

        def on_mode_toggled(_radio=None):
            remote = remote_radio.get_active()
            remote_box.set_sensitive(remote)
            local_box.set_sensitive(not remote)

        remote_radio.connect("toggled", on_mode_toggled)
        on_mode_toggled()

        updating = {"v": False}
        preset_combo.set_active_id(match_preset(initial_host, initial_port) or "custom")

        def on_preset(_combo):
            if updating["v"]:
                return
            preset = preset_combo.get_active_id()
            if not preset or preset == "custom":
                return
            node = find_preset_by_id(preset)
            if node is None:
                return
            updating["v"] = True
            host_entry.set_text(str(node["host"]))
            port_spin.set_value(int(node["port"]))
            if node.get("onion") and tor_check.get_sensitive():
                tor_check.set_active(True)
            updating["v"] = False

        def on_edit(*_args):
            if updating["v"]:
                return
            updating["v"] = True
            preset_combo.set_active_id(
                match_preset(host_entry.get_text().strip(), port_spin.get_value_as_int())
                or "custom"
            )
            updating["v"] = False

        preset_combo.connect("changed", on_preset)
        host_entry.connect("changed", on_edit)
        port_spin.connect("value-changed", on_edit)

        dialog.add_button("Cancel", Gtk.ResponseType.CANCEL)
        save = dialog.add_button("Save & reconnect", Gtk.ResponseType.OK)
        save.get_style_context().add_class("suggested-action")
        dialog.show_all()
        response = dialog.run()
        want_local = local_radio.get_active()
        host = host_entry.get_text().strip()
        port = port_spin.get_value_as_int()
        use_tor = bool(tor_check.get_active())
        dialog.destroy()
        if response != Gtk.ResponseType.OK:
            return

        if want_local:
            if local_mode:
                util.show_info(self, "No changes", "This wallet is already using a local node.")
                return
            if not util.confirm(
                self,
                "Run a local node?",
                "The wallet will lock and reconnect to a Monero node on this computer. "
                "Syncing a pruned node takes several hours and roughly 80–100 GB of disk "
                "space. The wallet reconnects automatically.",
                accept_label="Use local node",
            ):
                return
            self._switch_node_mode("local")
            return

        if not host or any(ch.isspace() for ch in host) or "/" in host or "://" in host:
            util.show_error(
                self, "Invalid node address",
                "Enter a hostname or IP address without a scheme, port or spaces.",
            )
            return
        if host.endswith(".onion") and not use_tor:
            util.show_error(self, "Tor required", "Onion addresses can only be reached through Tor.")
            return
        if use_tor and tor_proxy() is None:
            util.show_error(
                self, "Tor is not available",
                "Wait for Tor to start or disable Tor for this node.",
            )
            return
        unchanged = (
            not local_mode
            and host == str(cfg.get("remote_host") or "")
            and port == int(cfg.get("remote_port") or 18089)
            and use_tor == bool(cfg.get("use_tor"))
            and not cfg.get("tor_only", False)
        )
        if unchanged:
            util.show_info(self, "No changes", "The wallet is already using this node.")
            return
        self._switch_node_mode("remote", host=host, port=port, use_tor=use_tor)

    def _switch_node_mode(
        self,
        mode: str,
        host: str | None = None,
        port: int | None = None,
        use_tor: bool = False,
    ) -> None:
        """Switch nodes on the open wallet via set_daemon — no password needed."""
        if self._node_busy:
            return
        self._node_busy = True
        self.node_error.set_text("")
        self._refresh_node_buttons()
        new_cfg = dict(self.app.cfg)
        service = self.service
        was_local = self.app.cfg.get("node_mode") == "local"

        def work():
            if mode == "local":
                if self.app.node is None:
                    self.app.node = NodeService(service.binaries["monerod"])
                if not self.app.node.running:
                    self.app.node.start(prune=bool(new_cfg.get("local_prune", True)))
                address = self.app.node.address
                trusted = True
                tor_flag = False
            else:
                address = f"{host}:{int(port or 18089)}"
                trusted = False
                tor_flag = bool(use_tor)
            service.set_daemon(address, use_tor=tor_flag, trusted=trusted)
            if mode == "remote" and was_local and self.app.node is not None:
                try:
                    self.app.node.stop()
                except Exception:  # noqa: BLE001
                    pass
            new_cfg["node_mode"] = mode
            if mode == "remote":
                new_cfg["remote_host"] = host
                new_cfg["remote_port"] = int(port or 18089)
                new_cfg["use_tor"] = bool(use_tor)
                if not use_tor:
                    new_cfg["tor_only"] = False
            config.save(new_cfg)
            return new_cfg

        def done(cfg):
            if self._destroyed:
                return
            self._node_busy = False
            self.app.cfg = cfg
            policy.set_tor_only(bool(cfg.get("tor_only", False)))
            policy.set_use_tor(bool(cfg.get("use_tor", False)))
            self._refresh_node_buttons()
            self._last_activity = time.monotonic()
            self._set_send_status(
                "Node changed — the wallet reconnected automatically.", "success"
            )
            self.refresh_state()
            self.refresh_history()

        def failed(exc):
            if self._destroyed:
                return
            self._node_busy = False
            self._refresh_node_buttons()
            self.node_error.set_text(str(exc) or "Could not change the node.")
            self.refresh_state()

        util.run_async(work, done, failed)

    def _update_receive_addresses(self, addresses: list[dict]) -> None:
        clean = [a for a in addresses if isinstance(a, dict) and a.get("address")]
        if not clean:
            return
        signature = tuple((a.get("index"), a.get("label"), a.get("address")) for a in clean)
        if signature == self._receive_signature:
            return
        self._receive_signature = signature
        self._receive_addresses = clean
        current = self.receive_address_combo.get_active_id()
        self.receive_address_combo.remove_all()
        ids: list[str] = []
        for item in clean:
            index = int(item.get("index") or 0)
            default_label = "Primary account" if index == 0 else f"Subaddress #{index}"
            label = item.get("label") or default_label
            text = label if index == 0 else f"{label} · #{index}"
            self.receive_address_combo.append(str(index), text)
            ids.append(str(index))
        self.receive_address_combo.set_active_id(current if current in ids else ids[0])
        self._render_receive_selected()

    def _selected_receive_item(self) -> dict | None:
        active = self.receive_address_combo.get_active_id()
        for item in self._receive_addresses:
            if str(item.get("index")) == str(active):
                return item
        return self._receive_addresses[0] if self._receive_addresses else None

    def _receive_status_text(self, text: str, kind: str | None = None) -> None:
        context = self.receive_status.get_style_context()
        for name in ("warning", "success", "dim"):
            context.remove_class(name)
        if kind:
            context.add_class(kind)
        self.receive_status.set_text(text)

    def _render_receive_selected(self) -> None:
        item = self._selected_receive_item()
        if item is None:
            return
        address = str(item.get("address") or "")
        self.address_label.set_text(address)
        self.qr.set_text(address)

    def _on_copy_address(self, _button) -> None:
        item = self._selected_receive_item()
        address = str(item.get("address") or "") if item else self._address
        if address:
            util.copy_text(self, address)

    def _on_create_subaddress(self, _button) -> None:
        if self._sub_busy:
            return
        label = self.new_sub_label.get_text().strip()
        self._sub_busy = True
        self._receive_status_text("Creating subaddress…", "dim")

        def done(result: dict) -> None:
            self._sub_busy = False
            if self._destroyed:
                return
            self.new_sub_label.set_text("")
            self._receive_status_text(
                f"Subaddress #{result.get('index')} created.", "success"
            )
            self.refresh_state()

        def failed(exc: BaseException) -> None:
            self._sub_busy = False
            if self._destroyed:
                return
            self._receive_status_text(
                str(exc) or "Could not create a subaddress.", "warning"
            )

        util.run_async(lambda: self.service.create_subaddress(label), done, failed)

    # -- address book -------------------------------------------------------

    def _refresh_contacts_combo(self) -> None:
        contacts = self.vault.contacts() if self.vault is not None else []
        self._contacts_updating = True
        self.contacts_combo.remove_all()
        self.contacts_combo.append("", "Address book…")
        for index, contact in enumerate(contacts):
            name = str(contact.get("name") or "Contact")
            addr = str(contact.get("address") or "")
            short = (addr[:8] + "…" + addr[-6:]) if len(addr) > 20 else addr
            self.contacts_combo.append(str(index), f"{name} · {short}")
        self.contacts_combo.set_active_id("")
        self._contacts_updating = False
        if self.vault is None:
            self.contacts_combo.set_tooltip_text("Encrypted address book is unavailable")
        else:
            self.contacts_combo.set_tooltip_text("Select a saved contact")

    def _on_contact_selected(self, _combo) -> None:
        if self._contacts_updating:
            return
        active = self.contacts_combo.get_active_id()
        if not active:
            return
        try:
            index = int(active)
        except ValueError:
            return
        contacts = self.vault.contacts() if self.vault is not None else []
        if 0 <= index < len(contacts):
            contact = contacts[index]
            self.address_entry.set_text(str(contact.get("address") or ""))
            self._set_send_status(
                f"Recipient filled from address book: {contact.get('name', '')}", "dim"
            )

    def _open_contacts_dialog(self) -> None:
        if self.vault is None:
            util.show_error(
                self,
                "Address book unavailable",
                "The encrypted vault could not be opened, so contacts cannot be used in this session.",
            )
            return
        from .contacts import ContactsDialog

        dialog = ContactsDialog(self)
        dialog.run()
        dialog.destroy()
        self._refresh_contacts_combo()

    # -- history ------------------------------------------------------------

    def refresh_history(self, manual: bool = False) -> None:
        if self._history_busy or self._destroyed:
            return
        self._history_busy = True
        self.history_status.set_text("Refreshing…")
        util.run_async(
            self.service.transfers,
            self._history_loaded,
            lambda exc: self._history_failed(exc, manual),
        )

    def _reconcile_invoices(self, items) -> None:
        """Mark open invoices paid when matching incoming transfers are seen."""
        vault = self.vault
        if vault is None:
            return
        invoices = vault.invoices()
        if not invoices:
            return
        incoming: dict[str, list[dict]] = {}
        for entry in items:
            if str(entry.get("direction")) not in ("in", "pool"):
                continue
            address = str(entry.get("address") or "")
            if address:
                incoming.setdefault(address, []).append(entry)
        changed = False
        for invoice in invoices:
            if not isinstance(invoice, dict) or invoice.get("status") != "open":
                continue
            entries = incoming.get(str(invoice.get("address") or ""), [])
            if not entries:
                continue
            try:
                required = amount.to_atomic(str(invoice.get("amount") or "0"))
            except ValueError:
                continue
            received = sum(int(e.get("amount") or 0) for e in entries)
            if required > 0 and received >= required:
                invoice["status"] = "paid"
                invoice["paid_amount"] = amount.format_atomic(received)
                invoice["paid_txid"] = str(entries[0].get("txid") or "")
                invoice["paid_at"] = int(time.time())
                changed = True
                try:
                    util.notify(
                        self.app,
                        "Invoice paid",
                        f"{invoice.get('amount')} XMR — {invoice.get('note') or invoice.get('id')}",
                    )
                except Exception:  # noqa: BLE001
                    pass
        if changed:
            try:
                vault.set_invoices(invoices)
            except Exception:  # noqa: BLE001
                pass
            try:
                self.invoice_page.refresh()
            except Exception:  # noqa: BLE001
                pass

    def _history_loaded(self, items) -> None:
        self._history_busy = False
        if self._destroyed:
            return
        self._reconcile_invoices(items)
        self.history_store.clear()
        self._tx_by_id = {}
        incoming = {
            str(e.get("txid")): e
            for e in items
            if str(e.get("direction")) == "in" and e.get("txid")
        }
        if self._seen_incoming is None:
            self._seen_incoming = set(incoming)
        else:
            fresh = [e for txid, e in incoming.items() if txid not in self._seen_incoming]
            if fresh:
                received = sum(int(e.get("amount") or 0) for e in fresh)
                util.notify(
                    self.app,
                    "Incoming Monero",
                    f"Received {amount.format_atomic(received)} XMR",
                )
            self._seen_incoming.update(incoming)
        for entry in items:
            txid = str(entry.get("txid", ""))
            direction = str(entry.get("direction", "in"))
            label = DIRECTION_LABELS.get(direction, direction.title())
            sign = "+" if direction in ("in", "pool") else "−"
            if direction == "failed":
                sign = ""
            date = util.format_timestamp(entry.get("timestamp"))
            fee = amount.format_atomic(entry.get("fee")) if direction in ("out", "pending") else "—"
            height = int(entry.get("height") or 0)
            self.history_store.append([
                date,
                label,
                f"{sign}{amount.format_atomic(entry.get('amount'))}",
                fee,
                f"{height:,}" if height else "—",
                txid,
            ])
            if txid:
                self._tx_by_id[txid] = entry
        if items:
            self.history_status.set_text(f"{len(items)} transaction(s)")
        else:
            self.history_status.set_text("No transactions yet")

    def _history_failed(self, exc: BaseException, manual: bool) -> None:
        self._history_busy = False
        if self._destroyed:
            return
        text = str(exc)
        if not text or "wallet RPC error" in text:
            text = ("Transaction history is unavailable while the node cannot be "
                    "reached. Balances may still be shown from the wallet cache.")
        self.history_status.set_text(text)
        if manual:
            util.show_error(self, "Could not load history", text)

    def _on_row_activated(self, _view, path, _column) -> None:
        try:
            txid = self.history_store[path][5]
        except (IndexError, TypeError):
            return
        entry = self._tx_by_id.get(txid)
        if entry:
            self._show_details(entry)

    def _show_details(self, entry: dict) -> None:
        txid = str(entry.get("txid", ""))
        direction = DIRECTION_LABELS.get(str(entry.get("direction")), "Unknown")
        height = int(entry.get("height") or 0)
        confirmations = int(entry.get("confirmations") or 0)

        dialog = Gtk.Dialog(title="Transaction details", transient_for=self, modal=True)
        dialog.set_default_size(560, -1)
        content = dialog.get_content_area()
        content.set_border_width(16)
        content.set_spacing(10)

        grid = Gtk.Grid(column_spacing=12, row_spacing=6)
        rows = [
            ("Date", util.format_timestamp(entry.get("timestamp"))),
            ("Direction", direction),
            ("Amount", f"{amount.format_atomic(entry.get('amount'))} XMR"),
            ("Fee", f"{amount.format_atomic(entry.get('fee'))} XMR"),
            ("Height", f"{height:,}" if height else "Pending"),
            ("Confirmations", str(confirmations)),
            ("Address", str(entry.get("address") or "—")),
            ("Payment ID", str(entry.get("payment_id") or "—")),
            ("Note", str(entry.get("note") or "—")),
            ("Transaction ID", txid or "—"),
        ]
        for row, (name, value) in enumerate(rows):
            grid.attach(util.label(name), 0, row, 1, 1)
            value_label = util.label(value, wrap=True, selectable=True)
            if name in ("Transaction ID", "Address"):
                value_label.get_style_context().add_class("mono")
            grid.attach(value_label, 1, row, 1, 1)
        content.pack_start(grid, False, False, 0)

        buttons = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        copy_id = Gtk.Button(label="Copy transaction ID")
        copy_id.set_sensitive(bool(txid))
        copy_id.connect("clicked", lambda _b: util.copy_text(self, txid))
        buttons.pack_start(copy_id, False, False, 0)
        if entry.get("direction") in ("out", "pending") and txid:
            copy_key = Gtk.Button(label="Copy transaction key")
            copy_key.connect(
                "clicked",
                lambda _b: self._copy_tx_key(txid, copy_key),
            )
            buttons.pack_start(copy_key, False, False, 0)
        create_proof = Gtk.Button(label="Create proof…")
        create_proof.set_sensitive(bool(txid))
        create_proof.connect(
            "clicked",
            lambda _b, t=txid, a=str(entry.get("address") or self._address):
                self._create_proof_dialog(t, a),
        )
        buttons.pack_start(create_proof, False, False, 0)
        content.pack_start(buttons, False, False, 0)

        dialog.add_button("Close", Gtk.ResponseType.CLOSE)
        dialog.show_all()
        dialog.run()
        dialog.destroy()

    def _copy_tx_key(self, txid: str, button: Gtk.Button) -> None:
        button.set_sensitive(False)

        def done(key: str) -> None:
            util.copy_text(self, key, clear_after=120)
            button.set_label("Copied")
            button.set_sensitive(True)

        def failed(exc: BaseException) -> None:
            button.set_sensitive(True)
            util.show_error(self, "Could not read the transaction key", str(exc))

        util.run_async(lambda: self.service.tx_key(txid), done, failed)

    # -- actions ------------------------------------------------------------

    def open_send_with(self, address: str, amount_text: str) -> None:
        """Prefill the Send tab from a swap order's deposit details."""
        self._swap_prefill = (address, amount_text)
        self.address_entry.set_text(address)
        self.amount_entry.set_text(amount_text)
        self.stack.set_visible_child_name("send")
        self.send_helper_label.set_text(
            f"Swap deposit: send exactly {amount_text} XMR (network fee is added on top)."
        )
        self.exact_amount_button.set_sensitive(True)
        self._set_send_status(
            "Deposit address and exact amount from the swap order were filled in. "
            "Check the address, review the fee, then send.",
            "dim",
        )

    def _on_use_exact_amount(self) -> None:
        if not self._swap_prefill:
            return
        address, amount_text = self._swap_prefill
        self.address_entry.set_text(address)
        self.amount_entry.set_text(amount_text)
        self._set_send_status(
            f"Reset to the exact swap deposit amount: {amount_text} XMR.", "dim"
        )

    def _set_send_status(self, text: str, kind: str | None = None) -> None:
        context = self.send_status.get_style_context()
        for name in ("warning", "success", "dim"):
            context.remove_class(name)
        if kind:
            context.add_class(kind)
        self.send_status.set_text(text)

    def _on_review(self, _button) -> None:
        self._set_send_status("")
        address = self.address_entry.get_text().strip()
        amount_text = self.amount_entry.get_text().strip()
        if address.lower().startswith("monero:"):
            try:
                parsed = parse_monero_uri(address)
            except ValueError as exc:
                self._set_send_status(str(exc), "warning")
                return
            address = parsed["address"]
            if parsed.get("payment_id") and len(address) != 106:
                self._set_send_status(
                    "This payment link asks for a separate payment ID, which AnonWallet "
                    "does not support. Ask the recipient for an integrated address.",
                    "warning",
                )
                return
            if parsed.get("amount") and not amount_text:
                amount_text = str(parsed["amount"])
            self.address_entry.set_text(address)
            if amount_text:
                self.amount_entry.set_text(amount_text)
            note = "Payment link imported"
            if parsed.get("recipient_name"):
                note += f" from {parsed['recipient_name']}"
            self._set_send_status(note + ". Review carefully before sending.", "dim")
        try:
            amount.validate_address(address)
            amount.to_atomic(amount_text)
        except ValueError as exc:
            self._set_send_status(str(exc), "warning")
            return
        if not self._confirm_new_recipient(address):
            return
        priority = int(self.priority_combo.get_active_id() or "0")
        self.send_button.set_sensitive(False)
        self.send_button.set_label("Building transaction…")
        util.run_async(
            lambda: self.service.build_transfer(address, amount_text, priority),
            self._confirm_transaction,
            self._send_failed,
        )

    def _confirm_transaction(self, built: dict) -> None:
        if self._destroyed:
            return
        self.send_button.set_sensitive(True)
        self.send_button.set_label("Review transaction")
        unsigned = bool(built.get("unsigned_txset"))

        dialog = Gtk.Dialog(
            title="Create unsigned transaction" if unsigned else "Confirm transaction",
            transient_for=self, modal=True,
        )
        dialog.set_default_size(540, -1)
        content = dialog.get_content_area()
        content.set_border_width(16)
        content.set_spacing(10)
        content.pack_start(
            util.heading("Create unsigned transaction?" if unsigned else "Send this transaction?"),
            False, False, 0,
        )

        grid = Gtk.Grid(column_spacing=12, row_spacing=8)
        destination = util.label(built["address"], wrap=True, selectable=True)
        destination.get_style_context().add_class("mono")
        rows = [
            ("To", destination),
            ("Amount", util.label(f"{amount.format_atomic(built['amount'])} XMR")),
            ("Network fee", util.label(f"{amount.format_atomic(built['fee'])} XMR")),
            ("Total", util.label(
                f"{amount.format_atomic(int(built['amount']) + int(built['fee']))} XMR"
            )),
        ]
        for row, (name, widget) in enumerate(rows):
            grid.attach(util.label(name), 0, row, 1, 1)
            grid.attach(widget, 1, row, 1, 1)
        content.pack_start(grid, False, False, 0)
        if unsigned:
            content.pack_start(
                util.dim(
                    "This is a watch-only wallet: it cannot sign transactions. Save the "
                    "unsigned transaction file, sign it on an offline wallet that holds "
                    "the spend key, then submit the signed file on this machine."
                ),
                False, False, 0,
            )
        else:
            content.pack_start(
                util.dim("Nothing has been broadcast yet. Sending is irreversible once "
                         "the transaction is relayed to the network."),
                False, False, 0,
            )

        dialog.add_button("Cancel", Gtk.ResponseType.CANCEL)
        accept = dialog.add_button("Save unsigned file…" if unsigned else "Send now", Gtk.ResponseType.OK)
        accept.get_style_context().add_class("suggested-action")
        dialog.show_all()
        response = dialog.run()
        dialog.destroy()
        if response == Gtk.ResponseType.OK:
            if unsigned:
                self._save_unsigned_tx(built)
            else:
                self._relay(built)
        else:
            self._set_send_status("Transaction cancelled.")

    def _save_unsigned_tx(self, built: dict) -> None:
        default_name = "unsigned-" + time.strftime("%Y%m%d-%H%M%S") + ".xmrunsigned"
        path = self._pick_save_file(
            "Save unsigned transaction", default_name, "*.xmrunsigned",
            "Unsigned Monero transaction (*.xmrunsigned)",
        )
        if not path:
            return
        if not path.endswith(".xmrunsigned"):
            path += ".xmrunsigned"
        data = str(built.get("unsigned_txset") or "")

        def work():
            target = Path(path)
            target.write_text(data + "\n", encoding="ascii")
            try:
                os.chmod(path, 0o600)
            except OSError:
                pass
            return str(target)

        def done(saved: str) -> None:
            self._set_send_status("Unsigned transaction saved.", "success")
            util.show_info(
                self,
                "Unsigned transaction saved",
                f"Saved to:\n{saved}\n\nNext steps:\n"
                "1. Take the file to the offline computer that holds the full wallet "
                "(with the spend key).\n"
                "2. Open AnonWallet there and choose Menu → Sign offline transaction…\n"
                "3. Bring the resulting .xmrsigned file back to this computer.\n"
                "4. Choose Menu → Submit signed transaction…",
            )

        def failed(exc: BaseException) -> None:
            self._send_failed(exc)

        util.run_async(work, done, failed)

    def _relay(self, built: dict) -> None:
        self.send_button.set_sensitive(False)
        self.send_button.set_label("Sending…")
        self._set_send_status("Broadcasting the transaction…")
        util.run_async(
            lambda: self.service.relay(built["tx_blob"], built["tx_hash"]),
            lambda txid: self._sent(txid, built),
            self._send_failed,
        )

    def _sent(self, txid: str, built: dict) -> None:
        if self._destroyed:
            return
        self.send_button.set_sensitive(True)
        self.send_button.set_label("Review transaction")
        self._remember_recipient(str(built.get("address") or ""))
        self.address_entry.set_text("")
        self.amount_entry.set_text("")
        self._swap_prefill = None
        self.send_helper_label.set_text("")
        self.exact_amount_button.set_sensitive(False)
        self._set_send_status("Transaction sent.", "success")
        self._show_sent_dialog(txid, built)
        self.refresh_state()
        self.refresh_history()

    def _show_sent_dialog(self, txid: str, built: dict) -> None:
        dialog = Gtk.Dialog(
            title="Transaction sent", transient_for=self, modal=True
        )
        dialog.set_default_size(520, -1)
        content = dialog.get_content_area()
        content.set_border_width(16)
        content.set_spacing(10)
        content.pack_start(util.heading("Transaction broadcast"), False, False, 0)
        content.pack_start(
            util.dim("The network has accepted the transaction. It will confirm "
                     "after it is included in a block."),
            False, False, 0,
        )
        id_label = util.label(txid, wrap=True, selectable=True)
        id_label.get_style_context().add_class("mono")
        content.pack_start(id_label, False, False, 0)

        buttons = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        copy_id = Gtk.Button(label="Copy transaction ID")
        copy_id.connect("clicked", lambda _b: util.copy_text(self, txid))
        buttons.pack_start(copy_id, False, False, 0)
        key = str(built.get("tx_key") or "")
        copy_key = Gtk.Button(label="Copy transaction key")
        copy_key.connect(
            "clicked",
            lambda _b: util.copy_text(self, key, clear_after=120) if key else self._copy_tx_key(txid, copy_key),
        )
        buttons.pack_start(copy_key, False, False, 0)
        content.pack_start(buttons, False, False, 0)

        dialog.add_button("Close", Gtk.ResponseType.CLOSE)
        dialog.show_all()
        dialog.run()
        dialog.destroy()

    def _send_failed(self, exc: BaseException) -> None:
        if self._destroyed:
            return
        self.send_button.set_sensitive(True)
        self.send_button.set_label("Review transaction")
        message = str(exc) or "The transaction could not be completed."
        self._set_send_status(message, "warning")

    def _on_show_seed(self) -> None:
        if self._watch_only:
            util.show_info(
                self,
                "Watch-only wallet",
                "This wallet contains only a view key, so it has no seed or spend key to reveal.",
            )
            return
        if not util.confirm(
            self,
            "Reveal your recovery seed?",
            "Anyone who sees these 25 words can spend all funds in this wallet. "
            "Make sure nobody can see your screen.",
            accept_label="Reveal seed",
            destructive=True,
        ):
            return
        util.run_async(
            self.service.seed,
            self._show_seed,
            lambda exc: util.show_error(self, "Could not read the seed", str(exc)),
        )

    def _show_seed(self, seed: str) -> None:
        if self._destroyed:
            return
        dialog = Gtk.Dialog(
            title="Recovery seed", transient_for=self, modal=True
        )
        dialog.set_default_size(600, -1)
        content = dialog.get_content_area()
        content.set_border_width(16)
        content.set_spacing(10)
        warning = util.label(
            "Write these words on paper. Never store them digitally, photograph "
            "them, or share them with anyone.",
            wrap=True,
        )
        warning.get_style_context().add_class("warning")
        content.pack_start(warning, False, False, 0)

        seed_scroll = Gtk.ScrolledWindow()
        seed_scroll.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        seed_scroll.set_size_request(-1, 120)
        view = Gtk.TextView()
        view.set_editable(False)
        view.set_cursor_visible(False)
        view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        view.get_style_context().add_class("mono")
        view.get_buffer().set_text(seed)
        seed_scroll.add(view)
        content.pack_start(seed_scroll, False, False, 0)

        copy_button = Gtk.Button(label="Copy seed to clipboard")
        copy_button.connect("clicked", lambda _b: util.copy_text(self, seed, clear_after=90))
        content.pack_start(copy_button, False, False, 0)
        content.pack_start(
            util.dim("Clear your clipboard after you have finished."), False, False, 0
        )

        dialog.add_button("Close", Gtk.ResponseType.CLOSE)
        dialog.show_all()
        dialog.run()
        dialog.destroy()

    # -- security, backup, proofs, offline signing ---------------------------

    def _on_user_activity(self, *_args) -> bool:
        self._last_activity = time.monotonic()
        return False

    def _on_key_press(self, _widget, event):
        self._last_activity = time.monotonic()
        try:
            state = event.state & Gtk.accelerator_get_default_mod_mask()
            combo = Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.SHIFT_MASK
            if (state & combo) == combo and event.keyval in (Gdk.KEY_l, Gdk.KEY_L):
                GLib.idle_add(self._panic_lock)
                return True
        except Exception:  # noqa: BLE001
            pass
        return False

    def _panic_lock(self):
        self._on_lock()
        return False

    def _check_idle(self):
        if self._destroyed:
            return False
        try:
            display = Gdk.Display.get_default()
            seat = display.get_default_seat() if display is not None else None
            pointer = seat.get_pointer() if seat is not None else None
            if pointer is not None:
                _screen, x, y = pointer.get_position()
                if (x, y) != self._last_pointer:
                    self._last_pointer = (x, y)
                    self._last_activity = time.monotonic()
        except Exception:  # noqa: BLE001
            pass
        try:
            limit = int(self.app.cfg.get("auto_lock_seconds") or 0)
        except (TypeError, ValueError):
            limit = 0
        if limit <= 0:
            return True
        if len(Gtk.Window.list_toplevels()) > 1:
            self._last_activity = time.monotonic()
            return True
        if time.monotonic() - self._last_activity >= limit and not self._auto_lock_busy:
            self._auto_lock_busy = True
            self._on_lock()
        return True

    def _on_security_settings(self) -> None:
        cfg = self.app.cfg
        dialog = Gtk.Dialog(title="Security settings", transient_for=self, modal=True)
        dialog.set_default_size(580, -1)
        content = dialog.get_content_area()
        content.set_border_width(16)
        content.set_spacing(10)
        content.pack_start(util.heading("Security & privacy settings"), False, False, 0)

        grid = Gtk.Grid(column_spacing=12, row_spacing=10)
        auto_combo = Gtk.ComboBoxText()
        options = [
            ("0", "Off"), ("60", "1 minute"), ("300", "5 minutes"),
            ("600", "10 minutes"), ("900", "15 minutes"), ("1800", "30 minutes"),
            ("3600", "1 hour"),
        ]
        for value, label in options:
            auto_combo.append(value, label)
        current = str(int(cfg.get("auto_lock_seconds", 300) or 0))
        auto_combo.set_active_id(current if current in dict(options) else "300")
        grid.attach(util.label("Auto-lock after inactivity"), 0, 0, 1, 1)
        grid.attach(auto_combo, 1, 0, 1, 1)

        tor_check = Gtk.CheckButton(label="Tor-only mode (kill switch — refuse direct connections)")
        tor_check.set_active(bool(cfg.get("tor_only", False)))
        grid.attach(tor_check, 0, 1, 2, 1)

        sandbox_check = Gtk.CheckButton(label="Sandbox wallet-rpc and monerod with bubblewrap")
        sandbox_check.set_active(bool(cfg.get("sandbox", True)))
        sandbox_check.set_sensitive(sandbox.available())
        grid.attach(sandbox_check, 0, 2, 2, 1)
        content.pack_start(grid, False, False, 0)

        content.pack_start(util.dim(tor.status_text()), False, False, 0)
        content.pack_start(
            util.dim("Sandbox support: " + sandbox.summary() + ". Changes apply the next time the backend starts."),
            False, False, 0,
        )
        content.pack_start(
            util.dim(
                "Tor-only mode blocks market data, swaps, remote-node connections and "
                "binary downloads unless Tor is available. Local node peer traffic is "
                "not routed through Tor."
            ),
            False, False, 0,
        )
        if tor_check.get_active() and tor_proxy() is None:
            warn = util.label(
                "Tor is not available right now. Tor-only mode will block network "
                "features until Tor is running.",
                wrap=True,
            )
            warn.get_style_context().add_class("warning")
            content.pack_start(warn, False, False, 0)

        dialog.add_button("Cancel", Gtk.ResponseType.CANCEL)
        save = dialog.add_button("Save", Gtk.ResponseType.OK)
        save.get_style_context().add_class("suggested-action")
        dialog.show_all()
        response = dialog.run()
        selected = (auto_combo.get_active_id(), tor_check.get_active(), sandbox_check.get_active())
        dialog.destroy()
        if response != Gtk.ResponseType.OK:
            return
        cfg["auto_lock_seconds"] = int(selected[0] or "300")
        cfg["tor_only"] = bool(selected[1])
        if cfg["tor_only"]:
            cfg["use_tor"] = True
        cfg["sandbox"] = bool(selected[2])
        try:
            config.save(cfg)
        except OSError:
            pass
        policy.set_tor_only(cfg["tor_only"])
        policy.set_use_tor(bool(cfg.get("use_tor", False)))
        policy.set_sandbox(cfg["sandbox"])
        self._last_activity = time.monotonic()
        label = dict(options).get(str(cfg["auto_lock_seconds"]), "5 minutes")
        util.show_info(
            self,
            "Security settings saved",
            f"Auto-lock: {label}\n"
            f"Tor-only mode: {'on' if cfg['tor_only'] else 'off'}\n"
            f"Backend sandbox: {'on' if cfg['sandbox'] else 'off'} (applies on next backend start)",
        )

    def _pick_open_file(self, title: str, pattern: str, description: str) -> str | None:
        chooser = Gtk.FileChooserDialog(
            title=title, transient_for=self, action=Gtk.FileChooserAction.OPEN
        )
        chooser.add_buttons("Cancel", Gtk.ResponseType.CANCEL, "Open", Gtk.ResponseType.ACCEPT)
        user_filter = Gtk.FileFilter()
        user_filter.set_name(description)
        user_filter.add_pattern(pattern)
        chooser.add_filter(user_filter)
        all_filter = Gtk.FileFilter()
        all_filter.set_name("All files")
        all_filter.add_pattern("*")
        chooser.add_filter(all_filter)
        path = chooser.get_filename() if chooser.run() == Gtk.ResponseType.ACCEPT else None
        chooser.destroy()
        return path

    def _pick_save_file(self, title: str, default_name: str, pattern: str, description: str) -> str | None:
        chooser = Gtk.FileChooserDialog(
            title=title, transient_for=self, action=Gtk.FileChooserAction.SAVE
        )
        chooser.add_buttons("Cancel", Gtk.ResponseType.CANCEL, "Save", Gtk.ResponseType.ACCEPT)
        chooser.set_do_overwrite_confirmation(True)
        user_filter = Gtk.FileFilter()
        user_filter.set_name(description)
        user_filter.add_pattern(pattern)
        chooser.add_filter(user_filter)
        chooser.set_current_name(default_name)
        path = chooser.get_filename() if chooser.run() == Gtk.ResponseType.ACCEPT else None
        chooser.destroy()
        return path

    def _ask_backup_passphrase(self) -> str | None:
        dialog = Gtk.Dialog(title="Backup passphrase", transient_for=self, modal=True)
        content = dialog.get_content_area()
        content.set_border_width(16)
        content.set_spacing(10)
        content.pack_start(util.heading("Encrypt the backup"), False, False, 0)
        content.pack_start(
            util.dim(
                "Choose a passphrase for this backup file. It is independent of your "
                "wallet password. Without it the backup cannot be restored."
            ),
            False, False, 0,
        )
        grid = Gtk.Grid(column_spacing=10, row_spacing=8)
        first = Gtk.Entry()
        first.set_visibility(False)
        first.set_input_purpose(Gtk.InputPurpose.PASSWORD)
        first.set_width_chars(30)
        second = Gtk.Entry()
        second.set_visibility(False)
        second.set_input_purpose(Gtk.InputPurpose.PASSWORD)
        second.set_width_chars(30)
        grid.attach(util.label("Backup passphrase"), 0, 0, 1, 1)
        grid.attach(first, 1, 0, 1, 1)
        grid.attach(util.label("Confirm passphrase"), 0, 1, 1, 1)
        grid.attach(second, 1, 1, 1, 1)
        content.pack_start(grid, False, False, 0)
        dialog.add_button("Cancel", Gtk.ResponseType.CANCEL)
        ok = dialog.add_button("Continue", Gtk.ResponseType.OK)
        ok.get_style_context().add_class("suggested-action")
        dialog.show_all()
        chosen = None
        while True:
            response = dialog.run()
            if response != Gtk.ResponseType.OK:
                break
            p1, p2 = first.get_text(), second.get_text()
            if len(p1) < 8:
                util.show_error(dialog, "Passphrase too short", "Use at least 8 characters.")
                continue
            if p1 != p2:
                util.show_error(dialog, "Passphrases differ", "The passphrases do not match.")
                continue
            chosen = p1
            break
        dialog.destroy()
        return chosen

    def _on_create_backup(self) -> None:
        if self._watch_only:
            util.show_info(
                self,
                "Watch-only wallet",
                "Watch-only wallets have no seed or spend key, so there is no seed "
                "backup to create. Keep the address and view key safe instead.",
            )
            return
        if self._backup_busy:
            return
        passphrase = self._ask_backup_passphrase()
        if passphrase is None:
            return
        safe = "".join(
            ch for ch in (self.service.wallet_name or "wallet") if ch.isalnum() or ch in "-_"
        ) or "wallet"
        path = self._pick_save_file(
            "Save encrypted backup",
            f"{safe}-{time.strftime('%Y%m%d')}.anonbackup",
            "*.anonbackup",
            "AnonWallet backup (*.anonbackup)",
        )
        if not path:
            return
        if not path.endswith(".anonbackup"):
            path += ".anonbackup"
        self._backup_busy = True
        self._set_send_status("Creating encrypted backup…", "dim")
        wallet_name = self.service.wallet_name or "wallet"
        height = int(self.app.cfg.get("wallet_restore_height") or 0)

        def work():
            seed = self.service.seed()
            address = self.service.address()
            backup.create_backup(
                path, passphrase, wallet_name=wallet_name, address=address,
                seed=seed, restore_height=height,
            )
            return path

        def done(saved: str) -> None:
            self._backup_busy = False
            verified = list(self.app.cfg.get("backup_verified_wallets") or [])
            current = self.service.wallet_name or ""
            if current and current not in verified:
                verified.append(current)
                self.app.cfg["backup_verified_wallets"] = verified
                try:
                    config.save(self.app.cfg)
                except OSError:
                    pass
            self._set_send_status("Encrypted backup created.", "success")
            util.show_info(
                self,
                "Encrypted backup created",
                f"Saved an encrypted backup to:\n{saved}\n\nKeep the file and its "
                "passphrase separate. Anyone who has both can spend your funds.",
            )

        def failed(exc: BaseException) -> None:
            self._backup_busy = False
            self._set_send_status(str(exc) or "Could not create the backup.", "warning")
            util.show_error(self, "Backup failed", str(exc) or "Could not create the backup.")

        util.run_async(work, done, failed)

    def _on_verify_proof(self) -> None:
        dialog = Gtk.Dialog(title="Verify transaction proof", transient_for=self, modal=True)
        dialog.set_default_size(580, -1)
        content = dialog.get_content_area()
        content.set_border_width(16)
        content.set_spacing(10)
        content.pack_start(util.heading("Verify a transaction proof"), False, False, 0)
        content.pack_start(
            util.dim(
                "Paste the transaction ID, the address the proof was made against, "
                "the message (if any) and the signature."
            ),
            False, False, 0,
        )
        grid = Gtk.Grid(column_spacing=10, row_spacing=8)
        txid_entry = Gtk.Entry()
        txid_entry.set_width_chars(64)
        txid_entry.get_style_context().add_class("mono")
        address_entry = Gtk.Entry()
        address_entry.set_width_chars(64)
        address_entry.get_style_context().add_class("mono")
        address_entry.set_text(self._address or "")
        message_entry = Gtk.Entry()
        message_entry.set_width_chars(64)
        sig_scroll = Gtk.ScrolledWindow()
        sig_scroll.set_size_request(-1, 90)
        sig_view = Gtk.TextView()
        sig_view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        sig_view.get_style_context().add_class("mono")
        sig_scroll.add(sig_view)
        grid.attach(util.label("Transaction ID"), 0, 0, 1, 1)
        grid.attach(txid_entry, 1, 0, 1, 1)
        grid.attach(util.label("Address"), 0, 1, 1, 1)
        grid.attach(address_entry, 1, 1, 1, 1)
        grid.attach(util.label("Message"), 0, 2, 1, 1)
        grid.attach(message_entry, 1, 2, 1, 1)
        grid.attach(util.label("Signature"), 0, 3, 1, 1)
        grid.attach(sig_scroll, 1, 3, 1, 1)
        content.pack_start(grid, False, False, 0)
        dialog.add_button("Cancel", Gtk.ResponseType.CANCEL)
        verify = dialog.add_button("Verify", Gtk.ResponseType.OK)
        verify.get_style_context().add_class("suggested-action")
        dialog.show_all()
        details = None
        while True:
            response = dialog.run()
            if response != Gtk.ResponseType.OK:
                break
            buffer = sig_view.get_buffer()
            signature = buffer.get_text(
                buffer.get_start_iter(), buffer.get_end_iter(), True
            ).strip()
            txid = txid_entry.get_text().strip()
            address = address_entry.get_text().strip()
            message = message_entry.get_text()
            if not txid or not address or not signature:
                util.show_error(
                    dialog, "Missing details",
                    "Transaction ID, address and signature are required.",
                )
                continue
            details = (txid, address, message, signature)
            break
        dialog.destroy()
        if details is None:
            return
        txid, address, message, signature = details

        def done(result: dict) -> None:
            if result.get("good"):
                util.show_info(
                    self,
                    "Proof valid",
                    "The signature proves this transaction to that address.\n\n"
                    f"Received: {amount.format_atomic(result.get('received'))} XMR\n"
                    f"Confirmations: {result.get('confirmations', 0)}\n"
                    + ("In pool: yes" if result.get("in_pool") else ""),
                )
            else:
                util.show_error(
                    self,
                    "Proof not valid",
                    "The signature does not prove this transaction to that address "
                    "with that message.",
                )

        def failed(exc: BaseException) -> None:
            util.show_error(self, "Could not verify the proof", str(exc))

        util.run_async(
            lambda: self.service.check_tx_proof(txid, address, message, signature),
            done, failed,
        )

    def _create_proof_dialog(self, txid: str, default_address: str) -> None:
        dialog = Gtk.Dialog(title="Create transaction proof", transient_for=self, modal=True)
        dialog.set_default_size(560, -1)
        content = dialog.get_content_area()
        content.set_border_width(16)
        content.set_spacing(10)
        content.pack_start(util.heading("Create a transaction proof"), False, False, 0)
        tx_label = util.label(txid, wrap=True, selectable=True)
        tx_label.get_style_context().add_class("mono")
        content.pack_start(tx_label, False, False, 0)
        content.pack_start(
            util.dim("The recipient uses this signature to verify the payment without revealing your view key."),
            False, False, 0,
        )
        grid = Gtk.Grid(column_spacing=10, row_spacing=8)
        address_entry = Gtk.Entry()
        address_entry.set_width_chars(62)
        address_entry.get_style_context().add_class("mono")
        address_entry.set_text(default_address or self._address or "")
        message_entry = Gtk.Entry()
        message_entry.set_width_chars(62)
        grid.attach(util.label("Address"), 0, 0, 1, 1)
        grid.attach(address_entry, 1, 0, 1, 1)
        grid.attach(util.label("Message (optional)"), 0, 1, 1, 1)
        grid.attach(message_entry, 1, 1, 1, 1)
        content.pack_start(grid, False, False, 0)
        dialog.add_button("Cancel", Gtk.ResponseType.CANCEL)
        create = dialog.add_button("Create proof", Gtk.ResponseType.OK)
        create.get_style_context().add_class("suggested-action")
        dialog.show_all()
        details = None
        while True:
            response = dialog.run()
            if response != Gtk.ResponseType.OK:
                break
            address = address_entry.get_text().strip()
            message = message_entry.get_text()
            try:
                amount.validate_address(address)
            except ValueError as exc:
                util.show_error(dialog, "Invalid address", str(exc))
                continue
            details = (address, message)
            break
        dialog.destroy()
        if details is None:
            return
        address, message = details

        def done(signature: str) -> None:
            self._show_proof_result(txid, signature)

        def failed(exc: BaseException) -> None:
            util.show_error(self, "Could not create proof", str(exc))

        util.run_async(lambda: self.service.tx_proof(txid, address, message), done, failed)

    def _show_proof_result(self, txid: str, signature: str) -> None:
        dialog = Gtk.Dialog(title="Transaction proof", transient_for=self, modal=True)
        dialog.set_default_size(600, -1)
        content = dialog.get_content_area()
        content.set_border_width(16)
        content.set_spacing(10)
        content.pack_start(util.heading("Transaction proof"), False, False, 0)
        content.pack_start(
            util.dim("Share the transaction ID, address, message and this signature. "
                     "The recipient can verify it with Menu → Verify transaction proof…"),
            False, False, 0,
        )
        scroll = Gtk.ScrolledWindow()
        scroll.set_size_request(-1, 110)
        view = Gtk.TextView()
        view.set_editable(False)
        view.set_cursor_visible(False)
        view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        view.get_style_context().add_class("mono")
        view.get_buffer().set_text(signature)
        scroll.add(view)
        content.pack_start(scroll, False, False, 0)
        copy_button = Gtk.Button(label="Copy proof signature")
        copy_button.connect("clicked", lambda _b: util.copy_text(self, signature))
        content.pack_start(copy_button, False, False, 0)
        dialog.add_button("Close", Gtk.ResponseType.CLOSE)
        dialog.show_all()
        dialog.run()
        dialog.destroy()

    def _on_sign_offline(self) -> None:
        path = self._pick_open_file(
            "Choose an unsigned transaction file", "*.xmrunsigned",
            "Unsigned Monero transaction (*.xmrunsigned)",
        )
        if not path:
            return
        try:
            text = Path(path).read_text(encoding="ascii", errors="ignore").strip()
        except OSError as exc:
            util.show_error(self, "Could not read the file", str(exc))
            return
        if not text:
            util.show_error(self, "Empty file", "The selected file is empty.")
            return
        self._set_send_status("Signing transaction offline…", "dim")

        def done(result: dict) -> None:
            self._set_send_status("Transaction signed.", "success")
            self._save_signed_tx(result, path)

        def failed(exc: BaseException) -> None:
            message = str(exc) or "Signing failed."
            if "watch-only" in message.lower():
                message = ("Signing requires a full wallet with the spend key. "
                           "This wallet is watch-only.")
            self._set_send_status(message, "warning")
            util.show_error(self, "Could not sign the transaction", message)

        util.run_async(lambda: self.service.sign_transfer(text), done, failed)

    def _save_signed_tx(self, result: dict, source_path: str) -> None:
        stem = Path(source_path).name
        if stem.endswith(".xmrunsigned"):
            stem = stem[:-len(".xmrunsigned")]
        path = self._pick_save_file(
            "Save signed transaction", stem + ".xmrsigned", "*.xmrsigned",
            "Signed Monero transaction (*.xmrsigned)",
        )
        if not path:
            return
        if not path.endswith(".xmrsigned"):
            path += ".xmrsigned"
        signed = str(result.get("signed_txset") or "")
        hashes = result.get("tx_hashes") or []
        keys = result.get("tx_keys") or []

        def work():
            target = Path(path)
            target.write_text(signed + "\n", encoding="ascii")
            try:
                os.chmod(path, 0o600)
            except OSError:
                pass
            return str(target)

        def done(saved: str) -> None:
            lines = ["Signed transaction saved to:", saved, ""]
            if hashes:
                lines.append("Transaction ID: " + ", ".join(hashes))
            if keys:
                lines.append("Transaction key: " + ", ".join(keys))
            lines += [
                "",
                "Copy the .xmrsigned file to the online machine and choose "
                "Menu → Submit signed transaction…",
            ]
            util.show_info(self, "Transaction signed", "\n".join(lines))

        def failed(exc: BaseException) -> None:
            util.show_error(self, "Could not save the signed transaction", str(exc))

        util.run_async(work, done, failed)

    def _on_submit_signed(self) -> None:
        path = self._pick_open_file(
            "Choose a signed transaction file", "*.xmrsigned",
            "Signed Monero transaction (*.xmrsigned)",
        )
        if not path:
            return
        try:
            text = Path(path).read_text(encoding="ascii", errors="ignore").strip()
        except OSError as exc:
            util.show_error(self, "Could not read the file", str(exc))
            return
        if not text:
            util.show_error(self, "Empty file", "The selected file is empty.")
            return
        self._set_send_status("Submitting signed transaction…", "dim")

        def done(hashes: list[str]) -> None:
            self._set_send_status("Signed transaction submitted.", "success")
            util.show_info(
                self,
                "Transaction broadcast",
                "Broadcast transaction ID(s):\n" + ("\n".join(hashes) or "(no hashes returned)"),
            )
            self.refresh_state()
            self.refresh_history()

        def failed(exc: BaseException) -> None:
            self._set_send_status(str(exc) or "Submission failed.", "warning")
            util.show_error(self, "Could not submit the transaction", str(exc) or "Submission failed.")

        util.run_async(lambda: self.service.submit_transfer(text), done, failed)

    # -- newcomer safety & guides -------------------------------------------

    def _on_send_amount_changed(self, *_args) -> None:
        self._update_send_fiat()

    def _update_send_fiat(self) -> None:
        try:
            text = self.amount_entry.get_text().strip()
            data = getattr(self.market_page, "_data", None)
            if not text or not data:
                self.send_fiat_label.set_text("")
                return
            value = Decimal(text)
            if not value.is_finite() or value <= 0:
                raise ValueError
            price = float(data.get("price") or 0)
            if price <= 0:
                self.send_fiat_label.set_text("")
                return
            fiat = float(value) * price
            self.send_fiat_label.set_text(
                f"≈ {market_core.format_money(fiat, str(data.get('currency') or 'usd'))} at current price"
            )
        except Exception:  # noqa: BLE001
            try:
                self.send_fiat_label.set_text("")
            except Exception:  # noqa: BLE001
                pass

    def _recipient_fingerprint(self, address: str) -> str:
        digest = hashlib.sha256(address.encode("utf-8")).hexdigest().upper()
        return "-".join(digest[i:i + 4] for i in range(0, 16, 4))

    def _remember_recipient(self, address: str) -> None:
        if self.vault is None or not address:
            return
        try:
            self.vault.remember_recipient(address)
        except Exception:  # noqa: BLE001
            pass

    def _confirm_new_recipient(self, address: str) -> bool:
        if self.vault is None or address in self.vault.known_recipients():
            return True
        dialog = Gtk.Dialog(
            title="First time sending to this address", transient_for=self, modal=True
        )
        dialog.set_default_size(600, -1)
        content = dialog.get_content_area()
        content.set_border_width(16)
        content.set_spacing(10)
        content.pack_start(util.heading("New recipient — verify the address"), False, False, 0)
        content.pack_start(
            util.dim(
                "This address is not in your address book or previous recipients. Monero "
                "transactions cannot be reversed, so check it before continuing."
            ),
            False, False, 4,
        )
        addr_label = util.label(address, wrap=True, selectable=True)
        addr_label.get_style_context().add_class("mono")
        content.pack_start(addr_label, False, False, 0)
        fingerprint = util.label("Address fingerprint: " + self._recipient_fingerprint(address))
        fingerprint.get_style_context().add_class("title-large")
        content.pack_start(fingerprint, False, False, 0)
        content.pack_start(
            util.dim(
                "The fingerprint is derived from the address. Compare it with what the "
                "recipient tells you, or verify the full address character by character."
            ),
            False, False, 0,
        )
        check = Gtk.CheckButton(label="I checked this address and trust it")
        content.pack_start(check, False, False, 4)
        dialog.add_button("Cancel", Gtk.ResponseType.CANCEL)
        cont = dialog.add_button("Continue", Gtk.ResponseType.OK)
        cont.get_style_context().add_class("suggested-action")
        cont.set_sensitive(False)
        check.connect("toggled", lambda c: cont.set_sensitive(c.get_active()))
        dialog.show_all()
        response = dialog.run()
        accepted = bool(check.get_active())
        dialog.destroy()
        if response == Gtk.ResponseType.OK and accepted:
            return True
        self._set_send_status("Transaction cancelled.", "dim")
        return False

    def _apply_ui_mode(self) -> None:
        adv = bool(getattr(self, "advanced_mode", True))
        for name in ("node", "invoice"):
            try:
                self.stack.get_child_by_name(name).set_visible(adv)
            except Exception:  # noqa: BLE001
                pass
        for widget in (getattr(self, "sub_row", None), getattr(self, "sub_label", None)):
            if widget is not None:
                widget.set_visible(adv)
        for label_text in (
            "Verify transaction proof…", "Sign offline transaction…", "Submit signed transaction…",
        ):
            button = getattr(self, "_menu_buttons", {}).get(label_text)
            if button is not None:
                button.set_visible(adv)
        if not adv:
            try:
                if self.stack.get_visible_child_name() in ("node", "invoice"):
                    self.stack.set_visible_child_name("receive")
            except Exception:  # noqa: BLE001
                pass

    def _on_toggle_advanced(self) -> None:
        self.advanced_mode = not self.advanced_mode
        self.app.cfg["advanced_mode"] = self.advanced_mode
        try:
            config.save(self.app.cfg)
        except OSError:
            pass
        self._apply_ui_mode()
        self._set_send_status(
            "Switched to " + ("advanced" if self.advanced_mode else "simple") + " interface.",
            "dim",
        )

    def _info_dialog(self, title: str, heading_text: str, lines, footer: str = "") -> None:
        dialog = Gtk.Dialog(title=title, transient_for=self, modal=True)
        dialog.set_default_size(680, 560)
        content = dialog.get_content_area()
        content.set_border_width(16)
        content.set_spacing(8)
        content.pack_start(util.heading(heading_text), False, False, 0)
        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        for side in ("start", "end", "top", "bottom"):
            getattr(box, f"set_margin_{side}")(6)
        for head, body, kind in lines:
            head_label = util.label(head)
            head_label.get_style_context().add_class("title-large")
            if kind in ("ok", "warn"):
                head_label.get_style_context().add_class(kind)
            box.pack_start(head_label, False, False, 0)
            if body:
                box.pack_start(util.dim(body), False, False, 0)
        scroll.add(box)
        content.pack_start(scroll, True, True, 0)
        if footer:
            foot = util.label(footer, wrap=True)
            foot.get_style_context().add_class("dim")
            content.pack_start(foot, False, False, 0)
        dialog.add_button("Close", Gtk.ResponseType.CLOSE)
        dialog.show_all()
        dialog.run()
        dialog.destroy()

    def _on_security_dashboard(self) -> None:
        cfg = self.app.cfg
        name = self.service.wallet_name or ""
        verified = name in (cfg.get("backup_verified_wallets") or [])
        auto = int(cfg.get("auto_lock_seconds") or 0)
        sandbox_ok = sandbox.available()
        proc_sandboxed = False
        try:
            process = self.service.process
            if process is not None:
                cmdline = Path(f"/proc/{process.pid}/cmdline").read_bytes()
                proc_sandboxed = b"bwrap" in cmdline
        except Exception:  # noqa: BLE001
            pass
        tor_switch = bool(cfg.get("tor_only", False))
        tor_ok = tor_proxy() is not None
        lines = [
            (
                "Seed backup verified",
                "Verified on this computer." if verified
                else ("Watch-only wallet: no seed to back up." if self._watch_only
                      else "Not verified yet — use Show recovery seed / Test recovery seed."),
                "ok" if (verified or self._watch_only) else "warn",
            ),
            (
                "Auto-lock",
                f"Locks after {auto // 60} minute(s) of inactivity." if auto
                else "Off — enable it in Security settings.",
                "ok" if auto else "warn",
            ),
            (
                "Tor-only kill switch",
                "On — direct connections are refused when Tor is unavailable." if tor_switch
                else "Off — traffic may go direct when Tor is unavailable.",
                "ok" if tor_switch else "warn",
            ),
            ("Tor", tor.status_text(), "ok" if tor_ok else "warn"),
            (
                "Backend sandbox",
                "wallet-rpc is running inside bubblewrap (bwrap)." if proc_sandboxed
                else ("bwrap is available and applies next backend start." if sandbox_ok
                      else "bubblewrap not usable here: " + sandbox.summary()),
                "ok" if (proc_sandboxed or sandbox_ok) else "warn",
            ),
            (
                "Encrypted vault",
                "Address book, recipients and swap history are encrypted in vault.enc."
                if self.vault is not None else "Vault unavailable for this session.",
                "ok" if self.vault is not None else "warn",
            ),
            (
                "Spending key",
                "Watch-only wallet: no spend key on this machine." if self._watch_only
                else "Spend key is protected by the wallet password and Monero's wallet encryption.",
                "ok",
            ),
            ("Theme", f"{getattr(self.app, 'theme', 'dark')} mode", "ok"),
        ]
        footer = (
            "Honest limit: no software wallet is unhackable. While unlocked, keys exist in "
            "memory; a stealer or keylogger running as your user can capture the password as "
            "you type it or act during the session. Use full-disk encryption, a strong unique "
            "password, panic lock (Ctrl+Shift+L), and an air-gapped workflow for large funds."
        )
        self._info_dialog("Security dashboard", "Security dashboard", lines, footer)

    def _on_glossary(self) -> None:
        lines = [
            ("Address", "Your public receiving address (starts with 4; subaddresses start with 8). Safe to share.", ""),
            ("Subaddress", "A second address belonging to the same wallet. Use a fresh one per payer so payments cannot be linked to each other.", ""),
            ("25-word seed", "The master backup of your wallet. Anyone who has it can spend your XMR. Never share it or type it into a website.", "warn"),
            ("Wallet password", "Encrypts the wallet file on this computer. It cannot be recovered; restoring from the seed is the only reset.", ""),
            ("Node", "A computer that relays the Monero blockchain. Your wallet still verifies and signs everything locally. A remote node sees your IP (unless Tor is on) and your view key — never your spend key.", ""),
            ("Tor", "An anonymity network. With Tor on, the node, market and swap services cannot see your IP address.", ""),
            ("Spendable balance", "Incoming XMR becomes spendable after about 20 minutes (10 confirmations). Until then it shows as pending.", ""),
            ("Confirmations", "Number of blocks containing your transaction. More confirmations means more settled.", ""),
            ("Priority / fee", "Economy pays less and may confirm slower; Fast pays more and confirms sooner.", ""),
            ("Payment link (monero:)", "A link or QR code with an address and optional amount/name. Paste it into the Send address field.", ""),
            ("Transaction ID / key / proof", "The ID identifies a transfer. A transaction key or proof lets you prove a payment without revealing your view key.", ""),
            ("Watch-only wallet", "A wallet holding only the view key. It can show balances and build unsigned transactions but cannot spend; signing happens on an offline wallet.", ""),
            ("Air-gapped signing", "Build an unsigned file online → sign it on an offline wallet → submit the signed file online.", ""),
        ]
        self._info_dialog("Glossary", "Monero jargon, in plain words", lines)

    def _on_scam_checklist(self) -> None:
        lines = [
            ("1. Never share your 25-word seed", "No wallet, exchange, admin or support agent ever needs it. Anyone who asks for it is stealing from you.", "warn"),
            ("2. No one can recover your seed for you", "If you lose the written seed, the funds are gone. There is no reset link and no support desk that can restore it.", "warn"),
            ("3. Never type the seed into a website or pop-up", "Fake 'wallet validation', 'sync' or 'airdrop' pages exist to steal seeds.", "warn"),
            ("4. Install from official sources", "AnonWallet verifies signed Monero checksums. Search ads and lookalike domains often distribute fake wallets.", "warn"),
            ("5. Treat unsolicited 'support' as a scam", "Real support never DMs first, never asks for your seed, and never needs remote access.", "warn"),
            ("6. Verify the whole recipient address", "Monero transfers cannot be reversed. Use the address book, QR codes and the new-recipient check.", "warn"),
            ("7. Ignore 'doubling', 'recovery' and guaranteed-return offers", "They are always scams.", "warn"),
            ("8. Use a unique, long password", "At least 10 characters; a few random words is ideal. Never reuse a password from another site.", "ok"),
            ("9. Lock when you walk away", "Auto-lock, screen-lock lock, and Ctrl+Shift+L panic lock close the wallet and clear the clipboard.", "ok"),
            ("10. If you suspect compromise", "Panic-lock now. On a clean machine, restore into a fresh wallet and move the funds. Do not keep using a possibly infected computer.", "ok"),
            ("11. Remember XMR is volatile", "Prices can move sharply; swap providers are independent third parties. Nothing here is financial advice.", ""),
        ]
        self._info_dialog("Safety & scam checklist", "Staying safe with Monero", lines)

    def _on_print_backup_sheet(self) -> None:
        if self._watch_only:
            util.show_info(self, "Watch-only wallet", "Watch-only wallets have no seed to print.")
            return
        if not util.confirm(
            self,
            "Save printable backup sheet?",
            "The sheet contains your 25-word seed in plain text. Save it with 0600 "
            "permissions, print it offline, then delete the HTML file. Continue?",
            accept_label="Choose file",
        ):
            return
        safe = "".join(
            ch for ch in (self.service.wallet_name or "wallet") if ch.isalnum() or ch in "-_"
        ) or "wallet"
        path = self._pick_save_file(
            "Save printable backup sheet", f"{safe}-backup-sheet.html", "*.html",
            "HTML document (*.html)",
        )
        if not path:
            return
        if not path.endswith(".html"):
            path += ".html"
        height = int(self.app.cfg.get("wallet_restore_height") or 0)
        wallet_name = self.service.wallet_name or "wallet"

        def work():
            seed = self.service.seed()
            address = self.service.address()
            page = backup.build_backup_sheet_html(
                wallet_name=wallet_name, address=address, seed=seed, restore_height=height
            )
            target = Path(path)
            target.write_text(page, encoding="utf-8")
            try:
                os.chmod(path, 0o600)
            except OSError:
                pass
            return str(target)

        def done(saved: str) -> None:
            util.show_info(
                self, "Backup sheet saved",
                f"Saved to:\n{saved}\n\nOpen it in a browser and print it, then delete "
                "the HTML file. It contains your seed in plain text.",
            )

        def failed(exc: BaseException) -> None:
            util.show_error(self, "Could not save the backup sheet", str(exc))

        util.run_async(work, done, failed)

    def _on_recovery_drill(self) -> None:
        if self._watch_only:
            util.show_info(self, "Watch-only wallet", "There is no seed to test for a watch-only wallet.")
            return
        dialog = Gtk.Dialog(title="Test recovery seed (drill)", transient_for=self, modal=True)
        dialog.set_default_size(580, -1)
        content = dialog.get_content_area()
        content.set_border_width(16)
        content.set_spacing(10)
        content.pack_start(util.heading("Test your written backup"), False, False, 0)
        content.pack_start(
            util.dim(
                "Type the 25 words from your written backup. The seed is kept only in memory "
                "for this test; a temporary wallet is created, compared with this wallet, then "
                "deleted. Nothing is saved."
            ),
            False, False, 0,
        )
        seed_scroll = Gtk.ScrolledWindow()
        seed_scroll.set_size_request(-1, 100)
        seed_view = Gtk.TextView()
        seed_view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        seed_view.get_style_context().add_class("mono")
        seed_scroll.add(seed_view)
        content.pack_start(seed_scroll, False, False, 0)
        height_entry = Gtk.Entry()
        height_entry.set_text("0")
        height_entry.set_width_chars(14)
        content.pack_start(util.label("Restore height (optional, 0 = full scan)"), False, False, 0)
        content.pack_start(height_entry, False, False, 0)
        dialog.add_button("Cancel", Gtk.ResponseType.CANCEL)
        run_button = dialog.add_button("Run drill", Gtk.ResponseType.OK)
        run_button.get_style_context().add_class("suggested-action")
        dialog.show_all()
        chosen = None
        while True:
            response = dialog.run()
            if response != Gtk.ResponseType.OK:
                break
            buffer = seed_view.get_buffer()
            text = buffer.get_text(buffer.get_start_iter(), buffer.get_end_iter(), True).strip()
            words = text.split()
            if len(words) != 25 or any(len(word) > 60 or not word.isprintable() for word in words):
                util.show_error(dialog, "Enter all 25 words", "A Monero seed has exactly 25 words.")
                continue
            try:
                height = int(height_entry.get_text().strip() or "0")
                if height < 0:
                    raise ValueError
            except ValueError:
                util.show_error(dialog, "Invalid height", "Restore height must be a whole number.")
                continue
            chosen = (words, height)
            break
        dialog.destroy()
        if chosen is None:
            return
        words, height = chosen
        expected = self._address
        binaries = self.service.binaries

        def work():
            from ..core.secure import random_hex
            from ..core.wallet import WalletService

            temp = WalletService(binaries)
            temp.start(None)
            name = "drill-" + random_hex(4)
            try:
                temp.restore(name, "Drill-" + random_hex(8), " ".join(words), height)
                restored = temp.address()
                return restored == expected, restored
            finally:
                try:
                    temp.stop()
                finally:
                    temp._remove_wallet_files(name)

        def done(result) -> None:
            match, restored = result
            if match:
                util.show_info(
                    self, "Backup works",
                    "The 25 words restored the same address as this wallet. Your backup is "
                    "valid. The temporary test wallet was deleted.",
                )
            else:
                util.show_error(
                    self, "Seed does not match this wallet",
                    f"Restored address:\n{restored}\n\nCurrent wallet address:\n{expected}\n\n"
                    "Check the words and their order.",
                )

        def failed(exc: BaseException) -> None:
            util.show_error(
                self, "Recovery drill failed",
                str(exc) or "The seed could not be restored. Check the words and their order.",
            )

        util.run_async(work, done, failed)

    def _on_lock(self) -> None:
        try:
            clipboard = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
            clipboard.clear()
            clipboard.store()
        except Exception:  # noqa: BLE001
            pass
        try:
            self.service.close()
        except WalletError as exc:
            util.show_error(self, "Could not lock the wallet", str(exc))
            return
        self.app.lock_wallet()

    # -- teardown -----------------------------------------------------------

    def _on_destroy(self, _window) -> None:
        self._destroyed = True
        for attr in ("_timer", "_idle_timer"):
            timer = getattr(self, attr, None)
            if timer:
                try:
                    GLib.source_remove(timer)
                except Exception:  # noqa: BLE001
                    pass
                setattr(self, attr, None)
