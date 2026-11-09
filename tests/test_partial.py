"""Stage 2: solving from a partially filled rota (``--rota``)."""

import csv
from datetime import date

import pytest

from churchrota.cli import main
from churchrota.constraints import check_rota, unfilled_required
from churchrota.csvio import DataError, read_rota, write_rota
from churchrota.models import OFF, norm
from churchrota.solver import solve
from conftest import DATES, EXAMPLE, constraint, date_row, person, role, week_type

D = [date.fromisoformat(d) for d in DATES]


def partial(problem, cells):
    """An empty rota for the problem with {(team, role, slot, date index): name} filled in."""
    rota = problem.empty_rota()
    index = {(norm(r.team), norm(r.role), r.slot): i for i, r in enumerate(rota.rows)}
    for (team, rl, slot, di), name in cells.items():
        rota.cells[(index[(norm(team), norm(rl), slot)], D[di])] = name
    return rota


def run(problem, rota):
    result = solve(problem, time_limit=5, seed=1, workers=4, partial=rota)
    return result


def assert_kept(before, after):
    for (i, d), value in before.cells.items():
        if before.filled(i, d):
            assert after.get(i, d) == value, (after.rows[i], d)


def solver_made_hard_violations(problem, result, prefilled):
    """Hard violations that don't involve a pre-filled name on that date."""
    pre = {(norm(prefilled.get(i, d)), d) for (i, d) in prefilled.cells if prefilled.filled(i, d)}
    return [
        v
        for v in check_rota(problem, result.rota)
        if v.hard and not any((norm(n), d) in pre for n in v.people for d in v.dates)
    ]


# ----- reading and aligning the rota CSV -----


def test_read_rota_grid(tmp_path):
    f = tmp_path / "rota.csv"
    f.write_text(
        "Team,Role,Slot,2026-01-11,2026-01-04\n"
        "Music,Lead,1,Ann, Bob \n"
        "Welcome,Welcomer,2,-,\n",
        encoding="utf-8",
    )
    rota = read_rota(f)
    assert rota.dates == [D[0], D[1]]  # sorted
    assert [(r.team, r.role, r.slot) for r in rota.rows] == [("Music", "Lead", 1), ("Welcome", "Welcomer", 2)]
    assert rota.get(0, D[1]) == "Ann" and rota.get(0, D[0]) == "Bob"
    assert rota.get(1, D[1]) == OFF and not rota.filled(1, D[1])
    assert rota.lines == [2, 3]


def test_read_rota_header_only_example():
    rota = read_rota(EXAMPLE / "rota.csv")
    assert rota.dates == [] and rota.rows == []


@pytest.mark.parametrize(
    "text, message",
    [
        ("team,role,slot,Notes\n", "not a date"),
        ("team,role,slot,2026-01-04,2026-01-04\n", "more than one column"),
        ("team,role,2026-01-04\n", "missing column"),
        ("team,role,slot,2026-01-04\nMusic,Lead,one,Ann\n", "row 2: slot must be a whole number"),
    ],
)
def test_read_rota_errors(tmp_path, text, message):
    f = tmp_path / "rota.csv"
    f.write_text(text, encoding="utf-8")
    with pytest.raises(DataError, match=message):
        read_rota(f)


def test_round_trip_through_csv(tmp_path, make_problem):
    p = make_problem([role("Music", "Lead"), role("Welcome", "Welcomer", 1, 2)], {"Ann": [("Music", "Lead")]})
    before = partial(p, {("Welcome", "Welcomer", 2, 1): "Ann"})
    f = tmp_path / "rota.csv"
    write_rota(before, f)
    aligned = p.align_rota(read_rota(f))
    assert aligned.cells == before.cells


def test_align_fills_in_missing_rows_dates_and_off_cells(tmp_path, make_problem):
    p = make_problem(
        [role("Music", "Lead"), role("Kids", "Leader"), week_type("All Age", "Kids")],
        {"Ann": [("Music", "Lead")]},
        [date_row(DATES[0]), date_row(DATES[1], "All Age")],
    )
    f = tmp_path / "rota.csv"
    # Columns in any order, only one row, only one date, "-" on an active week.
    f.write_text("slot,role,team,2026-01-04\n1,lead,MUSIC,-\n", encoding="utf-8")
    aligned = p.align_rota(read_rota(f))
    assert aligned.cells == p.empty_rota().cells
    assert aligned.get(1, D[1]) == OFF  # Kids switched off on All Age


@pytest.mark.parametrize(
    "text, message",
    [
        ("team,role,slot,2026-02-01\n", "2026-02-01 are not rota dates"),
        ("team,role,slot\nMusic,Drums,1\n", "row 2: Music / Drums is not a role"),
        ("team,role,slot\nMusic,Lead,2\n", "slots 1 to 1, got slot 2"),
        ("team,role,slot\nMusic,Lead,1\nmusic,lead,1\n", "row 3: Music / Lead slot 1 appears more than once"),
    ],
)
def test_align_errors(tmp_path, make_problem, text, message):
    p = make_problem([role("Music", "Lead")], {"Ann": [("Music", "Lead")]})
    f = tmp_path / "rota.csv"
    f.write_text(text, encoding="utf-8")
    with pytest.raises(DataError, match=message):
        p.align_rota(read_rota(f))


