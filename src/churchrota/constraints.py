"""Constraint definitions, shared by the solver and the rota checker.

Each constraint knows how to

* ``check`` a finished rota and report the ways it is broken, and
* ``add_to_model`` itself to the CP-SAT model built by the solver.

Keeping both next to each other means the solver optimises exactly what the
checker reports. Built-in constraints (availability, eligibility, one role per
week unless the template's COMBINE rows allow the pair, week types) are always
hard.

Frequency, consecutive-week, pairing and fairness rules count *weeks served*,
not cells: someone who leads, sings and plays guitar on one date has served
once that week. Configurable ones come from the template's
CONSTRAINT rows and can be hard or soft.
"""

from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date

from ortools.sat.python import cp_model

from .models import OFF, ConstraintDef, LinkType, RoleKey, Rota, Rule, Strength, norm
from .problem import Problem


# ---------------------------------------------------------------------------
# Results and contexts
# ---------------------------------------------------------------------------


@dataclass
class Violation:
    constraint: "Constraint"
    message: str
    people: tuple[str, ...] = ()
    dates: tuple[date, ...] = ()
    penalty: int = 0  # weight-adjusted cost; 0 for hard violations

    @property
    def hard(self) -> bool:
        return self.constraint.hard


@dataclass(frozen=True)
class Assignment:
    person: str  # normalised name
    name: str  # name as displayed
    role: RoleKey
    date: date
    row: int


class CheckContext:
    """A rota seen as a list of assignments, for checking."""

    def __init__(self, problem: Problem, rota: Rota):
        self.problem = problem
        self.rota = rota
        self.assignments: list[Assignment] = []
        for (i, d), value in sorted(rota.cells.items(), key=lambda kv: (kv[0][1], kv[0][0])):
            if not value.strip() or value.strip() == OFF:
                continue
            key = norm(value)
            name = problem.display.get(key, value.strip())
            self.assignments.append(Assignment(key, name, rota.rows[i].role_key, d, i))
        self.by_person_date: dict[tuple[str, date], list[Assignment]] = defaultdict(list)
        self.names: dict[str, str] = {}
        for a in self.assignments:
            self.by_person_date[(a.person, a.date)].append(a)
            self.names[a.person] = a.name

    def people(self) -> list[str]:
        return sorted(self.names)

    def roles_on(self, person: str, d: date) -> list[RoleKey]:
        return [a.role for a in self.by_person_date.get((person, d), [])]


class ModelContext:
    """The CP-SAT model under construction.

    ``x[(person, role, date)]`` is 1 if the person fills one slot of that role
    on that date. Variables exist only where the built-in constraints allow an
    assignment, so missing keys mean "not possible".

    Pre-filled cells (from a partial rota) are not variables but constants in
    ``fixed``. They count towards every constraint, but may already break hard
    ones. Hard constraints therefore only limit the free variables, by as much
    as the pre-fills leave room for (``at_most``), so the model is never made
    infeasible by a pre-fill. Someone with pre-filled cells on a date gets
    variables that date only for roles the template lets them combine with
    every pre-filled one.
    """

    def __init__(self, problem: Problem, model: cp_model.CpModel):
        self.problem = problem
        self.model = model
        self.x: dict[tuple[str, RoleKey, date], cp_model.IntVar] = {}
        self.by_person_date: dict[tuple[str, date], list[tuple[RoleKey, cp_model.IntVar]]] = defaultdict(list)
        # Pre-filled roles of people on the teams list (a role twice if pre-filled twice).
        self.fixed: dict[tuple[str, date], list[RoleKey]] = defaultdict(list)
        self.penalties: list[tuple[int, cp_model.IntVar]] = []  # (weight, variable)
        self._serves: dict[tuple[str, date, "Scope | None"], cp_model.IntVar] = {}

    def add_var(self, person: str, role: RoleKey, d: date) -> None:
        v = self.model.new_bool_var(f"x[{person}|{role[0]}|{role[1]}|{d}]")
        self.x[(person, role, d)] = v
        self.by_person_date[(person, d)].append((role, v))

    def add_fixed(self, person: str, role: RoleKey, d: date) -> None:
        self.fixed[(person, d)].append(role)

    def is_fixed(self, person: str, d: date) -> bool:
        return bool(self.fixed.get((person, d)))

    def vars_for(self, person: str, d: date, scope: "Scope | None" = None) -> list[cp_model.IntVar]:
        """Free (not pre-filled) assignment variables of the person on the date."""
        return [
            v for role, v in self.by_person_date.get((person, d), []) if scope is None or scope.matches(role)
        ]

    def fixed_count(self, person: str, d: date, scope: "Scope | None" = None) -> int:
        """Pre-filled cells of the person on the date, in scope."""
        return sum(1 for role in self.fixed.get((person, d), []) if scope is None or scope.matches(role))

    def serving(
        self, person: str, d: date, scope: "Scope | None" = None
    ) -> tuple[list[cp_model.IntVar], int]:
        """Whether the person serves in scope on the date, as (free variables, constant).

        The constant is 1 if a pre-filled cell is in scope (and then the free
        list is empty), otherwise 0. The sum is 0 or 1: when the person could
        fill several roles in scope together (COMBINE pairs), the free list is
        a single variable that is 1 if any of them is.
        """
        if self.fixed_count(person, d, scope):
            return [], 1
        items = [(r, v) for r, v in self.by_person_date.get((person, d), []) if scope is None or scope.matches(r)]
        free = [v for _, v in items]
        combinable = any(
            self.problem.can_combine(a, b) for i, (a, _) in enumerate(items) for b, _ in items[i + 1 :]
        )
        if not combinable:
            return free, 0  # OneRolePerWeek keeps their sum at most 1
        key = (person, d, scope)
        if key not in self._serves:
            y = self.model.new_bool_var(f"serves[{person}|{d}|{scope}]")
            self.model.add_max_equality(y, free)
            self._serves[key] = y
        return [self._serves[key]], 0

    def at_most(self, free: list[cp_model.IntVar], const: int, limit: int) -> None:
        """Hard ``sum(free) + const <= limit``, relaxed so pre-fills can't make it infeasible.

        If the pre-filled constant already reaches or breaks the limit, the
        free variables are held at 0: the solver adds nothing more.
        """
        if free:
            self.model.add(sum(free) <= max(0, limit - const))

    def penalty_var(self, weight: int, ub: int, name: str) -> cp_model.IntVar:
        v = self.model.new_int_var(0, ub, name)
        self.penalties.append((weight, v))
        return v


