"""The NiceGUI front end: ``rota gui``.

One page with three tabs, following the steps in ``docs/plan.md``:

* **Config**: load or create the rota template, edit its teams, roles, week
  types and constraints, and save it.
* **Teams**: load or create the teams list, edit who can do what, and save it.
* **Rota**: create the Google Form for unavailability and fetch its answers,
  or load the unavailability data from a file, start from an empty or uploaded
  rota, run the solver, see the rota with unfilled cells flagged, edit and
  pin cells (with warnings of what an edit breaks), and save it.

All the work is done by the ``Session`` in ``state.py``. This module only
displays it. The app is for one person on their own computer, so there is a
single ``Session`` for the server, and it listens on localhost only.
"""

from __future__ import annotations

import inspect
import socket
import sys
import time
from datetime import date, timedelta
from pathlib import Path

from nicegui import app, background_tasks, events, run, ui

from ..gdrive import DriveChanged
from ..gform import GoogleError, GoogleForms
from ..gsheets import tab_names
from ..issues import DataError, Issue
from ..models import Rule, Strength, norm
from . import editing
from .editing import EditError
from .state import (
    CELL_OFF,
    CELL_OPTIONAL,
    CELL_UNFILLED,
    ROTA,
    RULE_LABELS,
    TEAMS,
    TEMPLATE,
    UNAVAILABILITY,
    Session,
    Summary,
    people_roles,
)

CSS = """
.rota-table td { white-space: nowrap; }
.cell-unfilled { background: #fde8e7; color: #b42318; font-style: italic; }
.cell-optional { background: #f7f7f8; }
.cell-off { background: #f0f0f0; color: #a0a0a0; text-align: center; }
.cell-prefilled { font-weight: 600; }
.cell-problem { box-shadow: inset 0 0 0 2px #d92d20; }
.rota-table td.cell-edit { cursor: pointer; }
.rota-table td.cell-edit:hover { outline: 2px solid #84adff; outline-offset: -2px; }
.role-box { border: 1px solid #d0d5dd; border-radius: 6px; padding: 0 2px 0 8px; }
.legend-swatch { display: inline-block; width: 1.1em; height: 1.1em; border: 1px solid #ddd;
                 vertical-align: middle; margin-right: .3em; }
"""

FILE_LABELS = {
    TEMPLATE: "rota template",
    TEAMS: "teams list",
    UNAVAILABILITY: "unavailability data",
    ROTA: "rota",
}


# In the app's own window (the installed app), files are opened and saved with the
# system's Open and Save dialogs, so the app knows where each file lives: Save then
# overwrites it, and Save as starts in its folder. In a browser the page can't get a
# file's location, so files are uploaded and Save as downloads (Save still overwrites
# files given on the command line). Set by start().
SAVE_WITH_DIALOG = False
FILE_DIALOG_OPEN = 10  # pywebview's FileDialog.OPEN (OPEN_DIALOG in older versions)
FILE_DIALOG_SAVE = 30  # pywebview's FileDialog.SAVE (SAVE_DIALOG in older versions)
CSV_FILE_TYPES = ("CSV files (*.csv)", "All files (*.*)")


def save_dialog_wanted(native: bool, platform: str | None = None) -> bool:
    """Whether to use the system's file dialogs (in the app's own window) instead of upload and download."""
    return native


def _first(chosen) -> str | None:
    if isinstance(chosen, (list, tuple)):
        chosen = chosen[0] if chosen else None
    return chosen or None


async def save_file(content: bytes, filename: str, directory: Path | None = None) -> Path | bool:
    """Save ``content`` as ``filename``: a browser download, or a native save dialog.

    Returns True for a download (the browser or window takes it from there), the
    path chosen in the save dialog, or False if the dialog was cancelled. Raises
    ``OSError`` if the chosen file can't be written. ``directory`` is where the
    dialog starts.
    """
    window = app.native.main_window if SAVE_WITH_DIALOG else None
    if window is None:
        ui.download.content(content, filename, "text/csv")
        return True
    options: dict = {"save_filename": filename}
    if directory is not None:
        options["directory"] = str(directory)
    chosen = _first(await window.create_file_dialog(FILE_DIALOG_SAVE, **options))
    if not chosen:
        return False
    path = Path(chosen)
    path.write_bytes(content)
    return path


async def open_file(directory: Path | None = None) -> Path | None:
    """Ask for a CSV file with the native Open dialog. None if cancelled (or not in the app's window)."""
    window = app.native.main_window if SAVE_WITH_DIALOG else None
    if window is None:
        return None
    options: dict = {"file_types": CSV_FILE_TYPES}
    if directory is not None:
        options["directory"] = str(directory)
    chosen = _first(await window.create_file_dialog(FILE_DIALOG_OPEN, **options))
    return Path(chosen) if chosen else None


def marker(kind: str, name: str) -> str:
    """A test marker naming a team, role or person. Markers can't hold spaces, so they become _."""
    return f"{kind}:{'_'.join(name.split())}"


def short_date(d: date) -> str:
    return f"{d.day} {d.strftime('%b')}"


def long_date(d: date) -> str:
    return f"{d.day} {d.strftime('%b %Y')}"


