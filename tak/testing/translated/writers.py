"""Who wrote what of the tests phase: a file of the target no unit of the plan owns, a case of a measure.

A translated test file belongs to the test unit that registered it; the target side of an acceptance snippet to its
case; a case of the difftest harness or a kept suite's commands to the unit that built that measure. `tak who`
answers by `writer_of`; a failure of a kept suite's build names its builder by `measure_of`.

These files are no code unit's. In a fix loop its one agent owns them with the rest (tak/phases/common/master.py): it changes
a test or a case when that is what is wrong. Outside a fix loop no agent changes them.
"""

from __future__ import annotations

from pathlib import Path

from tak.run.ws import Workspace
from tak.source.analyze import keptbook
from tak.testing import kept
from tak.testing.translated import testunits

TEST, SNIPPET = "test", "snippet"       # the kinds of file `writer_of` knows


def _spaces(ws: Workspace) -> list[Workspace]:
    """This workspace, and in a repo split in modules each done module's (their files are paths of the one
    target)."""
    return [ws] + (ws.done_spaces() if not ws.module else [])


def _writer(ws: Workspace, rel: str) -> tuple[str | None, list[str]]:
    """The test unit that registered this file, and the source test files it translated: this workspace's, and in a
    repo split in modules each module's (their files are paths of the one target)."""
    for w in _spaces(ws):
        for u in testunits.inventory(w).get("units", []) if testunits.inventory_path(w).exists() else []:
            if rel in testunits.registered_unit_files(w, u["id"]):
                return u["id"], list(u.get("source_files") or [])
    return None, []


def _snippets(ws: Workspace) -> dict[str, dict]:
    """The target side of each acceptance snippet case (relative to target/) -> its case: a file of the target an
    acceptance-builder wrote. None where the run has no acceptance cases (a module of a split repo: its cases are
    the top's)."""
    # not at the top: tak.testing.acceptance reaches this file through tak.testing.diff.difftest (see measure_of)
    from tak.testing import acceptance
    if not acceptance.base.active(ws):
        return {}
    out: dict[str, dict] = {}
    for c in acceptance.base.load_cases(ws):
        if c.get("kind") == "snippet" and (rel := acceptance.base.target_snippet(ws, c)):
            out.setdefault(str(Path(rel)), c)
    return out


def writer_of(ws: Workspace, rel: str) -> dict | None:
    """Who wrote a file of the target that no unit of the plan owns: {kind: "test", unit, sources} for a translated
    test file a test unit registered, {kind: "snippet", case, unit} for the target side of an acceptance snippet
    case; None for any other file (the code's, or one no agent of the tests phase wrote). The one place that knows
    it: `tak who` answers by it."""
    unit, sources = _writer(ws, rel)
    if unit is not None:
        return {"kind": TEST, "unit": unit, "sources": sources}
    if c := _snippets(ws).get(str(Path(rel))):
        return {"kind": SNIPPET, "case": c["id"], "unit": c.get("unit") or ""}
    return None


def _tak_rel(ws: Workspace, p: Path) -> str:
    return p.resolve().relative_to(ws.tak.resolve()).as_posix()


def measure_of(ws: Workspace, key: str) -> dict | None:
    """A case of a measure the harness-builder wrote: {file (under .tak: the case's file), unit (the harness
    unit), case, files (every file of the measure an agent wrote: the case's and the glue that runs it on the
    target), target_only (those only the target side reads: a change to them leaves the old code's answers as they
    are), dirs (the measure's own folders)}; a kept suite's build (`kept:<suite>:build`) is one too, its commands;
    None for another kind of key (a difftest build is no case)."""
    # not at the top: tak.testing.diff.difftest imports tak.testing.deliver, whose part rounds imports this file
    from tak.testing.diff import difftest
    if key.startswith(("diff:", "corpus:")):
        case = key.split(":", 1)[1]
        cf = difftest.dt_dir(ws) / "cases" / f"{case}.json"
        f = cf if key.startswith("diff:") and cf.is_file() else difftest.config_path(ws)
        glue, only = difftest.glue_files(ws)
        rel = _tak_rel(ws, f)
        return {"file": rel, "unit": "difftest.harness", "case": case,
                "files": sorted({rel, *(_tak_rel(ws, p) for p in glue)}),
                "target_only": [_tak_rel(ws, p) for p in only], "dirs": []}
    if key.startswith("kept:") and key.count(":") >= 2:
        _, sid, case = key.split(":", 2)
        s = next((x for x in keptbook.suites(ws) if keptbook.sid(x) == sid), None)
        if s is None:
            return None
        rel = _tak_rel(ws, keptbook.config_path(ws, s))
        return {"file": rel, "unit": keptbook.uid_of(s), "case": case,
                "files": sorted({rel, *(_tak_rel(ws, p) for p in kept.measure_files(ws, s))}),
                "target_only": [_tak_rel(ws, keptbook.target_path(ws, s))],
                "dirs": [_tak_rel(ws, keptbook.suite_dir(ws, s)) + "/"]}
    return None
