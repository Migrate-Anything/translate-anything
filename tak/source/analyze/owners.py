"""Which module each test file belongs to: two facts go straight, an agent places every other file with evidence
tak checks, from the facts tak lays out.

A repo split into modules gives each test file one module: a test to translate runs in that module's test round, a
kept suite's case is that module's own case in its mixed build (tak/boundary/casemap.py) and its failures go to that
module.

Final, never sent (in both modes, hints on or off):
  code    the file is code of a module (a case's file can be a program's source): that module.
  round   the split round that made a final module named it in its group's "tests": that module (the
          module-splitter's answer).
Every other file is open: tak lays out its facts and the test-placer decides. The facts of a file (`facts`):
  folder       the deepest folder with code above it ("" for the repo's root), and how many code files of each
               module are in or under it (modules.json);
  uses         per module, the names of it the test's code uses (an interface file of that module declares them,
               links.json "test_names"; a name two modules declare says nothing) and the lines that include its
               files (links.json "tests"), with a few of the names; none when the analysis read no such link (a
               language whose profile reads no declarations; hints off);
  rounds       the split rounds that named it, when two or more did.
No rule turns them into a module: which module a test checks is the agent's reading. The open files go, in batches of
analyze.place_batch rows (a budget knob; the files of one folder, of one kind, that use the same modules are one row),
to the test-placer agent before the analysis is reviewed. It answers `tak place assign <module|none> --files ... |
--match <glob> --why ... --name <name> --evidence <test file>:<line> <module file>:<line>`; tak checks the module is
one of the split (`none` only for a kept suite's file: a test to translate runs in some module), every cited line is
there (one that does not hold the name is advice), one is a line of a file it places and one (not for `none`) a line
of the module's code; a short reason is advice. A batch out of tries leaves its files open: a test to translate goes
to the module last in the order (all the code it calls is migrated by then), a kept suite's file to no module; one
line of the warnings book per batch (tak/run/trust.py).

Files: .tak/analyze/test_owners.json (the final table: {"files": {file: {"module", "by", "kind", "facts"?}}}, `by`
one of code, round, agent, last, unplaced: an open file with no answer yet is where it goes with none; written
with modules.json), .tak/analyze/place/batches.json,
place/<batch>.json (its rows), place/answers.json ({file: {"module", "why", "name", "evidence", "batch", "at"}}).
"""

from __future__ import annotations

import difflib
import fnmatch
import posixpath
from collections import Counter, defaultdict
from pathlib import Path

from tak.core import checks, itemcheck
from tak.core import evidence as ev
from tak.core.util import TakError, mtime, now, read_json, write_json
from tak.run import dispatched
from tak.run.modulesjson import modules
from tak.run.ws import Workspace
from tak.source.analyze.base import KEPT_STRATEGIES, _covers, adir, test_files
from tak.source.analyze.links import _links

AGENT = "test-placer"
PREFIX = "place."
PHASE = "analyze"
DEFAULT_BATCH = 100


def table_path(ws: Workspace) -> Path:
    return adir(ws.top) / "test_owners.json"


def pdir(ws: Workspace) -> Path:
    return adir(ws.top) / "place"


def answers(ws: Workspace) -> dict:
    return read_json(pdir(ws) / "answers.json", default={})


def answers_mtime(ws: Workspace) -> int:
    p = pdir(ws) / "answers.json"
    return mtime(p)


def batch_size(ws: Workspace) -> int:
    return max(1, int((ws.top.config.get("analyze") or {}).get("place_batch", DEFAULT_BATCH)))


# ---------------------------------------------------------------- the facts
def kinds(ws: Workspace) -> dict[str, str]:
    """Every test file a module may own -> "translate" (a test to translate: it must have a module) or "keep" (a kept
    suite's file only). A `both` suite's file is both: "translate"."""
    out = {f: "keep" for f in test_files(ws, *KEPT_STRATEGIES)}
    out.update({f: "translate" for f in test_files(ws, "translate", "both")})
    return out


