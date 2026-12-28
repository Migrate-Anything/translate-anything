"""A fix loop as `tak next` runs it: the first round of its measure, then one master (tak/phases/common/master.py).

`step` is the whole of it, for every loop (the test-fix loop; a split repo's mixed build and its final check; a build
that fails with no file of a unit named):
1. the loop's first round is not on the disk: the measure is offered as a job;
2. nothing fails in it and nothing waits for a judge: the loop is over, no agent is sent;
3. the master is sent, a process of its own whatever route the run uses for its other agents (a session that owns
   a loop is long, and may start sub agents: tak/phases/common/master.py). A master sent again (its
   session was cut, or it came back without what its check asks) finds the result of a build of the code as it is
   now in its brief: tak runs that build first, as a job;
4. the master is back with cases left that are its own to fix by its own form (its check failed:
   tak/phases/common/master.py `verify`): it is sent again, at most config `fix_sessions` times in all, and only
   after a session that made some case pass (`spent`). A master that came back by itself goes on in the session it
   had, summed up first, where the card of the agent program says how (tak/driver/swarm.py); a session that was cut is
   followed by a new one, as before;
5. the master is back, passed or out of sessions: the loop is over. `history` reads every round the master measured
   from the disk, and `book` says what a reader of the report must know of the master itself. tak measures nothing
   after the master. Each loop says its own end in its own words, once (`close`); what two of them say alike of the
   failures left is `left`.

Why sessions are counted and reasons are not read: an agent that owns a loop ended it after one session with most
cases failing, each with a line that said its part was not written yet, and its check passed because every case had
a line. A case that fails for a fault of the measure itself, which no fix of the code makes pass, must not hold the
loop: so the master says the kind of each cause, the loop goes on only for the kinds that are its own, and a
session that makes no case pass ends it whatever the kinds say.

Not covered: see tak/phases/common/master.py.
"""

from __future__ import annotations

from collections.abc import Callable

from tak.driver import swarm
from tak.phases.common import master
from tak.phases.common.record import Kind
from tak.phases.common.send import _dispatch, _errors, _job, _settle, _unit
from tak.run import dispatched, trust
from tak.run.ws import Workspace


def step(ws: Workspace, lp: master.Loop, kind: Kind, base: int = 0, why: str = "") -> dict | None:
    """The next action of the fix loop `lp`, or None: the loop is over. `kind`: the kind of its master's unit. `base`: the round the master starts
    from (0; the round measured after the delivery sent failures back to the loop). `why`: said first in the
    dispatch's reason."""
    phase, U = lp.phase, master.UID
    if base not in lp.numbers(ws):
        # --here: the job runs the measure itself (the runner waits for a job with no time limit); without it the
        # command starts the measure in a process of its own, as it does for an agent (tak/cli/measurewait.py)
        return _job(ws, lp.measure(base) + " --here", f"round {base} of the measure: {lp.what}")
    if act := _settle(ws, phase, [U], kind):
        return act
    if not master.sent(ws, phase) and not lp.items(ws, base) and not lp.waiting(ws, base):
        return None
    if ws.is_done(phase, U) or spent(ws, lp):
        return None
    k = ws.tries(phase, U)
    if k and master.built(ws, phase).get("tries") != k:
        return _job(ws, f"fix build {phase}", "build the code as the agent before left it: the agent sent now reads "
                                              "the result in its brief")
    master.note_measure(ws, phase)
    back = _note_send(ws, lp)
    n, wait = len(lp.items(ws, base)), len(lp.waiting(ws, base))
    said = (f"{why}: " if why else "") + f"{n} cases fail in round {base} of the measure" \
        + (f", {wait} wait for a judge" if wait else "") + ": one agent owns the whole fix loop" \
        + (f" (sent again: try {k + 1})" if k else "")
    unit = _unit(U, kind)
    if back and (log := _last_log(ws, phase)):
        unit["resume"] = log
    return _dispatch(ws, phase, [unit], said, route=swarm.PROCESS)


