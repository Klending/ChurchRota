"""Exporting to Google Sheets, with a fake Sheets API service (no network)."""

from __future__ import annotations

import asyncio
import json
import urllib.request
from datetime import date
from urllib.parse import parse_qs, urlparse
from types import SimpleNamespace

import pytest
from nicegui.testing.user_simulation import user_simulation

from churchrota.gform import NO_SHEET_ACCESS, GoogleError, GoogleForms, picker_reply, run_picker
from churchrota.gsheets import (
    SheetError,
    SheetInfo,
    away_values,
    export,
    rota_values,
    tab_names,
    term_label,
)
from churchrota.gui.app import RotaApp
from churchrota.gui.state import TEAMS, TEMPLATE, UNAVAILABILITY, Session
from churchrota.models import OFF, Person, Response, Rota, RotaDate, SlotRow, TeamsList, Unavailability, norm

from conftest import EXAMPLE

D1, D2, D3 = date(2027, 1, 3), date(2027, 1, 10), date(2027, 3, 28)
SHEET_ID = "1J2PCk3ulKCcDCI1oYRv0noS8ecuwMNIMY8L"


class FakeRequest:
    def __init__(self, result):
        self.result = result

    def execute(self):
        return self.result


class FakeValues:
    def __init__(self, parent):
        self.parent = parent

    def batchUpdate(self, spreadsheetId, body):
        self.parent.calls.append(("values", spreadsheetId, body))
        return FakeRequest({})


class FakeSheets:
    """Like googleapiclient's Sheets v4 ``service``, keeping track of the tabs."""

    def __init__(self, tabs=None, title="Church rota", error=None):
        self.calls = []
        self.tabs = dict(tabs or {})  # title -> sheetId
        self.title = title
        self.error = error

    def spreadsheets(self):
        return self

    def values(self):
        return FakeValues(self)

    def create(self, body, fields=None):
        self.calls.append(("create", body))
        self.title = body["properties"]["title"]
        self.tabs = {"Sheet1": 0}
        return FakeRequest({"spreadsheetId": "NEW", "properties": {"title": self.title},
                            "sheets": [{"properties": {"sheetId": 0, "title": "Sheet1"}}]})

    def get(self, spreadsheetId, fields=None):
        self.calls.append(("get", spreadsheetId))
        if self.error:
            raise self.error
        return FakeRequest({"properties": {"title": self.title},
                            "sheets": [{"properties": {"sheetId": i, "title": t}} for t, i in self.tabs.items()]})

    def batchUpdate(self, spreadsheetId, body):
        self.calls.append(("batchUpdate", spreadsheetId, body))
        for r in body["requests"]:
            if "addSheet" in r:
                p = r["addSheet"]["properties"]
                assert p["title"] not in self.tabs and p["sheetId"] not in self.tabs.values()
                self.tabs[p["title"]] = p["sheetId"]
            elif "deleteSheet" in r:
                self.tabs = {t: i for t, i in self.tabs.items() if i != r["deleteSheet"]["sheetId"]}
            elif "updateSheetProperties" in r and "title" in r["updateSheetProperties"]["properties"]:
                p = r["updateSheetProperties"]["properties"]
                assert p["title"] not in self.tabs
                self.tabs = {(p["title"] if i == p["sheetId"] else t): i for t, i in self.tabs.items()}
        return FakeRequest({})

    def requests(self):
        return [r for c in self.calls if c[0] == "batchUpdate" for r in c[2]["requests"]]


def small_rota() -> Rota:
    rows = [SlotRow("Tech", "Sound", 1), SlotRow("Welcoming", "Welcomer", 1), SlotRow("Welcoming", "Welcomer", 2)]
    cells = {(0, D1): "Amy Birch", (0, D2): "Ben Cole", (1, D1): "Ben Cole", (1, D2): OFF, (2, D2): OFF}
    return Rota(dates=[D1, D2], rows=rows, cells=cells)


def small_teams() -> TeamsList:
    return TeamsList(people={norm(n): Person(n) for n in ("Ben Cole", "amy birch", "Cat Dee")})


def small_away() -> Unavailability:
    responses = {norm("Amy Birch"): Response("Amy Birch", {D2}), norm("Zed Young"): Response("Zed Young", {D1})}
    return Unavailability(dates=[RotaDate(D1), RotaDate(D2)], responses=responses)


def test_term_label_and_tab_names():
    assert term_label([D1, D3]) == "Jan–Mar 2027"
    assert term_label([D1, D2]) == "Jan 2027"
    assert term_label([date(2026, 12, 6), D1]) == "Dec 2026–Jan 2027"
    assert tab_names([D3, D1]) == ("Rota Jan–Mar 2027", "Unavailable Jan–Mar 2027")
    with pytest.raises(SheetError):
        term_label([])


