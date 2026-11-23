"""The NiceGUI page, driven through NiceGUI's simulated user (no browser needed)."""

from __future__ import annotations

import asyncio

from nicegui import ui
from nicegui.testing.user_simulation import user_simulation

from churchrota.gui.app import RotaApp
from churchrota.gui.state import TEAMS, TEMPLATE, UNAVAILABILITY, Session

from conftest import EXAMPLE


def example_session() -> Session:
    s = Session(time_limit=5)
    for kind in (TEMPLATE, TEAMS, UNAVAILABILITY):
        # As uploads, so no Save button can overwrite the example files.
        s.load(kind, (EXAMPLE / f"{kind}.csv").read_bytes(), f"{kind}.csv")
    return s


def run_page(session: Session, script):
    async def main():
        async with user_simulation(lambda: RotaApp(session).build()) as user:
            await user.open("/")
            await script(user)

    asyncio.run(main())


def test_empty_app_says_what_to_load():
    async def script(user):
        await user.should_see("No rota template loaded yet.")
        await user.should_see("To make a rota, first load the rota template")
        await user.should_see(marker="upload-template")

    run_page(Session(), script)


def test_loaded_files_are_shown_on_their_tabs():
    async def script(user):
        await user.should_see("Loaded: template.csv")
        await user.should_see("Teams and roles")
        await user.should_see("Explorers")
        await user.should_see("Loaded: teams.csv")
        roles = user.find(marker="roles:Aaron_Carver").elements.pop()
        assert sorted(roles.options[v] for v in roles.value) == ["Explorers / Helper", "Explorers / Lead"]
        await user.should_see("rota dates")
        await user.should_see(marker="generate")

    run_page(example_session(), script)


def test_generate_shows_the_rota_and_save_downloads_it():
    session = example_session()

    async def script(user):
        user.find(marker="empty-rota").click()
        await user.should_see(marker="rota-table")
        await user.should_see("Required slots filled: 0 of")
        user.find(marker="generate").click()
        await user.should_see("Solving...")
        # The solver runs in a thread for up to the time limit (5 s); wait for the page to update.
        await user.should_see("How the solver went", retries=300)
        assert session.solved
        table = user.find(marker="rota-table").elements.pop()
        assert isinstance(table, ui.table)
        assert len(table.rows) == len(session.rota.rows)
        user.find(marker="save-rota").click()
        response = await user.download.next()
        assert response.content == session.rota_csv()

    run_page(session, script)


# ----- editing the template and teams list -----


