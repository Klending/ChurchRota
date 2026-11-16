"""Where the app keeps its files (source vs packaged), and the packaged app's self-test."""

from __future__ import annotations

import io
import sys
from pathlib import Path

import pytest

from churchrota import desktop, gform, paths
from churchrota.gform import GoogleError, GoogleForms, find_client_file


@pytest.fixture
def frozen(monkeypatch, tmp_path):
    """Pretend to be the packaged app, with a bundle folder and a per-user folder in tmp_path."""
    bundle = tmp_path / "bundle"
    user = tmp_path / "user"
    bundle.mkdir()
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(bundle), raising=False)
    monkeypatch.setattr(paths, "user_data_dir", lambda: user)
    return bundle, user


def test_from_source_everything_is_in_the_project_folder():
    root = Path(__file__).resolve().parents[1]
    assert not paths.is_frozen()
    assert paths.settings_dir() == root
    assert paths.client_file_dirs() == [root]
    assert paths.example_dir() == root / "example"
    g = GoogleForms()
    assert g.settings.path == root / gform.SETTINGS_NAME
    assert g.client_folders == [root]


def test_packaged_settings_go_in_the_user_folder(frozen):
    bundle, user = frozen
    assert paths.settings_dir() == user
    assert paths.example_dir() == bundle / "example"
    g = GoogleForms()
    assert g.settings.path == user / gform.SETTINGS_NAME
    g.settings.set_login({"token": "t"}, "a@example.org")  # the folder is made on first save
    assert (user / gform.SETTINGS_NAME).is_file()


def test_packaged_client_file_user_folder_first_then_bundle(frozen):
    bundle, user = frozen
    with pytest.raises(GoogleError, match="No Google OAuth client file found in .*user"):
        GoogleForms().client_file()
    (bundle / "client_secret_bundled.json").write_text("{}")
    assert GoogleForms().client_file() == bundle / "client_secret_bundled.json"
    user.mkdir()
    (user / "google_client.json").write_text("{}")
    assert GoogleForms().client_file() == user / "google_client.json"


def test_explicit_folder_is_used_for_the_client_file_too(frozen, tmp_path):
    (tmp_path / "google_client.json").write_text("{}")
    assert GoogleForms(folder=tmp_path).client_file() == tmp_path / "google_client.json"