def facts(ws: Workspace, mods: list[dict]):
    """f -> its row {"module", "by"} when a fact gives its module (by code, round), else {"module": None, "by":
    "open", "facts": {...}} (the module docstring). mods: [{"id", "paths" (code files), "tests"? (the round's
    choice)}]. The same with hints on or off: links.json holds what the analysis read."""
    code = {f: m["id"] for m in mods for f in m.get("paths") or []}
    rounds = [(t, m["id"]) for m in mods for t in m.get("tests") or []]
    per_dir: dict[str, Counter] = defaultdict(Counter)      # code anywhere under a folder
    for f, m in code.items():
        parts = f.split("/")[:-1]
        for i in range(len(parts) + 1):
            per_dir["/".join(parts[:i])][m] += 1
    lk = _links(ws)
    inc, tnames = lk.get("tests", {}), lk.get("test_names", {})

    def one(f: str) -> dict:
        if f in code:
            return {"module": code[f], "by": "code"}
        hits = sorted({m for t, m in rounds if _covers(t, f)})
        if len(hits) == 1:
            return {"module": hits[0], "by": "round"}
        parts = f.split("/")[:-1]
        fold = next((d for i in range(len(parts), -1, -1) if (d := "/".join(parts[:i])) in per_dir), None)
        by_name: dict[str, set[str]] = defaultdict(set)     # a name -> the modules that declare it
        for g, ns in tnames.get(f, {}).items():
            if g in code:
                for n in ns:
                    by_name[n].add(code[g])
        names: dict[str, set[str]] = defaultdict(set)
        for n, ms in by_name.items():
            if len(ms) == 1:
                names[next(iter(ms))].add(n)
        incl: Counter = Counter()
        for g, k in inc.get(f, {}).items():
            if g in code:
                incl[code[g]] += k
        used = sorted(set(names) | set(incl), key=lambda m: (-len(names[m]), -incl[m], m))
        fx: dict = {}
        if fold is not None:
            fx["folder"] = fold
            fx["folder_code"] = dict(per_dir[fold].most_common())
        if used:
            fx["uses"] = {m: {"names": len(names[m]), "includes": incl[m], "examples": sorted(names[m])[:6]}
                          for m in used}
        if hits:
            fx["rounds"] = hits
        return {"module": None, "by": "open", "facts": fx}
    return one


def _valid(a: dict, kind: str, ids: set[str]) -> bool:
    m = a.get("module")
    return (m in ids) or (m is None and kind == "keep")


def table(ws: Workspace, mods: list[dict], order: list[str]) -> dict[str, dict]:
    """The final table: a fact's module, else the agent's answer (an answer to a module that is gone, or `none` for a
    test to translate, is not followed), else (the agent ran out of tries) a test to translate in the module last in
    the order and a kept suite's file in none."""
    one = facts(ws, mods)
    ans = answers(ws)
    ids = {m["id"] for m in mods}
    out: dict[str, dict] = {}
    for f, kind in sorted(kinds(ws).items()):
        row = {**one(f), "kind": kind}
        if row["by"] == "open":
            if (a := ans.get(f)) and _valid(a, kind, ids):
                row["module"], row["by"] = a.get("module"), "agent"
            elif kind == "translate" and order:
                row["module"], row["by"] = order[-1], "last"
            else:
                row["by"] = "unplaced"
        out[f] = row
    return out


def write_table(ws: Workspace, rows: dict[str, dict]) -> None:
    write_json(table_path(ws), {"at": now(), "files": rows})


def finder(ws: Workspace):
    """f -> the module of a test file by the final table, else by a fact (a file the table does not hold: a case's
    other file; a run with no table, e.g. a repo of one module; None when no fact gives one)."""
    t = read_json(table_path(ws), default={})
    rows = t["files"] if isinstance(t, dict) and isinstance(t.get("files"), dict) else {}
    mods = modules(ws.top).get("modules", [])
    one = None

    def find(f: str) -> str | None:
        nonlocal one
        if f in rows:
            return rows[f].get("module")
        one = one or facts(ws, mods)
        return one(f).get("module")
    return find


# ---------------------------------------------------------------- batches of open rows
def _rows_of(rows: dict[str, dict], files: list[str]) -> list[dict]:
    """The files sent as rows: the files of one folder, of one kind, whose code uses the same modules (and that the
    same rounds named) are one row, with their facts summed."""
    groups: dict[tuple, list[str]] = defaultdict(list)
    for f in files:
        fx = rows[f].get("facts") or {}
        groups[(posixpath.dirname(f), rows[f]["kind"], tuple(sorted(fx.get("uses") or {})),
                tuple(fx.get("rounds") or ()))].append(f)
    out = []
    for (d, kind, _, _), fs in groups.items():
        fx0 = rows[fs[0]].get("facts") or {}
        uses: dict[str, dict] = {}
        for f in fs:
            for m, u in ((rows[f].get("facts") or {}).get("uses") or {}).items():
                acc = uses.setdefault(m, {"names": 0, "includes": 0, "examples": []})
                acc["names"] += u["names"]
                acc["includes"] += u["includes"]
                acc["examples"] = sorted(set(acc["examples"]) | set(u["examples"]))[:6]
        fx = {k: fx0[k] for k in ("folder", "folder_code", "rounds") if k in fx0}
        if uses:
            fx["uses"] = dict(sorted(uses.items(), key=lambda kv: (-kv[1]["names"], -kv[1]["includes"], kv[0])))
        out.append({"key": (d + "/" if len(fs) > 1 else fs[0]), "files": sorted(fs), "kind": kind, "facts": fx})
    return sorted(out, key=lambda x: x["key"])


