"""What a test plays of the agent that builds the measure (tak/phases/measure/measure.py), sent in the tests phase."""

from __future__ import annotations

from helpers.actions import as_workflow, units_of
from helpers.flow import tak
from tak.phases.measure import measure
from tak.run import scratch


def the_builder(a) -> dict:
    """The action sends the one agent that builds the measure, a process of its own; its unit."""
    a = as_workflow(a)
    assert a["action"] == "workflow" and a.get("swarm_job"), a
    (u,) = units_of(a)
    assert (u["id"], u["agent"], u["agent_type"]) == (measure.UID, "measure-master", "unit-master"), u
    return u


def in_place(ws, *keys, but=()) -> None:
    """Parts of the measure that are not under test are in place: the receipts of `keys`, or with no key those of
    every part the late send still has to build (not the ones in `but`, nor those whose name starts with one)."""
    for k in keys or [p.key for p in measure.todo(ws, measure.LATE)]:
        if not any(k == b or k.startswith(b) for b in but):
            ws.write_receipt("tests", k, True, {})


def hands_in(ws, left: dict | None = None, phase: str = measure.LATE) -> int:
    """The master's last step: `left.md` in its scratch folder (name -> why), then its check. The check's exit."""
    d = scratch.start(ws, phase, measure.UID)
    if left is not None:
        (d / measure.LEFT).write_text("".join(f"- `{k}`: {why}\n" for k, why in left.items()))
    return tak("verify", "master", phase, "--ws", str(ws.root))
