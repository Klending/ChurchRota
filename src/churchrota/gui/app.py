"""The NiceGUI front end: ``rota gui``.

One page with three tabs, following the steps in ``docs/plan.md``:

* **Config**: load the rota template and see its teams, roles, week types and constraints.
* **Teams**: load the teams list and see who can do what.
* **Rota**: load the unavailability data, start from an empty or uploaded
  rota, run the solver, see the rota with unfilled cells flagged, and save it.

All the work is done by the ``Session`` in ``state.py``. This module only
displays it. The app is for one person on their own computer, so there is a
single ``Session`` for the server, and it listens on localhost only.
"""

from __future__ import annotations

import socket
import time
from datetime import date
from pathlib import Path

from nicegui import events, run, ui

from ..issues import DataError, Issue
from ..models import norm
from .state import (
    CELL_OFF,
    CELL_OPTIONAL,
    CELL_UNFILLED,
    ROTA,
    TEAMS,
    TEMPLATE,
    UNAVAILABILITY,
    Session,
    Summary,
    describe_constraint,
    people_roles,
    role_count,
)

CSS = """
.rota-table td { white-space: nowrap; }
.cell-unfilled { background: #fde8e7; color: #b42318; font-style: italic; }
.cell-optional { background: #f7f7f8; }
.cell-off { background: #f0f0f0; color: #a0a0a0; text-align: center; }
.cell-prefilled { font-weight: 600; }
.cell-problem { box-shadow: inset 0 0 0 2px #d92d20; }
.legend-swatch { display: inline-block; width: 1.1em; height: 1.1em; border: 1px solid #ddd;
                 vertical-align: middle; margin-right: .3em; }
"""

FILE_LABELS = {
    TEMPLATE: "rota template",
    TEAMS: "teams list",
    UNAVAILABILITY: "unavailability data",
    ROTA: "rota",
}


def short_date(d: date) -> str:
    return f"{d.day} {d.strftime('%b')}"


def long_date(d: date) -> str:
    return f"{d.day} {d.strftime('%b %Y')}"


