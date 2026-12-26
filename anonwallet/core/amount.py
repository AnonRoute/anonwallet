"""Conversion between XMR display values and atomic units (1 XMR = 1e12)."""

from __future__ import annotations

from decimal import Decimal, InvalidOperation

ATOMIC = Decimal(10) ** 12
MAX_SUPPLY_ATOMIC = 19_000_000 * 10 ** 12  # generous upper bound
_BASE58 = set("123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz")


def to_atomic(text: str) -> int:
    text = (text or "").strip()
    if not text:
        raise ValueError("enter an amount")
    if "," in text:
        raise ValueError("use a dot as the decimal separator")
    try:
        value = Decimal(text)
    except InvalidOperation:
        raise ValueError("amount is not a valid number") from None
    if not value.is_finite() or value <= 0:
        raise ValueError("amount must be greater than zero")
    exponent = value.as_tuple().exponent
    if isinstance(exponent, int) and exponent < -12:
        raise ValueError("amount cannot have more than 12 decimal places")
    atomic = int(value * ATOMIC)
    if atomic <= 0:
        raise ValueError("amount is too small")
    if atomic > MAX_SUPPLY_ATOMIC:
        raise ValueError("amount is larger than the total supply")
    return atomic


def format_atomic(atomic: int | str | None, places: int = 12) -> str:
    try:
        value = Decimal(int(atomic or 0)) / ATOMIC
    except (TypeError, ValueError):
        return "0"
    text = f"{value:.{places}f}".rstrip("0").rstrip(".")
    return text or "0"


def validate_address(address: str) -> str:
    """Basic shape check. The RPC performs the authoritative validation."""
    address = (address or "").strip()
    if len(address) not in (95, 106):
        raise ValueError("a Monero address is 95 characters (106 for integrated)")
    if any(char not in _BASE58 for char in address):
        raise ValueError("address contains invalid characters")
    if address[0] not in ("4", "8"):
        raise ValueError("only mainnet addresses are supported")
    return address
