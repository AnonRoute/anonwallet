"""Build and parse Monero payment URIs (monero:address?tx_amount=...)."""

from __future__ import annotations

from typing import Any
from urllib.parse import parse_qs, quote, unquote, urlencode


def build_monero_uri(
    address: str,
    amount: str | None = None,
    recipient_name: str | None = None,
    payment_id: str | None = None,
) -> str:
    params: list[tuple[str, str]] = []
    if amount is not None and str(amount).strip():
        params.append(("tx_amount", str(amount).strip()))
    if recipient_name and recipient_name.strip():
        params.append(("recipient_name", recipient_name.strip()))
    if payment_id and payment_id.strip():
        params.append(("tx_payment_id", payment_id.strip()))
    uri = "monero:" + address.strip()
    if params:
        uri += "?" + urlencode(params, quote_via=quote)
    return uri


def parse_monero_uri(uri: str) -> dict[str, Any]:
    text = (uri or "").strip()
    if not text.lower().startswith("monero:"):
        raise ValueError("not a monero: payment link")
    rest = text[len("monero:"):]
    if rest.startswith("//"):
        rest = rest[2:]
    address, _, query = rest.partition("?")
    address = unquote(address).strip()
    if not address:
        raise ValueError("payment link has no address")
    params = parse_qs(query, keep_blank_values=False)
    first = lambda key: (params.get(key) or [None])[0]
    return {
        "address": address,
        "amount": first("tx_amount"),
        "recipient_name": first("recipient_name"),
        "payment_id": first("tx_payment_id") or first("payment_id"),
    }