@dataclass(frozen=True)
class Scope:
    """Which roles a constraint counts: one role, one team, or everything."""

    team: str | None = None  # normalised
    role: str | None = None  # normalised

    def matches(self, role: RoleKey) -> bool:
        if self.team is None:
            return True
        if role[0] != self.team:
            return False
        return self.role is None or role[1] == self.role

    def active_dates(self, problem: Problem) -> list[date]:
        """Rota dates on which at least one role in scope is needed."""
        return [
            d for d in problem.dates if any(self.matches(r.key) and problem.active(r.key, d) for r in problem.roles)
        ]

    def describe(self, problem: Problem) -> str:
        if self.team is None:
            return "any role"
        team = next((r.team for r in problem.roles if r.key[0] == self.team), self.team)
        if self.role is None:
            return team
        role = problem.role_by_key.get((self.team, self.role))
        return role.label if role else f"{team} / {self.role}"


# ---------------------------------------------------------------------------
# Base class
# ---------------------------------------------------------------------------


@dataclass
class Constraint:
    hard: bool = True
    weight: int = 0
    description: str = ""

    def check(self, ctx: CheckContext) -> list[Violation]:  # pragma: no cover - abstract
        raise NotImplementedError

    def add_to_model(self, m: ModelContext) -> None:
        """Add hard constraints or penalty terms. Built-ins act through ``allows`` instead."""

    def allows(self, problem: Problem, person: str, role: RoleKey, d: date) -> bool:
        """Can this single assignment exist at all? Used to prune solver variables."""
        return True

    def _penalty(self, units: int) -> int:
        return 0 if self.hard else units * self.weight

    def _strength_text(self) -> str:
        return "hard" if self.hard else f"soft, weight {self.weight}"

    def reason(self, v: Violation, problem: Problem, name: str) -> str:
        """A short reason, from the point of view of ``name``, for why ``v`` is broken."""
        return self.description


# ---------------------------------------------------------------------------
# Built-in constraints (always hard)
# ---------------------------------------------------------------------------


@dataclass
class Eligibility(Constraint):
    description: str = "Only eligible roles"

    def reason(self, v, problem, name):
        return "not on the teams list" if not problem.on_teams_list(norm(name)) else "not eligible for this role"

    def allows(self, problem, person, role, d):
        return problem.eligible(person, role)

    def check(self, ctx):
        out = []
        for a in ctx.assignments:
            if not ctx.problem.on_teams_list(a.person):
                msg = f"{a.name} is not on the teams list ({_role_label(ctx.problem, a.role)}, {a.date})"
            elif not ctx.problem.eligible(a.person, a.role):
                msg = f"{a.name} is not eligible for {_role_label(ctx.problem, a.role)} ({a.date})"
            else:
                continue
            out.append(Violation(self, msg, (a.name,), (a.date,)))
        return out


