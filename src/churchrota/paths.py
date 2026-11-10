"""Where the app keeps its files, run from source or as a packaged program.

From source (``./rota`` or ``rota.bat``), everything lives in the project
folder, as before. In the packaged app (PyInstaller sets ``sys.frozen``),
the program folder may not be writable (it can be under Program Files), so
the settings go in a per-user folder instead, and read-only files bundled
with the app (the example data, maybe a Google client file) are found in
PyInstaller's bundle folder (``sys._MEIPASS``).
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

APP_NAME = "ChurchRota"


def is_frozen() -> bool:
    """True in the packaged app built by PyInstaller."""
    return bool(getattr(sys, "frozen", False))


def project_root() -> Path:
    """The ChurchRota folder when run from source (the package is installed from it in editable mode)."""
    return Path(__file__).resolve().parents[2]


def bundle_dir() -> Path:
    """Read-only files shipped with the app: the bundle folder when packaged, else the project folder."""
    if is_frozen():
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    return project_root()


def user_data_dir() -> Path:
    """A per-user folder for the app's settings (not created here).

    Windows: ``%APPDATA%\\ChurchRota``. macOS: ``~/Library/Application Support/ChurchRota``.
    Others: ``$XDG_CONFIG_HOME/churchrota`` (default ``~/.config/churchrota``).
    """
    if sys.platform == "win32":
        base = os.environ.get("APPDATA")
        return Path(base) / APP_NAME if base else Path.home() / "AppData" / "Roaming" / APP_NAME
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / APP_NAME
    base = os.environ.get("XDG_CONFIG_HOME")
    return (Path(base) if base else Path.home() / ".config") / APP_NAME.lower()


def settings_dir() -> Path:
    """Where the settings file goes: the per-user folder when packaged, else the project folder."""
    return user_data_dir() if is_frozen() else project_root()


def client_file_dirs() -> list[Path]:
    """Folders searched, in order, for the Google OAuth client file.

    Packaged: the per-user folder first (so a church can use its own file), then the bundle.
    From source: the project folder only.
    """
    if is_frozen():
        return [user_data_dir(), bundle_dir()]
    return [project_root()]


def example_dir() -> Path:
    """The example data (bundled with the packaged app)."""
    return bundle_dir() / "example"
