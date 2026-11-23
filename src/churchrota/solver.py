"""Builds a rota with OR-Tools CP-SAT.

Hard constraints are never broken; leaving a slot empty is always allowed, so
a rota is always produced. The objectives from ``docs/plan.md`` are solved
lexicographically, one phase at a time. After each phase its result is fixed
as a constraint (and the solution passed on as a hint) before the next:

1. Fill as many required slots (up to ``min_people``) as possible.
2. Minimise the weighted soft-constraint penalties.
3. Fairness, part 1: minimise, summed over teams, the most times any one
   person serves on that team.
4. Fill as many optional slots (up to ``max_people``) as possible.
5. Fairness, part 2: minimise the sum, over people and teams, of the square
   of the number of times each person serves on each team.

Fairness is split around the optional-slot phase because a single "sum of
squares" measure would always be made worse by an extra assignment, so no
optional slot would ever be filled. The max-load measure is not made worse
by giving an optional slot to someone who serves less than the busiest
person, and the final sum-of-squares phase then evens out the rest.

A partially filled rota can be passed in. Its names are kept exactly where
they are and the solver fills only the empty cells. Pre-filled names are
constants in the model (see ``ModelContext``): they count towards slot
numbers, frequency limits, consecutive weeks, pairing and fairness. A
pre-fill that breaks a hard constraint is still kept; the constraint then
only stops the solver adding anything that would break it further.

Search runs on several threads with a wall-clock time limit. With the same
inputs and seed the result is the same whenever every phase finishes
(OPTIMAL) within its share of the time. A phase stopped by the time limit can
end at a different, equally valid, rota. CP-SAT's deterministic modes
(interleaved search with a deterministic time limit, or a single worker) were
tried on the example data and were far too slow to be useful.
"""

from __future__ import annotations

import time
from collections import Counter, defaultdict
from dataclasses import dataclass, field

from ortools.sat.python import cp_model

from .constraints import CheckContext, Constraint, ModelContext, Scope, build_constraints
from .models import Rota
from .problem import Problem

# Share of the time limit given to each phase. Time a phase doesn't use is
# passed on to the later phases.
PHASES = [
    ("Fill required slots", 0.30, "max"),
    ("Soft constraint penalties", 0.25, "min"),
    ("Fairness: busiest person per team", 0.10, "min"),
    ("Fill optional slots", 0.10, "max"),
    ("Fairness: spread within teams", 0.25, "min"),
]


@dataclass
class PhaseResult:
    name: str
    status: str
    value: int | None
    seconds: float


@dataclass
class SolveResult:
    rota: Rota
    phases: list[PhaseResult] = field(default_factory=list)


