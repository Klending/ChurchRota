"""Solver objectives on small hand-made problems."""

from collections import Counter

from churchrota.constraints import check_rota, unfilled_required
from churchrota.solver import solve
from conftest import constraint, role


def run(problem):
    result = solve(problem, time_limit=5, seed=1, workers=4)
    assert not [v for v in check_rota(problem, result.rota) if v.hard]
    return result


def counts(rota):
    return Counter(v for v in rota.cells.values() if v and v != "-")


def test_optional_slots_filled_without_raising_the_busiest_load(make_problem):
    # 4 required slots over 3 people: fairness caps everyone at 2, which still
    # leaves room for 2 optional slots.
    people = {n: [("Welcome", "Welcomer")] for n in ["Ann", "Bob", "Cat"]}
    p = make_problem([role("Welcome", "Welcomer", 1, 2)], people)
    result = run(p)
    assert sorted(counts(result.rota).values()) == [2, 2, 2]
    assert [r.slot for r in result.rota.rows] == [1, 2]


def test_optional_slots_never_outrank_fairness(make_problem):
    # Filling the optional slots would make both people serve every week,
    # raising the busiest load from 2 to 4, so they stay empty.
    people = {n: [("Welcome", "Welcomer")] for n in ["Ann", "Bob"]}
    p = make_problem([role("Welcome", "Welcomer", 1, 2)], people)
    result = run(p)
    assert sorted(counts(result.rota).values()) == [2, 2]
    assert unfilled_required(p, result.rota) == []


def test_required_slots_take_priority_over_optional(make_problem):
    # Ann can do either role but only one a week: she goes to the required one.
    p = make_problem(
        [role("Music", "Lead"), role("Welcome", "Welcomer", 0, 1)],
        {"Ann": [("Music", "Lead"), ("Welcome", "Welcomer")]},
    )
    result = run(p)
    assert all(result.rota.get(0, d) == "Ann" for d in result.rota.dates)
    assert unfilled_required(p, result.rota) == []


def test_soft_penalties_outrank_fairness(make_problem):
    p = make_problem(
        [role("Music", "Lead"), constraint("CONSECUTIVE", "SOFT", weight=1)],
        {"Ann": [("Music", "Lead")], "Bob": [("Music", "Lead")], "Cat": [("Music", "Lead")]},
    )
    result = run(p)
    assert check_rota(p, result.rota) == []
    assert result.phases[1].value == 0


def test_fairness_spreads_the_load(make_problem):
    people = {n: [("Music", "Lead")] for n in ["Ann", "Bob", "Cat", "Dan"]}
    p = make_problem([role("Music", "Lead")], people)
    result = run(p)
    assert sorted(counts(result.rota).values()) == [1, 1, 1, 1]


def test_phases_are_reported(make_problem):
    p = make_problem([role("Music", "Lead")], {"Ann": [("Music", "Lead")]})
    result = run(p)
    assert [ph.name for ph in result.phases][0] == "Fill required slots"
    assert result.phases[0].value == 4
    assert result.phases[1].status == "TRIVIAL"  # no soft constraints
