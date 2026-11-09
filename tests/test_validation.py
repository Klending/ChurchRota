"""Stage 3: validating the input files (errors stop, warnings continue)."""

from datetime import date

import pytest

from churchrota.csvio import read_rota
from churchrota.issues import DataError, Severity
from churchrota.validation import load_problem
from conftest import (
    DATES,
    EXAMPLE,
    TEMPLATE_HEADER,
    UNAVAIL_HEADER,
    constraint,
    date_row,
    person,
    role,
    week_type,
)

TEMPLATE = [role("Music", "Lead"), role("Music", "Band", 1, 2), role("Kids", "Leader"), week_type("All Age", "Kids")]
TEAMS = [("Ann", "Music", "Lead"), ("Bob", "Music", "Band"), ("Cat", "Kids", "Leader")]
UNAVAIL = [date_row(d) for d in DATES] + [person("Ann"), person("Bob"), person("Cat")]


@pytest.fixture
def files(tmp_path):
    """files(template_rows=..., teams=[(name, team, role)], unavailability_rows=...) -> paths."""

    def _write(template=TEMPLATE, teams=TEAMS, unavailability=UNAVAIL):
        t, tm, u = tmp_path / "template.csv", tmp_path / "teams.csv", tmp_path / "unavailability.csv"
        t.write_text("\n".join([TEMPLATE_HEADER, *template]) + "\n", encoding="utf-8")
        tm.write_text("\n".join(["name,team,role", *(",".join(r) for r in teams)]) + "\n", encoding="utf-8")
        u.write_text("\n".join([UNAVAIL_HEADER, *unavailability]) + "\n", encoding="utf-8")
        return t, tm, u

    return _write


def errors_of(paths):
    with pytest.raises(DataError) as info:
        load_problem(*paths)
    assert all(i.severity is Severity.ERROR for i in info.value.issues)
    return info.value.issues


def one_error(paths, file_index, line, text):
    """Exactly one error, in the given file (0 template, 1 teams, 2 unavailability) and row."""
    issues = errors_of(paths)
    assert len(issues) == 1, [str(i) for i in issues]
    issue = issues[0]
    assert issue.file == str(paths[file_index])
    assert issue.line == line
    assert text in issue.message, issue.message


def warnings_of(paths):
    return [str(w) for w in load_problem(*paths).warnings]


def test_valid_inputs_and_example_have_no_errors(files):
    p = load_problem(*files())
    assert p.warnings == []
    example = load_problem(EXAMPLE / "template.csv", EXAMPLE / "teams.csv", EXAMPLE / "unavailability.csv")
    assert all(w.severity is Severity.WARNING for w in example.warnings)


# ----- errors: file level -----


def test_unreadable_file_and_missing_columns(files, tmp_path):
    t, tm, u = files()
    tm.write_text("name,team\nAnn,Music\n", encoding="utf-8")
    issues = errors_of((t, tm, tmp_path / "missing.csv"))
    assert [i.file for i in issues] == [str(tm), str(tmp_path / "missing.csv")]
    assert "missing column(s): role" in issues[0].message
    assert "can't open file" in issues[1].message


def test_all_errors_are_reported_together(files):
    paths = files(
        template=[role("Music", "Lead"), "ROLE,Music,Band,two,,,,,,,", "BOGUS,,,,,,,,,,"],
        unavailability=[date_row("2026-13-01"), "PERSONX,,,Ann,,,"],
    )
    issues = errors_of(paths)
    assert [(i.file, i.line) for i in issues] == [
        (str(paths[0]), 3),
        (str(paths[0]), 4),
        (str(paths[2]), 2),
        (str(paths[2]), 3),
    ]


# ----- errors: template -----