def test_create_a_template_and_teams_list_from_scratch():
    session = Session()

    async def script(user):
        user.find(marker="new-template").click()
        await user.should_see("No teams yet.")
        user.find(marker="add-team").click()
        await user.should_see(marker="team:0")  # markers number the teams and roles
        user.find(marker="team:0").clear().type("Kids").trigger("blur")
        assert session.template.team_names() == ["Kids"]
        await user.should_see(marker="unsaved-template")  # the page is refreshed in the background

        # Role: rename, then + for a number, + again for a range.
        user.find(marker="role:0").clear().type("Leader").trigger("keydown.enter")
        assert session.template.roles[0].role == "Leader"
        await user.should_see(marker="plus:0")
        user.find(marker="plus:0").click()
        await user.should_see(marker="count:0")
        user.find(marker="count:0").clear().type("2").trigger("blur")
        assert (session.template.roles[0].min_people, session.template.roles[0].max_people) == (2, 2)
        await user.should_see(marker="range:0")
        user.find(marker="range:0").click()
        assert session.template.roles[0].max_people == 3
        user.find(marker="add-role:0").click()
        assert [r.role for r in session.template.roles] == ["Leader", "New role"]

        # A constraint, from the hard group's menu; then disable it.
        await user.should_see(marker="max:0")
        user.find(marker="add-rule:HARD:TEAM_FREQUENCY").click()
        c = session.template.constraints[0]
        assert (c.team, c.per_weeks, c.enabled) == ("Kids", 4, True)
        await user.should_see(marker="per-weeks:0")
        user.find(marker="per-weeks:0").clear().type("3").trigger("blur")
        assert session.template.constraints[0].per_weeks == 3
        user.find(marker="enabled:0").click()
        assert session.template.constraints[0].enabled is False

        # A week type switching off the team, chosen in the dialog.
        user.find(marker="add-week-type").click()
        await user.should_see(marker="add-off:0")
        user.find(marker="add-off:0").click()
        user.find(marker="pick-select").elements.pop().value = "t0"
        user.find(marker="pick-ok").click()
        assert [(o.team, o.role) for o in session.template.week_types["new week type"][1]] == [("Kids", None)]

        user.find(marker="save-template").click()
        response = await user.download.next()
        assert response.content == session.csv_for(TEMPLATE)
        assert TEMPLATE not in session.edited

        # Teams list: add a person with a role, then give them another.
        user.find("Teams").click()
        user.find(marker="new-teams").click()
        await user.should_see(marker="new-person-name")
        user.find(marker="new-person-name").type("Zoe Quill")
        roles = user.find(marker="new-person-role").elements.pop()
        roles.value = next(k for k, label in roles.options.items() if label == "Kids / Leader")
        assert len(roles.options) == 2
        user.find(marker="add-person").click()
        await user.should_see(marker="person:Zoe_Quill")
        assert session.teams.people["zoe quill"].roles == {("kids", "leader")}
        select = user.find(marker="roles:Zoe_Quill").elements.pop()
        select.value = list(select.options)  # both roles
        assert session.teams.people["zoe quill"].roles == {("kids", "leader"), ("kids", "new role")}
        user.find(marker="save-teams").click()
        response = await user.download.next()
        assert response.content.decode().splitlines() == [
            "name,team,role", "Zoe Quill,Kids,Leader", "Zoe Quill,Kids,New role"]

    run_page(session, script)


def test_refused_edits_are_explained_and_undone():
    session = example_session()

    async def script(user):
        user.find(marker="team:0").clear().type("Music").trigger("blur")
        await user.should_see("There is already a team called Music.")
        assert user.find(marker="team:0").elements.pop().value == "Tech"
        assert "Tech" in session.template.team_names()

        user.find("Teams").click()
        select = user.find(marker="roles:Aaron_Carver").elements.pop()
        select.value = []
        await user.should_see("needs at least one role")
        assert session.teams.people["aaron carver"].roles == {("explorers", "helper"), ("explorers", "lead")}

    run_page(session, script)


def test_renaming_a_team_updates_the_teams_list_and_keeps_the_rota_working():
    session = example_session()

    async def script(user):
        user.find(marker="team:5").clear().type("Voyagers").trigger("blur")
        assert session.problem is not None
        assert ("voyagers", "lead") in session.teams.people["aaron carver"].roles
        assert session.edited == {TEMPLATE, TEAMS}
        user.find("Teams").click()
        await user.should_see("Voyagers / Lead")
        roles = user.find(marker="roles:Aaron_Carver").elements.pop()
        assert sorted(roles.options[v] for v in roles.value) == ["Voyagers / Helper", "Voyagers / Lead"]
        user.find("Rota").click()
        await user.should_see(marker="generate")

    run_page(session, script)


def test_removing_a_team_asks_first():
    session = example_session()

    async def script(user):
        user.find(marker="remove-team:6").click()
        await user.should_see("Remove the team Pathfinders?")
        assert "Pathfinders" in session.template.team_names()
        user.find(marker="confirm").click()
        assert "Pathfinders" not in session.template.team_names()
        assert not any(e.team == "Pathfinders" for e in session.teams.entries)
        assert session.problem is not None

    run_page(session, script)


def test_new_template_replaces_a_loaded_one_after_confirming():
    session = example_session()

    async def script(user):
        user.find(marker="new-template").click()
        await user.should_see("Start a new, empty rota template?")
        user.find(marker="confirm").click()
        assert session.template.roles == []
        await user.should_see("No teams yet.")
        # The teams list no longer fits the (empty) template.
        assert session.problem is None and session.problem_errors

    run_page(session, script)


