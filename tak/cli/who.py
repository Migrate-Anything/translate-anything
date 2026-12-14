"""Who owns a file of the target, as `tak who` and `tak own` read a path.

`rel` reads a path an agent gives as a file of the target (from the target's root, an absolute path inside it, a path
given from the workspace's folder). `written_note` says who wrote a file no unit of the plan owns that an agent of the
tests phase wrote (a translated test file, the target side of an acceptance snippet). `owners_of` is `tak who`'s
answer, `own` books new files of a unit (`tak own`) in `.tak/owners` (tak/units/ownbook.py) and `drop_files` takes an
entry back.

No unit fixes code after implement: the one agent of each fix loop owns every file of the target, so no unit has to
report a fix that belongs to another unit's file.
"""

from __future__ import annotations

import re
from pathlib import Path, PurePosixPath

from tak.boundary import design
from tak.core.util import TakError, write_json
from tak.run.ws import Workspace
from tak.source import moduletree
from tak.testing.diff import difftest
from tak.testing.target import tfiles
from tak.testing.translated import writers
from tak.units import ownbook, plan

LINE = re.compile(r":\d+(?:-\d+)?$")       # a line or a range after a file


def rel(ws: Workspace, f: str) -> str:
    """The file as a path relative to the target; TakError when it is outside."""

    p = Path(f)
    if p.is_absolute():
        try:
            p = p.resolve().relative_to(ws.target.resolve())
        except ValueError as e:
            raise TakError(f"{f} is not a path inside the target ({ws.target})") from e
    rel = PurePosixPath(p.as_posix())
    if not rel.parts or ".." in rel.parts or str(rel) in (".", ""):
        raise TakError(f"{f}: give a file of the target, as a path relative to {ws.target}")
    # a path given from the workspace's folder (`target/tests/x.rs`): the file it names is the target's. Agents sent a
    # translated test file back this way and it was booked as a file missing from the target, for ROOT's planner to
    # give to a unit (measured: 2 of 5 for one fixer on Codex, 1 of 5 on Claude Code). Only when no such path is in the
    # target and the shorter one is a file there: a target may hold a folder of that name (a build tool's).
    # Or when the shorter one is not there yet and the target has no folder of that name with a file of the product
    # in it (tak/testing/target/tfiles.py has_product: a build tool's folder holds none). `tak own` names a file before it is
    # written, so "the shorter one is a file" could not help it: a fixer on Claude Code typed `tak own <unit>
    # target/<new file>`, the string was booked as it was, and the unit's check failed on "missing file
    # target/<new file>" to its last try, its build passing; two agents then edited the book from the shell
    # (measured: a ghost entry or a book written from the shell in 7 of the 8 tries that called `tak own` without
    # it, 0 of 5 with it)
    if len(rel.parts) > 1 and rel.parts[0] == ws.target.name and not (ws.target / rel).exists():
        short = PurePosixPath(*rel.parts[1:])
        if (ws.target / short).is_file() or not tfiles.has_product(ws, rel.parts[0]):
            rel = short
    return str(rel)


def written_note(ws: Workspace, f: str) -> str | None:
    """`tak who`'s answer for a file no unit of the plan owns that an agent of the tests phase wrote (a translated
    test file, the target side of an acceptance snippet): who wrote it. None for any other file. Said since a fixer
    (a run on Codex) asked `tak who` of a test file and of a snippet, was told `null` for both, wrote "those test
    files have no owning unit" and ended with nothing handed in."""
    try:
        r = rel(ws, LINE.sub("", f))
    except TakError:
        return None
    w = writers.writer_of(ws, r)
    if not w:
        return None
    return "no unit of the plan: " + _written(w)


def _written(w: dict) -> str:
    return (f"a translated test file, written by test unit `{w['unit']}`" if w["kind"] == writers.TEST else
            f"the target side of acceptance snippet case `{w['case']}`" + (f", written by `{w['unit']}`" if w["unit"]
                                                                          else ""))


def owners_of(ws: Workspace, files: list[str]) -> dict:
    """`tak who <file>...`: the unit that owns each target file, or none, without changing ownership. A file no unit
    owns that an agent of the tests phase wrote (a translated test, an acceptance snippet's target side) is said with
    its writer (written_note)."""
    owners = plan.ownership(ws, moduletree.tree(ws))

    def read(f):                        # as a path of the target (as given, when it is none)
        try:
            return rel(ws, f)
        except TakError:
            return f

    def measure(f):
        return difftest.measure_owner(ws, f) or difftest.measure_owner(ws, read(f))
    return {f: owners.get(f) or owners.get(read(f)) or (f"the measure's (difftest program `{m}`)" if (m := measure(f))
                                                        else written_note(ws, f)) for f in files}


