"""Editing the rota template and the teams list, kept apart from NiceGUI so it can be tested.

Every function takes the current ``Template`` (and, where an edit has to
follow through to it, the ``TeamsList``) and returns new ones; the objects
passed in are not changed. ``Session.update`` then writes the result to CSV
and reads it back, so the edited data goes through exactly the same checks
as an uploaded file, and row numbers in messages are those of the file the
user would save.

An edit that would make a row invalid on its own (an empty name, a bad
number, a name already in use) raises ``EditError`` with a message for the
user, and nothing changes. Problems between rows or files (for example a
week type left switching off nothing at all) are left to the validation.

Renaming or removing a team or role follows through to the week types,
constraints, COMBINE pairs and teams list that name it, so the files stay
consistent.
"""

from __future__ import annotations

from dataclasses import replace
from typing import Iterable

from ..models import CombineDef, ConstraintDef, Person, RoleDef, Rule, Strength, TeamEntry, TeamsList, Template, WeekTypeOff, norm


class EditError(ValueError):
    """An edit that can't be made. The message is meant for the user."""


NEW_TEAM, NEW_ROLE, NEW_WEEK_TYPE = "New team", "New role", "New week type"
DEFAULT_WEIGHT = 5
DEFAULT_PER_WEEKS = {Rule.TEAM_FREQUENCY: 4, Rule.ROLE_FREQUENCY: 4, Rule.TOTAL_FREQUENCY: 2}
FREQUENCY_RULES = tuple(DEFAULT_PER_WEEKS)

Scope = tuple[str | None, str | None]  # (team, role) a constraint applies to


# ----- helpers -----


def new_template(source: str = "template.csv") -> Template:
    return Template(roles=[], source=source)


def new_teams(source: str = "teams.csv") -> TeamsList:
    return TeamsList(source=source)


def copy_template(t: Template) -> Template:
    return Template(
        roles=list(t.roles),
        week_types={k: (name, list(offs)) for k, (name, offs) in t.week_types.items()},
        constraints=list(t.constraints),
        combine=list(t.combine),
        source=t.source,
    )


def teams_from_entries(entries: Iterable[TeamEntry], source: str | None) -> TeamsList:
    """A ``TeamsList`` with these rows, and ``people`` worked out from them as ``read_teams`` does."""
    teams = TeamsList(source=source)
    for e in entries:
        teams.entries.append(e)
        person = teams.people.setdefault(norm(e.name), Person(e.name))
        person.roles.add((norm(e.team), norm(e.role)))
    return teams


def _name(text: str | None, what: str) -> str:
    name = (text or "").strip()
    if not name:
        raise EditError(f"The {what} needs a name.")
    return name


def _unique(base: str, taken: set[str]) -> str:
    name, n = base, 2
    while norm(name) in taken:
        name, n = f"{base} {n}", n + 1
    return name


def _whole_number(value: object, what: str, minimum: int) -> int:
    try:
        number = float(value)  # ui.number gives floats
    except (TypeError, ValueError):
        raise EditError(f"{what} must be a whole number.") from None
    if number != int(number):
        raise EditError(f"{what} must be a whole number.")
    if number < minimum:
        raise EditError(f"{what} must be at least {minimum}.")
    return int(number)


def _is(name: str | None, other: str | None) -> bool:
    return name is not None and other is not None and norm(name) == norm(other)


def team_keys(t: Template) -> set[str]:
    return {r.key[0] for r in t.roles}


def _team_spelling(t: Template, team: str) -> str:
    return next((r.team for r in t.roles if _is(r.team, team)), team)


# ----- teams and roles -----


def add_team(t: Template) -> Template:
    """Add a team called "New team" (numbered if taken) with one role, "New role"."""
    t = copy_template(t)
    t.roles.append(RoleDef(_unique(NEW_TEAM, team_keys(t)), NEW_ROLE, 1, 1))
    return t


def rename_team(t: Template, teams: TeamsList | None, old: str, new: str) -> tuple[Template, TeamsList | None]:
    new = _name(new, "team")
    if norm(new) != norm(old) and norm(new) in team_keys(t):
        raise EditError(f"There is already a team called {new}.")
    t = copy_template(t)
    t.roles = [replace(r, team=new) if _is(r.team, old) else r for r in t.roles]
    for _key, (_name_, offs) in t.week_types.items():
        offs[:] = [replace(o, team=new) if _is(o.team, old) else o for o in offs]
    t.constraints = [replace(c, team=new) if _is(c.team, old) else c for c in t.constraints]
    t.combine = [replace(c, team=new) if _is(c.team, old) else c for c in t.combine]
    if teams is not None:
        teams = teams_from_entries(
            (replace(e, team=new) if _is(e.team, old) else e for e in teams.entries), teams.source
        )
    return t, teams


