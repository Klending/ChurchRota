"""The Google Form for collecting unavailability (stage 7).

Creates the form with the Google Forms API, remembers it in a local settings
file, and turns its responses into an ``Unavailability`` (the same data as
``unavailability.csv``). No front end is imported here: the GUI calls
``GoogleForms``.

The pure parts (``form_requests``, ``responses_to_unavailability``,
``Settings``, ``find_client_file``) don't touch the network. The rest takes
a Forms API service object, which tests replace with a fake.

Sign-in uses the OAuth "installed app" flow: the user's browser opens
Google's sign-in page, which redirects back to a short-lived local server.
The scope is ``drive.file``, which lets the app use only the forms it
created itself; ``openid`` and ``userinfo.email`` just show who is signed in.
"""

from __future__ import annotations

import base64
import json
import os
from dataclasses import asdict, dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any, Callable

from .gdrive import CSV_MIMES, FOLDER_MIME, DriveChanged, DriveFile, DriveFolder
from .gdrive import create as drive_create
from .gdrive import download as drive_download
from .gdrive import folder_info
from .gdrive import update as drive_update
from .gsheets import SheetError, SheetInfo
from .gsheets import export as export_sheet
from .gsheets import spreadsheet_tabs
from .models import LinkType, Response, RotaDate, Unavailability, norm
from .paths import client_file_dirs, settings_dir

DRIVE_SCOPE = "https://www.googleapis.com/auth/drive.file"
SCOPES = [
    "openid",
    "https://www.googleapis.com/auth/userinfo.email",
    DRIVE_SCOPE,
]
# Google's consent screen may show a tick box for Drive access, which people can leave empty.
DRIVE_BOX = "\"See, edit, create and delete only the specific Google Drive files you use with this app\""
REMOVE_ACCESS = ("If that doesn't help, remove Church Rota at https://myaccount.google.com/permissions and sign in "
                 "again.")
NO_SHEET_ACCESS = ("Church Rota can't open that spreadsheet. It may have been deleted, or you may be signed in to a "
                   "different Google account. Choose it again in Google Drive, or export to a new spreadsheet.")
NO_DRIVE_ACCESS = ("Church Rota can't open that file in Google Drive. It may have been deleted or moved somewhere you "
                   "can't reach, or you may be signed in to a different Google account. Choose it again.")
NO_FORM_ACCESS = ("Church Rota can't open that form. Ask whoever made it to add you as a collaborator (in Google "
                  "Forms: the three dots, then Add collaborators), then choose it again.")
SETTINGS_NAME = ".rota_settings.json"
CLIENT_NAME = "google_client.json"

# Choices offered on the form. Responses are matched against these exact texts.
NAME_NOT_LISTED = "My name isn't listed (type it below)"
PARTNER_NOT_LISTED = "Not listed (type their name below)"
LINK_NO = "No"
LINK_SAME = "Yes, on the same weeks as them"
LINK_OPPOSITE = "Yes, on different weeks from them"
LINK_CHOICES = {LINK_SAME: LinkType.SAME, LINK_OPPOSITE: LinkType.OPPOSITE}

# The questions, in form order. Their Google question IDs are saved with the form.
QUESTIONS = ("name", "name_other", "unavailable", "link_type", "partner", "partner_other")


class GoogleError(Exception):
    """Something to tell the user about Google sign-in or the form."""


def find_client_file(folders: Path | list[Path]) -> Path:
    """The OAuth client file: ``google_client.json`` or a single ``client_secret*.json``.

    ``folders`` is one folder or several, searched in order; the first that has a file wins.
    """
    folders = [Path(folders)] if isinstance(folders, (str, Path)) else [Path(f) for f in folders]
    for folder in folders:
        named = folder / CLIENT_NAME
        if named.is_file():
            return named
        found = sorted(folder.glob("client_secret*.json"))
        if len(found) == 1:
            return found[0]
        if found:
            raise GoogleError(f"Several client_secret*.json files in {folder}: keep one, or rename the one to "
                              f"use to {CLIENT_NAME}.")
    where = folders[0] if folders else Path(".")
    raise GoogleError(
        f"No Google OAuth client file found in {where}. Download the Desktop-app client JSON "
        f"from Google Cloud into that folder (see 'Google Form setup' in README.md), "
        f"or name it {CLIENT_NAME}.")


