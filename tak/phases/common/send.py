"""What every phase's step uses: offering a job, making a unit of a kind, sending out a workflow, the units still to
settle or to send, and the frame of a step.

A step says which kind its units are (tak/phases/common/record.py Kind, from the `kinds.py` of its folder): the kind
gives the unit's word and its agent's role, and the check a unit is settled with. Given several kinds of a phase, a
unit's kind is the first that fits its id, as tak/phases/table.py finds it.

A step of a phase is most often the same two halves: the units that came back with no receipt are checked
(`_settle`), then the ones still to do go out (`_out`); `_send` is both, one after the other. What a step does with
a unit out of tries is its own, and is written where the step is. A step with something between the two halves
calls them apart; a step whose frame is another (the plan's levels, the scaffold's order, a fix loop's master) is
written out, with `_unit` for its units: every step's unit is made there, so the keys of a unit come in one order
in the units file of every dispatch."""

from __future__ import annotations

import shlex
from collections.abc import Callable

from tak.core.util import TakError
from tak.driver import dispatch, job, swarm, wf
from tak.driver import side as lane
from tak.driver.programs import ends, harness
from tak.driver.wf import materialize
from tak.phases.common import checks
from tak.phases.common.record import Kind, first
from tak.run import models
from tak.run.ws import Workspace
from tak.source import analyze, moduletree
from tak.units.plan import unit_sizes

Kinds = Kind | tuple[Kind, ...]


def _kind(kinds: Kinds, phase: str, uid: str, part: str = "check") -> Kind:
    """The kind of unit `uid` among the step's `kinds`: the first of its phase that fits (and has `part`)."""
    k = first((kinds,) if isinstance(kinds, Kind) else kinds, phase, uid, part)
    if k is None:
        raise TakError(f"no {part} is known for unit `{uid}` of phase `{phase}` among the kinds of its step")
    return k


def _job(ws: Workspace, args: str, why: str) -> dict:
    return job.offer(ws, args, why)


def _sizes(ws: Workspace) -> dict[str, int]:
    """Source tokens per implementation unit, for `models.small_leaf` ({} if the plan cannot say)."""
    try:
        return unit_sizes(ws, moduletree.tree(ws))
    except Exception:  # noqa: BLE001
        return {}


def _dispatch(ws: Workspace, phase: str, units: list[dict], why: str, round_: int | None = None,
              route: str | None = None, side: bool = False) -> dict | None:
    """Send units out: a workflow for the driver to run, or on the process route the job that starts their agents
    (tak/driver/swarm.py). A try is counted later, when the agent really returns: the next `tak next` closes the dispatch
    from what each agent handed in (tak/driver/dispatch.py `close`). `route`: the route of this dispatch alone,
    whatever the run's is (the agent that owns a fix loop is always a process of its own, tak/phases/common/fixloop.py).
    `side`: the units work beside the phases (tak/driver/side.py): their agents are started here, processes of their
    own whatever the run's route, and nothing is given back for the driver to do (None), so the phase that sends them
    goes on in the same `tak next`."""
    if side:
        route = swarm.PROCESS
    cap = ws.config["max_units_per_workflow"]
    chunk = units[:cap]
    ids = {u["id"] for u in chunk}
    sizes = _sizes(ws) if models.phase_key(phase) in models.SMALL_LEAF_PHASES else {}
    card = harness.of(ws)                              # names each unit's model for the run's agent program
    for u in chunk:
        u["deps"] = [d for d in u.get("deps", []) if d in ids]
        u |= models.for_unit(ws, phase, u["id"], u["agent"], sizes.get(u["id"]), card=card)
        u["agent_type"] = models.agent_type(u["agent"])     # the file of agents/ (its tools); `agent` stays the role
        # a stale failed receipt would hide this try from the settle step; what the try before said is not this try's
        ws.receipt_path(phase, u["id"]).unlink(missing_ok=True)
        ws.said_path(phase, u["id"]).unlink(missing_ok=True)
    if not side:
        job.reset(ws)
    label = dispatch.new_label(ws, phase)
    args = {"phase": phase, "round": round_, "units": chunk}
    # the process route: tak starts the agents itself, in a job (tak/driver/swarm.py); else Claude Code's Workflow tool
    by_job = (route or swarm.route(ws)) == swarm.PROCESS
    path = wf.write_units(ws, label, args) if by_job else materialize(ws, "swarm", label, args)
    dispatch.start(ws, phase, label, [u["id"] for u in chunk], path,
                   {u["id"]: {**{k: u[k] for k in ("agent", "model", "effort") if u.get(k)},
                              **({"runs_on": r} if (r := models.runs_on(ws, u.get("model"))) else {}),
                              "try": ws.attempts(phase, u["id"]) + 1,
                              **({"size": sizes[u["id"]]} if u["id"] in sizes else {})} for u in chunk},
                   route=swarm.PROCESS if by_job else None, side=side)
    if side:
        lane.ensure(ws)
        return None
    dropped = len(units) - len(chunk)
    why += f" ({dropped} more units queued for the next batch)" if dropped else ""
    if by_job:
        return swarm.offer(ws, label, why, path, len(chunk))
    act = {"action": "workflow", "script_path": str(path), "units": len(chunk), "label": label, "why": why}
    if warning := ends.runtime().next_warning():        # what the driver's own program would do to the workflow
        act["warning"] = warning
    return act