def remove_team(t: Template, teams: TeamsList | None, team: str) -> tuple[Template, TeamsList | None]:
    """Remove a team, with its week type entries, constraints and teams list rows."""
    t = copy_template(t)
    t.roles = [r for r in t.roles if not _is(r.team, team)]
    for _key, (_name_, offs) in t.week_types.items():
        offs[:] = [o for o in offs if not _is(o.team, team)]
    t.constraints = [c for c in t.constraints if not _is(c.team, team)]
    t.combine = [c for c in t.combine if not _is(c.team, team)]
    if teams is not None:
        teams = teams_from_entries((e for e in teams.entries if not _is(e.team, team)), teams.source)
    return t, teams


def add_role(t: Template, team: str) -> Template:
    """Add a role called "New role" (numbered if taken) to a team, after its other roles."""
    t = copy_template(t)
    indexes = [i for i, r in enumerate(t.roles) if _is(r.team, team)]
    taken = {t.roles[i].key[1] for i in indexes}
    role = RoleDef(_team_spelling(t, team), _unique(NEW_ROLE, taken), 1, 1)
    t.roles.insert(indexes[-1] + 1 if indexes else len(t.roles), role)
    return t


def rename_role(t: Template, teams: TeamsList | None, index: int, new: str) -> tuple[Template, TeamsList | None]:
    old = t.roles[index]
    new = _name(new, "role")
    if norm(new) != norm(old.role) and (old.key[0], norm(new)) in {r.key for r in t.roles}:
        raise EditError(f"{old.team} already has a role called {new}.")

    def same(team: str | None, role: str | None) -> bool:
        return _is(team, old.team) and _is(role, old.role)

    t = copy_template(t)
    t.roles[index] = replace(old, role=new)
    for _key, (_name_, offs) in t.week_types.items():
        offs[:] = [replace(o, role=new) if same(o.team, o.role) else o for o in offs]
    t.constraints = [replace(c, role=new) if same(c.team, c.role) else c for c in t.constraints]
    t.combine = [
        replace(c, **({"role": new} if same(c.team, c.role) else {}),
                **({"with_role": new} if same(c.team, c.with_role) else {}))
        for c in t.combine
    ]
    if teams is not None:
        teams = teams_from_entries(
            (replace(e, role=new) if same(e.team, e.role) else e for e in teams.entries), teams.source
        )
    return t, teams


def remove_role(t: Template, teams: TeamsList | None, index: int) -> tuple[Template, TeamsList | None]:
    """Remove a role, with its week type entries, constraints and teams list rows.

    Removing a team's last role removes the team.
    """
    old = t.roles[index]
    if sum(1 for r in t.roles if r.key[0] == old.key[0]) == 1:
        return remove_team(t, teams, old.team)

    def same(team: str | None, role: str | None) -> bool:
        return _is(team, old.team) and _is(role, old.role)

    t = copy_template(t)
    del t.roles[index]
    for _key, (_name_, offs) in t.week_types.items():
        offs[:] = [o for o in offs if not same(o.team, o.role)]
    t.constraints = [c for c in t.constraints if not same(c.team, c.role)]
    t.combine = [c for c in t.combine if not (same(c.team, c.role) or same(c.team, c.with_role))]
    if teams is not None:
        teams = teams_from_entries((e for e in teams.entries if not same(e.team, e.role)), teams.source)
    return t, teams


def set_role_count(t: Template, index: int, min_people: object, max_people: object) -> Template:
    """Set how many people a role needs: ``min_people`` required, up to ``max_people``."""
    lo = _whole_number(min_people, "The number of people", 0)
    hi = _whole_number(max_people, "The most people", 0)  # 0: filled by hand only
    if hi < lo:
        raise EditError(f"The most people ({hi}) can't be less than the number needed ({lo}).")
    t = copy_template(t)
    t.roles[index] = replace(t.roles[index], min_people=lo, max_people=hi)
    return t


# ----- week types -----


