"""Reading and writing the CSV files described in ``example/README.md``.

The readers check everything that can be checked one row at a time: missing
columns, bad numbers, dates and enumerated values, unknown ``record_type``,
empty required fields, ROLE ranges and the shape of CONSTRAINT rows. A bad
row is skipped and reading carries on, so that every problem in the file is
found; at the end a ``DataError`` listing them all (with file and row) is
raised. Checks that need several rows or files (unknown teams and roles,
dates that aren't rota dates, duplicates, warnings) are in ``validation``.
"""

from __future__ import annotations

import csv
import io
from datetime import date
from pathlib import Path
from typing import Callable, Iterator

from .issues import DataError, Issue, error
from .models import (
    CombineDef,
    ConstraintDef,
    LinkType,
    Person,
    Response,
    RoleDef,
    Rota,
    RotaDate,
    SlotRow,
    Rule,
    Strength,
    TeamEntry,
    TeamsList,
    Template,
    Unavailability,
    WeekTypeOff,
    norm,
)


def _rows(
    path: Path, required: set[str], header_out: list[str] | None = None
) -> Iterator[tuple[int, dict[str, str]]]:
    """Yield (line number, row) with header names normalised and values stripped.

    If ``header_out`` is given, the header row (stripped, not normalised) is
    appended to it before any rows are yielded. Problems with the file as a
    whole (can't open, empty, missing columns) raise ``DataError`` at once.
    """
    try:
        f = open(path, newline="", encoding="utf-8-sig")
    except OSError as e:
        raise DataError(error(f"can't open file ({e.strerror})", path)) from e
    with f:
        reader = csv.reader(f)
        try:
            header = next(reader)
        except StopIteration:
            raise DataError(error("file is empty", path)) from None
        except (csv.Error, UnicodeDecodeError) as e:
            raise DataError(error(f"can't read file ({e})", path)) from e
        if header_out is not None:
            header_out.extend(h.strip() for h in header)
        names = [norm(h) for h in header]
        missing = sorted(required - set(names))
        if missing:
            raise DataError(error(f"missing column(s): {', '.join(missing)}", path))
        try:
            for values in reader:
                if not any(v.strip() for v in values):
                    continue
                row = {n: (values[i].strip() if i < len(values) else "") for i, n in enumerate(names)}
                yield reader.line_num, row
        except (csv.Error, UnicodeDecodeError) as e:
            raise DataError(error(f"can't read file ({e})", path)) from e


class _Collector:
    """Runs a function per row, collecting ``DataError``s instead of stopping."""

    def __init__(self) -> None:
        self.issues: list[Issue] = []

    def run(self, fn: Callable[[], None]) -> None:
        try:
            fn()
        except DataError as e:
            self.issues.extend(e.issues)

    def raise_if_any(self) -> None:
        if self.issues:
            raise DataError(self.issues)


def _int(path: Path, line: int, column: str, value: str, default: int | None) -> int | None:
    if value == "":
        return default
    try:
        return int(value)
    except ValueError:
        raise DataError(error(f"{column} must be a whole number, got {value!r}", path, line)) from None


def _enum(path: Path, line: int, column: str, value: str, enum_cls):
    try:
        return enum_cls(value.upper())
    except ValueError:
        allowed = ", ".join(m.value for m in enum_cls)
        raise DataError(error(f"{column} must be one of {allowed}, got {value!r}", path, line)) from None


def _bool(path: Path, line: int, column: str, value: str, default: bool) -> bool:
    if value == "":
        return default
    v = value.upper()
    if v in ("TRUE", "FALSE"):
        return v == "TRUE"
    raise DataError(error(f"{column} must be TRUE or FALSE, got {value!r}", path, line))