def load_batches(ws: Workspace) -> list[dict]:
    return read_json(pdir(ws) / "batches.json", default={}).get("batches") or []


def batch_rows(ws: Workspace, bid: str) -> list[dict]:
    return read_json(pdir(ws) / f"{bid}.json", default={}).get("rows") or []


def batches(ws: Workspace) -> list[dict]:
    """The batches of the open files sent to the test-placer (made once per file: a file already in a batch is not
    sent again; a new file, after a split round changed, starts a new batch). [] when the repo has fewer than two
    modules."""
    ws = ws.top
    t = read_json(table_path(ws), default={}).get("files") or {}
    if len(modules(ws).get("modules", [])) < 2:
        return []
    old = load_batches(ws)
    seen = {f for b in old for f in b["files"]}
    ans = answers(ws)
    new = [f for f, r in t.items() if "facts" in r and f not in seen and f not in ans]
    if not new:
        return old
    rows = _rows_of(t, new)
    n = batch_size(ws)
    k = max((int(b["id"][len(PREFIX):]) for b in old), default=0)
    out = list(old)
    for i in range(0, len(rows), n):
        k += 1
        bid = f"{PREFIX}{k}"
        part = rows[i:i + n]
        write_json(pdir(ws) / f"{bid}.json", {"batch": bid, "rows": part})
        out.append({"id": bid, "files": sorted(f for r in part for f in r["files"])})
    write_json(pdir(ws) / "batches.json", {"at": now(), "batches": out})
    return out


def summary(ws: Workspace) -> dict:
    files = [f for b in load_batches(ws) for f in b["files"]]
    ans = answers(ws)
    got = [f for f in files if f in ans]
    return {"sent": len(files), "placed": len(got), "left": len(files) - len(got)}


# ---------------------------------------------------------------- the agent's answer
def _open(ws: Workspace) -> list[str]:
    """The test-placer batches whose dispatch is running."""
    return [u for rec in dispatched.open_dispatches(ws.top) if rec.get("phase") == PHASE
            for u in rec.get("units") or [] if u.startswith(PREFIX)]