def add_week_type(t: Template) -> Template:
    t = copy_template(t)
    name = _unique(NEW_WEEK_TYPE, set(t.week_types))
    t.week_types[norm(name)] = (name, [])
    return t


def rename_week_type(t: Template, key: str, new: str) -> Template:
    new = _name(new, "week type")
    if norm(new) != key and norm(new) in t.week_types:
        raise EditError(f"There is already a week type called {new}.")
    t = copy_template(t)
    t.week_types = {
        (norm(new) if k == key else k): ((new, offs) if k == key else (name, offs))
        for k, (name, offs) in t.week_types.items()
    }
    return t


def remove_week_type(t: Template, key: str) -> Template:
    t = copy_template(t)
    del t.week_types[key]
    return t


def add_week_type_off(t: Template, key: str, team: str, role: str | None = None) -> Template:
    """Switch off a whole team (``role`` None) or one role in a week type."""
    t = copy_template(t)
    name, offs = t.week_types[key]
    if any(_is(o.team, team) and (norm(o.role) == norm(role)) for o in offs):
        what = f"{team} / {role}" if role else team
        raise EditError(f"{name} already switches off {what}.")
    offs.append(WeekTypeOff(team, role or None))
    return t


def remove_week_type_off(t: Template, key: str, index: int) -> Template:
    t = copy_template(t)
    del t.week_types[key][1][index]
    return t


# ----- constraints -----


def scopes(t: Template, rule: Rule) -> list[Scope]:
    """The teams and roles a constraint with this rule can apply to, (None, None) meaning any role."""
    teams = [(team, None) for team in t.team_names()]
    roles = [(r.team, r.role) for r in t.roles]
    if rule is Rule.TEAM_FREQUENCY:
        return teams
    if rule is Rule.ROLE_FREQUENCY:
        return roles
    if rule is Rule.CONSECUTIVE:
        return [(None, None)] + teams + roles
    return [(None, None)]


def scope_label(scope: Scope) -> str:
    team, role = scope
    if team is None:
        return "any role"
    return f"{team} / {role}" if role else team


def add_constraint(t: Template, rule: Rule, strength: Strength) -> Template:
    """Add a constraint with sensible defaults, for the first team or role it can apply to."""
    choices = scopes(t, rule)
    if not choices:
        raise EditError("Add a team first.")
    team, role = choices[0]
    t = copy_template(t)
    t.constraints.append(
        ConstraintDef(
            rule=rule,
            team=team,
            role=role,
            per_weeks=DEFAULT_PER_WEEKS.get(rule),
            strength=strength,
            weight=DEFAULT_WEIGHT if strength is Strength.SOFT else 0,
        )
    )
    return t


_KEEP = object()


def update_constraint(
    t: Template,
    index: int,
    *,
    scope: Scope | object = _KEEP,
    per_weeks: object = _KEEP,
    strength: Strength | object = _KEEP,
    weight: object = _KEEP,
    enabled: bool | object = _KEEP,
) -> Template:
    """Change one constraint. Only the arguments given are changed.

    Making a HARD constraint SOFT gives it the default weight, as a SOFT one needs a weight.
    """
    c = t.constraints[index]
    changes: dict[str, object] = {}
    if scope is not _KEEP:
        team, role = scope  # type: ignore[misc]
        if (team, role) not in scopes(t, c.rule) and not (
            # A scope that isn't in the template (e.g. from an uploaded file with errors) may be kept.
            (team, role) == (c.team, c.role)
        ):
            raise EditError(f"{scope_label((team, role))} can't be used for this constraint.")
        changes.update(team=team, role=role)
    if per_weeks is not _KEEP:
        if c.rule not in FREQUENCY_RULES:
            raise EditError("Only the frequency constraints have a number of weeks.")
        changes["per_weeks"] = _whole_number(per_weeks, "The number of weeks", 1)
    if strength is not _KEEP:
        changes["strength"] = strength
        if strength is Strength.SOFT and c.weight < 1:
            changes["weight"] = DEFAULT_WEIGHT
    if weight is not _KEEP:
        if changes.get("strength", c.strength) is not Strength.SOFT:
            raise EditError("Only soft constraints have a weight.")
        changes["weight"] = _whole_number(weight, "The weight", 1)
    if enabled is not _KEEP:
        changes["enabled"] = bool(enabled)
    t = copy_template(t)
    t.constraints[index] = replace(c, **changes)
    return t


def remove_constraint(t: Template, index: int) -> Template:
    t = copy_template(t)
    del t.constraints[index]
    return t


