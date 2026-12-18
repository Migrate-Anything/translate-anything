"""Steps that write the new code: plan, scaffold, implement, code review, build repair, and planning again after a
failed mixed build."""

from __future__ import annotations

import shlex

from tak.boundary import design
from tak.core.util import TakError
from tak.driver import swarm
from tak.phases.build import kinds as K
from tak.phases.build import plancheck, step_decide
from tak.phases.build.plancheck import give_layer_files, read_plan
from tak.phases.build.verify import GATE, done_on_its_files, verify_plan
from tak.phases.common import master
from tak.phases.common.kept_code import _keep_target_code
from tak.phases.common.reopen import reopen_analysis
from tak.phases.common.send import (
    _dispatch,
    _errors,
    _failed,
    _job,
    _pending,
    _send,
    _settle,
    _unit,
)
from tak.run import delivercontract, dispatched, trust
from tak.source import moduletree
from tak.source.tree import ROOT
from tak.testing import deliver
from tak.testing.target import buildplace, buildwait, review
from tak.units import plan
from tak.units.plan import build_units, topo, unplanned_nodes
from tak.units.plannames import int_id


def _plan(ws):
    _keep_target_code(ws)
    if act := _deliver_baseline(ws) or _boundary(ws):
        return act
    if ws.state["phase"] != "plan":          # the analysis was opened again (the boundary step moves callers)
        return None
    tree = moduletree.tree(ws)
    gone = unplanned_nodes(ws, tree)         # vendored code a parent plan skips, modules with no code to translate
    ids = [n for n in tree.nodes if n not in gone]
    if act := _settle(ws, "plan", ids, K.PLAN):
        return act
    pending = _pending(ws, "plan", ids)
    if ws.is_done("plan", ROOT) and (act := step_decide.step(ws)):   # reviewed before the plans below ROOT
        return act
    if not pending:
        # a plan that fails after every try: taken as it is when the steps after it can read it (scaffold builds
        # on it, the warning says what its check still says); else its node is dropped, or the run stops on ROOT's
        for n in [n for n in sorted(ids) if ws.is_failed("plan", n)]:
            if trust.settle(ws, "plan", n, lambda n=n: read_plan(ws, tree, n), next="the plan is taken as it is",
                            dropped="its sidecar is set aside: no unit translates its files"):
                if n == ROOT:                    # a layer file still nobody's: the kit gives it to ROOT's int unit
                    give_layer_files(ws)
                continue
            if n == ROOT:
                errs = (ws.receipt("plan", n) or {}).get("errors", ["no receipt"])[:3]
                return {"action": "stop", "why": "the ROOT plan cannot be read after every try, and no unit can be "
                                                 f"made without it: {errs}",
                        "fix": "fix the plan (its sidecar in .tak/plan/), check it with `tak verify plan ROOT --ws "
                               f"{ws.root}` until it prints \"ok\": true, then run /translate again"}
            if (sc := ws.plan_json(n)).exists():
                sc.rename(sc.with_name(sc.name + ".unread"))
        if act := _plan_graph(ws, tree, ids):
            return act
        ws.set_phase("scaffold")
        return None
    lvl = min(tree.nodes[n].level for n in pending)

    def parent_settled(n):
        p = tree.nodes[n].parent
        return not p or ws.is_done("plan", p) or ws.is_failed("plan", p)
    ready = [n for n in pending if tree.nodes[n].level == lvl and parent_settled(n)]
    if not ready:
        return {"action": "stop", "why": f"plan level {lvl} blocked", "fix": "inspect .tak/receipts/plan"}
    units = [_unit(n, K.PLAN) for n in sorted(ready)]
    return _dispatch(ws, "plan", units, f"plan level {lvl}: {len(ready)} modules (top-down)")


def _plan_graph(ws, tree, ids):
    """Every plan is in: the whole order and file split, which no single plan saw (a loop through two plans, a file
    two plans' units take, a file no unit translates). A plan with a part of such a problem that passed its check is
    checked again (its check now fails), so its planner gets it back within its tries; after the tries the run goes
    on: a loop is cut by file order (tak/units/plan.py _cut_cycles) and the warnings book says what was cut and which
    files no unit translates."""
    probs = plancheck.graph_problems(ws, tree, [n for n in ids if ws.receipt_state("plan", n) == "ok"])
    if probs:
        for n in sorted(probs):
            verify_plan(ws, n)
        return _plan(ws)
    loops, cuts = plan.cycle_cuts(ws, tree)
    left = plan.uncovered(ws, tree)
    if loops or left:
        trust.record(ws, "plan", "graph",
                     ([(f"the units' order had {len(loops)} loops after the plans' tries; tak dropped the waits "
                       f"{', '.join(f'{a} -> {b}' for a, b in cuts[:12])}{' …' if len(cuts) > 12 else ''} (file "
                       "order: a unit waits only for units whose first source file comes before its own)")]
                      if loops else [])
                     + ([(f"{len(left)} files to migrate are in no unit, so nothing translates them: {left[:12]}"
                         f"{' …' if len(left) > 12 else ''}")] if left else []),
                     next="the units are built from the plans as they are", kind="plan.order_loops_cut")
    return None


