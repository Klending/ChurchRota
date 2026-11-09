"""Reading and writing the CSV files described in ``example/README.md``.

Stage 1 assumes the input data is correct and consistent. Problems that stop
the file being read at all (missing columns, bad numbers, bad dates, unknown
enumerated values) raise ``DataError`` with the file and row. Full validation
comes in stage 3.
"""

from __future__ import annotations

import csv
from datetime import date
from pathlib import Path
from typing import Iterator

from .models import (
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
    TeamsList,
    Template,
    Unavailability,
    WeekTypeOff,
    norm,
)


class DataError(Exception):
    """An input file can't be read."""


def _rows(
    path: Path, required: set[str], header_out: list[str] | None = None
) -> Iterator[tuple[int, dict[str, str]]]:
    """Yield (line number, row) with header names normalised and values stripped.

    If ``header_out`` is given, the header row (stripped, not normalised) is
    appended to it before any rows are yielded.
    """
    try:
        f = open(path, newline="", encoding="utf-8-sig")
    except OSError as e:
        raise DataError(f"{path}: can't open file ({e.strerror})") from e
    with f:
        reader = csv.reader(f)
        try:
            header = next(reader)
        except StopIteration:
            raise DataError(f"{path}: file is empty") from None
        except (csv.Error, UnicodeDecodeError) as e:
            raise DataError(f"{path}: can't read file ({e})") from e
        if header_out is not None:
            header_out.extend(h.strip() for h in header)
        names = [norm(h) for h in header]
        missing = sorted(required - set(names))
        if missing:
            raise DataError(f"{path}: missing column(s): {', '.join(missing)}")
        try:
            for values in reader:
                if not any(v.strip() for v in values):
                    continue
                row = {n: (values[i].strip() if i < len(values) else "") for i, n in enumerate(names)}
                yield reader.line_num, row
        except (csv.Error, UnicodeDecodeError) as e:
            raise DataError(f"{path}: can't read file ({e})") from e


def _int(path: Path, line: int, column: str, value: str, default: int | None) -> int | None:
    if value == "":
        return default
    try:
        return int(value)
    except ValueError:
        raise DataError(f"{path}, row {line}: {column} must be a whole number, got {value!r}") from None


def _enum(path: Path, line: int, column: str, value: str, enum_cls):
    try:
        return enum_cls(value.upper())
    except ValueError:
        allowed = ", ".join(m.value for m in enum_cls)
        raise DataError(f"{path}, row {line}: {column} must be one of {allowed}, got {value!r}") from None


def _bool(path: Path, line: int, column: str, value: str, default: bool) -> bool:
    if value == "":
        return default
    v = value.upper()
    if v in ("TRUE", "FALSE"):
        return v == "TRUE"
    raise DataError(f"{path}, row {line}: {column} must be TRUE or FALSE, got {value!r}")


def _date(path: Path, line: int, column: str, value: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise DataError(f"{path}, row {line}: {column} must be a date (YYYY-MM-DD), got {value!r}") from None


def _opt(value: str) -> str | None:
    return value or None


def read_template(path: str | Path) -> Template:
    path = Path(path)
    template = Template(roles=[])
    for line, row in _rows(path, {"record_type", "team", "role"}):
        kind = row.get("record_type", "").upper()
        team, role = row.get("team", ""), row.get("role", "")
        if kind == "ROLE":
            min_people = _int(path, line, "min_people", row.get("min_people", ""), 1)
            max_people = _int(path, line, "max_people", row.get("max_people", ""), min_people)
            template.roles.append(RoleDef(team, role, min_people, max_people))
        elif kind == "WEEK_TYPE":
            name = row.get("week_type", "")
            _, offs = template.week_types.setdefault(norm(name), (name, []))
            if team:
                offs.append(WeekTypeOff(team, _opt(role)))
        elif kind == "CONSTRAINT":
            strength = _enum(path, line, "strength", row.get("strength", ""), Strength)
            weight = _int(path, line, "weight", row.get("weight", ""), 1)
            template.constraints.append(
                ConstraintDef(
                    rule=_enum(path, line, "rule", row.get("rule", ""), Rule),
                    team=_opt(team),
                    role=_opt(role),
                    per_weeks=_int(path, line, "per_weeks", row.get("per_weeks", ""), None),
                    strength=strength,
                    weight=weight if strength is Strength.SOFT else 0,
                    enabled=_bool(path, line, "enabled", row.get("enabled", ""), True),
                )
            )
        else:
            raise DataError(f"{path}, row {line}: unknown record_type {row.get('record_type', '')!r}")
    return template


def read_teams(path: str | Path) -> TeamsList:
    path = Path(path)
    teams = TeamsList()
    for _line, row in _rows(path, {"name", "team", "role"}):
        name = row["name"]
        person = teams.people.setdefault(norm(name), Person(name))
        person.roles.add((norm(row["team"]), norm(row["role"])))
    return teams


def read_unavailability(path: str | Path) -> Unavailability:
    path = Path(path)
    data = Unavailability(dates=[])
    for line, row in _rows(path, {"record_type", "date", "name", "unavailable_dates"}):
        kind = row.get("record_type", "").upper()
        if kind == "DATE":
            d = _date(path, line, "date", row.get("date", ""))
            data.dates.append(RotaDate(d, _opt(row.get("week_type", ""))))
        elif kind == "PERSON":
            name = row.get("name", "")
            dates = {
                _date(path, line, "unavailable_dates", part.strip())
                for part in row.get("unavailable_dates", "").split(";")
                if part.strip()
            }
            link_type = row.get("link_type", "")
            data.responses[norm(name)] = Response(
                name=name,
                unavailable=dates,
                linked_with=_opt(row.get("linked_with", "")),
                link_type=_enum(path, line, "link_type", link_type, LinkType) if link_type else None,
            )
        else:
            raise DataError(f"{path}, row {line}: unknown record_type {row.get('record_type', '')!r}")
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

    dates: list[date] = []
    columns: list[tuple[str, date]] = []
    for h in header:
        key = norm(h)
        if key in ROTA_COLUMNS or key == "":
            continue
        try:
            d = date.fromisoformat(h)
        except ValueError:
            raise DataError(
                f"{path}: column {h!r} is not a date (YYYY-MM-DD); columns other than "
                "team, role and slot must be dates"
            ) from None
        if d in dates:
            raise DataError(f"{path}: date {d} appears in more than one column")
        dates.append(d)
        columns.append((key, d))

    rota = Rota(dates=sorted(dates), rows=[])
    if first is None:
        return rota
    for line, row in [first, *rows]:
        slot = _int(path, line, "slot", row.get("slot", ""), None)
        if slot is None:
            raise DataError(f"{path}, row {line}: slot must be a whole number, got ''")
        i = len(rota.rows)
        rota.rows.append(SlotRow(row.get("team", ""), row.get("role", ""), slot))
        rota.lines.append(line)
        for key, d in columns:
            rota.cells[(i, d)] = row.get(key, "")
    return rota


def write_rota(rota: Rota, path: str | Path) -> None:
    path = Path(path)
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["team", "role", "slot"] + [d.isoformat() for d in rota.dates])
        for i, row in enumerate(rota.rows):
            writer.writerow([row.team, row.role, row.slot] + [rota.get(i, d) for d in rota.dates])


__all__ = ["DataError", "read_rota", "read_template", "read_teams", "read_unavailability", "write_rota"]
