"""The book `.tak/owners`: the files a unit owns beyond its plan.

One file a unit, `.tak/owners/<unit>.json`, {"unit": "<id>", "files": [...]}. Two writers: an agent that needs a new
file asks `tak own <unit> <file>...` (tak/cli/who.py: `own`, and `drop_files` to take an entry back), and the kit
gives ROOT's integration unit the layer files the boundary-designer named that no plan took (`give_files`). Every
reader goes through `records` (who owns a file and the units of the plan, tak/units/plan.py `ownership` and
`_build`; the list of what the book gives, `by_file`), and both writers through `record_of`.

An agent may write the book from its shell, so a record can be broken. One rule for every reader (`_read`): a
record that is no JSON object, names no unit or has no list of files is left out, and so is a file that cannot be
read; an entry of `files` that is no string is left out alone. The sound records are read all the same. What was left
out is said twice: `problems` gives one sentence a file, which the plan's check hands the planner as advice
(`plan.owners_book`), and the first reader of a process writes them into the run's warnings book.

The book keeps the path as it was given. A file that was moved after that (the agent of a fix loop may move any
file) is read under the path it has now by the readers of who owns a file (tak/units/plan.py `_follow`, `ownership`;
tak/run/moved.py finds the move); `record_of`, `add` and `drop_files` work on what is written.

This file is below tak/units/plan.py, which reads the book: it imports nothing of the plans' model. What needs the
plans too is above it: `give_layer_files` (tak/phases/build/plancheck.py) and `drop_files` (tak/cli/who.py)."""

from __future__ import annotations

import json
from pathlib import Path

from tak.core.util import slug, write_json
from tak.run import trust
from tak.run.ws import Workspace
from tak.source.tree import ROOT
from tak.units.plannames import int_id


def path(ws: Workspace, uid: str) -> Path:
    """The book's file of one unit."""
    return ws.tak / "owners" / f"{slug(uid)}.json"


def _read(p: Path) -> tuple[dict | None, list[str], str]:
    """One file of the book as every reader takes it: (its record with the entries of `files` that are strings, or
    None when the record is broken; the strings `files` lists, also in a broken record that still has such a list;
    what is wrong with it, "" when nothing is)."""
    try:
        raw = json.loads(p.read_text())
    except OSError as e:
        return None, [], f"it cannot be read ({e.strerror or type(e).__name__})"
    except ValueError:
        return None, [], "it is not JSON"
    if not isinstance(raw, dict):
        return None, [], "it is not a JSON object"
    listed = raw.get("files")
    files = [f for f in listed if isinstance(f, str)] if isinstance(listed, list) else []
    if not (isinstance(raw.get("unit"), str) and raw["unit"].strip()):
        return None, files, 'it has no "unit"'
    if not isinstance(listed, list):
        return None, files, 'its "files" is not a list'
    odd = [f for f in listed if not isinstance(f, str)]
    return {**raw, "files": files}, files, (
        f'{len(odd)} {"entry" if len(odd) == 1 else "entries"} of its "files" {"is" if len(odd) == 1 else "are"} no '
        f"path ({json.dumps(odd)[:120]})" if odd else "")


def _files(ws: Workspace) -> list[Path]:
    d = ws.tak / "owners"
    return sorted(d.glob("*.json")) if d.is_dir() else []


def problems(ws: Workspace) -> list[str]:
    """What the book holds that no reader takes, one sentence a file: a broken record (left out whole), a record
    with entries that are no path (those entries left out)."""
    # Agents that had typed a path wrong in `tak own` rewrote the book from their shell (the runs are told at
    # tak/cli/who.py drop_files). A record broken that way gave the next reader a traceback ("KeyError: 'unit'"),
    # at `tak who`, `tak own` and the plan's check alike, and the reader that lists who owns a file for a failed
    # build swallowed it. These words are not measured: a step run again prints them only once an agent has broken
    # a record by hand, which no rerun can be made to do
    out = []
    for p in _files(ws):
        rec, _, wrong = _read(p)
        if wrong and rec is None:
            out.append(f"the owners book's record {p} is left out: {wrong}. The files it lists have no owner until "
                       "`tak own <unit> <file>...` gives them again (it writes the record itself: do not write "
                       "`.tak/owners` by hand)")
        elif wrong:
            out.append(f"the owners book's record {p} is read without them: {wrong}. `tak own <unit> <file>...` "
                       "writes an entry (do not write `.tak/owners` by hand)")
    return out


_NOTED: set[tuple] = set()      # what this process has written to a run's warnings book about its owners book


def records(ws: Workspace) -> list[dict]:
    """The book's sound records, by file name: {"unit": <a name>, "files": [<strings>], ...}. What is left out
    (`_read`) is one line of the run's warnings book, written by the first reader of this process that meets it."""
    read = [_read(p) for p in _files(ws)]
    if any(wrong for _, _, wrong in read) and (key := (str(ws.tak), tuple(said := problems(ws)))) not in _NOTED:
        _NOTED.add(key)
        trust.record(ws, "plan", "owners", said, next="the units own what the other records and the plans give them",
                     kind="plan.owners_unread")
    return [rec for rec, _, _ in read if rec is not None]


def record_of(ws: Workspace, uid: str) -> dict:
    """The unit's own record, to write into: as the book holds it when it is sound; else a new one, with the paths
    a broken one still lists (so `tak own` mends a record written by hand)."""
    p = path(ws, uid)
    rec, files, _ = _read(p) if p.exists() or p.is_symlink() else (None, [], "")
    return rec if rec is not None else {"unit": uid, "files": files}


def by_file(ws: Workspace) -> dict[str, str]:
    """The files `.tak/owners/<unit>.json` gives a unit beyond its plan (`tak own`, give_layer_files): file -> unit."""
    return {f: rec["unit"] for rec in records(ws) for f in rec["files"]}


def add(ws: Workspace, uid: str, files, units=None) -> dict:
    """These files written into the unit's record, which is returned. `units` (the plan's unit ids, from a writer
    that knows them): the book's broken files that are no unit's are cleared on the way (`_clear`)."""
    rec = record_of(ws, uid)
    rec["files"] = sorted(set(rec["files"]) | set(files))
    write_json(path(ws, uid), rec)
    if units is not None:
        _clear(ws, units)
    return rec


def _clear(ws: Workspace, units) -> None:
    """A broken record whose file is some unit's `<unit>.json` is mended by that unit's next `tak own` (record_of).
    One with another name is nobody's to mend, and no agent may write the book: it is removed here, and what it
    listed is kept in the run's warnings book."""
    mine = {path(ws, u).name for u in units}
    gone = []
    for p in _files(ws):
        rec, listed, wrong = _read(p)
        if rec is not None or p.name in mine:
            continue
        try:
            p.unlink()
        except OSError:
            continue
        # Not measured: written only after an agent broke the book by hand (problems, above, tells of those runs)
        gone.append(f"the owners book's file {p} is removed: {wrong}, and no unit of the plan has its name, so "
                    "`tak own` could not mend it" + (f". It listed: {', '.join(listed[:10])}" if listed else ""))
    if gone:
        trust.record(ws, "plan", "owners:removed", gone,
                     next="the files it listed have no owner until `tak own <unit> <file>...` gives them",
                     kind="plan.owners_removed")


def give_files(ws: Workspace, files: list[str]) -> str:
    """Files no unit owns, that must be written, given to ROOT's integration unit (it waits for every unit of the
    tree, so the code they call is there) in `.tak/owners` (the caller writes the line of the warnings book: layer
    files). Returns the unit."""
    uid = int_id(ROOT)
    add(ws, uid, files)
    return uid
