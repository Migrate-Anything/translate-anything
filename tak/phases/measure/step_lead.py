"""The test-fix loop while one agent, the lead, owns the writing of the code (tak/phases/measure/lead.py), as `tak next`
runs it:
1. the agent that builds the old code's half of the measure is still at work: the job that waits for it;
2. tak's own steps, no agent: the needs of the acceptance cases, the list of the tests to translate, the answers not
   recorded yet (tak/phases/measure/step_measure.py: the same as before the measure's second send);
3. the lead is sent, a process of its own whatever the run's route, with a team (tak/driver/team.py);
4. it was cut (the API, a machine that went down): it is sent again and goes on in its session. `max_interrupts` cuts
   in a row with nothing better between them end the loop;
5. it came back: the loop is over, because the lead alone chooses when to stop. When the code changed since the last
   round, tak measures a round itself, then runs the lead's check. Not passed: the run says at the head of its report,
   and in its last action, that the code is not finished. The lead is not sent again, by the delivery neither.

There is no limit of money or time: how much a repo needs is not known before it is done.
"""
from __future__ import annotations

from tak.driver import swarm
from tak.phases.common import fixloop, master
from tak.phases.common.send import _dispatch, _job, _settle, _unit, _unsettled
from tak.phases.measure import kinds as K
from tak.phases.measure import lead, measure, step_measure
from tak.phases.measure.loops import TESTFIX
from tak.run import trust
from tak.run.ws import Workspace

PHASE, U = lead.PHASE, lead.U


def step(ws: Workspace) -> dict | None:
    """The next action, or None: the loop is over."""
    st = lead.state(ws)
    if st.get("over"):
        return None
    if st.get("ending"):
        return _end(ws, st, st["ending"])
    if step_measure._lane(ws):
        return _job(ws, "side wait", "the agent that builds the measure from the old code is still at work: the agent "
                                     "that writes the new code starts from what it leaves")
    if _unsettled(ws, measure.EARLY, [measure.UID]):
        _settle(ws, measure.EARLY, [measure.UID], K.EARLY_MASTER)
    if not master.sent(ws, PHASE) and (act := step_measure._needs(ws) or step_measure._inventory(ws)
                                       or step_measure._record(ws)):
        return act
    back = ws.attempts(PHASE, U) > st.get("returns", 0)
    if back:
        return _judged(ws, st)
    if why := _cut_out(ws, st):
        return _end(ws, st, why)
    return _send(ws, st)


def _measure(ws: Workspace, st: dict, why: str) -> dict | None:
    """A round of tak's own, when the code is newer than the last one; once for each send."""
    k = ws.tries(PHASE, U)
    if lead.fresh(ws) or st.get("measured_for") == k:
        return None
    st["measured_for"] = k
    ws.save()
    n = master.last(ws, TESTFIX)
    n = 0 if n is None else n + 1
    return _job(ws, TESTFIX.measure(n) + " --here", f"round {n} of the measure: {why}")


def _judged(ws: Workspace, st: dict) -> dict | None:
    """The lead came back: its check, on a round of the code as it left it, and the loop is over either way."""
    if act := _measure(ws, st, "the code as the agent that writes it left it"):
        ws.receipt_path(PHASE, U).unlink(missing_ok=True)      # its own check ran on another round
        return act
    if ws.receipt(PHASE, U) is None:
        return _job(ws, f"settle {PHASE} {U}", "check what the agent that writes the code left: the build, the stub "
                                               "bodies, the measure")
    rc = ws.receipt(PHASE, U)
    st["returns"] = ws.attempts(PHASE, U)
    st["cuts"] = ws.interrupts(PHASE, U)
    if rc.get("ok"):
        st["over"] = True
        ws.save()
        return None
    st["last"] = rc.get("score")
    return _end(ws, st, "the agent that owned the writing of the code stopped before its check passed: "
                        + lead.words(st["last"]))


def _sign(ws: Workspace) -> list:
    """What can be told of the code with nothing run: the stub bodies left, the last round's failing cases."""
    n = master.last(ws, TESTFIX)
    return [sum(lead.stubs_left(ws, lead.code_files(ws)).values()),
            len(TESTFIX.items(ws, n)) if n is not None else None]


def _cut_out(ws: Workspace, st: dict) -> str | None:
    """The lead's sessions were cut `max_interrupts` times in a row and the code is no better than at the first."""
    cuts = ws.interrupts(PHASE, U)
    sign = _sign(ws)
    if "sign" not in st or lead.key(sign) < lead.key(st["sign"]):
        st["sign"], st["cuts"] = sign, cuts
        ws.save()
    if cuts - st.get("cuts", 0) < ws.config["max_interrupts"]:
        return None
    rc = ws.receipt(PHASE, U) or {}
    st["last"] = rc.get("score") or st.get("last")
    return (f"the sessions of the agent that owned the writing of the code were cut {cuts - st.get('cuts', 0)} times in "
            "a row (config max_interrupts) with nothing better between them")


def _end(ws: Workspace, st: dict, why: str) -> dict | None:
    """The loop is over and the code is not done. Its last round is of the code as it is: what that round says is for
    the report, and opens the loop no more."""
    st["ending"] = why
    ws.save()
    if act := _measure(ws, st, "the code as it is delivered, not finished"):
        return act
    st["over"], st["unfinished"] = True, why
    ws.save()
    ws.note(f"the new code is NOT finished: {why}", "warn", once=True)
    trust.record(ws, PHASE, U, [why], next="the code is delivered as it is (config testfix.on_left)",
                 kind="lead.unfinished")
    return None


def _send(ws: Workspace, st: dict) -> dict:
    k = ws.tries(PHASE, U)
    if k and master.built(ws, PHASE).get("tries") != k:
        return _job(ws, f"fix build {PHASE}", "build the code as it was left: the agent sent now reads the result in "
                                              "its brief")
    master.note_measure(ws, PHASE)
    back = fixloop._note_send(ws, TESTFIX)
    unit = {**_unit(U, K.TESTFIX_MASTER), "team": True, "go_on": True}
    if k and (log := fixloop._last_log(ws, PHASE)):
        unit |= {"resume": log, "compact": back}        # a session cut in the middle goes on as it was
    return _dispatch(ws, PHASE, [unit], "one agent owns the writing of the code until the measure says it is done"
                     + (" (its session was cut: it goes on)" if k else ""), route=swarm.PROCESS)


def book(ws: Workspace, n: int, its: list[dict]) -> None:
    """The warnings of the loop's end that are the lead's: the parts of the measure it left, with its words."""
    said = master.reasons(ws, PHASE, list(lead.left_names(ws)))
    for p in lead.parts_left(ws):
        step_measure._part_left(ws, p, said.get(lead.PART + p.key, ""))
    for f in measure.told(ws, PHASE) or []:
        step_measure._found_left(ws, f, "(its result says what it left)")
    if wait := TESTFIX.waiting(ws, n):
        trust.record(ws, PHASE, "final.not_judged",
                     [f"{len(wait)} acceptance cases of round {n} still wait for a judge's score: "
                      + ", ".join(wait[:8])], not_run=True,
                     next="counted neither as passed nor as failed", kind="fix.not_judged")
