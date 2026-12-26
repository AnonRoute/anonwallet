#!/usr/bin/env bash
# Collect built release artifacts into release/ with signed SHA-256 checksums.
# Run after packaging/build-appimage.sh, packaging/build-deb.sh and Android's
# packaging/build-apk.sh. Signing material is read from outside the repo.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$HERE/.." && pwd)"
cd "$ROOT"

DESKTOP_VERSION="$(sed -n 's/^__version__ = "\(.*\)"/\1/p' anonwallet/__init__.py)"
ANDROID_VERSION="$(sed -n 's/.*versionName = "\([^"]*\)".*/\1/p' android/app/build.gradle.kts | head -1)"
REL="${RELEASE_DIR:-$ROOT/release}"

APPIMAGE="$HERE/dist/AnonWallet-${DESKTOP_VERSION}-x86_64.AppImage"
DEB="$HERE/dist/anonwallet_${DESKTOP_VERSION}_all.deb"
APK="$ROOT/android/dist/AnonWallet-${ANDROID_VERSION}-android.apk"

for f in "$APPIMAGE" "$DEB" "$APK"; do
  if [ ! -f "$f" ]; then
    echo "Missing artifact: $f" >&2
    echo "Build it first (see RELEASING.md)." >&2
    exit 1
  fi
done

rm -rf "$REL"
mkdir -p "$REL"
cp "$APPIMAGE" "$DEB" "$APK" "$REL/"
cp "$HERE/anonwallet-release-key.asc" "$REL/"

(
  cd "$REL"
  sha256sum \
    "$(basename "$APPIMAGE")" \
    "$(basename "$DEB")" \
    "$(basename "$APK")" \
    > SHA256SUMS
)

GPG_PASSPHRASE_FILE="${GPG_PASSPHRASE_FILE:-$HOME/.config/anonwallet-release/gpg.pass}"
if [ -f "$GPG_PASSPHRASE_FILE" ]; then
  gpg --batch --yes --pinentry-mode loopback \
    --passphrase-file "$GPG_PASSPHRASE_FILE" \
    --armor --detach-sign --output "$REL/SHA256SUMS.asc" "$REL/SHA256SUMS"
else
  gpg --armor --detach-sign --output "$REL/SHA256SUMS.asc" "$REL/SHA256SUMS"
fi

gpg --verify "$REL/SHA256SUMS.asc" "$REL/SHA256SUMS" 2>&1 | tail -2 || true
echo "Release directory: $REL"
ls -lh "$REL"
