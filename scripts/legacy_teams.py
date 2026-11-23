"""Make a teams.csv from the legacy ``MasterRotaListOfNames.csv`` sheet.

The legacy sheet has one row per person per team (Name, Team, Role code).
Role codes are mapped to the roles of ``example/template.csv``:

* Adventurers, Climbers, Explorers: ``(T)`` = Lead and Helper, otherwise Helper.
* Scramblers: Helper and Reserve, plus Lead for ``(L)``, MJC for ``(T)``, both for ``(LT)``.
* Welcoming, Practicalities: ``(L)`` = Lead as well as Welcomer / Helper.
* Tech: ``S`` = Sound, ``(V)`` = Visuals, ``(SV)`` = both.
* Pathfinders: Helper.
* Music rows are dropped. The band comes from ``--music``, a CSV with columns
  ``name,role`` naming Music roles of the template (one row per person per role).
* Other teams ("Preach / Lead", "None", empty) are skipped.

Names are kept exactly as written. The output holds real people's names: write
it in ``data/``, which is git-ignored. The script prints
only counts.

    .venv/bin/python scripts/legacy_teams.py --music data/music.csv --output data/teams.csv
"""

from __future__ import annotations

import argparse
import csv
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

KIDS = {"adventurers": "Adventurers", "climbers": "Climbers", "explorers": "Explorers"}
SCRAMBLERS = {"": [], "(l)": ["Lead"], "(t)": ["MJC"], "(lt)": ["Lead", "MJC"]}
TECH = {"s": ["Sound"], "(v)": ["Visuals"], "(sv)": ["Sound", "Visuals"]}


def roles_for(team: str, code: str) -> tuple[str, list[str]] | None:
    """(template team, roles) for a legacy team and role code, or None to skip the row."""
    t, c = team.strip().casefold(), code.strip().casefold().replace(" ", "")
    if t in KIDS:
        return KIDS[t], (["Helper", "Lead"] if "t" in c else ["Helper"])
    if t == "scramblers":
        extra = SCRAMBLERS.get(c)
        if extra is None:
            raise ValueError(f"unknown Scramblers code {code!r}")
        return "Scramblers", ["Helper", *extra, "Reserve"]
    if t == "welcoming":
        return "Welcoming", (["Lead", "Welcomer"] if "l" in c else ["Welcomer"])
    if t == "practicalities":
        return "Practicalities", (["Helper", "Lead"] if "l" in c else ["Helper"])
    if t == "tech":
        if c not in TECH:
            raise ValueError(f"unknown Tech code {code!r}")
        return "Tech", TECH[c]
    if t == "pathfinders":
        return "Pathfinders", ["Helper"]
    return None  # Music (replaced by --music) and teams the template doesn't have


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--names", type=Path, default=ROOT / "data" / "legacy" / "MasterRotaListOfNames.csv")
    parser.add_argument("--music", type=Path, required=True, help="CSV with name,role for the Music team")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()

    entries: set[tuple[str, str, str]] = set()
    skipped: Counter[str] = Counter()
    with open(args.names, newline="", encoding="utf-8-sig") as f:
        rows = list(csv.reader(f))
    header = next(i for i, r in enumerate(rows) if r and r[0].strip().casefold() == "name")
    for r in rows[header + 1 :]:
        if len(r) < 3 or not r[0].strip():
            continue
        mapped = roles_for(r[1], r[2])
        if mapped is None:
            skipped[r[1].strip() or "(no team)"] += 1
            continue
        team, roles = mapped
        entries.update((r[0].strip(), team, role) for role in roles)

    music = 0
    with open(args.music, newline="", encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            entries.add((r["name"].strip(), "Music", r["role"].strip()))
            music += 1

    with open(args.output, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["name", "team", "role"])
        w.writerows(sorted(entries, key=lambda e: (e[0].casefold(), e[1], e[2])))

    people = {e[0] for e in entries}
    print(f"Wrote {len(entries)} rows for {len(people)} people to {args.output}")
    print("Rows per team:", dict(sorted(Counter(e[1] for e in entries).items())))
    print(f"Music rows from {args.music.name}: {music}")
    print("Legacy rows skipped:", dict(skipped))


if __name__ == "__main__":
    main()
