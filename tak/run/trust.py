"""What a run took although its check still failed, and how far to trust what it delivers.

A check that still fails after a unit's tries never stops the run. `settle` runs the reader the next step uses on the
unit's answer: an answer it reads is taken (receipt `warned`, ok true, its errors kept); one it cannot read is
replaced by the rules' draft when there is one; else the unit is dropped (receipt `unreadable`), and the phase goes
on without it, or stops when nothing after it can work without that one answer (the analysis, the ROOT plan).
`record` writes the other things a run goes on with: a measure that could not run (a mixed build not checked, a
translated test suite that does not build), a loop that ended with failures left, and a unit no reader comes after (a
review, the delivery) whose check still failed when its tries were spent (`dropped`, said with that reason: its
answer was read, so it is not "unreadable"). `lints` writes the advice of the lint
checks an answer still has (tak/core/checks.py): advice, never a fault.

Every case is one line of .tak/warnings.jsonl (the top workspace's; a module's line has its `module`), and one warn
note in state.json as before. REPORT.md opens with them (tak/cli/report/reportmd.py `trust_section`): how many things were
taken, from a draft, dropped or gone on with, by check and by module, and the measures counted by groups of failures,
not by runs."""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable

from tak.core.util import append_jsonl, now, one_line, read_jsonl, write_json
from tak.run.ws import Workspace

ACTIONS = ("accepted", "draft", "dropped", "gone_on", "lint", "not_measured")
SAID = {"accepted": "taken with its check still failing", "draft": "replaced by the rules' draft",
        "dropped": "dropped (their answer was not used)", "gone_on": "gone on with",
        "lint": "with advice of a lint check left at submit (no check failed)",
        "not_measured": "measures that cannot run on this target (what they check is not checked)"}


# Why a thing was dropped, for its note: the two ways it happens. A run's notes and its REPORT said "its answer could
# not be read" for both; a delivery whose check failed three times (its answer handed in and read each time) was
# reported so, and its reader looked for a broken answer file that was not there.
UNREAD = "dropped (its answer could not be read)"                   # settle: the next step's reader raised
UNPASSED = "dropped (no answer of its tries passed its check)"      # record: a unit with no reader after it


def path(ws: Workspace):
    return ws.top.tak / "warnings.jsonl"


LINT = ("lint", "lint_cleared")


def _key(line: dict) -> tuple:
    """One line per (module, phase, unit): a unit settled again has its newest word. The advice its answer was
    given (`lints`) is a line of its own, beside the unit's settled one."""
    return (line.get("module") or "", line["phase"], line["unit"],
            "lint" if line.get("action") in LINT else "")


def lines(ws: Workspace) -> list[dict]:
    """The ledger, the last line of each (module, phase, unit): a unit settled again has its newest word."""
    last: dict[tuple, dict] = {}
    for line in read_jsonl(path(ws)):
        if "phase" in line and "unit" in line:
            last.pop(_key(line), None)
            last[_key(line)] = line
    return [x for x in last.values() if x.get("action") not in ("lint_cleared", "cleared")]


def counts(ws: Workspace) -> dict[str, int]:
    c = Counter(x.get("action") for x in lines(ws))
    return {a: c[a] for a in ACTIONS if c[a]}


def _short(errors) -> list[str]:
    return [one_line(str(e), 400) for e in (errors or [])[:5]]


def _write(ws: Workspace, phase: str, uid: str, action: str, errors, nxt: str, checks=None, tries=None,
           not_run: bool = False, kind: str = "", said: str = "") -> None:
    line = {"at": now(), "phase": phase, "module": ws.module or "", "unit": uid, "action": action,
            "checks": sorted({c["check"] if isinstance(c, dict) else str(c) for c in checks or []}),
            **({"kind": kind} if kind else {}),
            "errors": _short(errors), **({"tries": tries} if tries is not None else {}),
            **({"not_run": True} if not_run else {}), "next": nxt}
    old = next((x for x in lines(ws) if _key(x) == _key(line)), None)
    if not (old and old.get("action") == action and old.get("errors") == line["errors"]):
        append_jsonl(path(ws), line)
    if action in LINT or action == "not_measured":
        return                  # advice, or a measure this target cannot run: no [warn] note, the ledger's line is enough
    top = ws.top
    msg = (f"{f'module {ws.module}: ' if ws.module else ''}{phase} {uid}: {said or SAID[action]}"
           + (f" ({line['errors'][0][:200]})" if line["errors"] else "") + (f"; {nxt}" if nxt else ""))
    top.note(msg, "warn", once=True)


