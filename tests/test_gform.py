"""The Google Form module, with a fake Forms API service (no network)."""

from __future__ import annotations

import asyncio
import json
from datetime import date

import pytest
from nicegui.testing.user_simulation import user_simulation

from churchrota import gform
from churchrota.csvio import csv_bytes, read_unavailability, unavailability_rows
from churchrota.gform import (
    LINK_NO,
    LINK_OPPOSITE,
    LINK_SAME,
    NAME_NOT_LISTED,
    PARTNER_NOT_LISTED,
    FormInfo,
    GoogleError,
    GoogleForms,
    Settings,
    date_label,
    find_client_file,
    form_items,
    form_requests,
    responses_to_unavailability,
)
from churchrota.gui.app import RotaApp
from churchrota.gui.state import TEAMS, TEMPLATE, UNAVAILABILITY, Session
from churchrota.models import LinkType

from conftest import EXAMPLE

DATES = [date(2026, 10, 4), date(2026, 10, 11), date(2026, 10, 18)]
QIDS = {k: f"q{i}" for i, k in enumerate(gform.QUESTIONS)}


def form_info() -> FormInfo:
    return FormInfo(form_id="F1", responder_uri="https://docs.google.com/forms/d/e/X/viewform", title="Autumn",
                    dates=list(DATES), questions=dict(QIDS), created="2026-09-01T10:00:00")


def response(when: str, **answers) -> dict:
    """A fake forms.responses.list entry; answers by QUESTIONS key (a str or a list of str)."""
    out = {}
    for key, value in answers.items():
        values = value if isinstance(value, list) else [value]
        out[QIDS[key]] = {"questionId": QIDS[key], "textAnswers": {"answers": [{"value": v} for v in values]}}
    return {"responseId": when, "lastSubmittedTime": when, "answers": out}


# ----- building the form -----


def test_form_items_ask_for_name_dates_and_link():
    items = form_items(DATES, ["Zoe Ash", "Amy Birch", "  amy  birch", "Carl Dent"])
    assert len(items) == len(gform.QUESTIONS)
    name = items[0]["questionItem"]["question"]
    assert name["required"] is True
    assert name["choiceQuestion"]["type"] == "DROP_DOWN"
    # Sorted, deduplicated ignoring case and spacing, with the "not listed" choice last.
    assert [o["value"] for o in name["choiceQuestion"]["options"]] == [
        "Amy Birch", "Carl Dent", "Zoe Ash", NAME_NOT_LISTED]
    assert "textQuestion" in items[1]["questionItem"]["question"]
    unavailable = items[2]["questionItem"]["question"]["choiceQuestion"]
    assert unavailable["type"] == "CHECKBOX"
    assert [o["value"] for o in unavailable["options"]] == [date_label(d) for d in DATES]
    assert date_label(DATES[0]) == "Sunday 4 October 2026"
    link = items[3]["questionItem"]["question"]["choiceQuestion"]
    assert [o["value"] for o in link["options"]] == [LINK_NO, LINK_SAME, LINK_OPPOSITE]
    assert items[4]["questionItem"]["question"]["choiceQuestion"]["options"][-1]["value"] == PARTNER_NOT_LISTED


def test_form_requests_place_items_in_order_and_need_dates():
    requests = form_requests(DATES, ["A"], "Please answer")
    assert [r["createItem"]["location"]["index"] for r in requests[:-1]] == list(range(len(gform.QUESTIONS)))
    assert requests[-1]["updateFormInfo"]["info"]["description"] == "Please answer"
    with pytest.raises(GoogleError):
        form_requests([], ["A"])


class FakeRequest:
    def __init__(self, result):
        self.result = result

    def execute(self):
        return self.result


class FakeForms:
    """Records calls like googleapiclient's ``service.forms()``."""

    def __init__(self, pages=()):
        self.calls = []
        self.pages = list(pages)

    def forms(self):
        return self

    def responses(self):
        return self

    def create(self, body):
        self.calls.append(("create", body))
        return FakeRequest({"formId": "F1", "info": body["info"], "responderUri": "https://forms.example/F1"})

    def batchUpdate(self, formId, body):
        self.calls.append(("batchUpdate", formId, body))
        replies = [{"createItem": {"itemId": f"i{i}", "questionId": [f"q{i}"]}} if "createItem" in r else {}
                   for i, r in enumerate(body["requests"])]
        return FakeRequest({"replies": replies})

    def setPublishSettings(self, formId, body):
        self.calls.append(("publish", formId, body))
        return FakeRequest({"formId": formId, "publishSettings": body["publishSettings"]})

    def list(self, **kwargs):
        self.calls.append(("list", kwargs))
        return FakeRequest(self.pages.pop(0))