def solve(
    problem: Problem,
    time_limit: float = 60.0,
    seed: int = 0,
    workers: int = 8,
    constraints: list[Constraint] | None = None,
    partial: Rota | None = None,
) -> SolveResult:
    """Solve the problem. ``partial`` is a partially filled rota whose names are kept."""
    if constraints is None:
        constraints = build_constraints(problem)

    model = cp_model.CpModel()
    m = ModelContext(problem, model)

    # Pre-filled cells. Names not on the teams list take up their slot but
    # count towards no person's constraints.
    base = problem.align_rota(partial) if partial is not None else problem.empty_rota()
    prefilled = CheckContext(problem, base).assignments
    prefilled_per_slot = Counter((a.role, a.date) for a in prefilled)
    for a in prefilled:
        if problem.on_teams_list(a.person):
            m.add_fixed(a.person, a.role, a.date)

    # Assignment variables, only where the built-in constraints allow them.
    # Someone pre-filled on a date can only take roles that combine with
    # every one of their pre-filled roles (COMBINE rows).
    for person in problem.people:
        for d in problem.dates:
            pinned = m.fixed.get((person, d), [])
            for r in problem.roles:
                if r.manual:
                    continue  # filled by hand only
                if pinned and not all(problem.can_combine(r.key, f) for f in pinned):
                    continue
                if all(c.allows(problem, person, r.key, d) for c in constraints):
                    m.add_var(person, r.key, d)

    for c in constraints:
        c.add_to_model(m)

    # Number of people on each role each date, and how many of those fill required slots.
    required_terms = []
    total_terms = []
    prefilled_active = 0  # pre-filled cells on weeks their role is needed
    for r in problem.roles:
        for d in problem.dates:
            if not problem.active(r.key, d):
                continue
            vs = [m.x[(p, r.key, d)] for p in problem.people if (p, r.key, d) in m.x]
            fixed = prefilled_per_slot[(r.key, d)]
            if not vs and not fixed:
                continue
            m.at_most(vs, fixed, r.max_people)
            filled = model.new_int_var(0, min(r.min_people, len(vs) + fixed), f"req[{r.key}|{d}]")
            model.add(filled <= sum(vs) + fixed)
            required_terms.append(filled)
            total_terms.extend(vs)
            prefilled_active += fixed

    penalty_expr = sum(w * v for w, v in m.penalties) if m.penalties else 0

    # Weeks served per person per team.
    teams = sorted({r.key[0] for r in problem.roles})
    max_load_terms = []
    square_terms = []
    for team in teams:
        scope = Scope(team)
        team_max = model.new_int_var(0, len(problem.dates) + len(prefilled), f"maxload[{team}]")
        max_load_terms.append(team_max)
        for person in problem.people:
            vs, fixed = [], 0
            for d in problem.dates:
                free, const = m.serving(person, d, scope)
                vs.extend(free)
                fixed += const
            if not vs and not fixed:
                continue
            # count = b_1 + ... + b_ub with b_1 >= b_2 >= ..., so that
            # count^2 = sum((2k - 1) * b_k): a linear form CP-SAT handles well.
            ub = len(vs) + fixed
            steps = [model.new_bool_var(f"step[{person}|{team}|{k}]") for k in range(1, ub + 1)]
            for prev, nxt in zip(steps, steps[1:]):
                model.add_implication(nxt, prev)
            count = sum(vs) + fixed
            model.add(sum(steps) == count)
            model.add(team_max >= count)
            square_terms.extend((2 * k - 1) * b for k, b in enumerate(steps, start=1))

    objectives = [
        sum(required_terms) if required_terms else 0,
        penalty_expr,
        sum(max_load_terms) if max_load_terms else 0,
        sum(total_terms) + prefilled_active if total_terms else 0,
        sum(square_terms) if square_terms else 0,
    ]

    all_vars = list(m.x.values())
    solution = {v.index: 0 for v in all_vars}  # empty rota: always feasible
    phases: list[PhaseResult] = []
    deadline = time.monotonic() + max(time_limit, 0.1)
    remaining_share = sum(share for _, share, _ in PHASES)

    for (name, share, sense), objective in zip(PHASES, objectives):
        started = time.monotonic()
        budget = max(0.05, (deadline - started) * share / remaining_share)
        remaining_share -= share

        if isinstance(objective, int):  # nothing to optimise in this phase
            phases.append(PhaseResult(name, "TRIVIAL", objective, 0.0))
            continue

        if sense == "max":
            model.maximize(objective)
        else:
            model.minimize(objective)
        model.clear_hints()
        for v in all_vars:
            model.add_hint(v, solution[v.index])

        solver = cp_model.CpSolver()
        solver.parameters.max_time_in_seconds = budget
        solver.parameters.random_seed = seed
        solver.parameters.num_workers = workers
        status = solver.solve(model)

        if status in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            value = round(solver.objective_value)
            solution = {v.index: solver.value(v) for v in all_vars}
            # Fix this phase's result before moving on.
            if sense == "max":
                model.add(objective >= value)
            else:
                model.add(objective <= value)
            phases.append(PhaseResult(name, solver.status_name(status), value, time.monotonic() - started))
        else:
            # No better solution found in time: keep the previous one.
            phases.append(PhaseResult(name, solver.status_name(status), None, time.monotonic() - started))

    return SolveResult(_to_rota(problem, m, solution, base), phases)


def _to_rota(problem: Problem, m: ModelContext, solution: dict[int, int], base: Rota) -> Rota:
    """The base rota (pre-fills in place) with solver assignments in its empty cells."""
    rota = Rota(dates=list(base.dates), rows=list(base.rows), cells=dict(base.cells))
    rows_of: dict = defaultdict(list)
    for i, row in enumerate(rota.rows):
        rows_of[row.role_key].append(i)
    chosen: dict = defaultdict(list)
    for (person, role, d), v in m.x.items():
        if solution.get(v.index, 0):
            chosen[(role, d)].append(problem.name(person))
    for (role, d), names in chosen.items():
        empty = [i for i in rows_of[role] if rota.get(i, d) == ""]
        # The capacity constraint guarantees there are enough empty cells.
        for i, name in zip(empty, sorted(names, key=str.casefold)):
            rota.cells[(i, d)] = name
    return rota

