"""The steps before the new code is written: the plan with what it needs (the delivery's baseline, the boundary), and
the skeleton. The bodies are the lead's (tak/phases/measure/lead.py)."""

from __future__ import annotations

from tak.boundary import design
from tak.phases.build import kinds as K
from tak.phases.build import plancheck, step_decide
from tak.phases.build.plancheck import give_layer_files, read_plan
from tak.phases.build.verify import verify_plan
from tak.phases.common.kept_code import _keep_target_code
from tak.phases.common.reopen import reopen_analysis
from tak.phases.common.send import (
    _dispatch,
    _job,
    _pending,
    _send,
    _settle,
    _unit,
)
from tak.run import delivercontract, trust
from tak.source import moduletree
from tak.source.tree import ROOT
from tak.testing import deliver
from tak.units import plan
from tak.units.plan import build_units, topo, unplanned_nodes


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
    for i in ids:                  # out of tries: the lead writes the unit's files from where they are
        if ws.is_failed("scaffold", i):
            trust.settle(ws, "scaffold", i, lambda: None, 
                         next="the agent that writes the code goes on from where they are")
    if pending:
        units = [_unit(u.id, K.SCAFFOLD, u.deps if u.kind == "int" else [], label=u.kind)
                 for u in topo(us) if u.id in pending]
        return _dispatch(ws, "scaffold", units, f"scaffold {len(units)} units as compilable stubs from contracts")
    plan.seed_map(ws, tree)             # one agent owns the code from here (tak/phases/measure/lead.py), the build too
    ws.set_phase("testfix")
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
