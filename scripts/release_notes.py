"""Print the CHANGELOG.md entry for a release, after checking the version numbers agree.

Used by the release workflow (.github/workflows/release.yml):

    python scripts/release_notes.py 0.4.0 > notes.md

Fails (exit 1, message on stderr) if the version in pyproject.toml or
src/churchrota/__init__.py differs from the one given, or CHANGELOG.md has no
"## <version>" heading.
"""

from __future__ import annotations

import re
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def changelog_entry(text: str, version: str) -> str:
    """The body of the "## <version> ..." section, without its heading."""
    heading = re.compile(rf"^## {re.escape(version)}(\s|$)")
    lines = text.splitlines()
    for i, line in enumerate(lines):
        if heading.match(line):
            body = []
            for rest in lines[i + 1:]:
                if rest.startswith("## "):
                    break
                body.append(rest)
            return "\n".join(body).strip() + "\n"
    raise ValueError(f'CHANGELOG.md has no "## {version}" entry')


def check_versions(root: Path, version: str) -> None:
    pyproject = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
    init = re.search(r'__version__\s*=\s*"([^"]+)"',
                     (root / "src" / "churchrota" / "__init__.py").read_text(encoding="utf-8"))
    found = {"pyproject.toml": pyproject, "src/churchrota/__init__.py": init.group(1) if init else None}
    wrong = [f"{name} has {value}" for name, value in found.items() if value != version]
    if wrong:
        raise ValueError(f"version {version} was asked for, but " + " and ".join(wrong))


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print("usage: release_notes.py VERSION", file=sys.stderr)
        return 2
    version = argv[0].removeprefix("v")
    try:
        check_versions(ROOT, version)
        print(changelog_entry((ROOT / "CHANGELOG.md").read_text(encoding="utf-8"), version), end="")
    except ValueError as e:
        print(f"release_notes.py: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
