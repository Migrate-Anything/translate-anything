"""A split repo's modules one by one: the module step, integrate and the mixed build, a failed module's re-split, the
final wire."""

from __future__ import annotations

from collections import defaultdict

from tak.boundary import linksurface
from tak.core.util import read_json, write_json
from tak.driver.modulenumbers import module_numbers, numbers_line
from tak.phases.analyze.step_analyze import _layouts, _link_surface
from tak.phases.common import fixloop, master
from tak.phases.common.kept_code import _keep_target_code
from tak.phases.common.reviews import gated_module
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
from tak.phases.measure import step_measure
from tak.phases.modules import donecheck, hybrid, wire
from tak.phases.modules import kinds as K
from tak.phases.modules.loops import INTFIX, WIREFIX
from tak.run import modulesjson, trust
from tak.run.ws import ModuleWorkspace
from tak.source import analyze
from tak.testing import mixedbook, modcoverage
from tak.testing.target import tfiles


def gate_review(ws) -> dict:
    """The review action after the first big module of a split repo (tak/phases/common/reviews.py gated_module): what it
    cost, before the other modules are spent; `tak review` prints the same summary."""
    root = ws.root
    mid = gated_module(ws)
    done = ws.modules_done
    left = [m for m in modulesjson.modules(ws).get("order", []) if m not in done]
    nums = [module_numbers(ws, m) for m in done]
    f = ws.tak / "modules" / "gate.json"
    write_json(f, {"module": mid, "lines_over": ws.config["module_gate_lines"], "done": nums, "left": left})
    return {"action": "review", "kind": "modules", "file": str(f),
            "summary": f"Module {mid} is the first over {ws.config['module_gate_lines']} lines and it is done: "
                       + "; ".join(numbers_line(n) for n in nums)
                       + f". {len(left)} modules are left ({', '.join(left[:12])}{' ...' if len(left) > 12 else ''}"
                       "). Check the cost and the tests before the rest is spent.",
            "decisions": [], "verify": f"tak status --ws {root}", "approve": f"tak modules approve --ws {root}",
            "why": f"see what module {mid} cost before the other modules start (config module_gate_lines; 0 turns "
                   "this stop off)"}


def _modules(ws):
    """A repo split into modules: start the next module of the order (called modules first), or go on to the
    final wiring when every module is done."""
    _keep_target_code(ws)
    md = modulesjson.modules(ws)
    done = ws.state.setdefault("modules_done", [])
    if gated_module(ws):
        return gate_review(ws)
    if act := step_measure.repo(ws):       # the whole repo's acceptance cases: one agent builds them, beside the modules
        return act
    nxt = next((m for m in md["order"] if m not in done), None)
    if nxt is None:
        ws.state["module"] = None
        ws.save()
        ws.set_phase("wire")
        return None
    if act := _link_surface(ws) or _layouts(ws):
        return act
    ModuleWorkspace(ws, nxt).create()
    ws.state["module"] = nxt
    ws.save()
    ws.note(f"module {nxt} starts ({len(done) + 1} of {len(md['order'])})")
    return None


def _integrate(ws):
    """A module's last step: while callers in the old language still use it or tests reach it, the whole repo is
    built with the module's new code in place of the old (tak/phases/modules/hybrid.py) and its tests run there, with fix
    rounds; then the next module starts."""
    if hybrid.needed(ws) and not ws.state.get("integrate", {}).get("finished"):
        if act := step_measure.repo_ready(ws):         # the mixed build runs the repo's acceptance cases of this module
            return act
        return _mixed(ws)                   # None: a step moved on (a new round); the loop comes back here
    ws.set_phase("done")
    top = ws.top
    if not modcoverage.record(ws)["total"]:
        trust.record(ws, "integrate", "tests", ["no test case ran on its code (no translated test, no mixed-build case)"],
                     next="the module is done, but not checked", not_run=True, kind="integrate.module_unchecked")
    top.state.setdefault("modules_done", []).append(ws.module)
    top.state["module"] = None
    top.save()
    top.note(f"module {ws.module} done")
    return None


