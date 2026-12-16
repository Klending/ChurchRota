"""What the GUI has loaded and done so far, kept apart from NiceGUI so it can be tested.

A ``Session`` holds the three input files (template, teams list,
unavailability), the problem they make when all three are valid, and the
rota being worked on. It uses only the core: reading, validation, the solver
and the checker. The NiceGUI page in ``app.py`` displays it.

Editing: ``new_template``/``new_teams`` start empty ones, and ``update``
takes a template or teams list changed with the functions in ``editing``. It
writes it to CSV and reads it back, so it is checked exactly as an upload
would be, then rebuilds the problem. ``edited`` records which of the two
have changes not yet saved.

Rotas: ``base`` is the rota the solver starts from (an empty rota or an
uploaded one; its names are kept) and ``rota`` is the one on screen (the base,
or the solver's result). Pressing Generate again starts from ``base`` again.

Editing the rota: the names in ``base`` are the *pinned* ones, which the
solver keeps where they are. ``set_cell`` changes a cell of ``rota`` and pins
the new name (or clears the cell in both); ``pin``/``unpin`` (and
``pin_all``/``unpin_all``) move a name of ``rota`` into or out of ``base``
without changing what's on screen. Unpinned names are only the solver's
suggestion: Generate re-solves them. ``cell_options`` lists who could go in a
cell and which hard constraints each would break. Nothing stops an edit that
breaks a constraint; ``set_cell`` returns the violations it added, and the
checker reports them like any other.
"""

from __future__ import annotations

import tempfile
from collections import defaultdict
from dataclasses import dataclass, field, replace
from datetime import date
from pathlib import Path
from typing import Callable

from ..constraints import (
    FillCounts,
    UnfilledSlot,
    Violation,
    build_constraints,
    check_rota,
    fill_counts,
    unfilled_required,
)
from ..csvio import (
    csv_bytes,
    read_rota,
    read_teams,
    read_template,
    read_unavailability,
    teams_rows,
    template_rows,
    unavailability_rows,
    write_rota,
)
from ..gdrive import DriveFile
from ..issues import DataError, Issue
from ..models import OFF, ConstraintDef, Rota, RotaDate, Rule, Strength, TeamsList, Template, Unavailability, norm
from ..problem import Problem
from ..solver import PhaseResult, solve
from ..validation import build_problem, check_teams, check_template
from . import editing

TEMPLATE, TEAMS, UNAVAILABILITY, ROTA = "template", "teams", "unavailability", "rota"


def read_upload(reader: Callable[[Path], object], data: bytes, name: str):
    """Read an uploaded file with a ``csvio`` reader, reporting problems under its own name.

    The readers take a path, so the bytes go into a temporary file first.
    The result's ``source`` and the ``DataError`` issues name ``name``, not
    the temporary file.
    """
    name = Path(name).name or "upload.csv"
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / name
        path.write_bytes(data)
        try:
            result = reader(path)
        except DataError as e:
            raise DataError([replace(i, file=name) if i.file == str(path) else i for i in e.issues]) from None
    result.source = name
    return result


# Cell states, for colouring the rota table.
CELL_FILLED = "filled"  # a name the solver (or an upload) put there
CELL_PREFILLED = "prefilled"  # a pinned name (in the base rota), kept by the solver
CELL_UNFILLED = "unfilled"  # empty, and needed to reach min_people
CELL_OPTIONAL = "optional"  # empty, but only an optional slot
CELL_OFF = "off"  # role not needed that week


@dataclass
class Summary:
    """What ``rota check`` would report for the rota on screen."""

    counts: FillCounts
    unfilled: list[UnfilledSlot]
    hard: list[Violation]
    soft: list[Violation]
    warnings: list[Issue]

    @property
    def soft_total(self) -> int:
        return sum(v.penalty for v in self.soft)


@dataclass
class Candidate:
    """Someone who could go in a rota cell, and what putting them there would break."""

    name: str
    breaks: list[str]  # plain reasons for the hard constraints it would break
    penalty: int  # how much it would add to the soft penalty total
    soft: list[str] = field(default_factory=list)  # plain reasons for the soft constraints it would break

    @property
    def label(self) -> str:
        notes = list(self.breaks)
        if self.soft:
            notes.append(f"best avoided: {', '.join(self.soft)}")
        return self.name + (f" ({'; '.join(notes)})" if notes else "")