def _date(path: Path, line: int, column: str, value: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise DataError(error(f"{column} must be a date (YYYY-MM-DD), got {value!r}", path, line)) from None


def _need(path: Path, line: int, row: dict[str, str], *columns: str, why: str = "") -> None:
    empty = [c for c in columns if not row.get(c, "")]
    if empty:
        raise DataError(error(f"{' and '.join(empty)} must not be empty{why}", path, line))


def _opt(value: str) -> str | None:
    return value or None


FREQUENCY_RULES = (Rule.TEAM_FREQUENCY, Rule.ROLE_FREQUENCY, Rule.TOTAL_FREQUENCY)


def _role_row(path: Path, line: int, row: dict[str, str]) -> RoleDef:
    _need(path, line, row, "team", "role", why=" in a ROLE row")
    min_people = _int(path, line, "min_people", row.get("min_people", ""), 1)
    max_people = _int(path, line, "max_people", row.get("max_people", ""), min_people)
    if min_people < 0:
        raise DataError(error(f"min_people can't be negative, got {min_people}", path, line))
    if max_people < min_people:
        raise DataError(
            error(f"max_people ({max_people}) is less than min_people ({min_people})", path, line)
        )
    if max_people < 1:
        raise DataError(error("max_people must be at least 1", path, line))
    return RoleDef(row["team"], row["role"], min_people, max_people, line=line)


def _constraint_row(path: Path, line: int, row: dict[str, str]) -> ConstraintDef:
    rule = _enum(path, line, "rule", row.get("rule", ""), Rule)
    strength = _enum(path, line, "strength", row.get("strength", ""), Strength)
    team, role = row.get("team", ""), row.get("role", "")
    weight = _int(path, line, "weight", row.get("weight", ""), None)
    per_weeks = _int(path, line, "per_weeks", row.get("per_weeks", ""), None)
    enabled = _bool(path, line, "enabled", row.get("enabled", ""), True)

    def bad(message: str) -> DataError:
        return DataError(error(f"{rule.value}: {message}", path, line))

    if rule is Rule.TEAM_FREQUENCY and (not team or role):
        raise bad("needs a team and an empty role (use ROLE_FREQUENCY for a single role)")
    if rule is Rule.ROLE_FREQUENCY and (not team or not role):
        raise bad("needs both a team and a role")
    if rule in (Rule.TOTAL_FREQUENCY, Rule.PAIRING) and (team or role):
        raise bad("team and role must be empty")
    if rule is Rule.CONSECUTIVE and role and not team:
        raise bad("a role needs its team")
    if rule in FREQUENCY_RULES:
        if per_weeks is None:
            raise bad("per_weeks must not be empty")
        if per_weeks < 1:
            raise bad(f"per_weeks must be at least 1, got {per_weeks}")
    if strength is Strength.SOFT:
        if weight is None:
            raise bad("weight must not be empty for a SOFT constraint")
        if weight < 1:
            raise bad(f"weight must be at least 1, got {weight}")
    return ConstraintDef(
        rule=rule,
        team=_opt(team),
        role=_opt(role),
        per_weeks=per_weeks,
        strength=strength,
        weight=weight if strength is Strength.SOFT else 0,
        enabled=enabled,
        line=line,
    )


def read_template(path: str | Path) -> Template:
    path = Path(path)
    template = Template(roles=[], source=str(path))
    errors = _Collector()

    def handle(line: int, row: dict[str, str]) -> None:
        kind = row.get("record_type", "").upper()
        team, role = row.get("team", ""), row.get("role", "")
        if kind == "ROLE":
            template.roles.append(_role_row(path, line, row))
        elif kind == "WEEK_TYPE":
            _need(path, line, row, "week_type", why=" in a WEEK_TYPE row")
            if role and not team:
                raise DataError(error("a WEEK_TYPE row with a role needs its team", path, line))
            name = row["week_type"]
            _, offs = template.week_types.setdefault(norm(name), (name, []))
            if team:
                offs.append(WeekTypeOff(team, _opt(role), line=line))
        elif kind == "CONSTRAINT":
            template.constraints.append(_constraint_row(path, line, row))
        elif kind == "COMBINE":
            _need(path, line, row, "team", "role", "with_role", why=" in a COMBINE row")
            template.combine.append(CombineDef(team, role, row["with_role"], line=line))
        else:
            raise DataError(
                error(
                    f"unknown record_type {row.get('record_type', '')!r} "
                    "(expected ROLE, WEEK_TYPE, CONSTRAINT or COMBINE)",
                    path,
                    line,
                )
            )

    for line, row in _rows(path, {"record_type", "team", "role"}):
        errors.run(lambda: handle(line, row))
    errors.raise_if_any()
    return template


def read_teams(path: str | Path) -> TeamsList:
    path = Path(path)
    teams = TeamsList(source=str(path))
    errors = _Collector()

    def handle(line: int, row: dict[str, str]) -> None:
        _need(path, line, row, "name", "team", "role")
        name = row["name"]
        teams.entries.append(TeamEntry(name, row["team"], row["role"], line=line))
        person = teams.people.setdefault(norm(name), Person(name))
        person.roles.add((norm(row["team"]), norm(row["role"])))

    for line, row in _rows(path, {"name", "team", "role"}):
        errors.run(lambda: handle(line, row))
    errors.raise_if_any()
    return teams


def read_unavailability(path: str | Path) -> Unavailability:
    path = Path(path)
    data = Unavailability(dates=[], source=str(path))
    errors = _Collector()

    def handle(line: int, row: dict[str, str]) -> None:
        kind = row.get("record_type", "").upper()
        if kind == "DATE":
            d = _date(path, line, "date", row.get("date", ""))
            data.dates.append(RotaDate(d, _opt(row.get("week_type", "")), line=line))
        elif kind == "PERSON":
            _need(path, line, row, "name", why=" in a PERSON row")
            name = row["name"]
            dates = {
                _date(path, line, "unavailable_dates", part.strip())
                for part in row.get("unavailable_dates", "").split(";")
                if part.strip()
            }
            link_type = row.get("link_type", "")
            response = Response(
                name=name,
                unavailable=dates,
                linked_with=_opt(row.get("linked_with", "")),
                link_type=_enum(path, line, "link_type", link_type, LinkType) if link_type else None,
                line=line,
            )
            data.person_rows.append(response)
            data.responses[norm(name)] = response
        else:
            raise DataError(
                error(
                    f"unknown record_type {row.get('record_type', '')!r} (expected DATE or PERSON)",
                    path,
                    line,
                )
            )

    for line, row in _rows(path, {"record_type", "date", "name", "unavailable_dates"}):
        errors.run(lambda: handle(line, row))
    errors.raise_if_any()
    data.dates.sort(key=lambda rd: rd.date)
    return data


ROTA_COLUMNS = ("team", "role", "slot")


def read_rota(path: str | Path) -> Rota:
    """Read a rota grid (e.g. a partially filled one) as it is in the file.

    Every column other than ``team``, ``role`` and ``slot`` must be a date.
    Cell values are kept as written (stripped): names, empty or ``-``. Whether
    the rows and dates match the template is checked by ``Problem.align_rota``.
    """
    path = Path(path)
    header: list[str] = []
    rows = _rows(path, set(ROTA_COLUMNS), header)
    first = next(rows, None)  # reads the header

    errors = _Collector()
    dates: list[date] = []
    columns: list[tuple[str, date]] = []
    for h in header:
        key = norm(h)
        if key in ROTA_COLUMNS or key == "":
            continue
        try:
            d = date.fromisoformat(h)
        except ValueError:
            errors.issues.append(
                error(
                    f"column {h!r} is not a date (YYYY-MM-DD); columns other than "
                    "team, role and slot must be dates",
                    path,
                )
            )
            continue
        if d in dates:
            errors.issues.append(error(f"date {d} appears in more than one column", path))
            continue
        dates.append(d)
        columns.append((key, d))

    rota = Rota(dates=sorted(dates), rows=[], source=str(path))

    def handle(line: int, row: dict[str, str]) -> None:
        slot = _int(path, line, "slot", row.get("slot", ""), None)
        if slot is None:
            raise DataError(error("slot must be a whole number, got ''", path, line))
        i = len(rota.rows)
        rota.rows.append(SlotRow(row.get("team", ""), row.get("role", ""), slot))
        rota.lines.append(line)
        for key, d in columns:
            rota.cells[(i, d)] = row.get(key, "")

    if first is not None:
        for line, row in [first, *rows]:
            errors.run(lambda: handle(line, row))
    errors.raise_if_any()
    return rota


def write_rota(rota: Rota, path: str | Path) -> None:
    path = Path(path)
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["team", "role", "slot"] + [d.isoformat() for d in rota.dates])
        for i, row in enumerate(rota.rows):
            writer.writerow([row.team, row.role, row.slot] + [rota.get(i, d) for d in rota.dates])


