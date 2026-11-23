"""Validating the input files and combining them into a ``Problem``.

The CSV readers (``csvio``) check each row on its own. This module adds the
checks that need several rows or files, and the warnings:

Errors (the rota can't be built):
  * a ROLE given twice;
  * a WEEK_TYPE, CONSTRAINT or COMBINE row referring to an unknown team or role;
  * a COMBINE row combining a role with itself;
  * a teams row with an unknown team or role;
  * no DATE rows, or the same DATE twice;
  * a DATE row with a week type the template doesn't define;
  * an unavailable date that isn't one of the rota dates.

Warnings (carry on):
  * the same name/team/role twice in the teams list;
  * a role nobody is eligible for;
  * the same COMBINE pair twice;
  * the same person with more than one PERSON row (the last one is used);
  * plus the warnings ``Problem`` gives while combining the files: people in
    the unavailability file who aren't on the teams list, links to unknown
    people, links without a ``link_type``, people with no response, and so on.

``load_problem`` reads the three files and does all of this. It reads every
file even if an earlier one has errors, so all the problems are reported
together.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date
from pathlib import Path

from .csvio import read_teams, read_template, read_unavailability
from .issues import DataError, Issue, error, warning
from .models import RoleKey, TeamsList, Template, Unavailability, norm
from .problem import Problem


def check_template(template: Template) -> list[Issue]:
    src = template.source
    issues: list[Issue] = []
    teams = {r.key[0] for r in template.roles}
    roles: dict[RoleKey, int | None] = {}
    for r in template.roles:
        if r.key in roles:
            first = f" (first given on row {roles[r.key]})" if roles[r.key] else ""
            issues.append(error(f"role {r.label} is given more than once{first}", src, r.line))
        else:
            roles[r.key] = r.line

    def unknown(team: str | None, role: str | None) -> str | None:
        if team and norm(team) not in teams:
            return f"team {team!r} is not in any ROLE row"
        if team and role and (norm(team), norm(role)) not in roles:
            return f"{team} has no role {role!r}"
        return None

    for _key, (name, offs) in template.week_types.items():
        for off in offs:
            problem = unknown(off.team, off.role)
            if problem:
                issues.append(error(f"week type {name!r}: {problem}", src, off.line))
    for c in template.constraints:
        problem = unknown(c.team, c.role)
        if problem:
            issues.append(error(f"{c.rule.value}: {problem}", src, c.line))
    seen_pairs: dict[frozenset[RoleKey], int | None] = {}
    for c in template.combine:
        label = f"COMBINE {c.team} / {c.role} with {c.with_role}"
        problem = unknown(c.team, c.role) or unknown(c.team, c.with_role)
        if problem:
            issues.append(error(f"{label}: {problem}", src, c.line))
        elif norm(c.role) == norm(c.with_role):
            issues.append(error(f"{label}: a role can't be combined with itself", src, c.line))
        elif c.keys in seen_pairs:
            first = f" (first on row {seen_pairs[c.keys]})" if seen_pairs[c.keys] else ""
            issues.append(warning(f"{label} is given more than once{first}", src, c.line))
        else:
            seen_pairs[c.keys] = c.line
    return issues


def check_teams(teams: TeamsList, template: Template) -> list[Issue]:
    src = teams.source
    issues: list[Issue] = []
    team_names = {r.key[0] for r in template.roles}
    role_keys = {r.key for r in template.roles}
    seen: dict[tuple[str, str, str], int | None] = {}
    for e in teams.entries:
        key = (norm(e.name), norm(e.team), norm(e.role))
        if norm(e.team) not in team_names:
            issues.append(error(f"{e.name}: team {e.team!r} is not in the template", src, e.line))
        elif (key[1], key[2]) not in role_keys:
            issues.append(error(f"{e.name}: team {e.team} has no role {e.role!r} in the template", src, e.line))
        if key in seen:
            first = f" (first on row {seen[key]})" if seen[key] else ""
            issues.append(
                warning(f"{e.name} / {e.team} / {e.role} appears more than once{first}", src, e.line)
            )
        else:
            seen[key] = e.line

    eligible = {role for p in teams.people.values() for role in p.roles}
    for r in template.roles:
        if r.key not in eligible:
            issues.append(
                warning(f"nobody on the teams list is eligible for {r.label}", template.source, r.line)
            )
    return issues


def check_unavailability(unavailability: Unavailability, template: Template) -> list[Issue]:
    src = unavailability.source
    issues: list[Issue] = []
    if not unavailability.dates:
        issues.append(error("no DATE rows, so the rota has no dates", src))

    first_line: dict[date, int | None] = {}
    for rd in sorted(unavailability.dates, key=lambda rd: (rd.line or 0)):
        if rd.date in first_line:
            first = f" (first on row {first_line[rd.date]})" if first_line[rd.date] else ""
            issues.append(error(f"date {rd.date} is given more than once{first}", src, rd.line))
        else:
            first_line[rd.date] = rd.line
        if rd.week_type and norm(rd.week_type) not in template.week_types:
            defined = ", ".join(name for name, _ in template.week_types.values()) or "none"
            issues.append(
                error(
                    f"week type {rd.week_type!r} is not defined in the template (defined: {defined})",
                    src,
                    rd.line,
                )
            )

    rota_dates = set(first_line)
    rows_for: dict[str, list[int | None]] = defaultdict(list)
    for resp in unavailability.person_rows:
        rows_for[norm(resp.name)].append(resp.line)
        bad = sorted(d for d in resp.unavailable if d not in rota_dates)
        if bad:
            issues.append(
                error(
                    f"{resp.name}: unavailable date(s) {', '.join(d.isoformat() for d in bad)} "
                    "are not rota dates (DATE rows)",
                    src,
                    resp.line,
                )
            )
    for resp in unavailability.person_rows:
        lines = rows_for[norm(resp.name)]
        if len(lines) > 1 and resp.line == lines[-1]:
            others = ", ".join(str(n) for n in lines[:-1] if n is not None)
            issues.append(
                warning(
                    f"{resp.name} has more than one PERSON row; using this one"
                    + (f" and ignoring row(s) {others}" if others else ""),
                    src,
                    resp.line,
                )
            )
    return issues


def _order(issues: list[Issue], files: list[str | None]) -> list[Issue]:
    rank = {f: i for i, f in enumerate(files)}
    return sorted(issues, key=lambda i: (rank.get(i.file, len(rank)), i.line or 0))


def build_problem(template: Template, teams: TeamsList, unavailability: Unavailability) -> Problem:
    """Validate the three inputs together and combine them.

    Raises ``DataError`` listing every error. Otherwise returns the
    ``Problem``, whose ``warnings`` hold every warning, ordered by file and row.
    """
    issues = (
        check_template(template)
        + check_teams(teams, template)
        + check_unavailability(unavailability, template)
    )
    files = [template.source, teams.source, unavailability.source]
    errors = [i for i in issues if i.is_error]
    if errors:
        raise DataError(_order(errors, files))
    problem = Problem(template, teams, unavailability)
    problem.warnings = _order([i for i in issues if not i.is_error] + problem.warnings, files)
    return problem


def load_problem(template: str | Path, teams: str | Path, unavailability: str | Path) -> Problem:
    """Read and validate the three input files. Raises ``DataError`` listing every error."""
    errors: list[Issue] = []
    loaded = []
    for reader, path in ((read_template, template), (read_teams, teams), (read_unavailability, unavailability)):
        try:
            loaded.append(reader(path))
        except DataError as e:
            errors.extend(e.issues)
    if errors:
        raise DataError(errors)
    return build_problem(*loaded)


__all__ = ["build_problem", "check_teams", "check_template", "check_unavailability", "load_problem"]