def _failures(ws: Workspace, lp: master.Loop) -> int:
    """The failing cases of the newest round measured."""
    n = master.last(ws, lp)
    return len(lp.items(ws, n)) if n is not None else 0


def _note_send(ws: Workspace, lp: master.Loop) -> bool:
    """The master is about to be sent: the loop's state keeps how many cases failed then and how many times it had
    come back (`sends`, one entry per send, written once however often `tak next` asks). True when the session
    before this one ended by itself (the master came back; it was not cut)."""
    st = lp.state(ws)
    sends = st.setdefault("sends", [])
    k, a = ws.tries(lp.phase, master.UID), ws.attempts(lp.phase, master.UID)
    back = bool(sends) and a > sends[-1]["attempts"] if not sends or sends[-1]["tries"] != k \
        else bool(sends[-1].get("back"))
    if not sends or sends[-1]["tries"] != k:
        # what the check of the session before said: the dispatch takes the receipt away, and the brief of the
        # master sent now says it (tak/phases/common/brief_master.py `_again`)
        said = [str(e) for e in (ws.receipt(lp.phase, master.UID) or {}).get("errors") or []] if back else []
        sends.append({"tries": k, "attempts": a, "failures": _failures(ws, lp), "back": back, "said": said})
        ws.save()
    return back


def spent(ws: Workspace, lp: master.Loop) -> str | None:
    """Why the master, not done, is not sent again; None while it is. In the words of the warnings book:
    - it came back `fix_sessions` times (config), or its sessions were cut `max_interrupts` times;
    - it came back from its last session with cases left that are its own by its own form and no fewer cases
      failing than when that session began: one more session is not shown to help. A master that came back with no
      form at all, or one that cannot be read, is sent again within its sessions: that is not a session's work
      measured."""
    phase, U = lp.phase, master.UID
    cfg = ws.config
    a = ws.attempts(phase, U)
    if a >= cfg["fix_sessions"]:
        return f"it came back {a} times, all the sessions it has (config fix_sessions)"
    if ws.interrupts(phase, U) >= cfg["max_interrupts"]:
        return f"its sessions were cut {ws.interrupts(phase, U)} times (config max_interrupts)"
    sends = lp.state(ws).get("sends") or []
    rc = ws.receipt(phase, U) or {}
    if sends and a > sends[-1]["attempts"] and rc.get("own") and not _unread(rc):
        now, then = _failures(ws, lp), sends[-1]["failures"]
        if now >= then:
            return (f"its last session made no case pass ({then} failed when it began, {now} when it came back)")
    return None


def _unread(rc: dict) -> bool:
    """The master's last check failed on the form itself (none, or one that cannot be read)."""
    return any(c.get("check") in ("master.left", "master.left_form") for c in rc.get("checks") or [])


def _last_log(ws: Workspace, phase: str) -> str | None:
    """The log of the master's last session of this loop, when it is still there: what the agent program printed,
    which names the session to go on with (tak/driver/swarm.py)."""
    recs = [r for r in dispatched.all_dispatches(ws) if r.get("phase") == phase and master.UID in (r.get("units") or [])]
    if not recs:
        return None
    log = swarm.log_dir(ws, recs[-1]["label"]) / f"{master.UID}.jsonl"
    return str(log) if log.is_file() else None


def history(ws: Workspace, lp: master.Loop) -> tuple[int, list[dict]]:
    """The loop is over: every round its master measured becomes an entry of the loop's history, read from the disk,
    and the last one is the code's (`round`). (the last round, its failing cases). An entry of a round whose files
    are gone is kept as it was booked."""
    st = lp.state(ws)
    ns = lp.numbers(ws)
    n = ns[-1]
    its = lp.items(ws, n)
    hist = {h["round"]: h for h in st.get("history") or []} | {k: lp.entry(ws, k) for k in ns[:-1]} \
        | {n: lp.entry(ws, n, its)}
    st["history"] = [hist[k] for k in sorted(hist)]
    st["round"] = n
    return n, its