# ----- editing the rota -----


async def rota_table(user) -> ui.table:
    """The rota table, once the background refresh after an action has redrawn it."""
    await asyncio.sleep(0.1)
    await user.should_see(marker="rota-table")
    return user.find(marker="rota-table").elements.pop()


def test_edit_pin_and_clear_rota_cells():
    session = example_session()
    session.new_empty_rota()
    rota, problem = session.rota, session.problem
    d = rota.dates[0]
    row = next(i for i, r in enumerate(rota.rows) if problem.active(r.role_key, d))
    name = session.cell_options(row, d)[0].name  # breaks nothing

    async def script(user):
        await user.should_see(marker="rota-table")
        user.find(marker="rota-table").trigger("cell", {"row": row, "col": "d0"})
        await user.should_see(marker="cell-select")
        user.find(marker="cell-select").elements.pop().value = name
        user.find(marker="cell-set").click()
        assert session.rota.get(row, d) == name and session.pinned(row, d)
        table = await rota_table(user)
        assert table.rows[row]["d0"] == name and "cell-prefilled" in table.rows[row]["c_d0"]

        # Unpin from the cell's dialog, then pin everything again with the button.
        user.find(marker="rota-table").trigger("cell", {"row": row, "col": "d0"})
        await user.should_see(marker="cell-unpin")
        user.find(marker="cell-unpin").click()
        assert not session.pinned(row, d) and session.rota.get(row, d) == name
        await user.should_see(marker="pin-all")
        user.find(marker="pin-all").click()
        assert session.pinned(row, d)

        # A name not on the teams list is allowed, with a warning, and flagged in the table.
        user.find(marker="rota-table").trigger("cell", {"row": row, "col": "d0"})
        await user.should_see(marker="cell-select")
        select = user.find(marker="cell-select").elements.pop()
        # Typing a new name adds it to the options in the browser; do the same here.
        select.set_options({**select.options, "Visiting Speaker": "Visiting Speaker"}, value="Visiting Speaker")
        user.find(marker="cell-set").click()
        await user.should_see("This breaks a hard constraint")
        await user.should_see("Hard constraints broken: 1")
        table = await rota_table(user)
        assert "cell-problem" in table.rows[row]["c_d0"]

        # Clearing the cell removes the name and the violation.
        user.find(marker="rota-table").trigger("cell", {"row": row, "col": "d0"})
        await user.should_see(marker="cell-clear")
        user.find(marker="cell-clear").click()
        assert session.rota.get(row, d) == "" and not session.pinned(row, d)
        await user.should_see("No hard constraints broken.")

    run_page(session, script)


def test_generate_keeps_a_cell_entered_by_hand():
    session = example_session()
    session.new_empty_rota()
    d = session.rota.dates[1]
    row = next(i for i, r in enumerate(session.rota.rows) if session.problem.active(r.role_key, d))
    name = session.cell_options(row, d)[-1].name

    async def script(user):
        user.find(marker="rota-table").trigger("cell", {"row": row, "col": "d1"})
        await user.should_see(marker="cell-select")
        user.find(marker="cell-select").elements.pop().value = name
        user.find(marker="cell-set").click()
        await user.should_see(marker="generate")
        user.find(marker="generate").click()
        await user.should_see("How the solver went", retries=300)
        assert session.rota.get(row, d) == name
        user.find(marker="save-rota").click()
        response = await user.download.next()
        assert name in response.content.decode()

    run_page(session, script)


