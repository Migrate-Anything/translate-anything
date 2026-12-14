"""The resplit step of `tak next`: a module of a split repo that failed is split again, once."""

from __future__ import annotations

from tak.phases.analyze import kinds as K
from tak.phases.analyze import resplit_done
from tak.phases.common.reviews import pending_review
from tak.phases.common.send import (
    _send,
)
from tak.run import trust
from tak.source import analyze


def _resplit(ws):
    uid = f"resplit.{ws.module}"
    if len(parts := analyze.resplit.resplit_parts(ws.top, ws.module)) < 2:
        return _no_resplit(ws, f"{analyze.split._no_split(ws.top, parts)}, so a re-split cannot help")
    if act := _send(ws, "resplit", [uid], K.RESPLIT,
                    lambda _: f"module {ws.module} failed ({ws.state.get('resplit_why')}): split it again, merge it "
                              "with a module not done yet, or change an edge"):
        return act
    if not ws.is_done("resplit", uid):
        return _no_resplit(ws, "its re-split does not pass its checks after every try: "
                               f"{(ws.receipt('resplit', uid) or {}).get('errors', [])[:3]}")
    if pending_review(ws) == "resplit":
        return resplit_done.review(ws)
    r = resplit_done.apply_resplit(ws)
    if not r["ok"]:
        return _no_resplit(ws, f"its re-split does not pass as a split: {r['errors'][:3]}")
    return None


def _no_resplit(ws, why: str) -> None:
    """A failed module that cannot be split again goes on as it is: back to the phase it failed in (implement: its
    units delivered as they are; integrate: done with its mixed-build failures), with the reason in the warnings."""
    trust.record(ws, "resplit", f"resplit.{ws.module}", [f"the module failed ({ws.state.get('resplit_why')}) and {why}"],
                 next="the module goes on as it is", kind="resplit.off")
    ws.state["resplit_off"] = why
    ws.save()
    back = next((h["phase"] for h in reversed(ws.state.get("history", [])) if h["phase"] != "resplit"), "implement")
    ws.set_phase(back)
