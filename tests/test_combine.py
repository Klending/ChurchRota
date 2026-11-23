"""Roles one person can do in the same week (COMBINE rows): reading, validation,
the checker, the solver, editing and the GUI section."""

from __future__ import annotations

from datetime import date

import pytest

from churchrota.constraints import Frequency, OneRolePerWeek, check_rota, unfilled_required
from churchrota.csvio import read_template, write_template
from churchrota.gui import editing as ed
from churchrota.gui.editing import EditError
from churchrota.issues import DataError
from churchrota.models import Rota
from churchrota.solver import solve
from churchrota.validation import check_template
from conftest import DATES, EXAMPLE, TEMPLATE_HEADER, combine, constraint, role
from test_constraints import assign, kinds, run, served

D = [date.fromisoformat(d) for d in DATES]
BAND = [role("Music", "Lead"), role("Music", "Voice"), role("Music", "Guitar"), role("Music", "Bass")]
# Lead goes with anything; a voice goes with an instrument; two instruments never.
PAIRS = [combine("Music", "Lead", "Voice"), combine("Music", "Lead", "Guitar"), combine("Music", "Lead", "Bass"),
         combine("Music", "Voice", "Guitar"), combine("Music", "Voice", "Bass")]


def template_file(tmp_path, *rows, header=TEMPLATE_HEADER):
    f = tmp_path / "t.csv"
    f.write_text("\n".join([header, *rows]) + "\n", encoding="utf-8")
    return f


# ----- CSV -----


def test_combine_rows_round_trip(tmp_path):
    t = read_template(template_file(tmp_path, *BAND, *PAIRS))
    assert [(c.team, c.role, c.with_role) for c in t.combine][:2] == [("Music", "Lead", "Voice"),
                                                                      ("Music", "Lead", "Guitar")]
    out = tmp_path / "out.csv"
    write_template(t, out)
    assert read_template(out).combine == t.combine


def test_combine_needs_both_roles(tmp_path):
    with pytest.raises(DataError, match="with_role must not be empty in a COMBINE row"):
        read_template(template_file(tmp_path, *BAND, "COMBINE,Music,Lead,,,,,,,,,"))


def test_file_without_with_role_column_still_reads(tmp_path):
    old = TEMPLATE_HEADER.removesuffix(",with_role")
    t = read_template(template_file(tmp_path, *BAND, header=old))
    assert len(t.roles) == 4 and t.combine == []


def test_example_combines_band_roles():
    t = read_template(EXAMPLE / "template.csv")
    assert len(t.combine) == 17
    assert check_template(t) == []


# ----- validation -----


@pytest.mark.parametrize(
    "row, text",
    [
        (combine("Music", "Lead", "Drums"), "Music has no role 'Drums'"),
        (combine("Choir", "Lead", "Voice"), "team 'Choir' is not in any ROLE row"),
        (combine("Music", "Lead", "lead"), "a role can't be combined with itself"),
    ],
)
def test_combine_errors(tmp_path, row, text):
    issues = check_template(read_template(template_file(tmp_path, *BAND, row)))
    assert len(issues) == 1 and issues[0].severity.name == "ERROR"
    assert text in issues[0].message and issues[0].line == len(BAND) + 2


def test_duplicate_pair_is_a_warning(tmp_path):
    issues = check_template(read_template(template_file(tmp_path, *BAND, *PAIRS, combine("Music", "voice", "LEAD"))))
    assert [i.severity.name for i in issues] == ["WARNING"]
    assert "given more than once (first on row 6)" in issues[0].message


# ----- checker -----