TEMPLATE_COLUMNS = (
    "record_type", "team", "role", "min_people", "max_people", "week_type",
    "rule", "per_weeks", "strength", "weight", "enabled", "with_role",
)
TEAMS_COLUMNS = ("name", "team", "role")
UNAVAILABILITY_COLUMNS = (
    "record_type", "date", "week_type", "name", "unavailable_dates", "linked_with", "link_type",
)


def template_rows(template: Template) -> list[list[str]]:
    """The template as CSV rows (header first), in the order ``read_template`` reads them back.

    ROLE rows first, then WEEK_TYPE rows, then CONSTRAINT rows, then COMBINE rows. ``max_people``
    is left empty when it equals ``min_people``; ``weight`` is left empty for
    HARD constraints; ``enabled`` is always written.
    """

    def row(**values: object) -> list[str]:
        return ["" if values.get(c) is None else str(values[c]) for c in TEMPLATE_COLUMNS]

    rows = [list(TEMPLATE_COLUMNS)]
    for r in template.roles:
        max_people = None if r.max_people == r.min_people else r.max_people
        rows.append(row(record_type="ROLE", team=r.team, role=r.role, min_people=r.min_people,
                        max_people=max_people))
    for name, offs in template.week_types.values():
        if not offs:
            rows.append(row(record_type="WEEK_TYPE", week_type=name))
        for off in offs:
            rows.append(row(record_type="WEEK_TYPE", team=off.team, role=off.role, week_type=name))
    for c in template.constraints:
        soft = c.strength is Strength.SOFT
        rows.append(row(record_type="CONSTRAINT", team=c.team, role=c.role, rule=c.rule.value,
                        per_weeks=c.per_weeks, strength=c.strength.value, weight=c.weight if soft else None,
                        enabled="TRUE" if c.enabled else "FALSE"))
    for c in template.combine:
        rows.append(row(record_type="COMBINE", team=c.team, role=c.role, with_role=c.with_role))
    return rows


