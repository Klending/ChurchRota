# Packaging

Builds Church Rota as an ordinary desktop program. See "Building the installer" in the main README for how to use it.

- `churchrota_app.py`: PyInstaller's entry script. It runs `churchrota.desktop.main()`, which opens the GUI in a native window (pywebview), or in the browser if that isn't possible, and has a `--self-test` mode.
- `ChurchRota.spec`: the PyInstaller spec (a folder build, not one file: it starts faster and trips antivirus less). It bundles NiceGUI's static files, OR-Tools, pywebview, Google's API descriptions, the example data and the church's Google client file if one is in the project folder. An icon is used if `ChurchRota.ico` (Windows) or `ChurchRota.icns` (Mac) is added here.
- `windows/build.bat`: builds on a Windows PC: build environment, PyInstaller, self-test, then the installer with Inno Setup if installed.
- `windows/ChurchRota.iss`: the Inno Setup script (per-user install, Start menu shortcut, optional desktop shortcut, uninstaller).
- `windows/build-from-wsl.sh`: runs `build.bat` from WSL via a copy in the Windows temp folder.

## Mac (planned)

The same spec should build a Mac app: run PyInstaller on a Mac (Apple silicon and Intel need separate builds, or a universal2 Python), add a `BUNDLE(...)` step to the spec to make `Church Rota.app`, and wrap it in a `.dmg` (for example with `hdiutil create`). On a Mac, pywebview uses the system's WebKit, so nothing extra is needed, and the settings go in `~/Library/Application Support/ChurchRota` (already handled by `churchrota.paths`). It won't be signed or notarised either, so the first time, users open it, then go to **System Settings > Privacy & Security** and press **Open Anyway** once.
