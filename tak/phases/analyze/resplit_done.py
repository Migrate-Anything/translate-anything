"""A checked re-split takes the place of the module that failed (the round itself and its check are
tak/source/analyze/resplit.py): the split is finished again, the failed module's records are kept aside and its
code leaves the target."""

from __future__ import annotations

import shutil

from tak.core.util import rmtree
from tak.phases.analyze.analysismd import end_split
from tak.run.modulesjson import modules
from tak.run.ws import Workspace
from tak.source.analyze.split import answer_path
from tak.testing.target import tfiles
from tak.units.plannames import package


def apply_resplit(ws: Workspace) -> dict:
    """The checked re-split replaces the module: the failed module's records are kept aside, its crate leaves the
    target repo, and the next module of the new order starts."""

    top = ws.top
    old_ids = {m["id"] for m in modules(top).get("modules", [])}
    top.state.setdefault("resplit_from", []).append(ws.module)
    r = end_split(top, force=True)
    if not r["ok"]:
        top.state["resplit_from"].remove(ws.module)
        end_split(top, force=True)
        return r
    n = len(top.state["resplit_from"])
    shutil.move(str(ws.tak), str(ws.tak.with_name(f"{ws.module}.old-{n}")))
    crate = top.target / package(ws)["dir"]
    if crate.exists():
        rmtree(crate)
    tfiles.snapshot(top, f"tak: drop module {ws.module} for a re-split")
    born = sorted({m["id"] for m in modules(top)["modules"]} - old_ids)
    top.state.setdefault("resplit_born", []).extend(born)
    top.state["module"] = None
    top.note(f"module {ws.module} failed and was split again: {born}", "warn")
    return {"ok": True, "new_modules": born, "order": modules(top)["order"]}


def review(ws: Workspace) -> dict:
    """The review action for a re-split; `tak review` prints the same summary."""
    root = ws.root
    r = ws.receipt("resplit", f"resplit.{ws.module}")
    f = answer_path(ws, f"resplit.{ws.module}")
    return {"action": "review", "kind": "resplit", "file": str(f),
            "summary": f"Module {ws.module} failed: {ws.state.get('resplit_why')}. The module-splitter proposes "
                       f"new modules {r.get('modules')} in place of it, made of its parts (the groups are in "
                       "the file).",
            "decisions": [str(f)], "verify": f"tak verify resplit --ws {root}",
            "approve": f"tak resplit approve --ws {root}",
            "why": f"review the re-split of the failed module {ws.module}"}