def test_checker_allows_only_combinable_pairs(make_problem):
    p = make_problem(BAND + PAIRS, {"Ann": [("Music", "Lead"), ("Music", "Voice"), ("Music", "Guitar"),
                                            ("Music", "Bass")]})
    rota = p.empty_rota()
    for r in ("Lead", "Voice", "Guitar"):
        assign(p, rota, "Music", r, 1, D[0], "Ann")
    assert check_rota(p, rota) == []

    assign(p, rota, "Music", "Bass", 1, D[0], "Ann")  # guitar and bass together
    vs = check_rota(p, rota)
    assert kinds(vs) == {OneRolePerWeek: 1}
    assert "Ann has 4 roles on 2026-01-04" in vs[0].message


def test_frequency_counts_weeks_not_roles(make_problem):
    p = make_problem(BAND + PAIRS + [constraint("TEAM_FREQUENCY", team="Music", per_weeks=4)],
                     {"Ann": [("Music", "Lead"), ("Music", "Voice"), ("Music", "Guitar")]})
    rota = p.empty_rota()
    for r in ("Lead", "Voice", "Guitar"):
        assign(p, rota, "Music", r, 1, D[0], "Ann")
    assert check_rota(p, rota) == []  # three roles, one week: within once in 4 weeks
    assign(p, rota, "Music", "Lead", 1, D[1], "Ann")
    assert kinds(check_rota(p, rota)) == {Frequency: 1}


# ----- solver -----


def test_one_person_leads_sings_and_plays(make_problem):
    p = make_problem(BAND + PAIRS, {"Ann": [("Music", "Lead"), ("Music", "Voice"), ("Music", "Guitar")]})
    rota, violations = run(p)
    assert violations == []
    for d in D:
        assert sum(1 for (i, dd), v in rota.cells.items() if dd == d and v == "Ann") == 3


def test_two_instruments_are_never_combined(make_problem):
    p = make_problem(BAND + PAIRS, {"Ian": [("Music", "Guitar"), ("Music", "Bass")]})
    rota, _ = run(p)
    for d in D:
        assert sum(1 for (i, dd), v in rota.cells.items() if dd == d and v == "Ian") == 1
    assert len(unfilled_required(p, rota)) == 4 * 3  # lead, voice (nobody can) and one instrument each week


def test_a_week_with_several_roles_counts_once(make_problem):
    # At most once every 2 weeks on Music: 2 of the 4 weeks, each with all three roles.
    p = make_problem(BAND + PAIRS + [constraint("TEAM_FREQUENCY", team="Music", per_weeks=2)],
                     {"Ann": [("Music", "Lead"), ("Music", "Voice"), ("Music", "Guitar")]})
    rota, violations = run(p)
    assert violations == []
    assert len(set(served(rota, "Ann"))) == 2
    assert len(served(rota, "Ann")) == 6


def test_required_roles_fill_before_optional(make_problem):
    p = make_problem([role("Music", "Lead"), role("Music", "Piano", 0, 1)],
                     {"Bob": [("Music", "Lead"), ("Music", "Piano")]})
    rota, _ = run(p)
    assert unfilled_required(p, rota) == []
    assert not any(r.role == "Piano" and rota.filled(i, d) for i, r in enumerate(rota.rows) for d in D)


def test_pinned_lead_can_still_be_given_guitar(make_problem):
    p = make_problem(BAND + PAIRS, {"Ann": [("Music", "Lead"), ("Music", "Guitar"), ("Music", "Bass")],
                                    "Bob": [("Music", "Lead")]})
    partial = p.empty_rota()
    assign(p, partial, "Music", "Lead", 1, D[0], "Ann")
    result = solve(p, time_limit=5, seed=1, workers=4, partial=partial)
    rota = result.rota
    assert not [v for v in check_rota(p, rota) if v.hard]
    guitar = next(i for i, r in enumerate(rota.rows) if r.role == "Guitar")
    bass = next(i for i, r in enumerate(rota.rows) if r.role == "Bass")
    assert rota.get(guitar, D[0]) == "Ann" or rota.get(bass, D[0]) == "Ann"
    assert not (rota.get(guitar, D[0]) == "Ann" and rota.get(bass, D[0]) == "Ann")


