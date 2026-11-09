# Church Rota

A tool for building Sunday rotas for a church. It handles:

- **Rota template**: the teams, the roles in each team, how many people each role needs, and the rules for filling them. Examples: how often someone serves, no serving two weeks in a row, couples on the same or opposite weeks, and special weeks such as All Age services.
- **Teams list**: who serves, and which roles each person can do.
- **Unavailability**: which Sundays each person can't serve, gathered through a Google Form or uploaded as a CSV.
- **Solving**: generates a rota that respects the rules, using Google OR-Tools. If some slots can't be filled, they are left blank for you to decide.
- **Editing**: adjust the rota by hand, with warnings about any rules an edit breaks, then save it as a CSV.

At first it will run from the command line. A browser-based interface built with NiceGUI will follow. See [`docs/plan.md`](docs/plan.md) for the full plan and project stages.

> **Status:** early development. The command-line solver (`rota solve`) works; partial rotas, input validation and the GUI are still to come.

## Data files

The app reads and writes four CSV files: template, teams, unavailability and rota. Their formats are described in [`example/README.md`](example/README.md), and the `example/` folder contains sample data. All the names in it are made up.

## Requirements

- Linux, macOS or Windows.
- An internet connection the first time you run the app.

You don't need to install Python yourself. The app needs Python 3.11 to 3.14. If your computer already has one, the launcher uses it. If not, the launcher downloads one just for this app.

## Installation

There is nothing to install by hand. Download or clone this repository, then run the launcher from the repository folder:

- Linux/macOS: `./rota`
- Windows: `rota.bat`

On first run, the launcher:

1. gets [uv](https://docs.astral.sh/uv/), a tool that sets up Python environments. It uses `uv` if it's already installed, otherwise it downloads it into the `.uv` folder;
2. uses uv to create a virtual environment in `.venv` with Python 3.11 to 3.14, downloading Python into `.uv/python` if your computer doesn't have a suitable one;
3. installs the app and its dependencies (mainly Google OR-Tools) into `.venv`.

This takes a minute or so. After that it starts straight away. Nothing is installed outside the repository folder, apart from uv's download cache, and the launcher doesn't change your `PATH` or shell settings. It reinstalls the app automatically if `pyproject.toml` changes.

To use a particular Python, set `ROTA_PYTHON` to its path (or a version such as `3.13`) before the first run. To start again from scratch, delete the `.venv` folder (and `.uv` too, to remove the downloaded uv and Python).

## Usage

### Command line

Generate a rota from a template, a teams list and an unavailability file:

```
./rota solve --template example/template.csv --teams example/teams.csv \
             --unavailability example/unavailability.csv --output rota.csv
```

(On Windows use `rota.bat` and put the command on one line.)

Options:

| Option | Meaning |
|---|---|
| `--template T.csv` | Rota template: teams, roles, week types and constraints |
| `--teams TEAMS.csv` | Teams list: who can do which role |
| `--unavailability U.csv` | Rota dates, unavailable dates and pairing links |
| `--output ROTA.csv` | Where to write the rota |
| `--time-limit SECONDS` | How long the solver may run. Default 60 |
| `--seed N` | Random seed. Default 0 |

The rota CSV has one row per team, role and slot, and one column per date. Empty cells are slots nobody could fill, and `-` marks a role that isn't needed that week because of the week type. You can open it in any spreadsheet program to edit it.

`solve` then prints a summary:

- how many required and optional slots were filled, and every required slot left empty (by date, team and role);
- the soft constraint penalties incurred, and exactly which assignments caused them;
- data warnings, such as people in the unavailability file who aren't on the teams list, or people on the teams list who didn't respond (they are treated as available every week);
- how each phase of the solver went.

The exit code is 0 when a rota was written, even if some slots are empty, and non-zero if an input file can't be read.

How the solver decides: hard constraints are never broken, and slots are left empty rather than break one. Within that, it works through these goals in order, each one fixed before moving on to the next:

1. Fill as many required slots as possible.
2. Keep the weighted soft-constraint penalties as low as possible.
3. Fairness: keep the busiest person on each team as lightly used as possible.
4. Fill optional slots (between `min_people` and `max_people`), as long as that doesn't make anyone busier than step 3 allowed.
5. Fairness: spread the work as evenly as possible within each team.

The solver runs on several threads within the time limit. Running again with the same files and `--seed` gives the same rota when the solver finishes every step before the time limit. If it runs out of time on a step, a second run can give a different rota of the same quality. A longer `--time-limit` makes this less likely.

Not available yet: `--rota` (start from a partially filled rota), `rota check` and `rota gui`.

### GUI

_Not available yet._

## Running the tests

Install the test dependencies into the app's virtual environment (run `./rota` once first so that `.venv` exists), then run pytest:

```
.venv/bin/python -m pip install -e ".[test]"
.venv/bin/python -m pytest
```

On Windows, use `.venv\Scripts\python.exe` instead of `.venv/bin/python`. The end-to-end tests solve the example data and take about 30 seconds.
