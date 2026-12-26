"""Client for the AnonRoute swap API (anonroute.to).

AnonRoute is a non-custodial swap router: the app asks for quotes, creates an
order, shows the deposit address, and polls the order status.

Every request goes through Tor when Tor is available; in that case the .onion
mirror is tried first. Without Tor the clearnet endpoint is used directly.
"""

from __future__ import annotations

import json
from decimal import Decimal, InvalidOperation
from typing import Any
from urllib.parse import quote

from . import policy
from .net import fetch_bytes, tor_proxy

CLEARNET = "https://anonroute.to"
ONION = "http://anonrotpadwfyk6pgvratzlcl6e24imzuodgotip74hn6krj3xtx54id.onion"

STATUS_LABELS = {
    "WAITING": "Waiting for deposit",
    "CONFIRMING": "Confirming deposit",
    "EXCHANGING": "Exchanging",
    "SENDING": "Sending payout",
    "FINISHED": "Finished",
    "FAILED": "Failed",
    "REFUNDED": "Refunded",
    "EXPIRED": "Expired",
    "HALTED": "Halted — contact support",
    "PARTIAL": "Partial deposit",
}
TERMINAL = {"FINISHED", "FAILED", "REFUNDED", "EXPIRED", "HALTED"}


class SwapError(Exception):
    pass


def _endpoints() -> tuple[list[str], tuple[str, int] | None, bool]:
    wants_tor = policy.tor_only() or policy.use_tor()
    socks = tor_proxy() if wants_tor else None
    if policy.tor_only() and not socks:
        raise SwapError(
            "Tor-only mode is enabled but Tor is not available. Start Tor or "
            "disable Tor-only mode in Security settings."
        )
    if socks:
        return [ONION, CLEARNET], socks, True
    return [CLEARNET], None, False


def _request(
    method: str,
    path: str,
    payload: dict[str, Any] | None = None,
    timeout: float = 30.0,
) -> tuple[Any, dict[str, Any]]:
    bases, socks, via_tor = _endpoints()
    last_error: Exception | None = None
    for base in bases:
        url = base + path
        try:
            if method == "GET":
                _, raw = fetch_bytes(url, socks=socks, timeout=timeout)
            else:
                body = json.dumps(payload or {}).encode("utf-8")
                _, raw = fetch_bytes(
                    url,
                    method="POST",
                    data=body,
                    socks=socks,
                    timeout=timeout,
                    headers={"Content-Type": "application/json", "Accept": "application/json"},
                )
            parsed = json.loads(raw.decode("utf-8"))
            if isinstance(parsed, dict) and parsed.get("error"):
                raise SwapError(str(parsed["error"]))
            info = {"via_tor": via_tor, "via_onion": base == ONION, "base": base}
            return parsed, info
        except SwapError:
            raise
        except Exception as exc:  # noqa: BLE001 - try the next endpoint
            last_error = exc
    if via_tor:
        raise SwapError(f"AnonRoute is unreachable through Tor: {last_error}")
    raise SwapError(f"AnonRoute is unreachable: {last_error}")


def describe_endpoint(info: dict[str, Any] | None) -> str:
    if not info:
        return "AnonRoute"
    if info.get("via_onion"):
        return "AnonRoute via Tor (onion mirror)"
    if info.get("via_tor"):
        return "AnonRoute via Tor"
    return "AnonRoute direct (Tor off)"


def get_coins() -> tuple[list[dict[str, Any]], dict[str, Any]]:
    data, info = _request("GET", "/api/coins", timeout=25)
    coins = data.get("coins") if isinstance(data, dict) else None
    if not isinstance(coins, list) or not coins:
        raise SwapError("AnonRoute returned an empty currency list.")
    return coins, info


def get_quote(
    from_ticker: str,
    from_network: str,
    to_ticker: str,
    to_network: str,
    amount_text: str,
    privacy_only: bool = True,
) -> tuple[dict[str, Any], dict[str, Any]]:
    try:
        value = Decimal(str(amount_text).strip())
    except (InvalidOperation, ValueError):
        raise SwapError("Enter a valid amount.") from None
    if not value.is_finite() or value <= 0:
        raise SwapError("Enter an amount greater than zero.")
    payload: dict[str, Any] = {
        "from": from_ticker,
        "fromNetwork": from_network,
        "to": to_ticker,
        "toNetwork": to_network,
        "amount": float(value),
    }
    if privacy_only:
        payload["kyc"] = "A"
    data, info = _request("POST", "/api/quote", payload, timeout=90)
    routes = data.get("routes") if isinstance(data, dict) else None
    return {
        "routes": routes if isinstance(routes, list) else [],
        "partial": bool(data.get("partial")) if isinstance(data, dict) else False,
    }, info


def create_order(
    quote_token: str,
    address: str,
    refund_address: str | None = None,
    address_memo: str | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    payload: dict[str, Any] = {"quoteToken": quote_token, "address": address}
    if refund_address:
        payload["refundAddress"] = refund_address
    if address_memo:
        payload["addressMemo"] = address_memo
    data, info = _request("POST", "/api/order", payload, timeout=60)
    if not isinstance(data, dict) or not data.get("id"):
        raise SwapError("AnonRoute did not return an order ID.")
    return data, info


def get_order(order_id: str) -> tuple[dict[str, Any], dict[str, Any]]:
    data, info = _request("GET", "/api/order/" + quote(str(order_id), safe=""), timeout=30)
    order = data.get("order") if isinstance(data, dict) else None
    if not isinstance(order, dict):
        raise SwapError("Unexpected response while reading the order.")
    return order, info


def status_label(status: str) -> str:
    return STATUS_LABELS.get(str(status), str(status).replace("_", " ").title())


def is_terminal(status: str) -> bool:
    return str(status) in TERMINAL