def teams_rows(teams: TeamsList) -> list[list[str]]:
    """The teams list as CSV rows (header first): every entry as written, in order."""
    return [list(TEAMS_COLUMNS)] + [[e.name, e.team, e.role] for e in teams.entries]


def unavailability_rows(data: Unavailability) -> list[list[str]]:
    """The unavailability file as CSV rows (header first): DATE rows by date, then every PERSON row as written.

    Unavailable dates are written sorted, separated by ``;``.
    """
    rows = [list(UNAVAILABILITY_COLUMNS)]
    for rd in sorted(data.dates, key=lambda rd: rd.date):
        rows.append(["DATE", rd.date.isoformat(), rd.week_type or "", "", "", "", ""])
    for r in data.person_rows:
        rows.append(["PERSON", "", "", r.name, ";".join(d.isoformat() for d in sorted(r.unavailable)),
                     r.linked_with or "", r.link_type.value if r.link_type else ""])
    return rows


def csv_bytes(rows: list[list[str]]) -> bytes:
    """CSV rows as UTF-8 bytes, written exactly as the ``write_*`` functions write files."""
    out = io.StringIO(newline="")
    csv.writer(out).writerows(rows)
    return out.getvalue().encode("utf-8")


def _write(rows: list[list[str]], path: str | Path) -> None:
    with open(Path(path), "w", newline="", encoding="utf-8") as f:
        csv.writer(f).writerows(rows)


def write_template(template: Template, path: str | Path) -> None:
    _write(template_rows(template), path)


def write_teams(teams: TeamsList, path: str | Path) -> None:
    _write(teams_rows(teams), path)


def write_unavailability(data: Unavailability, path: str | Path) -> None:
    _write(unavailability_rows(data), path)


__all__ = [
    "DataError",
    "csv_bytes",
    "read_rota",
    "read_template",
    "read_teams",
    "read_unavailability",
    "template_rows",
    "teams_rows",
    "unavailability_rows",
    "write_rota",
    "write_teams",
    "write_template",
    "write_unavailability",
]