@dataclass
class Availability(Constraint):
    description: str = "Only on available weeks"

    def reason(self, v, problem, name):
        return "unavailable this week"

    def allows(self, problem, person, role, d):
        return problem.available(person, d)

    def check(self, ctx):
        return [
            Violation(self, f"{a.name} is unavailable on {a.date} ({_role_label(ctx.problem, a.role)})", (a.name,), (a.date,))
            for a in ctx.assignments
            if not ctx.problem.available(a.person, a.date)
        ]


@dataclass
class WeekTypeRule(Constraint):
    description: str = "Roles switched off by the week type"

    def reason(self, v, problem, name):
        return "role not needed this week"

    def allows(self, problem, person, role, d):
        return problem.active(role, d)

    def check(self, ctx):
        out = []
        for a in ctx.assignments:
            if not ctx.problem.active(a.role, a.date):
                wt = ctx.problem.week_type_of.get(a.date) or "this week"
                out.append(
                    Violation(
                        self,
                        f"{a.name} is assigned to {_role_label(ctx.problem, a.role)} on {a.date}, "
                        f"which is switched off for {wt}",
                        (a.name,),
                        (a.date,),
                    )
                )
        return out


@dataclass
class OneRolePerWeek(Constraint):
    """One role per week, except pairs of roles the template's COMBINE rows allow."""

    description: str = "At most one role per week"

    def reason(self, v, problem, name):
        return "already allocated this week"

    def add_to_model(self, m):
        # Variables of someone with a pre-fill that date only exist for roles
        # that combine with it (see the solver), so only free pairs matter.
        for (person, d), items in m.by_person_date.items():
            if len(items) < 2:
                continue
            clashes = [
                (va, vb)
                for i, (a, va) in enumerate(items)
                for b, vb in items[i + 1 :]
                if not m.problem.can_combine(a, b)
            ]
            if len(clashes) == len(items) * (len(items) - 1) // 2:
                m.model.add(sum(v for _, v in items) <= 1)  # nothing combines
            else:
                for va, vb in clashes:
                    m.model.add(va + vb <= 1)

    def check(self, ctx):
        out = []
        for (person, d), items in sorted(ctx.by_person_date.items(), key=lambda kv: (kv[0][1], kv[0][0])):
            clash = any(
                not ctx.problem.can_combine(a.role, b.role) for i, a in enumerate(items) for b in items[i + 1 :]
            )
            if clash:
                roles = ", ".join(_role_label(ctx.problem, a.role) for a in items)
                out.append(Violation(self, f"{items[0].name} has {len(items)} roles on {d}: {roles}", (items[0].name,), (d,)))
        return out


# ---------------------------------------------------------------------------
# Configurable constraints
# ---------------------------------------------------------------------------


@dataclass
class Frequency(Constraint):
    """At most ceil(W / per_weeks) weeks served in scope, W = dates the scope is needed."""

    scope: Scope = field(default_factory=Scope)
    per_weeks: int = 1
    limit: int = 0

    def reason(self, v, problem, name):
        if self.scope.team is None:
            where = ""
        elif self.scope.role is None:
            where = f" on {self.scope.describe(problem)}"
        else:
            where = f" as {self.scope.describe(problem)}"
        return f"already at maximum{where} this term (max {self.limit})"

    def check(self, ctx):
        counts: dict[str, set[date]] = defaultdict(set)
        for a in ctx.assignments:
            if self.scope.matches(a.role):
                counts[a.person].add(a.date)
        out = []
        for person in sorted(counts):
            dates = counts[person]
            excess = len(dates) - self.limit
            if excess > 0:
                name = ctx.names[person]
                out.append(
                    Violation(
                        self,
                        f"{name} serves {len(dates)} times on {self.scope.describe(ctx.problem)} "
                        f"(limit {self.limit})",
                        (name,),
                        tuple(sorted(dates)),
                        self._penalty(excess),
                    )
                )
        return out

    def add_to_model(self, m):
        for person in m.problem.people:
            terms, fixed = [], 0
            for d in m.problem.dates:
                free, const = m.serving(person, d, self.scope)
                terms.extend(free)
                fixed += const
            if len(terms) + fixed <= self.limit:
                continue
            if self.hard:
                m.at_most(terms, fixed, self.limit)
            else:
                excess = m.penalty_var(self.weight, len(terms) + fixed - self.limit, f"freq_excess[{person}]")
                m.model.add(excess >= sum(terms) + fixed - self.limit)