def _mixed(ws):
    hid, P = mixedbook.uid(ws), hybrid.PHASE
    st = ws.state.setdefault("integrate", {"round": 0, "history": []})
    if act := _settle(ws, P, [hid], K.INTEGRATE, "check the mixed build: the module's old code is out, the target "
                                                 "exports what the callers use, the old build builds"):
        return act
    if _pending(ws, P, [hid]):
        if "base" not in st or not mixedbook.tree(ws).exists():
            hybrid.prepare(ws)
        return _dispatch(ws, P, [_unit(hid, K.INTEGRATE)],
                         f"wire module {ws.module} into the old build of the whole repo (a mixed build) and list the "
                         "repo's tests that run on it")
    if not ws.is_done(P, hid):
        return _unchecked(ws, st, "it could not be wired into the old build",
                          (ws.receipt(P, hid) or {}).get("errors", []))
    bid = hid + ".baseline"
    b = ws.receipt_path(P, bid)
    if not b.exists() or b.stat().st_mtime < ws.receipt_path(P, hid).stat().st_mtime:
        return _job(ws, "integrate baseline", "run the mixed build's test cases on the source (every case twice)")
    if not ws.is_done(P, bid):
        if ws.attempts(P, hid) < ws.config["max_attempts"]:
            return _dispatch(ws, P, [_unit(hid, K.INTEGRATE)],
                             f"the mixed build's cases fail on the source: {ws.receipt(P, bid)['errors'][:2]}")
        return _unchecked(ws, st, "the mixed build's cases do not pass on the source",
                          (ws.receipt(P, bid) or {}).get("errors", []))
    # The mixed build's fix loop: round 0 is tak's (a job), then one agent, the master, owns the loop
    # (tak/phases/common/fixloop.py, tak/phases/common/master.py): it fixes, measures again when it chooses, says when it is done.
    F = INTFIX.phase
    if act := fixloop.step(ws, INTFIX, K.INTFIX_MASTER, 0, f"module {ws.module}'s mixed build"):
        return act
    n, items = fixloop.history(ws, INTFIX)
    def book():                                    # once (a module that cannot be split again comes back)
        if mixedbook.tree(ws).exists():
            hybrid.save_patch(ws)                  # the mixed tree as the master left it is the module's patch
        ws.top.note(f"module {ws.module}: mixed build round {n} (the last one measured): "
                    + (f"{len(items)} failures left" if items else "it passes")
                    + ("" if master.sent(ws, F) else " (no agent was needed)"))
        fixloop.book(ws, INTFIX, n, items)
        for m, x in donecheck.recheck(ws, n).items():     # a module done before whose files the loop changed
            msg = (f"module {m} (done) was changed by module {ws.module}'s "
                   f"mixed-build fix loop ({len(x['files'])} files); in round {n} its "
                   f"translated tests {x['tests'][0]}/{x['tests'][1]}, difftest "
                   f"{x['difftest'][0]}/{x['difftest'][1]}, {len(x['broken'])} broken "
                   "since its delivered round")
            if x["broken"]:
                ws.top.note(msg, "warn", once=True)
            else:
                ws.top.note(msg)
    fixloop.close(ws, st, book)
    if items:
        # the same cases fail as before the loop's agent worked: its fixes changed nothing, and a re-split would
        # not help either
        same = ws.top.config["analyze"].get("resplit") and _same_failures(ws, n)
        if not same and _failed(ws, f"the mixed build still fails in round {n}: {len(items)} failures"):
            return None
        trust.record(ws, P, hid, [_same_failures_why(ws, n, items) if same else
                                  f"{len(items)} mixed-build failures left in round {n} (the last one measured)"],
                     next="the module is done with these failures (REPORT.md: Known failures)",
                     kind="integrate.left_after_loop")
    st["finished"] = True
    ws.save()
    return None


def _unchecked(ws, st: dict, why: str, errs: list) -> None:
    """The mixed build cannot be made or measured after its tries: the module is done without it. Its patch is set
    aside, so the next modules' mixed builds keep its old code (they are not built on a wiring nobody checked)."""
    trust.record(ws, hybrid.PHASE, mixedbook.uid(ws), [f"{why}: {errs[0]}" if errs else why, *errs[1:]],
                 next="the module is done without its mixed build: its code is not checked through the old callers",
                 not_run=True, kind="integrate.mixed_build_not_run")
    if (p := mixedbook.patch_path(ws, ws.module)).exists():
        p.rename(p.with_name(p.name + ".unchecked"))
    st["finished"] = True
    st["unchecked"] = why
    ws.save()


