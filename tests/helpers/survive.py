"""Helpers of test_survive.py that other test files use too."""

from helpers import flow
from helpers.flow import ROOT_MD
from tak.cli import main
from tak.core.util import write_json
from tak.driver import dispatch


def nxt(ws):
    """`tak next` (helpers/flow.py) with no workflow handed in first: an agent that has not returned stays out, so
    a new driver finds its dispatch open (test_survive.py)."""
    return flow.nxt(ws, report=False)


def to_plan_root(ws):
    """Up to the first workflow: the ROOT planner."""
    assert nxt(ws)["action"] == "job"
    assert main(["deps", "scan", "--ws", str(ws.root)]) == 0
    a = nxt(ws)                         # the dep-lister answered as the draft: no package, so on to the plan
    assert a["action"] == "workflow" and a["phase"] == "plan" and "done_cmd" not in a
    rec = dispatch.load(ws, a["label"])
    assert rec["status"] == "running" and rec["units"] == ["ROOT"] and rec["driver"] == "test"
    return a


def plan_root(ws):
    ws.plan_md("ROOT").parent.mkdir(parents=True, exist_ok=True)
    ws.plan_md("ROOT").write_text(ROOT_MD)
    write_json(ws.plan_json("ROOT"), {"node": "ROOT", "target_module": "", "integration_files": ["calc/Cargo.toml"]})
