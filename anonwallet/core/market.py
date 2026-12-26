"""Market data for Monero (price, 24h stats, 7-day chart).

Data comes from CoinGecko's public API (no API key). Requests go through Tor
whenever Tor is available; when Tor is on, no direct clearnet fallback is made.
"""

from __future__ import annotations

import json
from typing import Any

from . import policy
from .net import FetchError, fetch_bytes, tor_proxy

SOURCE = "CoinGecko"

CURRENCIES = (
    ("usd", "USD", "$"),
    ("eur", "EUR", "€"),
    ("gbp", "GBP", "£"),
    ("btc", "BTC", "₿"),
)
CURRENCY_CODES = tuple(code for code, _, _ in CURRENCIES)

PRICE_URL = (
    "https://api.coingecko.com/api/v3/simple/price?ids=monero,bitcoin"
    "&vs_currencies=usd,eur,gbp,btc"
    "&include_24hr_change=true&include_market_cap=true"
    "&include_24hr_vol=true&include_last_updated_at=true"
)
CHART_URL = (
    "https://api.coingecko.com/api/v3/coins/monero/market_chart"
    "?vs_currency={currency}&days=7&interval=daily"
)


class MarketError(Exception):
    pass


def _get_json(url: str, socks: tuple[str, int] | None, timeout: float = 15.0) -> Any:
    last: Exception | None = None
    for _ in range(2):
        try:
            _, raw = fetch_bytes(url, socks=socks, timeout=timeout)
            return json.loads(raw.decode("utf-8"))
        except (FetchError, OSError, UnicodeDecodeError, ValueError) as exc:
            last = exc
    raise MarketError(str(last) if last else "request failed")


def _number(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if number != number or number in (float("inf"), float("-inf")):
        return None
    return number


def fetch_market(currency: str = "usd", use_tor: bool = True) -> dict[str, Any]:
    """Fetch XMR market data. Raises MarketError when the API is unreachable."""
    currency = (currency or "usd").lower()
    if currency not in CURRENCY_CODES:
        raise MarketError(f"unsupported currency: {currency}")
    socks = tor_proxy() if use_tor else None
    if use_tor and policy.tor_only() and socks is None:
        raise MarketError(
            "Tor-only mode is enabled but Tor is not available. Start Tor or "
            "disable Tor-only mode in Security settings."
        )
    via_tor = socks is not None

    data = _get_json(PRICE_URL, socks)
    xmr = data.get("monero") if isinstance(data, dict) else None
    if not isinstance(xmr, dict):
        raise MarketError("price data missing from the response")
    price = _number(xmr.get(currency))
    if price is None:
        raise MarketError("price data missing for " + currency.upper())

    change_24h = _number(xmr.get(f"{currency}_24h_change"))
    market_cap = _number(xmr.get(f"{currency}_market_cap"))
    volume_24h = _number(xmr.get(f"{currency}_24h_vol"))
    updated_at = _number(xmr.get("last_updated_at"))
    xmr_usd = _number(xmr.get("usd"))
    btc_block = data.get("bitcoin") if isinstance(data, dict) else None
    btc_usd = _number(btc_block.get("usd")) if isinstance(btc_block, dict) else None

    sparkline: list[float] | None = None
    try:
        chart = _get_json(CHART_URL.format(currency=currency), socks)
        prices = chart.get("prices") if isinstance(chart, dict) else None
        points = [
            float(point[1])
            for point in (prices or [])
            if isinstance(point, (list, tuple)) and len(point) >= 2
            and _number(point[1]) is not None
        ]
        if len(points) >= 2:
            sparkline = points
    except MarketError:
        sparkline = None

    change_7d = high_7d = low_7d = None
    if sparkline:
        first, last = sparkline[0], sparkline[-1]
        if first > 0:
            change_7d = (last - first) / first * 100.0
        high_7d = max(sparkline)
        low_7d = min(sparkline)

    return {
        "currency": currency,
        "price": price,
        "change_24h": change_24h,
        "change_7d": change_7d,
        "market_cap": market_cap,
        "volume_24h": volume_24h,
        "high_7d": high_7d,
        "low_7d": low_7d,
        "sparkline": sparkline,
        "updated_at": int(updated_at) if updated_at else None,
        "xmr_usd": xmr_usd,
        "btc_usd": btc_usd,
        "via_tor": via_tor,
        "source": SOURCE,
    }


def symbol_for(currency: str) -> str:
    for code, _, symbol in CURRENCIES:
        if code == currency:
            return symbol
    return currency.upper() + " "


def format_money(value: float | None, currency: str) -> str:
    if value is None:
        return "—"
    if currency == "btc":
        return f"₿{value:.8f}"
    return f"{symbol_for(currency)}{value:,.2f}"


def format_compact(value: float | None, currency: str) -> str:
    if value is None:
        return "—"
    prefix = symbol_for(currency)
    magnitude = abs(value)
    if magnitude >= 1e12:
        return f"{prefix}{value / 1e12:,.2f}T"
    if magnitude >= 1e9:
        return f"{prefix}{value / 1e9:,.2f}B"
    if magnitude >= 1e6:
        return f"{prefix}{value / 1e6:,.2f}M"
    if magnitude >= 1e3:
        return f"{prefix}{value / 1e3:,.2f}K"
    return format_money(value, currency)