@pytest.mark.parametrize(
    "row, text",
    [
        ("WEEKTYPE,Kids,,,,All Age,,,,,", "unknown record_type 'WEEKTYPE'"),
        (constraint("TEAM_FREQ", team="Music", per_weeks=2), "rule must be one of"),
        (constraint("TEAM_FREQUENCY", strength="STRONG", team="Music", per_weeks=2), "strength must be one of"),
        (constraint("TEAM_FREQUENCY", team="Music", per_weeks=2, enabled="yes"), "enabled must be TRUE or FALSE"),
        (role("Welcome", "Welcomer", 4, 3), "max_people (3) is less than min_people (4)"),
        (role("Welcome", "Welcomer", -1, 1), "min_people can't be negative"),
        (role("Welcome", "Welcomer", 0, 0), "max_people must be at least 1"),
        (role("Welcome", ""), "role must not be empty"),
        (role("Music", "Lead"), "role Music / Lead is given more than once (first given on row 2)"),
        (week_type(""), "week_type must not be empty"),
        (week_type("All Age", "Choir"), "week type 'All Age': team 'Choir' is not in any ROLE row"),
        (week_type("All Age", "Music", "Drums"), "Music has no role 'Drums'"),
        (constraint("TEAM_FREQUENCY", team="Choir", per_weeks=2), "TEAM_FREQUENCY: team 'Choir' is not in any ROLE row"),
        (constraint("ROLE_FREQUENCY", team="Music", role="Drums", per_weeks=2), "Music has no role 'Drums'"),
        (constraint("CONSECUTIVE", "SOFT", team="Choir", weight=1), "team 'Choir' is not in any ROLE row"),
        (constraint("TEAM_FREQUENCY"), "needs a team"),
        (constraint("ROLE_FREQUENCY", team="Music", per_weeks=2), "needs both a team and a role"),
        (constraint("TOTAL_FREQUENCY", team="Music", per_weeks=2), "team and role must be empty"),
        (constraint("PAIRING", "SOFT", team="Music", weight=1), "team and role must be empty"),
        (constraint("TOTAL_FREQUENCY"), "per_weeks must not be empty"),
        (constraint("TOTAL_FREQUENCY", per_weeks=0), "per_weeks must be at least 1"),
        (constraint("CONSECUTIVE", "SOFT"), "weight must not be empty for a SOFT constraint"),
    ],
)
def test_template_errors(files, row, text):
    one_error(files(template=TEMPLATE + [row]), 0, len(TEMPLATE) + 2, text)


# ----- errors: teams -----


@pytest.mark.parametrize(
    "entry, text",
    [
        (("Dan", "Choir", "Singer"), "team 'Choir' is not in the template"),
        (("Dan", "Music", "Drums"), "team Music has no role 'Drums'"),
        (("Dan", "Music", ""), "role must not be empty"),
    ],
)
def test_teams_errors(files, entry, text):
    one_error(files(teams=TEAMS + [entry]), 1, len(TEAMS) + 2, text)


# ----- errors: unavailability -----


@pytest.mark.parametrize(
    "row, text",
    [
        ("HOLIDAY,2026-02-01,,,,,", "unknown record_type 'HOLIDAY'"),
        (date_row("2026-02-30"), "date must be a date"),
        (date_row(DATES[0]), f"date {DATES[0]} is given more than once (first on row 2)"),
        (date_row("2026-02-01", "Harvest"), "week type 'Harvest' is not defined in the template (defined: All Age)"),
        (person("Dan", "2026-01-04;someday"), "unavailable_dates must be a date"),
        (person("Dan", "2026-01-04;2026-02-01"), "Dan: unavailable date(s) 2026-02-01 are not rota dates"),
        (person("Dan", linked_with="Ann", link_type="SOMETIMES"), "link_type must be one of SAME, OPPOSITE"),
        (person(""), "name must not be empty"),
    ],
)
def test_unavailability_errors(files, row, text):
    one_error(files(unavailability=UNAVAIL + [row]), 2, len(UNAVAIL) + 2, text)


def test_no_dates_is_an_error(files):
    one_error(files(unavailability=[person("Ann")]), 2, None, "no DATE rows")


def test_known_week_type_is_fine(files):
    p = load_problem(*files(unavailability=UNAVAIL + [date_row("2026-02-01", "all age")]))
    assert not p.active(("kids", "leader"), date(2026, 2, 1))


# ----- warnings -----


def test_duplicate_teams_row(files):
    paths = files(teams=TEAMS + [("ann ", "MUSIC", "lead")])
    assert warnings_of(paths) == [f"{paths[1]}, row 5: ann / MUSIC / lead appears more than once (first on row 2)"]


def test_role_nobody_is_eligible_for(files):
    paths = files(template=TEMPLATE + [role("Welcome", "Welcomer")])
    assert warnings_of(paths) == [f"{paths[0]}, row 6: nobody on the teams list is eligible for Welcome / Welcomer"]


def test_unknown_person_in_unavailability(files):
    paths = files(unavailability=UNAVAIL + [person("Zed")])
    assert warnings_of(paths) == [
        f"{paths[2]}, row 9: Zed is in the unavailability file but not on the teams list; ignored until they are added."
    ]


def test_link_to_unknown_person(files):
    paths = files(unavailability=[date_row(d) for d in DATES] + [person("Ann", linked_with="Zed", link_type="SAME"), person("Bob"), person("Cat")])
    p = load_problem(*paths)
    assert [str(w) for w in p.warnings] == [
        f"{paths[2]}, row 6: Ann is linked with Zed, who is not on the teams list; link ignored."
    ]
    assert p.pairs == []


