"""Helpers for building small hand-made problems."""

from __future__ import annotations

from pathlib import Path

import pytest

from churchrota.csvio import read_teams, read_template, read_unavailability
from churchrota.problem import Problem

EXAMPLE = Path(__file__).resolve().parent.parent / "example"

TEMPLATE_HEADER = "record_type,team,role,min_people,max_people,week_type,rule,per_weeks,strength,weight,enabled,with_role"
UNAVAIL_HEADER = "record_type,date,week_type,name,unavailable_dates,linked_with,link_type"


def role(team, role, min_people="", max_people=""):
    return f"ROLE,{team},{role},{min_people},{max_people},,,,,,"


def week_type(name, team="", role=""):
    return f"WEEK_TYPE,{team},{role},,,{name},,,,,"


def constraint(rule, strength="HARD", team="", role="", per_weeks="", weight="", enabled=""):
    return f"CONSTRAINT,{team},{role},,,,{rule},{per_weeks},{strength},{weight},{enabled}"


def combine(team, role, with_role):
    return f"COMBINE,{team},{role},,,,,,,,,{with_role}"


def date_row(d, week_type=""):
    return f"DATE,{d},{week_type},,,,"


def person(name, unavailable="", linked_with="", link_type=""):
    return f"PERSON,,,{name},{unavailable},{linked_with},{link_type}"


DATES = ["2026-01-04", "2026-01-11", "2026-01-18", "2026-01-25"]


@pytest.fixture
def make_problem(tmp_path):
    """make_problem(template_rows, teams {name: [(team, role)]}, unavailability_rows) -> Problem.

    ``unavailability_rows`` defaults to DATE rows for ``DATES`` and no PERSON rows.
    """

    def _make(template_rows, teams, unavailability_rows=None):
        if unavailability_rows is None:
            unavailability_rows = [date_row(d) for d in DATES]
        t = tmp_path / "template.csv"
        t.write_text("\n".join([TEMPLATE_HEADER, *template_rows]) + "\n", encoding="utf-8")
        tm = tmp_path / "teams.csv"
        lines = ["name,team,role"] + [f"{n},{team},{r}" for n, roles in teams.items() for team, r in roles]
        tm.write_text("\n".join(lines) + "\n", encoding="utf-8")
        u = tmp_path / "unavailability.csv"
        u.write_text("\n".join([UNAVAIL_HEADER, *unavailability_rows]) + "\n", encoding="utf-8")
        return Problem(read_template(t), read_teams(tm), read_unavailability(u))

    return _make
