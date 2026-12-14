"""A test translator's map, as a fake agent writes it (tak/testing/translated/testmap.py): each source case by its name, cited
on the line of its source file that holds the name."""

import json
import re


def map_of(ws, uid: str, cases: dict, support: str | None = None) -> dict:
    """{"cases": [...]} for unit `uid`: `cases` is {source case name: [target test names]} (an empty list: none = na
    with a reason); each case is cited on the first line of the unit's source files that holds its name (none holds
    it, a fixture whose cases are named otherwise: the first line, which tak takes with advice, cite.name)."""
    from tak.testing.translated import testunits
    unit = next(u for u in testunits.inventory(ws)["units"] if u["id"] == uid)
    out = []
    for name, target in cases.items():
        files = testunits.unit_test_files(unit)
        src = next((f"{f}:{i}" for f in files
                    for i, ln in enumerate((ws.source / f).read_text(errors="replace").splitlines(), 1)
                    if re.search(rf"(?<!\w){re.escape(name)}(?!\w)", ln)), f"{files[0]}:1")
        out.append({"source": src, "name": name, "target": list(target)} if target else
                   {"source": src, "name": name, "target": [], "none": "na", "why": "the target cannot have it"})
    return {"cases": out, "support": support}


def submit_map(ws, uid: str, cases: dict, support: str | None = None) -> dict:
    """Write the map and submit it (`tak tests map`)."""
    from tak.testing.translated import testmap
    p = ws.root / f"map_{uid}.json"
    p.write_text(json.dumps(map_of(ws, uid, cases, support)))
    return testmap.submit(ws, uid, str(p))
