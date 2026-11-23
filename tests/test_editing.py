"""Writing the template and teams list as CSV, and the GUI's editing functions."""

from __future__ import annotations

import pytest

from churchrota.constraints import build_constraints
from churchrota.csvio import read_teams, read_template, write_teams, write_template
from churchrota.gui import editing as ed
from churchrota.gui.editing import EditError
from churchrota.gui.state import TEAMS, TEMPLATE, UNAVAILABILITY, Session
from churchrota.models import Rule, Strength

from conftest import EXAMPLE, TEMPLATE_HEADER, constraint, role, week_type


def template_equal(a, b) -> bool:
    return (a.roles == b.roles and a.week_types == b.week_types and a.constraints == b.constraints
            and a.combine == b.combine)


# ----- writing CSV -----


def test_example_template_round_trips(tmp_path):
    t = read_template(EXAMPLE / "template.csv")
    out = tmp_path / "template.csv"
    write_template(t, out)
    again = read_template(out)
    assert template_equal(t, again)
    # Written the same way as the example file, apart from line endings.
    assert out.read_text(encoding="utf-8").splitlines() == (EXAMPLE / "template.csv").read_text(
        encoding="utf-8").splitlines()


def test_example_teams_round_trip(tmp_path):
    teams = read_teams(EXAMPLE / "teams.csv")
    out = tmp_path / "teams.csv"
    write_teams(teams, out)
    again = read_teams(out)
    assert again.entries == teams.entries
    assert {k: (p.name, p.roles) for k, p in again.people.items()} == {
        k: (p.name, p.roles) for k, p in teams.people.items()}


def test_template_writer_handles_ranges_disabled_and_empty_week_types(tmp_path):
    src = tmp_path / "t.csv"
    src.write_text("\n".join([
        TEMPLATE_HEADER,
        role("Tech", "Sound", 0, 2),
        week_type("Quiet"),
        week_type("All Age", "Tech", "Sound"),
        constraint("CONSECUTIVE", "SOFT", "Tech", weight=3, enabled="FALSE"),
        constraint("TOTAL_FREQUENCY", "HARD", per_weeks=2, weight=9),
    ]) + "\n", encoding="utf-8")
    t = read_template(src)
    out = tmp_path / "out.csv"
    write_template(t, out)
    again = read_template(out)
    assert template_equal(t, again)
    assert again.week_types["quiet"] == ("Quiet", [])
    assert not again.constraints[0].enabled
    assert "TOTAL_FREQUENCY,2,HARD,,TRUE" in out.read_text(encoding="utf-8")


# ----- template editing -----


def example():
    return read_template(EXAMPLE / "template.csv"), read_teams(EXAMPLE / "teams.csv")


def test_add_team_and_role_get_unique_names():
    t = ed.add_team(ed.new_template())
    t = ed.add_team(t)
    assert t.team_names() == ["New team", "New team 2"]
    t = ed.add_role(t, "new team")
    assert [r.label for r in t.roles] == ["New team / New role", "New team / New role 2", "New team 2 / New role"]


def test_edits_do_not_change_the_original():
    t, _ = example()
    before = list(t.roles)
    ed.add_role(t, "Tech")
    ed.set_role_count(t, 0, 2, 3)
    assert t.roles == before


def test_rename_team_follows_through():
    t, teams = example()
    t2, teams2 = ed.rename_team(t, teams, "explorers", "Voyagers")
    assert "Voyagers" in t2.team_names() and "Explorers" not in t2.team_names()
    assert any(o.team == "Voyagers" for o in t2.week_types["all age"][1])
    assert any(c.team == "Voyagers" and c.role == "Lead" for c in t2.constraints)
    assert teams2.people["aaron carver"].roles == {("voyagers", "helper"), ("voyagers", "lead")}
    with pytest.raises(EditError, match="already a team"):
        ed.rename_team(t, teams, "Explorers", " tech ")
    with pytest.raises(EditError, match="needs a name"):
        ed.rename_team(t, teams, "Explorers", "  ")
    # Changing only the case is fine.
    t3, _ = ed.rename_team(t, None, "Tech", "TECH")
    assert "TECH" in t3.team_names()


def test_rename_and_remove_role_follow_through():
    t, teams = example()
    i = next(i for i, r in enumerate(t.roles) if r.label == "Explorers / Lead")
    t2, teams2 = ed.rename_role(t, teams, i, "Leader")
    assert t2.roles[i].role == "Leader"
    assert any(c.team == "Explorers" and c.role == "Leader" for c in t2.constraints)
    assert ("explorers", "leader") in teams2.people["aaron carver"].roles
    with pytest.raises(EditError, match="already has a role"):
        ed.rename_role(t, teams, i, "helper")

    t3, teams3 = ed.remove_role(t, teams, i)
    assert "Explorers / Lead" not in [r.label for r in t3.roles]
    assert not any(c.team == "Explorers" and c.role == "Lead" for c in t3.constraints)
    assert any(c.team == "Explorers" and c.role is None for c in t3.constraints)  # team rule kept
    assert teams3.people["aaron carver"].roles == {("explorers", "helper")}


