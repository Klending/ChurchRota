"""The GUI's session: loading uploads, rebuilding the problem, solving and cell states."""

from __future__ import annotations

from datetime import date

import pytest

from churchrota.csvio import csv_bytes, read_rota, read_teams, read_template, read_unavailability, unavailability_rows
from churchrota.issues import DataError
from churchrota.models import ConstraintDef, Rule, Strength
from churchrota.gui.state import (
    CELL_FILLED,
    CELL_OFF,
    CELL_OPTIONAL,
    CELL_PREFILLED,
    CELL_UNFILLED,
    ROTA,
    TEAMS,
    TEMPLATE,
    UNAVAILABILITY,
    Session,
    describe_constraint,
    people_roles,
    read_upload,
    role_count,
)

from conftest import DATES, EXAMPLE, TEMPLATE_HEADER, constraint, UNAVAIL_HEADER, date_row, person, role, week_type

D = [date.fromisoformat(d) for d in DATES]


def csv(*lines: str) -> bytes:
    return ("\n".join(lines) + "\n").encode()


T_CSV = csv(TEMPLATE_HEADER, role("Tech", "Sound", 1), role("Welcome", "Door", 1, 2), week_type("Quiet", "Welcome"))
TEAMS_CSV = csv("name,team,role", "Ann,Tech,Sound", "Bob,Tech,Sound", "Cat,Welcome,Door", "Ann,Welcome,Door")
U_CSV = csv(UNAVAIL_HEADER, date_row(DATES[0]), date_row(DATES[1], "Quiet"), date_row(DATES[2]),
              person("Ann", DATES[0]), person("Bob"), person("Cat"))


def loaded() -> Session:
    s = Session(time_limit=5)
    s.load(TEMPLATE, T_CSV, "t.csv")
    s.load(TEAMS, TEAMS_CSV, "teams.csv")
    s.load(UNAVAILABILITY, U_CSV, "u.csv")
    return s


def test_read_upload_names_the_uploaded_file():
    t = read_upload(read_template, T_CSV, "my template.csv")
    assert t.source == "my template.csv"
    with pytest.raises(DataError) as e:
        read_upload(read_template, csv(TEMPLATE_HEADER, role("Tech", "Sound", 2, 1)), "bad.csv")
    assert e.value.issues[0].file == "bad.csv"
    assert e.value.issues[0].line == 2


def test_problem_is_built_once_all_three_are_loaded():
    s = Session()
    s.load(TEMPLATE, T_CSV, "t.csv")
    assert s.problem is None and s.template is not None
    s.load(TEAMS, TEAMS_CSV, "teams.csv")
    assert s.problem is None
    s.load(UNAVAILABILITY, U_CSV, "u.csv")
    assert s.problem is not None
    assert [rd.date for rd in s.unavailability.dates] == D[:3]


def test_example_files_load_from_paths():
    s = Session()
    for kind in (TEMPLATE, TEAMS, UNAVAILABILITY):
        s.load(kind, path=EXAMPLE / f"{kind}.csv")
    assert s.problem is not None
    assert not s.problem_errors


def test_unreadable_upload_keeps_previous_file_and_records_errors():
    s = loaded()
    with pytest.raises(DataError):
        s.load(TEMPLATE, csv("nonsense"), "broken.csv")
    assert s.template.source == "t.csv"
    assert s.issues_for(TEMPLATE)[0].file == "broken.csv"
    assert s.problem is not None
    s.load(TEMPLATE, T_CSV, "t.csv")
    assert TEMPLATE not in s.file_errors


def test_cross_file_errors_stop_the_problem_and_are_shown_by_file():
    s = loaded()
    s.load(TEAMS, csv("name,team,role", "Ann,Choir,Alto"), "teams2.csv")
    assert s.problem is None
    assert s.problem_errors
    assert all(i.file == "teams2.csv" for i in s.issues_for(TEAMS))
    assert s.issues_for(TEMPLATE) == []


