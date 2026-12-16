"""Exporting a rota to Google Sheets (stage 10).

Each export adds two tabs to a spreadsheet: the rota, and the unavailability
as a grid (one row per person, an X under each week they can't serve). The
rota tab has conditional formatting that keeps working as team leads edit
the sheet: red for someone rota'd in a week they're marked unavailable on
the unavailability tab, amber for a name appearing twice in one week.

The spreadsheet is a new one, the one exported to last time, or one the user
chose in Google's file picker (``gform.run_picker``): with the ``drive.file``
scope the app can only open spreadsheets it created or that were picked.
Older terms' tabs are left alone, so the sheet's link stays the same from
term to term.

The pure parts (``tab_names``, ``rota_values``, ``away_values``,
``format_requests``) don't touch the network;
``export`` takes a Sheets API v4 service, which tests replace with a fake.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import date, datetime

from .models import OFF, Rota, TeamsList, Unavailability, norm

ROTA_PREFIX = "Rota"
AWAY_PREFIX = "Unavailable"
AWAY_MARK = "X"
LAST_ROW = 1000  # how far down highlighting and the unavailability lookup reach

HEADER_BG = {"red": 0.20, "green": 0.29, "blue": 0.37}
WHITE = {"red": 1, "green": 1, "blue": 1}
BANDS = [{"red": 1, "green": 1, "blue": 1}, {"red": 0.93, "green": 0.95, "blue": 0.97}]
OFF_BG = {"red": 0.85, "green": 0.85, "blue": 0.85}
LINE = {"red": 0.8, "green": 0.8, "blue": 0.8}
RED_BG = {"red": 0.96, "green": 0.62, "blue": 0.62}
RED_TEXT = {"red": 0.55, "green": 0.0, "blue": 0.0}
AMBER_BG = {"red": 1.0, "green": 0.85, "blue": 0.45}


class SheetError(Exception):
    """Something to tell the user about exporting to Google Sheets."""


@dataclass
class SheetInfo:
    """A spreadsheet the app exported to, as remembered in the settings file."""

    spreadsheet_id: str
    title: str
    exported: str = ""  # ISO timestamp of the last export

    @property
    def url(self) -> str:
        return f"https://docs.google.com/spreadsheets/d/{self.spreadsheet_id}/edit"

    def to_json(self) -> dict:
        return asdict(self)

    @classmethod
    def from_json(cls, data: dict) -> SheetInfo:
        return cls(spreadsheet_id=data["spreadsheet_id"], title=data.get("title", ""),
                   exported=data.get("exported", ""))


def term_label(dates: list[date]) -> str:
    """The months a rota covers, e.g. 'Jan–Mar 2027', 'Dec 2026–Feb 2027' or 'Jan 2027'."""
    if not dates:
        raise SheetError("The rota has no dates.")
    a, b = min(dates), max(dates)
    if (a.year, a.month) == (b.year, b.month):
        return f"{a:%b %Y}"
    if a.year == b.year:
        return f"{a:%b}–{b:%b %Y}"
    return f"{a:%b %Y}–{b:%b %Y}"


def tab_names(dates: list[date]) -> tuple[str, str]:
    """The rota and unavailability tab names for a term."""
    label = term_label(dates)
    return f"{ROTA_PREFIX} {label}", f"{AWAY_PREFIX} {label}"


def date_header(d: date) -> str:
    return f"{d.day} {d:%b}"


def rota_values(rota: Rota, week_types: dict[date, str] | None = None) -> list[list[str]]:
    """The rota tab's cells: a header row, then one row per slot (team and role on their first row only).

    A special week's name goes under its date in the header. Switched-off cells (``-``) are left blank.
    """
    week_types = week_types or {}
    header = ["Team", "Role"] + [date_header(d) + (f"\n{week_types[d]}" if week_types.get(d) else "")
                                 for d in rota.dates]
    values = [header]
    last_team = last_role = None
    for i, r in enumerate(rota.rows):
        team, role = norm(r.team), (norm(r.team), norm(r.role))
        values.append([r.team if team != last_team else "", r.role if role != last_role else ""]
                      + [("" if rota.get(i, d).strip() == OFF else rota.get(i, d).strip()) for d in rota.dates])
        last_team, last_role = team, role
    return values


def away_values(dates: list[date], unavailability: Unavailability | None,
                teams: TeamsList | None) -> list[list[str]]:
    """The unavailability tab: everyone on the teams list (and anyone else who answered), whether they
    answered, and an X under each date they can't serve."""
    people: dict[str, tuple[str, set[date] | None]] = {}
    if teams is not None:
        for key, p in teams.people.items():
            people[key] = (p.name, None)
    if unavailability is not None:
        for key, resp in unavailability.responses.items():
            name = people[key][0] if key in people else resp.name
            people[key] = (name, set(resp.unavailable))
    values = [["Name", "Answered"] + [date_header(d) for d in dates]]
    for name, away in sorted(people.values(), key=lambda p: p[0].casefold()):
        values.append([name, "" if away is None else "Yes"]
                      + [AWAY_MARK if away and d in away else "" for d in dates])
    return values