def test_removing_last_role_removes_team():
    t, teams = example()
    i = next(i for i, r in enumerate(t.roles) if r.label == "Pathfinders / Helper")
    t2, teams2 = ed.remove_role(t, teams, i)
    assert "Pathfinders" not in t2.team_names()
    assert not any(c.team == "Pathfinders" for c in t2.constraints)
    assert not any(o.team == "Pathfinders" for o in t2.week_types["all age"][1])
    assert not any(e.team == "Pathfinders" for e in teams2.entries)


def test_set_role_count():
    t, _ = example()
    t2 = ed.set_role_count(t, 0, 2.0, 4)
    assert (t2.roles[0].min_people, t2.roles[0].max_people) == (2, 4)
    assert ed.set_role_count(t, 0, 0, 1).roles[0].min_people == 0
    for lo, hi in ((3, 2), (-1, 1), (0, -1), (1.5, 2), (None, 1)):
        with pytest.raises(EditError):
            ed.set_role_count(t, 0, lo, hi)


def test_week_type_editing():
    t, _ = example()
    t = ed.add_week_type(t)
    assert t.week_types["new week type"] == ("New week type", [])
    t = ed.rename_week_type(t, "new week type", "Baptism")
    assert list(t.week_types) == ["all age", "baptism"]
    with pytest.raises(EditError, match="already a week type"):
        ed.rename_week_type(t, "baptism", "ALL AGE")
    t = ed.add_week_type_off(t, "baptism", "Music")
    t = ed.add_week_type_off(t, "baptism", "Tech", "Sound")
    with pytest.raises(EditError, match="already switches off"):
        ed.add_week_type_off(t, "baptism", "music")
    assert [(o.team, o.role) for o in t.week_types["baptism"][1]] == [("Music", None), ("Tech", "Sound")]
    t = ed.remove_week_type_off(t, "baptism", 0)
    assert [(o.team, o.role) for o in t.week_types["baptism"][1]] == [("Tech", "Sound")]
    t = ed.remove_week_type(t, "all age")
    assert list(t.week_types) == ["baptism"]


def test_constraint_editing():
    t, _ = example()
    n = len(t.constraints)
    t = ed.add_constraint(t, Rule.ROLE_FREQUENCY, Strength.SOFT)
    c = t.constraints[n]
    assert (c.team, c.role, c.per_weeks, c.strength, c.weight, c.enabled) == (
        "Tech", "Sound", 4, Strength.SOFT, ed.DEFAULT_WEIGHT, True)
    t = ed.update_constraint(t, n, scope=("Music", "Band Lead"), per_weeks=6.0, weight=2, enabled=False)
    c = t.constraints[n]
    assert (c.team, c.role, c.per_weeks, c.weight, c.enabled) == ("Music", "Band Lead", 6, 2, False)
    with pytest.raises(EditError):
        ed.update_constraint(t, n, scope=("Music", None))  # a role rule needs a role
    with pytest.raises(EditError):
        ed.update_constraint(t, n, per_weeks=0)
    with pytest.raises(EditError):
        ed.update_constraint(t, n, weight=0)

    # Hard to soft gets a weight; a hard constraint has none to set.
    first = t.constraints[0]
    assert first.strength is Strength.HARD
    with pytest.raises(EditError, match="Only soft"):
        ed.update_constraint(t, 0, weight=3)
    soft = ed.update_constraint(t, 0, strength=Strength.SOFT)
    assert soft.constraints[0].weight == ed.DEFAULT_WEIGHT

    t = ed.remove_constraint(t, n)
    assert len(t.constraints) == n
    with pytest.raises(EditError, match="Add a team first"):
        ed.add_constraint(ed.new_template(), Rule.TEAM_FREQUENCY, Strength.HARD)
    assert ed.add_constraint(ed.new_template(), Rule.PAIRING, Strength.SOFT).constraints[0].team is None


def test_scopes():
    t = ed.add_role(ed.add_team(ed.new_template()), "New team")
    assert ed.scopes(t, Rule.TEAM_FREQUENCY) == [("New team", None)]
    assert ed.scopes(t, Rule.CONSECUTIVE)[:2] == [(None, None), ("New team", None)]
    assert ed.scopes(t, Rule.TOTAL_FREQUENCY) == [(None, None)]
    assert ed.scope_label((None, None)) == "any role"
    assert ed.scope_label(("A", "B")) == "A / B"


