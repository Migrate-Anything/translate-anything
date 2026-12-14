"""How many cases checked each module of a split repo (top state "coverage"): per module, the cases that checked it,
by group: translated tests, difftest, kept cases (one module), acceptance, the mixed build's cases. A module whose
total is 0 is "not checked". `table` is REPORT.md's; `analysis_rows` ANALYSIS.md's (which kept-suite test files each
module holds). Which module each kept-suite case tests is tak/boundary/casemap.py.
"""

from __future__ import annotations

from collections import defaultdict

from tak.boundary import layout
from tak.run import modulesjson
from tak.run.ws import Workspace
from tak.source import analyze
from tak.testing import rounds


def _round(st: dict) -> dict | None:
    hist = st.get("testfix", {}).get("history", [])
    r = rounds.delivered(st)
    return next((h for h in hist if h["round"] == r), None) or (hist[-1] if hist else None)


def coverage_of(ws: Workspace) -> dict:
    """The cases that checked this workspace's code, by group: {"groups": {group: [passed, total]}, "passed",
    "total"} (a module of a split repo: its test round and its mixed build; one module: its test round)."""
    st = ws.state
    g: dict[str, list[int]] = {}
    if h := _round(st):
        g["translated"] = [h.get("tests_passed", 0), h.get("tests_total", 0)]
        g["difftest"] = [h.get("diff_matched", 0), h.get("diff_total", 0)]
        if "kept_total" in h:
            g["kept"] = [h["kept_passed"], h["kept_total"]]
        if "acc_total" in h:
            g["acceptance"] = [h["acc_passed"], h["acc_total"]]
    ih = st.get("integrate", {}).get("history", [])
    if ih:
        last = ih[-1]
        for k, (p, t) in (last.get("groups") or {"mixed": [last["passed"], last["total"]]}).items():
            g[k] = [p, t]
    g = {k: v for k, v in g.items() if v[1]}
    return {"groups": g, "passed": sum(v[0] for v in g.values()), "total": sum(v[1] for v in g.values())}


def record(ws: Workspace) -> dict:
    """A module is done: its coverage into the top state (the report's table)."""
    top = ws.top
    c = coverage_of(ws)
    top.state.setdefault("coverage", {})[ws.module or "root"] = c
    top.save()
    return c


def table(ws: Workspace) -> list[str]:
    """REPORT.md: the coverage table, the modules not checked first; the pass rate counts checked modules only."""
    top = ws.top
    cov = dict(top.state.get("coverage", {}))
    if not top.modules_done:
        cov = {"root": coverage_of(top)}
    if not cov:
        return []
    order = [m for m in modulesjson.modules(top).get("order", []) if m in cov] + [m for m in cov
                                                                            if m not in modulesjson.modules(top).get("order", [])]
    groups = [k for k in ("translated", "difftest", "kept", "own", "indirect", "callers", "regression", "integrate",
                          "mixed", "acceptance") if any(k in cov[m]["groups"] for m in order)]
    unchecked = [m for m in order if not cov[m]["total"]]
    lay = layout.per_module(top)           # struct layouts checked (not a test case: not in passed / total)
    out = ["### Test coverage by module", ""]
    if unchecked:
        out += [(f"**Not checked** (no test case ran on their code; they count in no pass rate): "
                 f"{', '.join(f'`{m}`' for m in unchecked)}"), ""]
    out += ["| module | " + " | ".join(groups) + " | passed / total |" + (" layout |" if lay else ""),
            "|---|" + "---|" * (len(groups) + 1 + bool(lay))]
    for m in order:
        c = cov[m]
        cells = [f"{c['groups'][k][0]}/{c['groups'][k][1]}" if k in c["groups"] else "—" for k in groups]
        out.append(f"| `{m}` | " + " | ".join(cells) + f" | {c['passed']}/{c['total']} |"
                   + (f" {lay.get(m, '—')} |" if lay else ""))
    checked = [cov[m] for m in order if cov[m]["total"]]
    p, t = sum(c["passed"] for c in checked), sum(c["total"] for c in checked)
    out += ["", f"Pass rate over the {len(checked)} checked modules (of {len(order)}): "
                + (f"{p}/{t} = {p / t:.1%}" if t else "—") + "."
            + (f" The {len(unchecked)} modules not checked are left out of it." if unchecked else ""), ""]
    return out


def analysis_rows(ws: Workspace) -> list[str]:
    """ANALYSIS.md: per module, the test files of the kept suites and the tests to translate it gets (before any
    baseline, so files, not cases): a reviewer sees which modules will only get indirect cases."""
    top = ws.top
    mods = modulesjson.modules(top).get("modules", [])
    if len(mods) < 2:
        return []
    find = analyze.owners.finder(top)
    kept_n: dict[str | None, int] = defaultdict(int)
    for f in analyze.base.test_files(top, *analyze.base.KEPT_STRATEGIES):
        kept_n[find(f)] += 1
    out = ["", "### Tests by module", "",
           ("Test files of the suites kept as they are, by the module they test; a module with none gets a fixed "
            "sample of the whole suite in its mixed build."),
           "", "| module | kept-suite test files | tests to translate |", "|---|---|---|"]
    out += [f"| `{m['id']}` | {kept_n.get(m['id'], 0) or '0 (indirect cases only)'} | {len(m.get('tests') or [])} |"
            for m in mods]
    if kept_n.get(None):
        out.append(f"| (no module) | {kept_n[None]} | |")
    return out + analyze.owners.analysis_lines(top)