def test_create_form_builds_publishes_and_records_question_ids():
    service = FakeForms()
    form = gform.create_form(service, "Autumn", [DATES[2], DATES[0], DATES[1]], ["Amy Birch"])
    assert [c[0] for c in service.calls] == ["create", "batchUpdate", "publish"]
    assert service.calls[0][1] == {"info": {"title": "Autumn", "documentTitle": "Autumn"}}
    publish = service.calls[2][2]
    assert publish["publishSettings"]["publishState"] == {"isPublished": True, "isAcceptingResponses": True}
    assert publish["updateMask"] == "publishState"
    assert form.form_id == "F1" and form.responder_uri == "https://forms.example/F1"
    assert form.dates == DATES
    assert form.questions == QIDS
    assert form.edit_uri == "https://docs.google.com/forms/d/F1/edit"


def test_fetch_responses_follows_pages():
    service = FakeForms(pages=[{"responses": [{"responseId": "a"}], "nextPageToken": "t"},
                               {"responses": [{"responseId": "b"}]}])
    assert [r["responseId"] for r in gform.fetch_responses(service, "F1")] == ["a", "b"]
    assert service.calls[1][1]["pageToken"] == "t"


# ----- responses to unavailability -----


def test_responses_become_unavailability_rows():
    responses = [
        response("2026-09-02T10:00:00Z", name="Amy Birch", unavailable=[date_label(DATES[0]), date_label(DATES[2])],
                 link_type=LINK_SAME, partner="Carl Dent"),
        response("2026-09-03T10:00:00Z", name=NAME_NOT_LISTED, name_other="  new  person "),
        response("2026-09-04T10:00:00Z", name="Carl Dent", link_type=LINK_OPPOSITE, partner=PARTNER_NOT_LISTED,
                 partner_other="zoe ash"),
    ]
    u = responses_to_unavailability(form_info(), responses, ["Amy Birch", "Carl Dent", "Zoe Ash"],
                                    week_types={DATES[1]: "All Age"})
    assert [(rd.date, rd.week_type) for rd in u.dates] == [(DATES[0], None), (DATES[1], "All Age"), (DATES[2], None)]
    amy, new, carl = u.person_rows
    assert (amy.name, amy.unavailable, amy.linked_with, amy.link_type) == (
        "Amy Birch", {DATES[0], DATES[2]}, "Carl Dent", LinkType.SAME)
    assert (new.name, new.unavailable, new.linked_with) == ("new person", set(), None)
    # A typed name matching the teams list takes its spelling.
    assert (carl.linked_with, carl.link_type) == ("Zoe Ash", LinkType.OPPOSITE)
    assert set(u.responses) == {"amy birch", "new person", "carl dent"}


def test_latest_response_wins_and_blank_answers_are_handled():
    responses = [
        response("2026-09-05T10:00:00Z", name="Amy Birch", unavailable=[date_label(DATES[1])]),
        response("2026-09-01T10:00:00Z", name="Amy Birch", unavailable=[date_label(DATES[0])],
                 link_type=LINK_SAME, partner="Carl Dent"),
        response("2026-09-02T10:00:00Z"),  # nothing answered: skipped
        response("2026-09-03T10:00:00Z", name=NAME_NOT_LISTED),  # no typed name: skipped
        response("2026-09-04T10:00:00Z", name="amy birch ", unavailable=["Sunday 1 January 2099"]),
        # Said yes but named nobody, or named someone but said no: no link.
        response("2026-09-06T10:00:00Z", name="Carl Dent", link_type=LINK_SAME),
        response("2026-09-07T10:00:00Z", name="Zoe Ash", link_type=LINK_NO, partner="Amy Birch"),
    ]
    u = responses_to_unavailability(form_info(), responses, ["Amy Birch", "Carl Dent", "Zoe Ash"])
    assert [p.name for p in u.person_rows] == ["Amy Birch", "Carl Dent", "Zoe Ash"]
    amy = u.responses["amy birch"]
    assert amy.unavailable == {DATES[1]} and amy.linked_with is None
    assert u.responses["carl dent"].link_type is None
    assert u.responses["zoe ash"].linked_with is None