# ----- pre-filled cells are preserved -----


def test_prefilled_cells_kept_in_place(make_problem):
    people = {n: [("Welcome", "Welcomer")] for n in ["Ann", "Bob", "Cat", "Dan"]}
    p = make_problem([role("Welcome", "Welcomer", 2, 3)], people)
    # Pre-fill slot 3 only, and a name in a different case to the teams list.
    before = partial(p, {("Welcome", "Welcomer", 3, 0): "Dan", ("Welcome", "Welcomer", 2, 2): "cat"})
    result = run(p, before)
    assert_kept(before, result.rota)
    assert unfilled_required(p, result.rota) == []
    # Dan isn't put in a second slot on the same week.
    week0 = [result.rota.get(i, D[0]) for i in range(3)]
    assert week0.count("Dan") == 1


def test_fully_prefilled_role_gets_nothing_extra(make_problem):
    people = {n: [("Music", "Lead")] for n in ["Ann", "Bob"]}
    p = make_problem([role("Music", "Lead")], people)
    before = partial(p, {("Music", "Lead", 1, i): "Ann" for i in range(4)})
    result = run(p, before)
    assert [result.rota.get(0, d) for d in D] == ["Ann"] * 4


# ----- pre-filled cells count towards constraints -----


def test_prefills_count_towards_frequency(make_problem):
    # Ann can serve at most twice in 4 weeks; two pre-fills use that up.
    people = {"Ann": [("Music", "Lead")], "Bob": [("Music", "Lead")]}
    p = make_problem([role("Music", "Lead"), constraint("TEAM_FREQUENCY", "HARD", team="Music", per_weeks=2)], people)
    before = partial(p, {("Music", "Lead", 1, 0): "Ann", ("Music", "Lead", 1, 1): "Ann"})
    result = run(p, before)
    assert [result.rota.get(0, d) for d in D] == ["Ann", "Ann", "Bob", "Bob"]


def test_prefills_count_towards_consecutive(make_problem):
    people = {n: [("Music", "Lead")] for n in ["Ann", "Bob", "Cat"]}
    p = make_problem([role("Music", "Lead"), constraint("CONSECUTIVE", "HARD")], people)
    before = partial(p, {("Music", "Lead", 1, 1): "Ann"})
    result = run(p, before)
    row = [result.rota.get(0, d) for d in D]
    assert row[1] == "Ann" and row[0] != "Ann" and row[2] != "Ann"
    assert check_rota(p, result.rota) == []


def test_prefills_count_towards_opposite_pairing(make_problem):
    people = {"Ann": [("Music", "Lead")], "Bob": [("Welcome", "Welcomer")], "Cat": [("Welcome", "Welcomer")]}
    p = make_problem(
        [role("Music", "Lead"), role("Welcome", "Welcomer"), constraint("PAIRING", "HARD")],
        people,
        [date_row(d) for d in DATES] + [person("Ann", linked_with="Bob", link_type="OPPOSITE")],
    )
    before = partial(p, {("Music", "Lead", 1, i): "Ann" for i in range(4)})
    result = run(p, before)
    assert all(result.rota.get(1, d) == "Cat" for d in D)


def test_prefills_count_towards_fairness(make_problem):
    # Ann already has two weeks, so the other two go to Bob.
    people = {n: [("Music", "Lead")] for n in ["Ann", "Bob"]}
    p = make_problem([role("Music", "Lead")], people)
    before = partial(p, {("Music", "Lead", 1, 0): "Ann", ("Music", "Lead", 1, 3): "Ann"})
    result = run(p, before)
    assert [result.rota.get(0, d) for d in D] == ["Ann", "Bob", "Bob", "Ann"]


def test_soft_penalties_from_prefills_match_checker(make_problem):
    people = {n: [("Music", "Lead")] for n in ["Ann", "Bob", "Cat"]}
    p = make_problem([role("Music", "Lead"), constraint("CONSECUTIVE", "SOFT", weight=3)], people)
    # Ann pre-filled on two consecutive weeks: one unavoidable penalty.
    before = partial(p, {("Music", "Lead", 1, 0): "Ann", ("Music", "Lead", 1, 1): "Ann"})
    result = run(p, before)
    violations = check_rota(p, result.rota)
    assert sum(v.penalty for v in violations) == result.phases[1].value == 3


# ----- pre-fills that break hard constraints: warnings, not errors -----