@dataclass
class Consecutive(Constraint):
    """Discourages serving (in scope) on two consecutive rota dates."""

    scope: Scope = field(default_factory=Scope)

    def reason(self, v, problem, name):
        where = "" if self.scope.team is None else f" on {self.scope.describe(problem)}"
        return f"serving{where} the week before or after"

    def check(self, ctx):
        dates = ctx.problem.dates
        out = []
        for person in ctx.people():
            serving = [any(self.scope.matches(r) for r in ctx.roles_on(person, d)) for d in dates]
            for i in range(len(dates) - 1):
                if serving[i] and serving[i + 1]:
                    name = ctx.names[person]
                    out.append(
                        Violation(
                            self,
                            f"{name} serves on {self.scope.describe(ctx.problem)} on consecutive weeks "
                            f"{dates[i]} and {dates[i + 1]}",
                            (name,),
                            (dates[i], dates[i + 1]),
                            self._penalty(1),
                        )
                    )
        return out

    def add_to_model(self, m):
        dates = m.problem.dates
        for person in m.problem.people:
            for d1, d2 in zip(dates, dates[1:]):
                (a, ca), (b, cb) = m.serving(person, d1, self.scope), m.serving(person, d2, self.scope)
                if not (a or ca) or not (b or cb):
                    continue  # can't serve on one of the two weeks
                if self.hard:
                    m.at_most(a + b, ca + cb, 1)
                else:
                    z = m.penalty_var(self.weight, 1, f"consec[{person}|{d1}]")
                    m.model.add(z >= sum(a) + sum(b) + ca + cb - 1)


@dataclass
class Pairing(Constraint):
    """Pairing links from the unavailability file: SAME or OPPOSITE weeks."""

    def reason(self, v, problem, name):
        others = [p for p in v.people if norm(p) != norm(name)] or list(v.people)
        other = others[0] if others else "their partner"
        keys = {norm(p) for p in v.people}
        pair = next((p for p in problem.pairs if {p.a, p.b} == keys), None)
        if pair is not None and pair.link_type is LinkType.OPPOSITE:
            return f"{other} is serving this week (asked for opposite weeks)"
        return f"{other} isn't serving this week (asked for the same weeks)"

    def check(self, ctx):
        out = []
        for pair in ctx.problem.pairs:
            na, nb = ctx.problem.name(pair.a), ctx.problem.name(pair.b)
            for d in ctx.problem.dates:
                sa = bool(ctx.roles_on(pair.a, d))
                sb = bool(ctx.roles_on(pair.b, d))
                if pair.link_type is LinkType.SAME and sa != sb:
                    who, other = (na, nb) if sa else (nb, na)
                    msg = f"{who} serves on {d} but {other} (same weeks) does not"
                elif pair.link_type is LinkType.OPPOSITE and sa and sb:
                    msg = f"{na} and {nb} (opposite weeks) both serve on {d}"
                else:
                    continue
                out.append(Violation(self, msg, (na, nb), (d,), self._penalty(1)))
        return out

    def add_to_model(self, m):
        for pair in m.problem.pairs:
            for d in m.problem.dates:
                (a, ca), (b, cb) = m.serving(pair.a, d), m.serving(pair.b, d)
                sa, sb = sum(a) + ca, sum(b) + cb
                if pair.link_type is LinkType.SAME:
                    if not (a or ca or b or cb):
                        continue  # neither can serve
                    if self.hard:
                        # With a pre-fill on either side the other isn't forced to
                        # serve (it might not be possible); the checker reports it.
                        if not (ca or cb):
                            m.model.add(sa == sb)
                    else:
                        z = m.penalty_var(self.weight, 1, f"same[{pair.a}|{pair.b}|{d}]")
                        m.model.add(z >= sa - sb)
                        m.model.add(z >= sb - sa)
                else:
                    if not (a or ca) or not (b or cb):
                        continue  # they can't both serve
                    if self.hard:
                        m.at_most(a + b, ca + cb, 1)
                    else:
                        z = m.penalty_var(self.weight, 1, f"opp[{pair.a}|{pair.b}|{d}]")
                        m.model.add(z >= sa + sb - 1)