def _unsettled(ws: Workspace, phase: str, ids: list[str]) -> list[str]:
    """Units sent out before that have no receipt yet (agent skipped its verify step, or its run was cut short)."""
    return [i for i in ids if ws.tries(phase, i) > 0 and ws.receipt(phase, i) is None]


def _settle(ws: Workspace, phase: str, ids: list[str], kinds: Kinds, why: str = "") -> dict | None:
    """The units of `ids` whose agents returned without a receipt are checked for them, each by the check of its
    kind (`kinds`: the step's; the check `tak verify` runs). A check that only reads files runs here; the ones
    that build, run tests or run a tool go together in one job, with the unit ids in its command
    (`tak settle <phase> <unit>...`): `tak next` runs in the driver's foreground call, which has a time limit.
    Returns that job's action, or None when nothing is left to check."""

    left = _unsettled(ws, phase, ids)
    check = {i: _kind(kinds, phase, i).check for i in left}
    late = [i for i in left if check[i].slow]
    for i in left:
        if i not in late:
            checks.run(ws, check[i].run, phase, i, home=ws)
    if not late:
        return None
    # the job is the workspace's at work (a module's, in a split repo), also for a unit of the whole repo
    return _job(ws.top.current(), shlex.join(["settle", phase, *late]),
                why or f"check {len(late)} units of {phase} whose agents returned without their verify step")


def _pending(ws: Workspace, phase: str, ids: list[str]) -> list[str]:
    return [i for i in ids if not ws.is_done(phase, i) and not ws.is_failed(phase, i)]


def _unit(uid: str, kind: Kind, deps: list[str] | None = None, label: str | None = None) -> dict:
    """One unit as `_dispatch` takes it: its `kind` word and its agent's role are the kind's (`label`: the word,
    for a kind that has several: a unit of the plan is `impl` or `int`)."""
    return {"id": uid, "kind": kind.word(label), "agent": kind.role(label), "deps": deps or []}


def _errors(ws: Workspace, phase: str, uid: str, *none: str) -> list:
    """What the unit's last check said; `none` when it has no receipt, or one that names no error."""
    return (ws.receipt(phase, uid) or {}).get("errors") or list(none)


def _out(ws: Workspace, phase: str, ids: list[str], unit: Kinds | Callable[[str], dict],
         why: str | Callable[[list[str]], str], **how) -> dict | None:
    """The second half of a step: the units of `ids` still to do go out, or None when none is. `unit`: the kind of
    every unit (or the kinds: each unit's is the first that fits its id), or what makes the unit of an id. `why`:
    the dispatch's reason, or what says it from the ids that go out (asked only when some do). `how`: passed on to
    `_dispatch` (`route`)."""
    pending = _pending(ws, phase, ids)
    if not pending:
        return None
    make = unit if callable(unit) else lambda i: _unit(i, _kind(unit, phase, i, "brief"))
    return _dispatch(ws, phase, [make(i) for i in pending], why(pending) if callable(why) else why, **how)


def _send(ws: Workspace, phase: str, ids: list[str], unit: Kinds | Callable[[str], dict],
          why: str | Callable[[list[str]], str], *, check: str = "", kinds: Kinds | None = None, **how) -> dict | None:
    """The frame of a step: the units of `ids` that came back with no receipt are checked (`_settle`; `check` is its
    job's reason; `kinds`: the kinds it settles by, when `unit` is a function), then the ones still to do go out
    (`_out`). None: every unit is done or out of tries, and the step goes on with what it does then."""
    return _settle(ws, phase, ids, unit if kinds is None else kinds, check) or _out(ws, phase, ids, unit, why, **how)


def _failed(ws, why: str) -> bool:
    """A module of a split repo failed: it is split again (config analyze.resplit), once; a module a re-split made
    is not split again, nor one whose re-split could not be made (`resplit_off`): it goes on as it is, with
    warnings (tak/run/trust.py)."""
    top = ws.top
    if not ws.module or not top.config["analyze"].get("resplit") or ws.module in top.state.get("resplit_born", []) \
            or ws.state.get("resplit_off"):
        return False
    ws.state["resplit_why"] = why
    ws.save()
    ws.set_phase("resplit")
    top.note(f"module {ws.module} failed ({why}): it is split again"
             + ("" if len(analyze.resplit.resplit_parts(top, ws.module)) > 1 else
                " (it cannot be: one file, so it goes on as it is)"))
    return True


def forget(ws, phase: str, uid: str) -> None:
    """A unit starts over in a phase: no receipt, no tries."""
    ws.receipt_path(phase, uid).unlink(missing_ok=True)
    ws.reset_tries(phase, uid)
