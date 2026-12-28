"""`tak next`: the deterministic phase machine behind /translate.

The driver (the /translate skill) loops:  a = `tak next`;  do a;  repeat.
Actions:
  {"action": "job", "cmd": "...", "run": "tak job run --ws W", "why": "...", "log": "..."}
                                       a bash step: a driver in a session a person works in runs `run` as a
                                       background command and waits for it. A driver the runner started
                                       (TAK_DRIVER_RUN) gets no `run` but `"then": "end your turn ..."`: it says
                                       which job and why, and ends (scripts/translate.sh runs it, with no time
                                       limit). A human can run `tak job run` too (tak/driver/job.py).
  {"action": "wait", "why": "...", "log": "..."}                         a job is running: say so and end the turn
  {"action": "workflow", "script_path": "...", "units": N, "label": "...", "why": "..."}
                                       Workflow({scriptPath}); when it returns, run `tak next` again: it closes the
                                       dispatch from what each agent handed in (tak/driver/dispatch.py close).
                                       On the process route (tak/driver/swarm.py) the same units come as a job,
                                       `tak swarm run <label>`, which starts their agents and closes the dispatch
  {"action": "done", "report": "..."}                                    stop, print the report
  {"action": "stop", "why": "...", "fix": "..."}                          unrecoverable; tell the user
  {"action": "review", "kind": "...", "file": "...", "summary": "...", "decisions": [...], "verify": "...",
   "approve": "...", "why": "..."}     human review (the source analysis; dependency decisions): the driver talks
                                       it over with the user in the session; headless, it stops
  {"action": "review", "file": "...", "approve": "...", "why": "..."}    acceptance needs not met: print it and stop
`tak next` itself only does cheap work inline; every command step is returned as
a job (see tak/driver/job.py): how long a step takes depends on the repo, and the driver's
Bash calls have a time limit (a background one has none in a session a person works in: there the driver runs
the job itself, in the background). The same holds for a unit whose agent returned without its verify step
(tak/phases/common/send.py `_settle`): its check runs here when it only reads files, and in one job with the others of its
batch when it builds or runs something. Which is which is each kind's row of tak/phases/table.py.

This file is the phase loop: each phase has a step (HANDLERS); next_action calls the current phase's step until
one returns an action.
"""

from __future__ import annotations

from tak.core.util import TakError
from tak.driver import dispatch, job, side, swarm
from tak.phases.analyze import analysismd, resplit_done
from tak.phases.analyze.step_analyze import _analyze, _docs
from tak.phases.analyze.step_recipes import reopen
from tak.phases.analyze.step_resplit import _resplit
from tak.phases.analyze.step_tools import wanted
from tak.phases.build.step_build import _plan, _scaffold
from tak.phases.deps import depsmd
from tak.phases.deps.step_deps import _deps
from tak.phases.finish.step_finish import _deliver, _done, _materials, _report
from tak.phases.gen.step_gen import _gen
from tak.phases.measure.step_measure import early as _measure_early
from tak.phases.measure.step_testfix import _testfix
from tak.phases.modules.step_modules import _integrate, _modules, _wire, gate_review
from tak.run import srclock
from tak.run.registry import ensure_registered
from tak.run.ws import PHASES, Workspace


def review(ws: Workspace, kind: str) -> dict:
    """The review action of a kind (tak/phases/common/reviews.py pending_review: analyze | deps | resplit | modules), as its
    phase makes it; `tak review` and `tak run wait` print the same summary."""
    make = {"analyze": analysismd.review, "resplit": resplit_done.review, "modules": gate_review}
    return make.get(kind, depsmd.review)(ws)


def stopped_after(ws: Workspace) -> str | None:
    """Config `stop_after` once the run has moved past it, else None: a phase, or `<module>:<phase>` in a repo split
    into modules (past it once that module is past the phase)."""
    top = ws.top
    sa = top.config.get("stop_after") or ""
    mid, _, ph = sa.rpartition(":")
    if ph not in PHASES:
        return None
    if not mid:
        return sa if PHASES.index(top.state["phase"]) > PHASES.index(ph) else None
    if mid in top.modules_done or PHASES.index(top.state["phase"]) > PHASES.index("modules"):
        return sa
    cur = top.current()
    return sa if cur.module == mid and PHASES.index(cur.state["phase"]) > PHASES.index(ph) else None


def _stop_after(ws: Workspace) -> dict:
    sa = stopped_after(ws)
    return {"action": "stop", "kind": "stop_after", "phase": ws.state["phase"],
            "why": f"the run stops after the {sa} phase (config stop_after)",
            "fix": f"to go on: `tak init {ws.source} --source-lang {ws.langs[0]} --target {ws.langs[1]} "
                   f"--out {ws.root} --set stop_after=` (or a later phase), then /translate again"}


def _source_moved(ws: Workspace) -> dict | None:
    """The source is kept as the run found it: locked, the run in the guard's list, new files moved out of it, and a
    stop when it changed in any other way."""
    srclock.ensure(ws)
    ensure_registered(ws)        # the guard keeps the source, and lets the agents write, only for a run in its list
    moved = srclock.changed(ws)
    if moved and srclock.tidy(ws, moved):
        moved = srclock.changed(ws)
    if moved:
        return {"action": "stop", "phase": ws.state["phase"],
                "why": f"the source repo {ws.source} changed during the migration: {moved[:10]}",
                "fix": f"undo the change (the source is the oracle), or `tak source accept --ws {ws.root}` "
                       f"if it was on purpose; `tak source unlock --ws {ws.root}` gives write access back"}
    return None


def _opening(ws: Workspace) -> dict | None:
    """What `tak next` asks before any phase's handler, in this order: the first that answers is the action. Each
    is called through its module here, not kept in a list made when this file loads."""
    return (job.check(ws)                # a job runs, or failed
            or _source_moved(ws)
            or dispatch.recover(ws)      # a dispatch still `running` has ended
            or swarm.pending(ws)         # a dispatch of the process route still open: its job, again
            or wanted(ws)                # yolo: tools an agent asked for (.tak/env/wanted/), installed before its unit goes again
            or reopen(ws))               # units reported the frozen recipe wrong: its writer answers before they go again


def next_action(ws: Workspace) -> dict:
    ws = ws.top.current()
    if stopped_after(ws):
        return _stop_after(ws)
    side.ensure(ws)              # agents that work beside the phases: their job runs, whatever the phases do now
    if act := _opening(ws):
        act.setdefault("phase", ws.state["phase"])
        return act
    for _ in range(20):          # phase transitions are cheap; loop until an action is produced
        ws = ws.top.current()    # a module ends, the next one starts
        if stopped_after(ws):
            return _stop_after(ws)
        phase = ws.state["phase"]
        _measure_early(ws)       # the half of the measure the old code gives, built beside the phases (no action)
        act = HANDLERS[phase](ws)
        if act is not None:
            act.setdefault("phase", ws.state["phase"])
            if ws.module:
                act.setdefault("module", ws.module)
            return act
    raise TakError("phase machine did not converge")


HANDLERS = {"analyze": _analyze, "gen": _gen, "docs": _docs, "deps": _deps, "plan": _plan, "scaffold": _scaffold,
            "testfix": _testfix, "integrate": _integrate, "resplit": _resplit, "modules": _modules,
            "wire": _wire,
            "materials": _materials, "deliver": _deliver, "report": _report, "done": _done}
