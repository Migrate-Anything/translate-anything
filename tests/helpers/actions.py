"""What a test reads of an action of `tak next` that sends units out: the args its script carries (tak/driver/wf.py
`read`). One place, so that every helper reads a workflow script and a units file of the process route alike."""

from __future__ import annotations

from tak.driver import wf


def args_of(action: dict) -> dict:
    return wf.read(action["script_path"])


def units_of(action: dict) -> list[dict]:
    return args_of(action)["units"]


def phase_of(action: dict) -> str:
    return args_of(action)["phase"]


def is_swarm_job(action: dict) -> bool:
    """The job of a dispatch of the process route (tak/driver/swarm.py): `tak swarm run <label>`."""
    return action.get("action") == "job" and action.get("cmd", "").split()[1:3] == ["swarm", "run"]


def as_workflow(action: dict) -> dict:
    """The process route's job seen as the workflow it replaces: the same units, the same label. The helpers that play
    `tak next` read units and hand in their words alike on both routes; `hand_in` (tests/conftest.py) then runs the job
    where the driver's next `tak next` closed the workflow."""
    return {**action, "action": "workflow", "swarm_job": True} if is_swarm_job(action) else action


def run_swarm(w, rec: dict, lost=(), poll: float = 0.01) -> dict:
    """The job of a dispatch of the process route, run here as the runner would run it (`tak job run`), its agents the
    fake program of the run's card: each ends with exit 0, but those of `lost` with 1 (on the Workflow route, an agent
    that handed in no words and left no ending in the driver's log). Gives the closed record."""
    import json
    import os

    from tak.core.util import now
    from tak.driver import dispatch, job, swarm
    jw = w.top.current()
    plan = w.top.root.parent / f"agent-plan-{os.getpid()}.json"
    plan.write_text(json.dumps({u: {"exit": 1} for u in lost}))
    before = os.environ.get("AGENT_PLAN")
    os.environ["AGENT_PLAN"] = str(plan)
    try:
        rc = swarm.run(jw, rec["label"], poll=poll)
    finally:
        os.environ.pop("AGENT_PLAN") if before is None else os.environ.update(AGENT_PLAN=before)
        plan.unlink(missing_ok=True)
    jrec = job.load(jw)
    if jrec.get("args") == swarm.args(rec["label"]):
        jrec.update(status="ok" if rc == 0 else "failed", started=jrec.get("started") or now(), ended=now(), exit=rc,
                    runs=jrec.get("runs", 0) + 1)
        job.save(jw, jrec)
    return dispatch.load(w, rec["label"])


def tally(ws) -> dict:
    """How each unit a dispatch sent out stands at the end: its receipt, its tries, its interruptions. Whatever starts
    the agents (the Workflow tool, or tak itself on the process route), these must be the same."""
    from tak.run import dispatched
    units = sorted({(r["phase"], u) for r in dispatched.all_dispatches(ws) for u in r["units"]})
    return {f"{ph}/{u}": [ws.receipt_state(ph, u), ws.attempts(ph, u), ws.interrupts(ph, u)] for ph, u in units}
