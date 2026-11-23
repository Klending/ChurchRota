# Proposed CSV formats (draft for review)

Four files. `template.csv`, `teams.csv` and `unavailability.csv` in this folder hold example data converted from the church's legacy `MasterRota*.csv` sheets (kept, git-ignored, in `data/legacy/`). `rota.csv` holds only its header row.

General conventions (all files):
- UTF-8, comma-separated, first row is the header. Column order doesn't matter; the header names do.
- Dates are ISO `YYYY-MM-DD`.
- Booleans are `TRUE` / `FALSE`.
- Enumerated values (`ROLE`, `HARD`, …) are upper-case, matched case-insensitively.
- A person's name is their identifier and must be unique. Names are matched after trimming whitespace and ignoring case.
- Team and role names must match the template exactly (again ignoring case and surrounding whitespace).
- Fields that don't apply to a row are left empty.

---

## 1. `template.csv`: teams, roles, week types, constraints

The plan says the template is a single file, so each row has a `record_type` and uses only the columns relevant to it.

| Column | Used by | Meaning |
|---|---|---|
| `record_type` | all | `ROLE`, `WEEK_TYPE`, `CONSTRAINT` or `COMBINE` |
| `team` | all | Team name |
| `role` | all | Role name within the team |
| `min_people` | ROLE | People needed. Empty means 1. `0` with `max_people` `0` (or empty) means the role is filled by hand (see below) |
| `max_people` | ROLE | Upper bound of a range. Empty means the same as `min_people` |
| `week_type` | WEEK_TYPE | Name of a special week type, e.g. All Age |
| `rule` | CONSTRAINT | `TEAM_FREQUENCY`, `ROLE_FREQUENCY`, `TOTAL_FREQUENCY`, `CONSECUTIVE` or `PAIRING` |
| `per_weeks` | CONSTRAINT | "On average once every N weeks" (the frequency rules) |
| `strength` | CONSTRAINT | `HARD` or `SOFT` |
| `weight` | CONSTRAINT | Penalty weight. Required for `SOFT`, ignored for `HARD` |
| `enabled` | CONSTRAINT | `TRUE` / `FALSE`. Empty means `TRUE` |
| `with_role` | COMBINE | The second role of the pair. The column may be left out of files without COMBINE rows |

Row types:
- **ROLE**: one row per role. The team list is whatever teams appear in ROLE rows. Examples: `Explorers / Lead` (min 1), `Welcomers / Helpers` (min 4, max 5). A role needing 0 people (`min_people` and `max_people` both 0) is **filled by hand**: it has one row in the rota, the solver never fills it, and an empty cell there isn't a gap. A name typed into it is still checked against the rules and counts towards that person's limits.
- **WEEK_TYPE**: one row for each team or role that is switched off in a special week type. With `role` empty, the whole team is off. A week type that switches nothing off still needs one row, with `team` empty, so that it exists.
- **CONSTRAINT**:
  - **Frequency is an average over the whole rota.** If the rota has `W` dates on which the team or role is needed, each person is limited to at most `ceil(W / per_weeks)` assignments in that scope. As a `HARD` constraint that limit can't be exceeded. As a `SOFT` one, each assignment over the limit costs `weight`.
  - `TEAM_FREQUENCY`: needs `team`. Counts any role on that team.
  - `ROLE_FREQUENCY`: needs `team` and `role`.
  - `TOTAL_FREQUENCY`: `team` and `role` are empty. Counts any role on any team.
  - `CONSECUTIVE`: discourages serving in two consecutive rota weeks. It is scoped like the frequency rules: `team` alone, `team` + `role`, or both empty for "any role at all". `per_weeks` is empty. Usually `SOFT`, where each back-to-back pair costs `weight`.
  - `PAIRING`: `team`, `role` and `per_weeks` are empty. This row only sets the strength and weight for the same-week and opposite-week preferences people give in the unavailability file.
  - These rules apply to everyone; there are no per-person overrides. More than one row per rule is allowed (e.g. one per team).

- **COMBINE**: `team`, `role` and `with_role`, two different roles of the same team. One person may fill both roles in the same week (e.g. `Music / Band Lead` with `Male Vocalist`). Without a COMBINE row, a person has at most one role a week. Pairs combine pairwise: a person can hold three roles in one week only if all three pairs are listed. Listing the same pair twice (in either order) gives a warning.

The built-in constraints (available, one role per week unless COMBINE allows the pair, eligible roles only) aren't listed because they are always hard. The frequency, consecutive and pairing rules and the solver's fairness count **weeks served**: someone in three combined roles on one date has served once that week.

## 2. `teams.csv`: who can do what

Long format, one row per person per eligible role:

| Column | Meaning |
|---|---|
| `name` | Person's full name |
| `team` | Team, which must exist in the template |
| `role` | Role, which must exist in that team |

A person with three eligible roles has three rows. This is simple to validate. The duplicate check in project stage 3 then becomes "the same name/team/role appears twice".

## 3. `unavailability.csv`: rota dates, absences and pairing preferences

| Column | Used by | Meaning |
|---|---|---|
| `record_type` | all | `DATE` or `PERSON` |
| `date` | DATE | A Sunday the rota covers |
| `week_type` | DATE | Empty for a normal week, otherwise a week type from the template |
| `name` | PERSON | The respondent |
| `unavailable_dates` | PERSON | Dates they can't serve, separated by `;`. Empty means available every week |
| `linked_with` | PERSON | Optional name of one linked person (at most one per person) |
| `link_type` | PERSON | `SAME` or `OPPOSITE` (week). Required if `linked_with` is set |

- The **DATE** rows set the rota period. Without them, a date nobody marked as unavailable would be invisible.
- There is one **PERSON** row per respondent, which mirrors a Google Form response. That keeps the conversion in stage 7 trivial.
- Anyone in `teams.csv` without a PERSON row is treated as available every week. The tool also warns about them, so you can chase up missing responses.
- Every `unavailable_dates` entry must be one of the DATE rows.

## 4. `rota.csv`: solver output, and partial input in stage 2

Grid layout as described in the plan:

| Column | Meaning |
|---|---|
| `team` | Team |
| `role` | Role |
| `slot` | 1..max for that role. A role needing 4–5 people has 5 rows |
| one column per date | Header is the date (`YYYY-MM-DD`). Each cell holds one person's name |

Cell values:
- A name means someone is assigned. In a partial rota uploaded for stage 2, these cells are fixed.
- An empty cell is unfilled. For slots up to `min_people` the solver fills it or flags it. For slots above `min_people` up to `max_people` the solver may fill it but doesn't have to.
- `-` means the role isn't required that week because of the week type. Such cells aren't counted as gaps.

The date columns must match the DATE rows in `unavailability.csv`.

---

## Decisions

1. **Frequency** is an average over the whole rota period, not a rolling window. A separate `CONSECUTIVE` rule, usually soft, discourages anyone serving two weeks in a row.
2. **No per-person frequency overrides.**
3. **At most one link per person.**
4. **Missing respondents** count as always available, and the tool warns about them.
5. **`teams.csv` stays in long format.** The CSV files are mostly read and written by the app. The GUI shows each person on one line with their roles, as the plan describes, whatever the storage format.
6. **The template stays a single file.** Splitting it wouldn't make parsing meaningfully easier, because the `record_type` column already separates the sections. One file also matches how you see the template: one thing to load and save. The GUI's Config tab still shows teams and roles separately from constraints.
