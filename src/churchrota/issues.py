"""Problems found in the input files: errors (stop) and warnings (continue).

An ``Issue`` records the file and row where possible. ``DataError`` carries
one or more error issues, so a front end can report every problem at once
instead of making the user fix them one by one.
"""

from __future__ import annotations

import enum
from dataclasses import dataclass
from pathlib import Path


class Severity(enum.Enum):
    ERROR = "error"
    WARNING = "warning"


@dataclass(frozen=True)
class Issue:
    severity: Severity
    message: str
    file: str | None = None
    line: int | None = None

    @property
    def is_error(self) -> bool:
        return self.severity is Severity.ERROR

    @property
    def where(self) -> str:
        parts = [p for p in (self.file, f"row {self.line}" if self.line is not None else None) if p]
        return ", ".join(parts)

    def __str__(self) -> str:
        return f"{self.where}: {self.message}" if self.where else self.message


def _file(path: str | Path | None) -> str | None:
    return None if path is None else str(path)


def error(message: str, file: str | Path | None = None, line: int | None = None) -> Issue:
    return Issue(Severity.ERROR, message, _file(file), line)


def warning(message: str, file: str | Path | None = None, line: int | None = None) -> Issue:
    return Issue(Severity.WARNING, message, _file(file), line)


class DataError(Exception):
    """One or more input files are invalid. ``issues`` lists every error found."""

    def __init__(self, issues: str | Issue | list[Issue]):
        if isinstance(issues, str):
            issues = [error(issues)]
        elif isinstance(issues, Issue):
            issues = [issues]
        self.issues: list[Issue] = list(issues)
        super().__init__("\n".join(str(i) for i in self.issues))


__all__ = ["DataError", "Issue", "Severity", "error", "warning"]
