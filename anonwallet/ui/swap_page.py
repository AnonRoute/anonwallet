"""Swap tab: AnonRoute quotes, order creation and order tracking."""

from __future__ import annotations

import time
from decimal import Decimal, InvalidOperation

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import GLib, Gtk  # noqa: E402

from ..core import amount as amount_mod
from ..core import config, swap
from . import util

DEFAULT_COINS = [
    {"ticker": "xmr", "network": "Mainnet", "name": "Monero", "minimum": None, "maximum": None, "memo": False},
    {"ticker": "btc", "network": "Mainnet", "name": "Bitcoin", "minimum": None, "maximum": None, "memo": False},
    {"ticker": "eth", "network": "Mainnet", "name": "Ethereum", "minimum": None, "maximum": None, "memo": False},
]

STATUS_HINTS = {
    "WAITING": "Send exactly the amount above to the deposit address (the network fee is added on top). This screen updates automatically.",
    "CONFIRMING": "Deposit detected; waiting for network confirmations.",
    "EXCHANGING": "The provider is exchanging your funds.",
    "SENDING": "The payout is being sent to your destination address.",
    "FINISHED": "Swap complete. The payout was sent to your destination address.",
    "FAILED": "The swap failed. Contact AnonRoute support and have the order ID ready.",
    "REFUNDED": "The deposit was refunded to your refund address.",
    "EXPIRED": "The order expired before a deposit arrived.",
    "HALTED": "The order is on hold. Contact AnonRoute support with the order ID.",
    "PARTIAL": "A partial deposit was received. Contact AnonRoute support with the order ID.",
}


