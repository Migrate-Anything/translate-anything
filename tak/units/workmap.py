"""The map of the work: which part of the new code translates which source files, in which files, who is at it.

`.tak/work/map.json`, one for the run (one a module, in a split repo), made from the plans when the skeleton is written
and one agent, the lead, takes over the writing of the code (tak/phases/measure/lead.py). From then on it is the only split there is: `build_units` and `ownership`
(tak/units/plan.py) read it in place of the plans' units, so every later step and the report follow it.

  {"parts": {"<id>": {"kind": "impl" | "int", "node": "<the module of the docs' tree>", "sources": [source files],
                      "files": [target files], "who": "<name>", "state": "open" | "doing" | "done", "note": "..."}},
   "dropped": {"<source file>": "<why no part translates it>"}}

The lead changes it with `tak map set` (parts joined, split, given other files, taken away). One rule is held: a
source file of the map is in a part or in `dropped` with a reason, so that no file is lost without a word. And `done`
is refused while a file of the part is missing or holds a stub body of the scaffold; how many it holds is counted
each time the map is printed, never taken from what somebody wrote.

Not covered: whether a part's code does what its sources do (the measure says that); two parts that name one target
file (printed as `shared`, not refused: a wiring file may be of several).

This file is below tak/units/plan.py, which reads it: it imports nothing of the plans' model.
"""
from __future__ import annotations

from pathlib import Path, PurePosixPath

from tak.core.util import TakError, now, read_json, write_json
from tak.run.codefiles import tagged_stubs
from tak.run.ws import Workspace

STATES = ("open", "doing", "done")
KINDS = ("impl", "int")
FIELDS = {"kind": str, "node": str, "sources": list, "files": list, "who": str, "state": str, "note": str}
NEW = {"kind": "impl", "node": "ROOT", "sources": [], "files": [], "who": "", "state": "open", "note": ""}


def path(ws: Workspace) -> Path:
    return ws.tak / "work" / "map.json"


def load(ws: Workspace) -> dict | None:
    """The map, or None: the plans' units stand."""
    return read_json(path(ws), default=None)


def seed(ws: Workspace, parts: dict[str, dict], dropped: dict[str, str]) -> dict:
    """The first map, from the plans. Written once."""
    with ws.lock("map"):
        if m := load(ws):
            return m
        m = {"at": now(), "parts": {k: {**NEW, **p} for k, p in parts.items()}, "dropped": dict(dropped)}
        write_json(path(ws), m)
    return m


def _sources(m: dict) -> set[str]:
    return {f for p in m["parts"].values() for f in p["sources"]} | set(m["dropped"])


def _rel(f) -> bool:
    return isinstance(f, str) and bool(f.strip()) and not PurePosixPath(f).is_absolute() \
        and ".." not in PurePosixPath(f).parts


def measured(ws: Workspace, p: dict) -> dict:
    """What tak counts of a part now: its files that are not there, the scaffold's stub bodies still in them."""
    prof, stubs, missing = ws.profile.target, 0, []
    for f in p["files"]:
        q = ws.target / f
        if not q.exists():
            missing.append(f)
        elif q.is_file() and any(f.endswith(e) for e in prof.exts):
            stubs += tagged_stubs(q.read_text(errors="replace"), prof.stub_markers)
    return {**({"stub_bodies": stubs} if stubs else {}), **({"missing_files": missing} if missing else {})}


def _fields(uid: str, d) -> list[str]:
    if not isinstance(d, dict):
        return [f"part `{uid}` is no object (null takes it away)"]
    out = [f"part `{uid}`: no field `{k}` (there are: {', '.join(FIELDS)})" for k in d if k not in FIELDS]
    out += [f"part `{uid}`: `{k}` is no {t.__name__}" for k, t in FIELDS.items() if k in d and not isinstance(d[k], t)]
    if out:
        return out
    out += [f"part `{uid}`: `{f}` is no path inside the repo" for k in ("sources", "files") for f in d.get(k, [])
            if not _rel(f)]
    if d.get("state", "open") not in STATES:
        out.append(f"part `{uid}`: state `{d['state']}` is none of {', '.join(STATES)}")
    if d.get("kind", "impl") not in KINDS:
        out.append(f"part `{uid}`: kind `{d['kind']}` is none of {', '.join(KINDS)}")
    return out


