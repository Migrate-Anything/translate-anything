"""What a test plays of the agents that build the measure: the one of the old code's half (tak/phases/measure/measure.py), and
the lead, whose the rest is (tak/phases/measure/lead.py)."""

from __future__ import annotations

from helpers.actions import as_workflow, units_of
from helpers.flow import tak
from tak.core.util import write_json
from tak.phases.common import master
from tak.phases.measure import lead, measure
from tak.phases.measure.loops import TESTFIX
from tak.run import scratch


def the_builder(a) -> dict:
    """The action sends one agent that builds parts of the measure (the lead, or the old code's half's own), a process
    of its own; its unit."""
    a = as_workflow(a)
    assert a["action"] == "workflow" and a.get("swarm_job"), a
    (u,) = units_of(a)
    assert (u["id"], u["agent_type"]) == (measure.UID, "unit-master") and u["agent"] in ("measure-master", "master-fixer"), u
    return u


def in_place(ws, *keys, but=()) -> None:
    """Parts of the measure that are not under test are in place: the receipts of `keys`, or with no key those of
    every part the lead still has to build (not the ones in `but`, nor those whose name starts with one)."""
    for k in keys or [p.key for p in measure.todo(ws, measure.LATE)]:
        if not any(k == b or k.startswith(b) for b in but):
            ws.write_receipt("tests", k, True, {})


def hands_in(ws, left: dict | None = None, phase: str = measure.EARLY) -> int:
    """The last step of the agent of the old code's half: `left.md` in its scratch folder (name -> why), then its check.
    The check's exit."""
    d = scratch.start(ws, phase, measure.UID)
    if left is not None:
        (d / measure.LEFT).write_text("".join(f"- `{k}`: {why}\n" for k, why in left.items()))
    return tak("verify", "master", phase, "--ws", str(ws.root))


def lead_hands_in(ws, left: dict | None = None) -> list[str]:
    """The lead's last step: a round of the code as it is, the form with the parts of the measure it leaves (name ->
    why), its check. The names of the checks that fail."""
    n = master.last(ws, TESTFIX)
    n = 0 if n is None else n + 1
    assert tak("check", "run", str(n), "--ws", str(ws.root)) == 0
    keys = [it["key"] for it in TESTFIX.items(ws, n)]
    d = scratch.start(ws, lead.PHASE, lead.U)
    if left is not None:
        write_json(d / master.FORM, {"groups": [
            {"kind": "platform", "why": why, "keys": [lead.PART + k]} for k, why in left.items()]
            + ([{"kind": "platform", "why": "not under test", "keys": keys}] if keys else [])})
    tak("verify", "master", lead.PHASE, "--ws", str(ws.root))
    return [c["check"] for c in ws.receipt(lead.PHASE, lead.U).get("checks") or []]
