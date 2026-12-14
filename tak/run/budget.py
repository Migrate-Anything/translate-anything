"""How many times a thing that waits for a fix was sent back to someone, in the whole run.

A thing waits on a fix written by another agent: a failed whole build that a check holds (`build:<phase>:<holder>`),
a decision under dispute, a file no unit owns, a translated test file. Each thing may be sent back `max_attempts` times in the run, all loops
counted together, whatever its words; out of sends, it is one warning line (its words: `went`) and the run goes on.

A send carries the state of the code it was sent on (tak/testing/target/buildplace.py code_state): the same thing sent to
the same agent on the same code is not sent again, nothing changed for it to work on.

The receiver's own tries (.tak/attempts) keep their meaning: tries within one send.

File: <ws.tak>/budget.json {"things": {thing: {"sends": [{"to", "at", "state"?}], "left"?: at}}}"""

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


def out(ws: Workspace, thing: str) -> bool:
    """The thing was sent back as often as a run allows."""
    return len(sends(ws, thing)) >= ws.config["max_attempts"]


def send(ws: Workspace, thing: str, to: str, state: str | None = None) -> bool:
    """Count one send of `thing` to `to`. False, and nothing counted, when it is out of sends, or when its last send
    went to `to` on this same code (`state`): nothing changed for the receiver to work on."""
    with ws.lock("budget"):
        d = _load(ws)
        t = d["things"].setdefault(thing, {"sends": []})
        s = t["sends"]
        if len(s) >= ws.config["max_attempts"]:
            return False
        if state and s and s[-1].get("to") == to and s[-1].get("state") == state:
            return False
        s.append({"to": to, "at": now(), **({"state": state} if state else {})})
        write_json(path(ws), d)
    return True


def clear(ws: Workspace, thing: str) -> None:
    """The thing no longer waits (its check passed): a later failure starts with every send."""
    if not path(ws).exists():
        return
    with ws.lock("budget"):
        d = _load(ws)
        if d["things"].pop(thing, None) is not None:
            write_json(path(ws), d)


def went(ws: Workspace, thing: str) -> str:
    """The words of a thing's warning line once it is out of sends: how often, and to whom, it was sent back (the
    caller writes the line, its kind a name in its code: tak/run/trust.py record)."""
    s = sends(ws, thing)
    return f"sent back {len(s)} times ({', '.join(x.get('to') or '?' for x in s)})"