def date_label(d: date) -> str:
    """How a rota date appears on the form, e.g. 'Sunday 4 October 2026'."""
    return f"{d.strftime('%A')} {d.day} {d.strftime('%B %Y')}"


# ----- the form -----


@dataclass
class FormInfo:
    """A form the app created, as remembered in the settings file."""

    form_id: str
    responder_uri: str
    title: str
    dates: list[date]
    questions: dict[str, str]  # QUESTIONS key -> Google question ID
    created: str = ""  # ISO timestamp

    @property
    def edit_uri(self) -> str:
        return f"https://docs.google.com/forms/d/{self.form_id}/edit"

    @property
    def responses_uri(self) -> str:
        return f"https://docs.google.com/forms/d/{self.form_id}/edit#responses"

    def to_json(self) -> dict:
        data = asdict(self)
        data["dates"] = [d.isoformat() for d in self.dates]
        return data

    @classmethod
    def from_json(cls, data: dict) -> FormInfo:
        return cls(form_id=data["form_id"], responder_uri=data.get("responder_uri", ""),
                   title=data.get("title", ""), dates=[date.fromisoformat(d) for d in data["dates"]],
                   questions=dict(data.get("questions", {})), created=data.get("created", ""))


def _choice(title: str, kind: str, options: list[str], required: bool = False, description: str = "") -> dict:
    item: dict[str, Any] = {"title": title, "questionItem": {"question": {
        "required": required, "choiceQuestion": {"type": kind, "options": [{"value": o} for o in options]}}}}
    if description:
        item["description"] = description
    return item


def _text(title: str, description: str = "") -> dict:
    item: dict[str, Any] = {"title": title, "questionItem": {"question": {"required": False, "textQuestion": {}}}}
    if description:
        item["description"] = description
    return item


def form_items(dates: list[date], names: list[str]) -> list[dict]:
    """The form's questions, one per ``QUESTIONS`` key, in that order."""
    unique: dict[str, str] = {}
    for n in names:
        n = " ".join(n.split())
        if n:
            unique.setdefault(norm(n), n)  # the first spelling wins
    names = sorted(unique.values(), key=str.casefold)
    return [
        _choice("Your name", "DROP_DOWN", names + [NAME_NOT_LISTED], required=True),
        _text("Your name, if it isn't in the list above"),
        _choice("Which Sundays can't you serve?", "CHECKBOX", [date_label(d) for d in dates],
                description="Tick every date you're away or can't help. Leave them all blank if you're "
                            "free every week."),
        _choice("Would you like to be on the rota with someone else?", "RADIO",
                [LINK_NO, LINK_SAME, LINK_OPPOSITE],
                description="For example a family member, or someone you share childcare with."),
        _choice("Who?", "DROP_DOWN", names + [PARTNER_NOT_LISTED],
                description="Only if you answered yes above."),
        _text("Their name, if it isn't in the list above"),
    ]


def form_requests(dates: list[date], names: list[str], description: str = "") -> list[dict]:
    """The ``forms.batchUpdate`` requests that add the questions (and the description) to a new form."""
    if not dates:
        raise GoogleError("Choose at least one rota date for the form.")
    requests: list[dict] = [{"createItem": {"item": item, "location": {"index": i}}}
                            for i, item in enumerate(form_items(dates, names))]
    if description:
        requests.append({"updateFormInfo": {"info": {"description": description}, "updateMask": "description"}})
    return requests


