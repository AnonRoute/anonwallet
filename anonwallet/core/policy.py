"""Runtime privacy/security switches shared by core modules."""

from __future__ import annotations

_TOR_ONLY = False
_USE_TOR = False
_SANDBOX = True


def set_tor_only(value: bool) -> None:
    global _TOR_ONLY
    _TOR_ONLY = bool(value)


def tor_only() -> bool:
    return _TOR_ONLY


def set_use_tor(value: bool) -> None:
    global _USE_TOR
    _USE_TOR = bool(value)


def use_tor() -> bool:
    return _USE_TOR


def set_sandbox(value: bool) -> None:
    global _SANDBOX
    _SANDBOX = bool(value)


def sandbox() -> bool:
    return _SANDBOX