def test_warnings_shown_beside_their_file():
    s = loaded()
    s.load(UNAVAILABILITY, U_CSV + csv(person("Zed")), "u.csv")
    assert any("Zed" in i.message and not i.is_error for i in s.issues_for(UNAVAILABILITY))


def test_cell_states_of_an_empty_rota():
    s = loaded()
    s.new_empty_rota()
    states = s.cell_states()
    rows = s.rota.rows  # Tech/Sound 1, Welcome/Door 1, Welcome/Door 2
    assert states[(0, D[0])] == CELL_UNFILLED
    assert states[(1, D[0])] == CELL_UNFILLED
    assert states[(2, D[0])] == CELL_OPTIONAL
    assert states[(1, D[1])] == CELL_OFF  # Welcome switched off on the Quiet week
    assert [r.slot for r in rows] == [1, 1, 2]


def test_only_missing_required_slots_are_flagged_unfilled():
    s = loaded()
    s.load_rota(csv("team,role,slot," + ",".join(DATES[:3]), f"Welcome,Door,2,Cat,-,"), "partial.csv")
    states = s.cell_states()
    # Door needs one person: Cat in slot 2 covers it, so the empty slot 1 is optional.
    assert states[(1, D[0])] == CELL_OPTIONAL
    assert states[(2, D[0])] == CELL_PREFILLED  # uploaded names are pinned: the solver keeps them
    assert states[(1, D[2])] == CELL_UNFILLED
    assert any("missing row" in w.message for w in s.issues_for(ROTA))


def test_generate_keeps_prefilled_names_and_marks_them():
    s = loaded()
    s.load_rota(csv("team,role,slot," + ",".join(DATES[:3]), "Tech,Sound,1,,-,Ann"), "partial.csv")
    s.generate()
    assert s.solved and s.phases
    assert s.rota.get(0, D[2]) == "Ann"
    assert s.rota.get(0, D[0]) == "Bob"  # Ann is away on the first date
    states = s.cell_states()
    assert states[(0, D[2])] == CELL_PREFILLED
    assert states[(0, D[0])] == CELL_FILLED
    summary = s.summary()
    assert summary.hard == []
    # Generating again starts from the uploaded rota, not from the solved one.
    assert s.base.get(0, D[0]) == ""


def test_hard_violations_flag_their_cells():
    s = loaded()
    s.load_rota(csv("team,role,slot," + ",".join(DATES[:3]), "Tech,Sound,1,Ann,,"), "partial.csv")
    summary = s.summary()
    assert any("unavailable" in v.message for v in summary.hard)
    assert s.problem_cells(summary) == {(0, D[0])}


def test_rota_csv_round_trips(tmp_path):
    s = loaded()
    s.generate()
    out = tmp_path / "rota.csv"
    out.write_bytes(s.rota_csv())
    again = s.problem.align_rota(read_rota(out), complete=True)
    assert again.cells == s.rota.cells


def test_rota_is_kept_when_inputs_still_fit_and_cleared_when_not():
    s = loaded()
    s.load_rota(csv("team,role,slot," + ",".join(DATES[:3]), "Tech,Sound,1,Bob,,"), "partial.csv")
    s.load(TEAMS, TEAMS_CSV + csv("Dan,Tech,Sound"), "teams.csv")
    assert s.rota is not None and s.rota.get(0, D[0]) == "Bob"
    assert s.message == ""
    s.load(TEMPLATE, csv(TEMPLATE_HEADER, role("Welcome", "Door", 1, 2), week_type("Quiet", "Welcome")), "t.csv")
    # Tech/Sound has gone, so the rota no longer fits (and the teams list now has errors).
    assert s.rota is None
    assert s.message


# ----- editing the rota -----


def test_editing_before_generate_starts_a_rota_and_pins_the_name():
    s = loaded()
    assert s.rota is None
    added = s.set_cell(0, D[2], "  Bob ")
    assert added == []
    assert s.rota.get(0, D[2]) == "Bob" and s.base.get(0, D[2]) == "Bob"
    assert s.pinned(0, D[2])
    assert s.cell_states()[(0, D[2])] == CELL_PREFILLED