def test_find_client_file_searches_folders_in_order(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir(), b.mkdir()
    (b / "client_secret_b.json").write_text("{}")
    assert find_client_file([a, b]).parent == b
    (a / "client_secret_1.json").write_text("{}")
    (a / "client_secret_2.json").write_text("{}")
    with pytest.raises(GoogleError, match="Several"):
        find_client_file([a, b])


@pytest.mark.parametrize("platform, env, expected", [
    ("win32", {"APPDATA": "/x/Roaming"}, Path("/x/Roaming/ChurchRota")),
    ("darwin", {}, Path.home() / "Library/Application Support/ChurchRota"),
    ("linux", {"XDG_CONFIG_HOME": "/x/config"}, Path("/x/config/churchrota")),
    ("linux", {}, Path.home() / ".config/churchrota"),
])
def test_user_data_dir_per_platform(monkeypatch, platform, env, expected):
    monkeypatch.setattr(sys, "platform", platform)
    for name in ("APPDATA", "XDG_CONFIG_HOME"):
        monkeypatch.delenv(name, raising=False)
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    assert paths.user_data_dir() == expected


def test_redirect_output_to_a_log_file_without_a_console(monkeypatch, tmp_path):
    monkeypatch.setattr(desktop, "user_data_dir", lambda: tmp_path / "user")
    monkeypatch.setattr(sys, "stdout", io.StringIO())
    monkeypatch.setattr(sys, "stderr", io.StringIO())
    assert desktop.redirect_output() is None  # a console: left alone
    monkeypatch.setattr(sys, "stdout", None)
    monkeypatch.setattr(sys, "stderr", None)
    log = desktop.redirect_output()
    assert log == tmp_path / "user" / desktop.LOG_NAME
    print("hello")
    sys.stdout.flush()
    assert "hello" in log.read_text(encoding="utf-8")
    sys.stdout.close()


def test_self_test_solves_the_example():
    out = io.StringIO()
    assert desktop.self_test(out) == 0, out.getvalue()
    text = out.getvalue()
    assert "Example solve:" in text and "0 hard violations" in text
    assert "Self-test passed" in text


def test_self_test_flag_exits_without_opening_a_window(monkeypatch):
    monkeypatch.setattr(desktop, "self_test", lambda out=None: 0)
    monkeypatch.setattr(desktop, "native_available", lambda: pytest.fail("no window wanted"))
    assert desktop.main(["--self-test"]) == 0


class FakeTerminalOut(io.StringIO):
    def __init__(self, tty: bool):
        super().__init__()
        self.tty = tty

    def isatty(self) -> bool:
        return self.tty


@pytest.mark.parametrize("platform, frozen_app, tty, console", [
    ("darwin", True, False, False),  # a Mac app opened from the Finder: output leads nowhere
    ("darwin", True, True, True),  # the Mac app run from Terminal (as the build script does)
    ("darwin", False, False, True),  # from source: left alone
    ("win32", True, False, True),  # Windows: only missing streams count
])
def test_has_console(monkeypatch, platform, frozen_app, tty, console):
    monkeypatch.setattr(sys, "platform", platform)
    monkeypatch.setattr(sys, "frozen", frozen_app, raising=False)
    monkeypatch.setattr(sys, "stdout", FakeTerminalOut(tty))
    monkeypatch.setattr(sys, "stderr", FakeTerminalOut(tty))
    assert desktop.has_console() is console


def test_mac_app_from_the_finder_logs_to_the_user_folder(monkeypatch, tmp_path):
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(desktop, "user_data_dir", lambda: tmp_path / "user")
    monkeypatch.setattr(sys, "stdout", FakeTerminalOut(False))
    monkeypatch.setattr(sys, "stderr", FakeTerminalOut(False))
    log = desktop.redirect_output()
    assert log == tmp_path / "user" / desktop.LOG_NAME
    print("hello")
    sys.stdout.flush()
    assert "hello" in log.read_text(encoding="utf-8")
    sys.stdout.close()


def test_no_webview2_check_off_windows(monkeypatch):
    for platform in ("darwin", "linux"):
        monkeypatch.setattr(sys, "platform", platform)
        assert desktop.webview2_installed()


@pytest.mark.parametrize("native, platform, wanted", [
    (True, "darwin", True), (True, "win32", False), (False, "darwin", False), (False, "linux", False),
])
def test_save_dialog_only_in_the_mac_window(native, platform, wanted):
    from churchrota.gui import app as gui_app
    assert gui_app.save_dialog_wanted(native, platform) is wanted


class FakeWindow:
    def __init__(self, answer):
        self.answer = answer
        self.calls = []

    async def create_file_dialog(self, dialog_type, **kwargs):
        self.calls.append((dialog_type, kwargs))
        return self.answer


@pytest.fixture
def mac_window(monkeypatch):
    from nicegui import app

    from churchrota.gui import app as gui_app

    def use(answer) -> FakeWindow:
        window = FakeWindow(answer)
        monkeypatch.setattr(gui_app, "SAVE_WITH_DIALOG", True)
        monkeypatch.setattr(app.native, "main_window", window, raising=False)
        return window
    return use


def test_save_file_in_the_mac_window_writes_the_chosen_file(mac_window, tmp_path):
    import asyncio

    from churchrota.gui.app import FILE_DIALOG_SAVE, save_file
    target = tmp_path / "my rota.csv"
    for answer in (str(target), (str(target),)):  # pywebview versions return a path or a tuple
        target.unlink(missing_ok=True)
        window = mac_window(answer)
        assert asyncio.run(save_file(b"a,b\n", "rota.csv")) == target
        assert target.read_bytes() == b"a,b\n"
        assert window.calls == [(FILE_DIALOG_SAVE, {"save_filename": "rota.csv"})]


def test_save_file_cancelled_in_the_mac_window(mac_window):
    import asyncio

    from churchrota.gui.app import save_file
    for answer in (None, "", ()):
        mac_window(answer)
        assert asyncio.run(save_file(b"x", "rota.csv")) is False


def test_save_dialog_constant_matches_pywebview():
    webview = pytest.importorskip("webview")
    expected = webview.FileDialog.SAVE if hasattr(webview, "FileDialog") else webview.SAVE_DIALOG
    from churchrota.gui.app import FILE_DIALOG_SAVE
    assert FILE_DIALOG_SAVE == expected