def own(ws: Workspace, unit: str, files: list[str], drop: bool = False) -> dict:
    """`tak own <unit> <file>...`: new files of a unit, kept in `.tak/owners/<unit>.json`. Each path is read as `tak
    who` reads it (rel: from the target's root; an absolute path inside it; a path given from the workspace's
    folder), and what is checked and kept is the path as read, never the string typed. `read_as` (last in the answer,
    never in the book) names each path that was read as another. `drop` takes back entries never written
    (drop_files)."""
    tree = moduletree.tree(ws)
    if plan.find_unit(ws, tree, unit) is None:
        raise TakError(f"unknown unit {unit}")
    if drop:
        return drop_files(ws, unit, files)
    # a folder keeps its last `/`: the books tell a folder from a file by it (tak/testing/target/tfiles.py held)
    read = {f: rel(ws, f) + ("/" if f.endswith("/") else "") for f in files}
    mine = list(dict.fromkeys(read.values()))
    # what the books write, not where a moved file is today (tak/run/moved.py): a unit may take, by this command,
    # the path a file of another unit moved to, and what is written then wins
    owners = plan.ownership(ws, tree, follow=False)
    clash = [f for f in mine if owners.get(f) not in (None, unit)]
    if clash:
        raise TakError(f"already owned by other units: {[(f, owners[f]) for f in clash]}")
    if theirs := [(f, m) for f in mine if (m := difftest.measure_owner(ws, f))]:
        raise TakError(f"files of a measure, not of the product: {theirs[:10]} (the difftest harness names them in its "
                       "programs' target_files; the delivery leaves them out). No unit owns them; to ask who owns a "
                       "file use `tak who <file>`")
    rec = ownbook.add(ws, unit, mine, units={u.id for u in plan.build_units(ws, tree)})
    other = {f: r for f, r in read.items() if r != f}
    return {"ok": True, **rec, **({"read_as": other} if other else {})}


def drop_files(ws: Workspace, uid: str, files: list[str]) -> dict:
    """`tak own <unit> --drop <file>...`: entries of the unit's `.tak/owners` book taken back. Only an entry `tak
    own` wrote for a file that was never written: a file of the plan is the planner's, a file that is there stays
    its unit's, and a file the kit gave must be written (kit_given). An entry is found as the book holds it (an old
    book keeps the string an agent typed) or as tak reads the path today."""
    # A fixer typed two paths wrong in `tak own`, gave the right ones next, and its check kept failing on "missing
    # file" for the wrong ones, its build passing: it looked for an undo in `tak own --help` (3 of the 4 agents this
    # happened to did), found none, and handed in "tak own has no undo"; two others rewrote the book from the shell
    # (wrong 4 of 5 before `tak own` read a path given from the workspace's folder, 0 of 5 after). This command's
    # words are not measured: with that fix, no try of the 5 had an entry to take back
    rec = ownbook.record_of(ws, uid)
    have = rec["files"]
    unit = plan.find_unit(ws, moduletree.tree(ws), uid)
    planned = set(unit.owned_files if unit is not None else []) - set(have)
    given = kit_given(ws)
    drop, bad = [], []
    for f in files:
        names = [f, f.rstrip("/"), f.rstrip("/") + "/"]
        try:
            r = rel(ws, f)
            names += [r, r + "/"]
        except TakError:
            pass
        e = next((n for n in names if n in have), None)
        if e is None:
            bad.append(f"`{f}` is a file of {uid}'s plan, not one `tak own` gave it: it stays" if set(names) & planned
                       else f"`{f}` is not a file `tak own` gave {uid} (its entries: {have[:20]})")
        elif (ws.target / e).exists() or (ws.target / e).is_symlink():
            bad.append(f"`{e}` is there in the target: a file that is written stays its unit's (remove the file "
                       "first when no code needs it any more)")
        elif e.rstrip("/") in given:
            bad.append(f"`{e}` was given to {uid} because the target must have it: write it")
        else:
            drop.append(e)
    if bad:
        raise TakError("not dropped: " + "; ".join(bad))
    rec["files"] = sorted(set(have) - set(drop))
    write_json(ownbook.path(ws, uid), rec)
    return {"ok": True, **rec, "dropped": sorted(set(drop))}


def kit_given(ws: Workspace) -> set[str]:
    """The files of `.tak/owners` that are there because the target must have them, not because a unit asked for
    them with `tak own`: the layer files the boundary-designer named (give_layer_files)."""
    return set(design.layer_files(ws))
