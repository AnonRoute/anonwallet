"""Market tab: XMR price, 24h stats, 7-day chart and balance estimate."""

from __future__ import annotations

from decimal import Decimal

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("GdkPixbuf", "2.0")
from gi.repository import GdkPixbuf, GLib, Gtk  # noqa: E402

from ..core import amount as amount_mod
from ..core import config, market, policy
from . import util
from .charts import sparkline_png


class MarketPage(Gtk.ScrolledWindow):
    def __init__(self, main):
        super().__init__()
        self.main = main
        self.app = main.app
        self.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)

        self._data: dict | None = None
        self._loading = False
        self._pending_refresh = False
        self._retries = 0
        self._balance_total = 0

        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        for side in ("start", "end", "top", "bottom"):
            getattr(page, f"set_margin_{side}")(22)
        self.add(page)

        page.pack_start(util.heading("Market"), False, False, 0)
        self.summary = util.dim("Monero (XMR) market data")
        page.pack_start(self.summary, False, False, 0)

        toolbar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        toolbar.pack_start(util.label("Currency"), False, False, 0)
        self.currency_combo = Gtk.ComboBoxText()
        for code, name, _symbol in market.CURRENCIES:
            self.currency_combo.append(code, name)
        active = str(self.app.cfg.get("fiat_currency") or "usd")
        self.currency_combo.set_active_id(active if active in market.CURRENCY_CODES else "usd")
        self.currency_combo.connect("changed", self._on_currency_changed)
        toolbar.pack_start(self.currency_combo, False, False, 0)
        self.refresh_button = Gtk.Button(label="Refresh")
        self.refresh_button.connect("clicked", lambda *_: self.refresh(manual=True))
        toolbar.pack_end(self.refresh_button, False, False, 0)
        page.pack_start(toolbar, False, False, 2)

        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        card.get_style_context().add_class("card")
        self.price_label = Gtk.Label(label="—", xalign=0)
        self.price_label.get_style_context().add_class("balance")
        card.pack_start(self.price_label, False, False, 0)
        self.change_label = util.label("")
        card.pack_start(self.change_label, False, False, 0)
        self.balance_label = util.label("")
        card.pack_start(self.balance_label, False, False, 6)
        self.updated_label = util.dim("")
        card.pack_start(self.updated_label, False, False, 0)
        page.pack_start(card, False, False, 0)

        stats = Gtk.Grid(column_spacing=14, row_spacing=6)
        self.stat_market_cap = util.label("—")
        self.stat_volume = util.label("—")
        self.stat_change_7d = util.label("—")
        self.stat_range_7d = util.label("—")
        rows = [
            ("Market cap", self.stat_market_cap),
            ("24h volume", self.stat_volume),
            ("7-day change", self.stat_change_7d),
            ("7-day range", self.stat_range_7d),
        ]
        for row, (name, widget) in enumerate(rows):
            stats.attach(util.label(name), 0, row, 1, 1)
            stats.attach(widget, 1, row, 1, 1)
        self.chart_title = util.dim("Price over the last 7 days")
        self.chart_image = Gtk.Image()
        self.chart_image.set_halign(Gtk.Align.START)
        self.chart_image.set_visible(False)
        chart_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        chart_box.pack_start(self.chart_title, False, False, 0)
        chart_box.pack_start(self.chart_image, False, False, 0)
        stats.set_valign(Gtk.Align.START)
        lower = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=24)
        lower.pack_start(chart_box, False, False, 0)
        lower.pack_start(stats, True, True, 0)
        page.pack_start(lower, False, False, 4)

        self.error_label = util.label("")
        self.error_label.set_line_wrap(True)
        self.error_label.get_style_context().add_class("warning")
        page.pack_start(self.error_label, False, False, 0)

        self.refresh()

    # -- helpers ------------------------------------------------------------

    def _current_currency(self) -> str:
        return self.currency_combo.get_active_id() or "usd"

    def _on_currency_changed(self, _combo) -> None:
        code = self._current_currency()
        self.app.cfg["fiat_currency"] = code
        try:
            config.save(self.app.cfg)
        except OSError:
            pass
        self.refresh()

    def set_balance(self, total_atomic: int) -> None:
        self._balance_total = int(total_atomic or 0)
        self._render_balance()

    def maybe_refresh(self, ticks: int) -> None:
        if ticks and ticks % 15 == 0:  # every ~60 seconds
            self.refresh()

    def _render_balance(self) -> None:
        xmr_text = amount_mod.format_atomic(self._balance_total)
        if self._data is None:
            self.balance_label.set_text(f"Wallet balance: {xmr_text} XMR")
            return
        currency = self._data["currency"]
        xmr_value = Decimal(self._balance_total) / Decimal(10 ** 12)
        fiat = float(xmr_value) * float(self._data["price"])
        self.balance_label.set_text(
            f"Wallet balance: {xmr_text} XMR ≈ {market.format_money(fiat, currency)}"
        )

    # -- refresh ------------------------------------------------------------

    def refresh(self, manual: bool = False) -> None:
        if getattr(self.main, "_destroyed", False):
            return
        if self._loading:
            self._pending_refresh = True
            return
        self._loading = True
        self.refresh_button.set_sensitive(False)
        currency = self._current_currency()
        if manual:
            self.summary.set_text("Refreshing market data…")
        elif self._data is None:
            self.summary.set_text("Loading market data…")
        util.run_async(
            lambda: market.fetch_market(currency, use_tor=(policy.use_tor() or policy.tor_only())),
            self._loaded,
            self._failed,
        )

    def _loaded(self, data: dict) -> None:
        self._loading = False
        if getattr(self.main, "_destroyed", False):
            return
        self.refresh_button.set_sensitive(True)
        self._retries = 0
        if data.get("currency") != self._current_currency():
            self._pending_refresh = True
        else:
            self._data = data
            self._render()
        if self._pending_refresh:
            self._pending_refresh = False
            self.refresh()

    def _failed(self, exc: BaseException) -> None:
        self._loading = False
        if getattr(self.main, "_destroyed", False):
            return
        self.refresh_button.set_sensitive(True)
        self.error_label.set_text(
            str(exc) or "Could not fetch market data. Check your network or Tor."
        )
        if self._data is None:
            self.summary.set_text("Monero (XMR) · market data unavailable")
        if self._pending_refresh:
            self._pending_refresh = False
            self.refresh()
        elif self._data is None and self._retries < 2:
            # Likely a transient Tor/API hiccup: retry a couple of times.
            self._retries += 1
            GLib.timeout_add_seconds(8, self._retry_later)

    def _retry_later(self):
        if not getattr(self.main, "_destroyed", False):
            self.refresh()
        return False

    def _render(self) -> None:
        data = self._data
        if not data:
            return
        currency = data["currency"]
        self.error_label.set_text("")
        via = "via Tor" if data.get("via_tor") else "direct connection (Tor not available)"
        self.summary.set_text(f"Monero (XMR) · {data.get('source', 'CoinGecko')} · {via}")

        self.price_label.set_text(market.format_money(data.get("price"), currency))
        change = data.get("change_24h")
        context = self.change_label.get_style_context()
        for name in ("success", "warning"):
            context.remove_class(name)
        if change is None:
            self.change_label.set_text("24h change unavailable")
        else:
            sign = "+" if change >= 0 else ""
            self.change_label.set_text(f"{sign}{change:.2f}% in the last 24 hours")
            context.add_class("success" if change >= 0 else "warning")

        updated = data.get("updated_at")
        if updated:
            self.updated_label.set_text("Updated " + util.format_timestamp(updated))
        else:
            self.updated_label.set_text("")

        self.stat_market_cap.set_text(market.format_compact(data.get("market_cap"), currency))
        self.stat_volume.set_text(market.format_compact(data.get("volume_24h"), currency))

        change_7d = data.get("change_7d")
        if change_7d is None:
            self.stat_change_7d.set_text("—")
        else:
            sign = "+" if change_7d >= 0 else ""
            self.stat_change_7d.set_text(f"{sign}{change_7d:.2f}%")

        high, low = data.get("high_7d"), data.get("low_7d")
        if high is not None and low is not None:
            self.stat_range_7d.set_text(
                f"{market.format_money(low, currency)} – {market.format_money(high, currency)}"
            )
        else:
            self.stat_range_7d.set_text("—")

        spark = data.get("sparkline") or []
        png = sparkline_png(
            spark, width=540, height=126,
            positive=(change_7d is None or change_7d >= 0),
        )
        if png:
            loader = GdkPixbuf.PixbufLoader()
            loader.write(png)
            loader.close()
            pixbuf = loader.get_pixbuf()
            if pixbuf is not None:
                self.chart_image.set_from_pixbuf(pixbuf)
                self.chart_image.set_visible(True)
            else:
                self.chart_image.set_visible(False)
        else:
            self.chart_image.set_visible(False)

        self._render_balance()
