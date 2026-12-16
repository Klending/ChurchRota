"""Opening and saving files in Google Drive, with a fake Drive API service (no network)."""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

import pytest
from nicegui.testing.user_simulation import user_simulation

from churchrota import gdrive
from churchrota.gdrive import CSV_MIMES, FOLDER_MIME, DriveChanged, DriveFile, DriveFolder
from churchrota.gform import NO_DRIVE_ACCESS, GoogleError, GoogleForms
from churchrota.gui.app import RotaApp
from churchrota.gui.state import TEAMS, TEMPLATE, Session

from conftest import EXAMPLE

TEMPLATE_CSV = (EXAMPLE / "template.csv").read_bytes()


class FakeRequest:
    def __init__(self, result):
        self.result = result

    def execute(self):
        return self.result


class FakeDrive:
    """Like googleapiclient's Drive v3 ``service``: files and folders by ID."""

    def __init__(self):
        self.files_ = {}  # id -> meta (with "content" for files)
        self.calls = []
        self.error = None
        self.n = 0

    def add(self, name, content=b"", mime="text/csv", folder="FOLDER"):
        self.n += 1
        fid = f"id{self.n}"
        self.files_[fid] = {"id": fid, "name": name, "mimeType": mime, "modifiedTime": f"t{self.n}",
                            "parents": [folder], "content": content}
        return fid

    def files(self):
        return self

    def _meta(self, fid):
        return {k: v for k, v in self.files_[fid].items() if k != "content"}

    def get(self, fileId, fields=None, supportsAllDrives=False):
        assert supportsAllDrives
        self.calls.append(("get", fileId))
        if self.error:
            raise self.error
        return FakeRequest(self._meta(fileId))

    def get_media(self, fileId, supportsAllDrives=False):
        assert supportsAllDrives
        return FakeRequest(self.files_[fileId]["content"])

    def touch(self, fid, content):
        self.n += 1
        self.files_[fid].update(content=content, modifiedTime=f"t{self.n}")

    def update(self, fileId, media_body, fields=None, supportsAllDrives=False):
        assert supportsAllDrives
        self.calls.append(("update", fileId))
        self.touch(fileId, media_body.getbytes(0, media_body.size()))
        return FakeRequest(self._meta(fileId))

    def create(self, body, media_body, fields=None, supportsAllDrives=False):
        assert supportsAllDrives and body["mimeType"] == "text/csv"
        self.calls.append(("create", body["name"]))
        fid = self.add(body["name"], media_body.getbytes(0, media_body.size()), folder=body["parents"][0])
        return FakeRequest(self._meta(fid))


def test_download_update_and_create():
    service = FakeDrive()
    fid = service.add("template.csv", b"a,b\n")
    content, file = gdrive.download(service, fid)
    assert content == b"a,b\n" and file == DriveFile(fid, "template.csv", "t1", "FOLDER")
    assert file.url == f"https://drive.google.com/file/d/{fid}/view"
    saved = gdrive.update(service, file, b"c,d\n")
    assert service.files_[fid]["content"] == b"c,d\n" and saved.modified != file.modified
    new = gdrive.create(service, "rota.csv", "F2", b"x\n")
    assert new.folder_id == "F2" and service.files_[new.file_id]["content"] == b"x\n"


def test_update_refuses_to_overwrite_a_file_changed_since_it_was_read():
    service = FakeDrive()
    fid = service.add("teams.csv", b"old\n")
    _, file = gdrive.download(service, fid)
    service.touch(fid, b"theirs\n")  # someone else saves it
    with pytest.raises(DriveChanged, match="teams.csv was changed in Google Drive"):
        gdrive.update(service, file, b"mine\n")
    assert service.files_[fid]["content"] == b"theirs\n"
    gdrive.update(service, file, b"mine\n", force=True)
    assert service.files_[fid]["content"] == b"mine\n"


def test_folder_info_checks_it_is_a_folder():
    service = FakeDrive()
    folder = service.add("Rota files", mime=FOLDER_MIME)
    assert gdrive.folder_info(service, folder) == DriveFolder(folder, "Rota files")
    with pytest.raises(ValueError, match="isn't a folder"):
        gdrive.folder_info(service, service.add("x.csv"))


# ----- GoogleForms -----


def signed_in(tmp_path, service, picks=None) -> tuple[GoogleForms, list]:
    """Signed in, with a fake picker returning the next of ``picks`` (and recording what it was asked for)."""
    (tmp_path / "google_client.json").write_text("{}")
    asked, picks = [], list(picks or [])
    g = GoogleForms(folder=tmp_path, service_factory=lambda c: None, drive_factory=lambda c: service,
                    picker=lambda path, mime: asked.append(mime) or [picks.pop(0)])
    g.settings.set_login({"refresh_token": "r", "client_id": "c", "client_secret": "s",
                          "token_uri": "https://oauth2.googleapis.com/token"}, "me@example.com")
    return g, asked


