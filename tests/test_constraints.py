"""Each constraint type, on small hand-made problems: the checker reports
violations of a hand-made rota, and the solver respects the constraint."""

from collections import Counter
from datetime import date

from churchrota.constraints import (
    Availability,
    Consecutive,
    Eligibility,
    Frequency,
    OneRolePerWeek,
    Pairing,
    WeekTypeRule,
    build_constraints,
    check_rota,
    unfilled_required,
)
from churchrota.models import OFF
from churchrota.solver import solve
from conftest import DATES, constraint, date_row, person, role, week_type

D = [date.fromisoformat(d) for d in DATES]


def assign(problem, rota, team, role_name, slot, d, name):
    i = next(
        i for i, r in enumerate(rota.rows) if (r.team, r.role, r.slot) == (team, role_name, slot)
    )
    rota.cells[(i, d)] = name


def run(problem):
    result = solve(problem, time_limit=5, seed=1, workers=4)
    violations = check_rota(problem, result.rota)
    assert not [v for v in violations if v.hard], "solver broke a hard constraint"
    return result.rota, violations


def served(rota, name):
    """Dates on which name appears."""
    return sorted(d for (i, d), v in rota.cells.items() if v == name)


def kinds(violations):
    return Counter(type(v.constraint) for v in violations)


# ----- built-in constraints -----


def test_availability(make_problem):
    p = make_problem(
        [role("Music", "Lead")],
        {"Ann": [("Music", "Lead")], "Bob": [("Music", "Lead")]},
        [date_row(d) for d in DATES] + [person("Ann", f"{DATES[0]};{DATES[1]}")],
    )
    rota = p.empty_rota()
    assign(p, rota, "Music", "Lead", 1, D[0], "Ann")
    vs = check_rota(p, rota)
    assert kinds(vs) == {Availability: 1}

    rota, _ = run(p)
    assert D[0] not in served(rota, "Ann") and D[1] not in served(rota, "Ann")
    assert unfilled_required(p, rota) == []


def test_eligibility(make_problem):
    p = make_problem([role("Music", "Lead"), role("Tech", "Sound")], {"Ann": [("Music", "Lead")]})
    rota = p.empty_rota()
    assign(p, rota, "Tech", "Sound", 1, D[0], "Ann")
    assign(p, rota, "Music", "Lead", 1, D[1], "Nobody")
    vs = check_rota(p, rota)
    assert kinds(vs) == {Eligibility: 2}
    assert "not on the teams list" in vs[1].message or "not on the teams list" in vs[0].message

    rota, _ = run(p)
    sound_rows = [i for i, r in enumerate(rota.rows) if r.role == "Sound"]
    assert all(rota.get(i, d) == "" for i in sound_rows for d in D)
    assert len(unfilled_required(p, rota)) == 4  # nobody can do Sound


def test_one_role_per_week(make_problem):
    p = make_problem(
        [role("Music", "Lead"), role("Tech", "Sound")],
        {"Ann": [("Music", "Lead"), ("Tech", "Sound")]},
    )
    rota = p.empty_rota()
    assign(p, rota, "Music", "Lead", 1, D[0], "Ann")
    assign(p, rota, "Tech", "Sound", 1, D[0], "ann ")  # names match ignoring case/whitespace
    assert kinds(check_rota(p, rota)) == {OneRolePerWeek: 1}

    rota, _ = run(p)
    for d in D:
        assert sum(1 for (i, dd), v in rota.cells.items() if dd == d and v == "Ann") == 1
    assert len(unfilled_required(p, rota)) == 4  # one slot each week can't be filled


