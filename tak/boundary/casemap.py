"""Which module each kept-suite case tests.

.tak/kept/map.json   tak: {"key": [...], "cases": {"<suite>:<case>": {"suite", "module"}},
                           "by_module": {"<module>": {"own": [keys], "indirect": [keys]}}, "indirect_pool": [keys]}
  own: the module of the case's files, by the table the split made (tak/source/analyze/owners.py: a fact, else the
       test-placer's answer from the facts; a file the table does not hold, by a fact only); a case with files in
       several modules goes to the one with most of them, on a tie the module of its first file (the file it runs);
       a case with no files belongs to no module.
  indirect: a module with no own case gets a fixed sample of the whole suite (tests.indirect_sample, by a stable
       hash of the case key), cases of the modules that call it first (they use its code).
  callers (computed when asked): a module with own cases also runs the own cases of the modules that call it,
       at most tests.caller_sample of them (by the same stable hash). A case belongs to the module its files are in,
       not to the code it really checks. The callers are still old code when the module's mixed build runs, so their cases check
       exactly what a mixed build is for: the old code still works on the module's new code.
  regression (computed when asked, it depends on the modules done): the own cases of the done modules the module
       calls, directly or not, at most tests.regression_per_module of each (by the same stable hash).
A repo of one module (`root`) has every case as its own.

How many cases checked each module is tak/testing/modcoverage.py.
"""

from __future__ import annotations

import hashlib
from collections import defaultdict
from pathlib import Path

from tak.boundary import linksurface
from tak.core.util import mtime, read_json, write_json
from tak.run import modulesjson
from tak.run.ws import Workspace
from tak.source import analyze
from tak.source.analyze import keptbook

# The mixed build's samples (config tests.indirect_sample, caller_sample, regression_per_module): budgets, not
# calibrated. No run on disk has split a repo into modules yet.
DEFAULT_SAMPLE = 50
DEFAULT_CALLERS = 50
DEFAULT_REGRESSION = 200


def map_path(ws: Workspace) -> Path:
    return keptbook.kdir(ws.top) / "map.json"


def _key(ws: Workspace) -> list:
    """What the map is made from: the baselines of the suites (passed on the source), modules.json and the table of
    test files' modules."""
    top = ws.top
    ps = [modulesjson.modules_path(top), analyze.owners.table_path(top)] + [keptbook.baseline_path(top, s)
                                                                              for s in keptbook.baselined(top)]
    return [[str(p), mtime(p)] for p in ps]


def _hash(k: str) -> str:
    return hashlib.sha1(k.encode()).hexdigest()


_CACHE: dict[str, dict] = {}


def case_map(ws: Workspace) -> dict:
    """The map, made again when a baseline or modules.json changed (a module's config reads it: kept in memory)."""
    top = ws.top
    key = _key(top)
    p = str(map_path(top))
    if (c := _CACHE.get(p)) and c.get("key") == key:
        return c
    old = read_json(map_path(top), default={})
    if old.get("key") == key:
        _CACHE[p] = old
        return old
    md = modulesjson.modules(top)
    ids = [m["id"] for m in md.get("modules", [])]
    find = analyze.owners.finder(top)
    cases: dict[str, dict] = {}
    for s in keptbook.baselined(top):
        for cid, c in read_json(keptbook.baseline_path(top, s)).get("cases", {}).items():
            votes: dict[str, int] = defaultdict(int)
            first = []                                 # the modules in the order of the case's files
            for f in c.get("files") or []:
                if m := find(f):
                    votes[m] += 1
                    first.append(m)
            best = max(votes.values(), default=0)
            m = next((x for x in first if votes[x] == best), None) if best else None
            if len(ids) == 1:
                m = ids[0]                             # one module: every case is its own
            cases[f"{keptbook.sid(s)}:{cid}"] = {"suite": keptbook.sid(s), "module": m}
    own: dict[str, list[str]] = {m: [] for m in ids}
    for k, c in cases.items():
        if c["module"] in own:
            own[c["module"]].append(k)
    n = int(top.config.get("tests", {}).get("indirect_sample", DEFAULT_SAMPLE))
    pool = sorted(cases, key=_hash)
    by: dict[str, dict] = {}
    for m in ids:
        if own[m]:
            by[m] = {"own": sorted(own[m]), "indirect": []}
            continue
        callers = {e["from"] for e in md.get("edges", []) if e["to"] == m}
        first = [k for k in pool if cases[k]["module"] in callers]
        by[m] = {"own": [], "indirect": (first + [k for k in pool if k not in set(first)])[:n]}
    out = {"key": key, "cases": cases, "by_module": by, "indirect_pool": pool[:n]}
    write_json(map_path(top), out)
    _CACHE[p] = out
    return out


def module_cases(ws: Workspace, module: str) -> dict[str, list[str]]:
    """{"own": [...], "indirect": [...], "callers": [...], "regression": [...]} case keys for a module of the map."""
    top = ws.top
    cm = case_map(top)
    mine = cm["by_module"].get(module, {"own": [], "indirect": []})
    graph: dict[str, set[str]] = defaultdict(set)
    callers: set[str] = set()
    for e in linksurface.all_edges(top):
        if not e.get("deferred"):
            graph[e["from"]].add(e["to"])
        if e["to"] == module and e["from"] != module:   # a deferred edge too: the caller's code still calls it
            callers.add(e["from"])
    seen, todo = set(), [module]
    while todo:
        for x in graph[todo.pop()]:
            if x not in seen:
                seen.add(x)
                todo.append(x)
    done = set(top.modules_done) & seen
    cap = int(top.config.get("tests", {}).get("regression_per_module", DEFAULT_REGRESSION))
    reg = sorted(k for m in done for k in sorted(cm["by_module"].get(m, {}).get("own", []), key=_hash)[:cap])
    call: list[str] = []
    if mine["own"]:                     # with none, `indirect` already takes the callers' cases first
        taken = set(mine["own"]) | set(reg)
        pool = sorted({k for m in callers for k in cm["by_module"].get(m, {}).get("own", [])} - taken, key=_hash)
        call = sorted(pool[:int(top.config.get("tests", {}).get("caller_sample", DEFAULT_CALLERS))])
    return {"own": list(mine["own"]), "indirect": list(mine["indirect"]), "callers": call, "regression": reg}
