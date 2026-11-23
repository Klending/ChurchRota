"""Make an unavailability.csv from the legacy ``MasterRotaRawAvailability.csv`` sheet.

The legacy sheet is a Google Form export: a header row with "Timestamp", the
name question, then one column per Sunday headed like "27 september", holding
"unavailable" for the Sundays that person can't do. The columns aren't in date
order. A later response from the same person (by name, ignoring case and
spacing) replaces an earlier one. The free-text notes column is ignored.

Pairing links can't be read reliably from the notes, so they come from an
optional ``--links`` CSV with columns ``name,linked_with,link_type`` (``SAME``
or ``OPPOSITE``), one row per person who asked.

Names are kept as written, apart from ``--rename`` pairs (``old=new``) for
people spelled differently from the teams list, and ``--drop`` skips test
responses (names starting with the given text). The output holds real names:
write it in ``data/``, which is git-ignored. The script prints only counts.

    .venv/bin/python scripts/legacy_unavailability.py --year 2026 --drop Tester \
        --rename "Firstname Surname=Shortname Surname" --output data/unavailability.csv
"""

from __future__ import annotations

import argparse
import csv
import re
from datetime import date, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MONTHS = {m: i for i, m in enumerate(
    ["january", "february", "march", "april", "may", "june", "july", "august", "september", "october",
     "november", "december"], start=1)}


def header_date(text: str, year: int) -> date | None:
    m = re.fullmatch(r"\s*(\d{1,2})\s+([A-Za-z]+)\s*", text)
    if not m or m.group(2).casefold() not in MONTHS:
        return None
    return date(year, MONTHS[m.group(2).casefold()], int(m.group(1)))


def key(name: str) -> str:
    return " ".join(name.split()).casefold()


def timestamp(text: str) -> datetime:
    for fmt in ("%d/%m/%Y %H:%M:%S", "%d/%m/%Y %H:%M", "%d/%m/%Y"):
        try:
            return datetime.strptime(text.strip(), fmt)
        except ValueError:
            pass
    return datetime.min


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--availability", type=Path,
                        default=ROOT / "data" / "legacy" / "MasterRotaRawAvailability.csv")
    parser.add_argument("--year", type=int, required=True, help="year of the Sundays in the column headings")
    parser.add_argument("--links", type=Path, help="optional CSV: name,linked_with,link_type")
    parser.add_argument("--rename", action="append", default=[], metavar="OLD=NEW")
    parser.add_argument("--drop", action="append", default=[], metavar="PREFIX",
                        help="skip responses whose name starts with this (e.g. Tester)")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    renames = {key(old): new.strip() for old, new in (r.split("=", 1) for r in args.rename)}

    with open(args.availability, newline="", encoding="utf-8-sig") as f:
        rows = list(csv.reader(f))
    h = next(i for i, r in enumerate(rows) if any(v.strip().casefold() == "timestamp" for v in r))
    header = rows[h]
    ts_col = next(i for i, v in enumerate(header) if v.strip().casefold() == "timestamp")
    name_col = next(i for i, v in enumerate(header) if "name" in v.casefold())
    date_cols = {i: d for i, v in enumerate(header) if (d := header_date(v, args.year))}
    dates = sorted(date_cols.values())

    responses: dict[str, tuple[datetime, str, set[date]]] = {}
    for r in rows[h + 1 :]:
        if len(r) <= name_col or not r[name_col].strip():
            continue
        if any(key(r[name_col]).startswith(key(p)) for p in args.drop):
            continue
        name = renames.get(key(r[name_col]), " ".join(r[name_col].split()))
        away = {d for i, d in date_cols.items() if i < len(r) and r[i].strip().casefold() == "unavailable"}
        when = timestamp(r[ts_col]) if ts_col < len(r) else datetime.min
        if key(name) not in responses or when >= responses[key(name)][0]:
            responses[key(name)] = (when, name, away)

    links: dict[str, tuple[str, str]] = {}
    if args.links:
        with open(args.links, newline="", encoding="utf-8-sig") as f:
            for r in csv.DictReader(f):
                links[key(r["name"])] = (r["linked_with"].strip(), r["link_type"].strip().upper())

    with open(args.output, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["record_type", "date", "week_type", "name", "unavailable_dates", "linked_with", "link_type"])
        for d in dates:
            w.writerow(["DATE", d.isoformat(), "", "", "", "", ""])
        for k, (_, name, away) in sorted(responses.items(), key=lambda kv: kv[1][1].casefold()):
            other, kind = links.get(k, ("", ""))
            w.writerow(["PERSON", "", "", name, ";".join(d.isoformat() for d in sorted(away)), other, kind])

    unused = [k for k in links if k not in responses]
    print(f"Wrote {len(dates)} dates and {len(responses)} people to {args.output}")
    print(f"Responses read: {sum(1 for r in rows[h + 1:] if len(r) > name_col and r[name_col].strip())}"
          f" (repeats merged: latest wins)")
    print(f"Links: {len(links) - len(unused)} used" + (f", {len(unused)} for people with no response" if unused else ""))


if __name__ == "__main__":
    main()