def _range(sheet: int, r0: int, r1: int, c0: int, c1: int) -> dict:
    return {"sheetId": sheet, "startRowIndex": r0, "endRowIndex": r1, "startColumnIndex": c0, "endColumnIndex": c1}


def _repeat(rng: dict, fmt: dict, fields: str) -> dict:
    return {"repeatCell": {"range": rng, "cell": {"userEnteredFormat": fmt}, "fields": fields}}


def _header(sheet: int, ncols: int) -> dict:
    return _repeat(_range(sheet, 0, 1, 0, ncols),
                   {"backgroundColor": HEADER_BG, "horizontalAlignment": "CENTER", "verticalAlignment": "MIDDLE",
                    "wrapStrategy": "WRAP", "textFormat": {"bold": True, "foregroundColor": WHITE}},
                   "userEnteredFormat(backgroundColor,horizontalAlignment,verticalAlignment,wrapStrategy,textFormat)")


def _note(sheet: int, text: str) -> dict:
    return {"updateCells": {"range": _range(sheet, 0, 1, 0, 1), "rows": [{"values": [{"note": text}]}],
                            "fields": "note"}}


def _quoted(tab: str) -> str:
    return "'" + tab.replace("'", "''") + "'"


def rota_legend(away_tab: str) -> str:
    return ("Highlighting (it updates as you edit):\n"
            f"Red: the person is marked unavailable that week on the \"{away_tab}\" tab.\n"
            "Amber: the person appears more than once that week. Band roles that can be combined are "
            "highlighted too, so check those by eye.")


