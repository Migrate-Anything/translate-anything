"""Every kind of unit of the kit, in one table, and what is asked of it: a unit's brief, the check of its answer,
who does it.

KINDS is the folders' kinds one after the other, in the order a run goes through them (tak/phases/<group>/kinds.py;
the record is tak/phases/common/record.py). A unit is looked up by the phase it was sent in (a round's number left
off) and its id: the first record of that phase that fits. So within a phase a record that takes every other id
comes last, and the kept suites' kind (the analysis sends them, in the phase `tests`) comes before the measure's
kinds of that phase: tests/phases/test_brief_kinds.py holds both.

The brief lookup skips a record with no brief, the check lookup one with no check: a few kinds have only one of the
two, and are kept so (each says why).
"""

from __future__ import annotations

from tak.core import checks as named
from tak.core.util import TakError
from tak.phases.analyze import kinds as analyze_kinds
from tak.phases.build import kinds as build_kinds
from tak.phases.common import checks, compose, size
from tak.phases.common.record import (
    DOCS,
    DOCS_UNLESS_SPLIT,
    NO_DOCS,
    Check,
    Kind,
    base,
    first,
)
from tak.phases.deps import kinds as deps_kinds
from tak.phases.finish import kinds as finish_kinds
from tak.phases.gen import kinds as gen_kinds
from tak.phases.measure import kinds as measure_kinds
from tak.phases.modules import kinds as modules_kinds
from tak.run import scratch
from tak.run.modulesjson import split_top
from tak.run.ws import Workspace
from tak.source import moduletree

KINDS: tuple[Kind, ...] = (*analyze_kinds.KINDS, *gen_kinds.KINDS, *deps_kinds.KINDS, *build_kinds.KINDS,
                           *measure_kinds.KINDS, *modules_kinds.KINDS, *finish_kinds.KINDS)


def brief_of(phase: str, uid: str) -> Kind | None:
    """The kind whose brief unit `uid` sent in `phase` reads, or None."""
    return first(KINDS, phase, uid, "brief")


def check_of(phase: str, uid: str) -> Kind:
    """The kind whose check answers unit `uid` sent in `phase`."""
    k = first(KINDS, phase, uid, "check")
    if k is None:
        raise TakError(f"no check is known for unit `{uid}` of phase `{phase}` (tak/phases/table.py KINDS)")
    return k


def verbs() -> frozenset[str]:
    """The words of `tak verify <word>`."""
    return frozenset(k.check.verb for k in KINDS if k.check)


def by_cli(ws: Workspace, verb: str, id_: str | None, extra: list[str] | None) -> tuple[Check, str, str]:
    """`tak verify <verb> [id] [extra...]` -> (the check, the phase, the unit id)."""
    mine = [k for k in KINDS if k.check and k.check.verb == verb]
    if not mine:
        raise TakError(f"unknown verify kind {verb}")
    args = mine[0].check.args
    phase, uid = args(ws, id_, extra or []) if args else (verb, id_ or "")
    b = base(phase)
    for k in mine:
        if k.phase in (b, None) and (k.phase is None or k.fits(uid)):
            return k.check, phase, uid
    raise TakError(f"`tak verify {verb}` has no check for unit `{uid}` of phase `{phase}`")


def docs_of(phase: str, uid: str) -> str:
    """What the brief of the unit is given as the docs' tree (record.py: the tree, none, or the tree unless the
    workspace is the top of a split repo). A unit with no kind: what every brief of its phase is given, when they
    agree."""
    if k := brief_of(phase, uid):
        return k.docs
    b = base(phase)
    said = {k.docs for k in KINDS if k.phase == b and k.brief}
    return said.pop() if len(said) == 1 else DOCS


def brief(ws: Workspace, phase: str, uid: str) -> str:
    rnd = phase[len(base(phase)):]
    # before the docs / no docs here (a kept suite's unit runs right after the analysis, before the docs); a split
    # repo's acceptance runs at the repo level: no docs there
    docs = docs_of(phase, uid)
    no_tree = docs == NO_DOCS or (docs == DOCS_UNLESS_SPLIT and split_top(ws))
    tree = None if no_tree else moduletree.tree(ws)
    kind = brief_of(phase, uid)
    if kind is None:
        raise TakError(f"unknown phase {phase}")
    return compose.framed(ws, phase, uid, lambda: kind.brief(ws, tree, uid, rnd))


def shown(ws: Workspace, phase: str, uid: str) -> str:
    """The text `tak brief` prints, the one an agent reads: the brief, then the unit's scratch folder (made now). Its
    bytes are booked for REPORT.md (tak/phases/common/size.py)."""
    text = brief(ws, phase, uid)
    scratch.start(ws, phase, uid)          # the agent's own folder for try-out files, named in the brief
    text += scratch.brief_section(ws, phase, uid)
    size.book(ws, phase, uid, text)        # how big the run's briefs are (REPORT.md)
    return text


def verify_cli(ws: Workspace, verb: str, id_: str | None, extra: list[str] | None) -> dict:
    """The agent's own `tak verify <verb> ...` (and `tak lint`): the unit's check, as its agent runs it."""
    check, phase, uid = by_cli(ws, verb, id_, extra)
    return checks.run(ws, check.own or check.run, phase, uid)


def lint(ws: Workspace, verb: str, id_: str | None, extra: list[str] | None) -> dict:
    """`tak lint <kind> <unit>`: the advice of the lint checks (tak/core/checks.py) on the answer. It promises to
    write nothing, and keeps it:
    - a slow check (it builds, runs cases or tools) is not run: the advice is the one of the
      unit's last receipt. Run, such a check rebuilds and writes shared files (the old code's copy, the recorded
      answers, logs); a lint started next to a verify of the same unit wrote over it, and the difftest of a whole run
      compared nothing;
    - a fast check runs its settle form (`run`, never the agent's own `own`, which may run cases again), with no
      receipt, no line of the warnings book, no try.
    Advice never fails an answer; `tak verify` keeps what is left at submit."""
    check, phase, uid = by_cli(ws, verb, id_, extra)
    head = {"kind": verb, "unit": id_, **({"for": extra[0]} if extra else {})}
    advice = ("advice only: it never fails your answer. Act on what is right; set aside what is wrong and say why "
              "in your result's hints_ignored.")
    verify = " ".join(["tak verify", verb, *([id_] if id_ else []), *(extra or [])])
    if check.slow:
        rc = ws.receipt(phase, uid) or (ws.top.receipt(phase, uid) if ws.top is not ws else None)
        if rc is None:
            return {**head, "lint": [], "note": f"this check is slow, so lint does not run it: `{verify}` runs it and "
                                                "prints its advice"}
        lint = rc.get("lint") or []
        return {**head, "lint": lint, "from": rc.get("at"), "ok": rc.get("ok"),
                "note": f"the advice of the last `{verify}` (at {rc.get('at')}); after a change, run it again for "
                        "fresh advice. " + (advice if lint else "It had none.")}
    Workspace.dry = True
    try:
        with named.capture():
            r = checks.run(ws, check.run, phase, uid)
    finally:
        Workspace.dry = False
    lint = r.get("lint") or []
    return {**head, "lint": lint, "note": advice if lint else "no advice"}


def slow(phase: str, uid: str) -> bool:
    return check_of(phase, uid).check.slow


def settle(ws: Workspace, phase: str, uids: list[str]) -> dict[str, dict]:
    """The checks of units whose agents returned without one: {uid: receipt}. Every unit's check is found before any
    runs, so a unit with none is an error, never a build that checks nothing."""
    return checks.settle(ws, phase, {u: check_of(phase, u).check for u in uids})
