"""Data models for templates, teams lists, unavailability data and rotas.

Names of people, teams, roles and week types are matched after trimming
whitespace and ignoring case (see ``example/README.md``). ``norm`` gives the
key used for matching; the original spelling is kept for display.
"""

from __future__ import annotations

import enum
from dataclasses import dataclass, field
from datetime import date


def norm(text: str | None) -> str:
    """Matching key for a name: surrounding whitespace removed, case ignored."""
    return (text or "").strip().casefold()


RoleKey = tuple[str, str]  # (normalised team, normalised role)


class Rule(enum.Enum):
    TEAM_FREQUENCY = "TEAM_FREQUENCY"
    ROLE_FREQUENCY = "ROLE_FREQUENCY"
    TOTAL_FREQUENCY = "TOTAL_FREQUENCY"
    CONSECUTIVE = "CONSECUTIVE"
    PAIRING = "PAIRING"


class Strength(enum.Enum):
    HARD = "HARD"
    SOFT = "SOFT"


class LinkType(enum.Enum):
    SAME = "SAME"
    OPPOSITE = "OPPOSITE"


@dataclass(frozen=True)
class RoleDef:
    team: str
    role: str
    min_people: int
    max_people: int
    line: int | None = field(default=None, compare=False)  # file row, when read from a CSV

    @property
    def key(self) -> RoleKey:
        return (norm(self.team), norm(self.role))

    @property
    def label(self) -> str:
        return f"{self.team} / {self.role}"

    @property
    def manual(self) -> bool:
        """A role needing 0 people: it has one rota row, filled only by hand, never by the solver."""
        return self.max_people == 0

    @property
    def slots(self) -> int:
        """Rows the role has in the rota."""
        return max(1, self.max_people)


@dataclass(frozen=True)
class WeekTypeOff:
    """One thing switched off by a week type: a whole team (role is None) or one role."""

    team: str
    role: str | None
    line: int | None = field(default=None, compare=False)  # file row, when read from a CSV


@dataclass(frozen=True)
class ConstraintDef:
    """A CONSTRAINT row of the template."""

    rule: Rule
    team: str | None
    role: str | None
    per_weeks: int | None
    strength: Strength
    weight: int
    enabled: bool = True
    line: int | None = field(default=None, compare=False)  # file row, when read from a CSV


@dataclass(frozen=True)
class CombineDef:
    """A COMBINE row: one person may fill both roles of the team in the same week."""

    team: str
    role: str
    with_role: str
    line: int | None = field(default=None, compare=False)  # file row, when read from a CSV

    @property
    def keys(self) -> frozenset[RoleKey]:
        t = norm(self.team)
        return frozenset({(t, norm(self.role)), (t, norm(self.with_role))})


@dataclass
class Template:
    roles: list[RoleDef]
    # normalised week type name -> (display name, things switched off)
    week_types: dict[str, tuple[str, list[WeekTypeOff]]] = field(default_factory=dict)
    constraints: list[ConstraintDef] = field(default_factory=list)
    # Pairs of roles one person may fill in the same week (COMBINE rows).
    combine: list[CombineDef] = field(default_factory=list)
    source: str | None = None  # file it was read from

    def team_names(self) -> list[str]:
        """Team display names in template order."""
        seen: dict[str, str] = {}
        for r in self.roles:
            seen.setdefault(norm(r.team), r.team)
        return list(seen.values())


@dataclass
class Person:
    name: str
    roles: set[RoleKey] = field(default_factory=set)


@dataclass(frozen=True)
class TeamEntry:
    """One row of the teams list, as written."""

    name: str
    team: str
    role: str
    line: int | None = field(default=None, compare=False)  # file row, when read from a CSV


@dataclass
class TeamsList:
    # normalised name -> Person
    people: dict[str, Person] = field(default_factory=dict)
    # Every row as written, including duplicates (for validation).
    entries: list[TeamEntry] = field(default_factory=list)
    source: str | None = None


@dataclass(frozen=True)
class RotaDate:
    date: date
    week_type: str | None = None
    line: int | None = field(default=None, compare=False)  # file row, when read from a CSV


@dataclass
class Response:
    """A PERSON row of the unavailability file."""

    name: str
    unavailable: set[date] = field(default_factory=set)
    linked_with: str | None = None
    link_type: LinkType | None = None
    line: int | None = field(default=None, compare=False)  # file row, when read from a CSV


@dataclass
class Unavailability:
    dates: list[RotaDate]
    # normalised name -> Response
    responses: dict[str, Response] = field(default_factory=dict)
    # Every PERSON row in file order, including repeats (the last one wins in ``responses``).
    person_rows: list[Response] = field(default_factory=list)
    source: str | None = None


OFF = "-"  # rota cell value for a role not needed that week


@dataclass(frozen=True)
class SlotRow:
    team: str
    role: str
    slot: int

    @property
    def role_key(self) -> RoleKey:
        return (norm(self.team), norm(self.role))


@dataclass
class Rota:
    """Grid of rows (team, role, slot) by date. Cells hold a name, "" or OFF."""

    dates: list[date]
    rows: list[SlotRow]
    cells: dict[tuple[int, date], str] = field(default_factory=dict)
    # File line number of each row, when the rota was read from a CSV.
    lines: list[int] = field(default_factory=list)
    source: str | None = None

    def get(self, row: int, d: date) -> str:
        return self.cells.get((row, d), "")

    def filled(self, row: int, d: date) -> bool:
        """Does the cell hold a name (not empty and not ``-``)?"""
        value = self.get(row, d).strip()
        return bool(value) and value != OFF