def _scaffold(ws):
    tree = moduletree.tree(ws)
    us = build_units(ws, tree)
    ids = [u.id for u in us]
    if act := _settle(ws, "scaffold", ids, K.SCAFFOLD):
        return act
    pending = set(_pending(ws, "scaffold", ids))
    for i in ids:                  # out of tries: implement writes the unit's files from where they are
        if ws.is_failed("scaffold", i):
            trust.settle(ws, "scaffold", i, lambda: None, next="implement writes the unit's files from where they are")
    if pending:
        units = [_unit(u.id, K.SCAFFOLD_UNIT, u.deps if u.kind == "int" else [], label=u.kind)
                 for u in topo(us) if u.id in pending]
        return _dispatch(ws, "scaffold", units, f"scaffold {len(units)} units as compilable stubs from contracts")
    gate = ws.receipt("scaffold", GATE)
    if gate is None:
        return _job(ws, "verify scaffold gate", "check the whole skeleton compiles")
    if not gate["ok"]:
        if not ws.is_failed("scaffold", GATE):
            return _dispatch(ws, "scaffold", [_unit(GATE, K.GATE)],
                             "skeleton does not compile: repair wiring")
        trust.settle(ws, "scaffold", GATE, lambda: None,
                     next="the skeleton does not compile; implement goes on (the ROOT integrator repairs the build)")
    ws.set_phase("implement")


def _implement(ws):
    tree = moduletree.tree(ws)
    us = topo(build_units(ws, tree))
    ids = [u.id for u in us]
    if act := _settle(ws, "implement", ids, K.IMPLEMENT,
                      "verify implementation units whose agents did not report a receipt"):
        return act
    act, waiting, first = _build_waits(ws, ids)
    if act:
        return act
    pending = set(_pending(ws, "implement", ids)) - waiting
    if pending:
        # the ROOT integrator's whole-build check waits on a failure that names no file of a unit: placed first
        if int_id(ROOT) in pending and (act := _unplaced_build(ws, "implement", int_id(ROOT))):
            return act
        # the units whose files stop other units' tests from building go first (the sort keeps the plan's order)
        units = [_unit(u.id, K.IMPLEMENT, u.deps, label=u.kind)
                 for u in sorted(us, key=lambda u: u.id not in first) if u.id in pending]
        return _dispatch(ws, "implement", units,
                         f"implement {len(units)} units (a unit waits only where its plan says so; integrators after "
                         "their subtree)"
                         + (f"; {len(waiting)} more wait for the build to pass in the files of {len(first)} of them"
                            if waiting else ""))
    if _settle_failed(ws, us):                  # a module of a split repo is split again
        return None
    if act := _review(ws):
        return act
    ws.set_phase("tests")


WAIT_CHECKS = 2         # times the job that checks the waiting units again is offered after one dispatch


def _build_waits(ws, ids: list[str]) -> tuple[dict | None, set[str], set[str]]:
    """The units whose declared tests could not be built because the build fails in other units' files
    (tak/testing/target/buildwait.py): (a job to run first, the units that still wait, the units to send first).

    Once after each dispatch they are checked again in one job, with no agent, together with the units they name
    whose receipt is ok (a file that built at its unit's check and does not now): one build, so every receipt says
    the same of it. Then a unit that still waits is left out of the dispatch while a unit it names can be sent (it
    is not done, not out of tries and does not wait itself), and those go first. When none can, nobody will end
    the wait: the unit is done on its own files and the warnings book says its tests did not run. No unit waits:
    nothing is done here, and the step is the one it was."""
    phase = "implement"
    newest = next((r["label"] for r in reversed(dispatched.all_dispatches(ws)) if r["phase"] == phase), "")
    st = ws.state.get("build_waits") or {}
    if st.get("after") == newest:
        # the job was offered after this dispatch: a unit it has not checked yet has no receipt
        left = [i for i in st.get("units") or [] if i in ids and ws.receipt(phase, i) is None]
        if left and st.get("offers", 0) < WAIT_CHECKS:
            ws.state["build_waits"] = {**st, "offers": st.get("offers", 0) + 1}
            ws.save()
            return _wait_job(ws, left), set(), set()
    else:
        waiting = [i for i in _pending(ws, phase, ids) if buildwait.waits(ws.receipt(phase, i))]
        if not waiting:
            return None, set(), set()
        named = {b for i in waiting for b in buildwait.named(ws.receipt(phase, i)) if b in ids}
        again = [i for i in ids if i in waiting or (i in named and ws.is_done(phase, i))]
        for i in again:
            ws.receipt_path(phase, i).unlink(missing_ok=True)
        ws.state["build_waits"] = {"after": newest, "units": again, "offers": 1}
        ws.save()
        return _wait_job(ws, again), set(), set()
    pending = set(_pending(ws, phase, ids))
    waiting = {i for i in pending if buildwait.waits(ws.receipt(phase, i))}
    first: set[str] = set()
    for i in sorted(waiting):
        names = buildwait.named(ws.receipt(phase, i))
        can = {b for b in names if b in pending and b not in waiting}
        if can:
            first |= can
            continue
        waiting.discard(i)
        done_on_its_files(ws, i, "the units that own those files are out of tries or done at their own check"
                          if names else "no unit owns those files: the whole-build check holds the failure")
    return None, waiting, first