def default_description(dates: list[date]) -> str:
    return (f"Please let us know which Sundays you can't serve between {date_label(min(dates))} and "
            f"{date_label(max(dates))}. If you send it more than once, your last answer counts.")


def create_form(service, title: str, dates: list[date], names: list[str]) -> FormInfo:
    """Create, fill and publish the form. ``service`` is a Forms API v1 service."""
    dates = sorted(set(dates))
    requests = form_requests(dates, names, default_description(dates) if dates else "")
    forms = service.forms()
    created = forms.create(body={"info": {"title": title, "documentTitle": title}}).execute()
    form_id = created["formId"]
    result = forms.batchUpdate(formId=form_id, body={"requests": requests}).execute()
    replies = result.get("replies", [])
    questions = {}
    for key, reply in zip(QUESTIONS, replies):
        ids = reply.get("createItem", {}).get("questionId", [])
        if not ids:
            raise GoogleError("Google didn't return the form's question IDs.")
        questions[key] = ids[0]
    # Forms made through the API start unpublished (Google's change of 2026), so publish it.
    forms.setPublishSettings(formId=form_id, body={
        "publishSettings": {"publishState": {"isPublished": True, "isAcceptingResponses": True}},
        "updateMask": "publishState"}).execute()
    responder = created.get("responderUri") or f"https://docs.google.com/forms/d/{form_id}/viewform"
    return FormInfo(form_id=form_id, responder_uri=responder, title=title, dates=dates, questions=questions,
                    created=datetime.now().isoformat(timespec="seconds"))


def fetch_responses(service, form_id: str) -> list[dict]:
    """Every response to the form (following ``nextPageToken``)."""
    responses: list[dict] = []
    token = None
    while True:
        kwargs = {"formId": form_id, "pageSize": 5000}
        if token:
            kwargs["pageToken"] = token
        page = service.forms().responses().list(**kwargs).execute()
        responses += page.get("responses", [])
        token = page.get("nextPageToken")
        if not token:
            return responses


def parse_date_label(label: str) -> date | None:
    """The date in a form label like 'Sunday 4 October 2026' (``date_label``'s inverse), or None."""
    try:
        return datetime.strptime(" ".join(label.split()[1:]), "%d %B %Y").date()
    except ValueError:
        return None


def form_info_from_form(form: dict) -> FormInfo:
    """A Church Rota form's details, worked out from Google's copy of it (``forms.get``).

    For a form someone else made, whose details aren't in this app's settings. Questions are matched
    by their titles as Church Rota writes them, or else by their order; the dates come from the
    Sundays question's choices. Raises ``GoogleError`` if it doesn't look like a Church Rota form.
    """
    questions = []  # (title, question ID, choice options or None), in form order
    for item in form.get("items", []):
        q = item.get("questionItem", {}).get("question", {})
        if q.get("questionId"):
            options = q.get("choiceQuestion", {}).get("options")
            questions.append((norm(item.get("title", "")),
                              q["questionId"], [o.get("value", "") for o in options] if options is not None else None))
    titles = {norm(item["title"]): key for key, item in zip(QUESTIONS, form_items([date.today()], []))}
    found = {titles[t]: (qid, options) for t, qid, options in questions if t in titles}
    if not {"name", "unavailable"} <= found.keys() and len(questions) == len(QUESTIONS):
        found = {key: (qid, options) for key, (_, qid, options) in zip(QUESTIONS, questions)}
    dates = sorted({d for d in map(parse_date_label, (found.get("unavailable", (None, None))[1] or [])) if d})
    if "name" not in found or not dates:
        raise GoogleError("That form doesn't look like one Church Rota made: it needs the questions \"Your name\" "
                          "and \"Which Sundays can't you serve?\" with dates such as \"Sunday 4 October 2026\".")
    form_id = form["formId"]
    info = form.get("info", {})
    return FormInfo(form_id=form_id, title=info.get("title") or info.get("documentTitle") or "Unavailability form",
                    responder_uri=form.get("responderUri") or f"https://docs.google.com/forms/d/{form_id}/viewform",
                    dates=dates, questions={key: qid for key, (qid, _) in found.items()})


