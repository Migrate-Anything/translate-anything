"""The done modules a mixed build's fix loop changed, their own tests run again (`recheck`).

The agent of a mixed build's fix loop (tak/phases/modules/hybrid.py) may change the files of a module done before. The
first round keeps a hash of each done module's files (`keep_done_files`); a later round runs the translated tests and
difftest of each done module whose files changed (`recheck`), and what passed in that module's delivered round and
fails now is a failure of the round (`recheck_items`).

.tak/modules/<id>/integrate/done_before.json       tak: each done module's files -> hash, at the first round
.tak/modules/<id>/integrate/round_<r>/recheck.json  tak: round r's recheck (and recheck_<m>_{tests,difftest}.json)
"""

from __future__ import annotations

import hashlib
import os
from pathlib import Path

from tak.core import logs
from tak.core.util import read_json, write_json
from tak.run.ws import ModuleWorkspace, Workspace
from tak.source import moduletree
from tak.testing import leftout
from tak.testing import rounds as test_rounds
from tak.testing.diff import difftest
from tak.testing.target import tfiles
from tak.testing.translated import tests
from tak.units.plannames import package
from tak.units.route import Router


def _idir(ws: Workspace) -> Path:
    """The module's folder of the mixed build (tak/phases/modules/hybrid.py `idir`: this file sits below hybrid)."""
    return ws.tak / "integrate"


def _round_dir(ws: Workspace, r: int) -> Path:
    return _idir(ws) / f"round_{r}"


def done_files(ws: Workspace) -> dict[str, dict[str, str]]:
    """Each done module (not this one) -> its files in the target (its folder, as tak reads the target's files:
    tak/testing/target/tfiles.py `listed`, no build output) -> a hash of their content."""

    top = ws.top
    out = {}
    fs = None
    for m in top.modules_done:
        d = package(ws, m)["dir"]
        if m == ws.module or not (top.target / d).is_dir():
            continue
        if fs is None:
            fs = tfiles.listed(ws)
        pre = os.path.normpath(d) + "/"
        out[m] = {f: hashlib.sha1((top.target / f).read_bytes()).hexdigest()
                  for f in fs if (pre == "./" or f.startswith(pre)) and (top.target / f).is_file()}
    return out


def done_before_path(ws: Workspace) -> Path:
    return _idir(ws) / "done_before.json"


def keep_done_files(ws: Workspace) -> None:
    """The done modules' files as they are, written once: when the mixed build's first round is measured, before
    any agent of its fix loop is sent."""
    p = done_before_path(ws)
    if not p.exists():
        write_json(p, done_files(ws))


def changed_done(ws: Workspace) -> dict[str, list[str]]:
    """The done modules whose files differ from what they were when the mixed build's first round was measured ->
    the files (added, changed or removed)."""
    before = read_json(done_before_path(ws), default=None)
    if before is None:
        return {}
    out = {}
    for m, fs in done_files(ws).items():
        old = before.get(m, {})
        if ch := sorted(f for f in old.keys() | fs.keys() if old.get(f) != fs.get(f)):
            out[m] = ch
    return out


def recheck_path(ws: Workspace, r: int) -> Path:
    return _round_dir(ws, r) / "recheck.json"


def _best(mw: Workspace) -> int | None:
    return test_rounds.delivered(mw)


def recheck(ws: Workspace, r: int) -> dict:
    """A part of round r's measure (`run_round`): each done module whose files changed since the mixed build's first
    round, its translated tests and difftest run again (into this module's records, not into the done module's
    rounds) and compared with its delivered round: {module: {"files", "tests": [passed, total], "difftest":
    [matched, total], "broken": [...]}}. {} when no done module changed."""
    p = recheck_path(ws, r)
    if p.exists():
        return read_json(p)
    top, out = ws.top, {}
    for m, files in changed_done(ws).items():
        mw = ModuleWorkspace(top, m)
        best = _best(mw)
        t = tests.run_tests(mw, 0, out=_round_dir(ws, r) / f"recheck_{m}_tests.json")
        d = difftest.run_cases(mw, 0, out=_round_dir(ws, r) / f"recheck_{m}_difftest.json")
        bt = read_json(tests.results_path(mw, best), default={}) if best is not None else {}
        bd = read_json(difftest.results_path(mw, best), default={}) if best is not None else {}
        gone = leftout.names(leftout.rows(mw, owners=[tests]), ("skipped_by_source", "not_applicable"))
        mine = [x for x in t.get("tests", []) if (x["path"] == m or x["path"].startswith(m + "/"))
                and not leftout.match(gone, x["name"])]                  # left out on purpose: not in the pair
        was = {(x["path"], x["name"]) for x in bt.get("tests", []) if x["status"] == "pass"}
        broken = [{"kind": "test", "path": x["path"], "name": x["name"], "detail": x.get("stdout", "")}
                  for x in mine if (x["path"], x["name"]) in was and x["status"] != "pass"]
        if t.get("build_error") and was:
            broken.append({"kind": "test_build", "detail": t["build_error"]})
        if bd.get("total"):
            off = {x["id"] for x in bd.get("mismatches", [])} | set(bd.get("flaky", [])) \
                | set(bd.get("source_did_not_run", [])) | set(bd.get("weak", [])) | set(bd.get("left_out") or {})
            broken += [{"kind": "difftest", "id": x["id"], "detail": str(x.get("fields") or x.get("detail") or "")}
                       for x in d.get("mismatches", []) if x["id"] not in off]
            if d.get("build_error"):
                broken.append({"kind": "difftest_build", "detail": logs.excerpt(difftest.build_error_text(
                    d["build_error"]), 3000)})
        out[m] = {"files": files, "best_round": best, "tests": [sum(x["status"] == "pass" for x in mine), len(mine)],
                  "difftest": [d.get("matched", 0), d.get("total", 0)], "broken": broken}
    if out:
        write_json(p, out)
    return out


def recheck_items(ws: Workspace, r: int) -> list[dict]:
    """The tests of done modules that fail in round r and passed in the module's delivered round, as failures of
    the round."""
    res = read_json(recheck_path(ws, r), default={})
    if not res:
        return []
    router = Router(ws, moduletree.tree(ws))
    items = []
    for m, x in res.items():
        files = ", ".join(x["files"][:5]) + (" ..." if len(x["files"]) > 5 else "")
        for b in x["broken"]:
            what = (f"{b['path']}${b['name']}" if b["kind"] == "test" else f"difftest:{b['id']}"
                    if b["kind"] == "difftest" else b["kind"])
            key = f"recheck:{m}:{what}"
            text = f"{m} {what} {b['detail'][:2000]}"
            items.append({"key": key, "kind": "recheck", "module": m, "detail": logs.excerpt(b["detail"], 6000),
                          "files": x["files"],
                          "why": f"the mixed build's fix loop changed module {m}'s files ({files}), a module done "
                                 f"before; its {what} passed in its delivered test round and fails in round {r}: "
                                 f"the change broke it. Fix it in {m}'s code, keeping the mixed build's cases "
                                 "passing",
                          "candidates": router.rank(text, key=key)})
    return items