def _wait_job(ws, ids: list[str]) -> dict:
    return _job(ws.top.current(), shlex.join(["settle", "implement", *ids]),
                f"check {len(ids)} units again with no agent: their tests could not be built while the build "
                "failed in other units' files, or their files are named as the ones that fail")


def _verify_cmd(phase: str, holder: str) -> str:
    return f"verify {phase} {holder}"


def _unplaced_build(ws, phase: str, holder: str):
    """The next action for the unplaced failure the whole-build check `holder` of `phase` waits on, or None: the
    build's master (phase buildfix, a process of its own), or the check again once the placement changed."""
    rc = ws.receipt(phase, holder)
    if not rc or rc.get("ok") or not any(x["check"] == "build.unplaced" for x in rc.get("checks") or []):
        return None
    key = (rc.get("placement") or {}).get("key")
    e = buildplace.entry(ws, key) if key else None
    if e is None:
        return None
    M = master.UID
    again = _job(ws, _verify_cmd(phase, holder), f"build the workspace again: the failure {key} had its agent")
    u = e.get("unit")
    seen = rc.get("placement") or {}
    if u is None:
        if M in (e.get("tried") or []):         # the master had its tries and left it: ROOT, by rule
            ws.top.note(f"{ws.module + ': ' if ws.module else ''}the build fails with an error that names no file "
                        f"of a unit ({key}); the agent that owned the whole build did not fix it: it stays with "
                        "the ROOT integrator", "warn", once=True)
            buildplace.place(ws, key, buildplace.root_unit(), by="rule",
                             why="the agent that owned the whole build did not fix it")
            return again
        e = buildplace.place(ws, key, M, by="master", why="no file of a unit is named: one agent owns the whole build")
        u = M
    elif seen.get("v") != e.get("v") and not (u != buildplace.root_unit() and e.get("state") != "fixed"
                                              and seen.get("code") and seen["code"] == buildplace.code_state(ws)):
        # the placement changed since the check and so did the code (the master worked): build again
        return again
    if u == buildplace.root_unit():
        return None
    if act := _send(ws, buildplace.PHASE, [u], K.BUILDFIX,
                    f"the build fails with an error that names no file of a unit ({key}): one agent owns the "
                    "whole build", check=f"check the fix of the build failure {key}", route=swarm.PROCESS):
        return act
    if ws.is_done(buildplace.PHASE, u):
        buildplace.mark_fixed(ws, key)
    else:
        ws.top.note(f"{ws.module + ': ' if ws.module else ''}the agent that owned the whole build did not fix "
                    f"the build failure {key}", "warn", once=True)
        buildplace.mark_tried(ws, key, u)
    return again


def _settle_failed(ws, us) -> bool:
    """End of implement: a unit is done when its files build and the tests it declares pass (its receipt:
    tak/phases/build/verify.py); a stub marker is advice for the code-reviewer. A unit that failed after its tries: in a module of a split repo, the module is
    split again (config analyze.resplit, once); else its code is delivered as it is when its files are there (the
    warning says what its check still says), and the unit is dropped when they are not. True when the run went to a
    re-split."""
    failed = [u.id for u in us if ws.is_failed("implement", u.id)]
    if not failed:
        return False
    if _failed(ws, f"{len(failed)} units failed their check after every try: {failed[:10]}"):
        return True
    units = {u.id: u for u in us}
    for i in failed:
        trust.settle(ws, "implement", i, lambda i=i: _files_there(ws, units.get(i)),
                     next="its code is delivered as it is", dropped="files of the unit are missing")
    return False


def _files_there(ws, u) -> None:
    """A unit's code as the steps after implement read it: its files are in the target repo."""
    if u is None:
        raise TakError("no such unit in the plan")
    if miss := [f for f in u.owned_files if not (ws.target / f).exists()]:
        raise TakError(f"missing files: {miss[:10]}")


