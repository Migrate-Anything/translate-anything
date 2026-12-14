"""What one module of a split repo cost and how it went (its lines, hours, the agents' cost, the units sent and
tried again, its test rounds and mixed build): for `tak status`, REPORT.md's Modules table and the review a run
stops for after its first big module."""

from __future__ import annotations

from collections import Counter

from tak.core.util import seconds_between
from tak.driver.pricing import Usd
from tak.run import dispatched, modulesjson
from tak.run.ws import ModuleWorkspace, Workspace
from tak.testing import rounds


def module_numbers(ws: Workspace, mid: str) -> dict:
    """What one module of a split repo cost and how it went: its lines, wall hours (its start to its last phase),
    the agents' cost (its dispatch records, once `tak runlog ingest` has priced them, or the job of the process route
    has; the driver's own cost is the run's), the units sent and retried, its test rounds (last pass rate) and its mixed build (last round)."""

    m = ModuleWorkspace(ws.top, mid)
    st = m.state if m.state_path.exists() else {}
    loc = next((x.get("loc", 0) for x in modulesjson.modules(ws.top).get("modules", []) if x["id"] == mid), 0)
    times = [st["created"], *(h["at"] for h in st.get("history", []))] if st else []
    hours = seconds_between(times[0], times[-1]) / 3600 if len(times) > 1 else 0.0
    # Not pricing.agent_cost: a record `tak runlog ingest` has not priced yet (no cost, no flag) is "not priced yet"
    # here, where agent_cost, read after the ingest, calls it not measured (and all-zero tokens $0)
    cost, why, units = Usd(), Counter(), 0
    for rec in dispatched.records(m):
        units += len(rec.get("units") or [])
        for a in (rec.get("agents") or {}).values():
            cost.add(a.get("cost_usd"), "unpriced" if a.get("unpriced") else "")
            if a.get("not_measured"):           # its program says no tokens: never priced, not "not yet"
                why["not measured"] += 1
            elif a.get("cost_usd") is None:
                why["unpriced" if a.get("unpriced") else "not priced yet"] += 1
    th = st.get("testfix", {}).get("history", [])
    ih = st.get("integrate", {}).get("history", [])
    return {"module": mid, "lines": loc, "phase": st.get("phase"), "hours": round(hours, 2),
            # agents and none with a cost: no cost, never $0 (`cost_why`: their model has no price, or they were not
            # measured, or the run log has not priced them yet)
            "agent_cost_usd": None if cost.value is None else round(cost.value, 2),
            **({} if cost.value is not None else
               {"cost_why": next(w for w in ("unpriced", "not measured", "not priced yet") if why[w])}),
            "cost_complete": not (why["unpriced"] or why["not priced yet"]),
            **({"not_measured": n} if (n := why["not measured"]) else {}),
            "units": units, "retries": m.retries(),
            "test_rounds": len(th),
            "pass_rate": th[-1]["pass_rate"] if th and not th[-1].get("tests_none") and not rounds.no_rate(th[-1]) else None,
            "mixed": f"{ih[-1]['passed']}/{ih[-1]['total']}" if ih else None}


def module_cost(n: dict) -> str:
    """A module's agents' cost in words: the amount, or why there is none."""
    return f"${n['agent_cost_usd']}" if n["agent_cost_usd"] is not None else n.get("cost_why", "not known")


def numbers_line(n: dict) -> str:
    return (f"{n['module']}: {n['lines']} lines, {n['hours']} h, agents {module_cost(n)}"
            f"{'' if n['cost_complete'] or n['agent_cost_usd'] is None else ' (some agents not priced yet)'}"
            f"{f' ({x} agents not measured)' if (x := n.get('not_measured')) else ''}, {n['units']} units sent, "
            f"{n['retries']} retries, {n['test_rounds']} test rounds"
            + (f" (last pass rate {n['pass_rate']:.1%})" if n["pass_rate"] is not None else "")
            + (f", mixed build {n['mixed']}" if n["mixed"] else ""))
