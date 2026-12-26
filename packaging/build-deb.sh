#!/usr/bin/env bash
# Build a Debian package (Monero binaries are fetched and verified at first run).
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$HERE/.."

VERSION="$(sed -n 's/^__version__ = "\(.*\)"/\1/p' anonwallet/__init__.py)"
ARCH="all"
NAME="anonwallet_${VERSION}_${ARCH}"
BUILD="$HERE/build/$NAME"
DIST="$HERE/dist"

rm -rf "$BUILD"
mkdir -p "$BUILD/DEBIAN" "$BUILD/opt/anonwallet" \
    "$BUILD/usr/bin" "$BUILD/usr/share/applications" \
    "$BUILD/usr/share/icons/hicolor/scalable/apps" \
    "$BUILD/usr/share/icons/hicolor/256x256/apps" \
    "$BUILD/usr/share/doc/anonwallet"
mkdir -p "$DIST"

cp -a anonwallet vendor run.sh README.md LICENSE "$BUILD/opt/anonwallet/"
cp packaging/THIRD-PARTY "$BUILD/usr/share/doc/anonwallet/"
cp LICENSE "$BUILD/usr/share/doc/anonwallet/copyright"
cp packaging/anonwallet.svg "$BUILD/usr/share/icons/hicolor/scalable/apps/anonwallet.svg"
cp packaging/anonwallet.png "$BUILD/usr/share/icons/hicolor/256x256/apps/anonwallet.png"

find "$BUILD/opt/anonwallet" -name __pycache__ -type d -prune -exec rm -rf {} +
find "$BUILD/opt/anonwallet" -name '*.pyc' -delete

sed "s|@EXEC@|/usr/bin/anonwallet|" packaging/anonwallet.desktop.in \
    > "$BUILD/usr/share/applications/anonwallet.desktop"

cat > "$BUILD/usr/bin/anonwallet" <<'EOF'
#!/bin/sh
exec env PYTHONPATH=/opt/anonwallet:/opt/anonwallet/vendor python3 -m anonwallet "$@"
EOF
chmod 0755 "$BUILD/usr/bin/anonwallet"

INSTALLED_SIZE="$(du -sk "$BUILD" | cut -f1)"
cat > "$BUILD/DEBIAN/control" <<EOF
Package: anonwallet
Version: $VERSION
Section: utils
Priority: optional
Architecture: $ARCH
Installed-Size: $INSTALLED_SIZE
Maintainer: AnonWallet contributors <noreply@example.invalid>
Depends: python3 (>= 3.10), python3-gi, gir1.2-gtk-3.0, python3-cryptography, gpg, ca-certificates
Recommends: tor, bubblewrap
Description: Private self-custodial Monero (XMR) wallet
 A native GTK3 wallet that drives the official monero-wallet-rpc process.
 On first run it downloads the official Monero binaries and verifies them
 against the project's OpenPGP-signed checksums. It can use a remote node
 over Tor or run a pruned local node, shows market prices, and swaps XMR
 through AnonRoute over Tor.
EOF

dpkg-deb --root-owner-group --build "$BUILD" "$DIST/$NAME.deb"
echo "Built $DIST/$NAME.deb"
