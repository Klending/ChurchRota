"""The packaged app's entry point: the GUI in a window of its own.

This is a front end, like ``cli.py``: the packaged program built by
``packaging/ChurchRota.spec`` (``ChurchRota.exe`` on Windows, ``Church Rota.app``
on a Mac) runs ``main()``. It opens the GUI in a native window (pywebview, which
uses WebView2 on Windows and the system's WebKit on a Mac), or in the browser
if that isn't possible. Closing the window
stops the app. In the browser, the app stops shortly after its last tab
is closed, as a packaged app has no console to press Ctrl+C in.

``--self-test`` checks the packaged app without opening anything: it imports
the libraries the app needs, solves the bundled example data and exits
0 if all is well. The build script runs it on the freshly built program.
"""

from __future__ import annotations

import argparse
import sys
import traceback
from pathlib import Path

from . import __version__
from .paths import client_file_dirs, example_dir, is_frozen, settings_dir, user_data_dir

LOG_NAME = "churchrota.log"
WEBVIEW2_ID = "{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"  # the WebView2 runtime's EdgeUpdate client ID


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="ChurchRota", description="Church Rota in a window of its own.")
    parser.add_argument("--self-test", action="store_true",
                        help="check the app can run (imports, example solve), then exit without opening a window")
    parser.add_argument("--browser", action="store_true", help="open in the web browser instead of a window")
    parser.add_argument("--log", type=Path, default=None,
                        help=f"write output to this file (default when there is no console: {LOG_NAME} "
                             "in the settings folder)")
    parser.add_argument("--port", type=int, default=None, help="port for the local server (default: first free from 8080)")
    return parser


def has_console() -> bool:
    """Whether output can be seen: not in a windowed packaged app.

    On Windows such an app has no ``sys.stdout``/``sys.stderr`` at all. A Mac app
    opened from the Finder has them, but they lead nowhere (not to a terminal).
    """
    if sys.stdout is None or sys.stderr is None:
        return False
    if sys.platform == "darwin" and is_frozen():
        try:
            return sys.stdout.isatty()
        except (AttributeError, ValueError):
            return False
    return True


def redirect_output(log: Path | None = None) -> Path | None:
    """Send output to ``log``, or to a log file when there is no console (a windowed packaged app).

    Without this, anything writing to ``sys.stdout``/``sys.stderr`` (uvicorn's logging,
    for one) fails on Windows, because they are ``None``, and on a Mac it would be lost.
    Returns the log file, if one was opened.
    """
    if log is None:
        if has_console():
            return None
        log = user_data_dir() / LOG_NAME
    try:
        log.parent.mkdir(parents=True, exist_ok=True)
        stream = open(log, "w", encoding="utf-8", buffering=1)  # noqa: SIM115 - open for the app's lifetime
    except OSError:
        if sys.stdout is not None and sys.stderr is not None:
            return None
        import os
        stream = open(os.devnull, "w", encoding="utf-8")  # noqa: SIM115
        log = None
    if sys.stdout is None or log is not None:
        sys.stdout = stream
    if sys.stderr is None or log is not None:
        sys.stderr = stream
    return log


def webview2_installed() -> bool:
    """On Windows, whether the WebView2 runtime is installed (it comes with Windows 10/11 nowadays)."""
    if sys.platform != "win32":
        return True
    import winreg

    keys = (
        (winreg.HKEY_LOCAL_MACHINE, rf"SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{WEBVIEW2_ID}"),
        (winreg.HKEY_LOCAL_MACHINE, rf"SOFTWARE\Microsoft\EdgeUpdate\Clients\{WEBVIEW2_ID}"),
        (winreg.HKEY_CURRENT_USER, rf"Software\Microsoft\EdgeUpdate\Clients\{WEBVIEW2_ID}"),
    )
    for root, key in keys:
        try:
            with winreg.OpenKey(root, key) as k:
                version, _ = winreg.QueryValueEx(k, "pv")
        except OSError:
            continue
        if version and version != "0.0.0.0":
            return True
    return False


def native_available() -> tuple[bool, str]:
    """Whether a native window can be opened, and if not, why."""
    try:
        import webview  # noqa: F401
    except Exception as e:  # noqa: BLE001 - any import failure means no window
        return False, f"pywebview isn't available ({e})"
    if not webview2_installed():
        return False, "the Microsoft Edge WebView2 runtime isn't installed"
    return True, ""


def quit_when_last_tab_closes(grace: float = 20.0) -> None:
    """Stop the app when no browser tab has been connected for ``grace`` seconds."""
    import asyncio

    from nicegui import Client, app

    async def check() -> None:
        await asyncio.sleep(grace)
        if not any(c.has_socket_connection for c in Client.instances.values()):
            print("No Church Rota tab is open any more: stopping.")
            app.shutdown()

    app.on_disconnect(check)


def self_test(out=None) -> int:
    """Check the app can run, without opening a window. Returns the exit code."""
    out = out or sys.stdout

    def say(text: str) -> None:
        print(text, file=out, flush=True)

    say(f"Church Rota {__version__} self-test (packaged: {is_frozen()})")
    try:
        import google.oauth2.credentials  # noqa: F401
        import google_auth_oauthlib.flow  # noqa: F401
        import nicegui
        from google.auth.credentials import AnonymousCredentials
        from googleapiclient.discovery import build
        from ortools.sat.python import cp_model  # noqa: F401

        from .constraints import check_rota, fill_counts
        from .gui import app as _gui_app  # noqa: F401 - the GUI must import
        from .solver import solve
        from .validation import load_problem

        say(f"NiceGUI {nicegui.__version__}: ok")
        build("forms", "v1", credentials=AnonymousCredentials(), cache_discovery=False)  # bundled API description
        build("sheets", "v4", credentials=AnonymousCredentials(), cache_discovery=False)
        build("drive", "v3", credentials=AnonymousCredentials(), cache_discovery=False)
        say("Google Forms, Sheets and Drive API descriptions: ok")
        ok, why = native_available()
        if is_frozen() and not ok and "pywebview" in why:
            say(f"FAILED: {why}")
            return 1
        say("Native window: " + ("available" if ok else f"not available, would use the browser: {why}"))

        ex = example_dir()
        problem = load_problem(ex / "template.csv", ex / "teams.csv", ex / "unavailability.csv")
        result = solve(problem, time_limit=10, workers=2)
        hard = [v for v in check_rota(problem, result.rota) if v.hard]
        counts = fill_counts(problem, result.rota)
        say(f"Example solve: {counts.required_filled} of {counts.required_total} required slots filled, "
            f"{len(hard)} hard violations")
        if hard:
            say("FAILED: the example rota breaks hard constraints")
            return 1
    except Exception:  # noqa: BLE001 - report anything that goes wrong
        say("FAILED:\n" + traceback.format_exc())
        return 1

    say(f"Settings folder: {settings_dir()}")
    from .gform import GoogleError, find_client_file
    try:
        say(f"Google client file: {find_client_file(client_file_dirs()).name}")
    except GoogleError:
        say("Google client file: none (Google Form features will say so)")
    say("Self-test passed")
    return 0


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    log = redirect_output(args.log)
    if args.self_test:
        return self_test()

    native = False
    if not args.browser:
        native, why = native_available()
        if not native:
            print(f"Opening in the browser instead of a window: {why}")
    if log:
        print(f"Log file: {log}")

    from .gui.app import start  # imported here so --self-test failures are reported, not raised

    if not native:
        quit_when_last_tab_closes()
    start(port=args.port, native=native)
    return 0
