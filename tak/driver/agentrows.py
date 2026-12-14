"""The agents of a dispatch of the process route (tak/driver/swarm.py), as the run log's rows: one a unit, with its
tokens, cost, tries and how its calls went, read from the job's book. The job writes them into the dispatch record
when it closes it, and `tak runlog ingest` reads them back (tak/cli/report/runlog.py), which sits above the job."""

from __future__ import annotations

from collections import defaultdict

from tak.core.util import stamp_at
from tak.driver import pricing
from tak.driver.programs import ends, harness, usage
from tak.run.ws import Workspace


def api_error(err: str | None, ws: Workspace | None = None, status: int | None = None) -> dict:
    """An agent's error, when it is a failed call to the model's API (or the agent's own doing): its HTTP status and
    kind (tak/driver/programs/ends.py). `status`: the HTTP status the agent's log gave apart from the words, when it did: a
    limit may be said in words no card knows ("You've hit your weekly limit") and still be a 429."""
    kind = ends.kind(err or "", status, ws)
    return {"api_error_status": status or ends.api_status(err or "", ws)[1], "api_error_kind": kind} if kind else {}


# ---------------------------------------------------------------- the agents of the process route
def _stamp(ms) -> str | None:
    """A time in milliseconds as now() writes one (UTC, no zone)."""
    if not isinstance(ms, (int, float)):
        return None
    return stamp_at(ms / 1000)


def _tries(b: dict, card=None) -> list[dict]:
    """A unit's tries in a swarm's book, each an agent's end (with `usage`): those an outside cause cut (`spent`), then
    the last. A last one still at work has no end: with `card`, its tokens until now are read from its log."""
    out = list(b.get("spent") or [])
    if b.get("end"):
        out.append(b["end"])
    elif b.get("started") and card is not None and b.get("log"):
        at = int(b["started"] * 1000)
        out.append({"state": "running", "usage": harness.usage(card, b["log"]), "calls": harness.calls(card, b["log"]),
                    "startedAt": at, "lastProgressAt": at})
    return out


def process_rows(ws: Workspace, rec: dict, book: dict, card=None, version: str | None = None) -> dict[str, dict]:
    """The agents of a dispatch of the process route (tak/driver/swarm.py) as the run log's rows, one per unit, the
    shape `ingest` gives an agent of a workflow (model, effort, tokens, duration_ms, state, cost_usd, error), from
    what each agent's reader said (`usage`, tak/driver/programs/usage.py) in the job's book. A unit started again in the job
    (an outside cause cut it) adds every try: their tokens were spent. A model the log does not name is the one tak
    asked for. Added: `models` (each model's tokens, cost and how it was priced), `started` (its first try), `tries`,
    `turns`, `api_ms`, `version`, `harness`, `log`; `not_measured` when the program says no tokens (a card with no
    reader), `unpriced` and `estimated` as in the run log; `api_errors` ({kind: tries}: the tries that ended on the
    model's API, each sorted with its HTTP status; left out when none did; `error` and `api_error_kind` are the last
    try's alone). And how its calls went, when its reader says (`calls` of
    tak/driver/programs/usage.py), every try added: `answered`, `tools`, `tool_errors`, `compactions`, each left out when no
    try's log said it, so that the run log tells "not measured" from 0."""
    asked = rec.get("models") or {}
    units = book.get("units") or {}
    tries = {uid: _tries(units[uid], card) for uid in rec["units"] if units.get(uid)}

    def named(uid, m):
        a = asked.get(uid) or {}
        return m or a.get("runs_on") or a.get("model") or "?"
    cost, weight = defaultdict(float), defaultdict(float)       # the rate of this dispatch's whole agents, per model
    for uid, ts in tries.items():
        for e in ts:
            u = e.get("usage") or {}
            for m, v in (u.get("models") or {}).items() if u.get("ended") else ():
                if v.get("cost_usd") is not None and v.get("basis") != "unknown":
                    cost[named(uid, m)] += v["cost_usd"]
                    weight[named(uid, m)] += pricing.weight(v.get("tokens"))
    rates = {m: cost[m] / weight[m] for m in cost if weight[m]}
    name = getattr(card, "name", None) or (rec.get("harness") or {}).get("name")
    out = {}
    for uid, ts in tries.items():
        if not ts:
            continue
        last, models_ = ts[-1], {}
        measured = [e["usage"] for e in ts if e.get("usage") is not None]
        for u in measured:
            for m, v in (u.get("models") or {}).items():
                p = pricing.price_entry(ws, named(uid, m), v, bool(u.get("ended")), rates)
                g = models_.setdefault(named(uid, m), {"tokens": usage.shape(), "cost_usd": None})
                g["tokens"] = usage.add(g["tokens"], p["tokens"])
                if p.get("cost_usd") is not None:
                    g["cost_usd"] = (g["cost_usd"] or 0.0) + p["cost_usd"]
                for k in ("priced_by", "estimated", "unpriced"):
                    if p.get(k):
                        g[k] = p[k]
        main = max(models_, key=lambda m: (models_[m]["tokens"]["out"], m)) if models_ else named(uid, None)
        costs = [g["cost_usd"] for g in models_.values() if g["cost_usd"] is not None]
        for g in models_.values():
            g["cost_usd"] = round(g["cost_usd"], 6) if g["cost_usd"] is not None else None
        nums = [x for u in measured for x in [u.get("turns")] if x is not None]
        api = [x for u in measured for x in [u.get("api_ms")] if x is not None]
        err = last.get("error")
        row = {"model": main, "effort": (asked.get(uid) or {}).get("effort"),
               "tokens": None if not measured else
               {k: sum(g["tokens"][k] for g in models_.values()) for k in usage.KEYS},
               "cost_usd": round(sum(costs), 6) if costs else None, "models": models_,
               "duration_ms": sum(max(0, (e.get("lastProgressAt") or 0) - (e.get("startedAt") or 0)) for e in ts),
               "state": last.get("state"), "started": _stamp(ts[0].get("startedAt")), "tries": len(ts),
               "turns": sum(nums) if nums else None, "api_ms": sum(api) if api else None,
               "version": next((u["version"] for u in reversed(measured) if u.get("version")), None) or version,
               "harness": name, "log": (units.get(uid) or {}).get("log"),
               **({"error": err, **api_error(err, ws, last.get("status"))} if err else {})}
        # every try, not the last alone: a try a usage limit cut is followed by one that ends well, and the run still
        # hit the limit once
        kinds = [k for e in ts if e.get("error") or e.get("status")
                 for k in [api_error(e.get("error"), ws, e.get("status")).get("api_error_kind")] if k]
        if kinds:
            row["api_errors"] = {k: kinds.count(k) for k in sorted(set(kinds))}
        if not measured:
            row["not_measured"] = True
        said = [e["calls"] for e in ts if e.get("calls")]
        for k in ("answered", "tools"):                     # counts by name
            if parts := [c[k] for c in said if c.get(k) is not None]:
                row[k] = {n: sum(x.get(n, 0) for x in parts) for n in sorted({n for x in parts for n in x})}
        for k in ("tool_errors", "compactions"):
            if parts := [c[k] for c in said if c.get(k) is not None]:
                row[k] = sum(parts)
        for k in ("estimated", "unpriced"):
            if any(g.get(k) for g in models_.values()):
                row[k] = True
        out[uid] = row
    return out