def format_requests(rota_sheet: int, away_sheet: int, away_tab: str, rota: Rota,
                    values: list[list[str]], away: list[list[str]]) -> list[dict]:
    """``batchUpdate`` requests that format both tabs and add the highlighting (after the values are written)."""
    nrows, ncols = len(values), len(values[0])
    reqs = [
        _repeat(_range(rota_sheet, 0, nrows, 0, ncols), {"verticalAlignment": "MIDDLE"},
                "userEnteredFormat.verticalAlignment"),
        _header(rota_sheet, ncols),
        _repeat(_range(rota_sheet, 1, nrows, 0, 1), {"textFormat": {"bold": True}}, "userEnteredFormat.textFormat.bold"),
        _repeat(_range(rota_sheet, 1, LAST_ROW, 2, ncols), {"horizontalAlignment": "CENTER"},
                "userEnteredFormat.horizontalAlignment"),
        _note(rota_sheet, rota_legend(away_tab)),
    ]
    # a background band and a line above each team
    teams = [norm(r.team) for r in rota.rows]
    start, band = 0, 0
    for i in range(1, len(teams) + 1):
        if i == len(teams) or teams[i] != teams[start]:
            rng = _range(rota_sheet, start + 1, i + 1, 0, ncols)
            reqs.append(_repeat(rng, {"backgroundColor": BANDS[band % 2]}, "userEnteredFormat.backgroundColor"))
            reqs.append({"updateBorders": {"range": rng, "top": {"style": "SOLID_MEDIUM", "color": HEADER_BG}}})
            start, band = i, band + 1
    # weeks a role isn't needed
    for i in range(len(rota.rows)):
        for j, d in enumerate(rota.dates):
            if rota.get(i, d).strip() == OFF:
                reqs.append(_repeat(_range(rota_sheet, i + 1, i + 2, j + 2, j + 3), {"backgroundColor": OFF_BG},
                                    "userEnteredFormat.backgroundColor"))
    reqs += [
        {"updateBorders": {"range": _range(rota_sheet, 0, nrows, 0, ncols),
                           "innerVertical": {"style": "SOLID", "color": LINE},
                           "right": {"style": "SOLID", "color": HEADER_BG},
                           "bottom": {"style": "SOLID_MEDIUM", "color": HEADER_BG}}},
        {"autoResizeDimensions": {"dimensions": {"sheetId": rota_sheet, "dimension": "COLUMNS",
                                                 "startIndex": 0, "endIndex": ncols}}},
    ]
    # Highlighting. A rule can only look at another tab through INDIRECT. The unavailability tab's
    # date columns line up with the rota tab's, so the same column is looked up there.
    tab = _quoted(away_tab)
    unavailable = (f'=AND(C2<>"", COUNTIFS(INDIRECT("{tab}!$A$2:$A"), C2, '
                   f'INDIRECT("{tab}!"&ADDRESS(2,COLUMN(),4)&":"&ADDRESS({LAST_ROW},COLUMN(),4)), "{AWAY_MARK}")>0)')
    twice = f'=AND(C2<>"", COUNTIF(C$2:C${LAST_ROW}, C2)>1)'
    names = _range(rota_sheet, 1, LAST_ROW, 2, ncols)
    reqs += [
        {"addConditionalFormatRule": {"index": 0, "rule": {"ranges": [names], "booleanRule": {
            "condition": {"type": "CUSTOM_FORMULA", "values": [{"userEnteredValue": unavailable}]},
            "format": {"backgroundColor": RED_BG, "textFormat": {"bold": True, "foregroundColor": RED_TEXT}}}}}},
        {"addConditionalFormatRule": {"index": 1, "rule": {"ranges": [names], "booleanRule": {
            "condition": {"type": "CUSTOM_FORMULA", "values": [{"userEnteredValue": twice}]},
            "format": {"backgroundColor": AMBER_BG}}}}},
    ]
    # the unavailability tab
    arows, acols = len(away), len(away[0])
    reqs += [
        _header(away_sheet, acols),
        _repeat(_range(away_sheet, 1, LAST_ROW, 1, acols), {"horizontalAlignment": "CENTER"},
                "userEnteredFormat.horizontalAlignment"),
        _repeat(_range(away_sheet, 1, LAST_ROW, 0, 1), {"textFormat": {"bold": True}},
                "userEnteredFormat.textFormat.bold"),
        _note(away_sheet, f"Put {AWAY_MARK} under a date when the person can't serve that week. Names must be "
                          "spelt as on the rota. Keep the date columns in line with the rota tab's: the rota's red "
                          "highlighting looks in the same column here."),
        {"addConditionalFormatRule": {"index": 0, "rule": {"ranges": [_range(away_sheet, 1, LAST_ROW, 2, acols)],
            "booleanRule": {"condition": {"type": "TEXT_EQ", "values": [{"userEnteredValue": AWAY_MARK}]},
                            "format": {"backgroundColor": RED_BG,
                                       "textFormat": {"bold": True, "foregroundColor": RED_TEXT}}}}}},
        {"updateBorders": {"range": _range(away_sheet, 0, arows, 0, acols),
                           "innerVertical": {"style": "SOLID", "color": LINE},
                           "innerHorizontal": {"style": "SOLID", "color": {"red": 0.9, "green": 0.9, "blue": 0.9}}}},
        {"autoResizeDimensions": {"dimensions": {"sheetId": away_sheet, "dimension": "COLUMNS",
                                                 "startIndex": 0, "endIndex": acols}}},
    ]
    return reqs