def change(ws: Workspace, new, nodes: set[str]) -> dict:
    """`tak map set`: {"parts": {id: the fields to change, or null}, "dropped": {source: why, or null}} put over the
    map, or refused whole with every reason. `nodes`: the modules a part may be of."""
    if not isinstance(new, dict) or set(new) - {"parts", "dropped"} or \
            not all(isinstance(new.get(k, {}), dict) for k in ("parts", "dropped")):
        raise TakError('the change is {"parts": {"<id>": {fields to change} or null}, "dropped": {"<source file>": '
                       '"<why>" or null}}')
    with ws.lock("map"):
        m = load(ws)
        if m is None:
            raise TakError("there is no map of the work yet: it is made when the skeleton is written")
        bad, had = [], _sources(m)
        parts, dropped = {k: dict(v) for k, v in m["parts"].items()}, dict(m["dropped"])
        for uid, d in (new.get("parts") or {}).items():
            if d is None:
                parts.pop(uid, None)
            elif not uid.strip() or (errs := _fields(uid, d)):
                bad += errs if uid.strip() else ["a part has no name"]
            else:
                parts[uid] = {**(parts.get(uid) or NEW), **d}
                if parts[uid]["node"] not in nodes:
                    bad.append(f"part `{uid}`: `{parts[uid]['node']}` is no module of the source's docs (ROOT is one)")
        for f, why in (new.get("dropped") or {}).items():
            if why is None:
                dropped.pop(f, None)
            elif not isinstance(why, str) or not why.strip():
                bad.append(f"dropped `{f}`: say why no part translates it")
            else:
                dropped[f] = why
        out = {"at": now(), "parts": parts, "dropped": dropped}
        if not bad:
            has = _sources(out)
            if lost := sorted(had - has):
                bad.append(f"{len(lost)} source files would be in no part: {', '.join(lost[:12])}"
                           f"{' ...' if len(lost) > 12 else ''}. Give each to a part, or name it in `dropped` with why")
            if odd := sorted(f for f in has - had if not (ws.source / f).is_file()):
                bad.append(f"no such files in the source repo: {', '.join(odd[:12])}")
            for uid in new.get("parts") or {}:
                if (p := parts.get(uid)) and p["state"] == "done" and (left := measured(ws, p)):
                    bad.append(f"part `{uid}` is not done: {left}")
        if bad:
            raise TakError("the map is not changed: " + "; ".join(bad))
        write_json(path(ws), out)
    return {"ok": True, "parts": len(parts), "dropped": len(dropped)}


def taken_by(ws: Workspace, ids: list[str], who: str) -> None:
    """The parts `ids` are `who`'s now, and at work."""
    with ws.lock("map"):
        m = load(ws)
        if miss := [i for i in ids if i not in ((m or {}).get("parts") or {})]:
            raise TakError(f"no such part of the map: {', '.join(miss)} (`tak map show` prints them)")
        for i in ids:
            m["parts"][i] |= {"who": who, "state": "doing"}
        write_json(path(ws), m)


def show(ws: Workspace, ids: list[str] = ()) -> dict:
    """`tak map show [<part>...]`: the map, with what tak counts of each part now."""
    m = load(ws)
    if m is None:
        raise TakError("there is no map of the work yet: it is made when the skeleton is written")
    if miss := [i for i in ids if i not in m["parts"]]:
        raise TakError(f"no such part: {', '.join(miss)}")
    held: dict[str, list[str]] = {}
    for uid, p in m["parts"].items():
        for f in p["files"]:
            held.setdefault(f, []).append(uid)
    shared = {f: us for f, us in held.items() if len(us) > 1}
    rows = {uid: {**{k: v for k, v in p.items() if v not in ("", [])}, **measured(ws, p)}
            for uid, p in m["parts"].items() if not ids or uid in ids}
    return {"parts": rows, **({} if ids else {"dropped": m["dropped"], **({"shared": shared} if shared else {})})}
