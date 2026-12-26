#!/usr/bin/env bash
# Build a self-contained AnonWallet AppImage (bundles Python + GTK 3 + gpgv).
#
# Requirements on the build machine (Ubuntu 24.04 / Pop!_OS 24.04):
#   python3, python3-gi, gir1.2-gtk-3.0, libgtk-3-0t64, libgdk-pixbuf-2.0-0,
#   gpgv, curl, binutils (ldd), gdk-pixbuf SVG loader (for the PNG icon).
# The AppImage targets glibc 2.39+ (built on Ubuntu 24.04).
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$HERE/.." && pwd)"
cd "$ROOT"

VERSION="$(sed -n 's/^__version__ = "\(.*\)"/\1/p' anonwallet/__init__.py)"
ARCH="x86_64"
WORK="${APPIMAGE_WORKDIR:-${TMPDIR:-/tmp}/anonwallet-appimage-build-$(id -u)}"
APPDIR="$WORK/AnonWallet.AppDir"
DIST="$HERE/dist"
TOOLS="${APPIMAGE_TOOLS:-${XDG_CACHE_HOME:-$HOME/.cache}/anonwallet-build/tools}"
APPIMAGETOOL="${APPIMAGETOOL:-$TOOLS/appimagetool-x86_64.AppImage}"
SYS_LIBDIR="/usr/lib/x86_64-linux-gnu"
LIBDIR="$APPDIR/usr/lib/x86_64-linux-gnu"
PYVER="$(python3 -c 'import sys;print("%d.%d"%sys.version_info[:2])')"
SHAREDIR="$APPDIR/usr/share/anonwallet"

if [ ! -x "$APPIMAGETOOL" ]; then
    echo "Downloading appimagetool..."
    mkdir -p "$TOOLS"
    curl -fsSL -o "$APPIMAGETOOL" \
        https://github.com/AppImage/appimagetool/releases/download/continuous/appimagetool-x86_64.AppImage
    chmod +x "$APPIMAGETOOL"
fi

rm -rf "$APPDIR"
mkdir -p "$APPDIR/usr/bin" "$LIBDIR" "$APPDIR/usr/lib/python${PYVER}" \
    "$APPDIR/usr/lib/python3/dist-packages" "$LIBDIR/girepository-1.0" \
    "$APPDIR/usr/share/glib-2.0/schemas" "$SHAREDIR" \
    "$APPDIR/usr/share/icons/hicolor/256x256/apps" \
    "$APPDIR/usr/share/icons/hicolor/scalable/apps" "$DIST"

echo "==> Python runtime"
cp "/usr/bin/python${PYVER}" "$APPDIR/usr/bin/python3"
cp -a "/usr/lib/python${PYVER}/." "$APPDIR/usr/lib/python${PYVER}/"
rm -rf "$APPDIR/usr/lib/python${PYVER}/"{test,tests,idlelib,tkinter,turtledemo,ensurepip,venv,lib2to3,site-packages,dist-packages}
rm -f "$APPDIR"/usr/lib/python${PYVER}/lib-dynload/_tkinter*.so
find "$APPDIR/usr/lib/python${PYVER}" -name '__pycache__' -type d -prune -exec rm -rf {} +

cp -a /usr/lib/python3/dist-packages/gi "$APPDIR/usr/lib/python3/dist-packages/"
if [ -d /usr/lib/python3/dist-packages/cairo ]; then
    cp -a /usr/lib/python3/dist-packages/cairo "$APPDIR/usr/lib/python3/dist-packages/"
fi
if [ -d /usr/lib/python3/dist-packages/cryptography ]; then
    cp -a /usr/lib/python3/dist-packages/cryptography "$APPDIR/usr/lib/python3/dist-packages/"
fi
# cryptography's Rust bindings need the cffi backend module at import time.
for f in /usr/lib/python3/dist-packages/_cffi_backend*.so; do
    [ -f "$f" ] && cp -a "$f" "$APPDIR/usr/lib/python3/dist-packages/"
done
if [ -d /usr/lib/python3/dist-packages/cffi ]; then
    cp -a /usr/lib/python3/dist-packages/cffi "$APPDIR/usr/lib/python3/dist-packages/"
elif [ -d "$HOME/.local/lib/python${PYVER}/site-packages/cffi" ]; then
    cp -a "$HOME/.local/lib/python${PYVER}/site-packages/cffi" "$APPDIR/usr/lib/python3/dist-packages/"
fi
find "$APPDIR/usr/lib/python3/dist-packages" -name '__pycache__' -type d -prune -exec rm -rf {} +