def _violation_key(v: Violation) -> tuple:
    return (v.constraint.description, v.message, v.people, v.dates)


@dataclass
class Session:
    template: Template | None = None
    teams: TeamsList | None = None
    unavailability: Unavailability | None = None
    # Errors from reading each file, by kind (TEMPLATE, ...).
    file_errors: dict[str, list[Issue]] = field(default_factory=dict)
    # Errors from validating the three files together (cross-file checks).
    # Before all three are loaded, it holds the errors from checking the template
    # (and the teams list against it) on their own, and ``input_warnings`` the warnings.
    problem_errors: list[Issue] = field(default_factory=list)
    input_warnings: list[Issue] = field(default_factory=list)
    problem: Problem | None = None
    edited: set[str] = field(default_factory=set)  # TEMPLATE / TEAMS / UNAVAILABILITY with unsaved changes
    # Where each file (TEMPLATE / TEAMS / UNAVAILABILITY / ROTA) lives on disk, when known: it was
    # loaded from a path (command line or an Open dialog) or saved to one. Save overwrites it.
    paths: dict[str, Path] = field(default_factory=dict)
    # The Google Drive file each one came from or was saved to, instead of a path (stage 12).
    drive: dict[str, DriveFile] = field(default_factory=dict)

    base: Rota | None = None
    rota: Rota | None = None
    rota_warnings: list[Issue] = field(default_factory=list)
    solved: bool = False
    phases: list[PhaseResult] = field(default_factory=list)
    message: str = ""  # what happened to the rota after the last change of input

    time_limit: float = 60.0
    seed: int = 0

    # ----- loading -----

    def load(self, kind: str, data: bytes | None = None, name: str = "", path: str | Path | None = None,
             drive: DriveFile | None = None) -> None:
        """Load one input file, from uploaded bytes or a path. Raises ``DataError`` if unreadable.

        On success the problem is rebuilt. On failure the previously loaded
        file of that kind (if any) is kept, and the errors are in ``file_errors``.
        """
        reader = {TEMPLATE: read_template, TEAMS: read_teams, UNAVAILABILITY: read_unavailability}[kind]
        try:
            loaded = reader(path) if path is not None else read_upload(reader, data or b"", name)
        except DataError as e:
            self.file_errors[kind] = e.issues
            raise
        self.file_errors.pop(kind, None)
        self.edited.discard(kind)
        self._remember(kind, path, drive)
        setattr(self, kind, loaded)
        self._rebuild()

    def _remember(self, kind: str, path: str | Path | None, drive: DriveFile | None = None) -> None:
        """Where a loaded file lives: a path, a Drive file, or neither (uploaded, or made in the app)."""
        self.paths.pop(kind, None)
        self.drive.pop(kind, None)
        if path is not None:
            self.paths[kind] = Path(path).resolve()
        elif drive is not None:
            self.drive[kind] = drive

    def saved_to(self, kind: str, path: Path | None, drive: DriveFile | None = None) -> None:
        """The file was saved (to ``path`` or a Drive file, if known, which later Saves then overwrite)."""
        if path is not None or drive is not None:
            self._remember(kind, path, drive)
        self.mark_saved(kind)

    def csv_to_save(self, kind: str) -> bytes:
        return self.rota_csv() if kind == ROTA else self.csv_for(kind)

    def use_unavailability(self, data: Unavailability, name: str = "unavailability.csv") -> None:
        """Load unavailability data made in the app (from the Google Form), marked as not saved.

        It goes through CSV, so it gets the same checks as an uploaded file.
        """
        self.load(UNAVAILABILITY, data=csv_bytes(unavailability_rows(data)), name=name)
        self.edited.add(UNAVAILABILITY)

    def person_names(self) -> list[str]:
        """Everyone on the teams list, as spelt there."""
        return [p.name for p in self.teams.people.values()] if self.teams else []

    def week_types_by_date(self) -> dict[date, str]:
        """The special weeks marked in the loaded unavailability data."""
        u = self.unavailability
        return {rd.date: rd.week_type for rd in u.dates if rd.week_type} if u else {}

    # ----- creating and editing the template and teams list -----

    def new_template(self) -> None:
        """Start a new, empty template (replacing the one loaded, if any)."""
        self.update(template=editing.new_template())
        self._remember(TEMPLATE, None)

    def new_teams(self) -> None:
        """Start a new, empty teams list (replacing the one loaded, if any)."""
        self.update(teams=editing.new_teams())
        self._remember(TEAMS, None)

    def update(self, template: Template | None = None, teams: TeamsList | None = None) -> None:
        """Replace the template and/or teams list with edited ones, then rebuild the problem.

        Each is written to CSV and read back, so it gets the same checks as an
        uploaded file and its row numbers are those of the file it saves as.
        """
        for kind, obj, rows, reader, default in (
            (TEMPLATE, template, template_rows, read_template, "template.csv"),
            (TEAMS, teams, teams_rows, read_teams, "teams.csv"),
        ):
            if obj is None:
                continue
            loaded = read_upload(reader, csv_bytes(rows(obj)), Path(obj.source or default).name)
            setattr(self, kind, loaded)
            self.file_errors.pop(kind, None)
            self.edited.add(kind)
        self._rebuild()

    def update_template(self, template: Template, teams: TeamsList | None = None) -> None:
        """``update`` for a template edit that may have followed through to the teams list.

        The teams list is only replaced (and marked edited) if its rows changed.
        """
        if teams is not None and self.teams is not None and teams.entries == self.teams.entries:
            teams = None
        self.update(template=template, teams=teams)

    def csv_for(self, kind: str) -> bytes:
        """The template, teams list or unavailability file as CSV, for saving."""
        obj = getattr(self, kind)
        if obj is None:
            raise DataError(f"there is no {kind} to save")
        rows = {TEMPLATE: template_rows, TEAMS: teams_rows, UNAVAILABILITY: unavailability_rows}[kind]
        return csv_bytes(rows(obj))

    def week_type_options(self) -> list[str]:
        """The week types defined in the template, by name, in template order."""
        return [name for name, _ in self.template.week_types.values()] if self.template else []

    def set_week_type(self, d: date, week_type: str | None) -> list[tuple[int, str]]:
        """Mark a rota date as a special week (a week type from the template), or normal (``None``/``""``).

        Changes the DATE row of the unavailability file (marked unsaved) and
        rebuilds the problem, keeping the rota. In cells the week type
        switches off, unpinned (solver) names are cleared to ``-``; pinned
        names stay (the checker reports them) and are returned as
        ``(row, name)`` so the caller can tell the user.
        """
        if self.problem is None or self.unavailability is None:
            raise DataError("load a valid template, teams list and unavailability file first")
        if d not in self.problem.dates:
            raise DataError(f"{d.isoformat()} is not a rota date")
        name = None
        if week_type:
            match = self.template.week_types.get(norm(week_type))
            if match is None:
                raise DataError(f"week type {week_type!r} is not defined in the template")
            name = match[0]
        u = self.unavailability
        dates = [RotaDate(rd.date, name, line=rd.line) if rd.date == d else rd for rd in u.dates]
        self.unavailability = Unavailability(dates=dates, responses=u.responses, person_rows=u.person_rows,
                                             source=u.source)
        self.edited.add(UNAVAILABILITY)
        self._rebuild()
        kept: list[tuple[int, str]] = []
        if self.rota is None or self.problem is None:
            return kept
        for i, row in enumerate(self.rota.rows):
            if self.problem.active(row.role_key, d) or not self.rota.filled(i, d):
                continue
            if self.pinned(i, d):
                kept.append((i, self.base.get(i, d).strip()))
            else:
                self.rota.cells[(i, d)] = OFF
        return kept

    def file_name(self, kind: str) -> str:
        """The name to save a file as: where it was last opened or saved, the name it was loaded as, or the default."""
        if kind in self.paths:
            return self.paths[kind].name
        if kind in self.drive:
            return self.drive[kind].name
        obj = getattr(self, kind, None)
        return Path(getattr(obj, "source", None) or f"{kind}.csv").name

    def mark_saved(self, kind: str) -> None:
        self.edited.discard(kind)

    def _rebuild(self) -> None:
        """Rebuild the problem after an input changed, keeping the rota if it still fits."""
        old_base, old_rota = self.base, self.rota
        self.problem, self.problem_errors, self.input_warnings, self.message = None, [], [], ""
        self.base = self.rota = None
        self.solved, self.phases = False, []
        if not (self.template and self.teams and self.unavailability):
            # Check what can be checked without all three, so edits show their problems at once.
            issues = check_template(self.template) if self.template else []
            if self.template and self.teams:
                issues += check_teams(self.teams, self.template)
            self.problem_errors = [i for i in issues if i.is_error]
            self.input_warnings = [i for i in issues if not i.is_error]
            return
        try:
            self.problem = build_problem(self.template, self.teams, self.unavailability)
        except DataError as e:
            self.problem_errors = e.issues
            if old_rota is not None:
                self.message = "The rota was cleared because the input files have errors."
            return
        if old_rota is None:
            return
        try:
            self.base = self.problem.align_rota(old_base)
            self.rota = self.problem.align_rota(old_rota)
        except DataError:
            self.base = self.rota = None
            self.message = "The rota was cleared because it no longer fits the template and dates."

    def load_rota(self, data: bytes | None = None, name: str = "", path: str | Path | None = None,
                  drive: DriveFile | None = None) -> None:
        """Load an existing (possibly partial) rota as the starting point. Raises ``DataError``."""
        if self.problem is None:
            raise DataError("load a valid template, teams list and unavailability file first")
        warnings: list[Issue] = []
        try:
            partial = read_rota(path) if path is not None else read_upload(read_rota, data or b"", name)
            aligned = self.problem.align_rota(partial, complete=False, warnings=warnings)
        except DataError as e:
            self.file_errors[ROTA] = e.issues
            raise
        self.file_errors.pop(ROTA, None)
        self._remember(ROTA, path, drive)
        self.rota_warnings = warnings
        self.base, self.rota = aligned, _copy(aligned)
        self.solved, self.phases, self.message = False, [], ""

    def new_empty_rota(self) -> None:
        if self.problem is None:
            raise DataError("load a valid template, teams list and unavailability file first")
        self.base = self.problem.empty_rota()
        self.rota = _copy(self.base)
        self.rota_warnings, self.solved, self.phases, self.message = [], False, [], ""
        self.file_errors.pop(ROTA, None)

    # ----- solving and checking -----

    def generate(self) -> None:
        """Solve from ``base`` (an empty rota if there is none). Blocks for up to ``time_limit``."""
        if self.problem is None:
            raise DataError("load a valid template, teams list and unavailability file first")
        if self.base is None:
            self.new_empty_rota()
        time_limit = max(1.0, float(self.time_limit or 60.0))
        result = solve(self.problem, time_limit=time_limit, seed=self.seed, partial=self.base)
        self.rota, self.phases, self.solved = result.rota, result.phases, True
        self.message = ""

    def summary(self) -> Summary | None:
        if self.problem is None or self.rota is None:
            return None
        violations = check_rota(self.problem, self.rota, build_constraints(self.problem))
        return Summary(
            counts=fill_counts(self.problem, self.rota),
            unfilled=unfilled_required(self.problem, self.rota),
            hard=[v for v in violations if v.hard],
            soft=[v for v in violations if not v.hard],
            warnings=self.problem.warnings + self.rota_warnings,
        )

    def cell_states(self, summary: Summary | None = None) -> dict[tuple[int, date], str]:
        """State of every cell of ``rota`` (CELL_*), for colouring the table.

        For each role and date, the first empty cells (in slot order) up to
        the number of required slots still missing are CELL_UNFILLED; any
        other empty cells are CELL_OPTIONAL.
        """
        rota, problem = self.rota, self.problem
        if rota is None or problem is None:
            return {}
        missing = {(norm(u.team), norm(u.role), u.date): u.missing for u in (summary or self.summary()).unfilled}
        states: dict[tuple[int, date], str] = {}
        for d in rota.dates:
            for i, row in enumerate(rota.rows):
                value = rota.get(i, d).strip()
                if not problem.active(row.role_key, d):
                    states[(i, d)] = CELL_OFF if value in ("", OFF) else CELL_FILLED
                elif value and value != OFF:
                    states[(i, d)] = CELL_PREFILLED if self.pinned(i, d) else CELL_FILLED
                else:
                    key = (*row.role_key, d)
                    if missing.get(key, 0) > 0:
                        states[(i, d)] = CELL_UNFILLED
                        missing[key] -= 1
                    else:
                        states[(i, d)] = CELL_OPTIONAL
        return states

    def problem_cells(self, summary: Summary | None = None) -> set[tuple[int, date]]:
        """Cells holding a person named in a hard violation, on one of its dates."""
        rota = self.rota
        if rota is None:
            return set()
        hard = (summary or self.summary()).hard if self.problem else []
        flagged: dict[date, set[str]] = defaultdict(set)
        for v in hard:
            for d in v.dates:
                flagged[d].update(norm(p) for p in v.people)
        return {(i, d) for (i, d), value in rota.cells.items() if norm(value) in flagged.get(d, ())}

    # ----- editing the rota -----

    def _start_rota(self) -> None:
        """Make sure there is a rota to edit (an empty one if there is none)."""
        if self.rota is None:
            self.new_empty_rota()

    def _blank(self, row: int, d: date) -> str:
        """What an empty cell holds: "" on a week the role is needed, ``-`` otherwise."""
        return "" if self.problem.active(self.rota.rows[row].role_key, d) else OFF

    def pinned(self, row: int, d: date) -> bool:
        """Is the cell's name pinned (in ``base``), so the solver keeps it?"""
        return self.base is not None and self.base.filled(row, d)

    def set_cell(self, row: int, d: date, name: str) -> list[Violation]:
        """Put ``name`` in a cell and pin it, or clear the cell if ``name`` is empty (or ``-``).

        Any name is allowed, even one breaking a hard constraint or not on the
        teams list (the solver then just leaves the slot to them). Returns the
        violations (hard and soft) that the rota has now and didn't before.
        """
        if self.problem is None:
            raise DataError("load a valid template, teams list and unavailability file first")
        self._start_rota()
        if not (0 <= row < len(self.rota.rows) and d in self.rota.dates):
            raise DataError("there is no such cell in the rota")
        constraints = build_constraints(self.problem)
        before = {_violation_key(v) for v in check_rota(self.problem, self.rota, constraints)}
        name = " ".join(name.split())
        value = name if name and name != OFF else self._blank(row, d)
        self.rota.cells[(row, d)] = value
        self.base.cells[(row, d)] = value
        return [v for v in check_rota(self.problem, self.rota, constraints) if _violation_key(v) not in before]

    def pin(self, row: int, d: date) -> None:
        """Keep the name now in a cell when generating again."""
        if self.rota is not None and self.rota.filled(row, d):
            self.base.cells[(row, d)] = self.rota.get(row, d).strip()

    def unpin(self, row: int, d: date) -> None:
        """Let the solver choose this cell again (the name stays on screen until then)."""
        if self.base is not None and self.base.filled(row, d):
            self.base.cells[(row, d)] = self._blank(row, d)

    def pin_all(self) -> None:
        """Pin every name in the rota."""
        if self.rota is not None:
            for (i, d) in list(self.rota.cells):
                self.pin(i, d)

    def unpin_all(self) -> None:
        """Unpin every name, so Generate re-solves the whole rota."""
        if self.rota is not None:
            for (i, d) in list(self.base.cells):
                self.unpin(i, d)

    def cell_options(self, row: int, d: date) -> list[Candidate]:
        """Everyone eligible for the cell's role, best first, with what each would break there.

        Each candidate is tried in the cell in place of whoever is there now,
        and the checker's result compared with the cell left empty. People
        breaking no hard constraint come first, then by added soft penalty,
        then by name.
        """
        problem, rota = self.problem, self.rota
        if problem is None or rota is None:
            return []
        role = rota.rows[row].role_key
        constraints = build_constraints(problem)
        trial = _copy(rota)
        trial.cells[(row, d)] = self._blank(row, d)
        empty = check_rota(problem, trial, constraints)
        base_keys = {_violation_key(v) for v in empty}
        base_penalty = sum(v.penalty for v in empty if not v.hard)
        out = []
        for person in problem.people:
            if not problem.eligible(person, role):
                continue
            name = problem.name(person)
            trial.cells[(row, d)] = name
            violations = check_rota(problem, trial, constraints)
            breaks: list[str] = []
            soft: list[str] = []
            for v in violations:
                if _violation_key(v) in base_keys:
                    continue
                reasons = breaks if v.hard else soft
                reason = v.constraint.reason(v, problem, name)
                if reason not in reasons:
                    reasons.append(reason)
            penalty = sum(v.penalty for v in violations if not v.hard) - base_penalty
            out.append(Candidate(name, breaks, max(0, penalty), soft))
        return sorted(out, key=lambda c: (bool(c.breaks), c.penalty, norm(c.name)))

    def rota_csv(self) -> bytes:
        if self.rota is None:
            raise DataError("there is no rota to save")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "rota.csv"
            write_rota(self.rota, path)
            return path.read_bytes()

    # ----- describing the inputs, for display -----

    def issues_for(self, kind: str) -> list[Issue]:
        """Errors and warnings to show beside one input file."""
        if kind in self.file_errors:
            return self.file_errors[kind]
        if kind == ROTA:
            return self.rota_warnings
        source = getattr(getattr(self, kind, None), "source", None)
        issues = self.problem_errors + (self.problem.warnings if self.problem else self.input_warnings)
        return [i for i in issues if i.file == source]