def _review(ws):
    """End of implement: a code-reviewer reads each batch of a unit's source functions and says, for each, whether
    the target does its work (tak/testing/target/review.py). One read, all batches at once: nobody is sent back. What it finds
    goes to the fixers of the test loop (the master's brief), to acceptance cases when a verdict names an input, and
    to the report."""
    if not ws.config["review"]["on"]:
        return None
    tree = moduletree.tree(ws)
    bs = review.batches(ws, tree)
    if gaps := review.unreviewed(ws, tree):         # never skipped in silence: the warnings book says which
        trust.record(ws, review.PHASE, "unreviewed", gaps, next="their code is not reviewed", kind="review.unreviewed")
    if not bs:
        return None
    if act := _send(ws, review.PHASE, [b["id"] for b in bs], K.REVIEW,
                    lambda todo: f"review {len(todo)} batches of translated functions: does the target do each "
                                 "source function's work?"):
        return act
    for b in [b["id"] for b in bs if ws.is_failed(review.PHASE, b["id"])]:
        trust.record(ws, review.PHASE, b, _errors(ws, review.PHASE, b, "no valid answer"),
                     next="its functions are not reviewed", action="dropped", kind="review.dropped")
    return None


def _deliver_baseline(ws):
    """A run with a delivery contract builds and installs the source with the contract's commands before the plan,
    not only at the end: the shared libraries it installs say which names users link (tak/boundary/publicapi.py), so
    the plan's export layer keeps every one; and a contract whose builds fail on the source shows now, not after
    the money is spent. A failed baseline does not stop the run (the delivery is skipped at the end, as before)."""
    top = ws.top
    if not delivercontract.active(top):
        return None
    if not deliver.install.baselined(top):
        return _job(top, "deliver baseline", "build and install the source with the delivery contract's commands "
                                             "before the plan: the install tree the delivered repo must make, and the "
                                             "names its libraries export (the public API the target keeps)")
    if bad := deliver.install.baseline_errors(top):
        top.note("the source's own build failed with the delivery contract's commands, so the public API comes "
                 f"from the kept headers only, and the delivery will be skipped: {bad[:2]}", "warn", once=True)
    return None


def _boundary(ws):
    """Before the plan: how the code still in the old language reaches the new code (tak/boundary/design.py). One
    boundary-designer for this module (a repo split into modules) or for the repo, only when something calls it: a
    module done later, a kept test suite in another language, a native group, the public API. It chooses the way
    (the kit's cards are hints: c-abi, binding, or a way of its own), the layer's files and packages. Out of tries:
    an answer that can be read is taken (callers it leaves out reach nothing), else the kit's draft (a card per
    drafted kind, the rest `none`); the warnings book says which. A one-module repo whose answer moves callers too
    (`migrate_callers`) opens the analysis again, once for each set of them."""
    if not design.needed(ws):
        return None
    u = design.uid(ws)
    if act := _send(ws, design.PHASE, [u], K.BOUNDARY,
                    "choose how the code still in the old language reaches the new code (a kept test suite, a "
                    "module done later, a native group, the public API): the plan builds that layer"):
        return act
    trust.settle(ws, design.PHASE, u, lambda: design.accept(ws), draft=lambda: design.draft(ws),
                 next="callers it gives no way reach nothing (`none`); the plan builds the layers it names",
                 dropped="no way is said: the plan has no layer for the callers")
    if ws.module and (gs := [g for g in design.groups(ws) if g["way"] == design.MIGRATE]):
        trust.record(ws, design.PHASE, u, [f"`{design.MIGRATE}` for {g['callers'][:6]} in a repo split into "
                                           "modules: taken as reaching nothing" for g in gs],
                     next="the plan has no layer for these callers", kind="boundary.migrate_in_split")
    if who := design.migrating(ws):
        if reopen_analysis(ws, "boundary_shown", design.key(ws),
                           [f"the boundary-designer moves these callers to the target too: {w}"
                            for w in design.migrate_files(ws, who)],
                           kind="boundary", error="callers the target code must not keep calling: change their role "
                                                  "or strategy (the brief's \"What the boundary step asks\")"):
            ws.receipt_path(design.PHASE, u).unlink(missing_ok=True)    # the callers change: chosen again after
            ws.reset_tries(design.PHASE, u)
            design.answer_path(ws).unlink(missing_ok=True)
            ws.set_phase("analyze")         # the machine runs the analyze phase next
            return None
        trust.record(ws, design.PHASE, u, [(f"`{design.MIGRATE}` for {who[:6]}, and the analysis kept them as they "
                                            "were after it was opened again")],
                     next="the plan has no layer for these callers", kind="boundary.migrate_kept_after_reopen")
    return None
