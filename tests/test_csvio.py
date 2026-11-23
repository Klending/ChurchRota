from datetime import date

import pytest

from churchrota.csvio import DataError, read_teams, read_template, read_unavailability, write_rota
from churchrota.models import OFF, LinkType, Rule, Strength
from churchrota.problem import Problem
from conftest import EXAMPLE, TEMPLATE_HEADER


def test_example_template():
    t = read_template(EXAMPLE / "template.csv")
    assert len(t.roles) == 25
    assert t.team_names()[:3] == ["Tech", "Music", "Scramblers"]
    welcomer = next(r for r in t.roles if r.label == "Welcoming / Welcomer")
    assert (welcomer.min_people, welcomer.max_people) == (5, 6)
    sound = next(r for r in t.roles if r.label == "Tech / Sound")
    assert (sound.min_people, sound.max_people) == (1, 1)  # empty max means same as min

    name, offs = t.week_types["all age"]
    assert name == "All Age"
    assert {o.team for o in offs} == {"Climbers", "Adventurers", "Explorers", "Pathfinders"}
    assert all(o.role is None for o in offs)

    assert len(t.constraints) == 24
    rules = [c.rule for c in t.constraints]
    assert rules.count(Rule.TEAM_FREQUENCY) == 8
    assert rules.count(Rule.ROLE_FREQUENCY) == 13
    pairing = next(c for c in t.constraints if c.rule is Rule.PAIRING)
    assert (pairing.strength, pairing.weight, pairing.enabled) == (Strength.SOFT, 10, True)
    total = next(c for c in t.constraints if c.rule is Rule.TOTAL_FREQUENCY)
    assert (total.team, total.role, total.per_weeks, total.strength) == (None, None, 2, Strength.HARD)


def test_example_teams_and_unavailability():
    teams = read_teams(EXAMPLE / "teams.csv")
    aaron = teams.people["aaron carver"]
    assert aaron.name == "Aaron Carver"
    assert aaron.roles == {("explorers", "helper"), ("explorers", "lead")}

    u = read_unavailability(EXAMPLE / "unavailability.csv")
    assert len(u.dates) == 14
    assert u.dates[0].date == date(2026, 9, 27)
    assert all(rd.week_type is None for rd in u.dates)
    adele = u.responses["adele kendrick"]
    assert adele.linked_with == "Cecil Kendrick" and adele.link_type is LinkType.SAME
    assert date(2026, 10, 11) in adele.unavailable
    assert u.responses["bruno harker"].unavailable == set()


def test_column_order_case_whitespace_and_bom(tmp_path):
    t = tmp_path / "t.csv"
    t.write_text(
        "﻿Team, Role ,record_type,min_people,max_people,week_type,rule,per_weeks,strength,weight,enabled\n"
        " Music ,Lead,role,,,,,,,,\n"
        "Music,,constraint,,,,team_frequency,2,soft,3,true\n",
        encoding="utf-8",
    )
    template = read_template(t)
    assert template.roles[0].key == ("music", "lead")
    c = template.constraints[0]
    assert (c.rule, c.strength, c.weight, c.per_weeks) == (Rule.TEAM_FREQUENCY, Strength.SOFT, 3, 2)

    tm = tmp_path / "teams.csv"
    tm.write_text("role,name,team\nLEAD, Ann Smith ,MUSIC\n", encoding="utf-8")
    teams = read_teams(tm)
    assert teams.people["ann smith"].roles == {("music", "lead")}


def test_hard_constraint_weight_is_ignored(tmp_path):
    t = tmp_path / "t.csv"
    t.write_text(TEMPLATE_HEADER + "\nCONSTRAINT,,,,,,TOTAL_FREQUENCY,2,HARD,50,\n", encoding="utf-8")
    assert read_template(t).constraints[0].weight == 0


def test_missing_column_is_an_error(tmp_path):
    tm = tmp_path / "teams.csv"
    tm.write_text("name,team\nAnn,Music\n", encoding="utf-8")
    with pytest.raises(DataError, match="missing column"):
        read_teams(tm)


def test_bad_values_report_the_row(tmp_path):
    t = tmp_path / "t.csv"
    t.write_text(TEMPLATE_HEADER + "\nROLE,Music,Lead,1,,,,,,,\nROLE,Music,Band,two,,,,,,,\n", encoding="utf-8")
    with pytest.raises(DataError, match="row 3: min_people"):
        read_template(t)

    u = tmp_path / "u.csv"
    u.write_text("record_type,date,name,unavailable_dates\nDATE,2026-13-01,,\n", encoding="utf-8")
    with pytest.raises(DataError, match="row 2: date"):
        read_unavailability(u)


def test_missing_file_is_an_error(tmp_path):
    with pytest.raises(DataError, match="can't open"):
        read_teams(tmp_path / "nope.csv")


def test_write_rota(tmp_path, make_problem):
    from conftest import date_row, role, week_type

    p = make_problem(
        [role("Kids", "Lead"), role("Kids", "Helper", 1, 2), week_type("All Age", "Kids")],
        {"Ann": [("Kids", "Lead")]},
        [date_row("2026-01-04"), date_row("2026-01-11", "All Age")],
    )
    rota = p.empty_rota()
    rota.cells[(0, date(2026, 1, 4))] = "Ann"
    out = tmp_path / "rota.csv"
    write_rota(rota, out)
    assert out.read_text(encoding="utf-8").splitlines() == [
        "team,role,slot,2026-01-04,2026-01-11",
        f"Kids,Lead,1,Ann,{OFF}",
        f"Kids,Helper,1,,{OFF}",
        f"Kids,Helper,2,,{OFF}",
    ]


def test_problem_warnings(make_problem):
    from conftest import DATES, date_row, person, role

    p = make_problem(
        [role("Music", "Lead")],
        {"Ann": [("Music", "Lead")], "Bob": [("Music", "Lead")], "Cat": [("Music", "Lead")]},
        [date_row(d) for d in DATES]
        + [
            person("Ann", linked_with="Zed", link_type="SAME"),
            person("Bob", linked_with="Ann"),
            person("Stranger"),
        ],
    )
    text = "\n".join(map(str, p.warnings))
    assert "Stranger is in the unavailability file but not on the teams list" in text
    assert "linked with Zed, who is not on the teams list" in text
    assert "Bob is linked with Ann but has no link_type" in text
    assert "1 people on the teams list have no unavailability response" in text and "Cat" in text
    assert p.pairs == []


def test_problem_is_built_from_example():
    p = Problem(
        read_template(EXAMPLE / "template.csv"),
        read_teams(EXAMPLE / "teams.csv"),
        read_unavailability(EXAMPLE / "unavailability.csv"),
    )
    # Links are deduplicated into unordered pairs.
    assert len(p.pairs) == len({(x.a, x.b) for x in p.pairs})
    assert any({x.a, x.b} == {"adele kendrick", "cecil kendrick"} for x in p.pairs)