def test_week_type_switches_off_team_and_role(make_problem):
    p = make_problem(
        [
            role("Kids", "Lead"),
            role("Music", "Lead"),
            role("Music", "Band"),
            week_type("All Age", "Kids"),
            week_type("All Age", "Music", "Band"),
            week_type("Quiet"),
        ],
        {"Ann": [("Kids", "Lead")], "Bob": [("Music", "Band")], "Cat": [("Music", "Lead")]},
        [date_row(DATES[0], "All Age"), date_row(DATES[1], "quiet"), date_row(DATES[2])],
    )
    rota = p.empty_rota()
    assert rota.get(0, D[0]) == OFF and rota.get(2, D[0]) == OFF and rota.get(1, D[0]) == ""
    assign(p, rota, "Kids", "Lead", 1, D[0], "Ann")
    assert kinds(check_rota(p, rota)) == {WeekTypeRule: 1}

    rota, _ = run(p)
    assert rota.get(0, D[0]) == OFF and rota.get(2, D[0]) == OFF
    assert rota.get(1, D[0]) == "Cat"
    assert unfilled_required(p, rota) == []  # switched-off cells aren't gaps


# ----- frequency -----


def test_team_frequency_hard_counts_only_active_weeks(make_problem):
    # Kids is off on one of 4 dates, so W = 3 and once every 2 weeks gives ceil(3/2) = 2.
    p = make_problem(
        [role("Kids", "Lead"), week_type("All Age", "Kids"), constraint("TEAM_FREQUENCY", "HARD", "Kids", per_weeks=2)],
        {"Ann": [("Kids", "Lead")]},
        [date_row(DATES[0], "All Age")] + [date_row(d) for d in DATES[1:]],
    )
    freq = next(c for c in build_constraints(p) if isinstance(c, Frequency))
    assert freq.limit == 2

    rota = p.empty_rota()
    for d in D[1:]:
        assign(p, rota, "Kids", "Lead", 1, d, "Ann")
    vs = check_rota(p, rota)
    assert kinds(vs) == {Frequency: 1} and vs[0].hard

    rota, _ = run(p)
    assert len(served(rota, "Ann")) == 2
    assert len(unfilled_required(p, rota)) == 1


def test_role_frequency_only_counts_that_role(make_problem):
    p = make_problem(
        [role("Kids", "Lead"), role("Kids", "Helper"), constraint("ROLE_FREQUENCY", "HARD", "Kids", "Lead", per_weeks=4)],
        {"Ann": [("Kids", "Lead"), ("Kids", "Helper")], "Bob": [("Kids", "Lead"), ("Kids", "Helper")]},
    )
    rota, _ = run(p)
    lead_row = 0
    leads = Counter(rota.get(lead_row, d) for d in D)
    assert leads["Ann"] <= 1 and leads["Bob"] <= 1
    assert len(unfilled_required(p, rota)) == 2  # 4 Lead slots, only 2 allowed in total


def test_total_frequency(make_problem):
    p = make_problem(
        [role("Kids", "Lead"), role("Music", "Lead"), constraint("TOTAL_FREQUENCY", "HARD", per_weeks=2)],
        {"Ann": [("Kids", "Lead"), ("Music", "Lead")]},
    )
    rota, _ = run(p)
    assert len(served(rota, "Ann")) == 2


def test_soft_frequency_penalty_per_excess_assignment(make_problem):
    p = make_problem(
        [role("Music", "Lead"), constraint("TEAM_FREQUENCY", "SOFT", "Music", per_weeks=4, weight=7)],
        {"Ann": [("Music", "Lead")], "Bob": [("Music", "Lead")]},
    )
    rota = p.empty_rota()
    for d in D:
        assign(p, rota, "Music", "Lead", 1, d, "Ann")
    vs = check_rota(p, rota)
    assert len(vs) == 1 and not vs[0].hard and vs[0].penalty == 3 * 7

    # Filling required slots outranks soft penalties: all 4 are filled, the
    # load is shared, and 2 excess assignments (one each) are unavoidable.
    rota, vs = run(p)
    assert unfilled_required(p, rota) == []
    assert sum(v.penalty for v in vs) == 2 * 7
    assert len(served(rota, "Ann")) == len(served(rota, "Bob")) == 2