echo "==> Typelibs and schemas"
cp -a "$SYS_LIBDIR"/girepository-1.0/*.typelib "$LIBDIR/girepository-1.0/"
cp /usr/share/glib-2.0/schemas/gschemas.compiled "$APPDIR/usr/share/glib-2.0/schemas/"

echo "==> GTK and gpgv"
for lib in libgtk-3.so.0 libgdk-3.so.0 libgdk_pixbuf-2.0.so.0; do
    cp -L "$SYS_LIBDIR/$lib" "$LIBDIR/$lib"
done
cp /usr/bin/gpgv "$APPDIR/usr/bin/gpgv"
cp /usr/bin/tor "$APPDIR/usr/bin/tor"
cp /usr/bin/bwrap "$APPDIR/usr/bin/bwrap"
chmod 0755 "$APPDIR/usr/bin/python3" "$APPDIR/usr/bin/gpgv" "$APPDIR/usr/bin/tor" "$APPDIR/usr/bin/bwrap"

echo "==> Application files"
cp -a anonwallet vendor "$SHAREDIR/"
find "$SHAREDIR" -name '__pycache__' -type d -prune -exec rm -rf {} +
cp packaging/binaryfate.gpg "$SHAREDIR/binaryfate.gpg"

echo "==> Resolving shared libraries"
EXCLUDE_RE='^(linux-vdso\.so|ld-linux|libc\.so|libm\.so|libpthread\.so|libdl\.so|librt\.so|libresolv\.so|libutil\.so|libnsl\.so|libanl\.so|libnss_)'
declare -A seen=()
collect() {
    local file="$1" line path base
    while IFS= read -r line; do
        path="$(awk '{for(i=1;i<=NF;i++) if($i=="=>"){print $(i+1); exit}}' <<<"$line")"
        if [ -z "$path" ] || [ "$path" = "not" ] || [ ! -e "$path" ]; then
            continue
        fi
        base="$(basename "$path")"
        if [[ "$base" =~ $EXCLUDE_RE ]]; then continue; fi
        if [ -n "${seen[$base]:-}" ]; then continue; fi
        if [ -e "$LIBDIR/$base" ]; then
            seen[$base]=1
            continue
        fi
        cp -L "$path" "$LIBDIR/$base"
        seen[$base]=1
    done < <(ldd "$file" 2>/dev/null || true)
}
while :; do
    before="$(find "$LIBDIR" -maxdepth 1 -type f | wc -l)"
    while IFS= read -r -d '' f; do
        if [ "$(od -An -tx1 -N4 "$f" 2>/dev/null | tr -d ' \n')" = "7f454c46" ]; then
            collect "$f"
        fi
    done < <(find "$APPDIR" -type f -print0)
    after="$(find "$LIBDIR" -maxdepth 1 -type f | wc -l)"
    [ "$before" = "$after" ] && break
done

echo "==> Desktop file, icon and launcher"
sed 's|@EXEC@|AppRun|' packaging/anonwallet.desktop.in > "$APPDIR/anonwallet.desktop"
python3 - "$ROOT/packaging/anonwallet.svg" "$APPDIR/anonwallet.png" <<'PY'
import sys
import gi
gi.require_version("GdkPixbuf", "2.0")
from gi.repository import GdkPixbuf
pixbuf = GdkPixbuf.Pixbuf.new_from_file_at_scale(sys.argv[1], 256, 256, True)
pixbuf.savev(sys.argv[2], "png", [], [])
PY
cp "$APPDIR/anonwallet.png" "$APPDIR/usr/share/icons/hicolor/256x256/apps/anonwallet.png"
cp packaging/anonwallet.svg "$APPDIR/usr/share/icons/hicolor/scalable/apps/anonwallet.svg"

cat > "$APPDIR/AppRun" <<'EOF'
#!/bin/sh
set -e
HERE="$(dirname "$(readlink -f "$0")")"
export PATH="$HERE/usr/bin:$PATH"
export LD_LIBRARY_PATH="$HERE/usr/lib/x86_64-linux-gnu:$HERE/usr/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
export PYTHONHOME="$HERE/usr"
export PYTHONNOUSERSITE=1
export PYTHONPATH="$HERE/usr/share/anonwallet:$HERE/usr/share/anonwallet/vendor:$HERE/usr/lib/python3/dist-packages:$HERE/usr/lib/python3.12/site-packages"
export GI_TYPELIB_PATH="$HERE/usr/lib/x86_64-linux-gnu/girepository-1.0"
export GSETTINGS_SCHEMA_DIR="$HERE/usr/share/glib-2.0/schemas"
export XDG_DATA_DIRS="$HERE/usr/share:${XDG_DATA_DIRS:-/usr/local/share:/usr/share}"
export ANONWALLET_GPGV_KEYRING="$HERE/usr/share/anonwallet/binaryfate.gpg"
exec "$HERE/usr/bin/python3" -s -m anonwallet "$@"
EOF
chmod 0755 "$APPDIR/AppRun"

echo "==> Building AppImage"
OUT="$DIST/AnonWallet-${VERSION}-${ARCH}.AppImage"
rm -f "$OUT"
ARCH="$ARCH" APPIMAGE_EXTRACT_AND_RUN=1 "$APPIMAGETOOL" "$APPDIR" "$OUT"
echo "Built $OUT ($(du -h "$OUT" | cut -f1))"