def close(ws: Workspace, st: dict, book: Callable[[], None]) -> None:
    """A loop's end is booked once. `book` says what the end says (its notes, its lines of the warnings book, the
    commit of the code) the first time only; the loop's state `st` then says `closed`. A step that comes back to a
    loop that ended (a run stopped on the failures left and started again, a module that cannot be split again)
    says nothing twice."""
    if st.get("closed"):
        return
    book()
    st["closed"] = True
    ws.save()


def left(ws: Workspace, what: str, phase: str, n: int, its: list[dict], later: list[str] | None = None) -> None:
    """Failures left at the end of the test-fix loop or of the final wire: a [warn] note with their keys and one
    line of the warnings book. `what`: the loop in the note's words; `phase`: the line's, `testfix` or `wire`. The
    line's kind is written out here for each (tests/core/test_trust.py: no kind is passed in a name).
    `later`: said again after the delivery (tak/phases/finish/step_finish.py _left_again), when the delivered
    repo's own check passes some of the failures the loop's end named: `its` are the ones that still fail, `later`
    the keys of the ones that pass there. The line of the warnings book takes the place of the loop's own."""
    keys = [it["key"] for it in its]
    more = (f"; {len(later)} more failed there and pass in the delivered repo's own check: " + ", ".join(later[:8])
            + (" ..." if len(later) > 8 else "")) if later else ""
    ws.note(f"{what} ended at round {n} with {len(its)} failures left: " + ", ".join(keys[:8])
            + (" ..." if len(keys) > 8 else "") + more
            + " (REPORT.md, Known failures: what its agent said of each)", "warn", once=True)
    trust.record(ws, phase, "final", [f"{len(its)} failures left in round {n} (the last one measured): "
                                      + ", ".join(keys[:8]) + more],
                 next="delivered with them (REPORT.md: Known failures)",
                 kind="wire.left_after_loop" if phase == "wire" else "testfix.left_after_loop")


def book(ws: Workspace, lp: master.Loop, n: int, its: list[dict]) -> None:
    """The warnings of a loop's end that are about its master, the same for every loop: it never handed in; it
    measured no round of its own; cases of its last round still wait for a judge."""
    phase = lp.phase
    U, base = master.UID, master.base(ws, lp)
    was_sent = master.sent(ws, phase)
    rc = ws.receipt(phase, U) or {}
    if was_sent and not ws.is_done(phase, U) and rc.get("own") and not _unread(rc):
        k = rc.get("own_kinds") or {}
        trust.record(ws, phase, U, [(f"the agent that owns the fix loop left {rc['own']} cases it says are its own to "
                                     "fix (" + ", ".join(f"{v} {w}" for w, v in sorted(k.items())) + "): "
                                     + (spent(ws, lp) or "the loop was ended"))],
                     next="the code and the rounds are taken as its last session left them",
                     kind="fix.left_own")
    elif was_sent and not ws.is_done(phase, U):
        trust.record(ws, phase, U, _errors(ws, phase, U, "the agent that owns the fix loop never handed in its work "
                                                         "(its sessions were cut)"),
                     next="the code and the rounds are taken as its last session left them",
                     kind="fix.master_no_answer")
    if was_sent and n == base and its:
        trust.record(ws, phase, "final.not_measured",
                     [(f"the agent that owns the fix loop measured no round after round {base}: the report's numbers "
                       "are those of the code before its work")], not_run=True,
                     next="what its changes did to the measure is not known", kind="fix.not_measured_after")
    if wait := lp.waiting(ws, n):
        trust.record(ws, phase, "final.not_judged",
                     [f"{len(wait)} acceptance cases of round {n} still wait for a judge's score: "
                      + ", ".join(wait[:8])], not_run=True,
                     next="counted neither as passed nor as failed", kind="fix.not_judged")