def fmt_amount(value) -> str:
    """Plain decimal amount without grouping or exponent, e.g. 0.00080075."""
    try:
        number = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return "—"
    if not number.is_finite():
        return "—"
    text = format(number.normalize(), "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text or "0"


class SwapPage(Gtk.ScrolledWindow):
    def __init__(self, main):
        super().__init__()
        self.main = main
        self.app = main.app
        self.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)

        self._coins: list[dict] = list(DEFAULT_COINS)
        self._coins_busy = False
        self._quotes_busy = False
        self._order_busy = False
        self._order_poll_busy = False
        self._last_poll = 0.0
        self._order: dict | None = None
        self._last_info: dict | None = None
        self._last_routes: list[dict] = []

        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        for side in ("start", "end", "top", "bottom"):
            getattr(page, f"set_margin_{side}")(22)
        self.add(page)

        top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        top.pack_start(util.heading("Swap"), False, False, 0)
        track_button = Gtk.Button(label="Track order ID…")
        track_button.connect("clicked", lambda *_: self._track_order_dialog())
        top.pack_end(track_button, False, False, 0)
        history_button = Gtk.Button(label="Order history…")
        history_button.connect("clicked", lambda *_: self._show_history_dialog())
        top.pack_end(history_button, False, False, 0)
        page.pack_start(top, False, False, 0)
        self.summary = util.dim("Private swaps powered by AnonRoute")
        page.pack_start(self.summary, False, False, 0)

        self.tor_warning = util.label("")
        self.tor_warning.set_line_wrap(True)
        self.tor_warning.get_style_context().add_class("warning")
        self.tor_warning.set_visible(False)
        page.pack_start(self.tor_warning, False, False, 0)

        # Active / last order panel
        self.order_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        page.pack_start(self.order_box, False, False, 2)

        # Quote form
        form = Gtk.Grid(column_spacing=10, row_spacing=8)
        self.from_combo = Gtk.ComboBoxText()
        self.amount_entry = Gtk.Entry()
        self.amount_entry.set_placeholder_text("Amount to send")
        self.amount_entry.set_width_chars(20)
        self.max_button = Gtk.Button(label="Max")
        self.max_button.set_tooltip_text("Use your full unlocked XMR balance")
        self.max_button.connect("clicked", lambda *_: self._on_max())
        amount_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        amount_row.pack_start(self.amount_entry, False, False, 0)
        amount_row.pack_start(self.max_button, False, False, 0)
        self.amount_hint = util.dim("")
        self.to_combo = Gtk.ComboBoxText()
        self.privacy_check = Gtk.CheckButton(
            label="Privacy-focused providers only (KYC A)"
        )
        self.privacy_check.set_active(True)

        form.attach(util.label("From"), 0, 0, 1, 1)
        form.attach(self.from_combo, 1, 0, 1, 1)
        form.attach(util.label("Amount"), 0, 1, 1, 1)
        form.attach(amount_row, 1, 1, 1, 1)
        form.attach(self.amount_hint, 1, 2, 1, 1)
        form.attach(util.label("To"), 0, 3, 1, 1)
        form.attach(self.to_combo, 1, 3, 1, 1)
        form.attach(self.privacy_check, 1, 4, 1, 1)
        page.pack_start(form, False, False, 2)

        self.quote_button = Gtk.Button(label="Get quotes")
        self.quote_button.get_style_context().add_class("suggested-action")
        self.quote_button.set_halign(Gtk.Align.START)
        self.quote_button.connect("clicked", self._on_get_quotes)
        page.pack_start(self.quote_button, False, False, 2)

        self.status = util.label("")
        self.status.set_line_wrap(True)
        page.pack_start(self.status, False, False, 0)

        self.results_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        page.pack_start(self.results_box, False, False, 2)

        self.results_hint = util.dim(
            "Quotes come from independent third-party swap providers routed by "
            "AnonRoute. Check the KYC and logging policy shown on each route. "
            "The amount displayed under “You receive” is what arrives at your address."
        )
        page.pack_start(self.results_hint, False, False, 4)

        # Populate defaults before connecting signals, then wire them up.
        self._populate_combos(DEFAULT_COINS, "xmr:Mainnet", "btc:Mainnet")
        self.from_combo.connect("changed", lambda *_: self._update_from_state())
        self.to_combo.connect("changed", lambda *_: self._update_from_state())
        self._update_from_state()
        self._load_coins()

        saved = self.app.cfg.get("swap_order")
        if isinstance(saved, dict) and saved.get("id"):
            self._order = {"id": str(saved["id"]), "status": ""}
            self._render_order()
            GLib.timeout_add(300, self._initial_order_poll)

    # -- coins --------------------------------------------------------------

    @staticmethod
    def _coin_id(coin: dict) -> str:
        return f"{coin.get('ticker')}:{coin.get('network')}"

    @staticmethod
    def _coin_label(coin: dict) -> str:
        ticker = str(coin.get("ticker", "")).upper()
        name = str(coin.get("name") or ticker)
        return f"{name} ({ticker}) · {coin.get('network', 'Mainnet')}"

    def _populate_combos(self, coins: list[dict], from_id: str, to_id: str) -> None:
        ids = [self._coin_id(coin) for coin in coins]
        if from_id not in ids:
            from_id = ids[0]
        if to_id not in ids:
            to_id = ids[-1] if ids[-1] != from_id else ids[0]
        for combo in (self.from_combo, self.to_combo):
            combo.remove_all()
            for coin in coins:
                combo.append(self._coin_id(coin), self._coin_label(coin))
        self.from_combo.set_active_id(from_id)
        self.to_combo.set_active_id(to_id)

    def _selected(self, combo: Gtk.ComboBoxText) -> tuple[str | None, str | None]:
        active = combo.get_active_id()
        if not active or ":" not in active:
            return None, None
        ticker, network = active.split(":", 1)
        return ticker, network

    def _find_coin(self, ticker: str, network: str) -> dict:
        for coin in self._coins:
            if coin.get("ticker") == ticker and coin.get("network") == network:
                return coin
        return {"ticker": ticker, "network": network, "name": ticker.upper(), "minimum": None, "maximum": None, "memo": False}

    def _load_coins(self) -> None:
        if self._coins_busy:
            return
        self._coins_busy = True
        if self._last_info is None:
            self.summary.set_text("Loading swap currencies…")
        util.run_async(swap.get_coins, self._coins_loaded, self._coins_failed)

    def _coins_loaded(self, result) -> None:
        coins, info = result
        self._coins_busy = False
        if getattr(self.main, "_destroyed", False):
            return
        self._coins = coins
        from_id = self.from_combo.get_active_id() or "xmr:Mainnet"
        to_id = self.to_combo.get_active_id() or "btc:Mainnet"
        self._populate_combos(coins, from_id, to_id)
        self._set_info(info)
        self._update_from_state()

    def _coins_failed(self, exc: BaseException) -> None:
        self._coins_busy = False
        if getattr(self.main, "_destroyed", False):
            return
        self._set_status(f"Could not load swap currencies: {exc}", "warning")

    def _set_info(self, info: dict | None) -> None:
        if info:
            self._last_info = info
        info = self._last_info
        self.summary.set_text("Private swaps · " + swap.describe_endpoint(info))
        if not info or not info.get("via_tor"):
            self.tor_warning.set_text(
                "Tor is currently disabled, but AnonRoute does not store any IPs or "
                "personal information."
            )
            self.tor_warning.set_visible(True)
        else:
            self.tor_warning.set_visible(False)

    # -- form state ---------------------------------------------------------

    def _set_status(self, text: str, kind: str | None = None) -> None:
        context = self.status.get_style_context()
        for name in ("warning", "success", "dim"):
            context.remove_class(name)
        if kind:
            context.add_class(kind)
        self.status.set_text(text)

    def _update_from_state(self) -> None:
        ticker, network = self._selected(self.from_combo)
        if not ticker:
            return
        coin = self._find_coin(ticker, network or "")
        parts: list[str] = []
        if ticker == "xmr" and network == "Mainnet":
            unlocked = int(getattr(self.main, "_balance_unlocked", 0) or 0)
            parts.append(f"Available in wallet: {amount_mod.format_atomic(unlocked)} XMR")
            self.max_button.set_sensitive(unlocked > 0)
        else:
            name = coin.get("name") or ticker.upper()
            parts.append(f"Send {ticker.upper()} from your own {name} wallet")
            self.max_button.set_sensitive(False)
        minimum = coin.get("minimum")
        if isinstance(minimum, (int, float)) and minimum > 0:
            parts.append(f"provider minimum ≈ {fmt_amount(minimum)} {ticker.upper()}")
        self.amount_hint.set_text("  ·  ".join(parts))

    def _on_max(self) -> None:
        unlocked = int(getattr(self.main, "_balance_unlocked", 0) or 0)
        if unlocked > 0:
            self.amount_entry.set_text(amount_mod.format_atomic(unlocked))

    def set_balance(self, unlocked_atomic: int) -> None:
        self._update_from_state()

    # -- quotes -------------------------------------------------------------

    def _on_get_quotes(self, _button) -> None:
        from_t, from_n = self._selected(self.from_combo)
        to_t, to_n = self._selected(self.to_combo)
        if not all((from_t, from_n, to_t, to_n)):
            return
        if from_t == to_t and from_n == to_n:
            self._set_status("Choose two different assets to swap.", "warning")
            return
        text = self.amount_entry.get_text().strip()
        if not text:
            self._set_status("Enter an amount to swap.", "warning")
            return
        if from_t == "xmr" and from_n == "Mainnet":
            try:
                needed = amount_mod.to_atomic(text)
            except ValueError as exc:
                self._set_status(str(exc), "warning")
                return
            unlocked = int(getattr(self.main, "_balance_unlocked", 0) or 0)
            if needed > unlocked:
                self._set_status(
                    f"Amount exceeds your unlocked balance ({amount_mod.format_atomic(unlocked)} XMR).",
                    "warning",
                )
                return
        if self._quotes_busy:
            return
        self._quotes_busy = True
        self.quote_button.set_sensitive(False)
        self.quote_button.set_label("Getting quotes…")
        self._set_status("Requesting quotes from AnonRoute…")
        privacy = bool(self.privacy_check.get_active())
        util.run_async(
            lambda: swap.get_quote(from_t, from_n, to_t, to_n, text, privacy),
            self._quotes_loaded,
            self._quotes_failed,
        )

    def _quotes_done(self) -> None:
        self._quotes_busy = False
        self.quote_button.set_sensitive(True)
        self.quote_button.set_label("Get quotes")

    def _quotes_loaded(self, result) -> None:
        data, info = result
        if getattr(self.main, "_destroyed", False):
            return
        self._quotes_done()
        self._set_info(info)
        routes = data.get("routes") or []
        self._last_routes = routes
        self._render_routes(routes)
        if routes:
            self._set_status(
                f"{len(routes)} route(s) available. Quotes expire after about 5 minutes.",
                "success",
            )
        else:
            self._set_status(
                "No routes available for this pair and amount. Try another amount or "
                "turn off the privacy-only filter.",
                "warning",
            )

    def _quotes_failed(self, exc: BaseException) -> None:
        if getattr(self.main, "_destroyed", False):
            return
        self._quotes_done()
        self._set_status(str(exc) or "Could not get quotes.", "warning")

    def _render_routes(self, routes: list[dict]) -> None:
        util.clear_children(self.results_box)
        max_routes = 10
        for route in routes[:max_routes]:
            self.results_box.pack_start(self._route_card(route), False, False, 0)
        if len(routes) > max_routes:
            more = util.dim(
                f"Showing the top {max_routes} of {len(routes)} routes. Narrow the "
                "amount or filter to see better matches."
            )
            self.results_box.pack_start(more, False, False, 0)
        self.results_box.show_all()

    def _route_card(self, route: dict) -> Gtk.Widget:
        from_t = str(route.get("fromTicker") or "").upper()
        to_t = str(route.get("toTicker") or "").upper()
        from_n = str(route.get("fromNetwork") or "")
        to_n = str(route.get("toNetwork") or "")
        amount_from = route.get("amountFrom") or 0
        amount_to = route.get("amountTo") or 0
        try:
            rate = float(amount_to) / float(amount_from) if float(amount_from) else 0.0
        except (TypeError, ValueError, ZeroDivisionError):
            rate = 0.0

        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        card.get_style_context().add_class("card")

        head = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        name = util.label(str(route.get("provider") or "Provider"))
        name.get_style_context().add_class("title-large")
        head.pack_start(name, False, False, 0)
        badges = ["Best"] if route.get("recommended") else []
        badges.append(f"KYC {route.get('kyc')}" if route.get("kyc") else "KYC unrated")
        if route.get("logPolicy"):
            badges.append(f"Logs {route.get('logPolicy')}")
        if route.get("fixed"):
            badges.append("Fixed rate")
        head.pack_end(util.dim(" · ".join(badges)), False, False, 0)
        card.pack_start(head, False, False, 0)

        receive = util.label(f"You receive: {fmt_amount(amount_to)} {to_t}")
        receive.get_style_context().add_class("title-large")
        card.pack_start(receive, False, False, 0)

        eta = route.get("etaMinutes")
        eta_text = f"~{eta} min" if eta else "—"
        min_amount, max_amount = route.get("minAmount"), route.get("maxAmount")
        if min_amount or max_amount:
            limits = (
                f"{fmt_amount(min_amount) if min_amount else '—'} – "
                f"{fmt_amount(max_amount) if max_amount else '—'} {from_t}"
            )
        else:
            limits = "Provider limits"
        spread = route.get("feePercent")
        spread_text = f"{fmt_amount(spread)}%" if spread is not None else "—"
        spot_text = "—"
        try:
            md = getattr(self.main.market_page, "_data", None) or {}
            xmr_usd = float(md.get("xmr_usd") or 0.0)
            btc_usd = float(md.get("btc_usd") or 0.0)
            if xmr_usd > 0 and btc_usd > 0 and from_n == "Mainnet" and to_n == "Mainnet":
                if from_t == "XMR" and to_t == "BTC":
                    pct = (rate - (xmr_usd / btc_usd)) / (xmr_usd / btc_usd) * 100.0
                    spot_text = f"{pct:+.2f}% vs spot"
                elif from_t == "BTC" and to_t == "XMR":
                    pct = (rate - (btc_usd / xmr_usd)) / (btc_usd / xmr_usd) * 100.0
                    spot_text = f"{pct:+.2f}% vs spot"
        except Exception:  # noqa: BLE001
            spot_text = "—"
        meta = Gtk.Grid(column_spacing=22, row_spacing=2)
        for col, (label_text, value_text) in enumerate((
            ("Rate", f"1 {from_t} ≈ {fmt_amount(rate)} {to_t}"),
            ("ETA", eta_text),
            ("Limits", limits),
            ("Spread", spread_text),
            ("vs spot", spot_text),
        )):
            meta.attach(util.dim(label_text), col, 0, 1, 1)
            meta.attach(util.label(value_text), col, 1, 1, 1)
        card.pack_start(meta, False, False, 0)

        select = Gtk.Button(label="Select route")
        select.get_style_context().add_class("suggested-action")
        select.set_halign(Gtk.Align.START)
        select.connect("clicked", lambda _b, r=route: self._open_order_dialog(r))
        card.pack_start(select, False, False, 2)
        return card

    # -- order creation -----------------------------------------------------

    def _open_order_dialog(self, route: dict) -> None:
        if self._order_busy:
            return
        from_t = str(route.get("fromTicker") or "")
        from_n = str(route.get("fromNetwork") or "")
        to_t = str(route.get("toTicker") or "")
        to_n = str(route.get("toNetwork") or "")
        to_coin = self._find_coin(to_t, to_n)
        from_coin = self._find_coin(from_t, from_n)
        amount_from = fmt_amount(route.get("amountFrom"))
        amount_to = fmt_amount(route.get("amountTo"))

        dialog = Gtk.Dialog(title="Create swap order", transient_for=self.main, modal=True)
        dialog.set_default_size(580, -1)
        content = dialog.get_content_area()
        content.set_border_width(16)
        content.set_spacing(10)
        content.pack_start(
            util.heading(f"Swap {amount_from} {from_t.upper()} → {amount_to} {to_t.upper()}"),
            False, False, 0,
        )
        spread = route.get("feePercent")
        info_text = (
            f"{route.get('provider')}  ·  KYC {route.get('kyc') or 'unrated'}  ·  "
            f"Logs {route.get('logPolicy') or '?'}  ·  ETA ~{route.get('etaMinutes') or '?'} min  ·  "
            f"Spread {fmt_amount(spread) + '%' if spread is not None else '—'}"
        )
        content.pack_start(util.dim(info_text), False, False, 0)

        grid = Gtk.Grid(column_spacing=10, row_spacing=8)
        dest_entry = Gtk.Entry()
        dest_entry.set_hexpand(True)
        dest_entry.set_width_chars(42)
        dest_entry.get_style_context().add_class("mono")
        wallet_address = str(getattr(self.main, "_address", "") or "")
        if to_t == "xmr" and to_n == "Mainnet":
            dest_label = "Your Monero receiving address"
            dest_entry.set_placeholder_text("4… or 8… Monero address")
            if wallet_address:
                dest_entry.set_text(wallet_address)
        else:
            dest_label = f"Your {to_t.upper()} receiving address"
            dest_entry.set_placeholder_text(f"{to_coin.get('name', to_t.upper())} ({to_n}) address")

        refund_entry = Gtk.Entry()
        refund_entry.set_hexpand(True)
        refund_entry.set_width_chars(42)
        refund_entry.get_style_context().add_class("mono")
        if from_t == "xmr" and from_n == "Mainnet":
            refund_label = "XMR refund address (optional, recommended)"
            refund_entry.set_placeholder_text("4… or 8… Monero address")
            if wallet_address:
                refund_entry.set_text(wallet_address)
        else:
            refund_label = f"{from_t.upper()} refund address (optional, recommended)"
            refund_entry.set_placeholder_text(f"Your {from_t.upper()} address for refunds")

        memo_entry = None
        row = 0
        grid.attach(util.label(dest_label), 0, row, 1, 1)
        grid.attach(dest_entry, 1, row, 1, 1)
        row += 1
        grid.attach(util.label(refund_label), 0, row, 1, 1)
        grid.attach(refund_entry, 1, row, 1, 1)
        row += 1
        if to_coin.get("memo") or from_coin.get("memo"):
            memo_entry = Gtk.Entry()
            memo_entry.set_hexpand(True)
            grid.attach(util.label("Destination memo / tag"), 0, row, 1, 1)
            grid.attach(memo_entry, 1, row, 1, 1)
        content.pack_start(grid, False, False, 0)

        content.pack_start(
            util.dim(
                "After creating the order you will receive a deposit address. Send "
                "exactly the quoted amount; quotes expire after about 5 minutes. "
                "Trades are executed by independent third-party providers — review "
                "their KYC and logging policies above. AnonRoute is non-custodial."
            ),
            False, False, 0,
        )
        if not (self._last_info and self._last_info.get("via_tor")):
            note = util.label(
                "Tor is not available: creating this order sends your IP address "
                "directly to anonroute.to.", wrap=True,
            )
            note.get_style_context().add_class("warning")
            content.pack_start(note, False, False, 0)

        dialog.add_button("Cancel", Gtk.ResponseType.CANCEL)
        create_button = dialog.add_button("Create order", Gtk.ResponseType.OK)
        create_button.get_style_context().add_class("suggested-action")
        dialog.show_all()

        result: tuple[str, str, str] | None = None
        while True:
            response = dialog.run()
            if response != Gtk.ResponseType.OK:
                break
            address = dest_entry.get_text().strip()
            refund = refund_entry.get_text().strip()
            memo = memo_entry.get_text().strip() if memo_entry is not None else ""
            error: str | None = None
            try:
                if to_t == "xmr" and to_n == "Mainnet":
                    address = amount_mod.validate_address(address)
                elif len(address) < 10 or any(ch.isspace() for ch in address):
                    error = f"Enter your {to_t.upper()} receiving address."
                if error is None and refund:
                    if from_t == "xmr" and from_n == "Mainnet":
                        try:
                            refund = amount_mod.validate_address(refund)
                        except ValueError as exc:
                            error = "Refund address: " + str(exc)
                    elif len(refund) < 10 or any(ch.isspace() for ch in refund):
                        error = f"The {from_t.upper()} refund address does not look valid."
                if error is None and memo_entry is not None and not memo:
                    error = "Enter the destination memo / tag for this network."
                if error is None and from_t == "xmr" and from_n == "Mainnet":
                    try:
                        needed = amount_mod.to_atomic(str(route.get("amountFrom")))
                    except ValueError:
                        needed = 0
                    unlocked = int(getattr(self.main, "_balance_unlocked", 0) or 0)
                    if needed > unlocked:
                        error = (
                            f"Your unlocked balance is {amount_mod.format_atomic(unlocked)} XMR, "
                            f"less than the {amount_from} XMR this swap needs."
                        )
            except ValueError as exc:
                error = str(exc)
            if error:
                util.show_error(dialog, "Check the order details", error)
                continue
            result = (address, refund, memo)
            break
        dialog.destroy()
        if result is not None:
            self._create_order(route, *result)

    def _create_order(self, route: dict, address: str, refund: str, memo: str) -> None:
        token = str(route.get("quoteToken") or "")
        if not token:
            self._set_status("This quote has no token; request new quotes.", "warning")
            return
        if self._order_busy:
            return
        self._order_busy = True
        self._set_status("Creating swap order…")
        util.run_async(
            lambda: swap.create_order(token, address, refund or None, memo or None),
            self._order_created,
            self._order_create_failed,
        )

    def _order_created(self, result) -> None:
        data, info = result
        self._order_busy = False
        if getattr(self.main, "_destroyed", False):
            return
        self._set_info(info)
        order_id = str(data.get("id"))
        self._order = {"id": order_id, "status": str(data.get("status") or "WAITING")}
        self._save_order(order_id)
        self._remember_order(self._order)
        self._set_status("Order created. Fetching the deposit address…")
        self._render_order()
        self._poll_order(manual=False)

    def _order_create_failed(self, exc: BaseException) -> None:
        self._order_busy = False
        if getattr(self.main, "_destroyed", False):
            return
        self._set_status(f"Could not create the order: {exc}", "warning")

    def _save_order(self, order_id: str | None) -> None:
        self.app.cfg["swap_order"] = {"id": order_id} if order_id else None
        try:
            config.save(self.app.cfg)
        except OSError:
            pass

    # -- order panel --------------------------------------------------------

    def _initial_order_poll(self):
        self._poll_order()
        return False

    def _render_order(self) -> None:
        util.clear_children(self.order_box)
        order = self._order
        if not order or not order.get("id"):
            self.order_box.hide()
            return

        status = str(order.get("status") or "")
        from_t = str(order.get("fromTicker") or "").upper()
        to_t = str(order.get("toTicker") or "").upper()
        deposit = str(order.get("depositAddress") or "")
        deposit_amount = order.get("depositAmount") or order.get("fromAmount")

        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        card.get_style_context().add_class("card")

        head = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        head.pack_start(util.heading("Swap order"), False, False, 0)
        status_label = util.label(swap.status_label(status) if status else "Loading order…")
        status_label.get_style_context().add_class("title-large")
        if status == "FINISHED":
            status_label.get_style_context().add_class("success")
        elif status in ("FAILED", "EXPIRED", "REFUNDED", "HALTED", "PARTIAL"):
            status_label.get_style_context().add_class("warning")
        head.pack_end(status_label, False, False, 0)
        card.pack_start(head, False, False, 0)

        grid = Gtk.Grid(column_spacing=12, row_spacing=6)
        row = 0

        def add_row(name: str, value: str, copy_value: str | None = None, mono: bool = False) -> None:
            nonlocal row
            name_label = util.label(name)
            name_label.set_valign(Gtk.Align.START)
            value_label = util.label(value, wrap=True, selectable=True)
            if mono:
                value_label.get_style_context().add_class("mono")
            if copy_value:
                box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
                box.pack_start(value_label, False, False, 0)
                copy_button = Gtk.Button(label="Copy")
                copy_button.set_valign(Gtk.Align.START)
                copy_button.connect(
                    "clicked", lambda _b, text=copy_value: util.copy_text(self, text)
                )
                box.pack_start(copy_button, False, False, 0)
                grid.attach(name_label, 0, row, 1, 1)
                grid.attach(box, 1, row, 1, 1)
            else:
                grid.attach(name_label, 0, row, 1, 1)
                grid.attach(value_label, 1, row, 1, 1)
            row += 1

        if deposit_amount is not None and from_t:
            add_row(
                "Send",
                f"{fmt_amount(deposit_amount)} {from_t}"
                + (f" ({order.get('fromNetwork')})" if order.get("fromNetwork") else ""),
                copy_value=fmt_amount(deposit_amount),
            )
        if deposit:
            add_row("Deposit address", deposit, copy_value=deposit, mono=True)
        if order.get("depositMemo"):
            add_row("Memo / tag", str(order.get("depositMemo")), copy_value=str(order.get("depositMemo")), mono=True)
        if order.get("toAmount") is not None and to_t:
            add_row(
                "You receive",
                f"{fmt_amount(order.get('toAmount'))} {to_t}"
                + (f" ({order.get('toNetwork')})" if order.get("toNetwork") else ""),
            )
        if order.get("addressTo"):
            add_row("Destination", str(order.get("addressTo")), mono=True)
        if order.get("provider"):
            add_row("Provider", str(order.get("provider")))
        add_row("Order ID", str(order.get("id")), copy_value=str(order.get("id")), mono=True)
        if order.get("createdAt"):
            add_row("Created", util.format_timestamp(int(order.get("createdAt")) // 1000))
        card.pack_start(grid, False, False, 0)

        hint_text = STATUS_HINTS.get(status)
        if hint_text:
            hint = util.label(hint_text, wrap=True)
            hint.get_style_context().add_class("success" if status == "FINISHED" else "dim")
            card.pack_start(hint, False, False, 0)

        buttons = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        terminal = swap.is_terminal(status)
        if from_t == "XMR" and deposit and status == "WAITING":
            send_button = Gtk.Button(label="Send XMR in wallet…")
            send_button.get_style_context().add_class("suggested-action")
            send_button.connect("clicked", lambda *_: self._send_order_xmr())
            buttons.pack_start(send_button, False, False, 0)
        refresh_button = Gtk.Button(label="Refresh status")
        refresh_button.connect("clicked", lambda *_: self._poll_order(manual=True))
        buttons.pack_start(refresh_button, False, False, 0)
        dismiss_button = Gtk.Button(label="Dismiss")
        dismiss_button.set_sensitive(terminal)
        if not terminal and status:
            dismiss_button.set_tooltip_text("Available once the order reaches a final status")
        dismiss_button.connect("clicked", lambda *_: self._dismiss_order())
        buttons.pack_start(dismiss_button, False, False, 0)
        card.pack_start(buttons, False, False, 2)

        self.order_box.pack_start(card, False, False, 0)
        self.order_box.show_all()
        self.order_box.set_visible(True)

    def _send_order_xmr(self) -> None:
        order = self._order or {}
        deposit = str(order.get("depositAddress") or "")
        if not deposit:
            return
        raw_amount = order.get("depositAmount") or order.get("fromAmount")
        self.main.open_send_with(deposit, fmt_amount(raw_amount))

    def _dismiss_order(self) -> None:
        if not self._order:
            return
        status = str(self._order.get("status") or "")
        if not swap.is_terminal(status):
            util.show_info(
                self.main,
                "Order still active",
                "This swap has not reached a final status yet, so tracking cannot "
                "be dismissed. It will stop polling by itself when it finishes.",
            )
            return
        self._order = None
        self._order_poll_busy = False
        self._save_order(None)
        self._render_order()
        self._set_status("")

    # -- order polling ------------------------------------------------------

    def tick(self) -> None:
        if getattr(self.main, "_destroyed", False):
            return
        if not self._order or not self._order.get("id"):
            return
        status = str(self._order.get("status") or "")
        if status and swap.is_terminal(status):
            return
        if not self._order_poll_busy and time.monotonic() - self._last_poll >= 10.0:
            self._poll_order()

    def _poll_order(self, manual: bool = False) -> None:
        if self._order_poll_busy or not self._order or not self._order.get("id"):
            return
        self._order_poll_busy = True
        self._last_poll = time.monotonic()
        order_id = str(self._order["id"])
        util.run_async(
            lambda: swap.get_order(order_id),
            lambda result: self._order_loaded(result, manual),
            lambda exc: self._order_failed(exc, manual),
        )

    def _order_loaded(self, result, manual: bool) -> None:
        order, info = result
        self._order_poll_busy = False
        if getattr(self.main, "_destroyed", False):
            return
        previous_status = str((self._order or {}).get("status") or "")
        new_status = str(order.get("status") or "")
        self._order = order
        self._set_info(info)
        self._remember_order(order)
        self._render_order()
        if previous_status and new_status and new_status != previous_status:
            util.notify(
                self.app,
                "Swap order updated",
                f"{str(order.get('fromTicker') or '').upper()} → "
                f"{str(order.get('toTicker') or '').upper()}: {swap.status_label(new_status)}",
            )
        if order.get("status") == "FINISHED":
            self._set_status("Swap finished — check the destination wallet for the payout.", "success")
            self.main.refresh_state()
        elif manual:
            self._set_status(f"Order status: {swap.status_label(str(order.get('status') or ''))}")

    def _order_failed(self, exc: BaseException, manual: bool) -> None:
        self._order_poll_busy = False
        if getattr(self.main, "_destroyed", False):
            return
        if manual:
            self._set_status(f"Could not refresh order status: {exc}", "warning")
        elif self._order and not self._order.get("status"):
            self._set_status(
                f"Could not load the saved order: {exc}", "warning"
            )

    # -- order history & tracking --------------------------------------------

    def _remember_order(self, order: dict) -> None:
        vault = getattr(self.main, "vault", None)
        order_id = str(order.get("id") or "")
        if vault is None or not order_id:
            return
        summary = {
            "id": order_id,
            "created_at": int(order.get("createdAt") or order.get("created_at") or 0),
            "provider": str(order.get("provider") or ""),
            "fromTicker": str(order.get("fromTicker") or ""),
            "fromNetwork": str(order.get("fromNetwork") or ""),
            "toTicker": str(order.get("toTicker") or ""),
            "toNetwork": str(order.get("toNetwork") or ""),
            "fromAmount": order.get("fromAmount"),
            "toAmount": order.get("toAmount"),
            "status": str(order.get("status") or ""),
        }
        try:
            for existing in vault.swap_orders():
                if str(existing.get("id")) == order_id and existing == summary:
                    return
            vault.remember_swap_order(summary)
        except Exception:  # noqa: BLE001 - history is best-effort
            pass

    def _show_history_dialog(self) -> None:
        vault = getattr(self.main, "vault", None)
        orders = vault.swap_orders() if vault is not None else []
        dialog = Gtk.Dialog(title="Swap order history", transient_for=self.main, modal=True)
        dialog.set_default_size(680, 440)
        content = dialog.get_content_area()
        content.set_border_width(14)
        content.set_spacing(8)
        content.pack_start(util.heading("Swap order history"), False, False, 0)
        content.pack_start(
            util.dim(
                "Saved in the encrypted local vault. Select “Track” to resume live "
                "status updates for an order."
            ),
            False, False, 0,
        )
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroll.add(box)
        content.pack_start(scroll, True, True, 0)
        if not orders:
            box.pack_start(util.dim("No saved orders yet."), False, False, 0)
        for summary in orders:
            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            row.get_style_context().add_class("card")
            info = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            pair = (
                f"{str(summary.get('fromTicker') or '').upper()} → "
                f"{str(summary.get('toTicker') or '').upper()}"
            )
            title = util.label(
                f"{pair} · {swap.status_label(str(summary.get('status') or ''))}"
            )
            title.get_style_context().add_class("title-large")
            info.pack_start(title, False, False, 0)
            created = int(summary.get("created_at") or 0)
            detail = (
                f"{fmt_amount(summary.get('fromAmount'))} → "
                f"{fmt_amount(summary.get('toAmount'))} · "
                f"{summary.get('provider') or '—'} · "
                f"{util.format_timestamp(created // 1000) if created else '—'}"
            )
            info.pack_start(util.dim(detail), False, False, 0)
            id_label = util.label(str(summary.get("id") or ""), selectable=True)
            id_label.get_style_context().add_class("mono")
            info.pack_start(id_label, False, False, 0)
            row.pack_start(info, True, True, 0)
            track = Gtk.Button(label="Track")
            track.set_valign(Gtk.Align.CENTER)
            track.connect(
                "clicked",
                lambda _b, oid=str(summary.get("id") or ""): self._track_from_dialog(dialog, oid),
            )
            row.pack_start(track, False, False, 0)
            box.pack_start(row, False, False, 0)
        box.show_all()
        dialog.add_button("Close", Gtk.ResponseType.CLOSE)
        dialog.show_all()
        dialog.run()
        dialog.destroy()

    def _track_from_dialog(self, dialog: Gtk.Dialog, order_id: str) -> None:
        self._track_order_id(order_id)
        dialog.response(Gtk.ResponseType.CLOSE)

    def _track_order_id(self, order_id: str) -> None:
        order_id = (order_id or "").strip()
        if not order_id:
            self._set_status("Order ID is empty.", "warning")
            return
        self._order = {"id": order_id, "status": ""}
        self._save_order(order_id)
        self._render_order()
        self._set_status("Tracking order…")
        self._poll_order(manual=True)

    def _track_order_dialog(self) -> None:
        dialog = Gtk.Dialog(title="Track order ID", transient_for=self.main, modal=True)
        content = dialog.get_content_area()
        content.set_border_width(16)
        content.set_spacing(10)
        content.pack_start(util.heading("Track an AnonRoute order"), False, False, 0)
        content.pack_start(
            util.dim(
                "Enter an order ID to resume status tracking, even if it was not "
                "created on this computer."
            ),
            False, False, 0,
        )
        entry = Gtk.Entry()
        entry.set_width_chars(46)
        entry.get_style_context().add_class("mono")
        entry.connect("activate", lambda *_: dialog.response(Gtk.ResponseType.OK))
        content.pack_start(entry, False, False, 0)
        dialog.add_button("Cancel", Gtk.ResponseType.CANCEL)
        ok = dialog.add_button("Track", Gtk.ResponseType.OK)
        ok.get_style_context().add_class("suggested-action")
        dialog.show_all()
        response = dialog.run()
        order_id = entry.get_text().strip()
        dialog.destroy()
        if response == Gtk.ResponseType.OK and order_id:
            self._track_order_id(order_id)