def settle(ws: Workspace, phase: str, uid: str, read: Callable[[], object],
           draft: Callable[[], object] | None = None, *, next: str = "",
           dropped: str = "the phase goes on without it") -> str | None:
    """A unit out of tries: `read` (the reader of the next step, on the answer; it raises when it cannot read it)
    passes: the answer is taken; else `draft` (puts the rules' draft where the answer goes) passes: the draft is
    taken; else the unit is dropped. Returns "accepted" | "draft" | None (dropped: the phase goes on without it, or
    stops when nothing after it can work without it). `next` says what tak does with a taken answer, `dropped`
    without it. The same call again gives the same answer and no new line (a dropped unit is not read again: a person
    who fixes it runs its `tak verify`, which writes a new receipt)."""
    st = ws.receipt_state(phase, uid)
    rc = ws.receipt(phase, uid) or {"phase": phase, "unit": uid}
    if st == "ok":
        return "accepted"
    if st == "warned":
        return (rc.get("settled") or {}).get("how", "accepted")
    if st == "unreadable":
        return None
    errors = rc.get("errors") or ["no receipt: the agent never ran its check"]
    how, why = None, ""
    try:
        read()
        how = "accepted"
    except Exception as e:  # noqa: BLE001
        why = f"{type(e).__name__}: {e}"
        if draft is not None:
            try:
                draft()
                how = "draft"
            except Exception as e2:  # noqa: BLE001
                why += f"; the draft too: {type(e2).__name__}: {e2}"
    tries = ws.attempts(phase, uid)
    settled = {"how": how or "dropped", "tries": tries, "at": now(), **({"why": why} if why else {})}
    write_json(ws.receipt_path(phase, uid), {**rc, "ok": bool(how), "state": "warned" if how else "unreadable",
                                             "errors": errors, "settled": settled})
    _write(ws, phase, uid, how or "dropped", errors if how else [why, *errors], next if how else dropped,
           rc.get("checks"), tries, kind=f"{phase}.{how or 'dropped'}", said="" if how else UNREAD)
    if how != "accepted":
        lints(ws, phase, uid, [])           # the draft took the answer's place, or none is left: no advice on it
    return how


def lints(ws: Workspace, phase: str, uid: str, found: list[dict]) -> None:
    """A unit's answer just checked: the advice of its lint checks (tak/core/checks.py) is one line of the ledger,
    the newest check's word; an answer with no advice any more clears that line."""
    if found:
        _write(ws, phase, uid, "lint", [d["text"] for d in found], "", [d["check"] for d in found])
    elif path(ws).exists() and any(_key(x) == (ws.module or "", phase, uid, "lint") for x in lines(ws)):
        _write(ws, phase, uid, "lint_cleared", [], "")


def record(ws: Workspace, phase: str, uid: str, errors, next: str = "", action: str = "gone_on",
           checks=None, not_run: bool = False, *, kind: str) -> None:
    """A thing the run goes on with that is no unit's settled answer: a measure that could not run (`not_run`: a
    test suite that does not build, a mixed build not checked; what it checks is not checked), a loop that ended
    with failures left, a check of the old build the analysis still fails after its tries. `kind` names the kind of
    thing, the same in every repo and run (`<phase>.<what>`, e.g. `testfix.round_not_read`): REPORT counts the
    warnings by it when no named check failed, so what often goes wrong can be counted across runs."""
    _write(ws, phase, uid, action, errors if isinstance(errors, list) else [errors], next, checks, None, not_run,
           kind=kind, said=UNPASSED if action == "dropped" else "")


def withdraw(ws: Workspace, phase: str, uid: str, why: str) -> bool:
    """A line that `record` wrote is taken back: what it warned of was measured again later, and holds no more
    (the failures a fix loop ended with all pass in the delivered repo's own check). The file keeps both lines,
    the warning and this one with `why` (`action`: cleared); the ledger (`lines`) and REPORT.md show neither, and
    a note says it. False: the ledger has no such line."""
    key = (ws.module or "", phase, uid, "")
    if not any(_key(x) == key for x in lines(ws)):
        return False
    append_jsonl(path(ws), {"at": now(), "phase": phase, "module": ws.module or "", "unit": uid, "action": "cleared",
                            "checks": [], "errors": _short([why]), "next": ""})
    ws.top.note(f"{f'module {ws.module}: ' if ws.module else ''}{phase} {uid}: warning taken back ({why})", once=True)
    return True


def unmeasured(ws: Workspace, check: str, why: str, *, kind: str) -> None:
    """A measure of the delivered code that cannot run on this target (a profile field or a recipe command it needs
    is missing: tak/testing/unmeasured.py): one line per measure, never a fault of a unit."""
    _write(ws, "measures", check, "not_measured", [why], "what it checks is not checked", not_run=True, kind=kind)
