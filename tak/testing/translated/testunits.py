"""The translated tests' units: the inventory of the source test files (a unit each, its helpers and support files),
the target test files each unit registers, and the check of a unit's translation.

.tak/tests/inventory.json         tak: the units (written once, when the tests phase starts)
.tak/tests/registered/<unit>.json  tak: the target test files a unit wrote

A registered file that the agent of a fix loop moved is still that unit's translated test file: the readers here
give it under the path it has now (tak/run/moved.py). Read by its old path alone it was on no book, and the tests in
it counted as tests a unit wrote for its own code, which the deliverer is told to delete
(tak/testing/translated/owntests.py).
"""

from __future__ import annotations

import difflib
import re
from pathlib import Path

from tak.core.util import TakError, now, read_json, slug, write_json
from tak.run import moved
from tak.run.ws import Workspace
from tak.source import analyze, deps, moduletree
from tak.units.route import Router


def tests_dir(ws: Workspace) -> Path:
    return ws.tak / "tests"


def inventory_path(ws: Workspace) -> Path:
    return tests_dir(ws) / "inventory.json"


def candidate_files(ws: Workspace) -> list[str]:
    """The source test files the list of the source test files answers for: `test` files of the translated suites (analysis),
    with some text (an empty tests/__init__.py has nothing to translate)."""
    return [rel for rel in analyze.base.tests_to_translate(ws)
            if (ws.source / rel).is_file() and (ws.source / rel).read_text(errors="replace").strip()]


def unit_test_files(u: dict) -> list[str]:
    """A unit's source files that hold its test cases: not the helpers it translates for the tests that use them."""
    helpers = set(u.get("helpers") or [])
    return [f for f in u.get("source_files") or [] if f not in helpers]


def inventory(ws: Workspace, freeze: bool = False) -> dict:
    """Source test files -> translation units. The list of the source test files says which file holds tests (a unit
    each), which is a helper (it goes with the first test file that uses it; the others wait for that unit) and which
    needs no translation (no unit); a file it does not answer, or no list at all, takes the draft: a unit per file,
    the analysis's support files as support units. Written once (`freeze`, tak/phases/measure/step_measure.py: when the tests
    phase starts), then read as it is."""
    out = inventory_path(ws)
    if out.exists():
        return read_json(out)
    # not at the top: tak.testing.translated.sourcelist imports this file
    from tak.testing.translated import sourcelist as SL
    data = _build(ws, SL.file_kinds(ws))
    if freeze:
        write_json(out, data)
    return data


def _draft_kind(ws: Workspace, rel: str) -> dict:
    why = analyze.base.support_reason(ws, rel)
    return {"kind": "tests"} if why is None else {"kind": "support", "why": why}


def _build(ws: Workspace, listed: dict | None) -> dict:
    tree = moduletree.tree(ws)
    router = Router(ws, tree)
    files = candidate_files(ws)
    texts = {rel: (ws.source / rel).read_text(errors="replace") for rel in files}
    kinds = {rel: (listed or {}).get(rel) or _draft_kind(ws, rel) for rel in files}
    skipped, tests_units, sup = [], [], []
    host: dict[str, dict] = {}
    for rel in files:
        k = kinds[rel]
        if k["kind"] == "skip":
            skipped.append({"path": rel, "why": str(k.get("why") or "")})
        elif k["kind"] == "tests":
            u = {"id": f"t.{slug(rel)}", "source_files": [rel], "bytes": len(texts[rel]),
                 "candidates": router.rank(texts[rel][:40000], k=3)}
            tests_units.append(u)
            host[rel] = u
    for rel in files:
        k = kinds[rel]
        if k["kind"] != "support":
            continue
        used = set(k.get("used_by") or [])
        users = [host[f] for f in files if f in used and f in host]
        if users:       # the first user (in file order) translates it; a later user waits for an earlier one: no cycle
            first = users[0]
            first["source_files"].append(rel)
            first.setdefault("helpers", []).append(rel)
            first["bytes"] += len(texts[rel])
            for u in users[1:]:
                if first["id"] not in u.setdefault("uses", []):
                    u["uses"].append(first["id"])
        else:
            sup.append({"id": f"t.{slug(rel)}", "source_files": [rel], "bytes": len(texts[rel]),
                        "candidates": router.rank(texts[rel][:40000], k=3),
                        "support": str(k.get("why") or "") or "support file"})
    for u in tests_units:    # a support unit of its own: the tests that name it wait for it (support units wait for
        names = [s["id"] for s in sup if _names_file(texts[u["source_files"][0]], s["source_files"][0])]
        uses = u.get("uses", []) + [i for i in names if i not in u.get("uses", [])]    # none: two that name each
        if uses:                                                                       # other would hang)
            u["uses"] = uses
    units = sup + tests_units           # support first: the tests wait for them
    units += _probe_units(ws, router)
    return {"at": now(), "total_files": len(units), "units": units, "by": "list" if listed is not None else "draft",
            **({"skipped": skipped} if skipped else {})}