# ----- turning responses into unavailability data -----


def _answers(response: dict, question_id: str | None) -> list[str]:
    if not question_id:
        return []
    answer = response.get("answers", {}).get(question_id, {})
    return [a.get("value", "").strip() for a in answer.get("textAnswers", {}).get("answers", [])
            if a.get("value", "").strip()]


def _first(response: dict, question_id: str | None) -> str:
    values = _answers(response, question_id)
    return values[0] if values else ""


def _person(chosen: str, typed: str, not_listed: str, known: dict[str, str]) -> str:
    """The name given: the list choice, or the typed name if 'not listed' (or nothing) was chosen.

    A typed name that matches someone on the teams list (ignoring case and
    spacing) becomes their name as the teams list spells it.
    """
    name = typed if (chosen == not_listed or not chosen) else chosen
    name = " ".join(name.split())
    return known.get(norm(name), name)


def responses_to_unavailability(form: FormInfo, responses: list[dict], known_names: list[str] = (),
                                week_types: dict[date, str] | None = None) -> Unavailability:
    """The unavailability data from the form's responses.

    One DATE row per form date (week type from ``week_types``, else empty) and
    one PERSON row per person. If someone answered more than once, their
    latest response wins. Responses with no name are skipped. A link is kept
    only if the person said yes and named someone.
    """
    q = form.questions
    known = {norm(" ".join(n.split())): " ".join(n.split()) for n in known_names}
    labels = {date_label(d): d for d in form.dates}
    week_types = week_types or {}

    def when(r: dict) -> str:
        return r.get("lastSubmittedTime") or r.get("createTime") or ""

    latest: dict[str, Response] = {}
    for r in sorted(responses, key=when):
        name = _person(_first(r, q.get("name")), _first(r, q.get("name_other")), NAME_NOT_LISTED, known)
        if not name:
            continue
        unavailable = {labels[v] for v in _answers(r, q.get("unavailable")) if v in labels}
        link_type = LINK_CHOICES.get(_first(r, q.get("link_type")))
        partner = None
        if link_type is not None:
            partner = _person(_first(r, q.get("partner")), _first(r, q.get("partner_other")),
                              PARTNER_NOT_LISTED, known) or None
            if partner is None:
                link_type = None
        key = norm(name)
        latest.pop(key, None)  # re-insert, so people are in order of their latest answer
        latest[key] = Response(name=name, unavailable=unavailable, linked_with=partner, link_type=link_type)
    people = list(latest.values())
    dates = [RotaDate(d, week_types.get(d) or None) for d in form.dates]
    return Unavailability(dates=dates, responses={norm(p.name): p for p in people}, person_rows=people)


# ----- the settings file -----