def test_an_edit_breaking_a_hard_constraint_is_allowed_and_reported():
    s = loaded()
    s.new_empty_rota()
    added = s.set_cell(0, D[0], "Ann")  # Ann is away on the first date
    assert [v.constraint.description for v in added if v.hard] == ["Only on available weeks"]
    summary = s.summary()
    assert summary.hard and s.problem_cells(summary) == {(0, D[0])}
    # Undoing the edit removes the violation.
    assert s.set_cell(0, D[0], "") == []
    assert s.summary().hard == []
    assert s.rota.get(0, D[0]) == "" and not s.pinned(0, D[0])


def test_cell_options_list_eligible_people_with_what_they_break():
    s = loaded()
    s.new_empty_rota()
    s.set_cell(1, D[0], "Ann")
    options = s.cell_options(0, D[0])  # Tech / Sound on the first date
    assert [c.name for c in options] == ["Bob", "Ann"]  # Cat isn't eligible; Ann breaks something, so last
    ann = options[1]
    assert ann.breaks == ["unavailable this week", "already allocated this week"]
    assert ann.label == "Ann (unavailable this week; already allocated this week)"
    assert options[0].breaks == [] and options[0].label == "Bob"


def test_cell_options_explain_frequency_and_consecutive_in_plain_words():
    s = Session(time_limit=5)
    s.load(TEMPLATE, csv(T_CSV.decode().rstrip("\n"),
                         constraint("ROLE_FREQUENCY", team="Tech", role="Sound", per_weeks=3),
                         constraint("CONSECUTIVE", "SOFT", team="Tech", weight=5)), "t.csv")
    s.load(TEAMS, TEAMS_CSV, "teams.csv")
    s.load(UNAVAILABILITY, U_CSV, "u.csv")
    s.new_empty_rota()
    s.set_cell(0, D[0], "Bob")
    bob = next(c for c in s.cell_options(0, D[1]) if c.name == "Bob")
    assert bob.breaks == ["already at maximum as Tech / Sound this term (max 1)"]
    assert bob.soft == ["serving on Tech the week before or after"]
    assert bob.label.endswith("(already at maximum as Tech / Sound this term (max 1); "
                              "best avoided: serving on Tech the week before or after)")


def test_pins_survive_generate_and_unpinned_names_are_solved_again():
    s = loaded()
    s.new_empty_rota()
    s.set_cell(0, D[2], "Bob")  # the solver would be free to choose Ann here
    s.set_cell(2, D[2], "Visitor")  # not on the teams list: just takes up the slot
    s.generate()
    assert s.rota.get(0, D[2]) == "Bob" and s.rota.get(2, D[2]) == "Visitor"
    assert s.base.get(0, D[0]) == ""  # solver names aren't pinned
    solver_cell = (0, D[0])
    assert s.rota.filled(*solver_cell) and not s.pinned(*solver_cell)
    assert s.cell_states()[solver_cell] == CELL_FILLED

    s.pin(*solver_cell)
    assert s.pinned(*solver_cell) and s.cell_states()[solver_cell] == CELL_PREFILLED
    s.unpin(0, D[2])
    assert not s.pinned(0, D[2]) and s.rota.get(0, D[2]) == "Bob"  # still shown until the next Generate

    s.pin_all()
    assert all(s.pinned(i, d) for (i, d) in s.rota.cells if s.rota.filled(i, d))
    s.unpin_all()
    assert not any(s.base.filled(i, d) for (i, d) in s.base.cells)
    assert s.base.cells == s.problem.empty_rota().cells


def test_clearing_a_pinned_cell_lets_the_solver_fill_it_and_the_csv_has_the_edits(tmp_path):
    s = loaded()
    s.set_cell(0, D[2], "Visitor")
    s.generate()
    s.set_cell(0, D[2], "")
    assert s.rota.get(0, D[2]) == ""
    assert s.cell_states()[(0, D[2])] == CELL_UNFILLED
    s.generate()
    assert s.rota.get(0, D[2]) in ("Ann", "Bob")
    s.set_cell(1, D[2], "Cat")
    out = tmp_path / "rota.csv"
    out.write_bytes(s.rota_csv())
    assert s.problem.align_rota(read_rota(out), complete=True).get(1, D[2]) == "Cat"