def test_google_forms_opens_saves_and_remembers_the_folder(tmp_path):
    service = FakeDrive()
    fid = service.add("template.csv", b"t\n")
    folder = service.add("Rota files", mime=FOLDER_MIME)
    g, asked = signed_in(tmp_path, service, [fid, folder])
    content, file = g.open_from_drive()
    assert content == b"t\n" and asked == [CSV_MIMES]
    service.touch(fid, b"theirs\n")
    with pytest.raises(DriveChanged):  # passes through, so the GUI can ask
        g.save_to_drive(file, b"mine\n")
    assert g.drive_folder is None
    picked = g.pick_drive_folder()
    assert asked[-1] == FOLDER_MIME and GoogleForms(folder=tmp_path).drive_folder == picked
    new = g.save_new_to_drive("rota.csv", b"r\n", picked)
    assert new.folder_id == folder and new.name == "rota.csv"


def test_a_drive_file_the_app_cant_open_gets_a_plain_message(tmp_path):
    class HttpError(Exception):
        resp = SimpleNamespace(status=404)

    service = FakeDrive()
    service.error = HttpError("File not found")
    g, _ = signed_in(tmp_path, service, ["gone"])
    with pytest.raises(GoogleError) as err:
        g.open_from_drive()
    assert str(err.value) == NO_DRIVE_ACCESS


# ----- Session -----


def test_session_remembers_the_drive_file_instead_of_a_path(tmp_path):
    s = Session()
    s.load(TEMPLATE, path=EXAMPLE / "template.csv")
    assert TEMPLATE in s.paths
    file = DriveFile("id1", "our template.csv", "t1")
    s.load(TEMPLATE, data=TEMPLATE_CSV, name=file.name, drive=file)
    assert s.drive[TEMPLATE] == file and TEMPLATE not in s.paths
    assert s.file_name(TEMPLATE) == "our template.csv"
    s.saved_to(TEMPLATE, tmp_path / "t.csv")  # Save as to disk: the path wins from now on
    assert TEMPLATE not in s.drive and s.paths[TEMPLATE] == (tmp_path / "t.csv").resolve()
    s.saved_to(TEMPLATE, None, file)
    assert s.drive[TEMPLATE] == file and TEMPLATE not in s.paths
    s.new_template()
    assert TEMPLATE not in s.drive


# ----- the GUI -----


def run_page(session: Session, google: GoogleForms, script):
    async def main():
        async with user_simulation(lambda: RotaApp(session, google).build()) as user:
            await user.open("/")
            await script(user)

    asyncio.run(main())


def test_open_from_drive_edit_and_save_back_asking_if_someone_else_changed_it(tmp_path):
    service = FakeDrive()
    fid = service.add("Our template.csv", TEMPLATE_CSV)
    g, _ = signed_in(tmp_path, service, [fid])
    session = Session()

    async def script(user):
        await user.should_see(marker="header-account")
        user.find(marker=f"drive-open-{TEMPLATE}").click()
        await user.should_see(marker=f"drive-link-{TEMPLATE}", retries=100)
        assert session.drive[TEMPLATE].file_id == fid and session.template is not None
        session.edited.add(TEMPLATE)
        service.touch(fid, b"record_type,team\n")  # a colleague saves it meanwhile
        user.find(marker=f"save-{TEMPLATE}").click()
        await user.should_see("Replace it with your version?", retries=100)
        assert service.files_[fid]["content"] == b"record_type,team\n"
        user.find(marker="confirm").click()
        await user.should_see(f"Saved Our template.csv in Google Drive", retries=100)
        assert service.files_[fid]["content"] == session.csv_to_save(TEMPLATE)
        assert TEMPLATE not in session.edited

    run_page(session, g, script)


def test_save_to_drive_picks_a_folder_once_then_offers_it_again(tmp_path):
    service = FakeDrive()
    folder = service.add("Rota files", mime=FOLDER_MIME)
    g, asked = signed_in(tmp_path, service, [folder])
    session = Session()
    session.load(TEAMS, (EXAMPLE / "teams.csv").read_bytes(), "teams.csv")

    async def script(user):
        user.find("Teams").click()
        user.find(marker=f"save-drive-{TEAMS}").click()
        await user.should_see(marker="drive-save-go")
        user.find(marker="drive-name").clear().type("team list")
        user.find(marker="drive-save-go").click()
        await user.should_see('Saved team list.csv in "Rota files"', retries=100)
        assert asked == [FOLDER_MIME] and session.drive[TEAMS].name == "team list.csv"
        user.find(marker=f"save-drive-{TEAMS}").click()
        await user.should_see('In the folder "Rota files"')

    run_page(session, g, script)