def _names_file(text: str, rel: str) -> bool:
    """`text` names the file `rel` the way code names a file it uses: its base name without the ending, as a whole
    word (`require('./fixtures/increments')`, `#include "common.h"`, `from helpers import x`). A file named only by
    convention (pytest's conftest.py) is not found; the order is then not kept, nothing else changes."""
    stem = Path(rel).name.split(".")[0]
    return bool(stem) and re.search(rf"(?<![\w-]){re.escape(stem)}(?![\w-])", text) is not None


def check_unit(ws: Workspace, tid: str) -> None:
    """An agent's test unit id must be in the inventory: a mistyped id would get a receipt (or registered files)
    of its own, failing in `tak status` while the real unit was never checked."""
    ids = [u["id"] for u in inventory(ws)["units"]]
    if tid not in ids:
        near = difflib.get_close_matches(tid, ids, n=3, cutoff=0.6)
        raise TakError(f"unknown test unit '{tid}'" + (f"; did you mean {', '.join(near)}?" if near else "")
                       + " (see .tak/tests/inventory.json)")


def probe_test_name(pkg: str) -> str:
    """File stem the probe tests of one facade must use, so failures route back to the facade."""
    return "deps_" + re.sub(r"[^A-Za-z0-9]+", "_", pkg).strip("_").lower()


def _probe_units(ws: Workspace, router: Router) -> list[dict]:
    """One test unit per facade with recorded probes: the real library's output is the oracle."""
    lock = deps.load_lock(ws)
    if not lock:
        return []
    impl = {}
    for u in router.units:
        impl.setdefault(u.node, u.id)
    out = []
    for name, p in sorted(lock["packages"].items()):
        rec = deps.recorded_path(ws, name)
        if not p.get("facade_node") or not rec.exists():
            continue
        n = len(read_json(rec).get("probes", {}))
        if not n:
            continue
        unit = impl.get(p["facade_node"])
        if unit:
            router.add_hint(f"test:*{probe_test_name(name)}*", unit)
        out.append({"id": f"t.deps.{slug(name)}", "package": name, "source_files": [], "probes": str(rec),
                    "est_cases": n, "bytes": 0, "test_name": probe_test_name(name),
                    "candidates": [{"unit": unit, "score": 1.0, "hint": True}] if unit else []})
    return out


def target_rel(ws: Workspace, f: str) -> str | None:
    """A path an agent gave (absolute, `target/...`, or relative to target/) as a path relative to target/;
    None if no such file exists."""
    p = Path(f)
    if p.is_absolute():
        try:
            p = p.resolve().relative_to(ws.target.resolve())
        except ValueError:
            return None
    for cand in (p, Path(*p.parts[1:]) if p.parts[:1] == ("target",) else None):
        if cand is not None and cand.parts and (ws.target / cand).is_file():
            return cand.as_posix()
    return None


def register(ws: Workspace, tid: str, files: list[str]) -> dict:
    """Add translated test files to a test unit. Paths are stored relative to target/; a path that is not
    an existing file is refused (a stale entry would fail the unit's check forever)."""
    bad = [f for f in files if target_rel(ws, f) is None]
    if bad:
        raise TakError(f"not files under {ws.target}: {bad} (give paths relative to the target root)")
    p = tests_dir(ws) / "registered" / f"{slug(tid)}.json"
    rec = read_json(p, default={"unit": tid, "files": []})
    # stale entries go; one whose file moved is kept, under the path it has now
    old = {r for f in moved.follow(ws, rec["files"]) if (r := target_rel(ws, f))}
    rec["files"] = sorted(old | {target_rel(ws, f) for f in files})
    write_json(p, rec)
    return rec


def registered_unit_files(ws: Workspace, tid: str) -> list[str]:
    """The translated files one test unit registered (relative to target/, existing ones only): a file that moved
    since, under the path it has now."""
    rec = read_json(tests_dir(ws) / "registered" / f"{slug(tid)}.json", default={"files": []})
    return [r for f in moved.follow(ws, rec.get("files", [])) if (r := target_rel(ws, f))]


def registered_written(ws: Workspace) -> dict[str, str]:
    """Every path a test unit registered, as the book writes it -> the unit (the record's file name when it names
    none)."""
    d = tests_dir(ws) / "registered"
    out: dict[str, str] = {}
    for p in sorted(d.glob("*.json")) if d.exists() else []:
        rec = read_json(p)
        for f in rec.get("files", []):
            out.setdefault(f, str(rec.get("unit") or p.stem))
    return out


def registered_files(ws: Workspace) -> set[str]:
    """Every path a test unit registered, as the book writes it, and for a file that moved since the path it has
    now too."""
    out = set(registered_written(ws))
    return out | set(moved.follow(ws, sorted(out))) if out else out


def verify_translation(ws: Workspace, tid: str) -> dict:
    """A test unit's check: the translator's map of source cases to target tests, checked by citation and by the
    runner's list, else by name (tak/testing/translated/testmap.py); a probe unit (its cases are the recorded probes, not a
    source file's): the runner sees a test in its file."""
    # not at the top: tak.testing.translated.testmap imports this file
    from tak.testing.translated import testmap
    check_unit(ws, tid)
    return testmap.check(ws, next(u for u in inventory(ws)["units"] if u["id"] == tid))
