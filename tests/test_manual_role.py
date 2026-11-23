"""A role needing 0 people: it keeps one rota row, the solver leaves it alone,
and names put there by hand still count towards the rules."""

from churchrota.constraints import Frequency, check_rota, fill_counts, unfilled_required
from churchrota.gui import editing as ed
from churchrota.solver import solve
from conftest import constraint, role
from test_constraints import D, assign, kinds


def test_manual_role_has_a_row_but_the_solver_leaves_it_empty(make_problem):
    p = make_problem([role("Music", "Lead"), role("Music", "Guest", 0, 0)],
                     {"Ann": [("Music", "Lead"), ("Music", "Guest")], "Bob": [("Music", "Guest")]})
    rota = p.empty_rota()
    assert [(r.role, r.slot) for r in rota.rows] == [("Lead", 1), ("Guest", 1)]
    result = solve(p, time_limit=5, seed=1, workers=4)
    assert not any(result.rota.filled(1, d) for d in D)
    assert unfilled_required(p, result.rota) == []
    counts = fill_counts(p, result.rota)
    assert (counts.optional_filled, counts.optional_total) == (0, 0)


def test_hand_filled_name_is_kept_and_counts(make_problem):
    p = make_problem([role("Music", "Lead"), role("Music", "Guest", 0, 0),
                      constraint("TEAM_FREQUENCY", team="Music", per_weeks=4)],
                     {"Ann": [("Music", "Lead"), ("Music", "Guest")], "Bob": [("Music", "Lead")]})
    partial = p.empty_rota()
    assign(p, partial, "Music", "Guest", 1, D[0], "Ann")
    rota = solve(p, time_limit=5, seed=1, workers=4, partial=partial).rota
    assert rota.get(1, D[0]) == "Ann"
    assert not [v for v in check_rota(p, rota) if v.hard]
    assert sum(1 for d in D if rota.get(0, d) == "Ann") == 0  # her one Music week is used up
    counts = fill_counts(p, rota)
    assert counts.optional_filled == 0  # a hand-filled name isn't an optional slot

    assign(p, rota, "Music", "Lead", 1, D[2], "Ann")
    assert kinds([v for v in check_rota(p, rota) if v.hard]) == {Frequency: 1}


def test_count_can_be_set_to_zero(make_problem):
    p = make_problem([role("Music", "Lead")], {"Ann": [("Music", "Lead")]})
    t = ed.set_role_count(p.template, 0, 0, 0)
    assert (t.roles[0].min_people, t.roles[0].max_people, t.roles[0].manual) == (0, 0, True)
