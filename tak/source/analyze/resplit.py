"""The re-split of a module that failed (unit `resplit.<module>`): one round on the module's parts, checked as a
split round is (tak/source/analyze/split.py), then the split finished again with the new modules in its place.
"""

from __future__ import annotations

from tak.core.util import read_json
from tak.run.ws import Workspace
from tak.source.analyze.split import (
    _check_round,
    _descend,
    _no_split,
    _taken,
    answer_path,
    walk,
)


def resplit_parts(ws: Workspace, mid: str) -> list[str]:
    """The parts a re-split of module mid would group ([] or one part: one file, it cannot be split)."""
    m = next((x for x in walk(ws)["modules"] if x["id"] == mid), None)
    return _descend(ws, list(m["parts"])) if m else []


def verify_resplit(ws: Workspace) -> dict:
    """A module that failed, split again (unit `resplit.<module>`): one round on the module's parts, answer in
    .tak/analyze/split/resplit.<module>.json; done modules stay as they are (only this module's parts move)."""
    parts = resplit_parts(ws, ws.module)
    uid = f"resplit.{ws.module}"
    if len(parts) < 2:
        return ws.write_receipt("resplit", uid, False, {"errors": [f"module {ws.module} {_no_split(ws, parts)}"]})
    probs, info = _check_round(ws.top, parts, read_json(answer_path(ws, uid), default={}), _taken(ws.top, uid))
    groups = read_json(answer_path(ws, uid), default={}).get("groups", []) if not probs else []
    if not probs and len(groups) < 2:
        probs.append("a re-split makes two modules or more")
    return ws.write_receipt("resplit", uid, not probs, {"errors": probs, "modules": info.get("groups", []), **info})
