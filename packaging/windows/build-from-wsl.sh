#!/usr/bin/env bash
# Builds the Windows installer from WSL, using Windows through WSL interop.
#
# Windows tools can't build from the WSL filesystem, so this copies the project
# (without .venv, build outputs, or your real data in data/) to a Windows temp
# folder, runs packaging/windows/build.bat there, and copies dist/ back into this
# project's dist/. The copy includes the Google client file, if there is one.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
command -v cmd.exe >/dev/null || { echo "Windows interop (cmd.exe) isn't available." >&2; exit 1; }
WIN_LOCAL="$(cd /mnt/c && cmd.exe /c 'echo %LOCALAPPDATA%' | tr -d '\r')"
WORK="$(wslpath "$WIN_LOCAL")/Temp/churchrota-build"
mkdir -p "$WORK"
echo "Copying the project to $WORK ..."
rsync -a --delete \
    --exclude .git --exclude .venv --exclude /.uv --exclude .pytest_cache --exclude __pycache__ \
    --exclude '*.egg-info' --exclude /build --exclude /dist --exclude 'example/MasterRota*.csv' \
    --exclude .rota_settings.json --exclude '/*.csv' --exclude /data --exclude mytest \
    "$ROOT/" "$WORK/"
# .uv isn't copied (it holds Linux binaries): build.bat downloads a Windows uv into the
# copy's .uv, which rsync leaves alone on later runs, as do build/ and dist/.

cd "$WORK"
status=0
ROTA_BUILD_NOPAUSE=1 WSLENV="ROTA_BUILD_NOPAUSE${WSLENV:+:$WSLENV}" cmd.exe /c 'packaging\windows\build.bat' || status=$?
if [ -d "$WORK/dist" ]; then
    mkdir -p "$ROOT/dist"
    rsync -a --delete "$WORK/dist/" "$ROOT/dist/"
    echo "Copied the results to $ROOT/dist"
fi
exit $status