def assign(ws: Workspace, module: str, files: list[str], match: str, why: str, name: str,
           evidence: list[str]) -> dict:
    """`tak place assign <module|none> --files ... | --match <glob> --why ... --name <name> --evidence ...`: the
    test-placer places files of its batch. All or nothing: one refused file refuses the call."""
    ws = ws.top
    opened = _open(ws)
    if not opened:
        raise TakError("no test-placer batch is out: an answer comes only from the agent tak sent (`tak next` sends it "
                       "after the split rounds)")
    mine = {f: b["id"] for b in load_batches(ws) if b["id"] in opened for f in b["files"]}
    want = _wanted(mine, files, match)
    probs: list = []
    for f in want:
        if f not in mine:
            probs.append(checks.fail(ws, "place.key", f, f"`{f}` is not a file of a test-placer batch that is out now "
                                                         "(the files are in your batch file)"))
    t = read_json(table_path(ws), default={}).get("files") or {}
    mods = {m["id"]: m for m in modules(ws).get("modules", [])}
    target = None if module == "none" else module
    if target is not None and target not in mods:
        near = difflib.get_close_matches(module, list(mods), n=3, cutoff=0.5)
        probs.append(checks.fail(ws, "place.module", module, f"no module `{module}` in the split"
                                 + (f"; did you mean {', '.join(near)}?" if near else "")))
    if target is None and (tr := [f for f in want if t.get(f, {}).get("kind") == "translate"]):
        probs.append(checks.fail(ws, "place.module", module, f"`none` is only for a kept suite's file: {tr[0]} is a "
                                                             "test to translate, it runs in the module it tests"))
    if not name or not name.strip() or any(c.isspace() for c in name.strip()):
        probs.append(checks.fail(ws, "place.evidence", module, "--name: the one name (a function, a type, a "
                                                               "program) the cited lines hold"))
    else:
        bad = [p for e in evidence or [] if (p := ev.cited(ws, e, module, where=("source",), contains=name.strip()))]
        probs += [checks.fail(ws, "place.evidence", module, p) for p in bad]
        if not bad:
            cited = [ev.source_file(ws, e) for e in evidence or []]
            if not any(c in want for c in cited):
                probs.append(checks.fail(ws, "place.evidence", module, f"no citation is a line of a file you place "
                                                                       f"({', '.join(want[:4])}): cite where it uses "
                                                                       f"`{name}`"))
            if target is not None and target in mods:
                own = set(mods[target].get("paths") or [])
                if not any(c in own for c in cited):
                    probs.append(checks.fail(ws, "place.evidence", module, f"no citation is a line of a file of "
                                                                           f"{target}: cite where its code has "
                                                                           f"`{name}`"))
    if len((why or "").strip()) < itemcheck.WHY_MIN:
        checks.fail(ws, "place.why", module, "--why: say what the test checks and why that is this module's code (a "
                                             "sentence or more)")
    if probs:
        raise TakError("refused, nothing recorded:\n" + "\n".join(f"- {p}" for p in probs))
    why = why.strip()
    with ws.lock("place_answers"):
        p = pdir(ws) / "answers.json"
        ans = read_json(p, default={})
        for f in want:
            ans[f] = {"module": target, "why": why, "name": name.strip(), "evidence": list(evidence),
                      "batch": mine[f], "at": now()}
        write_json(p, ans)
    touched = {mine[f] for f in want}
    left = sorted(f for f, b in mine.items() if b in touched and f not in ans)
    advice = checks.take_advice()            # the lint checks' word on the answer: shown, never a refusal
    return {"ok": True, "placed": want, "module": target, "left": left[:50], "left_count": len(left),
            **({"lint": advice} if advice else {})}


def _wanted(mine: dict[str, str], files: list[str], match: str) -> list[str]:
    want: list[str] = []
    for x in files or []:
        if x.endswith("/"):                         # a folder: the files of the batch right in it
            got = [f for f in mine if posixpath.dirname(f) + "/" == x]
            want += got or [x]
        else:
            want.append(x)
    if match:
        want += [f for f in mine if fnmatch.fnmatchcase(f, match)]
    want = list(dict.fromkeys(want))
    if not want:
        raise TakError("name the files: --files <file or folder/>... or --match <glob> (over the files of your batch)")
    return want


def verify(ws: Workspace, bid: str) -> dict:
    """`tak verify place <batch>`: every file of the batch is placed."""
    ws = ws.top
    b = next((x for x in load_batches(ws) if x["id"] == bid), None)
    if b is None:
        raise TakError(f"no test-placer batch {bid} (batches: {[x['id'] for x in load_batches(ws)]})")
    ans = answers(ws)
    miss = [f for f in b["files"] if f not in ans]
    probs: list = [checks.fail(ws, "place.unanswered", f, f"`{f}` is not placed yet (`tak place assign <module|none> "
                               f"--files {f} --why ... --name ... --evidence ...`)") for f in miss[:50]]
    if len(miss) > 50:
        probs.append(f"... and {len(miss) - 50} more files not placed")
    return ws.write_receipt(PHASE, bid, not miss, {"errors": probs, "files": len(b["files"]),
                                                    "placed": len(b["files"]) - len(miss)})


# ---------------------------------------------------------------- brief, ANALYSIS.md
def analysis_lines(ws: Workspace) -> list[str]:
    """ANALYSIS.md: how the test files were placed (by a fact, by the agent, with no answer)."""
    t = read_json(table_path(ws), default={}).get("files") or {}
    if not t:
        return []
    c = Counter(r["by"] for r in t.values())
    fact = sum(c[k] for k in ("code", "round"))
    out = ["", f"Test files placed: {fact} by a fact (a code file, the split round's choice), {c['agent']} by the "
               "test-placer agent"
               + (f", {c['last']} tests to translate with no answer in the module last in the order" if c["last"]
                  else "")
               + (f", {c['unplaced']} kept test files with no answer in no module" if c["unplaced"] else "") + "."]
    ans = answers(ws)
    none = Counter(ans[f]["why"] for f, r in t.items() if r["by"] == "agent" and r.get("module") is None and f in ans)
    for why, n in none.most_common(10):
        out.append(f"- {n} kept test files in no module: {why}")
    return out
