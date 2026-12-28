"""Who owns a file of the target, as `tak who` reads a path.

`rel` reads a path an agent gives as a file of the target (from the target's root, an absolute path inside it, a path
given from the workspace's folder). `written_note` says who wrote a file no unit of the plan owns that an agent of the
measure wrote (a translated test file, the target side of an acceptance snippet). `owners_of` is `tak who`'s
answer.
"""

from __future__ import annotations

import re
from pathlib import Path, PurePosixPath

from tak.core.util import TakError
from tak.run.ws import Workspace
from tak.source import moduletree
from tak.testing.diff import difftest
from tak.testing.target import tfiles
from tak.testing.translated import writers
from tak.units import plan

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
    # give to a unit. Only when no such path is in the target and the shorter one is a file there: a target may hold a
    # folder of that name (a build tool's).
    # Or when the shorter one is not there yet and the target has no folder of that name with a file of the product
    # in it (tak/testing/target/tfiles.py has_product: a build tool's folder holds none). An agent may ask of a file
    # before it is written, so "the shorter one is a file" could not help it.
    if len(rel.parts) > 1 and rel.parts[0] == ws.target.name and not (ws.target / rel).exists():
        short = PurePosixPath(*rel.parts[1:])
        if (ws.target / short).is_file() or not tfiles.has_product(ws, rel.parts[0]):
            rel = short
    return str(rel)


def written_note(ws: Workspace, f: str) -> str | None:
    """`tak who`'s answer for a file no unit of the plan owns that an agent of the measure wrote (a translated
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
    owns that an agent of the measure wrote (a translated test, an acceptance snippet's target side) is said with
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


