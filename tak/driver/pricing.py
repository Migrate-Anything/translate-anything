"""What tokens cost, for the run log (tak/cli/report/runlog.py) and for tools that price an old run's agents again.

Weighted tokens: Claude's price ratios (cache write 1.25x / 2x input, cache read 0.1x, output 5x), the same for
every model, so no price table is needed to split a driver session's exact cost among its agents, or to price a try
cut before its end by what the other agents of its model cost per weighted token. Config `prices` (USD per million:
`in`, `out`, optional `cache_read` / `cache_write`; key = the model name, or a part of it) prices a model its agent
program has no price for. A cost nobody knows is None, never $0 (`Usd`).
"""

from __future__ import annotations

from collections import defaultdict

from tak.core.util import read_json
from tak.driver import journal
from tak.driver.programs import usage
from tak.run.ws import Workspace

WEIGHTS = dict(zip(usage.KEYS, (1.0, 1.25, 2.0, 0.1, 5.0)))


def weight(t: dict) -> float:
    return sum(WEIGHTS[k] * (t or {}).get(k, 0) for k in WEIGHTS)


def rates(ws: Workspace, skip: str) -> dict[str, float]:
    """USD per weighted token per model, seen in this workspace's runs with an exact cost."""
    cost, w = defaultdict(float), defaultdict(float)
    for p in (journal.folder(ws) / "runs").glob("*.json"):
        r = read_json(p)
        if r["run"] == skip or r.get("estimated"):
            continue
        for m, v in r.get("models", {}).items():
            if v.get("weight"):
                cost[m] += v["cost_usd"]
                w[m] += v["weight"]
    return {m: cost[m] / w[m] for m in cost if w[m]}


def same_model(m: str | None, names) -> str | None:
    """The name in `names` for model m: transcripts can drop the gateway's provider part that modelUsage keeps
    (DeepSeek-V4-Flash vs fai/DeepSeek-V4-Flash)."""
    if not m or m in names:
        return m
    hits = [n for n in names if n.rpartition("/")[2] == m.rpartition("/")[2]]
    return hits[0] if len(hits) == 1 else m


def price(ws: Workspace, model: str) -> dict | None:
    """Config `prices` entry of a model: its exact name first, else the first key that is part of it or names it
    with a gateway's provider part (fai/DeepSeek-V4-Flash for DeepSeek-V4-Flash, the name the model answers with)."""
    ps = ws.config.get("prices", {})
    m = model or ""
    return ps.get(m) or next((p for k, p in ps.items() if k in m or k.rpartition("/")[2] == m.rpartition("/")[2]),
                             None)


def price_rate(ws: Workspace, model: str) -> float:
    p = price(ws, model)
    return p["in"] / 1e6 if p else 0.0


def priced(p: dict, t: dict) -> float:
    """USD for these tokens at price `p` (per million: in, out, optional cache_read / cache_write, else `in`)."""
    cr, cw = p.get("cache_read", p["in"]), p.get("cache_write", p["in"])
    return (t["in"] * p["in"] + (t["cw5m"] + t["cw1h"]) * cw + t["cr"] * cr + t["out"] * p["out"]) / 1e6


class Usd:
    """Costs added up, where a part may have none. `value` is None when parts were added and none had a number (a cost
    nobody knows is not $0), else the sum of those that had one. `unpriced` and `not_measured` count the others: a
    model with no price anywhere, an agent whose tokens nobody read."""

    def __init__(self) -> None:
        self.usd, self.known, self.unpriced, self.not_measured = 0.0, 0, 0, 0

    def add(self, cost, why: str = "") -> Usd:
        if cost is not None:
            self.usd += cost
            self.known += 1
        elif why == "unpriced":
            self.unpriced += 1
        else:
            self.not_measured += 1
        return self

    @property
    def value(self) -> float | None:
        return None if not self.known and (self.unpriced or self.not_measured) else self.usd

    @property
    def missing(self) -> dict:
        return {k: n for k in ("unpriced", "not_measured") if (n := getattr(self, k))}

    def rounded(self, digits: int = 4) -> float | None:
        return None if self.value is None else round(self.value, digits)


def agent_cost(a: dict) -> tuple[float | None, str]:
    """(an agent's cost, why it has none): `unpriced` when no price is known for its model, `not_measured` when its
    tokens were not read (a card with no reader, a workflow's agent with no transcript). An agent that was read and
    spent no token costs 0."""
    if a.get("cost_usd") is not None:
        return a["cost_usd"], ""
    if a.get("not_measured"):
        return None, "not_measured"
    if a.get("unpriced"):
        return None, "unpriced"
    t = a.get("tokens")
    return (0.0, "") if isinstance(t, dict) and not any(t.values()) else (None, "not_measured")


def price_entry(ws: Workspace, name: str, v: dict, ended: bool, rates: dict) -> dict:
    """One model's tokens of one try, priced: by the program's own cost when it gives one it has a price for
    (`harness`); else by config `prices` (`config`); a try cut before its end, by what this dispatch's other agents
    of the model cost per weighted token, else `prices` (`estimated`). No price anywhere: `unpriced`, the program's
    guess kept when it gave one, else no cost."""
    t, cost, basis = v.get("tokens") or usage.shape(), v.get("cost_usd"), v.get("basis")
    if cost is not None and basis != "unknown":
        return {"tokens": t, "cost_usd": cost, "priced_by": "harness"}
    if not ended and cost is None and rates.get(name):
        return {"tokens": t, "cost_usd": weight(t) * rates[name], "priced_by": "rate", "estimated": True}
    if p := price(ws, name):
        return {"tokens": t, "cost_usd": priced(p, t), "priced_by": "config", **({} if ended else {"estimated": True})}
    return {"tokens": t, "cost_usd": cost, "unpriced": True}