def test_picker_reply():
    assert picker_reply("state=s&code=c&picked_file_ids=A,B&scope=x", "s") == ["A", "B"]
    for query, message in (("state=other&picked_file_ids=A", "didn't match"),
                           ("state=s&error=access_denied", "No spreadsheet was chosen"),
                           ("state=s&code=c&picked_file_ids=", "No spreadsheet was chosen"),
                           ("state=s&error=server_error", "server_error")):
        with pytest.raises(GoogleError, match=message):
            picker_reply(query, "s")


def client_file(folder):
    path = folder / "google_client.json"
    path.write_text(json.dumps({"installed": {
        "client_id": "cid.apps.googleusercontent.com", "client_secret": "secret",
        "auth_uri": "https://accounts.google.com/o/oauth2/auth", "token_uri": "https://oauth2.googleapis.com/token",
        "redirect_uris": ["http://localhost"]}}))
    return path


def test_run_picker_asks_for_the_picker_and_reads_the_redirect(tmp_path):
    seen = {}

    def browser(url):
        # Stands in for the user's browser and Google: check the request, then follow the redirect.
        q = {k: v[0] for k, v in parse_qs(urlparse(url).query).items()}
        seen.update(q)
        back = f"{q['redirect_uri']}?state={q['state']}&picked_file_ids=S1&scope=x"
        urllib.request.urlopen(back, timeout=5).read()

    assert run_picker(client_file(tmp_path), timeout=10, open_browser=browser) == ["S1"]
    assert seen["scope"] == "https://www.googleapis.com/auth/drive.file"
    assert seen["trigger_onepick"] == "true" and seen["prompt"] == "consent"
    assert seen["mimetypes"] == "application/vnd.google-apps.spreadsheet"
    assert seen["redirect_uri"].startswith("http://127.0.0.1:")


def test_run_picker_gives_up_after_the_timeout(tmp_path):
    with pytest.raises(GoogleError, match="in time"):
        run_picker(client_file(tmp_path), timeout=0.2, open_browser=lambda url: None)


def test_rota_values_show_team_and_role_once_and_blank_switched_off_weeks():
    values = rota_values(small_rota(), {D2: "All Age"})
    assert values == [
        ["Team", "Role", "3 Jan", "10 Jan\nAll Age"],
        ["Tech", "Sound", "Amy Birch", "Ben Cole"],
        ["Welcoming", "Welcomer", "Ben Cole", ""],
        ["", "", "", ""],
    ]


def test_away_values_list_everyone_with_their_answers():
    values = away_values([D1, D2], small_away(), small_teams())
    assert values == [
        ["Name", "Answered", "3 Jan", "10 Jan"],
        ["amy birch", "Yes", "", "X"],  # spelt as on the teams list
        ["Ben Cole", "", "", ""],
        ["Cat Dee", "", "", ""],
        ["Zed Young", "Yes", "X", ""],  # answered but isn't on the teams list
    ]
    assert away_values([D1], None, None) == [["Name", "Answered", "3 Jan"]]


def test_export_to_a_new_spreadsheet():
    service = FakeSheets()
    sheet, replaced = export(service, small_rota(), small_away(), small_teams(), title="Our rota")
    assert (sheet.spreadsheet_id, sheet.title, replaced) == ("NEW", "Our rota", False)
    assert list(service.tabs) == ["Rota Jan 2027", "Unavailable Jan 2027"]  # Sheet1 gone
    values = next(c[2] for c in service.calls if c[0] == "values")["data"]
    assert [v["range"] for v in values] == ["'Rota Jan 2027'!A1", "'Unavailable Jan 2027'!A1"]
    rules = [r["addConditionalFormatRule"]["rule"] for r in service.requests() if "addConditionalFormatRule" in r]
    formulas = [r["booleanRule"]["condition"]["values"][0]["userEnteredValue"] for r in rules]
    assert "INDIRECT(\"'Unavailable Jan 2027'!$A$2:$A\")" in formulas[0]
    assert formulas[1] == '=AND(C2<>"", COUNTIF(C$2:C$1000, C2)>1)'
    assert sheet.url == "https://docs.google.com/spreadsheets/d/NEW/edit"


def test_export_to_an_existing_spreadsheet_keeps_other_terms_and_replaces_this_one():
    service = FakeSheets(tabs={"Rota Sep–Dec 2026": 0, "Unavailable Sep–Dec 2026": 7, "Rota Jan 2027": 3})
    sheet, replaced = export(service, small_rota(), small_away(), small_teams(), spreadsheet_id=SHEET_ID)
    assert replaced and sheet.spreadsheet_id == SHEET_ID and sheet.title == "Church rota"
    assert set(service.tabs) == {"Rota Jan 2027", "Unavailable Jan 2027", "Rota Sep–Dec 2026",
                                 "Unavailable Sep–Dec 2026"}
    assert service.tabs["Rota Jan 2027"] not in (0, 3, 7)
    added = [r["addSheet"]["properties"] for r in service.requests() if "addSheet" in r]
    assert [p["index"] for p in added] == [0, 1]


