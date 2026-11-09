"""End-to-end: ``rota solve`` on the example data."""

import csv

import pytest

from churchrota.cli import main
from churchrota.constraints import check_rota
from churchrota.csvio import read_teams, read_template, read_unavailability
from churchrota.problem import Problem
from churchrota.solver import solve
from conftest import EXAMPLE


@pytest.fixture(scope="module")
def example_problem():
    return Problem(
        read_template(EXAMPLE / "template.csv"),
        read_teams(EXAMPLE / "teams.csv"),
        read_unavailability(EXAMPLE / "unavailability.csv"),
    )


def test_cli_solve_example(tmp_path, capsys, example_problem):
    out = tmp_path / "rota.csv"
    code = main(
        [
            "solve",
            "--template", str(EXAMPLE / "template.csv"),
            "--teams", str(EXAMPLE / "teams.csv"),
            "--unavailability", str(EXAMPLE / "unavailability.csv"),
            "--output", str(out),
            "--time-limit", "15",
        ]
    )
    assert code == 0
    text = capsys.readouterr().out
    for heading in ("Required slots filled", "Unfilled required slots", "Soft constraint penalties", "Warnings", "Solver phases"):
        assert heading in text
    assert "Hard constraints broken" not in text

    with open(out, newline="", encoding="utf-8") as f:
        rows = list(csv.reader(f))
    header = rows[0]
    assert header[:3] == ["team", "role", "slot"]
    assert header[3:] == [d.isoformat() for d in example_problem.dates]
    # One row per slot: sum of max_people over roles.
    assert len(rows) - 1 == sum(r.max_people for r in example_problem.roles)


def test_example_solution_breaks_no_hard_constraint(example_problem):
    result = solve(example_problem, time_limit=15, seed=0)
    violations = check_rota(example_problem, result.rota)
    assert [v for v in violations if v.hard] == []
    # The solver proves this many required slots is the best possible.
    assert result.phases[0].status == "OPTIMAL"
    # The checker's penalty total agrees with the solver's objective.
    assert sum(v.penalty for v in violations) == result.phases[1].value


def test_cli_bad_input_exits_nonzero(tmp_path, capsys):
    bad = tmp_path / "teams.csv"
    bad.write_text("name,team\nAnn,Music\n", encoding="utf-8")
    code = main(
        [
            "solve",
            "--template", str(EXAMPLE / "template.csv"),
            "--teams", str(bad),
            "--unavailability", str(EXAMPLE / "unavailability.csv"),
            "--output", str(tmp_path / "rota.csv"),
        ]
    )
    assert code == 2
    assert "missing column" in capsys.readouterr().err
    assert not (tmp_path / "rota.csv").exists()