def test_unavailability_from_form_round_trips_through_csv(tmp_path):
    responses = [response("2026-09-02T10:00:00Z", name="Amy Birch", unavailable=[date_label(DATES[0])],
                          link_type=LINK_SAME, partner="Carl Dent")]
    u = responses_to_unavailability(form_info(), responses, ["Amy Birch", "Carl Dent"])
    path = tmp_path / "u.csv"
    path.write_bytes(csv_bytes(unavailability_rows(u)))
    back = read_unavailability(path)
    assert [rd.date for rd in back.dates] == DATES
    assert path.read_text().splitlines()[1] == "DATE,2026-10-04,,,,,"
    amy = back.responses["amy birch"]
    assert (amy.unavailable, amy.linked_with, amy.link_type) == ({DATES[0]}, "Carl Dent", LinkType.SAME)


# ----- settings and client file -----


def test_settings_round_trip(tmp_path):
    s = Settings(tmp_path / gform.SETTINGS_NAME)
    assert s.token is None and s.form is None
    s.set_login({"refresh_token": "r", "client_id": "c"}, "me@example.com")
    s.set_form(form_info())
    again = Settings(tmp_path / gform.SETTINGS_NAME)
    assert again.token == {"refresh_token": "r", "client_id": "c"}
    assert again.account == "me@example.com"
    assert again.form == form_info()
    again.set_login(None)
    assert Settings(tmp_path / gform.SETTINGS_NAME).token is None
    assert Settings(tmp_path / gform.SETTINGS_NAME).form == form_info()  # the form survives sign-out


def test_settings_tolerate_a_broken_file(tmp_path):
    (tmp_path / gform.SETTINGS_NAME).write_text("{not json")
    assert Settings(tmp_path / gform.SETTINGS_NAME).data == {}


def test_client_file_is_found_or_explained(tmp_path):
    with pytest.raises(GoogleError, match="No Google OAuth client file"):
        find_client_file(tmp_path)
    (tmp_path / "client_secret_1.apps.googleusercontent.com.json").write_text("{}")
    assert find_client_file(tmp_path).name.startswith("client_secret_1")
    (tmp_path / "client_secret_2.json").write_text("{}")
    with pytest.raises(GoogleError, match="Several"):
        find_client_file(tmp_path)
    (tmp_path / "google_client.json").write_text("{}")
    assert find_client_file(tmp_path).name == "google_client.json"


def test_email_from_id_token():
    import base64

    payload = base64.urlsafe_b64encode(json.dumps({"email": "me@example.com"}).encode()).decode().rstrip("=")
    assert gform.email_from_id_token(f"h.{payload}.s") == "me@example.com"
    assert gform.email_from_id_token(None) == ""


# ----- GoogleForms with a fake service -----


def signed_in(tmp_path, service) -> GoogleForms:
    g = GoogleForms(folder=tmp_path, service_factory=lambda creds: service)
    g.settings.set_login({"refresh_token": "r", "client_id": "c", "client_secret": "s",
                          "token_uri": "https://oauth2.googleapis.com/token"}, "me@example.com")
    return g


def test_google_forms_needs_sign_in(tmp_path):
    g = GoogleForms(folder=tmp_path, service_factory=lambda creds: FakeForms())
    with pytest.raises(GoogleError, match="Sign in"):
        g.create_form("T", DATES, [])
    with pytest.raises(GoogleError, match="no form"):
        g.fetch_unavailability()


def test_google_forms_creates_remembers_and_fetches(tmp_path):
    service = FakeForms(pages=[{"responses": [response("2026-09-02T10:00:00Z", name="amy birch")]}])
    g = signed_in(tmp_path, service)
    g.create_form("Autumn", DATES, ["Amy Birch"])
    assert GoogleForms(folder=tmp_path).form.form_id == "F1"  # remembered for a later session
    u, n = g.fetch_unavailability(["Amy Birch"])
    assert n == 1 and [p.name for p in u.person_rows] == ["Amy Birch"]
    g.forget_form()
    assert GoogleForms(folder=tmp_path).form is None


