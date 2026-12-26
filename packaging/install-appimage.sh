#!/usr/bin/env bash
# Install the built AnonWallet AppImage for the current user (no root required).
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$HERE/.." && pwd)"

VERSION="$(sed -n 's/^__version__ = "\(.*\)"/\1/p' "$ROOT/anonwallet/__init__.py")"
ARCH="x86_64"
SRC="${1:-$ROOT/packaging/dist/AnonWallet-${VERSION}-${ARCH}.AppImage}"
DEST="$HOME/Applications/AnonWallet-${VERSION}-${ARCH}.AppImage"

if [ ! -f "$SRC" ]; then
    echo "AppImage not found: $SRC" >&2
    echo "Build it first with: $ROOT/packaging/build-appimage.sh" >&2
    exit 1
fi

install -d "$HOME/Applications" "$HOME/.local/bin" \
    "$HOME/.local/share/applications" \
    "$HOME/.local/share/icons/hicolor/256x256/apps" \
    "$HOME/.local/share/icons/hicolor/scalable/apps"

install -m 0755 "$SRC" "$DEST"

# Remove artifacts from the previous product name, if present.
rm -f "$HOME/.local/bin/xmr-wallet" \
      "$HOME/.local/share/applications/xmr-wallet.desktop" \
      "$HOME/.local/share/icons/hicolor/256x256/apps/xmr-wallet.png" \
      "$HOME/.local/share/icons/hicolor/scalable/apps/xmr-wallet.svg"
rm -f "$HOME"/Applications/XMR_Wallet-*.AppImage

cat > "$HOME/.local/bin/anonwallet" <<EOF
#!/bin/sh
# Launcher for the AnonWallet AppImage.
APP="$DEST"
if [ ! -x "\$APP" ]; then
    echo "AnonWallet AppImage not found: \$APP" >&2
    exit 1
fi
LDCFG="\$(command -v ldconfig 2>/dev/null || true)"
if [ ! -e /dev/fuse ] || [ -z "\$LDCFG" ] || ! "\$LDCFG" -p 2>/dev/null | grep -q 'libfuse\.so\.2'; then
    # FUSE 2 is unavailable: run the AppImage by extracting it to a temp dir.
    export APPIMAGE_EXTRACT_AND_RUN=1
fi
exec "\$APP" "\$@"
EOF
chmod 0755 "$HOME/.local/bin/anonwallet"

install -m 0644 "$HERE/anonwallet.png" "$HOME/.local/share/icons/hicolor/256x256/apps/anonwallet.png"
install -m 0644 "$HERE/anonwallet.svg" "$HOME/.local/share/icons/hicolor/scalable/apps/anonwallet.svg"

sed "s|@EXEC@|$HOME/.local/bin/anonwallet|" "$HERE/anonwallet.desktop.in" \
    > "$HOME/.local/share/applications/anonwallet.desktop"

# Keep an existing desktop shortcut in sync with the renamed launcher.
HAD_DESKTOP_LINK=0
if [ -f "$HOME/Desktop/Monero Wallet.desktop" ] || [ -f "$HOME/Desktop/AnonWallet.desktop" ]; then
    HAD_DESKTOP_LINK=1
fi
rm -f "$HOME/Desktop/Monero Wallet.desktop"
if [ "$HAD_DESKTOP_LINK" = "1" ]; then
    cat > "$HOME/Desktop/AnonWallet.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=AnonWallet
Comment=Private, self-custodial Monero (XMR) wallet with swaps
Exec=$HOME/.local/bin/anonwallet
Icon=$HOME/.local/share/icons/hicolor/256x256/apps/anonwallet.png
Terminal=false
Categories=Office;Finance;
Keywords=monero;xmr;crypto;wallet;swap;anonwallet;
StartupNotify=true
EOF
    chmod 0755 "$HOME/Desktop/AnonWallet.desktop"
    command -v gio >/dev/null 2>&1 && \
        gio set "$HOME/Desktop/AnonWallet.desktop" metadata::trusted true 2>/dev/null || true
fi

if command -v desktop-file-validate >/dev/null 2>&1; then
    desktop-file-validate "$HOME/.local/share/applications/anonwallet.desktop" || true
fi
command -v update-desktop-database >/dev/null 2>&1 && \
    update-desktop-database "$HOME/.local/share/applications" >/dev/null 2>&1 || true
command -v gtk-update-icon-cache >/dev/null 2>&1 && \
    gtk-update-icon-cache -f -t "$HOME/.local/share/icons/hicolor" >/dev/null 2>&1 || true

echo "Installed AppImage: $DEST"
echo "Launcher:           $HOME/.local/bin/anonwallet"
echo "Desktop entry:      $HOME/.local/share/applications/anonwallet.desktop"
