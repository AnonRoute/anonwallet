#!/usr/bin/env bash
# Run the wallet straight from a checkout, using the vendored QR library.
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
export PYTHONPATH="$HERE:$HERE/vendor${PYTHONPATH:+:$PYTHONPATH}"
exec python3 -m anonwallet "$@"