class Settings:
    """The local settings file: the Google sign-in token and the current form.

    It holds a refresh token, so it is git-ignored and readable only by its owner.
    """

    def __init__(self, path: Path):
        self.path = Path(path)
        self.data: dict = {}
        if self.path.is_file():
            try:
                self.data = json.loads(self.path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                self.data = {}

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(self.path.name + ".tmp")
        tmp.write_text(json.dumps(self.data, indent=2), encoding="utf-8")
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        os.replace(tmp, self.path)

    @property
    def token(self) -> dict | None:
        return self.data.get("token")

    @property
    def account(self) -> str:
        return self.data.get("account", "")

    @property
    def sheet(self) -> SheetInfo | None:
        data = self.data.get("sheet")
        if not data:
            return None
        try:
            return SheetInfo.from_json(data)
        except (KeyError, TypeError):
            return None

    @property
    def drive_folder(self) -> DriveFolder | None:
        data = self.data.get("drive_folder")
        try:
            return DriveFolder.from_json(data) if data else None
        except (KeyError, TypeError):
            return None

    def set_drive_folder(self, folder: DriveFolder | None) -> None:
        if folder is None:
            self.data.pop("drive_folder", None)
        else:
            self.data["drive_folder"] = folder.to_json()
        self.save()

    def set_sheet(self, sheet: SheetInfo | None) -> None:
        if sheet is None:
            self.data.pop("sheet", None)
        else:
            self.data["sheet"] = sheet.to_json()
        self.save()

    @property
    def form(self) -> FormInfo | None:
        data = self.data.get("form")
        if not data:
            return None
        try:
            return FormInfo.from_json(data)
        except (KeyError, ValueError, TypeError):
            return None

    def set_login(self, token: dict | None, account: str = "") -> None:
        if token is None:
            self.data.pop("token", None)
            self.data.pop("account", None)
        else:
            self.data["token"], self.data["account"] = token, account
        self.save()

    def set_form(self, form: FormInfo | None) -> None:
        if form is None:
            self.data.pop("form", None)
        else:
            self.data["form"] = form.to_json()
        self.save()


def email_from_id_token(id_token: str | None) -> str:
    """The email in an OpenID token (straight from Google, so not re-verified here)."""
    try:
        payload = id_token.split(".")[1]
        payload += "=" * (-len(payload) % 4)
        return json.loads(base64.urlsafe_b64decode(payload)).get("email", "")
    except (AttributeError, IndexError, ValueError):
        return ""


def drive_granted(credentials) -> bool:
    """Whether the user allowed Drive access. With no list, all the requested scopes were granted."""
    granted = getattr(credentials, "granted_scopes", None)
    if granted is None:
        return True
    return DRIVE_SCOPE in (granted.split() if isinstance(granted, str) else granted)


def _build_service(credentials):
    from googleapiclient.discovery import build

    return build("forms", "v1", credentials=credentials, cache_discovery=False)


PICKER_DONE = "Done. You can close this tab and go back to Church Rota."
PICKER_CANCELLED = "Nothing was chosen. You can close this tab and go back to Church Rota."
SPREADSHEET_MIME = "application/vnd.google-apps.spreadsheet"
FORM_MIME = "application/vnd.google-apps.form"


def picker_reply(query: str, state: str, what: str = "spreadsheet") -> list[str]:
    """The file IDs in the picker's redirect (its query string). Raises ``GoogleError`` if none were chosen."""
    from urllib.parse import parse_qs

    q = {k: v[0] for k, v in parse_qs(query).items()}
    if q.get("state") != state:
        raise GoogleError("Google's reply didn't match the request, so it was ignored. Try again.")
    if "error" in q:
        raise GoogleError(f"No {what} was chosen." if q["error"] == "access_denied"
                          else f"Google's file picker returned an error: {q['error']}")
    picked = [i for i in q.get("picked_file_ids", "").split(",") if i]
    if not picked:
        raise GoogleError(f"No {what} was chosen.")
    return picked


def run_picker(client_file: Path, mimetypes: str = SPREADSHEET_MIME, timeout: float = 300,
               open_browser: Callable[[str], Any] | None = None) -> list[str]:
    """Open Google's file picker (for desktop apps) in the user's browser and return the chosen file IDs.

    ``mimetypes`` (comma-separated) limits what it shows: spreadsheets by default, or ``FORM_MIME``.

    It's an OAuth request with only the ``drive.file`` scope plus ``trigger_onepick``. Picking a
    file gives this app access to it, which the saved sign-in can then use, so the token this flow
    gets is only fetched (to complete the grant) and thrown away. Blocks until the browser comes back.
    """
    import http.server
    import secrets
    import threading
    import webbrowser
    from urllib.parse import parse_qs, urlparse

    from google_auth_oauthlib.flow import Flow

    reply: dict[str, str] = {}
    done = threading.Event()

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802 - http.server's name
            query = urlparse(self.path).query
            if "state=" not in query:  # e.g. the browser asking for a favicon
                self.send_response(404)
                self.end_headers()
                return
            reply["query"] = query
            ok = "picked_file_ids=" in query
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(f"<p>{PICKER_DONE if ok else PICKER_CANCELLED}</p>".encode())
            done.set()

        def log_message(self, *args):
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    redirect = f"http://127.0.0.1:{server.server_address[1]}/"
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        os.environ.setdefault("OAUTHLIB_RELAX_TOKEN_SCOPE", "1")
        flow = Flow.from_client_secrets_file(str(client_file), [DRIVE_SCOPE], redirect_uri=redirect)
        state = secrets.token_urlsafe(16)
        url, _ = flow.authorization_url(state=state, access_type="offline", prompt="consent",
                                        trigger_onepick="true", mimetypes=mimetypes,
                                        **({"allow_folder_selection": "true"} if mimetypes == FOLDER_MIME else {}))
        (open_browser or webbrowser.open)(url)
        if not done.wait(timeout):
            raise GoogleError("Google's file picker wasn't finished in time. Try again.")
    finally:
        server.shutdown()
        server.server_close()
    what = {FORM_MIME: "form", FOLDER_MIME: "folder", SPREADSHEET_MIME: "spreadsheet"}.get(mimetypes, "file")
    picked = picker_reply(reply["query"], state, what)
    code = parse_qs(reply["query"]).get("code", [""])[0]
    if code:
        try:
            flow.fetch_token(code=code)
        except Exception:  # noqa: BLE001 - the file is usually granted anyway; the export will tell
            pass
    return picked


def _build_drive(credentials):
    from googleapiclient.discovery import build

    return build("drive", "v3", credentials=credentials, cache_discovery=False)


def _build_sheets(credentials):
    from googleapiclient.discovery import build

    return build("sheets", "v4", credentials=credentials, cache_discovery=False)


@dataclass
class GoogleForms:
    """Sign-in, the remembered form, fetching its responses, and exporting to Google Sheets.

    ``folder`` holds the settings file (default: ``paths.settings_dir()``). The client file is
    looked for in ``client_folders``: by default ``paths.client_file_dirs()``, or just ``folder``
    when a folder is given.
    """

    folder: Path | None = None
    service_factory: Callable[[Any], Any] = _build_service
    sheets_factory: Callable[[Any], Any] = _build_sheets
    drive_factory: Callable[[Any], Any] = _build_drive
    picker: Callable[[Path, str], list[str]] = run_picker
    client_folders: list[Path] | None = None

    def __post_init__(self) -> None:
        if self.folder is None:
            self.folder = settings_dir()
            if self.client_folders is None:
                self.client_folders = client_file_dirs()
        self.folder = Path(self.folder)
        if self.client_folders is None:
            self.client_folders = [self.folder]
        self.settings = Settings(self.folder / SETTINGS_NAME)

    @property
    def signed_in(self) -> bool:
        return self.settings.token is not None

    @property
    def account(self) -> str:
        return self.settings.account

    @property
    def form(self) -> FormInfo | None:
        return self.settings.form

    def client_file(self) -> Path:
        return find_client_file(self.client_folders)

    def sign_in(self) -> str:
        """Run Google's sign-in in the user's browser (blocks until done). Returns the account email."""
        from google_auth_oauthlib.flow import InstalledAppFlow

        os.environ.setdefault("OAUTHLIB_RELAX_TOKEN_SCOPE", "1")  # Google may list the scopes differently
        flow = InstalledAppFlow.from_client_secrets_file(str(self.client_file()), SCOPES)
        try:
            creds = flow.run_local_server(
                port=0, open_browser=True, timeout_seconds=300,
                prompt="consent",  # always offer the tick box, so a missed one can be put right
                success_message="Google sign-in finished. You can close this tab and go back to Church Rota.")
        except Exception as e:  # noqa: BLE001 - any failure here is reported to the user
            raise GoogleError(f"Google sign-in didn't finish: {e}") from e
        if not drive_granted(creds):
            raise GoogleError("Church Rota wasn't given permission to create forms, so you aren't signed in. Press "
                              f"Sign in with Google again and, if Google shows the box {DRIVE_BOX}, tick it. {REMOVE_ACCESS}")
        if not creds.refresh_token:
            raise GoogleError("Google didn't return a refresh token. Sign out of the app at "
                              "https://myaccount.google.com/permissions and try again.")
        account = email_from_id_token(getattr(creds, "id_token", None))
        self.settings.set_login(json.loads(creds.to_json()), account)
        return account

    def sign_out(self) -> None:
        """Forget the sign-in (the form stays remembered)."""
        self.settings.set_login(None)

    def _service(self, factory: Callable[[Any], Any] | None = None):
        if not self.signed_in:
            raise GoogleError("Sign in with Google first.")
        from google.oauth2.credentials import Credentials

        creds = Credentials.from_authorized_user_info(self.settings.token, SCOPES)
        return (factory or self.service_factory)(creds)

    def _call(self, action: Callable[[Any], Any], api: str = "forms", no_access: str | None = None):
        """Run ``action(service)``, turning Google's errors into ``GoogleError``.

        ``api`` picks the service: "forms", "sheets" or "drive". ``no_access`` is the message for a
        403 or 404 (Google's answer for a file the app can't open). ``DriveChanged`` passes through.
        """
        if no_access is None:
            no_access = {"sheets": NO_SHEET_ACCESS, "drive": NO_DRIVE_ACCESS}.get(api)
        service = self._service({"sheets": self.sheets_factory, "drive": self.drive_factory}.get(api))
        try:
            return action(service)
        except (GoogleError, DriveChanged):
            raise
        except (SheetError, ValueError) as e:  # our own checks, with messages for the user
            raise GoogleError(str(e)) from e
        except Exception as e:  # noqa: BLE001 - HttpError, RefreshError, network errors
            text = str(e)
            if "invalid_grant" in text or "RefreshError" in type(e).__name__:
                raise GoogleError("Your Google sign-in has expired or was withdrawn. Sign out and sign in "
                                  "again.") from e
            if "ACCESS_TOKEN_SCOPE_INSUFFICIENT" in text or "insufficient authentication scopes" in text:
                raise GoogleError("Church Rota wasn't given permission to use Google Forms when you signed in. Press "
                                  f"Sign out and sign in again and, if Google shows the box {DRIVE_BOX}, tick it. "
                                  f"{REMOVE_ACCESS}") from e
            if "SERVICE_DISABLED" in text or "has not been used in project" in text:
                name = {"sheets": "Sheets", "drive": "Drive"}.get(api, "Forms")
                raise GoogleError(f"The Google {name} API isn't switched on for this app's Google Cloud project. "
                                  "Turn it on (see 'Google Form setup' in README.md) and try again.") from e
            if no_access and getattr(getattr(e, "resp", None), "status", None) in (403, 404):
                raise GoogleError(no_access) from e
            raise GoogleError(f"Google returned an error: {text}") from e

    def create_form(self, title: str, dates: list[date], names: list[str]) -> FormInfo:
        """Create and publish a new form (blocks), and remember it in place of any earlier one."""
        if not dates:
            raise GoogleError("Choose at least one rota date for the form.")
        form = self._call(lambda service: create_form(service, title, dates, names))
        self.settings.set_form(form)
        return form

    def use_shared_form(self) -> FormInfo:
        """Let the user choose a Church Rota form in Google's file picker, for example one a colleague
        made and shared with them (blocks). It's remembered in place of any earlier form."""
        form_id = self._pick(FORM_MIME)
        got = self._call(lambda service: service.forms().get(formId=form_id).execute(), no_access=NO_FORM_ACCESS)
        form = form_info_from_form(got)
        self.settings.set_form(form)
        return form

    def forget_form(self) -> None:
        self.settings.set_form(None)

    def fetch_unavailability(self, known_names: list[str] = (),
                             week_types: dict[date, str] | None = None) -> tuple[Unavailability, int]:
        """The remembered form's responses as unavailability data, and the number of responses."""
        form = self.form
        if form is None:
            raise GoogleError("There's no form yet: create one first.")
        responses = self._call(lambda service: fetch_responses(service, form.form_id))
        return responses_to_unavailability(form, responses, known_names, week_types), len(responses)

    # ----- Google Sheets -----

    @property
    def sheet(self) -> SheetInfo | None:
        """The spreadsheet the rota was last exported to."""
        return self.settings.sheet

    def sheet_tabs(self, spreadsheet_id: str) -> tuple[str, list[str]]:
        """A spreadsheet's title and tab names (checks the app can open it)."""
        title, tabs = self._call(lambda service: spreadsheet_tabs(service, spreadsheet_id), api="sheets")
        return title, list(tabs)

    def _pick(self, mimetypes: str) -> str:
        """Run Google's file picker for one kind of file (blocks). Returns the first chosen ID."""
        if not self.signed_in:
            raise GoogleError("Sign in with Google first.")
        try:
            picked = self.picker(self.client_file(), mimetypes)
        except GoogleError:
            raise
        except Exception as e:  # noqa: BLE001 - network errors and the like
            raise GoogleError(f"Google's file picker didn't work: {e}") from e
        return picked[0]

    def pick_spreadsheet(self) -> str:
        """Let the user choose a spreadsheet in Google's file picker (blocks). Returns its ID."""
        return self._pick(SPREADSHEET_MIME)

    def export_rota(self, rota, unavailability, teams, spreadsheet_id: str | None = None,
                    title: str = "Church rota", week_types: dict[date, str] | None = None) -> tuple[SheetInfo, bool]:
        """Add the rota's tabs to a spreadsheet (a new one if no ID), and remember it for next time.

        Returns the spreadsheet and whether same-named tabs were replaced.
        """
        sheet, replaced = self._call(lambda service: export_sheet(
            service, rota, unavailability, teams, spreadsheet_id, title, week_types), api="sheets")
        self.settings.set_sheet(sheet)
        return sheet, replaced

    def forget_sheet(self) -> None:
        self.settings.set_sheet(None)

    # ----- files in Google Drive -----

    @property
    def drive_folder(self) -> DriveFolder | None:
        """The folder new files were last saved in."""
        return self.settings.drive_folder

    def open_from_drive(self) -> tuple[bytes, DriveFile]:
        """Let the user choose a CSV file in Google's file picker (blocks), and download it."""
        file_id = self._pick(CSV_MIMES)
        return self._call(lambda service: drive_download(service, file_id), api="drive")

    def save_to_drive(self, file: DriveFile, content: bytes, force: bool = False) -> DriveFile:
        """Overwrite a Drive file. Raises ``DriveChanged`` if it changed since it was read (unless ``force``)."""
        return self._call(lambda service: drive_update(service, file, content, force), api="drive")

    def pick_drive_folder(self) -> DriveFolder:
        """Let the user choose a folder in Google's file picker (blocks), and remember it."""
        folder_id = self._pick(FOLDER_MIME)
        folder = self._call(lambda service: folder_info(service, folder_id), api="drive")
        self.settings.set_drive_folder(folder)
        return folder

    def save_new_to_drive(self, name: str, content: bytes, folder: DriveFolder) -> DriveFile:
        """Save a new CSV file in a Drive folder."""
        return self._call(lambda service: drive_create(service, name, folder.folder_id, content), api="drive",
                          no_access=f"Church Rota can't save in the folder \"{folder.name}\" any more. Choose a "
                                    "folder again.")