def signed_in(tmp_path, service, picked=("PICKED",)) -> GoogleForms:
    client_file(tmp_path)
    g = GoogleForms(folder=tmp_path, service_factory=lambda creds: None, sheets_factory=lambda creds: service,
                    picker=lambda path, mime: list(picked))
    g.settings.set_login({"refresh_token": "r", "client_id": "c", "client_secret": "s",
                          "token_uri": "https://oauth2.googleapis.com/token"}, "me@example.com")
    return g


def test_google_forms_exports_and_remembers_the_spreadsheet(tmp_path):
    g = signed_in(tmp_path, FakeSheets())
    assert g.sheet is None
    sheet, _ = g.export_rota(small_rota(), small_away(), small_teams())
    assert GoogleForms(folder=tmp_path).sheet == sheet  # saved in the settings file
    assert g.sheet_tabs("NEW") == ("Church rota", ["Rota Jan 2027", "Unavailable Jan 2027"])
    g.forget_sheet()
    assert g.sheet is None
    assert g.pick_spreadsheet() == "PICKED"


def test_a_spreadsheet_the_app_cant_open_gets_a_plain_message(tmp_path):
    class HttpError(Exception):
        resp = SimpleNamespace(status=404)

    g = signed_in(tmp_path, FakeSheets(error=HttpError("Requested entity was not found.")))
    with pytest.raises(GoogleError) as err:
        g.export_rota(small_rota(), None, None, spreadsheet_id=SHEET_ID)
    assert str(err.value) == NO_SHEET_ACCESS
    assert g.sheet is None
    with pytest.raises(GoogleError, match="Sign in"):
        GoogleForms(folder=tmp_path / "other").export_rota(small_rota(), None, None)


# ----- the export dialog -----


def example_session() -> Session:
    s = Session(time_limit=5)
    for kind in (TEMPLATE, TEAMS, UNAVAILABILITY):
        s.load(kind, (EXAMPLE / f"{kind}.csv").read_bytes(), f"{kind}.csv")
    s.new_empty_rota()
    return s


def run_page(session: Session, google: GoogleForms, script):
    async def main():
        async with user_simulation(lambda: RotaApp(session, google).build()) as user:
            await user.open("/")
            await script(user)

    asyncio.run(main())


def test_export_dialog_makes_a_new_spreadsheet(tmp_path):
    session, service = example_session(), FakeSheets()
    g = signed_in(tmp_path, service)

    async def script(user):
        user.find(marker="export-sheet").click()
        await user.should_see(marker="export-go")
        user.find(marker="export-title").clear().type("Rota 2027")
        user.find(marker="export-go").click()
        await user.should_see(marker="sheet-link", retries=100)
        assert g.sheet.spreadsheet_id == "NEW" and service.title == "Rota 2027"

    run_page(session, g, script)


def test_export_dialog_asks_before_replacing_this_terms_tabs(tmp_path):
    session = example_session()
    rota_tab, away_tab = tab_names(session.rota.dates)
    service = FakeSheets(tabs={rota_tab: 0, away_tab: 1, "Notes": 2}, title="Shared rota")
    g = signed_in(tmp_path, service)
    g.settings.set_sheet(SheetInfo(SHEET_ID, "Shared rota"))

    async def script(user):
        await user.should_see(marker="sheet-link")
        user.find(marker="export-sheet").click()
        await user.should_see("exported to last time")
        user.find(marker="export-go").click()
        await user.should_see(f'"Shared rota" already has "{rota_tab}" and "{away_tab}"', retries=100)
        assert not any(c[0] == "batchUpdate" for c in service.calls)
        user.find(marker="confirm").click()
        await user.should_see("Exported the rota", retries=100)
        assert set(service.tabs) == {rota_tab, away_tab, "Notes"}
        assert service.tabs[rota_tab] not in (0, 1, 2)

    run_page(session, g, script)


def test_export_dialog_uses_the_spreadsheet_chosen_in_google_drive(tmp_path):
    session = example_session()
    service = FakeSheets(tabs={"Sheet1": 0}, title="Made by hand")
    g = signed_in(tmp_path, service)

    async def script(user):
        user.find(marker="export-sheet").click()
        await user.should_see("Choose a spreadsheet in Google Drive")
        user.find(marker="export-choice").elements.pop().value = "pick"
        user.find(marker="export-go").click()
        await user.should_see(marker="sheet-link", retries=100)
        assert g.sheet.spreadsheet_id == "PICKED" and g.sheet.title == "Made by hand"
        assert set(service.tabs) == {"Sheet1", *tab_names(session.rota.dates)}

    run_page(session, g, script)