def _same_failures_why(ws, r: int, items: list[dict]) -> str:
    """Identify completed modules reached by cases that fail in two consecutive rounds.
    Include the modules owning the case's files and their transitive dependencies."""

    top = ws.top
    done = set(top.modules_done) - {ws.module}
    calls: dict[str, set[str]] = defaultdict(set)
    for e in linksurface.all_edges(top):            # a deferred edge too: the code still calls
        calls[e["from"]].add(e["to"])
    find = analyze.owners.finder(top)
    hit: dict[str, list[str]] = defaultdict(list)
    mine = 0
    for i in items:
        seen = {i["module"]} if i.get("kind") == "recheck" else {m for f in i.get("files") or [] if (m := find(f))}
        seen |= {i["case_module"]} if i.get("case_module") else set()
        todo = list(seen)
        while todo:
            for m in calls[todo.pop()] - seen:
                seen.add(m)
                todo.append(m)
        mine += ws.module in seen
        for m in sorted(seen & done):
            hit[m].append(i["key"])
    same = (f"module {ws.module}: the same {len(items)} mixed-build cases fail in round {r} (the last one the fix "
            "loop's agent measured) as in round 0, so its fixes changed nothing")
    if hit:
        where = "; ".join(f"`{m}` ({len(ks)}: {', '.join(ks[:3])}{' ...' if len(ks) > 3 else ''})"
                          for m, ks in sorted(hit.items(), key=lambda kv: -len(kv[1])))
        return (f"{same}. Cases among them reach the code of modules done before (their files' modules call it, or "
                f"are it): {where}; {mine} of the {len(items)} reach this module's code. The bug may well be in that "
                f"code, not in this module's (the failures: {hybrid.results_path(ws, r)})")
    return (f"{same}. No failing case reaches the code of a module done before, so it looks like a gap in the design "
            "(the old code needs something the plan does not give it, e.g. a setting chosen at build time), not a "
            f"code bug, and a re-split would not help (the failures: {hybrid.results_path(ws, r)})")


def _same_failures(ws, r: int) -> bool:
    """The fix loop changed nothing: round r, the last one its agent measured, fails the very same cases as round 0
    (inih, for one: a link error, then the same 2 cases twice)."""
    return r >= 1 and {i["key"] for i in hybrid.failures(ws, r)} == {i["key"] for i in hybrid.failures(ws, 0)}


def _wire(ws):
    """Every module is done: each edge's export layer is dropped or kept (a deferred edge is wired now), then the
    whole target is checked once more (tak/phases/modules/wire.py)."""
    if act := step_measure.repo_ready(ws):             # the final check runs every acceptance case of the repo
        return act
    ids = [wire.uid(e) for e in wire.edges(ws)]
    kids = wire.kept_units(ws) + wire.acc_units(ws)   # kept suites and acceptance programs on the whole target
    def unit(i):
        # (by where the id comes from, not by its words: a kept suite or an acceptance program is the harness-
        # builder's, an edge the integrator's, whatever its modules are called)
        return _unit(i, K.WIRE_SNIPPETS if i.startswith(wire.SNIP) else K.WIRE_KEPT if i in kids else K.WIRE_EDGE)

    def what(pending):
        n_e = len([i for i in pending if i not in kids])
        return ("every module is in the target language: "
                + (f"drop or keep the export layer of {n_e} edges between modules (wire the deferred ones)"
                   if n_e else "")
                + (" + " if n_e and len(pending) > n_e else "")
                + (f"build {len(pending) - n_e} kept test suites or acceptance programs (or snippets) "
                   "against the whole target" if len(pending) > n_e else ""))
    if act := _send(ws, wire.PHASE, ids + kids, unit, what, kinds=K.WIRE,
                    check="check the edges' export layers, the kept suites and the acceptance programs against the "
                          "whole target (each builds it)"):
        return act
    ids += kids
    if "wire" not in ws.state:                     # written once
        for i in [i for i in ids if not ws.is_done(wire.PHASE, i)]:
            trust.record(ws, wire.PHASE, i, _errors(ws, wire.PHASE, i, "no valid answer"),
                         next=("the suite is not run on the whole target" if i in kids else
                               "the edge's export layer stays as it is"), not_run=i in kids,
                         kind="wire.suite_not_run" if i in kids else "wire.edge_unanswered")
    st = ws.state.setdefault("wire", {"round": 0, "history": []})
    # The final check: round 0 is tak's (a job), then one agent, the master, owns the loop (tak/phases/common/fixloop.py,
    # tak/phases/common/master.py): it fixes, runs the check again when it chooses and says when it is done.
    P = WIREFIX.phase
    reo = st.get("reopen") or {}
    why = (f"the delivery says {len(reo.get('keys') or [])} failures of its contract are the code's" if reo else
           "every module is done: the final check of the whole target")
    if act := fixloop.step(ws, WIREFIX, K.WIREFIX_MASTER, master.base(ws, WIREFIX), why):
        return act
    def book():
        n, its = fixloop.history(ws, WIREFIX)
        f = read_json(wire.final_path(ws, n))
        ws.note(f"final check round {n} (the last one measured): "
                + ", ".join(wire.final_counts(f, "mixed-build cases"))
                + ("" if master.sent(ws, P) else " (nothing fails: no agent was needed)"))
        fixloop.book(ws, WIREFIX, n, its)
        if its:
            fixloop.left(ws, "the final check", "wire", n, its)
        tfiles.snapshot(ws, "tak: code done")      # the materials step finds stray files against it
    fixloop.close(ws, st, book)
    ws.set_phase("materials")
    return None
