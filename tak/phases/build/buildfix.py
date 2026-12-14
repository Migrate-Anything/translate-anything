"""The check of the build's master (unit `master` of phase `buildfix`): the agent sent for a failed build whose
errors name no file of a unit (tak/testing/target/buildplace.py holds the failure and counts its tries)."""

from __future__ import annotations

from tak.phases.common import master
from tak.run.ws import Workspace
from tak.testing.target import buildplace
from tak.testing.target.targetbuild import build


def verify_master(ws: Workspace, uid: str | None = None) -> dict:
    """`tak verify master buildfix`: the check of the build's master. The workspace is built once more: the failure
    the master was sent for must be gone. Another failure in its place is not this check's: the holding check reads
    it next, and sends it back or not by its own count."""
    res = build(ws)
    res.pop("error_index", None)
    probs = buildplace.unit_problems(ws, master.UID, res)
    return ws.write_receipt(buildplace.PHASE, uid or master.UID, not probs, {"errors": probs, "build_ok": bool(res["ok"])})