# ---------------------------------------------------------------------------
# Building the constraint list
# ---------------------------------------------------------------------------


def builtin_constraints() -> list[Constraint]:
    return [Eligibility(), Availability(), WeekTypeRule(), OneRolePerWeek()]


def from_definition(problem: Problem, cdef: ConstraintDef) -> Constraint:
    hard = cdef.strength is Strength.HARD
    weight = 0 if hard else cdef.weight
    team, role = norm(cdef.team) or None, norm(cdef.role) or None
    if cdef.rule is Rule.TEAM_FREQUENCY:
        scope = Scope(team)
    elif cdef.rule is Rule.ROLE_FREQUENCY:
        scope = Scope(team, role)
    elif cdef.rule in (Rule.TOTAL_FREQUENCY, Rule.PAIRING):
        scope = Scope()
    else:  # CONSECUTIVE: team alone, team + role, or neither
        scope = Scope(team, role if team else None)

    if cdef.rule is Rule.PAIRING:
        c: Constraint = Pairing(hard=hard, weight=weight)
        c.description = f"Pairing ({c._strength_text()})"
        return c
    if cdef.rule is Rule.CONSECUTIVE:
        c = Consecutive(hard=hard, weight=weight, scope=scope)
        c.description = f"No consecutive weeks on {scope.describe(problem)} ({c._strength_text()})"
        return c

    per_weeks = max(1, cdef.per_weeks or 1)
    w = len(scope.active_dates(problem))
    limit = math.ceil(w / per_weeks)
    c = Frequency(hard=hard, weight=weight, scope=scope, per_weeks=per_weeks, limit=limit)
    label = cdef.rule.value.replace("_", " ").capitalize()
    c.description = (
        f"{label} on {scope.describe(problem)}: once every {per_weeks} weeks, "
        f"at most {limit} in {w} weeks ({c._strength_text()})"
    )
    return c


def build_constraints(problem: Problem) -> list[Constraint]:
    """Built-in constraints followed by the template's enabled constraints."""
    configured = [from_definition(problem, c) for c in problem.template.constraints if c.enabled]
    return builtin_constraints() + configured


def _role_label(problem: Problem, role: RoleKey) -> str:
    r = problem.role_by_key.get(role)
    return r.label if r else f"{role[0]} / {role[1]}"


# ---------------------------------------------------------------------------
# Checking a rota
# ---------------------------------------------------------------------------


@dataclass
class UnfilledSlot:
    date: date
    team: str
    role: str
    missing: int  # required slots left empty
    required: int


def check_rota(problem: Problem, rota: Rota, constraints: list[Constraint] | None = None) -> list[Violation]:
    """Every way the rota breaks a constraint, hard ones first."""
    if constraints is None:
        constraints = build_constraints(problem)
    ctx = CheckContext(problem, rota)
    violations = [v for c in constraints for v in c.check(ctx)]
    return sorted(violations, key=lambda v: not v.hard)


@dataclass
class FillCounts:
    required_filled: int
    required_total: int
    optional_filled: int
    optional_total: int


def fill_counts(problem: Problem, rota: Rota) -> FillCounts:
    """How many required and optional slots the rota fills (ignoring switched-off weeks)."""
    active = [(r, d) for r in problem.roles for d in problem.dates if problem.active(r.key, d)]
    required = sum(r.min_people for r, _ in active)
    optional = sum(r.max_people - r.min_people for r, _ in active)
    counted = {r.key for r in problem.roles if not r.manual}  # names in roles filled by hand aren't slots
    filled = sum(
        1 for (i, d) in rota.cells
        if rota.filled(i, d) and rota.rows[i].role_key in counted and problem.active(rota.rows[i].role_key, d)
    )
    missing = sum(u.missing for u in unfilled_required(problem, rota))
    return FillCounts(required - missing, required, max(0, filled - (required - missing)), optional)


def unfilled_required(problem: Problem, rota: Rota) -> list[UnfilledSlot]:
    """Roles, by date, with fewer people than ``min_people`` (ignoring switched-off weeks)."""
    filled: dict[tuple[RoleKey, date], int] = defaultdict(int)
    for (i, d), value in rota.cells.items():
        if value.strip() and value.strip() != OFF:
            filled[(rota.rows[i].role_key, d)] += 1
    out = []
    for d in rota.dates:
        for r in problem.roles:
            if not problem.active(r.key, d):
                continue
            n = filled[(r.key, d)]
            if n < r.min_people:
                out.append(UnfilledSlot(d, r.team, r.role, r.min_people - n, r.min_people))
    return out
