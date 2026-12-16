# Packaging

Builds Church Rota as an ordinary desktop program. See "Building the installer" (Windows) and "Building the Mac installer" in the main README for how to use it.

- `churchrota_app.py`: PyInstaller's entry script. It runs `churchrota.desktop.main()`, which opens the GUI in a native window (pywebview), or in the browser if that isn't possible, and has a `--self-test` mode.
- `ChurchRota.spec`: the PyInstaller spec (a folder build, not one file: it starts faster and trips antivirus less). It bundles NiceGUI's static files, OR-Tools, pywebview, Google's API descriptions, the example data and the church's Google client file if one is in the project folder. An icon is used if `ChurchRota.ico` (Windows) or `ChurchRota.icns` (Mac) is added here.
- `windows/build.bat`: builds on a Windows PC: build environment, PyInstaller, self-test, then the installer with Inno Setup if installed.
- `windows/ChurchRota.iss`: the Inno Setup script (per-user install, Start menu shortcut, optional desktop shortcut, uninstaller).
- `windows/build-from-wsl.sh`: runs `build.bat` from WSL via a copy in the Windows temp folder.
- `mac/build.sh`: builds on a Mac (`bash packaging/mac/build.sh`): build environment, PyInstaller, ad hoc signing, self-test, then `dist/ChurchRota-<version>-<arch>.dmg`.
- `mac/make-source-zip.sh`: zips the project, with the Google client file, into `dist/ChurchRota-source.zip` to copy to a Mac.

## Public releases

`.github/workflows/release.yml` runs `windows/build.bat` (on `windows-latest`, with Inno Setup from Chocolatey) and `mac/build.sh` (on `macos-14` for arm64 and `macos-15-intel` for x86_64) on a `v*` tag push, then publishes a GitHub Release. Before the build, the public Cloud project's client file is written from the `GOOGLE_CLIENT_JSON` secret to `google_client.json`, which the spec bundles as usual. `scripts/release_notes.py` checks that the tag matches both version numbers and takes the notes from `CHANGELOG.md`. Started by hand (`workflow_dispatch`), the workflow only builds and keeps the installers as artifacts. See "Making a release" in the main README.

## Mac

On a Mac the spec adds a `BUNDLE(...)` step that makes `dist/Church Rota.app` (bundle id `org.churchrota.app`, version from `pyproject.toml`, macOS 11 or later, PyInstaller's default icon unless `ChurchRota.icns` is added here). `mac/build.sh` needs only what comes with macOS (`curl`, `codesign`, `hdiutil`, `ditto`): uv and Python 3.13 are downloaded into `.uv`, and PyInstaller needs no Xcode or Command Line Tools. pywebview uses the system's WebKit through pyobjc, which `pywebview` installs on macOS by itself.

- **Architecture:** the app is built for the Mac it's built on (arm64 or x86_64), and the `.dmg` name says which. A universal2 app would need a universal2 Python and universal2 wheels for every native dependency; OR-Tools only publishes separate arm64 and x86_64 wheels, so it would mean merging wheels by hand. Possible later, not worth it now.
- **Signing:** ad hoc only (`codesign --sign -`), no notarisation (that needs Apple's paid developer programme). Users press **Open Anyway** in System Settings > Privacy & Security once.
- **Saving files:** in the Mac window, the Save buttons open the system's save dialog (pywebview's `create_file_dialog`) and write the file directly (`gui.app.save_file`), rather than rely on WKWebView handling NiceGUI's blob-link downloads.
- **Logs:** opened from the Finder, the app writes its output to `~/Library/Application Support/ChurchRota/churchrota.log`; run from Terminal (`"/Applications/Church Rota.app/Contents/MacOS/ChurchRota"`), to the terminal.