def test_link_without_link_type(files):
    paths = files(unavailability=[date_row(d) for d in DATES] + [person("Ann", linked_with="Bob"), person("Bob"), person("Cat")])
    p = load_problem(*paths)
    assert [str(w) for w in p.warnings] == [
        f"{paths[2]}, row 6: Ann is linked with Bob but has no link_type; link ignored."
    ]
    assert p.pairs == []


def test_people_with_no_response(files):
    paths = files(unavailability=[date_row(d) for d in DATES] + [person("Ann")])
    assert warnings_of(paths) == [
        f"{paths[2]}: 2 people on the teams list have no unavailability response and are treated as "
        "available every week: Bob, Cat."
    ]


def test_other_link_and_response_warnings(files):
    paths = files(
        unavailability=[date_row(d) for d in DATES]
        + [
            person("Ann", "2026-01-04"),
            person("Bob", linked_with="bob", link_type="SAME"),
            person("Cat", link_type="SAME"),
            person("ann", "2026-01-11"),
        ]
    )
    p = load_problem(*paths)
    text = [str(w) for w in p.warnings]
    assert text == [
        f"{paths[2]}, row 7: Bob is linked with themselves; ignored.",
        f"{paths[2]}, row 8: Cat has a link_type but no linked_with; ignored.",
        f"{paths[2]}, row 9: ann has more than one PERSON row; using this one and ignoring row(s) 6",
    ]
    # The last row wins.
    assert not p.available("ann", date(2026, 1, 11)) and p.available("ann", date(2026, 1, 4))


# ----- rota structure -----


@pytest.fixture
def problem(files):
    return load_problem(*files())


def rota_file(tmp_path, text):
    f = tmp_path / "rota.csv"
    f.write_text(text, encoding="utf-8")
    return f


FULL_HEADER = "team,role,slot," + ",".join(DATES)
FULL_ROWS = ["Music,Lead,1,,,,", "Music,Band,1,,,,", "Music,Band,2,,,,", "Kids,Leader,1,,,,"]


def test_complete_rota_matches(problem, tmp_path):
    f = rota_file(tmp_path, "\n".join([FULL_HEADER, *FULL_ROWS]) + "\n")
    warnings = []
    problem.align_rota(read_rota(f), complete=True, warnings=warnings)
    assert warnings == []


@pytest.mark.parametrize(
    "text, line, message",
    [
        ("\n".join([FULL_HEADER + ",2026-02-01", *(r + "," for r in FULL_ROWS)]), None, "date column(s) 2026-02-01 are not rota dates"),
        ("team,role,slot,2026-01-04\n" + "\n".join(FULL_ROWS), None, "missing date column(s) 2026-01-11, 2026-01-18, 2026-01-25"),
        ("\n".join([FULL_HEADER, *FULL_ROWS[:3]]), None, "missing row(s): Kids / Leader slot 1"),
        ("\n".join([FULL_HEADER, *FULL_ROWS, "Music,Drums,1,,,,"]), 6, "Music / Drums is not a role in the template"),
        ("\n".join([FULL_HEADER, *FULL_ROWS, "Music,Band,3,,,,"]), 6, "Music / Band has slots 1 to 2, got slot 3"),
        ("\n".join([FULL_HEADER, *FULL_ROWS, "music,band,2,,,,"]), 6, "Music / Band slot 2 appears more than once"),
    ],
)
def test_rota_structure_errors_for_check(problem, tmp_path, text, line, message):
    f = rota_file(tmp_path, text)
    with pytest.raises(DataError) as info:
        problem.align_rota(read_rota(f), complete=True)
    [issue] = info.value.issues
    assert (issue.file, issue.line) == (str(f), line)
    assert message in issue.message


def test_missing_rows_and_dates_are_warnings_for_a_partial_rota(problem, tmp_path):
    f = rota_file(tmp_path, "team,role,slot,2026-01-04\nMusic,Lead,1,Ann\n")
    warnings = []
    rota = problem.align_rota(read_rota(f), warnings=warnings)
    assert rota.get(0, date(2026, 1, 4)) == "Ann"
    assert [w.severity for w in warnings] == [Severity.WARNING, Severity.WARNING]
    assert "missing date column(s) 2026-01-11, 2026-01-18, 2026-01-25; treated as empty" in str(warnings[0])
    assert "missing row(s): Music / Band slot 1, Music / Band slot 2, Kids / Leader slot 1" in str(warnings[1])


def test_rota_errors_are_all_reported(problem, tmp_path):
    f = rota_file(tmp_path, "team,role,slot,Notes,2026-01-04\nMusic,Drums,1,,\nMusic,Lead,x,,\n")
    with pytest.raises(DataError) as info:
        read_rota(f)
    assert [i.line for i in info.value.issues] == [None, 3]