def test_disabled_constraint_is_ignored(make_problem):
    p = make_problem(
        [role("Music", "Lead"), constraint("TEAM_FREQUENCY", "HARD", "Music", per_weeks=4, enabled="FALSE")],
        {"Ann": [("Music", "Lead")]},
    )
    rota, vs = run(p)
    assert len(served(rota, "Ann")) == 4 and vs == []


# ----- consecutive -----


def test_consecutive_soft(make_problem):
    p = make_problem(
        [role("Music", "Lead"), constraint("CONSECUTIVE", "SOFT", weight=5)],
        {"Ann": [("Music", "Lead")], "Bob": [("Music", "Lead")]},
    )
    rota = p.empty_rota()
    for d in D[:3]:
        assign(p, rota, "Music", "Lead", 1, d, "Ann")
    vs = check_rota(p, rota)
    assert kinds(vs) == {Consecutive: 2} and sum(v.penalty for v in vs) == 10

    rota, vs = run(p)
    assert vs == []
    assert served(rota, "Ann") in ([D[0], D[2]], [D[1], D[3]])


def test_consecutive_hard_scoped_to_team(make_problem):
    p = make_problem(
        [role("Music", "Lead"), role("Tech", "Sound"), constraint("CONSECUTIVE", "HARD", "Music")],
        {"Ann": [("Music", "Lead"), ("Tech", "Sound")]},
    )
    rota, _ = run(p)
    music = [d for d in D if rota.get(0, d) == "Ann"]
    assert len(music) == 2 and (D[1] - D[0]) not in [b - a for a, b in zip(music, music[1:])]
    # Out of scope: Ann still fills Tech on the other weeks.
    assert len(served(rota, "Ann")) == 4


# ----- pairing -----


def pairing_problem(make_problem, link_type, strength, extra_people=()):
    people = {"Ann": [("Music", "Lead")], "Bob": [("Tech", "Sound")]}
    for n in extra_people:
        people[n] = [("Music", "Lead"), ("Tech", "Sound")]
    return make_problem(
        [role("Music", "Lead"), role("Tech", "Sound"), constraint("PAIRING", strength, weight=10)],
        people,
        [date_row(d) for d in DATES]
        + [person("Ann", DATES[0], "Bob", link_type), person("Bob", "", "Ann", link_type)],
    )


def test_pairing_same_soft(make_problem):
    p = pairing_problem(make_problem, "SAME", "SOFT", extra_people=["Cat", "Dan"])
    assert len(p.pairs) == 1  # the two rows describe one link
    rota = p.empty_rota()
    assign(p, rota, "Tech", "Sound", 1, D[0], "Bob")  # Ann is away that week
    vs = check_rota(p, rota)
    assert kinds(vs) == {Pairing: 1} and vs[0].penalty == 10

    rota, vs = run(p)
    assert vs == []
    assert D[0] not in served(rota, "Bob")  # Cat and Dan cover Ann's week off
    assert served(rota, "Ann") == served(rota, "Bob")


def test_pairing_same_hard(make_problem):
    p = pairing_problem(make_problem, "SAME", "HARD")
    rota, _ = run(p)
    assert served(rota, "Bob") == served(rota, "Ann") == D[1:]
    assert len(unfilled_required(p, rota)) == 2  # Music and Sound on Ann's week off


def test_pairing_opposite(make_problem):
    p = pairing_problem(make_problem, "OPPOSITE", "SOFT", extra_people=["Cat", "Dan"])
    rota = p.empty_rota()
    assign(p, rota, "Music", "Lead", 1, D[1], "Ann")
    assign(p, rota, "Tech", "Sound", 1, D[1], "Bob")
    assert kinds(check_rota(p, rota)) == {Pairing: 1}

    rota, vs = run(p)
    assert vs == []
    assert not set(served(rota, "Ann")) & set(served(rota, "Bob"))

    hard = pairing_problem(make_problem, "OPPOSITE", "HARD")
    rota, _ = run(hard)
    assert not set(served(rota, "Ann")) & set(served(rota, "Bob"))