# ----- teams list editing -----


def test_people_editing():
    teams = ed.new_teams()
    teams = ed.add_person(teams, " Zoe Quill ", "Tech", "Sound")
    assert teams.people["zoe quill"].roles == {("tech", "sound")}
    with pytest.raises(EditError, match="already on the teams list"):
        ed.add_person(teams, "zoe quill", "Tech", "Sound")
    teams = ed.add_person(teams, "Yan Moss", "Music", "Lead")
    teams = ed.set_person_roles(teams, "zoe quill", [("Tech", "Sound"), ("Music", "Lead")])
    assert [(e.name, e.team, e.role) for e in teams.entries] == [
        ("Zoe Quill", "Tech", "Sound"), ("Zoe Quill", "Music", "Lead"), ("Yan Moss", "Music", "Lead")]
    assert ed.person_roles(teams, "Zoe Quill") == [("Tech", "Sound"), ("Music", "Lead")]
    teams = ed.set_person_roles(teams, "Zoe Quill", [("Music", "Lead")])
    assert teams.people["zoe quill"].roles == {("music", "lead")}
    with pytest.raises(EditError, match="at least one role"):
        ed.set_person_roles(teams, "Zoe Quill", [])
    with pytest.raises(EditError, match="already on the teams list"):
        ed.rename_person(teams, "Zoe Quill", "yan moss")
    teams = ed.rename_person(teams, "Zoe Quill", "Zoe Quill-Moss")
    assert "zoe quill-moss" in teams.people and "zoe quill" not in teams.people
    teams = ed.remove_person(teams, "yan moss")
    assert list(teams.people) == ["zoe quill-moss"]


# ----- the session -----


def test_new_template_and_teams_checked_without_unavailability():
    s = Session()
    s.new_template()
    assert s.template.roles == [] and s.edited == {TEMPLATE}
    s.update(template=ed.add_team(s.template))
    s.new_teams()
    # Nobody can do the new role yet.
    assert any("nobody" in i.message for i in s.issues_for(TEMPLATE))
    s.update(teams=ed.add_person(s.teams, "Zoe Quill", "New team", "New role"))
    assert s.issues_for(TEMPLATE) == []
    s.update(teams=ed.add_person(s.teams, "Yan Moss", "Choir", "Alto"))
    assert any(i.is_error and "Choir" in i.message for i in s.issues_for(TEAMS))
    assert s.problem is None


def test_session_update_renumbers_rows_and_keeps_the_file_name():
    s = Session()
    s.load(TEMPLATE, path=EXAMPLE / "template.csv")
    assert s.edited == set()
    # A duplicate role (row 3 of the saved file) is reported with the row it will have.
    t = ed.copy_template(s.template)
    t.roles.insert(0, t.roles[0])
    s.update(template=t)
    errors = [i for i in s.issues_for(TEMPLATE) if i.is_error]
    assert errors and errors[0].file == "template.csv" and errors[0].line == 3
    assert s.file_name(TEMPLATE) == "template.csv"
    assert s.csv_for(TEMPLATE).decode().splitlines()[0].startswith("record_type,team,role")
    s.mark_saved(TEMPLATE)
    assert s.edited == set()


def test_editing_the_example_keeps_the_problem_and_rota():
    s = Session(time_limit=5)
    for kind in (TEMPLATE, TEAMS, UNAVAILABILITY):
        s.load(kind, path=EXAMPLE / f"{kind}.csv")
    s.new_empty_rota()
    rows = len(s.rota.rows)
    i = next(i for i, r in enumerate(s.template.roles) if r.label == "Tech / Sound")
    s.update(template=ed.set_role_count(s.template, i, 1, 2))
    assert s.problem is not None and s.rota is not None
    assert len(s.rota.rows) == rows + 1  # the new slot is added, empty
    t, teams = ed.rename_team(s.template, s.teams, "Tech", "Technical")
    s.update(template=t, teams=teams)
    assert s.problem is not None
    assert ("technical", "sound") in s.problem.role_by_key
    assert s.edited == {TEMPLATE, TEAMS}
    # Disabled constraints are left out of the solve, and saved with enabled FALSE.
    before = len(build_constraints(s.problem))
    s.update(template=ed.update_constraint(s.template, 0, enabled=False))
    assert len(build_constraints(s.problem)) == before - 1
    assert ",TEAM_FREQUENCY,4,HARD,,FALSE" in s.csv_for(TEMPLATE).decode()
