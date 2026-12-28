"""The end of a run: materials, the delivery, the report, done."""

from __future__ import annotations

from tak.core.util import rmtree, stop_inside
from tak.phases.common import fixloop, master
from tak.phases.common.send import _errors, _job, _out, _send, _settle, forget
from tak.phases.finish import kinds as K
from tak.phases.finish import matcheck
from tak.phases.measure import lead
from tak.phases.measure.loops import TESTFIX
from tak.phases.modules.loops import WIREFIX
from tak.run import delivercontract, trust
from tak.source import materials
from tak.testing import deliver
from tak.testing.translated import owntests


def _materials(ws):
    """README, docs, licence, images...: one agent gives every non-code file a verdict, tak copies, writers
    rewrite, reviewers check the rewrites (one fix round). Files a tool made are left for the user (REPORT.md)."""
    P = materials.PHASE
    if not materials.inventory(ws)["files"]:
        ws.note("materials: the source has no non-code files")
        ws.set_phase("deliver")
        return None
    if act := _send(ws, P, [materials.PLAN], K.MATERIALS,
                    lambda _: f"decide what happens to each of the source's {len(materials.inventory(ws)['files'])} "
                              "non-code files (README, docs, images, licence...)"):
        return act
    if not ws.is_done(P, materials.PLAN):
        trust.record(ws, P, materials.PLAN, _errors(ws, P, materials.PLAN, "no valid plan"),
                     next="README, docs and other non-code files are not carried over", action="dropped",
                     kind="materials.plan_dropped")
        ws.set_phase("deliver")
        return None
    if matcheck.needs_baseline(ws):
        return _job(ws, "materials baseline", "build the target as the fix loop left it, before the unit "
                                              "`manifest` changes the manifest: its check then fails it only for a "
                                              "build it broke")
    materials.copy(ws)
    gs = list(matcheck.groups(ws))
    write = [f"{materials.REWRITE}.{g}" for g in gs] + ([materials.MANIFEST] if materials.has_manifest(ws) else [])
    if materials.MANIFEST in write and (act := _settle(ws, P, [materials.MANIFEST], K.MATERIALS,
                                                        "check the target still builds after the manifest change")):
        return act
    # the manifest's unit has its settle above (its job says what it builds): the others here, then all go out
    if act := _settle(ws, P, [i for i in write if i != materials.MANIFEST], K.MATERIALS) \
            or _out(ws, P, write, K.MATERIALS,
                    lambda p: f"rewrite {len(p)} groups of docs for the target (and its package metadata)"):
        return act
    if act := _send(ws, P, [f"{materials.REVIEW}.{g}" for g in gs if ws.is_done(P, f"{materials.REWRITE}.{g}")],
                    K.MATERIALS, lambda p: f"review {len(p)} rewritten doc groups against the source docs"):
        return act
    fix = [f"{materials.FIX}.{g}" for g in gs if materials.review_problems(ws, f"{materials.REVIEW}.{g}")]
    if act := _send(ws, P, fix, K.MATERIALS, lambda p: f"fix what the review found in {len(p)} doc groups"):
        return act
    if act := _send(ws, P, [f"{materials.REVIEW2}.{g}" for g in gs if ws.is_done(P, f"{materials.FIX}.{g}")],
                    K.MATERIALS, lambda p: f"review {len(p)} fixed doc groups again"):
        return act
    for i in [i for i in write + fix if ws.is_failed(P, i)]:
        trust.record(ws, P, i, _errors(ws, P, i, "no valid answer"),
                     next="the docs are delivered as they are", action="accepted", kind="materials.taken_failing")
    ws.set_phase("deliver")


def _deliver(ws):
    """The target back inside a copy of the source repo, as the run's delivery contract asks (none: nothing to do).
    tak runs the contract's builds on the source first (the install tree to match), makes the delivered repo, and one
    agent deletes the old files and makes the repo's own build build the target, until every build of a clean copy
    installs what the source's build installs."""
    P, U = delivercontract.PHASE, delivercontract.UID
    # the tests units wrote for their own code, told from the translated ones: the delivered repo is made with this
    # book, and a run with no contract reads it in its report. Made again when the delivery sent the code back to
    # the fix loop (another round is the delivered one).
    if not ws.module and owntests.stale(ws):
        owntests.take(ws)
    if not delivercontract.active(ws):
        ws.set_phase("report")
        return None
    if not deliver.install.baselined(ws):
        return _job(ws, "deliver baseline", "build and install the source with the delivery contract's commands: the "
                                            "install tree the delivered repo must make")
    if bad := deliver.install.baseline_errors(ws):
        ws.note(f"delivery skipped: the source's own build failed with the contract's commands, so there is nothing "
                f"to check a delivery against: {bad[:2]}", "warn", once=True)
        ws.set_phase("report")
        return None
    if not deliver.place.prepared(ws):
        deliver.place.prepare(ws)
    if act := _settle(ws, P, [U], K.DELIVER, "check the delivered repo: old files gone, every build of a clean copy "
                                             "installs what the source's build installs"):
        return act
    if not ws.is_done(P, U) and ws.receipt(P, U) is not None and deliver.rounds.open_bugs(ws) \
            and reopen_fix(ws):
        return None
    if act := _out(ws, P, [U], K.DELIVER,
                   lambda _: f"deliver the target ({len(deliver.place.placed(ws).get('files', {}))} files) into a "
                             "copy of the source repo: delete the old files, make the repo's own build build and "
                             "install the target"):
        return act
    if ws.is_done(P, U):
        deliver.place.commit(ws)
    else:
        left = deliver.rounds.mark_bugs(ws, "open", "left")
        trust.record(ws, P, U, _errors(ws, P, U, "no valid answer"),
                     next="the delivered repo holds what the deliverer left, committed as \"tak: delivery failed its "
                          "check\"; the target stays in the target folder"
                          + (f"; {len(left)} failures the deliverer says are the code's had no fix round left: "
                             + ", ".join(left[:5]) if left else ""),
                     action="dropped", kind="deliver.dropped")
        deliver.place.commit_failed(ws)
    _left_again(ws)
    ws.set_phase("report")


