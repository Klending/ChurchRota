# Church Rota: notes for Claude

## Read first
1. `docs/plan.md`: what the app does, the solver's objectives, the CLI, and the project stages.
2. `example/README.md`: the CSV formats. These are **normative**. If code and that file disagree, the code is wrong. If the plan and that file disagree, raise it with the user.
3. The status table below, to find which stage you're working on. Work on **one stage only**, and don't start the next.

## Conventions
- Python 3.11+. The package is `churchrota`, with source code in `src/churchrota/`. Dependencies go in `pyproject.toml`. Use a local `.venv`; never install into the system Python.
- Users run everything through the launcher scripts `rota` (bash) and `rota.bat` (Windows). On first run these get uv (from PATH, or downloaded into `.uv/`), use it to create `.venv` with a supported Python (downloaded into `.uv/python/` if needed), and install dependencies. Keep them working, and keep them the only thing a user needs to run. The supported Python range is `PY_RANGE` in both launchers (currently `>=3.11,<3.15`, capped at the newest Python OR-Tools has wheels for); keep the two in step.
- Core code (models, CSV reading and writing, validation, constraints, solver) must not import from front ends (CLI, GUI).
- Constraints are defined once and shared by the solver and the rota checker.
- Tests use pytest and live in `tests/`. Prefer small hand-made inputs for unit tests, plus an end-to-end test on `example/`.
- The solver uses OR-Tools CP-SAT. Hard constraints are never violated; unfilled slots are allowed. The objective priorities are in `docs/plan.md`.
- The constraints listed as out of scope in `docs/plan.md` must not be implemented, even partially.

## Data and privacy
- Data in `example/` uses made-up names. Never add real people's names or personal details to the repo.
- `example/MasterRota*.csv` are real legacy files. They are git-ignored and may not be present. Don't read them for development, and never commit them.

## Finishing a stage
A stage is done when:
1. Its "Done when" criteria in `docs/plan.md` are met and all tests pass.
2. The Requirements, Installation, Usage and Running the tests sections of `README.md` say how to run what exists so far.
3. The status table below is updated, with any notes the next stage needs (known limitations, decisions taken).

## Status
| Stage | Description | Status | Notes |
|---|---|---|---|
| 1 | Solver and CLI | Done | See notes below. |
| 2 | Partial rotas | Done | See notes below. |
| 3 | Validation and `check` | Done | See notes below. |
| 4 | Basic GUI | Done | See notes below. |
| 5 | Template and teams editing | Not started | |
| 6 | Rota editing | Not started | |
| 7 | Google Form | Not started | |

### Stage 1 notes
- **Layout:** `models.py` (dataclasses, `norm()` for case/whitespace-insensitive matching), `csvio.py` (read template/teams/unavailability, write rota; `DataError`), `problem.py` (`Problem` combines the three files: active roles per date, eligibility, availability, deduplicated pairing links, data warnings), `constraints.py` (shared constraint classes, each with `check()` for the checker and `add_to_model()`/`allows()` for the solver; `check_rota()`, `unfilled_required()`), `solver.py` (CP-SAT), `cli.py` (front end).
- **Solver phases (lexicographic):** required fill → soft penalties → sum over teams of the busiest person's load → optional fill → sum of squared per-person-per-team counts. Each phase's value is fixed as a constraint and its solution passed as a hint. Fairness is split around the optional phase because pure sum-of-squares before optional fill would never fill an optional slot. Consequence: an optional slot is only filled if it doesn't raise the busiest person's load on that team (see `test_optional_slots_never_outrank_fairness`).
- **Repeatability:** wall-clock time limit on 8 workers. Same seed gives the same rota only if every phase finishes OPTIMAL; the example data's later phases usually hit the limit, so runs can differ. CP-SAT's deterministic modes (interleaved search, single worker) were tried and were far too slow.
- **Semantics chosen:** "Consecutive" means adjacent in the full rota date list, so a week where the scoped team is switched off still separates the weeks either side of it. Pairing applies on every rota date: with SAME, if one person is away and the other serves, that's a penalty (hard SAME stops the other serving). Links are deduplicated into unordered pairs; a person may end up in two pairs if two people link to them. Unknown people in links or responses are ignored with a warning.
- **Validation:** only what's needed to read files (missing columns, bad numbers/dates/enums raise `DataError` with file and row). The data warnings in `problem.py` are a start for stage 3, which still needs its full list and tests.
- **Launchers:** both tested from a clean folder: `rota` on Linux (WSL, system Python 3.10 only, so uv downloaded 3.14), and `rota.bat` on Windows via WSL interop (it found the Microsoft Store Python 3.13). The dev machine's system Python is 3.10; uv handles that.

### Stage 2 notes
- **Reading:** `csvio.read_rota()` reads the grid as written (`Rota.lines` holds file line numbers). Every column other than team/role/slot must be a date. `Problem.align_rota()` copies names into the `empty_rota()` layout by (role, slot) and date, raising `DataError` (no file path; the CLI adds it) for a date column that isn't a rota date, an unknown team/role, a slot outside 1..max_people, or a duplicated (role, slot) row. Missing rows/date columns count as empty; `-` or empty on an active week becomes empty (solver fills it). Stage 3 should add the remaining rota-structure checks (e.g. missing dates/rows as errors, if wanted) and file+row context; `align_rota` is the place.
- **Solver:** pre-fills are constants, not variables: `ModelContext.fixed[(person, date)]` (people on the teams list only). Names not on the list only take up their slot. A person with any pre-fill on a date gets no variables that date. Constraints use `m.serving()` (free vars, constant 0/1) and `m.at_most(free, const, limit)`, which holds free vars to `max(0, limit - const)` so a hard-breaking pre-fill can never make the model infeasible; the solver just adds nothing that worsens it. Pre-fills count in slot capacity, required-fill, frequency, consecutive, pairing, fairness (both phases) and the optional-fill total. `_to_rota` keeps pre-fills in their exact cell and puts solver names in the remaining empty cells of that role/date in slot order.
- **Hard SAME pairing:** if either person is pre-filled on a date, the other is *not* forced to serve (forcing could be infeasible); if they don't, the checker reports it as a hard violation from the pre-fill.
- **Warnings:** the solver never breaks a hard constraint, so every hard violation of the final rota comes from a pre-fill. The CLI prints them under "Warning: pre-filled cells break hard constraints". There is no separate pre-fill warning list in the core; stage 3's `check` can reuse `check_rota`.

