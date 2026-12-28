"""How many times a decision under dispute was sent back to the planner that wrote it, in the whole run.

Each may be sent back `max_attempts` times in the run, whatever its words; out of sends, it is one warning line (its
words: `went`) and the run goes on. The receiver's own tries (.tak/attempts) keep their meaning: tries within one send.

File: <ws.tak>/budget.json {"things": {thing: {"sends": [{"to", "at"}]}}}"""

from __future__ import annotations

from tak.core.util import now, read_json, write_json
from tak.run.ws import Workspace


def path(ws: Workspace):
    return ws.tak / "budget.json"


def _load(ws: Workspace) -> dict:
    d = read_json(path(ws), default={}) or {}
    d.setdefault("things", {})
    return d


def sends(ws: Workspace, thing: str) -> list[dict]:
    return list((_load(ws)["things"].get(thing) or {}).get("sends") or [])


def send(ws: Workspace, thing: str, to: str) -> bool:
    """Count one send of `thing` to `to`. False, and nothing counted, when it is out of sends."""
    with ws.lock("budget"):
        d = _load(ws)
        s = d["things"].setdefault(thing, {"sends": []})["sends"]
        if len(s) >= ws.config["max_attempts"]:
            return False
        s.append({"to": to, "at": now()})
        write_json(path(ws), d)
    return True


def went(ws: Workspace, thing: str) -> str:
    """The words of a thing's warning line once it is out of sends: how often, and to whom, it was sent back (the
    caller writes the line, its kind a name in its code: tak/run/trust.py record)."""
    s = sends(ws, thing)
    return f"sent back {len(s)} times ({', '.join(x.get('to') or '?' for x in s)})"