def _left_again(ws) -> None:
    """The failures the fix loop ended with, said again now that the delivered repo was checked. The loop's rounds
    ran the contract on tak's own copy of what the delivery would be, before the deliverer's work was done; the
    loop's end wrote "N failures left ... delivered with them" for what failed there. The deliverer's check has
    since run the same commands on the delivered repo (tak/testing/deliver/rounds.py passed_delivered). Some still
    fail: the line names those, and says how many more pass in the delivered repo. None does: the line is taken
    back (tak/run/trust.py withdraw). Nothing changes when the check passed none of them."""
    lp, what, phase = ((WIREFIX, "the final check", "wire") if deliver.rounds.wire_active(ws)
                       else (TESTFIX, "the fix loop", "testfix"))
    passed = [x["key"] for x in master.passed_later(ws, lp)]
    if not passed:
        return
    n = master.last(ws, lp)
    if still := master.known(ws, lp):
        fixloop.left(ws, what, phase, n, still, later=passed)
    else:
        trust.withdraw(ws, phase, "final",
                       f"the {len(passed)} failures left in round {n} pass in the delivered repo's own check: "
                       + ", ".join(passed[:8]) + (" ..." if len(passed) > 8 else ""))


REOPEN_MAX = 1          # times the delivery sends the code back to the fix loop in one run


def reopen_fix(ws) -> bool:
    """The deliverer said failures of the contract are the target's code (`tak deliver code-bug`): it may not fix
    them, so in a repo split in modules the final check (the loop `wire`, on the whole target:
    tak/phases/modules/wire.py) runs again with them, once per run, then the delivery starts over.
    tak measures one more round (the round's measure of the contract, tak/testing/deliver/rounds.py check_round, runs on
    the tree the delivery will be: what the deliverer did is kept, save_overlay), and the loop's master is sent once
    more from that round, its brief naming the failures (`reopen`: {after, base, keys}). False: the loop was opened
    again once already, or the repo is in one piece, whose code is the lead's, and the lead chose when to stop
    (tak/phases/measure/step_lead.py): the deliverer goes on with its tries."""
    st = ws.state.get("wire") or {}
    hist = st.get("history") or []
    d = ws.state.setdefault("deliver", {})
    if not deliver.rounds.wire_active(ws) or not hist or d.get("reopened", 0) >= REOPEN_MAX or not deliver.rounds.measured(ws):
        return False
    keys = deliver.rounds.mark_bugs(ws, "open", "sent")
    deliver.place.save_overlay(ws)
    last = max(h["round"] for h in hist)
    # the loop's master once more, from a round measured now
    st["reopen"] = {"after": last, "base": last + 1, "keys": keys}
    st.pop("closed", None)
    st.pop("sends", None)          # the sessions of the loop that ended are not this one's (fixloop.spent)
    forget(ws, WIREFIX.phase, master.UID)
    d["reopened"] = d.get("reopened", 0) + 1
    d["prepared"] = False
    rmtree(delivercontract.delivered(ws), ignore_errors=True)
    forget(ws, delivercontract.PHASE, delivercontract.UID)
    trust.record(ws, delivercontract.PHASE, f"{delivercontract.UID}:reopen",
                 [f"the deliverer says {len(keys)} failures of the delivery contract are the code's: "
                  + ", ".join(keys[:5])],
                 next=f"the final check runs again from round {last + 1}, then the delivery starts over",
                 action="gone_on", kind="deliver.reopened")
    ws.note(f"delivery: {len(keys)} failures of the contract are the code's (the deliverer): the "
            f"final check runs again from round {last + 1}", "warn", once=True)
    ws.set_phase("wire")
    return True


def _report(ws):
    return _job(ws, "report", "write REPORT.md")


def _done(ws):
    for d in (ws.tak,) if ws.module else (ws.tak, ws.target):   # servers its builds left (util.stop_inside)
        stop_inside(d)
    why = lead.unfinished(ws)
    return {"action": "done", "report": str(ws.root / "REPORT.md"), **({"not_finished": why} if why else {})}