def _copy(rota: Rota) -> Rota:
    return Rota(dates=list(rota.dates), rows=list(rota.rows), cells=dict(rota.cells), source=rota.source)


RULE_LABELS = {
    Rule.TEAM_FREQUENCY: "Team frequency",
    Rule.ROLE_FREQUENCY: "Role frequency",
    Rule.TOTAL_FREQUENCY: "Total frequency",
    Rule.CONSECUTIVE: "No consecutive weeks",
    Rule.PAIRING: "Pairing",
}


def describe_constraint(c: ConstraintDef) -> str:
    """One line for a template CONSTRAINT row, e.g. 'Team frequency, Tech: at most once every 3 weeks'."""
    label = RULE_LABELS[c.rule]
    scope = " / ".join(x for x in (c.team, c.role) if x)
    if c.rule is Rule.PAIRING:
        text = "Pairing: people who asked to serve on the same or opposite weeks as someone"
    elif c.rule is Rule.CONSECUTIVE:
        text = f"{label}{', ' + scope if scope else ' (any role)'}: not on two rota dates in a row"
    else:
        per = c.per_weeks or 1
        text = f"{label}, {scope or 'any role'}: at most once every {per} week{'s' if per != 1 else ''}"
    if c.strength is Strength.SOFT:
        text += f" (weight {c.weight})"
    return text


