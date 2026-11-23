"""The combined rota problem: template + teams list + unavailability.

``Problem`` answers the questions both the solver and the checker ask: which
dates a role is needed on, who is eligible and available, and which pairing
links apply. It also collects warnings about how it combined the files (people and links
it had to ignore). The other checks on the input files are in ``validation``.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from .issues import DataError, Issue, error, warning
from .models import (
    OFF,
    LinkType,
    RoleDef,
    RoleKey,
    Rota,
    SlotRow,
    TeamsList,
    Template,
    Unavailability,
    norm,
)


@dataclass(frozen=True)
class Pair:
    a: str  # normalised person names, a < b
    b: str
    link_type: LinkType


class Problem:
    def __init__(self, template: Template, teams: TeamsList, unavailability: Unavailability):
        self.template = template
        self.teams = teams
        self.unavailability = unavailability
        self.warnings: list[Issue] = []

        self.roles: list[RoleDef] = list(template.roles)
        self.role_by_key: dict[RoleKey, RoleDef] = {r.key: r for r in self.roles}
        self.dates: list[date] = [rd.date for rd in unavailability.dates]
        self.week_type_of: dict[date, str | None] = {
            rd.date: rd.week_type for rd in unavailability.dates
        }

        # Roles switched off on each date by its week type.
        self._off: dict[date, set[RoleKey]] = {}
        for rd in unavailability.dates:
            off: set[RoleKey] = set()
            if rd.week_type:
                _, offs = template.week_types.get(norm(rd.week_type), ("", []))
                for item in offs:
                    for r in self.roles:
                        if r.key[0] == norm(item.team) and (
                            item.role is None or r.key[1] == norm(item.role)
                        ):
                            off.add(r.key)
            self._off[rd.date] = off

        # People: everyone on the teams list, sorted by name for repeatable output.
        self.people: list[str] = sorted(teams.people, key=lambda k: (k, teams.people[k].name))
        self.display: dict[str, str] = {k: p.name for k, p in teams.people.items()}

        src = unavailability.source
        self._unavailable: dict[str, set[date]] = {}
        for key, resp in unavailability.responses.items():
            if key not in teams.people:
                self.warnings.append(
                    warning(
                        f"{resp.name} is in the unavailability file but not on the teams list; "
                        "ignored until they are added.",
                        src,
                        resp.line,
                    )
                )
                continue
            self._unavailable[key] = set(resp.unavailable)

        missing = [teams.people[k].name for k in self.people if k not in unavailability.responses]
        if missing:
            self.warnings.append(
                warning(
                    f"{len(missing)} people on the teams list have no unavailability response and are "
                    f"treated as available every week: {', '.join(missing)}.",
                    src,
                )
            )

        self.pairs: list[Pair] = self._build_pairs()

        # Pairs of roles one person may fill in the same week.
        self.combinable: set[frozenset[RoleKey]] = {
            c.keys for c in template.combine if len(c.keys) == 2
        }

    def _build_pairs(self) -> list[Pair]:
        pairs: dict[tuple[str, str], Pair] = {}
        src = self.unavailability.source
        for key, resp in self.unavailability.responses.items():
            if key not in self.teams.people:
                continue
            if not resp.linked_with:
                if resp.link_type is not None:
                    self.warnings.append(
                        warning(f"{resp.name} has a link_type but no linked_with; ignored.", src, resp.line)
                    )
                continue
            other = norm(resp.linked_with)
            if other not in self.teams.people:
                self.warnings.append(
                    warning(
                        f"{resp.name} is linked with {resp.linked_with}, who is not on the teams list; "
                        "link ignored.",
                        src,
                        resp.line,
                    )
                )
                continue
            if resp.link_type is None:
                self.warnings.append(
                    warning(
                        f"{resp.name} is linked with {resp.linked_with} but has no link_type; link ignored.",
                        src,
                        resp.line,
                    )
                )
                continue
            if other == key:
                self.warnings.append(warning(f"{resp.name} is linked with themselves; ignored.", src, resp.line))
                continue
            a, b = sorted((key, other))
            existing = pairs.get((a, b))
            if existing is None:
                pairs[(a, b)] = Pair(a, b, resp.link_type)
            elif existing.link_type is not resp.link_type:
                self.warnings.append(
                    warning(
                        f"{self.display[a]} and {self.display[b]} have conflicting link types; "
                        f"using {existing.link_type.value}.",
                        src,
                        resp.line,
                    )
                )
        return sorted(pairs.values(), key=lambda p: (p.a, p.b))

    # ----- questions shared by the solver and the checker -----

    def active(self, role: RoleKey, d: date) -> bool:
        """Is the role needed on this date (not switched off by the week type)?"""
        return role in self.role_by_key and role not in self._off.get(d, set())

    def on_teams_list(self, person: str) -> bool:
        return person in self.teams.people

    def eligible(self, person: str, role: RoleKey) -> bool:
        p = self.teams.people.get(person)
        return p is not None and role in p.roles

    def can_combine(self, a: RoleKey, b: RoleKey) -> bool:
        """May one person fill both roles in the same week (a COMBINE pair)?"""
        return a != b and frozenset((a, b)) in self.combinable

    def available(self, person: str, d: date) -> bool:
        return d not in self._unavailable.get(person, set())

    def name(self, person: str) -> str:
        return self.display.get(person, person)

    def empty_rota(self) -> Rota:
        rows = [SlotRow(r.team, r.role, s) for r in self.roles for s in range(1, r.max_people + 1)]
        rota = Rota(dates=list(self.dates), rows=rows)
        for i, row in enumerate(rows):
            for d in self.dates:
                rota.cells[(i, d)] = "" if self.active(row.role_key, d) else OFF
        return rota

    def align_rota(
        self, partial: Rota, complete: bool = False, warnings: list[Issue] | None = None
    ) -> Rota:
        """Copy the names in a rota read from a file into this problem's rota layout.

        The result has the rows and dates of ``empty_rota()``. Names are kept
        exactly where they were, even where they break a hard constraint
        (the checker reports those). A ``-`` or an empty cell on a week the
        role is needed becomes an empty cell.

        Raises ``DataError`` listing every row and column that doesn't fit:
        a date that isn't a rota date, a row whose team or role isn't in the
        template, a slot outside 1..max_people, or a (role, slot) row given
        twice. Names there would have nowhere to go.

        Date columns and rows missing from the file count as empty. With
        ``complete`` (a finished rota, as for ``rota check``) they are errors
        too; otherwise (a partial rota for the solver) they are added to
        ``warnings`` if it is given.
        """
        src = partial.source
        rota = self.empty_rota()
        index = {(row.role_key, row.slot): i for i, row in enumerate(rota.rows)}
        problems: list[Issue] = []

        rota_dates = set(self.dates)
        extra = [d.isoformat() for d in partial.dates if d not in rota_dates]
        if extra:
            problems.append(
                error(
                    f"date column(s) {', '.join(extra)} are not rota dates (the DATE rows of the "
                    "unavailability file)",
                    src,
                )
            )
        given = set(partial.dates)
        absent = [d.isoformat() for d in self.dates if d not in given]
        if absent:
            message = f"missing date column(s) {_some(absent)}"
            if complete:
                problems.append(error(message, src))
            elif warnings is not None:
                warnings.append(warning(f"{message}; treated as empty.", src))

        placed: dict[tuple[RoleKey, int], int] = {}
        for j, row in enumerate(partial.rows):
            line = partial.lines[j] if j < len(partial.lines) else j + 2
            role = self.role_by_key.get(row.role_key)
            if role is None:
                problems.append(error(f"{row.team} / {row.role} is not a role in the template", src, line))
                continue
            key = (row.role_key, row.slot)
            if key not in index:
                problems.append(
                    error(f"{role.label} has slots 1 to {role.max_people}, got slot {row.slot}", src, line)
                )
                continue
            if key in placed:
                problems.append(error(f"{role.label} slot {row.slot} appears more than once", src, line))
                continue
            placed[key] = j
            for d in partial.dates:
                if d in rota_dates and partial.filled(j, d):
                    rota.cells[(index[key], d)] = partial.get(j, d).strip()

        absent_rows = [f"{r.team} / {r.role} slot {r.slot}" for r in rota.rows if (r.role_key, r.slot) not in placed]
        if absent_rows:
            message = f"missing row(s): {_some(absent_rows)}"
            if complete:
                problems.append(error(message, src))
            elif warnings is not None:
                warnings.append(warning(f"{message}; treated as empty.", src))

        if problems:
            raise DataError(problems)
        return rota


def _some(items: list[str], limit: int = 6) -> str:
    """Comma-separated list, shortened to the first few if long."""
    if len(items) <= limit:
        return ", ".join(items)
    return f"{', '.join(items[:limit])} and {len(items) - limit} more"