def test_nothing_to_do_before_files_are_loaded():
    s = Session()
    with pytest.raises(DataError):
        s.new_empty_rota()
    with pytest.raises(DataError):
        s.generate()
    with pytest.raises(DataError):
        s.rota_csv()
    with pytest.raises(DataError):
        s.set_cell(0, D[0], "Ann")
    assert s.cell_options(0, D[0]) == []
    assert s.summary() is None
    assert s.cell_states() == {}


def test_display_helpers():
    assert role_count(1, 1) == "1"
    assert role_count(4, 5) == "4 - 5"
    c = ConstraintDef(Rule.TEAM_FREQUENCY, "Tech", None, 3, Strength.SOFT, 5)
    assert describe_constraint(c) == "Team frequency, Tech: at most once every 3 weeks (weight 5)"
    c = ConstraintDef(Rule.CONSECUTIVE, None, None, None, Strength.HARD, 1)
    assert describe_constraint(c) == "No consecutive weeks (any role): not on two rota dates in a row"
    teams = read_upload(read_teams, TEAMS_CSV + csv("ann,tech,sound"), "teams.csv")
    assert people_roles(teams) == [
        ("Ann", [("Tech", ["Sound"]), ("Welcome", ["Door"])]),
        ("Bob", [("Tech", ["Sound"])]),
        ("Cat", [("Welcome", ["Door"])]),
    ]


# ----- marking special weeks on the rota grid -----


def test_set_week_type_switches_roles_off_and_on():
    s = loaded()
    s.new_empty_rota()
    door = s.rota.rows[1].role_key
    s.set_cell(1, D[2], "Cat")  # pinned
    s.rota.cells[(2, D[2])] = "Ann"  # as if the solver chose her
    s.rota.cells[(0, D[2])] = "Bob"  # Tech isn't affected

    kept = s.set_week_type(D[2], "quiet")
    assert kept == [(1, "Cat")]
    assert s.problem.week_type_of[D[2]] == "Quiet" and not s.problem.active(door, D[2])
    assert s.rota.get(2, D[2]) == "-" and s.rota.get(1, D[2]) == "Cat" and s.pinned(1, D[2])
    assert s.rota.get(0, D[2]) == "Bob"
    assert s.cell_states()[(2, D[2])] == CELL_OFF
    assert any("Cat" in v.people for v in s.summary().hard)
    assert UNAVAILABILITY in s.edited

    s.set_week_type(D[1], None)  # back to normal: Door is needed again
    assert s.problem.active(door, D[1]) and s.rota.get(1, D[1]) == "" and s.base.get(1, D[1]) == ""
    assert s.cell_states()[(1, D[1])] == CELL_UNFILLED

    with pytest.raises(DataError):
        s.set_week_type(D[0], "Christmas")


def test_saved_unavailability_round_trips_with_week_types():
    s = loaded()
    s.set_week_type(D[2], "Quiet")
    saved = s.csv_for(UNAVAILABILITY)
    back = read_upload(read_unavailability, saved, "u.csv")
    assert back.dates == s.unavailability.dates
    assert [rd.week_type for rd in back.dates] == [None, "Quiet", "Quiet"]
    assert back.person_rows == s.unavailability.person_rows
    s.load(UNAVAILABILITY, saved, "u.csv")
    assert UNAVAILABILITY not in s.edited and s.problem.week_type_of[D[2]] == "Quiet"

    example = read_unavailability(EXAMPLE / "unavailability.csv")
    again = read_upload(read_unavailability, csv_bytes(unavailability_rows(example)), "x.csv")
    assert again.dates == example.dates and again.person_rows == example.person_rows
    assert again.responses == example.responses
