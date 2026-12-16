import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("release_notes", ROOT / "scripts" / "release_notes.py")
release_notes = importlib.util.module_from_spec(spec)
spec.loader.exec_module(release_notes)

CHANGELOG = """# Changelog

Intro.

## Unreleased

- Coming soon.

## 0.10.0 (January 2027)

- **New.** Something.

- Another.

## 0.1.0 (November 2026)

First release.
"""


def test_entry_is_the_section_body():
    assert release_notes.changelog_entry(CHANGELOG, "0.10.0") == "- **New.** Something.\n\n- Another.\n"
    assert release_notes.changelog_entry(CHANGELOG, "0.1.0") == "First release.\n"


def test_missing_or_partial_version_is_refused():
    with pytest.raises(ValueError, match="no \"## 0.2.0\""):
        release_notes.changelog_entry(CHANGELOG, "0.2.0")
    with pytest.raises(ValueError):
        release_notes.changelog_entry(CHANGELOG, "0.10")  # not a prefix match


def write_project(root: Path, pyproject: str, init: str) -> None:
    (root / "src" / "churchrota").mkdir(parents=True)
    (root / "pyproject.toml").write_text(f'[project]\nname = "x"\nversion = "{pyproject}"\n')
    (root / "src" / "churchrota" / "__init__.py").write_text(f'__version__ = "{init}"\n')


def test_versions_must_agree(tmp_path):
    write_project(tmp_path, "0.4.0", "0.4.0")
    release_notes.check_versions(tmp_path, "0.4.0")
    with pytest.raises(ValueError, match="pyproject.toml has 0.4.0 and src/churchrota/__init__.py has 0.4.0"):
        release_notes.check_versions(tmp_path, "0.5.0")


def test_mismatched_init_is_named(tmp_path):
    write_project(tmp_path, "0.4.0", "0.3.1")
    with pytest.raises(ValueError, match=r"__init__.py has 0.3.1$"):
        release_notes.check_versions(tmp_path, "0.4.0")


def test_this_repository_versions_agree():
    version = release_notes.tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["version"]
    release_notes.check_versions(ROOT, version)
