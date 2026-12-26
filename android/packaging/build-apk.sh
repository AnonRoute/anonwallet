#!/usr/bin/env bash
# Build, test, align and sign the AnonWallet Android APK.
#
# Requirements:
#   - JDK 17+ (set JAVA_HOME or have java on PATH)
#   - Android SDK with platform 35 and build-tools 35.0.0
#       set ANDROID_HOME, or sdk.dir in android/local.properties
#   - Gradle 8.11.1 (./gradlew is used by default; set GRADLE to override)
#   - Release keystore (kept OUTSIDE this repository):
#       ANONWALLET_KEYSTORE          default ~/.config/anonwallet-release/android-release.jks
#       ANONWALLET_KEYSTORE_PASS     or a passphrase file (see below)
#       ANONWALLET_KEYSTORE_PASSFILE default <keystore dir>/android-keystore.pass
#       ANONWALLET_KEY_ALIAS         default anonwallet
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

if [ -z "${ANDROID_HOME:-}" ] && [ -f local.properties ]; then
  SDK_DIR="$(sed -n 's/^sdk.dir=//p' local.properties)"
  [ -n "$SDK_DIR" ] && ANDROID_HOME="$SDK_DIR"
fi
ANDROID_HOME="${ANDROID_HOME:-${ANDROID_SDK_ROOT:-$HOME/Android/Sdk}}"
export ANDROID_HOME

if [ -n "${JAVA_HOME:-}" ]; then
  export PATH="$JAVA_HOME/bin:$PATH"
fi
if ! command -v java >/dev/null 2>&1; then
  echo "Java 17+ not found (set JAVA_HOME)" >&2
  exit 1
fi

GRADLE="${GRADLE:-$ROOT/gradlew}"
case "$GRADLE" in
  */*) [ -x "$GRADLE" ] || { echo "Gradle not executable: $GRADLE" >&2; exit 1; } ;;
  *) command -v "$GRADLE" >/dev/null 2>&1 || { echo "Gradle not found: $GRADLE" >&2; exit 1; } ;;
esac

if [ ! -d "$ANDROID_HOME/platforms/android-35" ]; then
  echo "Android SDK platform 35 not found at $ANDROID_HOME (set ANDROID_HOME)" >&2
  exit 1
fi
BUILD_TOOLS="$ANDROID_HOME/build-tools/35.0.0"
if [ ! -x "$BUILD_TOOLS/apksigner" ] || [ ! -x "$BUILD_TOOLS/zipalign" ]; then
  echo "Android build-tools 35.0.0 not found at $BUILD_TOOLS" >&2
  exit 1
fi

VERSION="$(sed -n 's/.*versionName = "\([^"]*\)".*/\1/p' app/build.gradle.kts | head -1)"
[ -n "$VERSION" ] || { echo "Could not read versionName" >&2; exit 1; }

KEYSTORE="${ANONWALLET_KEYSTORE:-$HOME/.config/anonwallet-release/android-release.jks}"
PASSFILE="${ANONWALLET_KEYSTORE_PASSFILE:-$(dirname "$KEYSTORE")/android-keystore.pass}"
KEY_ALIAS="${ANONWALLET_KEY_ALIAS:-anonwallet}"

if [ ! -f "$KEYSTORE" ]; then
  echo "Release keystore not found: $KEYSTORE" >&2
  echo "Set ANONWALLET_KEYSTORE to your offline release keystore (never commit it)." >&2
  exit 1
fi
if [ -n "${ANONWALLET_KEYSTORE_PASS:-}" ]; then
  KS_PASS="env:ANONWALLET_KEYSTORE_PASS"
  export ANONWALLET_KEYSTORE_PASS
elif [ -f "$PASSFILE" ]; then
  KS_PASS="file:$PASSFILE"
else
  echo "Release keystore passphrase not found (set ANONWALLET_KEYSTORE_PASS or ANONWALLET_KEYSTORE_PASSFILE)." >&2
  exit 1
fi

echo "==> Unit tests"
"$GRADLE" :app:testDebugUnitTest --no-daemon -q

echo "==> Building release APK"
"$GRADLE" :app:assembleRelease --no-daemon -q

UNSIGNED="app/build/outputs/apk/release/app-release-unsigned.apk"
[ -f "$UNSIGNED" ] || { echo "Release APK was not built: $UNSIGNED" >&2; exit 1; }

mkdir -p dist
ALIGNED="dist/AnonWallet-$VERSION-aligned.apk"
OUT="dist/AnonWallet-$VERSION-android.apk"

"$BUILD_TOOLS/zipalign" -f -p 4 "$UNSIGNED" "$ALIGNED"
"$BUILD_TOOLS/apksigner" sign \
  --ks "$KEYSTORE" --ks-key-alias "$KEY_ALIAS" \
  --ks-pass "$KS_PASS" \
  --out "$OUT" "$ALIGNED"
rm -f "$ALIGNED" "$OUT.idsig"
"$BUILD_TOOLS/apksigner" verify --print-certs "$OUT" | head -6

echo "Built: $ROOT/$OUT"
ls -lh "$OUT"
