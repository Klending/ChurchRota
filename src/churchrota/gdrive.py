"""Opening and saving the CSV files in Google Drive (stage 12).

A team can keep its files (template, teams list, unavailability, rotas) in a
shared Drive folder and each use their own copy of the app. With the
``drive.file`` scope the app can only open files the user chose in Google's
file picker (``gform.run_picker``) or that it created, so each person picks
each file once; files in a folder shared with them show up in the picker.

Saving over a Drive file first checks that nobody changed it since it was
opened (``DriveChanged``), so one person doesn't silently overwrite another's
work. New files go in a folder the user picked.

Everything takes a Drive API v3 service, which tests replace with a fake.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass

CSV_MIMES = "text/csv,application/vnd.ms-excel"  # Windows browsers upload .csv as the Excel type
FOLDER_MIME = "application/vnd.google-apps.folder"
FILE_FIELDS = "id,name,mimeType,modifiedTime,parents"


class DriveChanged(Exception):
    """The Drive file was changed (by someone else) since it was opened or saved here."""

    def __init__(self, name: str):
        super().__init__(f"{name} was changed in Google Drive since you opened it, perhaps by someone else.")
        self.name = name


@dataclass
class DriveFile:
    """A file in Google Drive that a loaded file came from (or was saved to)."""

    file_id: str
    name: str
    modified: str = ""  # Drive's modifiedTime when last read or written here
    folder_id: str = ""

    @property
    def url(self) -> str:
        return f"https://drive.google.com/file/d/{self.file_id}/view"


@dataclass
class DriveFolder:
    """A folder the user picked to save new files in (remembered in the settings file)."""

    folder_id: str
    name: str

    def to_json(self) -> dict:
        return asdict(self)

    @classmethod
    def from_json(cls, data: dict) -> DriveFolder:
        return cls(folder_id=data["folder_id"], name=data.get("name", ""))


def _file(meta: dict) -> DriveFile:
    return DriveFile(meta["id"], meta.get("name", ""), meta.get("modifiedTime", ""), (meta.get("parents") or [""])[0])


def _media(content: bytes):
    from googleapiclient.http import MediaInMemoryUpload

    return MediaInMemoryUpload(content, mimetype="text/csv", resumable=False)


def file_info(service, file_id: str) -> DriveFile:
    return _file(service.files().get(fileId=file_id, fields=FILE_FIELDS, supportsAllDrives=True).execute())


def folder_info(service, folder_id: str) -> DriveFolder:
    meta = service.files().get(fileId=folder_id, fields="id,name,mimeType", supportsAllDrives=True).execute()
    if meta.get("mimeType") != FOLDER_MIME:
        raise ValueError(f"{meta.get('name', 'That')} isn't a folder.")
    return DriveFolder(meta["id"], meta.get("name", ""))


def download(service, file_id: str) -> tuple[bytes, DriveFile]:
    """A file's contents and details."""
    info = file_info(service, file_id)
    content = service.files().get_media(fileId=file_id, supportsAllDrives=True).execute()
    return (content.encode("utf-8") if isinstance(content, str) else content), info


def update(service, file: DriveFile, content: bytes, force: bool = False) -> DriveFile:
    """Overwrite a Drive file. Unless ``force``, raises ``DriveChanged`` if it changed since ``file.modified``."""
    if not force and file.modified:
        now = file_info(service, file.file_id)
        if now.modified != file.modified:
            raise DriveChanged(now.name or file.name)
    meta = service.files().update(fileId=file.file_id, media_body=_media(content), fields=FILE_FIELDS,
                                  supportsAllDrives=True).execute()
    return _file(meta)


def create(service, name: str, folder_id: str, content: bytes) -> DriveFile:
    """A new CSV file in a folder."""
    meta = service.files().create(body={"name": name, "parents": [folder_id], "mimeType": "text/csv"},
                                  media_body=_media(content), fields=FILE_FIELDS, supportsAllDrives=True).execute()
    return _file(meta)
