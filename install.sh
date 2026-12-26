#!/usr/bin/env bash
# Install AnonWallet for the current user (no root required).
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PREFIX="${PREFIX:-$HOME/.local}"
APPDIR="$PREFIX/opt/anonwallet"

if ! command -v python3 >/dev/null; then
    echo "python3 is required" >&2
    exit 1
fi
if ! python3 -c 'import gi; gi.require_version("Gtk","3.0")' 2>/dev/null; then
    echo "GTK 3 Python bindings are required (python3-gi, gir1.2-gtk-3.0)." >&2
    exit 1
fi

install -d "$APPDIR" "$PREFIX/bin" \
    "$PREFIX/share/applications" \
    "$PREFIX/share/icons/hicolor/scalable/apps" \
    "$PREFIX/share/icons/hicolor/256x256/apps"

rm -rf "$APPDIR/anonwallet" "$APPDIR/vendor"
cp -a "$HERE/anonwallet" "$HERE/vendor" "$HERE/run.sh" "$HERE/README.md" "$HERE/LICENSE" "$APPDIR/"
cp -a "$HERE/packaging/THIRD-PARTY" "$APPDIR/"
find "$APPDIR" -name __pycache__ -type d -prune -exec rm -rf {} +
find "$APPDIR" -name '*.pyc' -delete

cat > "$PREFIX/bin/anonwallet" <<EOF
#!/bin/sh
exec env PYTHONPATH="$APPDIR:$APPDIR/vendor" python3 -m anonwallet "\$@"
EOF
chmod 0755 "$PREFIX/bin/anonwallet"

sed "s|@EXEC@|$PREFIX/bin/anonwallet|" \
    "$HERE/packaging/anonwallet.desktop.in" \
    > "$PREFIX/share/applications/anonwallet.desktop"
cp "$HERE/packaging/anonwallet.svg" \
    "$PREFIX/share/icons/hicolor/scalable/apps/anonwallet.svg"
cp "$HERE/packaging/anonwallet.png" \
    "$PREFIX/share/icons/hicolor/256x256/apps/anonwallet.png"

echo "Installed to $APPDIR"
echo "Launch it from your application menu or run: $PREFIX/bin/anonwallet"
