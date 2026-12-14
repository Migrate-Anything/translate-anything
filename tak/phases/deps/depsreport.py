"""REPORT.md's "Dependencies" section: the packages of the source and what the run chose for each (tak/source/deps.py),
with the probe tests that passed, and what a std_only run still finds."""

from __future__ import annotations

from tak.core.util import read_json, round_numbers
from tak.run import targetpkgs
from tak.run.ws import Workspace
from tak.source import deps
from tak.testing.translated import tests, testunits


def section(ws: Workspace) -> list[str]:
    lock = deps.load_lock(ws)
    std = []
    if deps.std_only(ws):                    # the run allows no package from outside the workspace
        got, why = targetpkgs.list_packages(ws, ws.target)
        foreign = [targetpkgs.describe(e) for e in got or []]
        std = ["## Dependencies", "", "std_only: no package from outside the workspace allowed. "
               + (f"Not measured: {why}." if got is None else
                  f"Still there now ({len(foreign)}): " + "; ".join(foreign[:20]) if foreign else
                  "None listed by the recipe's `packages` command."), ""]
    if not lock or not lock["packages"]:
        return std
    ns = round_numbers(testunits.tests_dir(ws), "results")
    last = read_json(tests.results_path(ws, ns[-1])).get("tests", []) if ns else []
    out = (std or ["## Dependencies", ""]) + [f"Mode: {lock['mode']}. {len(lock['target_packages'])} {ws.profile.target.pkg_word}s.", "",
           f"| package | strategy | {ws.profile.target.pkg_word}s | facade | probe tests passed | note |", "|---|---|---|---|---|---|"]
    for n, p in sorted(lock["packages"].items()):
        mine = [t for t in last if testunits.probe_test_name(n) in t.get("path", "") + "/" + t.get("name", "")]
        rate = f"{sum(t['status'] == 'pass' for t in mine)}/{len(mine)}" if mine else "—"
        crates = ", ".join(c["name"] for c in deps.chosen(p)) or "—"
        note = "FALLBACK (resolver failed)" if p.get("fallback") else ""
        out.append(f"| {n} | {p.get('strategy')} | {crates} | {p.get('facade_node') or '—'} | {rate} | {note} |")
    return out + [""]
