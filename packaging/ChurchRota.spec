# PyInstaller spec for the packaged Church Rota app (a folder, not one file).
#
# Run it with the build extra installed (pip install ".[build]"), from any folder:
#     python -m PyInstaller --noconfirm packaging/ChurchRota.spec
# packaging/windows/build.bat does this for Windows, packaging/mac/build.sh for a Mac,
# where a BUNDLE step at the end also makes "Church Rota.app".
#
# Bundled besides the code: NiceGUI's static files, OR-Tools' native library,
# pywebview, Google's API descriptions, the example data, and the church's Google
# OAuth client file if one is in the project folder (it is git-ignored, never committed).

import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_all, collect_submodules

ROOT = Path(SPECPATH).resolve().parent  # noqa: F821 - SPECPATH is set by PyInstaller

datas, binaries, hiddenimports = [], [], []
for package, keep in (
    ("nicegui", lambda name: not name.startswith("nicegui.testing")),  # testing needs pytest
    ("ortools", lambda name: True),
    ("webview", lambda name: True),
    ("googleapiclient", lambda name: True),  # includes the discovery documents (forms.v1.json)
):
    d, b, h = collect_all(package, filter_submodules=keep)
    datas += d
    binaries += b
    hiddenimports += h
hiddenimports += collect_submodules("churchrota")

# Example data (used by --self-test, and handy for users). Never the legacy MasterRota files.
for name in ("README.md", "template.csv", "teams.csv", "unavailability.csv", "rota.csv"):
    datas.append((str(ROOT / "example" / name), "example"))

# The church's Google OAuth client file, if there is one: google_client.json, else a single client_secret*.json.
client = ROOT / "google_client.json"
if not client.is_file():
    found = sorted(ROOT.glob("client_secret*.json"))
    client = found[0] if len(found) == 1 else None
    if len(found) > 1:
        print("WARNING: several client_secret*.json files in the project folder; bundling none. "
              "Keep one, or name the one to use google_client.json.")
if client:
    print(f"Bundling the Google client file {client.name}")
    datas.append((str(client), "."))
else:
    print("WARNING: no Google OAuth client file (google_client.json or client_secret*.json) in "
          f"{ROOT}. The app will be built without it, and Google Form features won't work until "
          "each user puts one in their settings folder. See README.md, 'Google Form setup'.")

a = Analysis(  # noqa: F821
    [str(ROOT / "packaging" / "churchrota_app.py")],
    pathex=[str(ROOT / "src")],
    datas=datas,
    binaries=binaries,
    hiddenimports=hiddenimports,
    excludes=["tkinter", "pytest", "matplotlib", "IPython"],
    noarchive=False,
)
pyz = PYZ(a.pure)  # noqa: F821

icon = ROOT / "packaging" / ("ChurchRota.ico" if sys.platform == "win32" else "ChurchRota.icns")

exe = EXE(  # noqa: F821
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="ChurchRota",
    console=False,  # a window of its own, no console
    upx=False,  # UPX-packed files trip antivirus more often
    icon=str(icon) if icon.is_file() else None,
)
coll = COLLECT(  # noqa: F821
    exe,
    a.binaries,
    a.datas,
    upx=False,
    name="ChurchRota",
)

if sys.platform == "darwin":
    import tomllib

    version = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
    app = BUNDLE(  # noqa: F821
        coll,
        name="Church Rota.app",
        icon=str(icon) if icon.is_file() else None,  # None: PyInstaller's default icon
        bundle_identifier="org.churchrota.app",
        version=version,
        info_plist={
            "CFBundleName": "Church Rota",
            "CFBundleDisplayName": "Church Rota",
            "CFBundleShortVersionString": version,
            "CFBundleVersion": version,
            "NSHighResolutionCapable": True,
            # OR-Tools' Apple silicon wheels need macOS 11; its Intel ones say 10.15. 11 for both.
            "LSMinimumSystemVersion": "11.0",
            "NSHumanReadableCopyright": "MIT licence",
        },
    )