def test_google_errors_are_reported_plainly(tmp_path):
    class Broken(FakeForms):
        def list(self, **kwargs):
            raise RuntimeError("HTTP 403 forbidden")

    g = signed_in(tmp_path, Broken())
    g.settings.set_form(form_info())
    with pytest.raises(GoogleError, match="403"):
        g.fetch_unavailability()


def test_missing_permission_is_explained(tmp_path):
    class NoScope(FakeForms):
        def list(self, **kwargs):
            raise RuntimeError("HttpError 403 'reason': 'ACCESS_TOKEN_SCOPE_INSUFFICIENT'")

    g = signed_in(tmp_path, NoScope())
    g.settings.set_form(form_info())
    with pytest.raises(GoogleError, match="Sign out.*tick it"):
        g.fetch_unavailability()


@pytest.mark.parametrize("granted, ok", [
    (None, True),  # Google lists them only when they differ from those asked for
    (gform.SCOPES, True),
    (" ".join(gform.SCOPES), True),
    (gform.SCOPES[:2], False),  # the Drive box was left empty
])
def test_sign_in_needs_drive_permission(tmp_path, monkeypatch, granted, ok):
    from google.oauth2.credentials import Credentials
    from google_auth_oauthlib.flow import InstalledAppFlow

    creds = Credentials("t", refresh_token="r", client_id="c", client_secret="s", scopes=gform.SCOPES,
                        token_uri="https://oauth2.googleapis.com/token", granted_scopes=granted)
    (tmp_path / "google_client.json").write_text(json.dumps({"installed": {
        "client_id": "c", "client_secret": "s", "auth_uri": "https://example.com/a",
        "token_uri": "https://example.com/t"}}))
    monkeypatch.setattr(InstalledAppFlow, "run_local_server", lambda self, **kwargs: creds)
    g = GoogleForms(folder=tmp_path)
    if ok:
        g.sign_in()
    else:
        with pytest.raises(GoogleError, match="tick it"):
            g.sign_in()
    assert g.signed_in is ok


def test_session_loads_form_data_as_unsaved_unavailability():
    s = Session()
    for kind in (TEMPLATE, TEAMS, UNAVAILABILITY):
        s.load(kind, path=EXAMPLE / f"{kind}.csv")
    names = s.person_names()
    dates = [rd.date for rd in s.unavailability.dates]
    form = FormInfo("F1", "", "T", dates, dict(QIDS))
    u = responses_to_unavailability(form, [response("2026-09-02T10:00:00Z", name=names[0])], names,
                                    s.week_types_by_date())
    s.use_unavailability(u)
    assert UNAVAILABILITY in s.edited
    assert s.problem is not None
    assert list(s.unavailability.responses) == [names[0].casefold()]


# ----- the Rota tab -----


def run_page(session: Session, google: GoogleForms, script):
    async def main():
        async with user_simulation(lambda: RotaApp(session, google).build()) as user:
            await user.open("/")
            await script(user)

    asyncio.run(main())


def test_rota_tab_shows_sign_in_and_create_form(tmp_path):
    g = GoogleForms(folder=tmp_path, service_factory=lambda creds: FakeForms())

    async def script(user):
        await user.should_see(marker="create-form")
        await user.should_see(marker="google-sign-in")
        await user.should_see("Not signed in to Google")
        await user.should_not_see(marker="get-unavailability")

    run_page(Session(), g, script)


def test_rota_tab_creates_form_and_gets_data(tmp_path):
    session = Session()
    for kind in (TEMPLATE, TEAMS, UNAVAILABILITY):
        session.load(kind, path=EXAMPLE / f"{kind}.csv")
    first_name = session.person_names()[0]
    service = FakeForms()
    g = signed_in(tmp_path, service)

    async def script(user):
        await user.should_see("Signed in to Google as me@example.com")
        user.find(marker="create-form").click()
        await user.should_see(marker="form-create")
        user.find(marker="form-create").click()
        await user.should_see(marker="form-share-link", retries=100)
        assert g.form is not None and g.form.dates == sorted(rd.date for rd in session.unavailability.dates)
        service.pages.append({"responses": [response("2026-09-02T10:00:00Z", name=first_name)]})
        user.find(marker="get-unavailability").click()
        await user.should_see(marker="unsaved-unavailability", retries=100)
        assert list(session.unavailability.responses) == [first_name.casefold()]

    run_page(session, g, script)