# ----- roles one person can do in the same week (COMBINE rows) -----


def add_combine(t: Template, team: str, role: str, with_role: str) -> Template:
    """Let one person fill both roles of the team in the same week."""
    roles = {r.key for r in t.roles}
    for name in (role, with_role):
        if (norm(team), norm(name)) not in roles:
            raise EditError(f"{team} has no role called {name}.")
    if _is(role, with_role):
        raise EditError("Choose two different roles.")
    c = CombineDef(_team_spelling(t, team), _role_spelling(t, team, role), _role_spelling(t, team, with_role))
    if any(other.keys == c.keys for other in t.combine):
        raise EditError(f"{c.role} and {c.with_role} can already be done together.")
    t = copy_template(t)
    t.combine.append(c)
    return t


def remove_combine(t: Template, index: int) -> Template:
    t = copy_template(t)
    del t.combine[index]
    return t


def _role_spelling(t: Template, team: str, role: str) -> str:
    return next((r.role for r in t.roles if r.key == (norm(team), norm(role))), role)


# ----- teams list -----


def role_choices(t: Template | None) -> list[tuple[str, str]]:
    """Every (team, role) in the template, in template order: what people can be put down for."""
    return [] if t is None else [(r.team, r.role) for r in t.roles]


def person_roles(teams: TeamsList, name: str) -> list[tuple[str, str]]:
    """A person's (team, role)s as written in the teams list, in file order, without repeats."""
    seen: dict[tuple[str, str], tuple[str, str]] = {}
    for e in teams.entries:
        if _is(e.name, name):
            seen.setdefault((norm(e.team), norm(e.role)), (e.team, e.role))
    return list(seen.values())


def add_person(teams: TeamsList, name: str, team: str, role: str) -> TeamsList:
    """Add someone to the teams list. A person needs at least one role to be on it."""
    name = _name(name, "person")
    if norm(name) in teams.people:
        raise EditError(f"{teams.people[norm(name)].name} is already on the teams list.")
    return teams_from_entries([*teams.entries, TeamEntry(name, team, role)], teams.source)


def rename_person(teams: TeamsList, old: str, new: str) -> TeamsList:
    new = _name(new, "person")
    if norm(new) != norm(old) and norm(new) in teams.people:
        raise EditError(f"{teams.people[norm(new)].name} is already on the teams list.")
    return teams_from_entries(
        (replace(e, name=new) if _is(e.name, old) else e for e in teams.entries), teams.source
    )


def remove_person(teams: TeamsList, name: str) -> TeamsList:
    return teams_from_entries((e for e in teams.entries if not _is(e.name, name)), teams.source)


def set_person_roles(teams: TeamsList, name: str, roles: Iterable[tuple[str, str]]) -> TeamsList:
    """Make a person's roles exactly ``roles`` (team, role), keeping the rows they already have."""
    roles = list(roles)
    if not roles:
        raise EditError(f"{name} needs at least one role. To take them off the teams list, delete them.")
    wanted = {(norm(team), norm(role)) for team, role in roles}
    entries = [e for e in teams.entries if not _is(e.name, name) or (norm(e.team), norm(e.role)) in wanted]
    have = {(norm(e.team), norm(e.role)) for e in entries if _is(e.name, name)}
    spelling = next((e.name for e in teams.entries if _is(e.name, name)), name)
    new = []
    for team, role in roles:
        key = (norm(team), norm(role))
        if key not in have:
            have.add(key)
            new.append(TeamEntry(spelling, team, role))
    last = max((i for i, e in enumerate(entries) if _is(e.name, name)), default=len(entries) - 1)
    entries[last + 1:last + 1] = new
    return teams_from_entries(entries, teams.source)


__all__ = [
    "DEFAULT_WEIGHT",
    "EditError",
    "Scope",
    "add_constraint",
    "add_person",
    "add_role",
    "add_team",
    "add_week_type",
    "add_week_type_off",
    "copy_template",
    "new_teams",
    "new_template",
    "person_roles",
    "remove_constraint",
    "remove_person",
    "remove_role",
    "remove_team",
    "remove_week_type",
    "remove_week_type_off",
    "rename_person",
    "rename_role",
    "rename_team",
    "rename_week_type",
    "role_choices",
    "scope_label",
    "scopes",
    "set_person_roles",
    "set_role_count",
    "teams_from_entries",
    "update_constraint",
]