def test_example_band_is_led_most_weeks():
    from churchrota.validation import load_problem

    p = load_problem(EXAMPLE / "template.csv", EXAMPLE / "teams.csv", EXAMPLE / "unavailability.csv")
    rota: Rota = solve(p, time_limit=20, seed=1).rota
    assert not [v for v in check_rota(p, rota) if v.hard]
    rows = {r.role: i for i, r in enumerate(rota.rows) if r.team == "Music"}
    led = sum(1 for d in p.dates if rota.filled(rows["Band Lead"], d))
    guitar = sum(1 for d in p.dates if rota.filled(rows["Rhythm Guitarist"], d))
    assert led >= len(p.dates) * 3 // 4 and guitar >= len(p.dates) * 3 // 4
    # Someone does more than one band role on some week.
    assert any(
        len([i for i in rows.values() if rota.get(i, d)]) > len({rota.get(i, d) for i in rows.values() if rota.get(i, d)})
        for d in p.dates
    )


# ----- editing -----


def band_template(tmp_path):
    return read_template(template_file(tmp_path, *BAND, *PAIRS))


def test_rename_and_remove_role_follow_through(tmp_path):
    t = band_template(tmp_path)
    t, _ = ed.rename_role(t, None, 1, "Vocals")
    assert [(c.role, c.with_role) for c in t.combine if "Vocals" in (c.role, c.with_role)] == [
        ("Lead", "Vocals"), ("Vocals", "Guitar"), ("Vocals", "Bass")]
    t, _ = ed.remove_role(t, None, 2)  # Guitar
    assert all("Guitar" not in (c.role, c.with_role) for c in t.combine) and len(t.combine) == 3
    t, _ = ed.rename_team(t, None, "Music", "Band")
    assert {c.team for c in t.combine} == {"Band"}
    t, _ = ed.remove_team(t, None, "Band")
    assert t.combine == []


def test_add_and_remove_combine(tmp_path):
    t = band_template(tmp_path)
    with pytest.raises(EditError, match="already be done together"):
        ed.add_combine(t, "music", "voice", "lead")
    with pytest.raises(EditError, match="two different roles"):
        ed.add_combine(t, "Music", "Bass", "bass")
    with pytest.raises(EditError, match="no role called Drums"):
        ed.add_combine(t, "Music", "Bass", "Drums")
    t2 = ed.add_combine(t, "music", "guitar", "BASS")
    assert t2.combine[-1] == ed.CombineDef("Music", "Guitar", "Bass") and len(t.combine) == 5
    assert ed.remove_combine(t2, 5).combine == t.combine


# ----- GUI -----


def test_gui_section_adds_and_removes_pairs():
    from test_gui import example_session, run_page

    session = example_session()

    async def script(user):
        await user.should_see("Roles one person can do in the same week")
        await user.should_see("Music: Band Lead + Male Vocalist")
        n = len(session.template.combine)
        user.find(marker="add-combine").click()
        bass = next(i for i, r in enumerate(session.template.roles) if r.role == "Bass Guitarist")
        drums = next(i for i, r in enumerate(session.template.roles) if r.role == "Drummer")
        user.find(marker="pick-select").elements.pop().value = str(bass)
        user.find(marker="pick-ok").click()
        await user.should_see("Music / Bass Guitarist can be done in the same week as")
        user.find(marker="pick-select").elements.pop().value = str(drums)
        user.find(marker="pick-ok").click()
        assert len(session.template.combine) == n + 1
        assert session.template.combine[-1].keys == frozenset({("music", "bass guitarist"), ("music", "drummer")})
        await user.should_see("Music: Bass Guitarist + Drummer")

        user.find(marker=f"combine:{n}").elements.pop().set_value(False)
        await user.should_not_see("Music: Bass Guitarist + Drummer")
        assert len(session.template.combine) == n

    run_page(session, script)