class RotaApp:
    """The page for one browser tab, displaying the shared ``Session``."""

    def __init__(self, session: Session):
        self.s = session
        self.busy = False
        self.started = 0.0

    # ----- page -----

    def build(self) -> None:
        ui.add_css(CSS)
        with ui.header().classes("items-center"):
            ui.icon("event_note", size="md")
            ui.label("Church Rota").classes("text-h6")
        with ui.tabs().classes("w-full") as tabs:
            ui.tab("config", label="Config", icon="tune")
            ui.tab("teams", label="Teams", icon="groups")
            ui.tab("rota", label="Rota", icon="calendar_month")
        # A container that is never rebuilt: handlers whose own element gets
        # refreshed away (e.g. the Generate button) notify from inside it.
        self.root = ui.tab_panels(tabs, value="config").classes("w-full")
        with self.root:
            with ui.tab_panel("config"):
                self.uploader(TEMPLATE)
                self.config_view()
            with ui.tab_panel("teams"):
                self.uploader(TEAMS)
                self.teams_view()
            with ui.tab_panel("rota"):
                self.rota_inputs()
                self.rota_view()

    def refresh_all(self) -> None:
        self.config_view.refresh()
        self.teams_view.refresh()
        self.rota_inputs.refresh()
        self.rota_view.refresh()

    # ----- shared pieces -----

    def uploader(self, kind: str) -> None:
        async def handle(e: events.UploadEventArguments) -> None:
            data = await e.file.read()
            try:
                if kind == ROTA:
                    self.s.load_rota(data, e.file.name)
                else:
                    self.s.load(kind, data, e.file.name)
            except DataError as err:
                n = len(err.issues)
                ui.notify(f"{e.file.name} wasn't loaded: {n} problem{'s' if n != 1 else ''} (listed on the page)",
                          type="negative")
            else:
                ui.notify(f"Loaded {e.file.name}", type="positive")
                if self.s.message:
                    ui.notify(self.s.message, type="warning")
            e.sender.reset()
            with self.root:
                self.refresh_all()

        label = f"Upload {FILE_LABELS[kind]} (.csv)"
        ui.upload(label=label, auto_upload=True, on_upload=handle).props(
            'accept=".csv,text/csv" flat bordered'
        ).classes("w-80").mark(f"upload-{kind}")

    def loaded_line(self, kind: str) -> None:
        obj = getattr(self.s, kind, None)
        if obj is None:
            ui.label(f"No {FILE_LABELS[kind]} loaded yet.").classes("text-grey-7")
        else:
            with ui.row().classes("items-center gap-1"):
                ui.icon("description", color="primary")
                ui.label(f"Loaded: {Path(obj.source or '').name}").tooltip(obj.source or "").classes("font-medium")

    @staticmethod
    def issue_list(issues: list[Issue], title: str | None = None) -> None:
        if not issues:
            return
        errors = sum(1 for i in issues if i.is_error)
        warnings = len(issues) - errors
        if title is None:
            parts = []
            if errors:
                parts.append(f"{errors} error{'s' if errors != 1 else ''}")
            if warnings:
                parts.append(f"{warnings} warning{'s' if warnings != 1 else ''}")
            title = ", ".join(parts)
        with ui.expansion(title, icon="error" if errors else "warning", value=bool(errors)).classes(
            "w-full " + ("text-negative" if errors else "text-orange-9")
        ):
            for i in issues:
                with ui.row().classes("items-start no-wrap gap-2 text-body2 text-black"):
                    ui.icon("error" if i.is_error else "warning", color="negative" if i.is_error else "orange")
                    ui.label(str(i))

    # ----- Config tab -----

    @ui.refreshable_method
    def config_view(self) -> None:
        self.loaded_line(TEMPLATE)
        self.issue_list(self.s.issues_for(TEMPLATE))
        t = self.s.template
        if t is None:
            ui.label("Upload a rota template to see its teams, roles and constraints. "
                     "(Creating and editing templates in the app is coming later.)").classes("text-grey-7")
            return

        with ui.card().classes("w-full"):
            ui.label("Teams and roles").classes("text-h6")
            ui.label("The number beside each role is how many people it needs (a range means extra "
                     "people are optional).").classes("text-caption text-grey-7")
            for team in t.team_names():
                with ui.row().classes("items-center gap-2"):
                    ui.label(team).classes("font-bold w-40")
                    for r in t.roles:
                        if r.key[0] == norm(team):
                            ui.chip(f"{r.role}  {role_count(r.min_people, r.max_people)}").props("outline")

        with ui.card().classes("w-full"):
            ui.label("Special week types").classes("text-h6")
            if not t.week_types:
                ui.label("None defined.").classes("text-grey-7")
            for name, offs in t.week_types.values():
                switched = ", ".join(f"{o.team} / {o.role}" if o.role else o.team for o in offs) or "nothing"
                with ui.row().classes("gap-2"):
                    ui.label(name).classes("font-bold w-40")
                    ui.label(f"Switched off: {switched}")

        with ui.card().classes("w-full"):
            ui.label("Constraints").classes("text-h6")
            ui.label("Always applied: people only serve when available, only in roles they're on the teams "
                     "list for, in at most one role a week, and never in a role switched off that week."
                     ).classes("text-caption text-grey-7")
            for heading, strength in (("Hard (never broken by the solver)", "HARD"),
                                      ("Soft (avoided where possible; higher weight matters more)", "SOFT")):
                items = [c for c in t.constraints if c.strength.value == strength]
                ui.label(heading).classes("text-subtitle1 q-mt-sm")
                if not items:
                    ui.label("None.").classes("text-grey-7")
                for c in items:
                    with ui.row().classes("items-center gap-2"):
                        ui.icon("check_circle" if c.enabled else "block",
                                color="positive" if c.enabled else "grey")
                        text = describe_constraint(c) + ("" if c.enabled else " (disabled)")
                        ui.label(text).classes("" if c.enabled else "text-grey-6")

    # ----- Teams tab -----

    @ui.refreshable_method
    def teams_view(self) -> None:
        self.loaded_line(TEAMS)
        self.issue_list(self.s.issues_for(TEAMS))
        teams = self.s.teams
        if teams is None:
            ui.label("Upload a teams list to see who serves and which roles they can do. "
                     "(Creating and editing it in the app is coming later.)").classes("text-grey-7")
            return
        people = people_roles(teams)
        rows = [
            {"id": i, "name": name, "roles": "; ".join(f"{team} ({', '.join(roles)})" for team, roles in groups)}
            for i, (name, groups) in enumerate(people)
        ]
        columns = [
            {"name": "name", "label": "Name", "field": "name", "align": "left", "sortable": True},
            {"name": "roles", "label": "Teams and roles", "field": "roles", "align": "left"},
        ]
        table = ui.table(rows=rows, columns=columns, title=f"{len(people)} people").props("dense flat bordered")
        table.classes("w-full").mark("people-table")
        with table.add_slot("top-right"):
            ui.input(placeholder="Search").props("dense clearable").bind_value(table, "filter")

    # ----- Rota tab -----

    @ui.refreshable_method
    def rota_inputs(self) -> None:
        s = self.s
        with ui.card().classes("w-full"):
            ui.label("1. Unavailability").classes("text-h6")
            with ui.row().classes("items-center gap-4"):
                with ui.button("Create unavailability form", icon="assignment").props("outline"):
                    ui.tooltip("Coming in a later version")
                self.uploader(UNAVAILABILITY)
            self.loaded_line(UNAVAILABILITY)
            u = s.unavailability
            if u is not None and u.dates:
                dates = sorted(u.dates, key=lambda rd: rd.date)
                ui.label(f"{len(dates)} rota dates, {long_date(dates[0].date)} to {long_date(dates[-1].date)}; "
                         f"{len(u.responses)} responses.")
                special = [f"{short_date(rd.date)} ({rd.week_type})" for rd in dates if rd.week_type]
                if special:
                    ui.label("Special weeks: " + ", ".join(special))
            self.issue_list(s.issues_for(UNAVAILABILITY))

        missing = [FILE_LABELS[k] + f" ({tab} tab)" for k, tab in
                   ((TEMPLATE, "Config"), (TEAMS, "Teams"), (UNAVAILABILITY, "above")) if getattr(s, k) is None]
        if missing:
            ui.label("To make a rota, first load the " + ", ".join(missing) + ".").classes("text-grey-7 q-mt-md")
            return
        if s.problem is None:
            with ui.card().classes("w-full"):
                ui.label("The input files don't fit together").classes("text-h6 text-negative")
                ui.label("Fix these problems in the files and upload them again.")
                self.issue_list(s.problem_errors)
            return

        with ui.card().classes("w-full"):
            ui.label("2. Rota").classes("text-h6")
            ui.label("Start from an empty rota, or upload one with some names already in it: the solver "
                     "keeps those names and fills only the empty cells.").classes("text-caption text-grey-7")
            with ui.row().classes("items-center gap-4"):
                ui.button("Generate empty rota", icon="grid_on",
                          on_click=self.on_empty).props("outline").mark("empty-rota")
                self.uploader(ROTA)
            if s.message:
                ui.label(s.message).classes("text-orange-9")
            self.issue_list(s.issues_for(ROTA))

    def on_empty(self) -> None:
        self.s.new_empty_rota()
        self.rota_view.refresh()
        self.rota_inputs.refresh()

    async def on_generate(self) -> None:
        if self.busy:
            return
        self.busy, self.started = True, time.monotonic()
        self.rota_view.refresh()
        try:
            await run.io_bound(self.s.generate)
        except DataError as err:
            with self.root:
                ui.notify(str(err), type="negative")
        else:
            with self.root:
                ui.notify("Rota generated", type="positive")
        finally:
            self.busy = False
        self.rota_view.refresh()

    def on_save(self) -> None:
        ui.download.content(self.s.rota_csv(), "rota.csv", "text/csv")

    @ui.refreshable_method
    def rota_view(self) -> None:
        s = self.s
        if s.problem is None:
            return
        with ui.card().classes("w-full"):
            ui.label("3. Generate").classes("text-h6")
            with ui.row().classes("items-center gap-4"):
                ui.number("Time limit (seconds)", min=1, max=3600, step=10, format="%.0f").bind_value(
                    s, "time_limit").classes("w-40").props("dense")
                gen = ui.button("Generate", icon="auto_fix_high", on_click=self.on_generate).mark("generate")
                save = ui.button("Save rota as CSV", icon="download", on_click=self.on_save).props(
                    "outline").mark("save")
                if self.busy:
                    gen.disable()
                    save.disable()
                elif s.rota is None:
                    save.disable()
            if self.busy:
                with ui.row().classes("items-center gap-2"):
                    ui.spinner(size="md")
                    progress = ui.label()

                    def tick() -> None:
                        progress.set_text(f"Solving... {time.monotonic() - self.started:.0f} s "
                                          f"(up to {s.time_limit:.0f} s)")
                    tick()
                    ui.timer(1.0, tick)
                return
            if s.rota is None:
                ui.label("Press Generate to make a rota, or start from an empty or uploaded rota above."
                         ).classes("text-grey-7")
                return
            summary = s.summary()
            self.rota_table(summary)
            self.legend()
        if summary is not None:
            self.summary_view(summary)

    def rota_table(self, summary: Summary) -> None:
        s, rota, problem = self.s, self.s.rota, self.s.problem
        states = s.cell_states(summary)
        bad = s.problem_cells(summary)
        columns = [
            {"name": "team", "label": "Team", "field": "team", "align": "left"},
            {"name": "role", "label": "Role", "field": "role", "align": "left"},
        ]
        for j, d in enumerate(rota.dates):
            wt = problem.week_type_of.get(d)
            label = short_date(d) + (f" ({wt})" if wt else "")
            columns.append({"name": f"d{j}", "label": label, "field": f"d{j}", "align": "left"})
        rows = []
        prev_team = prev_role = None
        for i, r in enumerate(rota.rows):
            role_def = problem.role_by_key.get(r.role_key)
            many = role_def is not None and role_def.max_people > 1
            row = {
                "id": i,
                "team": r.team if r.team != prev_team else "",
                "role": (r.role if r.role_key != prev_role else "") + (f" {r.slot}" if many else ""),
            }
            prev_team, prev_role = r.team, r.role_key
            for j, d in enumerate(rota.dates):
                state = states.get((i, d), "")
                value = rota.get(i, d).strip()
                if state == CELL_UNFILLED:
                    value = "unfilled"
                elif state == CELL_OFF:
                    value = "-"
                elif state == CELL_OPTIONAL:
                    value = ""
                classes = f"cell-{state}" + (" cell-problem" if (i, d) in bad else "")
                row[f"d{j}"] = value
                row[f"c_d{j}"] = classes
            rows.append(row)
        table = ui.table(rows=rows, columns=columns).props("dense flat bordered separator=cell")
        table.classes("w-full rota-table").mark("rota-table")
        table.add_slot("body-cell", r"""
            <q-td :props="props" :class="props.row['c_' + props.col.name]">{{ props.value }}</q-td>
        """)

    @staticmethod
    def legend() -> None:
        with ui.row().classes("items-center gap-4 text-caption"):
            for cls, text in (("cell-unfilled", "Required slot not filled"),
                              ("cell-optional", "Optional slot, empty"),
                              ("cell-off", "Not needed that week"),
                              ("cell-prefilled", "Kept from the starting rota (bold)"),
                              ("cell-problem", "Breaks a hard constraint")):
                with ui.row().classes("items-center gap-0"):
                    ui.html(f'<span class="legend-swatch {cls}"></span>')
                    ui.label(text)

    def summary_view(self, sm: Summary) -> None:
        s = self.s
        with ui.card().classes("w-full"):
            ui.label("Summary").classes("text-h6")
            c = sm.counts
            ui.label(f"Required slots filled: {c.required_filled} of {c.required_total}.  "
                     f"Optional slots filled: {c.optional_filled} of {c.optional_total}.").mark("fill-counts")

            missing = sum(u.missing for u in sm.unfilled)
            with ui.expansion(f"Unfilled required slots: {missing or 'none'}", icon="report",
                              value=bool(missing)).classes("w-full"):
                for u in sm.unfilled:
                    ui.label(f"{long_date(u.date)}: {u.team} / {u.role}, {u.missing} of {u.required} missing")

            if sm.hard:
                title = f"Hard constraints broken: {len(sm.hard)}"
                with ui.expansion(title, icon="error", value=True).classes("w-full text-negative"):
                    if s.solved:
                        ui.label("The solver never breaks a hard constraint, so these come from names in the "
                                 "starting rota. They were kept as given.").classes("text-caption text-black")
                    for v in sm.hard:
                        ui.label(f"{v.constraint.description}: {v.message}").classes("text-black")
            else:
                with ui.row().classes("items-center gap-2"):
                    ui.icon("check_circle", color="positive")
                    ui.label("No hard constraints broken.")

            with ui.expansion(f"Soft constraint penalties: {sm.soft_total if sm.soft else 'none'}",
                              icon="balance").classes("w-full"):
                groups: dict[int, list] = {}
                for v in sm.soft:
                    groups.setdefault(id(v.constraint), []).append(v)
                for vs in groups.values():
                    ui.label(f"{vs[0].constraint.description}: penalty {sum(v.penalty for v in vs)}"
                             ).classes("font-medium")
                    for v in vs:
                        ui.label(v.message).classes("q-ml-md text-body2")

            if sm.warnings:
                self.issue_list(sm.warnings, title=f"Warnings: {len(sm.warnings)}")

            if s.phases:
                with ui.expansion("How the solver went", icon="insights").classes("w-full"):
                    for ph in s.phases:
                        value = "-" if ph.value is None else ph.value
                        ui.label(f"{ph.name}: {value} ({ph.status}, {ph.seconds:.1f} s)").classes("text-body2")


def free_port(start: int = 8080, tries: int = 20) -> int:
    """The first port from ``start`` that nothing on localhost is listening on."""
    for port in range(start, start + tries):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            try:
                sock.bind(("127.0.0.1", port))
            except OSError:
                continue
            return port
    return start


def start(session: Session | None = None, port: int | None = None, show: bool = True) -> None:
    """Start the local server and open the browser. Blocks until stopped (Ctrl+C)."""
    session = session or Session()
    port = port or free_port()
    print(f"Church Rota is running at http://127.0.0.1:{port}  (press Ctrl+C to stop)")
    ui.run(
        lambda: RotaApp(session).build(),
        host="127.0.0.1",
        port=port,
        title="Church Rota",
        favicon="📅",
        show=show,
        reload=False,
        show_welcome_message=False,
    )
