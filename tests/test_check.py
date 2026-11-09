"""Stage 3: ``rota check`` on hand-edited rotas."""

import csv

from churchrota.cli import main
from conftest import EXAMPLE, TEMPLATE_HEADER, UNAVAIL_HEADER, constraint, date_row, person, role, week_type

DATES = ["2026-01-04", "2026-01-11", "2026-01-18"]


def write_inputs(tmp_path):
    t, tm, u = tmp_path / "template.csv", tmp_path / "teams.csv", tmp_path / "unavailability.csv"
    t.write_text(
        "\n".join(
            [
                TEMPLATE_HEADER,
                role("Music", "Lead"),
                role("Kids", "Leader"),
                week_type("All Age", "Kids"),
                constraint("TEAM_FREQUENCY", "HARD", team="Music", per_weeks=3),
                constraint("CONSECUTIVE", "SOFT", weight=3),
                constraint("PAIRING", "SOFT", weight=10),
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    tm.write_text(
        "name,team,role\nAnn,Music,Lead\nBob,Music,Lead\nEve,Music,Lead\nCat,Kids,Leader\nDan,Kids,Leader\n", encoding="utf-8"
    )
    u.write_text(
        "\n".join(
            [
                UNAVAIL_HEADER,
                date_row(DATES[0]),
                date_row(DATES[1], "All Age"),
                date_row(DATES[2]),
                person("Ann"),
                person("Bob", DATES[2], linked_with="Cat", link_type="SAME"),
                person("Cat"),
                person("Dan"),
                person("Eve"),
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    return ["--template", str(t), "--teams", str(tm), "--unavailability", str(u)]


def run_check(tmp_path, capsys, rows, header=None):
    args = write_inputs(tmp_path)
    r = tmp_path / "rota.csv"
    r.write_text("\n".join([header or "team,role,slot," + ",".join(DATES), *rows]) + "\n", encoding="utf-8")
    code = main(["check", *args, "--rota", str(r)])
    out = capsys.readouterr()
    return code, out.out, out.err


def test_clean_rota(tmp_path, capsys):
    code, out, err = run_check(tmp_path, capsys, ["Music,Lead,1,Ann,Bob,Eve", "Kids,Leader,1,Dan,-,Dan"])
    assert code == 0, err
    assert "Hard constraints broken: none" in out
    assert "Unfilled required slots: none" in out
    # Bob serves on 2026-01-11 without Cat (Kids is off that week).
    assert "Soft constraint penalties: 10" in out
    assert "Bob serves on 2026-01-11 but Cat (same weeks) does not" in out


def test_hand_edited_rota_reports_each_broken_constraint(tmp_path, capsys):
    rows = [
        # Bob is unavailable on 2026-01-18, and is over the Music limit (once in 3 weeks).
        # Ann serves twice on 2026-01-04, once on Kids, which she isn't eligible for.
        "Music,Lead,1,Ann,Bob,Bob",
        # Cat on an All Age week, when Kids is switched off. Zed isn't on the teams list.
        "Kids,Leader,1,Ann,Cat,Zed",
    ]
    code, out, err = run_check(tmp_path, capsys, rows)
    assert code == 1, err
    for text in [
        "Hard constraints broken: 6",
        "Only eligible roles: Ann is not eligible for Kids / Leader (2026-01-04)",
        "Only eligible roles: Zed is not on the teams list (Kids / Leader, 2026-01-18)",
        "Only on available weeks: Bob is unavailable on 2026-01-18 (Music / Lead)",
        "Roles switched off by the week type: Cat is assigned to Kids / Leader on 2026-01-11, which is switched off for All Age",
        "At most one role per week: Ann has 2 roles on 2026-01-04: Music / Lead, Kids / Leader",
        "Bob serves 2 times on Music (limit 1)",
    ]:
        assert text in out, text
    assert "No consecutive weeks on any role (soft, weight 3)" in out
    assert "Bob serves on any role on consecutive weeks 2026-01-11 and 2026-01-18" in out
    assert "Unfilled required slots: none" in out


def test_empty_cells_and_dashes_on_active_weeks_are_unfilled(tmp_path, capsys):
    code, out, _ = run_check(tmp_path, capsys, ["Music,Lead,1,Ann,,Eve", "Kids,Leader,1,-,-,Dan"])
    assert code == 0
    assert "Unfilled required slots: 2" in out
    assert "2026-01-04  Kids / Leader: 1 of 1 missing" in out
    assert "2026-01-11  Music / Lead: 1 of 1 missing" in out


def test_rota_that_does_not_match_is_an_error(tmp_path, capsys):
    code, out, err = run_check(
        tmp_path, capsys, ["Music,Lead,1,Ann,Bob", "Music,Lead,2,Ann,Bob"], header="team,role,slot,2026-01-04,2026-01-11"
    )
    assert code == 2
    assert "3 problems in the input files" in err
    assert "missing date column(s) 2026-01-18" in err
    assert "row 3: Music / Lead has slots 1 to 1, got slot 2" in err
    assert "missing row(s): Kids / Leader slot 1" in err


def test_invalid_inputs_are_reported_with_file_and_row(tmp_path, capsys):
    args = write_inputs(tmp_path)
    teams = tmp_path / "teams.csv"
    teams.write_text("name,team,role\nAnn,Music,Lead\nBob,Choir,Singer\n", encoding="utf-8")
    code = main(["check", *args, "--rota", str(tmp_path / "rota.csv")])
    assert code == 2
    assert f"{teams}, row 3: Bob: team 'Choir' is not in the template" in capsys.readouterr().err


def test_check_hand_edited_example(tmp_path, capsys):
    inputs = [
        "--template", str(EXAMPLE / "template.csv"),
        "--teams", str(EXAMPLE / "teams.csv"),
        "--unavailability", str(EXAMPLE / "unavailability.csv"),
    ]
    solved = tmp_path / "rota.csv"
    assert main(["solve", *inputs, "--output", str(solved), "--time-limit", "5"]) == 0
    capsys.readouterr()

    assert main(["check", *inputs, "--rota", str(solved)]) == 0
    assert "Hard constraints broken: none" in capsys.readouterr().out

    # Hand edit: copy the first name in the first row into the last row on the same date.
    with open(solved, newline="", encoding="utf-8") as f:
        rows = list(csv.reader(f))
    name = rows[1][3]
    assert name and rows[-1][3] not in ("", "-")
    rows[-1][3] = name
    with open(solved, "w", newline="", encoding="utf-8") as f:
        csv.writer(f).writerows(rows)

    assert main(["check", *inputs, "--rota", str(solved)]) == 1
    out = capsys.readouterr().out
    assert f"At most one role per week: {name} has 2 roles on {rows[0][3]}" in out