def test_click_a_date_to_mark_a_special_week():
    session = example_session()
    session.new_empty_rota()
    rota, problem = session.rota, session.problem
    week_type = session.week_type_options()[0]
    j = next(j for j, d in enumerate(rota.dates) if not problem.week_type_of.get(d))
    d = rota.dates[j]

    async def script(user):
        await user.should_see(marker="rota-table")
        user.find(marker="rota-table").trigger("date", {"col": f"d{j}"})
        await user.should_see(marker="week-type-radio")
        user.find(marker="week-type-radio").elements.pop().value = week_type
        user.find(marker="week-type-set").click()
        assert session.problem.week_type_of[d] == week_type
        table = await rota_table(user)
        assert next(c for c in table.columns if c["name"] == f"d{j}")["wt"] == week_type
        off = [i for i, r in enumerate(session.rota.rows) if not session.problem.active(r.role_key, d)]
        assert off and all(table.rows[i][f"d{j}"] == "-" for i in off)
        await user.should_see(marker="save-unavailability")
        user.find(marker="save-unavailability").click()
        await user.download.next()  # the Save buttons' handlers are async (see app.save_file)
        assert "unavailability" not in session.edited

    run_page(session, script)


# ----- Save, Save as and Open -----


def path_session(tmp_path) -> Session:
    """The example files copied to tmp_path and loaded from there, as the command line does."""
    s = Session(time_limit=5)
    for kind in (TEMPLATE, TEAMS, UNAVAILABILITY):
        f = tmp_path / f"{kind}.csv"
        f.write_bytes((EXAMPLE / f"{kind}.csv").read_bytes())
        s.load(kind, path=f)
    return s


def test_save_overwrites_a_file_opened_from_a_path(tmp_path):
    session = path_session(tmp_path)
    target = tmp_path / "template.csv"

    async def script(user):
        await user.should_see(marker="add-team")
        user.find(marker="add-team").click()
        assert "template" in session.edited
        user.find(marker="save-template").click()
        await user.should_see(f"Saved {target}")
        assert target.read_bytes() == session.csv_for(TEMPLATE)
        assert "template" not in session.edited
        # Save as in a browser downloads a copy and leaves the file where it was.
        user.find(marker="save-as-template").click()
        await user.download.next()
        assert session.paths[TEMPLATE] == target.resolve()

    run_page(session, script)


def test_uploaded_file_downloads_on_save(tmp_path):
    session = example_session()
    session.load(TEMPLATE, (EXAMPLE / "template.csv").read_bytes(), "template.csv")
    assert TEMPLATE not in session.paths

    async def script(user):
        await user.should_see(marker="save-template")
        user.find(marker="save-template").click()
        response = await user.download.next()
        assert response.content == session.csv_for(TEMPLATE)

    run_page(session, script)


def test_app_window_opens_and_saves_with_dialogs(tmp_path, monkeypatch):
    from nicegui import app

    from churchrota.gui import app as gui_app

    session = path_session(tmp_path)
    copy = tmp_path / "copy" / "teams 2.csv"
    copy.parent.mkdir()
    calls = []

    class Window:
        def signal_server_shutdown(self):
            pass

        async def create_file_dialog(self, dialog_type, **kwargs):
            calls.append((dialog_type, kwargs))
            return (str(copy),) if dialog_type == gui_app.FILE_DIALOG_SAVE else (str(tmp_path / "teams.csv"),)

    monkeypatch.setattr(gui_app, "SAVE_WITH_DIALOG", True)
    monkeypatch.setattr(app.native, "main_window", Window(), raising=False)

    async def script(user):
        await user.should_see(marker="open-teams")
        user.find(marker="save-as-teams").click()
        await user.should_see(f"Saved {copy}")
        assert copy.read_bytes() == session.csv_for(TEAMS)
        assert calls[-1] == (gui_app.FILE_DIALOG_SAVE,
                             {"save_filename": "teams.csv", "directory": str(tmp_path.resolve())})
        assert session.paths[TEAMS] == copy.resolve()  # Save now overwrites the copy

        user.find(marker="open-teams").click()
        await user.should_see("Loaded teams.csv")
        assert calls[-1][0] == gui_app.FILE_DIALOG_OPEN
        assert calls[-1][1]["directory"] == str(copy.parent.resolve())
        assert session.paths[TEAMS] == (tmp_path / "teams.csv").resolve()

    run_page(session, script)
