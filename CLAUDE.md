# Church Rota: notes for Claude

## Read first
1. `docs/plan.md`: what the app does, the solver's objectives, the CLI, and the project stages.
2. `example/README.md`: the CSV formats. These are **normative**. If code and that file disagree, the code is wrong. If the plan and that file disagree, raise it with the user.
3. The status table below, to find which stage you're working on. Work on **one stage only**, and don't start the next.

## Conventions
- Python 3.11+. The package is `churchrota`, with source code in `src/churchrota/`. Dependencies go in `pyproject.toml`. Use a local `.venv`; never install into the system Python.
- Users run everything through the launcher scripts `rota` (bash) and `rota.bat` (Windows). These create `.venv` and install dependencies on first run. Keep them working, and keep them the only thing a user needs to run.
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
| 1 | Solver and CLI | Not started | |
| 2 | Partial rotas | Not started | |
| 3 | Validation and `check` | Not started | |
| 4 | Basic GUI | Not started | |
| 5 | Template and teams editing | Not started | |
| 6 | Rota editing | Not started | |
| 7 | Google Form | Not started | |
