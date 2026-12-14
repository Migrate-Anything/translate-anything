"""Stand-in programs: is a test's check able to tell a right program from a wrong one?

A check is good when the right program passes it (every time: the baseline runs each case twice on the source) and a
wrong one fails it. tak cannot make every wrong program, but it can make the cheapest ones, in any language: a
stand-in put where the program under test is, that does nothing. An unfinished translation looks just like one (a
binary that prints nothing and exits 0; code full of todo!() that stops at once). A case that still passes with a
stand-in in place, and that ran the stand-in (it leaves a mark), is weak: its check does not depend on what the
program does. A case that never runs the program (a test program built from the old tests) is not. The case is run
for real and graded by its own check, so a check of the exit code alone is weak when the command runs the program
itself, and strong when it runs a runner that compares the program's output.

Kept suites (`programs` in their config), difftest (its `programs`) and acceptance `cli` cases run every case with
each stand-in; a weak case goes back to the agent that wrote it, and is left out only after its tries.
"""

from __future__ import annotations

import os
import stat
import tempfile
from collections.abc import Callable
from contextlib import contextmanager
from pathlib import Path

LOG = "TAK_STANDIN_LOG"     # env: a file the stand-in creates when it runs (did the case reach the program?)
KINDS = {k: f'#!/bin/sh\n[ -z "${LOG}" ] || : > "${LOG}"\nexit {code}\n'
         for k, code in (("quiet0", 0), ("quiet1", 1))}
WHAT = {"quiet0": "a program that prints nothing and exits 0", "quiet1": "a program that prints nothing and exits 1",
        "erased": "any program (the case's `normalize` rules erase the source's output: tak/testing/normalize.py)"}
REAL = ".tak-real"          # the program's own file while a stand-in is in its place

HOW = ("A weak case passes even when the program under test is replaced by a program that does nothing, so its check "
       "cannot tell a right program from a wrong one (a translation that prints nothing and exits 0 would pass it). "
       "Make the check depend on what the program does: compare its output with the source's (`same`, or "
       "`compare` with stdout; `normalize` what differs between runs: times, addresses, temp paths, pids, each rule "
       "with its `why`, and no rule that erases the whole output; compare "
       "stderr too for a case whose output is only an error message), or, when a runner of the old repo runs the "
       "case, run that runner with another program than the one under test (a copy of the source's build) and pass "
       "the program under test to it.")


def path(where: Path, kind: str) -> Path:
    """A stand-in script in `where` (a temp dir: it is made once there)."""
    p = where / f"standin-{kind}"
    if not p.exists():
        where.mkdir(parents=True, exist_ok=True)
        p.write_text(KINDS[kind])
        p.chmod(p.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return p


def first(passes: Callable[[Path], bool]) -> str | None:
    """The first stand-in a case passes with, or None: `passes(program)` runs the case with that stand-in script in
    place of its program and grades it by the case's own check (difftest, corpus and acceptance cases name their
    program; a kept suite's command reaches it inside its copy: swap())."""
    with tempfile.TemporaryDirectory(prefix="tak-standin-") as tmp:
        for kind in KINDS:
            if passes(path(Path(tmp), kind)):
                return kind
    return None


@contextmanager
def swap(root: Path, programs: list[str], kind: str):
    """The files `programs` (relative to `root`) replaced by a stand-in, and put back on the way out."""
    moved = []
    try:
        for rel in programs:
            p = root / rel
            os.replace(p, p.with_name(p.name + REAL))
            moved.append(p)
            p.write_text(KINDS[kind])
            p.chmod(0o755)
        yield
    finally:
        for p in moved:
            os.replace(p.with_name(p.name + REAL), p)


def missing(root: Path, programs: list[str]) -> list[str]:
    """The programs that are not a file in `root`."""
    return [rel for rel in programs if not (root / rel).is_file()]


def bad_path(rel) -> str:
    """Why a `programs` entry is not a path inside the copy ("" when it is)."""
    if not isinstance(rel, str) or not rel.strip():
        return "an empty path"
    if rel.startswith("/") or ".." in Path(rel).parts:
        return f"{rel} is not a path inside the copy (relative, no ..)"
    return ""
