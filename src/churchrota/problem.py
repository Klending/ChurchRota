"""The combined rota problem: template + teams list + unavailability.

``Problem`` answers the questions both the solver and the checker ask: which
dates a role is needed on, who is eligible and available, and which pairing
links apply. It also collects data warnings found while combining the files.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from .csvio import DataError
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
        self.warnings: list[str] = []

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

        self._unavailable: dict[str, set[date]] = {}
        for key, resp in unavailability.responses.items():
            if key not in teams.people:
                self.warnings.append(
                    f"{resp.name} is in the unavailability file but not on the teams list; ignored."
                )
                continue
            self._unavailable[key] = set(resp.unavailable)

        missing = [teams.people[k].name for k in self.people if k not in unavailability.responses]
        if missing:
            self.warnings.append(
                f"{len(missing)} people on the teams list have no unavailability response and are "
                f"treated as available every week: {', '.join(missing)}."
            )

        self.pairs: list[Pair] = self._build_pairs()

    def _build_pairs(self) -> list[Pair]:
        pairs: dict[tuple[str, str], Pair] = {}
        for key, resp in self.unavailability.responses.items():
            if not resp.linked_with or key not in self.teams.people:
                continue
            other = norm(resp.linked_with)
            if other not in self.teams.people:
                self.warnings.append(
                    f"{resp.name} is linked with {resp.linked_with}, who is not on the teams list; "
                    "link ignored."
                )
                continue
            if resp.link_type is None:
                self.warnings.append(
                    f"{resp.name} is linked with {resp.linked_with} but has no link_type; link ignored."
                )
                continue
            if other == key:
                continue
            a, b = sorted((key, other))
            existing = pairs.get((a, b))
            if existing is None:
                pairs[(a, b)] = Pair(a, b, resp.link_type)
            elif existing.link_type is not resp.link_type:
                self.warnings.append(
                    f"{self.display[a]} and {self.display[b]} have conflicting link types; "
                    f"using {existing.link_type.value}."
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

    def align_rota(self, partial: Rota) -> Rota:
        """Copy the names in a partial rota into this problem's rota layout.

        The result has the rows and dates of ``empty_rota()``. Names are kept
        exactly where they were, even where they break a hard constraint
        (the checker reports those). A ``-`` or an empty cell on a week the
        role is needed becomes an empty cell for the solver to fill. Date
        columns and rows missing from the partial rota count as empty.

        Raises ``DataError`` if the partial rota has a date that isn't a rota
        date, or a row whose team, role or slot isn't in the template, since
        any names there would have nowhere to go.
        """
        rota = self.empty_rota()
        index = {(row.role_key, row.slot): i for i, row in enumerate(rota.rows)}
        rota_dates = set(self.dates)
        extra = [d.isoformat() for d in partial.dates if d not in rota_dates]
        if extra:
            raise DataError(
                f"date column(s) {', '.join(extra)} are not rota dates (the DATE rows of the "
                "unavailability file)"
            )
        placed: dict[tuple[RoleKey, int], int] = {}
        for j, row in enumerate(partial.rows):
            where = f"row {partial.lines[j]}" if j < len(partial.lines) else f"row {j + 2}"
            role = self.role_by_key.get(row.role_key)
            if role is None:
                raise DataError(f"{where}: {row.team} / {row.role} is not a role in the template")
            key = (row.role_key, row.slot)
            if key not in index:
                raise DataError(
                    f"{where}: {role.label} has slots 1 to {role.max_people}, got slot {row.slot}"
                )
            if key in placed:
                raise DataError(f"{where}: {role.label} slot {row.slot} appears more than once")
            placed[key] = j
            for d in partial.dates:
                if partial.filled(j, d):
                    rota.cells[(index[key], d)] = partial.get(j, d).strip()
        return rota
