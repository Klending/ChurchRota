#!/usr/bin/env bash
# Builds the Church Rota Mac app and disk image (.dmg) on this Mac.
#
# Run it from Terminal, from any folder:
#     bash packaging/mac/build.sh
# It:
#   1. finds uv (as the rota launcher does: in .uv/ or on PATH, downloading it if needed),
#   2. makes a throwaway build environment in build/venv with Python 3.13,
#   3. installs Church Rota with its build tools (PyInstaller, pywebview and pyobjc),
#   4. builds "dist/Church Rota.app" with PyInstaller,
#   5. signs it ad hoc (no Apple developer account) and checks the signature,
#   6. runs the built app's self-test,
#   7. makes dist/ChurchRota-<version>-<arch>.dmg with hdiutil.
#
# Needs only what comes with macOS (curl, codesign, hdiutil, ditto): no Homebrew, Xcode
# or Command Line Tools. The app runs on Macs of the kind it is built on: build on an
# Apple silicon Mac for Apple silicon (arm64), on an Intel Mac for Intel (x86_64).
#
# The Google client file (google_client.json or client_secret_*.json in the project
# folder) is bundled into the app, so only share the .dmg with people who may use that
# Google project. The public releases on GitHub are built by
# .github/workflows/release.yml with this script.
# build/ and dist/ are git-ignored.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT"
UVDIR="$ROOT/.uv"
BUILD="$ROOT/build"
BVENV="$BUILD/venv"
BPY="$BVENV/bin/python"
DIST="$ROOT/dist"
APP_NAME="Church Rota"
APP="$DIST/$APP_NAME.app"
EXE="$APP/Contents/MacOS/ChurchRota"
# Python for the build: within PY_RANGE of the launchers, with wheels for all dependencies.
BUILD_PYTHON="3.13"
export UV_PYTHON_INSTALL_DIR="$UVDIR/python"

fail() {
    echo >&2
    echo "The build failed: $*" >&2
    exit 1
}
trap 'fail "a command went wrong (see above)."' ERR

[ "$(uname -s)" = "Darwin" ] || fail "this script builds the Mac app, so it must run on a Mac."
ARCH="$(uname -m)"  # arm64 (Apple silicon) or x86_64 (Intel)

# --- uv: the same steps as the rota launcher ---
find_uv() {
    if [ -x "$UVDIR/bin/uv" ] && "$UVDIR/bin/uv" --version >/dev/null 2>&1; then
        echo "$UVDIR/bin/uv"
    elif command -v uv >/dev/null 2>&1; then
        command -v uv
    else
        return 1
    fi
}

download_uv() {
    echo "Downloading uv (used to set up Python) into $UVDIR ..."
    rm -rf "$UVDIR/bin"  # a uv for another system (e.g. copied from Linux) won't run here
    mkdir -p "$UVDIR/bin"
    # The official installer, told to install into .uv/bin and not to touch shell profiles or PATH.
    curl -LsSf https://astral.sh/uv/install.sh | UV_UNMANAGED_INSTALL="$UVDIR/bin" sh
}

if ! UV="$(find_uv)"; then
    download_uv || fail "couldn't download uv. Check the internet connection, or install uv: https://docs.astral.sh/uv/getting-started/installation/"
    UV="$(find_uv)" || fail "uv was downloaded but doesn't run."
fi
echo "Using uv: $UV"

echo "[1/6] Making a fresh build environment in $BVENV ..."
rm -rf "$BVENV"
"$UV" venv --quiet --python "$BUILD_PYTHON" "$BVENV"

echo "[2/6] Installing Church Rota and the build tools (a few minutes the first time) ..."
"$UV" pip install --quiet --python "$BPY" "$ROOT[build]"
VERSION="$("$BPY" -c 'import tomllib, sys; print(tomllib.load(open(sys.argv[1], "rb"))["project"]["version"])' "$ROOT/pyproject.toml")"
[ -n "$VERSION" ] || fail "couldn't read the version from pyproject.toml."
echo "    Version $VERSION, for $ARCH Macs"

echo "[3/6] Building the app with PyInstaller ..."
rm -rf "$APP" "$DIST/ChurchRota"
"$BPY" -m PyInstaller --noconfirm --clean --log-level WARN \
    --distpath "$DIST" --workpath "$BUILD/pyinstaller" "$ROOT/packaging/ChurchRota.spec"
[ -x "$EXE" ] || fail "PyInstaller didn't make $EXE."
# The .app is what's shipped; the plain folder next to it is a by-product.
rm -rf "$DIST/ChurchRota"

echo "[4/6] Signing the app ad hoc ..."
# Extended attributes (e.g. quarantine flags from a downloaded zip) make codesign refuse.
xattr -cr "$APP"
codesign --force --deep --sign - "$APP"
codesign --verify --deep --strict "$APP" || fail "the app's signature doesn't verify."
echo "    Signature ok"

echo "[5/6] Running the built app's self-test ..."
SELFTEST_LOG="$BUILD/self-test.log"
rm -f "$SELFTEST_LOG"
status=0
"$EXE" --self-test --log "$SELFTEST_LOG" || status=$?
[ -f "$SELFTEST_LOG" ] && cat "$SELFTEST_LOG"
[ "$status" -eq 0 ] || fail "the self-test failed (exit code $status)."

echo "[6/6] Making the disk image ..."
DMG="$DIST/ChurchRota-$VERSION-$ARCH.dmg"
STAGE="$BUILD/dmg"
rm -rf "$STAGE" "$DMG"
mkdir -p "$STAGE"
ditto "$APP" "$STAGE/$APP_NAME.app"  # ditto keeps the bundle's symlinks and signature intact
ln -s /Applications "$STAGE/Applications"
# hdiutil sometimes fails with "Resource busy" (often on GitHub's Mac runners): try again.
for attempt in 1 2 3; do
    if hdiutil create -quiet -volname "$APP_NAME" -srcfolder "$STAGE" -ov -format UDZO "$DMG"; then
        break
    fi
    [ "$attempt" -lt 3 ] || fail "hdiutil couldn't make the disk image."
    echo "    hdiutil failed, trying again in 10 seconds ..."
    sleep 10
done
rm -rf "$STAGE"

echo
echo "Done: $DMG"
echo "It runs on $( [ "$ARCH" = arm64 ] && echo "Apple silicon" || echo "Intel" ) Macs with macOS 11 or later."
echo "It contains the Google client file from the project folder, if there was one: share it only with people who may use that Google project."