def role_count(min_people: int, max_people: int) -> str:
    """'1', '2' or '4 - 5': how many people a role needs."""
    return str(min_people) if min_people == max_people else f"{min_people} - {max_people}"


def people_roles(teams: TeamsList) -> list[tuple[str, list[tuple[str, list[str]]]]]:
    """Each person with their roles grouped by team, as written in the file (duplicates dropped)."""
    people: dict[str, tuple[str, dict[str, tuple[str, list[str]]]]] = {}
    for e in teams.entries:
        name, teams_of = people.setdefault(norm(e.name), (e.name, {}))
        team, roles = teams_of.setdefault(norm(e.team), (e.team, []))
        if norm(e.role) not in {norm(r) for r in roles}:
            roles.append(e.role)
    return sorted(
        ((name, list(teams_of.values())) for name, teams_of in people.values()), key=lambda p: norm(p[0])
    )


__all__ = [
    "CELL_FILLED",
    "Candidate",
    "CELL_OFF",
    "CELL_OPTIONAL",
    "CELL_PREFILLED",
    "CELL_UNFILLED",
    "ROTA",
    "Session",
    "Summary",
    "TEAMS",
    "TEMPLATE",
    "UNAVAILABILITY",
    "describe_constraint",
    "people_roles",
    "read_upload",
    "role_count",
]