class RotaApp:
    """The page for one browser tab, displaying the shared ``Session``."""

    def __init__(self, session: Session, google: GoogleForms | None = None):
        self.s = session
        self.g = google if google is not None else GoogleForms()
        self.google_busy = ""  # what the Google part is doing ("" when idle)
        self.busy = False
        self.exporting = ""  # what the Google Sheets export is doing ("" when idle)
        self.started = 0.0
        self.count_open: set[int] = set()  # roles needing 1 whose number field is shown (after pressing +)
        self.people_filter = ""

    # ----- page -----

    def build(self) -> None:
        ui.add_css(CSS)
        with ui.header().classes("items-center"):
            ui.icon("event_note", size="md")
            ui.label("Church Rota").classes("text-h6")
            ui.space()
            self.header_account()
        with ui.tabs().classes("w-full") as tabs:
            ui.tab("config", label="Config", icon="tune")
            ui.tab("teams", label="Teams", icon="groups")
            ui.tab("rota", label="Rota", icon="calendar_month")
        # A container that is never rebuilt: handlers whose own element gets
        # refreshed away (e.g. the Generate button) notify from inside it.
        self.root = ui.tab_panels(tabs, value="config").classes("w-full")
        with self.root:
            with ui.tab_panel("config").classes("q-gutter-y-md"):
                self.config_status()
                self.roles_editor()
                self.combine_editor()
                self.week_types_editor()
                self.constraints_editor()
            with ui.tab_panel("teams").classes("q-gutter-y-sm"):
                self.teams_status()
                self.people_tools()
                self.people_list()
            with ui.tab_panel("rota"):
                self.rota_inputs()
                self.rota_view()
        # One dialog, refilled each time it's needed (confirmations and choices).
        self.dialog = ui.dialog()

    @ui.refreshable_method
    def header_account(self) -> None:
        """Google sign-in, needed for the form, Google Drive files and exporting, on every tab."""
        if self.g.signed_in:
            ui.label(self.g.account or "Signed in to Google").classes("text-body2").mark("header-account")
        else:
            b = ui.button("Sign in with Google", icon="login", on_click=self.on_sign_in).props(
                "flat color=white").mark("header-sign-in")
            if self.google_busy:
                b.disable()

    def refresh_all(self) -> None:
        self.count_open.clear()
        for section in (self.config_status, self.roles_editor, self.week_types_editor, self.constraints_editor, self.combine_editor,
                        self.teams_status, self.people_tools, self.people_list):
            section.refresh()
        self.rota_inputs.refresh()
        self.rota_view.refresh()

    # ----- shared pieces -----

    def _load(self, kind: str, name: str, **source) -> None:
        """Load a file (``data`` + ``name`` uploaded, or ``path``), saying how it went."""
        with self.root:
            try:
                if kind == ROTA:
                    self.s.load_rota(name=name, **source)
                else:
                    self.s.load(kind, name=name, **source)
            except DataError as err:
                n = len(err.issues)
                ui.notify(f"{name} wasn't loaded: {n} problem{'s' if n != 1 else ''} (listed on the page)",
                          type="negative")
            else:
                ui.notify(f"Loaded {name}", type="positive")
                if self.s.message:
                    ui.notify(self.s.message, type="warning")
            self.refresh_all()

    def start_folder(self, kind: str) -> Path | None:
        """Where an Open or Save as dialog starts: this file's folder, else that of any file opened."""
        path = self.s.paths.get(kind) or next(iter(self.s.paths.values()), None)
        return path.parent if path else None

    def uploader(self, kind: str) -> None:
        if SAVE_WITH_DIALOG:  # the app's own window: a real Open dialog, so Save knows where the file is
            async def choose() -> None:
                path = await open_file(self.start_folder(kind))
                if path is not None:
                    self._load(kind, path.name, path=path)
            ui.button(f"Open {FILE_LABELS[kind]}…", icon="folder_open", on_click=choose).props(
                "outline").mark(f"open-{kind}")
            self.drive_open_button(kind)
            return

        async def handle(e: events.UploadEventArguments) -> None:
            data = await e.file.read()
            e.sender.reset()
            self._load(kind, e.file.name, data=data)

        # A hidden uploader, opened by an ordinary button so it looks like the others.
        uploader = ui.upload(auto_upload=True, on_upload=handle).props('accept=".csv,text/csv"').classes(
            "hidden").mark(f"uploader-{kind}")
        ui.button(f"Upload {FILE_LABELS[kind]}…", icon="upload_file",
                  on_click=lambda: uploader.run_method("pickFiles")).props("outline").mark(f"upload-{kind}")
        self.drive_open_button(kind)

    def drive_open_button(self, kind: str) -> None:
        ui.button("From Google Drive…", icon="add_to_drive", on_click=lambda: self.open_from_drive(kind)).props(
            "outline").tooltip(f"Choose the {FILE_LABELS[kind]} in Google Drive (opens in your browser)").mark(
            f"drive-open-{kind}")

    def signed_in_or_say(self) -> bool:
        if not self.g.signed_in:
            self.notify("Sign in with Google first (top right).", "warning")
        return self.g.signed_in

    async def open_from_drive(self, kind: str) -> None:
        if self.google_busy or not self.signed_in_or_say():
            return
        self.google_busy = "Choosing a file in Google Drive..."
        self.notify("Choose the file in the browser tab that has just opened.")
        try:
            content, file = await run.io_bound(self.g.open_from_drive)
        except Exception as err:  # noqa: BLE001 - show any failure
            self.notify(str(err), "negative")
            return
        finally:
            self.google_busy = ""
        self._load(kind, file.name, data=content, drive=file)

    def loaded_line(self, kind: str) -> None:
        obj = getattr(self.s, kind, None)
        if obj is None:
            ui.label(f"No {FILE_LABELS[kind]} loaded yet.").classes("text-grey-7")
        else:
            with ui.row().classes("items-center gap-1"):
                file = self.s.drive.get(kind)
                if file is not None:
                    ui.icon("add_to_drive", color="primary")
                    ui.label("Google Drive:").classes("font-medium")
                    ui.link(file.name, file.url, new_tab=True).classes("font-medium").mark(f"drive-link-{kind}")
                else:
                    ui.icon("description", color="primary")
                    ui.label(f"Loaded: {Path(obj.source or '').name}").tooltip(obj.source or "").classes("font-medium")
                if kind in self.s.edited:
                    ui.label("(changed, not saved yet)").classes("text-orange-9").mark(f"unsaved-{kind}")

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

    # ----- editing helpers -----

    def commit_on_blur(self, element, current, apply) -> None:
        """Call ``apply(value)`` when the user leaves ``element`` (or presses Enter) after changing it.

        Applying an edit on every keystroke would rebuild the page under the
        user's fingers, so text and number fields commit when left instead.
        If ``apply`` raises ``EditError``, the field goes back to its value
        and the message is shown.
        """
        state = {"current": current}

        def handler(_=None) -> None:
            value = element.value
            if isinstance(value, str):
                value = value.strip()
            if value == state["current"] or (isinstance(value, str) and value == str(state["current"]).strip()):
                return
            try:
                apply(value)
            except EditError as err:
                element.value = state["current"]
                self.notify(str(err), "warning")
                return
            state["current"] = value

        element.on("blur", handler)
        element.on("keydown.enter", handler)

    def notify(self, message: str, kind: str = "info") -> None:
        with self.root:
            ui.notify(message, type=kind, timeout=max(5000, 80 * len(message)))  # time to read long ones

    def edit(self, change, *sections) -> bool:
        """Run ``change()`` (which updates the session), then refresh what depends on it.

        The status lines, issue lists and the Rota tab are always refreshed,
        plus the editor ``sections`` named. Returns False if the edit was refused.
        """
        try:
            change()
        except EditError as err:
            self.notify(str(err), "warning")
            return False
        with self.root:
            for section in (self.config_status, self.teams_status, self.rota_inputs, self.rota_view, *sections):
                section.refresh()
        if self.s.message:
            self.notify(self.s.message, "warning")
        return True

    def edit_template(self, template, teams=None, *sections) -> None:
        self.edit(lambda: self.s.update_template(template, teams), *sections)

    def confirm(self, message: str, action, button: str = "Continue") -> None:
        """Ask before doing something that throws work away."""
        self.dialog.clear()
        with self.dialog, ui.card():
            ui.label(message)
            with ui.row().classes("w-full justify-end"):
                ui.button("Cancel", on_click=self.dialog.close).props("flat")

                def ok() -> None:
                    self.dialog.close()
                    result = action()
                    if inspect.isawaitable(result):  # an async action keeps running after the click
                        background_tasks.create(result)
                ui.button(button, on_click=ok).props("color=negative").mark("confirm")
        self.dialog.open()

    def pick(self, title: str, options: dict[str, str], action, button: str = "Add") -> None:
        """Ask the user to choose one of ``options`` (value -> label), then call ``action(value)``."""
        self.dialog.clear()
        with self.dialog, ui.card().classes("w-96"):
            ui.label(title).classes("text-h6")
            select = ui.select(options, with_input=True).classes("w-full").mark("pick-select")
            with ui.row().classes("w-full justify-end"):
                ui.button("Cancel", on_click=self.dialog.close).props("flat")

                def ok() -> None:
                    if select.value is None:
                        return
                    self.dialog.close()
                    action(select.value)
                ui.button(button, on_click=ok).mark("pick-ok")
        self.dialog.open()

    def file_buttons(self, kind: str, new_label: str) -> None:
        """Upload, New and Save for the template or teams list."""
        s = self.s
        with ui.row().classes("items-center gap-4"):
            self.uploader(kind)

            def new() -> None:
                self.edit(s.new_template if kind == TEMPLATE else s.new_teams, *self.editors(kind))

            def ask_new() -> None:
                if getattr(s, kind) is None:
                    new()
                else:
                    self.confirm(f"Start a new, empty {FILE_LABELS[kind]}? The one loaded now will be "
                                 "replaced" + (", and its changes haven't been saved." if kind in s.edited else "."),
                                 new, "Start new")
            ui.button(new_label, icon="add", on_click=ask_new).props("outline").mark(f"new-{kind}")

            for button in self.save_buttons(kind, self.config_status if kind == TEMPLATE else self.teams_status):
                if getattr(s, kind) is None:
                    button.disable()

    def editors(self, kind: str) -> tuple:
        if kind == TEMPLATE:
            return (self.roles_editor, self.week_types_editor, self.constraints_editor, self.combine_editor,
                    self.people_tools, self.people_list)
        return (self.people_tools, self.people_list)

    # ----- Config tab -----

    @ui.refreshable_method
    def config_status(self) -> None:
        self.file_buttons(TEMPLATE, "New template")
        self.loaded_line(TEMPLATE)
        self.issue_list(self.s.issues_for(TEMPLATE))
        if self.s.template is None:
            ui.label("Upload a rota template, or press New template to make one.").classes("text-grey-7")

    @ui.refreshable_method
    def roles_editor(self) -> None:
        t = self.s.template
        if t is None:
            return
        with ui.card().classes("w-full"):
            ui.label("Teams and roles").classes("text-h6")
            ui.label("Click a name to change it. A role needs one person unless you press + to give a number; "
                     "press + again for a range (the people above the first number are optional)."
                     ).classes("text-caption text-grey-7")
            for k, team in enumerate(t.team_names()):
                self.team_row(k, team)
            if not t.roles:
                ui.label("No teams yet.").classes("text-grey-7")
            ui.button("Add team", icon="add", on_click=lambda: self.edit_template(
                editing.add_team(self.s.template), None, *self.editors(TEMPLATE))).props("flat").mark("add-team")

    def team_row(self, k: int, team: str) -> None:
        """Team ``k`` (in ``team_names`` order) with its roles.

        The handlers look the team up by position when they run, as renaming
        it doesn't redraw this row. Markers use positions for the same reason.
        """
        s = self.s

        def current() -> str:
            return s.template.team_names()[k]

        with ui.row().classes("items-center gap-2 w-full"):
            name = ui.input(value=team).props("dense outlined").classes("w-40 font-bold").mark(f"team:{k}")
            self.commit_on_blur(name, team, lambda new: self.edit_template(
                *editing.rename_team(s.template, s.teams, current(), new),
                self.week_types_editor, self.constraints_editor, self.combine_editor, self.people_tools, self.people_list))
            for i, r in enumerate(s.template.roles):
                if r.key[0] == norm(team):
                    self.role_box(i, r)
            ui.button(icon="add", on_click=lambda: self.edit_template(
                editing.add_role(s.template, current()), None, *self.editors(TEMPLATE))
            ).props("flat dense round").tooltip("Add a role").mark(f"add-role:{k}")

            def remove() -> None:
                self.count_open.clear()
                self.edit_template(*editing.remove_team(s.template, s.teams, current()), *self.editors(TEMPLATE))

            def ask() -> None:
                team = current()
                people = sum(1 for e in (s.teams.entries if s.teams else []) if norm(e.team) == norm(team))
                self.confirm(f"Remove the team {team}? Its constraints and week type entries go too"
                             + (f", and {people} teams list row{'s' if people != 1 else ''}." if people else "."),
                             remove, "Remove")
            ui.button(icon="delete", on_click=ask).props("flat dense round color=grey-7").tooltip(
                "Remove this team").mark(f"remove-team:{k}")

    def role_box(self, i: int, r) -> None:
        """Role ``i`` of the template: its name, how many people it needs, and a remove button."""
        s = self.s
        with ui.row().classes("items-center gap-0 no-wrap role-box"):
            name = ui.input(value=r.role).props("dense borderless").classes("w-28").mark(f"role:{i}")
            self.commit_on_blur(name, r.role, lambda new: self.edit_template(
                *editing.rename_role(s.template, s.teams, i, new),
                self.week_types_editor, self.constraints_editor, self.combine_editor, self.people_tools, self.people_list))

            def count(lo, hi) -> None:
                self.edit_template(editing.set_role_count(s.template, i, lo, hi), None, self.roles_editor)

            def lo() -> int:
                return s.template.roles[i].min_people

            def hi() -> int:
                return s.template.roles[i].max_people

            def number(value, apply, mark):
                field = ui.number(value=value, min=0, step=1, format="%.0f").props(
                    'dense borderless input-class="text-center"').classes("w-10").mark(mark)
                self.commit_on_blur(field, value, apply)

            if r.min_people == r.max_people and (r.min_people != 1 or i in self.count_open):
                number(r.min_people, lambda v: count(v, v), f"count:{i}")
                ui.button(icon="add", on_click=lambda: count(lo(), lo() + 1)).props(
                    "flat dense round size=sm").tooltip("Make it a range").mark(f"range:{i}")
            elif r.min_people != r.max_people:
                number(r.min_people, lambda v: count(v, max(v or 0, hi())), f"count:{i}")
                ui.label("-")
                number(r.max_people, lambda v: count(lo(), v), f"max:{i}")
                ui.button(icon="remove", on_click=lambda: count(lo(), max(lo(), 1))).props(
                    "flat dense round size=sm").tooltip("No range").mark(f"no-range:{i}")
            else:
                def open_count() -> None:
                    self.count_open.add(i)
                    self.roles_editor.refresh()
                ui.button(icon="add", on_click=open_count).props("flat dense round size=sm").tooltip(
                    "Set how many people").mark(f"plus:{i}")

            def remove() -> None:
                self.count_open.clear()
                self.edit_template(*editing.remove_role(s.template, s.teams, i), *self.editors(TEMPLATE))

            def ask() -> None:
                now = s.template.roles[i]
                people = sum(1 for e in (s.teams.entries if s.teams else []) if (norm(e.team), norm(e.role)) == now.key)
                if people:
                    self.confirm(f"Remove the role {now.label}? {people} teams list row{'s' if people != 1 else ''} "
                                 "for it go too, with its constraints and week type entries.", remove, "Remove")
                else:
                    remove()
            ui.button(icon="close", on_click=ask).props("flat dense round size=sm color=grey-7").tooltip(
                "Remove this role").mark(f"remove-role:{i}")

    @ui.refreshable_method
    def combine_editor(self) -> None:
        """The template's COMBINE pairs: roles one person can do in the same week."""
        s, t = self.s, self.s.template
        if t is None:
            return
        with ui.card().classes("w-full"):
            ui.label("Roles one person can do in the same week").classes("text-h6")
            ui.label("Normally a person has one role a week. Each pair here may be done by the same person "
                     "on the same date (e.g. Band Lead with Male Vocalist). Someone can do three roles only "
                     "if all three pairs are listed.").classes("text-caption text-grey-7")
            with ui.row().classes("items-center gap-1"):
                if not t.combine:
                    ui.label("None: everyone does one role a week.").classes("text-grey-7")
                for i, c in enumerate(t.combine):
                    ui.chip(f"{c.team}: {c.role} + {c.with_role}", removable=True, color="grey-3",
                            on_value_change=lambda e, i=i: self.edit_template(
                                editing.remove_combine(s.template, i), None, self.combine_editor)).mark(f"combine:{i}")

            def first(value: str) -> None:
                r = s.template.roles[int(value)]
                others = {str(n): o.role for n, o in enumerate(s.template.roles)
                          if o.key[0] == r.key[0] and o.key != r.key
                          and not any(c.keys == frozenset((r.key, o.key)) for c in s.template.combine)}
                if not others:
                    self.notify(f"{r.role} can already be combined with every other {r.team} role.", "warning")
                    return
                self.pick(f"{r.label} can be done in the same week as", others, lambda v: self.edit_template(
                    editing.add_combine(s.template, r.team, r.role, s.template.roles[int(v)].role), None,
                    self.combine_editor))

            ui.button("Add pair", icon="add", on_click=lambda: self.pick(
                "Role", {str(n): r.label for n, r in enumerate(s.template.roles)}, first, "Next")).props(
                "flat").mark("add-combine")

    @ui.refreshable_method
    def week_types_editor(self) -> None:
        s, t = self.s, self.s.template
        if t is None:
            return
        with ui.card().classes("w-full"):
            ui.label("Special week types").classes("text-h6")
            ui.label("On a special week the teams and roles listed aren't needed. Which dates are special weeks "
                     "is set in the unavailability data.").classes("text-caption text-grey-7")
            if not t.week_types:
                ui.label("None defined.").classes("text-grey-7")
            for w, (key, (name, offs)) in enumerate(t.week_types.items()):
                with ui.row().classes("items-center gap-2"):
                    field = ui.input(value=name).props("dense outlined").classes("w-40 font-bold").mark(f"week-type:{w}")
                    self.commit_on_blur(field, name, lambda new, key=key: self.edit_template(
                        editing.rename_week_type(s.template, key, new), None, self.week_types_editor))
                    ui.label("Not needed:")
                    if not offs:
                        ui.label("nothing yet").classes("text-grey-7")
                    for j, off in enumerate(offs):
                        text = f"{off.team} / {off.role}" if off.role else off.team
                        ui.chip(text, removable=True, color="grey-3", on_value_change=lambda e, key=key, j=j:
                                self.edit_template(editing.remove_week_type_off(s.template, key, j), None,
                                                   self.week_types_editor)).mark(f"off:{w}:{j}")
                    options = {f"t{n}": team for n, team in enumerate(t.team_names())}
                    options.update({f"r{n}": r.label for n, r in enumerate(t.roles)})

                    def add_off(value, key=key) -> None:
                        if value.startswith("t"):
                            team, role = t.team_names()[int(value[1:])], None
                        else:
                            r = t.roles[int(value[1:])]
                            team, role = r.team, r.role
                        self.edit_template(editing.add_week_type_off(s.template, key, team, role), None,
                                           self.week_types_editor)
                    ui.button(icon="add", on_click=lambda name=name, options=options, add_off=add_off: self.pick(
                        f"Not needed on {name}", options, add_off)).props("flat dense round").tooltip(
                        "Add a team or role").mark(f"add-off:{w}")
                    ui.button(icon="delete", on_click=lambda key=key: self.edit_template(
                        editing.remove_week_type(s.template, key), None, self.week_types_editor)).props(
                        "flat dense round color=grey-7").tooltip(f"Remove {name}").mark(
                        f"remove-week-type:{w}")
            ui.button("Add week type", icon="add", on_click=lambda: self.edit_template(
                editing.add_week_type(s.template), None, self.week_types_editor)).props("flat").mark("add-week-type")

    @ui.refreshable_method
    def constraints_editor(self) -> None:
        t = self.s.template
        if t is None:
            return
        with ui.card().classes("w-full"):
            ui.label("Constraints").classes("text-h6")
            ui.label("Always applied: people only serve when available, only in roles they're on the teams "
                     "list for, in at most one role a week (except the pairs above), and never in a role switched off that week. "
                     "Untick a constraint to leave it out without deleting it.").classes("text-caption text-grey-7")
            for heading, strength in (("Hard (never broken by the solver)", Strength.HARD),
                                      ("Soft (avoided where possible; a higher weight matters more)", Strength.SOFT)):
                ui.label(heading).classes("text-subtitle1 q-mt-sm")
                items = [(i, c) for i, c in enumerate(t.constraints) if c.strength is strength]
                if not items:
                    ui.label("None.").classes("text-grey-7")
                for i, c in items:
                    self.constraint_row(i, c)
                with ui.button(f"Add {strength.value.lower()} constraint", icon="add").props("flat").mark(
                        f"add-constraint:{strength.value}"):
                    with ui.menu():
                        for rule in Rule:
                            ui.menu_item(RULE_LABELS[rule], on_click=lambda rule=rule, strength=strength:
                                         self.edit_template(editing.add_constraint(self.s.template, rule, strength),
                                                            None, self.constraints_editor)).mark(
                                f"add-rule:{strength.value}:{rule.value}")

    def constraint_row(self, i: int, c) -> None:
        s, t = self.s, self.s.template

        def update(**changes) -> None:
            self.edit_template(editing.update_constraint(s.template, i, **changes), None, self.constraints_editor)

        with ui.row().classes("items-center gap-2" + ("" if c.enabled else " opacity-50")).mark(f"constraint:{i}"):
            ui.checkbox(value=c.enabled, on_change=lambda e: update(enabled=e.value)).tooltip(
                "Use this constraint").mark(f"enabled:{i}")
            ui.label(RULE_LABELS[c.rule]).classes("font-medium")
            choices = editing.scopes(t, c.rule)
            if c.rule in (Rule.TEAM_FREQUENCY, Rule.ROLE_FREQUENCY, Rule.CONSECUTIVE):
                current = (c.team, c.role)
                if current not in choices:
                    choices = [current, *choices]
                options = {str(n): editing.scope_label(sc) for n, sc in enumerate(choices)}
                if current not in editing.scopes(t, c.rule):
                    options["0"] += " (not in the template)"
                ui.select(options, value=str(choices.index(current)),
                          on_change=lambda e, choices=choices: update(scope=choices[int(e.value)])).props(
                    "dense outlined").classes("w-48").mark(f"scope:{i}")
            if c.rule in editing.FREQUENCY_RULES:
                if c.rule is Rule.TOTAL_FREQUENCY:
                    ui.label("any role:")
                ui.label("at most once every")
                field = ui.number(value=c.per_weeks, min=1, step=1, format="%.0f").props("dense outlined").classes(
                    "w-16").mark(f"per-weeks:{i}")
                self.commit_on_blur(field, c.per_weeks, lambda v: update(per_weeks=v))
                ui.label("weeks (on average)")
            elif c.rule is Rule.CONSECUTIVE:
                ui.label("not on two rota dates in a row")
            else:
                ui.label("people who asked to serve on the same or opposite weeks as someone")
            ui.toggle({Strength.HARD.value: "Hard", Strength.SOFT.value: "Soft"}, value=c.strength.value,
                      on_change=lambda e: update(strength=Strength(e.value))).props("dense no-caps").mark(
                f"strength:{i}")
            if c.strength is Strength.SOFT:
                ui.label("weight")
                field = ui.number(value=c.weight, min=1, step=1, format="%.0f").props("dense outlined").classes(
                    "w-16").mark(f"weight:{i}")
                self.commit_on_blur(field, c.weight, lambda v: update(weight=v))
            ui.button(icon="delete", on_click=lambda: self.edit_template(
                editing.remove_constraint(s.template, i), None, self.constraints_editor)).props(
                "flat dense round color=grey-7").tooltip("Remove this constraint").mark(f"remove-constraint:{i}")

    # ----- Teams tab -----

    @ui.refreshable_method
    def teams_status(self) -> None:
        self.file_buttons(TEAMS, "New teams list")
        self.loaded_line(TEAMS)
        self.issue_list(self.s.issues_for(TEAMS))
        if self.s.teams is None:
            ui.label("Upload a teams list, or press New teams list to make one.").classes("text-grey-7")

    def role_options(self, held: list[tuple[str, str]] = ()) -> tuple[dict[str, str], dict[str, tuple[str, str]]]:
        """Select options for roles: the template's, plus any in ``held`` that aren't in it."""
        labels: dict[str, str] = {}
        roles: dict[str, tuple[str, str]] = {}
        for team, role in editing.role_choices(self.s.template) + list(held):
            key = f"{norm(team)}\x1f{norm(role)}"
            if key not in roles:
                roles[key] = (team, role)
                labels[key] = f"{team} / {role}"
        known = {(norm(t), norm(r)) for t, r in editing.role_choices(self.s.template)}
        for key, (team, role) in roles.items():
            if (norm(team), norm(role)) not in known:
                labels[key] += " (not in the template)"
        return labels, roles

    @ui.refreshable_method
    def people_tools(self) -> None:
        s = self.s
        if s.teams is None:
            return
        if s.template is None or not s.template.roles:
            ui.label("Load or create a template on the Config tab: the roles people can do come from it."
                     ).classes("text-orange-9")
        labels, roles = self.role_options()
        with ui.row().classes("items-center gap-2"):
            name = ui.input("New person's name").props("dense outlined").classes("w-56").mark("new-person-name")
            role = ui.select(labels, label="First role", with_input=True).props("dense outlined").classes(
                "w-64").mark("new-person-role")

            def add() -> None:
                if role.value is None:
                    self.notify("Choose a role for them too: everyone on the list needs at least one.", "warning")
                    return
                team_name, role_name = roles[role.value]
                added = name.value.strip()
                if self.edit(lambda: s.update(teams=editing.add_person(s.teams, added, team_name, role_name)),
                             self.people_list):
                    name.value = ""
                    self.notify(f"Added {added}", "positive")
            ui.button("Add person", icon="person_add", on_click=add).mark("add-person")
            ui.space()
            ui.input(placeholder="Search", on_change=lambda: self.people_list.refresh()).props(
                "dense clearable outlined").bind_value(self, "people_filter").classes("w-56").mark("people-search")

    @ui.refreshable_method
    def people_list(self) -> None:
        s = self.s
        if s.teams is None:
            return
        people = people_roles(s.teams)
        search = norm(self.people_filter)
        shown = [p for p in people if search in norm(p[0])
                 or any(search in norm(t) or any(search in norm(r) for r in rs) for t, rs in p[1])]
        ui.label(f"{len(people)} people" + (f", {len(shown)} shown" if len(shown) != len(people) else "")
                 ).classes("text-subtitle1")
        for name, _groups in shown:
            held = editing.person_roles(s.teams, name)
            labels, roles = self.role_options(held)
            value = [f"{norm(t)}\x1f{norm(r)}" for t, r in held]
            with ui.row().classes("items-center gap-2 w-full no-wrap").mark(marker("person", name)):
                field = ui.input(value=name).props("dense outlined").classes("w-56").mark(marker("name", name))
                self.commit_on_blur(field, name, lambda new, name=name: self.edit(
                    lambda: s.update(teams=editing.rename_person(s.teams, name, new)), self.people_list))

                def change(e, name=name, roles=roles) -> None:
                    if not self.edit(lambda: s.update(teams=editing.set_person_roles(
                            s.teams, name, [roles[k] for k in e.value]))):
                        self.people_list.refresh()  # put the roles back
                ui.select(labels, value=value, multiple=True, on_change=change).props(
                    "dense outlined use-chips").classes("grow").mark(marker("roles", name))
                ui.button(icon="delete", on_click=lambda name=name: self.edit(
                    lambda: s.update(teams=editing.remove_person(s.teams, name)), self.people_list)).props(
                    "flat dense round color=grey-7").tooltip(f"Remove {name}").mark(marker("remove-person", name))

    # ----- Rota tab -----

    @ui.refreshable_method
    def rota_inputs(self) -> None:
        s = self.s
        with ui.card().classes("w-full"):
            ui.label("1. Unavailability").classes("text-h6")
            with ui.row().classes("items-center gap-4"):
                ui.button("Create unavailability form", icon="assignment", on_click=self.ask_create_form
                          ).props("outline").mark("create-form")
                ui.button("Use a form shared with me…", icon="group", on_click=self.ask_shared_form
                          ).props("outline").tooltip("Get the answers from a form someone else made with Church "
                                                     "Rota and added you to as a collaborator").mark("shared-form")
                self.uploader(UNAVAILABILITY)
            self.google_panel()
            self.loaded_line(UNAVAILABILITY)
            if UNAVAILABILITY in s.edited:
                with ui.row().classes("items-center gap-2"):
                    ui.label("The unavailability data has changed:")
                    self.save_buttons(UNAVAILABILITY, self.rota_inputs, outline=True)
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

    # ----- the Google Form -----

    def google_panel(self) -> None:
        """Google sign-in, the remembered form's links, and "Get unavailability data"."""
        g = self.g
        with ui.column().classes("gap-1 w-full"):
            with ui.row().classes("items-center gap-2"):
                ui.icon("account_circle", color="primary")
                if g.signed_in:
                    ui.label(f"Signed in to Google{' as ' + g.account if g.account else ''}.").mark("google-account")
                    ui.button("Sign out", on_click=self.on_sign_out).props("flat dense").mark("google-sign-out")
                else:
                    ui.label("Not signed in to Google (needed for the form).")
                    b = ui.button("Sign in with Google", icon="login", on_click=self.on_sign_in
                                  ).props("outline dense").mark("google-sign-in")
                    if self.google_busy:
                        b.disable()
            if self.google_busy:
                with ui.row().classes("items-center gap-2"):
                    ui.spinner(size="sm")
                    ui.label(self.google_busy).classes("text-grey-8")
            form = g.form
            if form is not None:
                with ui.card().classes("w-full q-pa-sm").props("flat bordered"):
                    first, last = min(form.dates), max(form.dates)
                    ui.label(f"Form: {form.title}").classes("font-medium").mark("form-title")
                    ui.label(f"{len(form.dates)} dates, {long_date(first)} to {long_date(last)}"
                             + (f"; created {form.created[:10]}" if form.created else "") + "."
                             ).classes("text-caption text-grey-7")
                    with ui.row().classes("items-center gap-4"):
                        ui.link("Link to share (for people to fill in)", form.responder_uri, new_tab=True
                                ).mark("form-share-link")
                        ui.link("See the answers / edit the form", form.responses_uri, new_tab=True
                                ).mark("form-edit-link")
                    b = ui.button("Get unavailability data", icon="cloud_download", on_click=self.on_fetch
                                  ).mark("get-unavailability")
                    if self.google_busy or not g.signed_in:
                        b.disable()
                    ui.label("Loads everyone's latest answers as the unavailability data. You can do this as "
                             "often as you like; special weeks marked on the rota are kept."
                             ).classes("text-caption text-grey-7")

    async def on_sign_in(self) -> None:
        if self.google_busy:
            return
        try:
            self.g.client_file()
        except GoogleError as err:
            self.notify(str(err), "negative")
            return
        self.google_busy = ("Waiting for you to sign in to Google in the browser tab that has just opened. "
                            "If Google shows a tick box for Google Drive access, tick it...")
        self.rota_inputs.refresh()
        self.header_account.refresh()
        try:
            account = await run.io_bound(self.g.sign_in)
        except Exception as err:  # noqa: BLE001 - show any failure
            self.notify(str(err), "negative")
        else:
            self.notify(f"Signed in to Google{' as ' + account if account else ''}", "positive")
        finally:
            self.google_busy = ""
        with self.root:
            self.rota_inputs.refresh()
            self.header_account.refresh()

    def on_sign_out(self) -> None:
        self.g.sign_out()
        self.rota_inputs.refresh()
        self.header_account.refresh()

    def ask_create_form(self) -> None:
        if self.google_busy:
            return
        if not self.g.signed_in:
            self.notify("Sign in with Google first (the button below).", "warning")
            return
        form = self.g.form
        if form is None:
            self.form_dialog()
        else:
            self.confirm(f"Start a new form? The app will forget \"{form.title}\" (it stays in your Google "
                         "Drive, but its answers can't be fetched from here any more).", self.form_dialog,
                         "Start new form")

    def ask_shared_form(self) -> None:
        if self.google_busy:
            return
        if not self.g.signed_in:
            self.notify("Sign in with Google first (the button below).", "warning")
            return
        form = self.g.form
        if form is None:
            background_tasks.create(self.on_shared_form())
        else:
            self.confirm(f"Use another form? The app will forget \"{form.title}\" (it stays in Google Drive, but its "
                         "answers can't be fetched from here any more).", self.on_shared_form, "Choose form")

    async def on_shared_form(self) -> None:
        self.google_busy = ("Waiting for you to choose the form in the browser tab that has just opened. Only "
                            "forms you can edit work: ask whoever made it to add you as a collaborator...")
        with self.root:
            self.rota_inputs.refresh()
        try:
            form = await run.io_bound(self.g.use_shared_form)
        except Exception as err:  # noqa: BLE001 - show any failure
            self.notify(str(err), "negative")
        else:
            self.notify(f"Using the form \"{form.title}\" ({len(form.dates)} dates). Press Get unavailability data "
                        "to load its answers.", "positive")
        finally:
            self.google_busy = ""
        with self.root:
            self.rota_inputs.refresh()

    def initial_form_dates(self) -> list[date]:
        """The loaded unavailability's dates, or the next 13 Sundays."""
        u = self.s.unavailability
        if u is not None and u.dates:
            return sorted(rd.date for rd in u.dates)
        today = date.today()
        first = today + timedelta(days=(6 - today.weekday()) % 7 or 7)
        return [first + timedelta(weeks=i) for i in range(13)]

    def form_dialog(self) -> None:
        """Ask for the rota dates (and a title), then create the form."""
        dates: list[date] = self.initial_form_dates()
        self.dialog.clear()
        with self.dialog, ui.card().classes("w-[36rem] max-w-full"):
            ui.label("Create unavailability form").classes("text-h6")
            if self.s.teams is None:
                ui.label("No teams list is loaded, so the form's name list will be empty: people will have "
                         "to type their names.").classes("text-orange-9")
            title = ui.input("Form title", value=f"Rota availability, {short_date(dates[0])} to "
                             f"{long_date(dates[-1])}").classes("w-full").mark("form-title-input")
            ui.label("Rota dates: fill in every Sunday between two dates, then add or remove single dates."
                     ).classes("text-caption text-grey-7")
            with ui.row().classes("items-end gap-2"):
                start = ui.date_input("First Sunday", value=dates[0].isoformat()).classes("w-40")
                end = ui.date_input("Last Sunday", value=dates[-1].isoformat()).classes("w-40")
                ui.button("Every Sunday", on_click=lambda: fill()).props("outline dense")
            with ui.row().classes("items-end gap-2"):
                extra = ui.date_input("Another date").classes("w-40")
                ui.button("Add", on_click=lambda: add()).props("outline dense")
            chips = ui.row().classes("gap-1")
            count = ui.label()

            def show() -> None:
                chips.clear()
                with chips:
                    for d in dates:
                        ui.chip(short_date(d) + d.strftime(" %Y"), removable=True,
                                on_value_change=lambda e, d=d: remove(d) if not e.value else None)
                count.set_text(f"{len(dates)} dates")

            def parse(value: str) -> date | None:
                try:
                    return date.fromisoformat(value.strip())
                except (AttributeError, ValueError):
                    self.notify(f"{value!r} isn't a date (use YYYY-MM-DD)", "warning")
                    return None

            def fill() -> None:
                a, b = parse(start.value), parse(end.value)
                if a is None or b is None:
                    return
                if b < a:
                    a, b = b, a
                if (b - a).days > 3 * 366:
                    self.notify("That's more than three years of Sundays.", "warning")
                    return
                a += timedelta(days=(6 - a.weekday()) % 7)
                dates[:] = [a + timedelta(weeks=i) for i in range((b - a).days // 7 + 1)]
                show()

            def add() -> None:
                d = parse(extra.value)
                if d is not None and d not in dates:
                    dates.append(d)
                    dates.sort()
                    show()

            def remove(d: date) -> None:
                if d in dates:
                    dates.remove(d)
                show()

            show()
            with ui.row().classes("w-full justify-end"):
                ui.button("Cancel", on_click=self.dialog.close).props("flat")
                ui.button("Create form", on_click=lambda: self.on_create_form(title.value, list(dates))
                          ).mark("form-create")
        self.dialog.open()

    async def on_create_form(self, title: str, dates: list[date]) -> None:
        if not dates:
            self.notify("Add at least one rota date.", "warning")
            return
        self.dialog.close()
        self.google_busy = "Creating the form in Google Forms..."
        self.rota_inputs.refresh()
        try:
            form = await run.io_bound(self.g.create_form, (title or "Rota availability").strip(), dates,
                                      self.s.person_names())
        except Exception as err:  # noqa: BLE001 - show any failure
            self.notify(str(err), "negative")
        else:
            self.notify(f"Created the form \"{form.title}\". Share its link with everyone on the rota.",
                        "positive")
        finally:
            self.google_busy = ""
        with self.root:
            self.rota_inputs.refresh()

    async def on_fetch(self) -> None:
        if self.google_busy:
            return
        self.google_busy = "Getting the answers from Google..."
        self.rota_inputs.refresh()
        try:
            data, n = await run.io_bound(self.g.fetch_unavailability, self.s.person_names(),
                                         self.s.week_types_by_date())
            self.s.use_unavailability(data)
        except DataError as err:
            self.notify(f"The answers couldn't be used: {err}", "negative")
        except Exception as err:  # noqa: BLE001 - show any failure
            self.notify(str(err), "negative")
        else:
            self.notify(f"Loaded {n} answer{'s' if n != 1 else ''} ({len(data.person_rows)} people) as the "
                        "unavailability data. Save it as CSV to keep a copy.", "positive")
            if self.s.message:
                self.notify(self.s.message, "warning")
        finally:
            self.google_busy = ""
        with self.root:
            self.refresh_all()

    def on_empty(self) -> None:
        self.s.new_empty_rota()
        self.rota_view.refresh()
        self.rota_inputs.refresh()

    # ----- exporting to Google Sheets -----

    def export_line(self) -> None:
        """The export in progress, or the spreadsheet last exported to."""
        if self.exporting:
            with ui.row().classes("items-center gap-2"):
                ui.spinner(size="sm")
                ui.label(self.exporting).classes("text-grey-8")
            return
        sheet = self.g.sheet
        if sheet is not None:
            with ui.row().classes("items-center gap-2 text-caption text-grey-7"):
                ui.label("Last exported to")
                ui.link(sheet.title or "the spreadsheet", sheet.url, new_tab=True).mark("sheet-link")
                if sheet.exported:
                    ui.label(f"on {sheet.exported[:10]}.")

    def ask_export(self) -> None:
        if self.exporting or self.s.rota is None:
            return
        if not self.g.signed_in:
            self.notify("Sign in with Google first (in section 1, Unavailability).", "warning")
            return
        self.export_dialog()

    def export_dialog(self) -> None:
        """Choose where the rota goes: the last spreadsheet, another one the app made, or a new one."""
        rota_tab, away_tab = tab_names(self.s.rota.dates)
        sheet = self.g.sheet
        options = {}
        if sheet is not None:
            options["last"] = f"Add to \"{sheet.title or 'the spreadsheet'}\" (exported to last time)"
        options["pick"] = "Choose a spreadsheet in Google Drive (opens in your browser)"
        options["new"] = "Make a new spreadsheet"
        self.dialog.clear()
        with self.dialog, ui.card().classes("w-[36rem] max-w-full"):
            ui.label("Export to Google Sheets").classes("text-h6")
            ui.label(f"Adds two tabs, \"{rota_tab}\" and \"{away_tab}\", at the front of the spreadsheet. "
                     "Other tabs, such as earlier terms, are left alone, so the spreadsheet's link stays the same "
                     "from term to term.").classes("text-caption text-grey-7")
            choice = ui.radio(options, value="last" if sheet is not None else "new").mark("export-choice")
            hint = ui.label("Google's file picker opens in your browser. Choose any spreadsheet you can edit, "
                            "for example one shared with you: it gives Church Rota access to that spreadsheet "
                            "only.").classes("text-caption text-grey-7")
            hint.bind_visibility_from(choice, "value", value="pick")
            title = ui.input("Spreadsheet name", value="Church rota").classes("w-full").mark("export-title")
            title.bind_visibility_from(choice, "value", value="new")
            with ui.row().classes("w-full justify-end"):
                ui.button("Cancel", on_click=self.dialog.close).props("flat")
                ui.button("Export", icon="table_view",
                          on_click=lambda: self.on_export(choice.value, title.value)
                          ).mark("export-go")
        self.dialog.open()

    async def on_export(self, choice: str, title: str = "") -> None:
        self.dialog.close()
        if choice == "new" or (choice == "last" and self.g.sheet is None):
            await self.run_export(None, (title or "").strip() or "Church rota")
            return
        try:
            if choice == "pick":
                self.exporting = ("Waiting for you to choose the spreadsheet in the browser tab that has just "
                                  "opened...")
                self.rota_view.refresh()
                sheet_id = await run.io_bound(self.g.pick_spreadsheet)
            else:
                sheet_id = self.g.sheet.spreadsheet_id
            self.exporting = "Opening the spreadsheet..."
            with self.root:
                self.rota_view.refresh()
            name, tabs = await run.io_bound(self.g.sheet_tabs, sheet_id)
        except Exception as err:  # noqa: BLE001 - show any failure
            self.notify(str(err), "negative")
            self.exporting = ""
            with self.root:
                self.rota_view.refresh()
            return
        self.exporting = ""
        clash = [t for t in tab_names(self.s.rota.dates) if t in tabs]
        with self.root:
            self.rota_view.refresh()
            if clash:
                self.confirm(f"\"{name}\" already has " + " and ".join(f"\"{t}\"" for t in clash)
                             + ". Replace " + ("it" if len(clash) == 1 else "them")
                             + " with this rota? Any changes made there will be lost.",
                             lambda: self.run_export(sheet_id), "Replace")
            else:
                await self.run_export(sheet_id)

    async def run_export(self, sheet_id: str | None, title: str = "Church rota") -> None:
        s = self.s
        self.dialog.close()
        self.exporting = "Exporting to Google Sheets..."
        with self.root:
            self.rota_view.refresh()
        try:
            sheet, _ = await run.io_bound(self.g.export_rota, s.rota, s.unavailability, s.teams, sheet_id, title,
                                          s.week_types_by_date())
        except Exception as err:  # noqa: BLE001 - show any failure
            self.notify(str(err), "negative")
        else:
            self.notify(f"Exported the rota to \"{sheet.title}\". Its link is under the Generate button.",
                        "positive")
        finally:
            self.exporting = ""
        with self.root:
            self.rota_view.refresh()

    # ----- editing the rota -----

    def open_cell(self, row: int, col: int) -> None:
        """Show the dialog for changing one rota cell."""
        s = self.s
        if self.busy or s.rota is None or not (0 <= row < len(s.rota.rows) and 0 <= col < len(s.rota.dates)):
            return
        d, r = s.rota.dates[col], s.rota.rows[row]
        current = s.rota.get(row, d).strip() if s.rota.filled(row, d) else ""
        if not current and not s.problem.active(r.role_key, d):
            self.notify(f"{r.team} / {r.role} isn't needed on {long_date(d)}.")
            return
        candidates = s.cell_options(row, d)
        options = {c.name: c.label for c in candidates}
        if current and current not in options:
            options = {current: current, **options}
        self.dialog.clear()
        with self.dialog, ui.card().classes("w-[32rem] max-w-full"):
            role_def = s.problem.role_by_key.get(r.role_key)
            slot = f" {r.slot}" if role_def is not None and role_def.max_people > 1 else ""
            ui.label(f"{r.team} / {r.role}{slot}, {long_date(d)}").classes("text-h6")
            if current:
                ui.label(f"Now: {current}" + (" (pinned)" if s.pinned(row, d) else " (chosen by the solver)")
                         ).classes("text-caption text-grey-7")
            select = ui.select(options, value=current or None, with_input=True, new_value_mode="add-unique",
                               label="Person").classes("w-full").mark("cell-select")
            ui.label("People eligible for this role, best first. To use someone not listed, type their "
                     "name and press Enter. A name you choose is pinned: Generate keeps it."
                     ).classes("text-caption text-grey-7")
            with ui.row().classes("w-full justify-end gap-2"):
                if current:
                    if s.pinned(row, d):
                        ui.button("Unpin", icon="lock_open", on_click=lambda: self.apply_pin(row, d, False)
                                  ).props("flat").mark("cell-unpin")
                    else:
                        ui.button("Pin", icon="lock", on_click=lambda: self.apply_pin(row, d, True)
                                  ).props("flat").mark("cell-pin")
                    ui.button("Clear", icon="backspace", on_click=lambda: self.apply_cell(row, d, "")
                              ).props("flat color=negative").mark("cell-clear")
                ui.button("Cancel", on_click=self.dialog.close).props("flat")
                ui.button("Set", on_click=lambda: self.apply_cell(row, d, select.value or "")).mark("cell-set")
        self.dialog.open()

    def apply_cell(self, row: int, d: date, name: str) -> None:
        """Change a cell, then warn about any constraint the change breaks."""
        self.dialog.close()
        try:
            added = self.s.set_cell(row, d, str(name))
        except DataError as err:
            self.notify(str(err), "negative")
            return
        self.rota_view.refresh()
        hard = [v for v in added if v.hard]
        soft = [v for v in added if not v.hard]
        if hard:
            self.notify("This breaks a hard constraint: " + "; ".join(
                f"{v.constraint.description}: {v.message}" for v in hard), "warning")
        elif soft:
            self.notify(f"This adds {sum(v.penalty for v in soft)} to the soft penalties: " + "; ".join(
                v.message for v in soft), "info")

    def apply_pin(self, row: int, d: date, pin: bool) -> None:
        self.dialog.close()
        (self.s.pin if pin else self.s.unpin)(row, d)
        self.rota_view.refresh()

    def pin_all(self, pin: bool) -> None:
        self.s.pin_all() if pin else self.s.unpin_all()
        self.rota_view.refresh()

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

    def save_buttons(self, kind: str, status, outline: bool = False) -> list:
        """Save and Save as… for a file; ``status`` is the section to refresh once saved."""
        def tip(as_new: bool) -> str:
            path = self.s.paths.get(kind)
            if not as_new and kind in self.s.drive:
                return f"Overwrite {self.s.drive[kind].name} in Google Drive"
            if as_new or path is None:
                return "Choose where to save" if SAVE_WITH_DIALOG else "Download a copy"
            return f"Overwrite {path}"

        buttons = []
        for label, icon, as_new, mark in (("Save", "save", False, f"save-{kind}"),
                                          ("Save as…", "save_as", True, f"save-as-{kind}")):
            async def click(as_new=as_new) -> None:
                if await self.save(kind, as_new, status) and status is not None:
                    with self.root:
                        status.refresh()
            b = ui.button(label, icon=icon, on_click=click).tooltip(tip(as_new)).mark(mark)
            if outline or as_new:
                b.props("outline")
            buttons.append(b)
        buttons.append(ui.button("Save to Google Drive…", icon="add_to_drive",
                                 on_click=lambda: self.save_new_to_drive(kind, status)).props("outline").tooltip(
            "Save a new copy in a Google Drive folder").mark(f"save-drive-{kind}"))
        return buttons

    async def save(self, kind: str, as_new: bool = False, status=None) -> bool:
        """Save a file: overwrite where it came from (Save), or ask where (Save as, or not known). False if not saved."""
        s = self.s
        if not as_new and kind in s.drive:
            return await self.save_to_drive(kind, status=status)
        content = s.csv_to_save(kind)
        path = s.paths.get(kind)
        try:
            if path is not None and not as_new:
                path.write_bytes(content)
                saved: Path | bool = path
            else:
                with self.root:  # the button may have been redrawn away by the time this runs
                    saved = await save_file(content, s.file_name(kind), self.start_folder(kind))
        except OSError as e:
            with self.root:
                ui.notify(f"Couldn't save the file: {e}", type="negative")
            return False
        if not saved:
            return False
        s.saved_to(kind, saved if isinstance(saved, Path) else None)
        if isinstance(saved, Path):
            with self.root:
                ui.notify(f"Saved {saved}", type="positive")
        return True

    async def save_to_drive(self, kind: str, force: bool = False, status=None) -> bool:
        """Save over the Drive file it came from, asking first if someone else changed it meanwhile."""
        s = self.s
        if not self.signed_in_or_say():
            return False
        try:
            file = await run.io_bound(self.g.save_to_drive, s.drive[kind], s.csv_to_save(kind), force)
        except DriveChanged as err:
            with self.root:
                self.confirm(f"{err} Replace it with your version? Their changes will be lost, though Google Drive "
                             "keeps earlier versions for 30 days (Manage versions, in Google Drive).",
                             lambda: self.save_to_drive(kind, True, status), "Replace")
            return False
        except Exception as err:  # noqa: BLE001 - show any failure
            self.notify(str(err), "negative")
            return False
        s.saved_to(kind, None, file)
        self.notify(f"Saved {file.name} in Google Drive", "positive")
        if status is not None:
            with self.root:
                status.refresh()
        return True

    def save_new_to_drive(self, kind: str, status) -> None:
        """Ask for a name and a folder, then save a new copy in Google Drive."""
        if not self.signed_in_or_say():
            return
        folder = self.g.drive_folder
        self.dialog.clear()
        with self.dialog, ui.card().classes("w-[32rem] max-w-full"):
            ui.label("Save to Google Drive").classes("text-h6")
            name = ui.input("File name", value=self.s.file_name(kind)).classes("w-full").mark("drive-name")
            options = {}
            if folder is not None:
                options["last"] = f"In the folder \"{folder.name}\""
            options["pick"] = "Choose a folder in Google Drive (opens in your browser)"
            where = ui.radio(options, value=next(iter(options))).mark("drive-where")
            with ui.row().classes("w-full justify-end"):
                ui.button("Cancel", on_click=self.dialog.close).props("flat")
                ui.button("Save", icon="add_to_drive",
                          on_click=lambda: self.on_save_new_to_drive(kind, name.value, where.value, status)
                          ).mark("drive-save-go")
        self.dialog.open()

    async def on_save_new_to_drive(self, kind: str, name: str, where: str, status) -> None:
        name = (name or "").strip() or f"{kind}.csv"
        if not name.lower().endswith(".csv"):
            name += ".csv"
        self.dialog.close()
        self.google_busy = "Saving to Google Drive..."
        try:
            folder = self.g.drive_folder
            if where == "pick" or folder is None:
                self.notify("Choose the folder in the browser tab that has just opened.")
                folder = await run.io_bound(self.g.pick_drive_folder)
            file = await run.io_bound(self.g.save_new_to_drive, name, self.s.csv_to_save(kind), folder)
        except Exception as err:  # noqa: BLE001 - show any failure
            self.notify(str(err), "negative")
            return
        finally:
            self.google_busy = ""
        self.s.saved_to(kind, None, file)
        self.notify(f"Saved {file.name} in \"{folder.name}\" in Google Drive", "positive")
        if status is not None:
            with self.root:
                status.refresh()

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
                saves = self.save_buttons(ROTA, None, outline=True)
                saves.append(ui.button("Export to Google Sheets", icon="table_view", on_click=self.ask_export
                                       ).props("outline").mark("export-sheet"))
                if self.busy:
                    gen.disable()
                for button in saves:
                    if self.busy or self.exporting or s.rota is None:
                        button.disable()
            self.export_line()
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
            with ui.row().classes("items-center gap-2"):
                ui.label("Click a cell to change it, or a date to mark a special week. Pinned names (bold) "
                         "are kept when you press Generate; the rest are chosen again.").classes("text-caption text-grey-7")
                ui.button("Pin all", icon="lock", on_click=lambda: self.pin_all(True)
                          ).props("flat dense").mark("pin-all")
                ui.button("Unpin all", icon="lock_open", on_click=lambda: self.pin_all(False)
                          ).props("flat dense").mark("unpin-all")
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
            columns.append({"name": f"d{j}", "label": short_date(d), "field": f"d{j}", "align": "left",
                            "date": True, "wt": problem.week_type_of.get(d) or ""})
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
                editable = state != CELL_OFF or rota.filled(i, d)
                classes = f"cell-{state}" + (" cell-problem" if (i, d) in bad else "") + (
                    " cell-edit" if editable else "")
                row[f"d{j}"] = value
                row[f"c_d{j}"] = classes
            rows.append(row)
        table = ui.table(rows=rows, columns=columns).props("dense flat bordered separator=cell")
        table.classes("w-full rota-table").mark("rota-table")
        table.add_slot("body-cell", r"""
            <q-td :props="props" :class="props.row['c_' + props.col.name]"
                  @click="() => $parent.$emit('cell', {row: props.row.id, col: props.col.name})">{{ props.value }}</q-td>
        """)
        table.add_slot("header-cell", r"""
            <q-th :props="props" :class="props.col.date ? 'cursor-pointer' : ''"
                  @click="() => { if (props.col.date) $parent.$emit('date', {col: props.col.name}) }">
              {{ props.col.label }}
              <div v-if="props.col.wt" class="text-negative text-caption">{{ props.col.wt }}</div>
            </q-th>
        """)
        table.on("cell", self.on_cell)
        table.on("date", self.on_date)

    def on_cell(self, e: events.GenericEventArguments) -> None:
        col = str(e.args.get("col", ""))
        if col.startswith("d") and col[1:].isdigit():
            self.open_cell(int(e.args["row"]), int(col[1:]))

    def on_date(self, e: events.GenericEventArguments) -> None:
        col = str(e.args.get("col", ""))
        if col.startswith("d") and col[1:].isdigit():
            self.open_date(int(col[1:]))

    def open_date(self, col: int) -> None:
        """Show the dialog for marking a rota date as a special week (or a normal one)."""
        s = self.s
        if self.busy or s.rota is None or not 0 <= col < len(s.rota.dates):
            return
        d = s.rota.dates[col]
        names = s.week_type_options()
        self.dialog.clear()
        with self.dialog, ui.card().classes("w-96 max-w-full"):
            ui.label(f"Week type for {long_date(d)}").classes("text-h6")
            if not names:
                ui.label("The template defines no week types. Add them on the Config tab.")
                with ui.row().classes("w-full justify-end"):
                    ui.button("Close", on_click=self.dialog.close).props("flat")
            else:
                options = {"": "Normal week", **{n: n for n in names}}
                radio = ui.radio(options, value=s.problem.week_type_of.get(d) or "").mark("week-type-radio")
                ui.label("A week type switches off the roles the template says it doesn't need. "
                         "It's kept in the unavailability file: save that to keep it."
                         ).classes("text-caption text-grey-7")
                with ui.row().classes("w-full justify-end"):
                    ui.button("Cancel", on_click=self.dialog.close).props("flat")
                    ui.button("Set", on_click=lambda: self.apply_week_type(d, radio.value)).mark("week-type-set")
        self.dialog.open()

    def apply_week_type(self, d: date, week_type: str | None) -> None:
        self.dialog.close()
        s = self.s
        try:
            kept = s.set_week_type(d, week_type or None)
        except DataError as err:
            self.notify(str(err), "negative")
            return
        with self.root:
            self.rota_inputs.refresh()
            self.rota_view.refresh()
        if s.message:
            self.notify(s.message, "warning")
        elif kept:
            rows = s.rota.rows
            self.notify(f"Pinned names kept in roles not needed on {long_date(d)} (shown as problems; clear "
                        "them if they shouldn't serve): " + "; ".join(
                            f"{rows[i].team} / {rows[i].role}: {name}" for i, name in kept), "warning")

    @staticmethod
    def legend() -> None:
        with ui.row().classes("items-center gap-4 text-caption"):
            for cls, text in (("cell-unfilled", "Required slot not filled"),
                              ("cell-optional", "Optional slot, empty"),
                              ("cell-off", "Not needed that week"),
                              ("cell-prefilled", "Pinned: kept when you generate (bold)"),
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
                        ui.label("The solver never breaks a hard constraint, so these come from pinned names "
                                 "(uploaded or entered by hand). They were kept as given."
                                 ).classes("text-caption text-black")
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


def start(session: Session | None = None, port: int | None = None, show: bool = True,
          google: GoogleForms | None = None, native: bool = False) -> None:
    """Start the local server and open the browser, or a window of its own if ``native``.

    Blocks until stopped (Ctrl+C, or closing the native window).
    """
    session = session or Session()
    google = google or GoogleForms()
    port = port or free_port()
    global SAVE_WITH_DIALOG
    SAVE_WITH_DIALOG = save_dialog_wanted(native)
    if native:
        # The Save buttons use the system's save dialog (see save_file); downloads are
        # allowed too, in case anything else on the page makes one.
        app.native.settings["ALLOW_DOWNLOADS"] = True
        print(f"Church Rota is running in its own window (server http://127.0.0.1:{port})")
    else:
        print(f"Church Rota is running at http://127.0.0.1:{port}  (press Ctrl+C to stop)")
    ui.run(
        lambda: RotaApp(session, google).build(),
        host="127.0.0.1",
        port=port,
        title="Church Rota",
        favicon="📅",
        show=show and not native,
        reload=False,
        show_welcome_message=False,
        **({"native": True, "window_size": (1280, 860)} if native else {}),
    )