def test_hard_breaking_prefills_are_kept(make_problem):
    people = {
        "Ann": [("Music", "Lead")],
        "Bob": [("Welcome", "Welcomer")],
        "Cat": [("Welcome", "Welcomer")],
        "Dan": [("Music", "Lead"), ("Welcome", "Welcomer"), ("Kids", "Leader")],
    }
    p = make_problem(
        [
            role("Music", "Lead"),
            role("Welcome", "Welcomer"),
            role("Kids", "Leader"),
            week_type("All Age", "Kids"),
            constraint("TOTAL_FREQUENCY", "HARD", per_weeks=4),  # at most once each
        ],
        people,
        [date_row(DATES[0]), date_row(DATES[1]), date_row(DATES[2]), date_row(DATES[3], "All Age")]
        + [person("Ann", unavailable=DATES[0])],
    )
    before = partial(
        p,
        {
            ("Music", "Lead", 1, 0): "Ann",  # unavailable
            ("Welcome", "Welcomer", 1, 0): "Ann",  # not eligible, and twice in one week
            ("Music", "Lead", 1, 1): "Zed Unknown",  # not on the teams list
            ("Kids", "Leader", 1, 3): "Dan",  # switched off by All Age
            ("Welcome", "Welcomer", 1, 1): "Cat",
            ("Welcome", "Welcomer", 1, 2): "Cat",  # over the frequency limit
        },
    )
    result = run(p, before)
    assert_kept(before, result.rota)

    hard = {type(v.constraint).__name__ for v in check_rota(p, result.rota) if v.hard}
    assert hard == {"Availability", "Eligibility", "OneRolePerWeek", "WeekTypeRule", "Frequency"}
    assert solver_made_hard_violations(p, result, before) == []
    # Cat is over the limit already, so the solver gives her nothing more.
    assert [result.rota.get(1, d) for d in D] == ["Ann", "Cat", "Cat", "Bob"]
    # Ann and Dan are over or at the limit too, so Music / Lead stays empty after week 2.
    assert [result.rota.get(0, d) for d in D] == ["Ann", "Zed Unknown", "", ""]


def test_hard_same_pairing_with_unavailable_partner_is_not_infeasible(make_problem):
    people = {"Ann": [("Music", "Lead")], "Bob": [("Welcome", "Welcomer")], "Cat": [("Welcome", "Welcomer")]}
    p = make_problem(
        [role("Music", "Lead"), role("Welcome", "Welcomer"), constraint("PAIRING", "HARD")],
        people,
        [date_row(d) for d in DATES]
        + [person("Ann", linked_with="Bob", link_type="SAME"), person("Bob", unavailable=DATES[0])],
    )
    before = partial(p, {("Music", "Lead", 1, 0): "Ann"})
    result = run(p, before)
    # Every required slot is still filled: Ann and Bob together on weeks 2-4.
    assert result.phases[0].value == 8
    assert unfilled_required(p, result.rota) == []
    hard = [v for v in check_rota(p, result.rota) if v.hard]
    assert len(hard) == 1 and "Ann serves on 2026-01-04 but Bob" in hard[0].message


# ----- command line -----


def test_cli_solve_with_partial_example(tmp_path, capsys):
    common = [
        "--template", str(EXAMPLE / "template.csv"),
        "--teams", str(EXAMPLE / "teams.csv"),
        "--unavailability", str(EXAMPLE / "unavailability.csv"),
    ]
    full = tmp_path / "full.csv"
    assert main(["solve", *common, "--rota", str(EXAMPLE / "rota.csv"), "--output", str(full), "--time-limit", "8"]) == 0

    # Keep the Music rows, blank everything else, and add a name nobody knows.
    with open(full, newline="", encoding="utf-8") as f:
        rows = list(csv.reader(f))
    for r in rows[1:]:
        if r[0] != "Music":
            r[3:] = ["" if v != OFF else v for v in r[3:]]
    tech = next(r for r in rows if r[:2] == ["Tech", "Sound"])
    tech[3] = "Zed Unknown"
    part = tmp_path / "partial.csv"
    with open(part, "w", newline="", encoding="utf-8") as f:
        csv.writer(f).writerows(rows)

    capsys.readouterr()
    out = tmp_path / "out.csv"
    assert main(["solve", *common, "--rota", str(part), "--output", str(out), "--time-limit", "8"]) == 0
    text = capsys.readouterr().out
    assert "Pre-filled cells kept:" in text
    assert "pre-filled cells break hard constraints (1)" in text
    assert "Zed Unknown is not on the teams list" in text

    with open(out, newline="", encoding="utf-8") as f:
        result = list(csv.reader(f))
    for r_in, r_out in zip(rows, result):
        for v_in, v_out in zip(r_in, r_out):
            if v_in and v_in != OFF:
                assert v_out == v_in
    # The blanked rows were filled again.
    assert sum(1 for r in result[1:] if r[0] != "Music" for v in r[3:] if v and v != OFF) > 100


def test_cli_bad_partial_rota_exits_nonzero(tmp_path, capsys):
    bad = tmp_path / "rota.csv"
    bad.write_text("team,role,slot,2026-01-04\nMusic,Lead,1,Ann\n", encoding="utf-8")
    code = main(
        [
            "solve",
            "--template", str(EXAMPLE / "template.csv"),
            "--teams", str(EXAMPLE / "teams.csv"),
            "--unavailability", str(EXAMPLE / "unavailability.csv"),
            "--rota", str(bad),
            "--output", str(tmp_path / "out.csv"),
        ]
    )
    assert code == 2
    err = capsys.readouterr().err
    assert str(bad) in err and "not rota dates" in err
    assert not (tmp_path / "out.csv").exists()
