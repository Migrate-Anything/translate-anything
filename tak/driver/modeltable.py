"""The table of `tak models`, status and the run log: the model and effort of each (phase, agent) pair a run can send
out, each model named for the run's agent program, and CodeWiki's own models.

The rules of the choice are tak/run/models.py. The table is here because it reads two things above them: the agent
program's card (tak/driver/programs/harness.py) and what CodeWiki is set to (tak/driver/docs.py).
"""

from __future__ import annotations

from tak.core.util import merge
from tak.driver import docs
from tak.driver.programs import harness
from tak.run.models import (
    DEFAULT_MODELS,
    DISPATCHED,
    SMALL_LEAF_PHASES,
    driver_effort,
    model_map,
    named,
    pick,
    resolve,
    small_leaf,
    user_models,
)


def table(ws) -> list[dict]:
    """The resolved model and effort for each (phase, agent) pair `tak next` can send out (first try), each model
    named for the run's agent program (`name`); `default`: its tier has no name there, so the program picks."""
    user = user_models(ws)
    rows = [{"phase": "*", "agent": "driver", "effort": driver_effort(ws)}]
    rows += [{"phase": p, "agent": a, **resolve(user, p, a, base=DEFAULT_MODELS)} for p, a in DISPATCHED]
    models = merge(DEFAULT_MODELS, user)
    if esc := models.get("escalate"):
        rows.append({"phase": "*", "agent": f"retry after {esc.get('after_attempts', 1)} tries", **pick(esc)})
    if sl := small_leaf(user, DEFAULT_MODELS):
        for p in SMALL_LEAF_PHASES:
            rows.append({"phase": p, "agent": f"implementer, units <= {sl.get('max_tokens', 0)} tokens",
                         **resolve(user, p, "implementer", base=DEFAULT_MODELS, size=0)})
    card = harness.of(ws)
    rows = [named(ws, r, card) for r in rows]
    mp = model_map(ws)
    for r in rows:
        if r.get("model") in mp:
            r["runs_on"] = mp[r["model"]]
    cw = docs.codewiki_models(ws)
    if cw.get("main_model"):
        rows.append({"phase": "docs", "agent": "codewiki", "model": cw["main_model"],
                     "cluster_model": cw.get("cluster_model"),
                     **{k: cw[k] for k in ("provider", "config_file") if cw.get(k)}})
    return rows
