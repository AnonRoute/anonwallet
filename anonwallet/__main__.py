"""Entry point for ``python3 -m anonwallet``."""

from __future__ import annotations

import sys

from .ui.app import WalletApplication


def main() -> int:
    app = WalletApplication()
    return app.run(sys.argv)


if __name__ == "__main__":
    raise SystemExit(main())
