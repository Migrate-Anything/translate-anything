"""Where the run is: status() for the runner, `tak status`, the runner's waits and REPORT.md (tak/cli/report/reportmd.py
reads it, never the other way: the runner asks for the status about five times per driver run), and the numbers of
one module of a split repo (module_numbers: its cost, hours and tries), which the review before the other modules
shows."""

from __future__ import annotations

from collections import Counter

from tak.cli.report.runlog import codewiki_usd, process_split
from tak.driver import frozen, job, journal, modulenumbers, side
from tak.driver.dispatch import deaths, interruptions
from tak.driver.modeltable import table
from tak.driver.pricing import agent_cost
from tak.phases.build import verify
from tak.phases.common import master
from tak.phases.common.reviews import pending_review
from tak.phases.finish import matcheck
from tak.phases.machine import stopped_after
from tak.phases.measure import lead
from tak.phases.measure.loops import TESTFIX
from tak.phases.modules.loops import WIREFIX
from tak.run import modulesjson, trust
from tak.run.ws import Workspace
from tak.source import deps, moduletree
from tak.testing import deliver, rounds
from tak.units.plan import build_units, context_nodes, skipped_nodes


def _receipts(ws: Workspace, phase: str) -> Counter:
    c = Counter()
    for r in ws.receipts(phase):
        st = r.get("state") if r.get("state") in ("warned", "unreadable") else None   # tak/run/trust.py
        c[st or ("ok" if r.get("ok") else "failed_verify")] += 1
    return c


def status(ws: Workspace, advice: bool = False) -> dict:
    """The run's progress. `advice`: also scan each unit's code for advice now (verify.code_advice: every unit, and
    the target's package list), for the /status skill. Off by default: the runner reads the status about five times
    per driver run, and only REPORT.md and a human read the advice."""
    st = ws.state
    out = {"phase": st["phase"], "source": st["source"], "pair": st["pair"]}
    out["review"] = pending_review(ws)
    out["stopped_after"] = stopped_after(ws)
    top = ws.top
    if top.modules_done or top.state["phase"] == "modules" or ws.module:
        out["module"] = ws.module
        out["split"] = {"order": modulesjson.modules(top).get("order", []), "done": top.modules_done,
                        "numbers": [modulenumbers.module_numbers(top, m) for m in top.modules_done]}
    if st.get("analyze"):
        out["analyze"] = {k: v for k, v in st["analyze"].items() if k in ("approved", "mode")}
    if (ws.source_docs / "module_tree.json").exists():
        tree = moduletree.tree(ws)
        out["modules"] = len(tree.nodes) - 1
        out["leaves"] = len(tree.leaves())
        gone, ctx = skipped_nodes(ws, tree), context_nodes(ws, tree)
        out["plan"] = {"total": len(tree.nodes) - len(gone | ctx), **_receipts(ws, "plan"),
                       **({"skipped_vendored": len(gone)} if gone else {}),
                       **({"no_code": len(ctx)} if ctx else {})}
        try:
            us = build_units(ws, tree)
            out["units"] = len(us)
            out["scaffold"] = dict(_receipts(ws, "scaffold"))
            if advice:
                out["advice"] = verify.code_advice(ws)
        except Exception as e:   # plan incomplete / conflicts  # noqa: BLE001
            out["units_error"] = str(e)[:300]
    if phases := ws.receipt_phases():    # every phase, tests and materials too: the runner's progress check reads it
        out["receipts"] = {p: dict(_receipts(ws, p)) for p in phases}
    if rec := job.load(ws):              # so does a job offered or run: a driver run that only hands one over moved
        out["job"] = {"n": rec.get("n"), "status": rec.get("status")}
    if lanes := side.status(ws):         # agents at work beside the phases: not the job's, not the phase's
        out["side"] = lanes
    if deps.inventory_path(ws).exists():
        out["deps"] = deps.status(ws)
    out["testfix"] = {"round": st["testfix"]["round"],
                      "history": [(h["round"], h["pass_rate"], f"{h['diff_matched']}/{h['diff_total']}"
                                   + (f"; corpus {h['corpus_matched']}/{h['corpus_runs']} runs, "
                                      f"{h.get('corpus_groups', 0)} groups" if "corpus_runs" in h else ""),
                                   f"{h['acc_passed']}/{h['acc_total']}" if "acc_total" in h else "—",
                                   (f"{h['kept_passed']}/{h['kept_total']}"
                                    + (f" ({h['kept_stopped']} commands stopped part way, {h['kept_not_run']} cases "
                                       "did not run)" if h.get("kept_stopped") else "")
                                    + (f" ({h['kept_not_built']} not built: target.json `not_built`)"
                                       if h.get("kept_not_built") else "")) if "kept_total" in h else "—")
                                  for h in st["testfix"].get("history", [])]}
    if ex := next((h["excluded"] for h in st["testfix"].get("history", [])
                   if h["round"] == rounds.delivered(st) and h.get("excluded")), None):
        out["testfix"]["excluded"] = ex             # what the delivered round's counts leave out, by book and kind
    if over := [lp for lp in (TESTFIX, WIREFIX) if master.over(ws, lp)]:      # delivered with these failures
        out["known_failures"] = sum(len(master.known(ws, lp)) for lp in over)   # (REPORT.md: what its agent said)
    if m := matcheck.status(ws):
        out["materials"] = m
    if d := deliver.report.status(ws):
        out["deliver"] = d
    if its := interruptions(ws):
        out["interruptions"] = its
    if why := lead.unfinished(ws):          # one agent owned the writing of the code, and it ended before it was done
        out["not_finished"] = why
    if ds := deaths(ws):
        out["agent_deaths"] = ds
    out["models"] = table(ws)
    rs, cw = journal.runs(ws), codewiki_usd(ws)
    mine, before = process_split(ws, live=False)            # the agents of the process route, each its own count
    # an agent with no cost (its program says no tokens, its model has no price) costs nothing known: with no other
    # cost there is none at all rather than $0, and the models with no price are named (`cost_unpriced`)
    costs = [c for x in mine for c in [agent_cost(x[3])[0]] if c is not None]
    if rs or cw or costs:
        out["cost_usd"] = round(sum(r["cost_usd"] or 0 for r in rs) + (cw or 0) + sum(costs), 2)    # CodeWiki's too
        out["driver_runs"] = len(rs)
    if mine and (costs or any(not x[3].get("not_measured") for x in mine)):
        out["process_agents"] = len(mine)
    if names := sorted({m for x in mine for m, g in (x[3].get("models") or {}).items()
                        if g.get("unpriced") and g.get("cost_usd") is None}):
        out["cost_unpriced"] = names
    rs = journal.runs(ws, inherited=True)
    if rs or before:                                        # a clone: the original run's, not this one's
        out["cost_usd_before_clone"] = round(sum(r["cost_usd"] or 0 for r in rs)
                                             + sum(agent_cost(x[3])[0] or 0 for x in before), 2)
    if w := trust.counts(ws):                      # taken although a check failed (REPORT.md, How far to trust)
        out["warnings"] = {"total": sum(w.values()), **w}
    if g := frozen.counts(ws):                     # denied by a hook before, put back after (REPORT.md, The guard)
        out["guard"] = g
    out["notes"] = [n["msg"] for n in st.get("notes", [])[-8:]]
    return out