### Stage 3 notes
- **Layout:** `issues.py` (`Issue` with severity, file and row; `DataError` carries a list of issues; `csvio` re-exports it). `validation.py` holds the cross-row and cross-file checks and `load_problem()`/`build_problem()`, which read, validate and combine the three files, raising one `DataError` listing every error. `problem.warnings` then holds every warning (validation's plus `Problem`'s own about ignored people and links), as `Issue`s ordered by file and row. Front ends should use `load_problem`/`build_problem`, not construct `Problem` directly (tests still do, for brevity).
- **Readers** check everything that's one row at a time (enums, numbers, dates, empty required fields, ROLE ranges, the shape of CONSTRAINT rows), skip a bad row and carry on, then raise all errors at once. `load_problem` reads all three files before raising, so errors from every file are reported together. Model rows carry `line` (excluded from equality) and models carry `source`, for messages.
- **Rules chosen beyond the plan's list:** errors for a duplicate ROLE, duplicate DATE, no DATE rows, WEEK_TYPE naming an unknown team/role, `max_people` < 1, negative `min_people`, `TEAM_FREQUENCY` with a role, `ROLE_FREQUENCY` without both, `TOTAL_FREQUENCY`/`PAIRING` with a team or role, `CONSECUTIVE` with a role but no team, a frequency rule without `per_weeks` >= 1, `SOFT` without `weight` >= 1 (example/README says weight is required for SOFT). Warnings for a repeated PERSON row (last wins), a self-link, and a `link_type` without `linked_with`.
- **Rota structure:** `align_rota(partial, complete=..., warnings=...)` reports every mismatch at once with file and row. Extra/unknown dates, rows, slots and duplicate rows are always errors. Missing date columns or rows are errors for `check` (`complete=True`, as example/README says the date columns must match) but only warnings for `solve --rota`, where they count as empty (stage 2 behaviour, and `example/rota.csv` is header-only).
- **`rota check`** prints fill counts and unfilled required slots, hard violations, soft penalties and warnings, using `check_rota`. Exit code 0 = no hard violation, 1 = hard violation(s), 2 = invalid input. The summary printing in `cli.py` is split into `print_fill`/`print_soft`/`print_warnings`, shared by `solve` and `check`.

### Stage 4 notes
- **Layout:** `gui/state.py` holds `Session`, plain Python with no NiceGUI import: it loads files (from upload bytes via `read_upload`, which writes them to a temp file and renames the source to the uploaded file name, or from paths), rebuilds the `Problem` with `build_problem` whenever an input changes, solves, and works out cell states (`cell_states`, `problem_cells`) and the `Summary` (same content as `rota check`). `gui/app.py` holds `RotaApp` (the NiceGUI page, one per browser tab, with refreshable sections) and `start()`. `cli.py` adds `rota gui` (optional `--template/--teams/--unavailability/--rota` to preload, `--port`, `--no-browser`) and imports the GUI lazily. Core change: `constraints.fill_counts()`, now shared by the CLI and the GUI.
- **Dependency:** `nicegui>=4,<5` (4.0.0 was current). NiceGUI ships an LLM guide at `.venv/lib/python3.*/site-packages/nicegui/llms.md`, which is worth reading before stages 5 and 6.
- **State:** a single `Session` per server (a local, single-user app), so a reload keeps the data. Two browser tabs share data but don't refresh each other. The server binds to 127.0.0.1 only, on the first free port from 8080.
- **Rotas:** `Session.base` is the empty or uploaded starting rota and `Session.rota` is the one on screen. Generate always solves from `base` (`solve(partial=base)`), so names in `base` show bold (CELL_PREFILLED) after a solve. When an input file changes, the rota is re-aligned to the new problem if it still fits, and cleared with a message if not. Stage 6's editing should edit `base`/`rota` and can reuse `summary()`/`cell_states()`/`problem_cells()` for its warnings.
- **Unfilled cells:** for each role and date, the first empty slots up to the number of required slots still missing are marked unfilled (red). Any other empty cells are optional (grey).
- **Solving:** runs in `run.io_bound` (OR-Tools releases the GIL), with a spinner and an elapsed-time label. A UI update after an `await` whose triggering element has been refreshed away must run `with self.root:` (a never-rebuilt container), or NiceGUI raises "parent element ... deleted".
- **Not yet:** "Create unavailability form" is a disabled button (stage 7). Template/teams editing (stage 5) and rota editing (stage 6) aren't started. The Config tab already shows teams, roles with counts, week types and constraints grouped hard/soft, ready for editing controls.
- **Tests:** `tests/test_gui_state.py` (Session) and `tests/test_gui.py` (NiceGUI `user_simulation(root=...)` driven with `asyncio.run`, so no pytest-asyncio is needed; it covers page content, generate and the CSV download). Uploads can't be simulated by the test user, so the upload path is tested through `Session.load(..., data, name)`. Not checked in a real browser by Claude: the user tests the look by hand.
