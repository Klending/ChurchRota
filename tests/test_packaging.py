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
