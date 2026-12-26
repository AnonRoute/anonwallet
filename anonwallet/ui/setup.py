"""First-run wizard: node choice, wallet creation/restore, seed backup."""

from __future__ import annotations

import re
import shutil
import time

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import GLib, Gtk  # noqa: E402

from ..core import config, policy, tor
from ..core.binaries import download_and_install, find_installed, installed_version
from ..core.amount import validate_address
from ..core.daemon import NodeService, get_info
from ..core.net import tor_proxy
from ..core.nodes import (
    all_nodes, find_fastest, find_preset_by_id, match_preset, node_preset_id,
    node_preset_label, version as nodes_version,
)
from ..core.vault import Vault
from ..core.paths import NODE_DIR, WALLET_DIR
from ..core.wallet import WalletService
from . import util

LANGUAGES = [
    "English", "Spanish", "French", "German", "Italian", "Portuguese",
    "Dutch", "Russian", "Japanese", "Chinese (simplified)", "Esperanto",
]

NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
HOST_RE = re.compile(r"^[A-Za-z0-9._-]+$")


class SetupWindow(Gtk.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title="Set up AnonWallet")
        self.app = app
        self._closed = False
        self._updating_node_preset = False
        self._tor_ready_seen = False
        self.set_default_size(760, 680)
        self.set_position(Gtk.WindowPosition.CENTER)

        header = Gtk.HeaderBar(title="Set up AnonWallet")
        header.set_show_close_button(True)
        self.set_titlebar(header)

        self.stack = Gtk.Stack()
        self.stack.set_transition_type(Gtk.StackTransitionType.SLIDE_LEFT_RIGHT)
        self.stack.set_transition_duration(180)
        self.stack.add_named(self._page_welcome(), "welcome")
        self.stack.add_named(self._page_node(), "node")
        self.stack.add_named(self._page_wallet(), "wallet")
        self.stack.add_named(self._page_progress(), "progress")
        self.stack.add_named(self._page_seed(), "seed")

        self.back_button = Gtk.Button(label="Back")
        self.back_button.connect("clicked", self._on_back)
        self.next_button = Gtk.Button(label="Continue")
        self.next_button.get_style_context().add_class("suggested-action")
        self.next_button.connect("clicked", self._on_next)
        action_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        action_bar.set_border_width(14)
        action_bar.pack_start(self.back_button, False, False, 0)
        action_bar.pack_end(self.next_button, False, False, 0)

        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        outer.pack_start(self.stack, True, True, 0)
        outer.pack_start(Gtk.Separator(), False, False, 0)
        outer.pack_start(action_bar, False, False, 0)
        self.add(outer)

        self._page = 0
        self._busy = False
        self._closed = False
        self._service: WalletService | None = None
        self._node: NodeService | None = None
        self._seed_for_display = ""
        self._setup_password = ""
        self._pending_new_wallet = ""
        self._updating_node_preset = False
        self._tor_ready_seen = False
        self._last_progress = 0.0

        self.connect("destroy", self._on_destroy)
        self.connect("delete-event", self._on_delete)
        self.show_all()
        self.restore_box.hide()
        self.watch_box.hide()
        self._on_mode_toggled(self.remote_radio)
        self._sync_buttons()

    # -- pages --------------------------------------------------------------

    @staticmethod
    def _content() -> tuple[Gtk.ScrolledWindow, Gtk.Box]:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        for side in ("start", "end", "top", "bottom"):
            getattr(box, f"set_margin_{side}")(26)
        box.set_valign(Gtk.Align.START)
        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroll.add(box)
        return scroll, box

    def _page_welcome(self) -> Gtk.Widget:
        scroll, box = self._content()
        title = Gtk.Label(label="A private Monero wallet", xalign=0)
        title.get_style_context().add_class("welcome-title")
        box.pack_start(title, False, False, 0)
        box.pack_start(
            util.dim(
                "Self-custodial and fully under your control. Your keys are "
                "generated and stored on this computer."
            ),
            False, False, 0,
        )

        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        card.get_style_context().add_class("card")
        for text in (
            "•  The official Monero software is downloaded and verified with a "
            "signed checksum before it is used.",
            "•  The wallet talks to a Monero node of your choice; your keys never "
            "leave this machine.",
            "•  Only your 25-word recovery seed can restore your funds. Nobody, "
            "including this app, can recover it for you.",
        ):
            card.pack_start(util.label(text, wrap=True), False, False, 0)
        box.pack_start(card, False, False, 6)

        box.pack_start(
            util.dim(
                "You will need a wallet password. It encrypts the wallet file on "
                "disk. Choose one you can remember — it cannot be reset."
            ),
            False, False, 0,
        )
        return scroll

    def _page_node(self) -> Gtk.Widget:
        scroll, box = self._content()
        box.pack_start(util.heading("How should the wallet connect?"), False, False, 0)
        box.pack_start(
            util.dim(
                "A node relays the blockchain to your wallet. Your wallet still "
                "verifies and signs everything locally."
            ),
            False, False, 0,
        )

        self.remote_radio = Gtk.RadioButton.new_with_label(
            None, "Use a remote node (works immediately)"
        )
        self.local_radio = Gtk.RadioButton.new_with_label_from_widget(
            self.remote_radio, "Run my own node (maximum privacy)"
        )
        box.pack_start(self.remote_radio, False, False, 0)
        box.pack_start(self.local_radio, False, False, 0)

        self.remote_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        grid = Gtk.Grid(column_spacing=10, row_spacing=8)
        self.node_preset_combo = Gtk.ComboBoxText()
        self.host_entry = Gtk.Entry()
        self.host_entry.set_text(str(self.app.cfg.get(
            "remote_host", "cakexmrl7bonq7ovjka5kuwuyd3f7qnkz6z6s6dmsy3uckwra7bvggyd.onion"
        )))
        self.host_entry.set_width_chars(46)
        self.host_entry.get_style_context().add_class("mono")
        self.port_spin = Gtk.SpinButton.new_with_range(1, 65535, 1)
        self.port_spin.set_value(int(self.app.cfg.get("remote_port", 18081)))
        grid.attach(util.label("Recommended node"), 0, 0, 1, 1)
        grid.attach(self.node_preset_combo, 1, 0, 1, 1)
        grid.attach(util.label("Node address"), 0, 1, 1, 1)
        grid.attach(self.host_entry, 1, 1, 1, 1)
        grid.attach(util.label("Port"), 0, 2, 1, 1)
        grid.attach(self.port_spin, 1, 2, 1, 1)
        self.remote_box.pack_start(grid, False, False, 0)
        self.remote_box.pack_start(
            util.dim(
                "Node presets: curated onion + clearnet nodes from cebulka.in (May 2026) "
                "and clearnet nodes from monero.fail (refreshed over Tor when available). "
                "Onion nodes are reached through Tor and hide your IP address; clearnet "
                "nodes are routed through Tor too when Tor is available. You can always "
                "type your own node instead."
            ),
            False, False, 0,
        )
        self._populate_node_presets()
        self._nodes_version = nodes_version()
        self.node_preset_combo.connect("changed", self._on_node_preset_changed)
        self.host_entry.connect("changed", lambda *_: self._on_node_fields_edited())
        self.port_spin.connect("value-changed", lambda *_: self._on_node_fields_edited())
        GLib.timeout_add(1000, self._preset_tick)

        tor_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        tor_row.pack_start(util.label("Route through Tor (recommended)"), False, False, 0)
        self.tor_switch = Gtk.Switch()
        self.tor_switch.set_active(bool(self.app.cfg.get("use_tor", False)))
        tor_row.pack_end(self.tor_switch, False, False, 0)
        self.remote_box.pack_start(tor_row, False, False, 0)
        self.tor_status = util.dim("")
        self.remote_box.pack_start(self.tor_status, False, False, 0)
        self._update_tor_ui()
        GLib.timeout_add_seconds(1, self._tor_tick)

        test_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.test_button = Gtk.Button(label="Test connection")
        self.test_button.connect("clicked", self._on_test_connection)
        self.find_button = Gtk.Button(label="Auto-pick fastest")
        self.find_button.connect("clicked", self._on_auto_pick)
        self.test_label = util.dim("")
        test_row.pack_start(self.test_button, False, False, 0)
        test_row.pack_start(self.find_button, False, False, 0)
        test_row.pack_start(self.test_label, True, True, 0)
        self.remote_box.pack_start(test_row, False, False, 4)
        box.pack_start(self.remote_box, False, False, 0)

        self.local_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        free_gb = self._free_space_gb()
        self.local_box.pack_start(
            util.dim(
                "The node downloads and verifies the Monero blockchain locally. A "
                "pruned copy currently needs roughly 80–100 GB of disk space and "
                f"several hours to sync. Free space here: {free_gb:.0f} GB."
            ),
            False, False, 0,
        )
        prune_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        prune_row.pack_start(util.label("Use a pruned blockchain (recommended)"), False, False, 0)
        self.prune_switch = Gtk.Switch()
        self.prune_switch.set_active(bool(self.app.cfg.get("local_prune", True)))
        prune_row.pack_end(self.prune_switch, False, False, 0)
        self.local_box.pack_start(prune_row, False, False, 0)
        box.pack_start(self.local_box, False, False, 0)

        self.remote_radio.connect("toggled", self._on_mode_toggled)
        self._on_mode_toggled(self.remote_radio)
        return scroll

    def _page_wallet(self) -> Gtk.Widget:
        scroll, box = self._content()
        box.pack_start(util.heading("Create, restore or watch a wallet"), False, False, 0)

        grid = Gtk.Grid(column_spacing=10, row_spacing=10)
        self.action_combo = Gtk.ComboBoxText()
        self.action_combo.append("create", "Create a new wallet")
        self.action_combo.append("restore", "Restore from a 25-word seed")
        self.action_combo.append("watch", "Watch-only (address + view key)")
        self.action_combo.set_active_id("create")
        self.action_combo.connect("changed", self._on_action_changed)
        grid.attach(util.label("Action"), 0, 0, 1, 1)
        grid.attach(self.action_combo, 1, 0, 1, 1)

        self.name_entry = Gtk.Entry()
        self.name_entry.set_text("my-wallet")
        self.name_entry.set_width_chars(26)
        grid.attach(util.label("Wallet name"), 0, 1, 1, 1)
        grid.attach(self.name_entry, 1, 1, 1, 1)

        self.password_entry = self._password_entry()
        self.confirm_entry = self._password_entry()
        grid.attach(util.label("Password"), 0, 2, 1, 1)
        grid.attach(self.password_entry, 1, 2, 1, 1)
        grid.attach(util.label("Confirm password"), 0, 3, 1, 1)
        grid.attach(self.confirm_entry, 1, 3, 1, 1)
        box.pack_start(grid, False, False, 0)

        show_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self.show_password = Gtk.CheckButton(label="Show password")
        self.show_password.connect("toggled", self._on_show_password)
        show_row.pack_end(self.show_password, False, False, 0)
        box.pack_start(show_row, False, False, 0)
        box.pack_start(
            util.dim("At least 10 characters. This password encrypts the wallet file; "
                     "it cannot be recovered if forgotten."),
            False, False, 0,
        )

        self.restore_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.restore_box.pack_start(Gtk.Separator(), False, False, 4)
        self.restore_box.pack_start(util.label("Recovery seed (25 words)"), False, False, 0)
        seed_scroll = Gtk.ScrolledWindow()
        seed_scroll.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        seed_scroll.set_size_request(-1, 96)
        self.seed_view = Gtk.TextView()
        self.seed_view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        self.seed_view.get_style_context().add_class("mono")
        seed_scroll.add(self.seed_view)
        self.restore_box.pack_start(seed_scroll, False, False, 0)

        restore_grid = Gtk.Grid(column_spacing=10, row_spacing=8)
        self.language_combo = Gtk.ComboBoxText()
        for language in LANGUAGES:
            self.language_combo.append_text(language)
        self.language_combo.set_active(0)
        self.height_entry = Gtk.Entry()
        self.height_entry.set_text("0")
        self.height_entry.set_width_chars(14)
        restore_grid.attach(util.label("Seed language"), 0, 0, 1, 1)
        restore_grid.attach(self.language_combo, 1, 0, 1, 1)
        restore_grid.attach(util.label("Restore height"), 0, 1, 1, 1)
        restore_grid.attach(self.height_entry, 1, 1, 1, 1)
        self.restore_box.pack_start(restore_grid, False, False, 0)
        self.restore_box.pack_start(
            util.dim("Restore height 0 scans the whole chain and can take a long time. "
                     "If you know the block height when the wallet was created, enter it."),
            False, False, 0,
        )
        self.restore_box.hide()
        box.pack_start(self.restore_box, False, False, 0)

        self.watch_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.watch_box.pack_start(Gtk.Separator(), False, False, 4)
        self.watch_box.pack_start(util.label("Watch-only wallet"), False, False, 0)
        self.watch_box.pack_start(
            util.dim(
                "Monitor an existing Monero address without storing its spend key. "
                "You can build transactions here, but they must be signed on an "
                "offline wallet that holds the spend key."
            ),
            False, False, 0,
        )
        watch_grid = Gtk.Grid(column_spacing=10, row_spacing=8)
        self.watch_address_entry = Gtk.Entry()
        self.watch_address_entry.set_width_chars(42)
        self.watch_address_entry.get_style_context().add_class("mono")
        self.watch_address_entry.set_placeholder_text("4… Monero address")
        self.watch_viewkey_entry = Gtk.Entry()
        self.watch_viewkey_entry.set_width_chars(42)
        self.watch_viewkey_entry.get_style_context().add_class("mono")
        self.watch_viewkey_entry.set_placeholder_text("64 hexadecimal characters")
        self.watch_height_entry = Gtk.Entry()
        self.watch_height_entry.set_text("0")
        self.watch_height_entry.set_width_chars(14)
        watch_grid.attach(util.label("Wallet address"), 0, 0, 1, 1)
        watch_grid.attach(self.watch_address_entry, 1, 0, 1, 1)
        watch_grid.attach(util.label("View key"), 0, 1, 1, 1)
        watch_grid.attach(self.watch_viewkey_entry, 1, 1, 1, 1)
        watch_grid.attach(util.label("Restore height"), 0, 2, 1, 1)
        watch_grid.attach(self.watch_height_entry, 1, 2, 1, 1)
        self.watch_box.pack_start(watch_grid, False, False, 0)
        self.watch_box.pack_start(
            util.dim("Restore height 0 scans the whole chain. Enter the wallet's creation height if you know it."),
            False, False, 0,
        )
        self.watch_box.hide()
        box.pack_start(self.watch_box, False, False, 0)

        self.wallet_error = util.label("")
        self.wallet_error.get_style_context().add_class("error-text")
        self.wallet_error.set_line_wrap(True)
        box.pack_start(self.wallet_error, False, False, 0)
        return scroll

    def _page_progress(self) -> Gtk.Widget:
        scroll, box = self._content()
        box.pack_start(util.heading("Preparing your wallet"), False, False, 2)
        self.progress_status = util.label("Starting…", wrap=True)
        box.pack_start(self.progress_status, False, False, 0)
        self.progress_bar = Gtk.ProgressBar()
        self.progress_bar.get_style_context().add_class("tall")
        box.pack_start(self.progress_bar, False, False, 4)
        self.progress_detail = util.dim("")
        box.pack_start(self.progress_detail, False, False, 0)
        self.progress_error = util.label("")
        self.progress_error.get_style_context().add_class("error-text")
        self.progress_error.set_line_wrap(True)
        box.pack_start(self.progress_error, False, False, 8)
        return scroll

    def _page_seed(self) -> Gtk.Widget:
        scroll, box = self._content()
        box.pack_start(util.heading("Save your recovery seed"), False, False, 0)
        warning = util.label(
            "Anyone with these 25 words can spend your Monero. Write them on paper "
            "and keep them somewhere safe. Never photograph, email or type them "
            "into a website.",
            wrap=True,
        )
        warning.get_style_context().add_class("warning")
        box.pack_start(warning, False, False, 0)

        seed_scroll = Gtk.ScrolledWindow()
        seed_scroll.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        seed_scroll.set_size_request(-1, 130)
        self.seed_output = Gtk.TextView()
        self.seed_output.set_editable(False)
        self.seed_output.set_cursor_visible(False)
        self.seed_output.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        self.seed_output.get_style_context().add_class("mono")
        seed_scroll.add(self.seed_output)
        box.pack_start(seed_scroll, False, False, 0)

        self.copy_seed_button = Gtk.Button(label="Copy seed to clipboard")
        self.copy_seed_button.connect("clicked", self._on_copy_seed)
        box.pack_start(self.copy_seed_button, False, False, 0)
        self.seed_confirm = Gtk.CheckButton(
            label="I have written down my seed and stored it safely"
        )
        self.seed_confirm.connect("toggled", lambda *_: self._sync_buttons())
        box.pack_start(self.seed_confirm, False, False, 6)
        box.pack_start(
            util.dim("Before continuing you must re-enter 6 random words from your written seed. "
                     "If you close without verifying, this backup step will be required again "
                     "the next time you unlock the wallet."),
            False, False, 0,
        )
        return scroll

    # -- helpers ------------------------------------------------------------

    @staticmethod
    def _password_entry() -> Gtk.Entry:
        entry = Gtk.Entry()
        entry.set_visibility(False)
        entry.set_input_purpose(Gtk.InputPurpose.PASSWORD)
        entry.set_width_chars(26)
        return entry

    @staticmethod
    def _free_space_gb() -> float:
        try:
            return shutil.disk_usage(NODE_DIR if NODE_DIR.exists() else NODE_DIR.parent).free / (1024 ** 3)
        except OSError:
            return 0.0

    def _update_tor_ui(self) -> None:
        if getattr(self, "_closed", False):
            return
        ep = tor_proxy()
        if ep is not None:
            self.tor_switch.set_sensitive(True)
            self._tor_ready_seen = True
            self.tor_status.set_text(
                f"Tor is available on {ep[0]}:{ep[1]} (off by default). Turn on "
                "“Route through Tor” if you want the node to hide your IP address."
            )
        else:
            self.tor_switch.set_sensitive(False)
            self.tor_switch.set_active(False)
            self._tor_ready_seen = False
            if tor.find_tor() is not None:
                self.tor_status.set_text(
                    "Starting Tor… (AnonWallet includes Tor; this can take a few seconds)"
                )
            else:
                self.tor_status.set_text(
                    "Tor is not available. Install Tor (sudo apt install tor) to use a "
                    "remote node privately, or choose a local node."
                )

    def _on_node_preset_changed(self, _combo) -> None:
        if self._updating_node_preset:
            return
        preset = self.node_preset_combo.get_active_id()
        if not preset or preset == "custom":
            return
        node = find_preset_by_id(preset)
        if node is None:
            return
        self._updating_node_preset = True
        self.host_entry.set_text(str(node["host"]))
        self.port_spin.set_value(int(node["port"]))
        if node.get("onion") and self.tor_switch.get_sensitive():
            self.tor_switch.set_active(True)
        self._updating_node_preset = False
        self.test_label.set_text("")

    def _populate_node_presets(self) -> None:
        self._updating_node_preset = True
        self.node_preset_combo.remove_all()
        self.node_preset_combo.append("custom", "Custom node (type your own host and port)")
        for node in all_nodes():
            self.node_preset_combo.append(node_preset_id(node), node_preset_label(node))
        host = self.host_entry.get_text().strip()
        port = self.port_spin.get_value_as_int()
        self.node_preset_combo.set_active_id(match_preset(host, port) or "custom")
        self._updating_node_preset = False

    def _preset_tick(self):
        if getattr(self, "_closed", False):
            return False
        if nodes_version() != getattr(self, "_nodes_version", 0):
            self._nodes_version = nodes_version()
            self._populate_node_presets()
        return True

    def _on_node_fields_edited(self) -> None:
        if self._updating_node_preset:
            return
        self._sync_preset_combo()

    def _sync_preset_combo(self) -> None:
        host = self.host_entry.get_text().strip()
        port = self.port_spin.get_value_as_int()
        self._updating_node_preset = True
        self.node_preset_combo.set_active_id(match_preset(host, port) or "custom")
        self._updating_node_preset = False

    def _tor_tick(self):
        if getattr(self, "_closed", False):
            return False
        self._update_tor_ui()
        return True

    def _on_mode_toggled(self, _radio) -> None:
        remote = self.remote_radio.get_active()
        self.remote_box.set_visible(remote)
        self.local_box.set_visible(not remote)

    def _on_action_changed(self, _combo) -> None:
        action = self.action_combo.get_active_id()
        self.restore_box.set_visible(action == "restore")
        self.watch_box.set_visible(action == "watch")
        self._sync_buttons()

    def _on_show_password(self, check: Gtk.CheckButton) -> None:
        visible = check.get_active()
        self.password_entry.set_visibility(visible)
        self.confirm_entry.set_visibility(visible)

    def _on_test_connection(self, _button) -> None:
        try:
            host = self.host_entry.get_text().strip()
            port = self.port_spin.get_value_as_int()
            self._validate_remote(host, port)
        except ValueError as exc:
            self.test_label.set_text(str(exc))
            return
        self.test_button.set_sensitive(False)
        self.test_label.set_text("Connecting…")
        socks = tor_proxy() if self.tor_switch.get_active() else None
        util.run_async(
            lambda: get_info(host, port, socks=socks, timeout=12),
            self._test_success,
            lambda exc: self._test_result(f"Connection failed: {exc}"),
        )

    def _on_auto_pick(self, _button) -> None:
        if self._busy:
            return
        socks = tor_proxy()
        if socks is None and policy.tor_only():
            self.test_label.set_text("Tor-only mode needs Tor to probe nodes.")
            return
        nodes_list = all_nodes()
        onions = [n for n in nodes_list if n.get("onion")][:8]
        clearnet = [n for n in nodes_list if not n.get("onion")][:6]
        candidates = onions + clearnet
        self.find_button.set_sensitive(False)
        self.test_button.set_sensitive(False)
        self.test_label.set_text(f"Probing {len(candidates)} nodes through Tor…")
        util.run_async(
            lambda: find_fastest(candidates, socks=socks, limit=len(candidates), timeout=5.0),
            self._auto_pick_done,
            lambda exc: self._auto_pick_failed(exc),
        )

    def _auto_pick_done(self, result) -> None:
        if self._closed:
            return
        self.find_button.set_sensitive(True)
        self.test_button.set_sensitive(True)
        if not result:
            self.test_label.set_text("No reachable node found; keep your current settings.")
            return
        node = result["node"]
        self._updating_node_preset = True
        self.host_entry.set_text(str(node["host"]))
        self.port_spin.set_value(int(node["port"]))
        self._updating_node_preset = False
        self._sync_preset_combo()
        if node.get("onion") and self.tor_switch.get_sensitive():
            self.tor_switch.set_active(True)
        self.test_label.set_text(
            f"Fastest: {node['owner']} · {node['host']}:{node['port']} · "
            f"{result['latency'] * 1000:.0f} ms · block {result['height']:,} "
            f"({result['healthy']}/{result['tested']} reachable)"
        )

    def _auto_pick_failed(self, exc: BaseException) -> None:
        if self._closed:
            return
        self.find_button.set_sensitive(True)
        self.test_button.set_sensitive(True)
        self.test_label.set_text(f"Node probe failed: {exc}")

    def _test_success(self, info) -> None:
        self.test_button.set_sensitive(True)
        if not info:
            self._test_result("Could not reach that node.")
            return
        height = int(info.get("height", 0) or 0)
        target = int(info.get("target_height", 0) or 0)
        status = "synced" if target == 0 else f"syncing ({target - height} blocks behind)"
        self._test_result(f"Connected. Block height {height:,}, {status}.")

    def _test_result(self, text: str) -> None:
        if self._closed:
            return
        self.test_label.set_text(text)

    def _sync_buttons(self) -> None:
        page = self._page
        self.back_button.set_visible(page not in (0, 3, 4))
        self.back_button.set_sensitive(not self._busy)
        if page == 4:
            self.next_button.set_label("Finish")
            self.next_button.set_sensitive(
                self.seed_confirm.get_active() and not self._busy
            )
            self.next_button.set_visible(True)
        elif page == 3:
            self.next_button.set_visible(False)
        else:
            self.next_button.set_visible(True)
            self.next_button.set_sensitive(not self._busy)
            if page == 2 and self.action_combo is not None:
                action = self.action_combo.get_active_id()
                if action == "restore":
                    self.next_button.set_label("Restore wallet")
                elif action == "watch":
                    self.next_button.set_label("Create watch-only")
                else:
                    self.next_button.set_label("Create wallet")
            elif page == 0:
                self.next_button.set_label("Get started")
            else:
                self.next_button.set_label("Continue")

    def _go(self, page: int) -> None:
        names = ["welcome", "node", "wallet", "progress", "seed"]
        self._page = page
        self.stack.set_visible_child_name(names[page])
        self._sync_buttons()

    # -- navigation ---------------------------------------------------------

    def _on_back(self, _button) -> None:
        if self._busy or self._page in (0, 4):
            return
        self._go(self._page - 1)

    def _on_next(self, _button) -> None:
        if self._page == 0:
            self._go(1)
        elif self._page == 1:
            if self._validate_node():
                self._go(2)
        elif self._page == 2:
            self._start_setup()
        elif self._page == 4:
            if self._service is not None and self.seed_confirm.get_active():
                self._run_seed_quiz()

    def _validate_remote(self, host: str, port: int) -> None:
        if not host:
            raise ValueError("Enter a node address.")
        if not HOST_RE.fullmatch(host):
            raise ValueError("Node address contains invalid characters.")
        if host.endswith(".onion") and not self.tor_switch.get_active():
            raise ValueError("Onion addresses require Tor to be enabled.")
        if not 1 <= port <= 65535:
            raise ValueError("Port is out of range.")

    def _validate_node(self) -> bool:
        if self.remote_radio.get_active():
            try:
                self._validate_remote(
                    self.host_entry.get_text().strip(),
                    self.port_spin.get_value_as_int(),
                )
            except ValueError as exc:
                util.show_error(self, "Invalid node settings", str(exc))
                return False
            if policy.tor_only() and tor_proxy() is None:
                util.show_error(
                    self,
                    "Tor is not ready",
                    "Tor-only mode is on and Tor is not available yet. Wait a few "
                    "seconds for Tor to start, choose “Run my own node”, or install Tor.",
                )
                return False
        else:
            if self._free_space_gb() < 60:
                if not util.confirm(
                    self,
                    "Low disk space",
                    "A pruned Monero node needs roughly 80–100 GB. There may not "
                    "be enough free space. Continue anyway?",
                    accept_label="Continue",
                ):
                    return False
        return True

    def _collect_config(self) -> dict:
        cfg = dict(self.app.cfg)
        cfg["node_mode"] = "local" if self.local_radio.get_active() else "remote"
        cfg["remote_host"] = self.host_entry.get_text().strip()
        cfg["remote_port"] = self.port_spin.get_value_as_int()
        cfg["use_tor"] = bool(self.tor_switch.get_active()) and self.remote_radio.get_active()
        cfg["local_prune"] = bool(self.prune_switch.get_active())
        return cfg

    def _start_setup(self) -> None:
        self.wallet_error.set_text("")
        action = self.action_combo.get_active_id() or "create"
        name = self.name_entry.get_text().strip()
        password = self.password_entry.get_text()
        confirm = self.confirm_entry.get_text()

        if not NAME_RE.fullmatch(name):
            self._wallet_error("Wallet name must be 1–64 characters: letters, digits, "
                               "dot, dash or underscore.")
            return
        if (WALLET_DIR / name).exists() or (WALLET_DIR / (name + ".keys")).exists():
            self._handle_existing_wallet(name)
            return
        if len(password) < 10:
            self._wallet_error("Choose a password of at least 10 characters.")
            return
        if password != confirm:
            self._wallet_error("The passwords do not match.")
            return

        seed = ""
        height = 0
        language = "English"
        if action == "restore":
            buffer = self.seed_view.get_buffer()
            seed = buffer.get_text(buffer.get_start_iter(), buffer.get_end_iter(), True).strip()
            if len(seed.split()) != 25:
                self._wallet_error("Enter the full 25-word recovery seed.")
                return
            try:
                height = int(self.height_entry.get_text().strip() or "0")
            except ValueError:
                self._wallet_error("Restore height must be a whole number.")
                return
            if height < 0:
                self._wallet_error("Restore height cannot be negative.")
                return
            language = self.language_combo.get_active_text() or "English"

        watch_address = ""
        watch_viewkey = ""
        if action == "watch":
            try:
                watch_address = validate_address(self.watch_address_entry.get_text().strip())
            except ValueError as exc:
                self._wallet_error("Wallet address: " + str(exc))
                return
            watch_viewkey = self.watch_viewkey_entry.get_text().strip().lower()
            if len(watch_viewkey) != 64 or any(ch not in "0123456789abcdef" for ch in watch_viewkey):
                self._wallet_error("Enter the 64-character hexadecimal view key.")
                return
            try:
                height = int(self.watch_height_entry.get_text().strip() or "0")
            except ValueError:
                self._wallet_error("Restore height must be a whole number.")
                return
            if height < 0:
                self._wallet_error("Restore height cannot be negative.")
                return

        self._setup_password = password
        self._pending_new_wallet = name
        cfg = self._collect_config()
        self._busy = True
        self._go(3)
        self.progress_error.set_text("")
        self.progress_bar.set_fraction(0.0)
        self.progress_status.set_text("Checking for the Monero binaries…")
        self.progress_detail.set_text("")
        self._sync_buttons()

        def work():
            socks_wanted = bool(cfg["use_tor"])
            sock = tor_proxy() if socks_wanted else None
            if socks_wanted and sock is None:
                raise RuntimeError(
                    "Tor-only mode is enabled but Tor is not available. Wait for "
                    "Tor to start, or disable Tor-only mode in Security settings."
                )
            binaries = find_installed()
            if not binaries:
                self._status("Downloading the official Monero binaries…")
                binaries = download_and_install(self._progress, socks=sock)
            self._status("Starting the wallet backend…")
            if cfg["node_mode"] == "local":
                node = NodeService(binaries["monerod"])
                node.start(prune=bool(cfg["local_prune"]))
                self._node = node
                address, trusted, use_tor = node.address, True, False
            else:
                address, trusted = config.get_node_address(cfg), False
                use_tor = bool(cfg["use_tor"])
            restore_height = height
            if action == "create":
                try:
                    if self._node is not None:
                        info = self._node.info()
                    else:
                        info = get_info(
                            cfg["remote_host"].strip(), int(cfg["remote_port"]),
                            socks=sock if use_tor else None, timeout=6,
                        )
                    if info and info.get("height"):
                        restore_height = int(info["height"])
                except Exception:  # noqa: BLE001
                    restore_height = 0
            service = WalletService(binaries)
            service.start(address, trusted=trusted, use_tor=use_tor, deferred=True)
            self._service = service
            self._status({
                "create": "Creating the wallet…",
                "restore": "Restoring the wallet…",
                "watch": "Creating the watch-only wallet…",
            }.get(action, "Preparing the wallet…"))
            seed_out = ""
            if action == "create":
                service.create(name, password, restore_height=restore_height)
                # Verify the new wallet is usable before showing the seed.
                seed_out = service.seed()
                if len(seed_out.split()) != 25 or not service.address():
                    raise RuntimeError(
                        "The wallet was created but could not be verified. "
                        "Please try again."
                    )
            elif action == "restore":
                service.restore(name, password, seed, height, language)
            else:
                service.generate_watch_only(name, password, watch_address, watch_viewkey, height)
                if service.address() != watch_address:
                    raise RuntimeError(
                        "The watch-only wallet could not be verified against the supplied address."
                    )
            cfg.update(
                onboarded=True,
                wallet_name=name,
                binaries_version=installed_version(),
                wallet_restore_height=int(restore_height),
            )
            if action != "create":
                # Restore/watch-only flows do not show the seed backup screen:
                # the user already supplied the seed or has no seed to back up.
                verified = list(cfg.get("backup_verified_wallets") or [])
                if name not in verified:
                    verified.append(name)
                cfg["backup_verified_wallets"] = verified
            config.save(cfg)
            policy.set_tor_only(bool(cfg.get("tor_only", False)))
            policy.set_use_tor(bool(cfg.get("use_tor", False)))
            self.app.cfg = cfg
            self.app.binaries = binaries
            self.app.node = self._node
            GLib.idle_add(self._finished, service, seed_out, action == "create")

        util.run_async(work, None, self._failed)

    def _handle_existing_wallet(self, name: str) -> None:
        """Handle a name collision: open a complete wallet, clean up a partial one."""
        complete = (
            (WALLET_DIR / name).is_file() and (WALLET_DIR / (name + ".keys")).is_file()
        )
        if complete:
            if util.confirm(
                self,
                "Wallet already exists",
                f'A wallet named "{name}" already exists on this computer.\n\n'
                "Open it instead? You can unlock it with its password on the next screen.",
                accept_label="Open existing wallet",
            ):
                self.app.cfg["wallet_name"] = name
                try:
                    config.save(self.app.cfg)
                except OSError:
                    pass
                self.app.show_unlock()
                self.destroy()
            return
        if util.confirm(
            self,
            "Incomplete wallet files found",
            f'Files for a wallet named "{name}" exist, but the wallet looks incomplete '
            "(a matching .keys file is missing).\n\n"
            "This usually means an earlier creation attempt was interrupted. Remove the "
            "incomplete files and try again?",
            accept_label="Remove incomplete files",
            destructive=True,
        ):
            for path in (WALLET_DIR / name, WALLET_DIR / (name + ".keys")):
                try:
                    path.unlink()
                except FileNotFoundError:
                    pass
                except OSError as exc:
                    self._wallet_error(f"Could not remove {path.name}: {exc}")
                    return
            self._wallet_error("")

    def _wallet_error(self, text: str) -> None:
        self.wallet_error.set_text(text)

    def _status(self, text: str) -> None:
        GLib.idle_add(self._set_status, text)

    def _set_status(self, text: str) -> None:
        if not self._closed:
            self.progress_status.set_text(text)

    def _progress(self, stage: str, done: int, total: int | None) -> None:
        now = time.monotonic()
        if stage == "download" and now - self._last_progress < 0.15:
            return
        self._last_progress = now
        GLib.idle_add(self._update_progress, stage, done, total)

    def _update_progress(self, stage: str, done: int, total: int | None) -> None:
        if self._closed:
            return
        if stage == "download":
            self.progress_status.set_text("Downloading the official Monero binaries…")
            if total:
                self.progress_bar.set_fraction(min(1.0, done / total))
                self.progress_detail.set_text(
                    f"{done / 1e6:.0f} of {total / 1e6:.0f} MB"
                )
            else:
                self.progress_bar.pulse()
                self.progress_detail.set_text(f"{done / 1e6:.0f} MB")
        elif stage == "verify":
            self.progress_status.set_text("Verifying the OpenPGP signature and SHA-256…")
            self.progress_bar.pulse()
        elif stage == "extract":
            self.progress_status.set_text("Extracting the verified binaries…")
            self.progress_bar.pulse()
        elif stage == "done":
            self.progress_bar.set_fraction(1.0)

    def _finished(self, service: WalletService, seed: str, created: bool) -> None:
        self._busy = False
        self._pending_new_wallet = ""
        self.password_entry.set_text("")
        self.confirm_entry.set_text("")
        self._service = service
        self.app.service = service
        try:
            self.app.vault = Vault.open(self._setup_password)
        except Exception:  # noqa: BLE001 - vault is optional encrypted storage
            self.app.vault = None
        self._setup_password = ""
        if created:
            self._seed_for_display = seed
            buffer = self.seed_output.get_buffer()
            buffer.set_text(seed)
            self._go(4)
        else:
            self.app.finish_setup(service)

    def _failed(self, exc: BaseException) -> None:
        self._busy = False
        if self._closed:
            return
        pending = self._pending_new_wallet
        self._pending_new_wallet = ""
        self._setup_password = ""
        if self._service is not None:
            try:
                self._service.stop()
            except Exception:  # noqa: BLE001
                pass
            self._service = None
        self.app.service = None
        if pending:
            # Roll back files created by the failed attempt so the user can
            # retry the same wallet name instead of hitting "already exists".
            if self._node is not None:
                try:
                    self._node.stop()
                except Exception:  # noqa: BLE001
                    pass
            for path in (WALLET_DIR / pending, WALLET_DIR / (pending + ".keys")):
                try:
                    path.unlink()
                except FileNotFoundError:
                    pass
                except OSError:
                    pass
        if self._node is not None:
            try:
                self._node.stop()
            except Exception:  # noqa: BLE001
                pass
            self._node = None
        self.app.node = None
        self.progress_error.set_text(str(exc) or "Setup failed.")
        self.progress_status.set_text("Setup could not be completed.")
        self._sync_buttons()
        self.back_button.set_visible(True)
        self.back_button.set_sensitive(True)

    def _on_copy_seed(self, _button) -> None:
        if self._seed_for_display:
            util.copy_text(self, self._seed_for_display, clear_after=90)

    # -- close --------------------------------------------------------------

    def _on_delete(self, *_args) -> bool:
        if self._busy:
            util.show_info(
                self,
                "Setup is still running",
                "Wait for the current step to finish before closing this window.",
            )
            return True
        if self._page == 4:
            return not util.confirm(
                self,
                "Close without verifying your backup?",
                "The wallet stays on this computer, but you will be asked to back up "
                "and verify its seed again the next time you unlock it.",
                accept_label="Close anyway",
                destructive=True,
            )
        return False

    def _run_seed_quiz(self) -> None:
        if self._service is None or self._busy:
            return
        seed = self._seed_for_display
        if len(seed.split()) != 25:
            return
        # Blank the seed behind the dialog so moving the dialog cannot reveal it.
        self.seed_output.get_buffer().set_text("")
        self.copy_seed_button.set_sensitive(False)
        if not util.run_seed_quiz(self, seed, 6):
            self.seed_output.get_buffer().set_text(seed)
            self.copy_seed_button.set_sensitive(True)
            return
        self._seed_for_display = ""
        verified = list(self.app.cfg.get("backup_verified_wallets") or [])
        name = self._service.wallet_name or ""
        if name and name not in verified:
            verified.append(name)
            self.app.cfg["backup_verified_wallets"] = verified
            try:
                config.save(self.app.cfg)
            except OSError:
                pass
        self.app.finish_setup(self._service)

    def _on_destroy(self, _window) -> None:
        self._closed = True
