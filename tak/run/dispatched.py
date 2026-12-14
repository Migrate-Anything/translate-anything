"""The dispatch records, read: which units were sent out, which dispatches still run, the model a unit went out with.

The records are written by tak/driver/dispatch.py (one file a workflow sent out, .tak/dispatch/<phase>/<label>.json).
The workspace, the scratch folders and the books of the run only read them, and they sit under the driver: so the
readers are here, and need nothing but the files. (`ws` is a workspace; the class is not imported: the workspace
imports this file.)
"""

from __future__ import annotations

from pathlib import Path

from tak.core.util import read_json


def folder(ws) -> Path:
    return ws.tak / "dispatch"


def records(ws) -> list[dict]:
    """Every dispatch record of the workspace, by file name (phase, then label)."""
    d = folder(ws)
    return [read_json(p) for p in sorted(d.glob("*/*.json"))] if d.exists() else []


def all_dispatches(ws) -> list[dict]:
    return sorted(records(ws), key=lambda r: (r["started"], r["label"]))


def open_dispatches(ws) -> list[dict]:
    return [r for r in all_dispatches(ws) if r["status"] == "running"]


def is_out(ws, phase: str, uid: str) -> bool:
    """The unit is in a dispatch still running: its agent may still be at work."""
    return any(r["phase"] == phase and uid in r["units"] for r in open_dispatches(ws))


def newest_of(ws, phases: tuple[str, ...], uid: str, finished: bool = True) -> dict | None:
    """The newest dispatch record that sent the unit out in one of `phases` (`finished`: not one still running), or
    None."""
    for rec in reversed(all_dispatches(ws)):
        if rec["phase"] in phases and uid in rec["units"] and (not finished or rec["status"] != "running"):
            return rec
    return None


def unit_model(ws, phase: str, uid: str) -> dict:
    """{agent, model, effort} the newest dispatch of this unit in this phase sent it out with ({} if none)."""
    rec = newest_of(ws, (phase,), uid, finished=False)
    return (rec.get("models") or {}).get(uid, {}) if rec else {}
