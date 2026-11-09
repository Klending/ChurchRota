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
        s.load(kind, path=EXAMPLE / f"{kind}.csv")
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
        people = user.find(marker="people-table").elements.pop()
        assert any(row["name"] == "Aaron Carver" and "Explorers (Helper, Lead)" in row["roles"]
                   for row in people.rows)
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
        user.find(marker="save").click()
        response = await user.download.next()
        assert response.content == session.rota_csv()

    run_page(session, script)