# ----- talking to Google -----


def spreadsheet_tabs(service, spreadsheet_id: str) -> tuple[str, dict[str, int]]:
    """The spreadsheet's title and its tabs (name -> sheet ID)."""
    got = service.spreadsheets().get(spreadsheetId=spreadsheet_id,
                                     fields="properties.title,sheets.properties(sheetId,title)").execute()
    tabs = {s["properties"]["title"]: s["properties"]["sheetId"] for s in got.get("sheets", [])}
    return got.get("properties", {}).get("title", ""), tabs


def export(service, rota: Rota, unavailability: Unavailability | None, teams: TeamsList | None,
           spreadsheet_id: str | None = None, title: str = "Church rota",
           week_types: dict[date, str] | None = None) -> tuple[SheetInfo, bool]:
    """Add this term's two tabs to a spreadsheet (a new one if ``spreadsheet_id`` is None).

    Tabs already there with the same names are replaced; others are left alone. Returns the
    spreadsheet and whether tabs were replaced.
    """
    rota_tab, away_tab = tab_names(rota.dates)
    values = rota_values(rota, week_types)
    away = away_values(rota.dates, unavailability, teams)
    sheets = service.spreadsheets()
    if spreadsheet_id is None:
        created = sheets.create(body={"properties": {"title": title}},
                                fields="spreadsheetId,properties.title,sheets.properties(sheetId,title)").execute()
        spreadsheet_id = created["spreadsheetId"]
        title = created.get("properties", {}).get("title", title)
        tabs = {s["properties"]["title"]: s["properties"]["sheetId"] for s in created.get("sheets", [])}
        remove = list(tabs.values())  # Google's empty "Sheet1"
        replaced = False
    else:
        title, tabs = spreadsheet_tabs(service, spreadsheet_id)
        remove = [tabs[t] for t in (rota_tab, away_tab) if t in tabs]
        replaced = bool(remove)
    free = max(list(tabs.values()) + [0]) + 1
    rota_sheet, away_sheet = free, free + 1
    frozen = {"frozenRowCount": 1, "frozenColumnCount": 2}
    sheets.batchUpdate(spreadsheetId=spreadsheet_id, body={"requests": [
        {"addSheet": {"properties": {"sheetId": rota_sheet, "title": f"{rota_tab} (new)", "index": 0,
                                     "gridProperties": frozen}}},
        {"addSheet": {"properties": {"sheetId": away_sheet, "title": f"{away_tab} (new)", "index": 1,
                                     "gridProperties": frozen}}},
    ] + [{"deleteSheet": {"sheetId": s}} for s in remove] + [
        {"updateSheetProperties": {"properties": {"sheetId": rota_sheet, "title": rota_tab}, "fields": "title"}},
        {"updateSheetProperties": {"properties": {"sheetId": away_sheet, "title": away_tab}, "fields": "title"}},
    ]}).execute()
    sheets.values().batchUpdate(spreadsheetId=spreadsheet_id, body={"valueInputOption": "RAW", "data": [
        {"range": f"{_quoted(rota_tab)}!A1", "values": values},
        {"range": f"{_quoted(away_tab)}!A1", "values": away}]}).execute()
    sheets.batchUpdate(spreadsheetId=spreadsheet_id, body={
        "requests": format_requests(rota_sheet, away_sheet, away_tab, rota, values, away)}).execute()
    return SheetInfo(spreadsheet_id, title, datetime.now().isoformat(timespec="seconds")), replaced
