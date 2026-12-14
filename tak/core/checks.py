"""The names of `tak verify`'s checks, and the layer each one is in.

A check's error starts with its name in brackets (`[build] ...`), so an agent, REPORT.md and a count over many runs
can say which check failed. Every check is in one of three layers, found by three questions asked in order:
1. `protocol`: without it, can the next step still read the answer? No: it is part of what agents and tak agree on
   (a file's shape, a citation of a line that is there, every file of a batch answered, the user's word: std_only).
2. `outcome`: does it compare the new code with a real run of the old code (a build, a test, the old program's
   output)? Yes: it is a measure, the same in every language.
3. `lint`: else it is advice: it scores an answer by a rule of the kit (a profile's stub marker, a draft to match, a
   citation's line that must hold a name, a reason long enough). A rule can be wrong for a repo it never saw.
`protocol` and `outcome` fail a receipt (ok false: the agent tries again, then tak/run/trust.py settles it). A
`lint` check never does: `fail` keeps what it found in the advice list of the check being run, which the next
receipt holds (`lint`) and the warnings book counts (one line per unit, tak/run/trust.py lints); `tak lint` prints
it without writing anything. An error with no name is `protocol`. A new check answers first: which layer is it in?
A check that only asks an answer to fit a rule's mold has none, so it is not written. The checks themselves, each with
its layer and what it is for, are the table of tak/core/checks_table.py.
"""

from __future__ import annotations

from contextlib import contextmanager

from tak.core.checks_table import CHECKS


class Problem(str):
    """An error of a named check: a string (every reader of `errors` reads it as before) that knows its check and
    case, for the receipt's `checks` list."""
    check: str
    case: str

    def __new__(cls, text: str, check: str, case: str):
        p = super().__new__(cls, text)
        p.check, p.case = check, case
        return p


_advice: list[list[dict]] = [[]]     # what the lint checks of the run being checked found, until a receipt takes it


def fail(ws, check_id: str, case: str, text: str, unit: str = "") -> Problem | None:
    """The error of a check that failed for one case; None for a `lint` check: what it found is advice, kept for the
    receipt written next (or the `capture` around it), never an error. `ws` and `unit` are not read (callers pass
    them all the same)."""
    c = CHECKS[check_id]
    if c.layer == "lint":
        _advice[-1].append({"check": check_id, "case": case, "text": f"[{check_id}] {text}"})
        return None
    return Problem(f"[{check_id}] {text}", check_id, case)


def add(probs: list, ws, check_id: str, case: str, text: str, unit: str | None = None) -> None:
    """`fail`, and its error added to `probs` when there is one (a `lint` check gives none)."""
    if p := fail(ws, check_id, case, text, unit=case if unit is None else unit):
        probs.append(p)


def advice(check_id: str, case: str, text: str) -> Problem:
    """A lint finding as a named error (for a reader that lists what is left to do, tak/phases/build/verify.py
    unfinished): it is never put in a receipt's errors."""
    return Problem(f"[{check_id}] {text}", check_id, case)


def take_advice() -> list[dict]:
    out = list(_advice[-1])
    _advice[-1].clear()
    return out


@contextmanager
def capture():
    """What the lint checks find inside the block, apart from the advice of the check being run around it."""
    _advice.append([])
    try:
        yield _advice[-1]
    finally:
        _advice.pop()


def named(errors) -> list[dict]:
    """[{check, case}] of the named errors in a receipt's errors."""
    return [{"check": e.check, "case": e.case} for e in errors or [] if isinstance(e, Problem)]
