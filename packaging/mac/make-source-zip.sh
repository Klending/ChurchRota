#!/usr/bin/env bash
# Zips the project into dist/ChurchRota-source.zip, to copy to a Mac and build there
# with packaging/mac/build.sh. Runs on Linux, WSL or a Mac.
#
# Left out: .git, .venv, .uv, build, dist, caches, your own rotas and data (data/,
# /*.csv, mytest, the legacy example/MasterRota*.csv) and your Google sign-in (.rota_settings.json).
# Included: the church's Google client file (google_client.json or client_secret_*.json),
# because the Mac app bundles it. So keep the zip within your church.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
OUT="$ROOT/dist/ChurchRota-source.zip"
cd "$ROOT"

if [ ! -f google_client.json ] && ! compgen -G "client_secret*.json" >/dev/null; then
    echo "WARNING: no Google client file (google_client.json or client_secret_*.json) in $ROOT." >&2
    echo "The Mac app will be built without it, and Google Form features won't work until" >&2
    echo "each user puts one in ~/Library/Application Support/ChurchRota." >&2
fi

# Every file to zip, as paths relative to the project folder.
list_files() {
    find . \
        \( -path ./.git -o -path ./.venv -o -path ./.uv -o -path ./build -o -path ./dist \
           -o -path ./mytest -o -path ./data -o -name __pycache__ -o -name .pytest_cache -o -name '*.egg-info' \
           -o -name .DS_Store \) -prune \
        -o -type f \
        ! -path './.rota_settings.json*' \
        ! -name '~$*' ! -name '.~lock.*#' ! -name '*.swp' \
        -print | sed 's|^\./||' |
        grep -v -E '^[^/]*\.csv$|^example/MasterRota[^/]*\.csv$' | LC_ALL=C sort
}
# Inside the zip, everything sits in a ChurchRota folder: zip from a temporary folder
# holding a ChurchRota link to the project (zip and Python follow it).
files="$(list_files | sed 's|^|ChurchRota/|')"
STAGE="$(mktemp -d)"
trap 'rm -rf "$STAGE"' EXIT
ln -s "$ROOT" "$STAGE/ChurchRota"

mkdir -p "$ROOT/dist"
rm -f "$OUT"
cd "$STAGE"
if command -v zip >/dev/null 2>&1; then
    # zip keeps each file's permissions, so the scripts stay executable.
    printf '%s\n' "$files" | zip -q -X "$OUT" -@
else
    # No zip (e.g. a bare WSL): Python's zipfile keeps permissions too.
    printf '%s\n' "$files" | python3 -c '
import sys, zipfile
with zipfile.ZipFile(sys.argv[1], "w", zipfile.ZIP_DEFLATED) as z:
    for name in sys.stdin.read().splitlines():
        if name:
            z.write(name, name)
' "$OUT"
fi
echo "Made $OUT ($(printf '%s\n' "$files" | wc -l | tr -d ' ') files)"
echo "It includes the church's Google client file, if there is one: keep it within your church."
echo "On the Mac: double-click it to unzip, then in Terminal run: bash <where it unzipped>/ChurchRota/packaging/mac/build.sh"
