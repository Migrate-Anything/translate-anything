"""The steps of the program-wide decisions (tak/units/decisions.py): the reviewer after ROOT's plan, then ROOT's planner
on the decisions sent back.

One state, ws.state["decide"], walks through the stages:
  review   the decision-reviewer reads ROOT's answers once (phase decide, unit decisions.review), after ROOT's plan
  root     ROOT's planner on the decisions sent back: it changes them or says why they stand, once; nobody reads its
           answer again: each finding is a warning line with ROOT's words
`step(ws)` runs once, when ROOT's plan passed and before the plans below it.

Each decision sent to ROOT goes there max_attempts times in the run (tak/run/budget.py); out of sends, the finding is
a warning line with its words.
"""

from __future__ import annotations

from tak.driver import dispatch
from tak.phases.build import kinds as K
from tak.phases.common.send import _errors, _send, forget
from tak.run import budget, trust
from tak.source.tree import ROOT
from tak.units import decisions as dec


def step(ws):
    """ROOT's decisions reviewed once, after ROOT's plan passed (None: nothing to do, or done)."""
    st = ws.state.get("decide")
    if st is None:
        if not (dec.active(ws) and dec.answers(ws)) or ws.state.get("decisions_reviewed"):
            return None
        st = {"stage": "review", "open": {}, "changed": []}
        ws.state["decide"] = st
        forget(ws, dec.PHASE, dec.REVIEW)
        ws.save()
    return {"review": _review, "root": _root}[st["stage"]](ws, st)


def _send_root(ws, st: dict) -> bool:
    """ROOT's planner gets the decisions sent back: what they say now, to tell a change from none. A thing sent back
    as often as a run allows is not sent: a warning line with its words (tak/run/budget.py). False: none is left."""
    for i in list(st["open"]):
        if not budget.send(ws, i, ROOT):
            trust.record(ws, dec.PHASE, i, [*st["open"].pop(i), budget.went(ws, i)],
                         next="it stands as ROOT's plan has it", kind="decide.sent_back_left")
    if not st["open"]:
        return False
    st["stage"] = "root"
    st["before"] = dec.by_id(ws)
    forget(ws, dec.PHASE, ROOT)
    return True


def _finish(ws, msg: str):
    ws.state["decisions_reviewed"] = True
    ws.state.pop("decide", None)
    ws.save()
    ws.note(msg)


def _review(ws, st: dict):
    if act := _send(ws, dec.PHASE, [dec.REVIEW], K.DECIDE_REVIEW,
                    "review ROOT's program-wide decisions against the spec and the source"):
        return act
    r = ws.receipt(dec.PHASE, dec.REVIEW) or {}
    found = r.get("conflicts") or {} if r.get("ok") else {}
    if not r.get("ok"):
        trust.record(ws, dec.PHASE, dec.REVIEW, r.get("errors") or ["no valid review after its tries"],
                     next="the program-wide decisions stand as ROOT wrote them", action="dropped",
                     kind="decide.review_dropped")
    if not found:
        return _finish(ws, "program-wide decisions reviewed")
    st["open"] = {i: [f"the reviewer: {v['why']} (evidence: {', '.join(v['evidence'][:6])})"]
                  for i, v in found.items()}
    st["found"] = sorted(st["open"])
    if not _send_root(ws, st):
        return _finish(ws, "program-wide decisions reviewed; the conflicts found stand")
    ws.save()
    return _root(ws, st)


def _answered(ws, st: dict, changed: list[str]):
    """The review's findings came back to ROOT this one time: each is a warning line with what the reviewer found and
    what ROOT did (its new answer, or why it keeps it, and its words), and nobody reads it again."""
    said = dispatch.last_words(ws, dec.PHASE, ROOT)
    now_ = dec.by_id(ws)
    for i in st.get("found") or list(st["open"]):
        why = (st["open"].get(i) or [""])[0]
        if i in changed:
            did = f"ROOT changed it: {(now_.get(i) or {}).get('answer', '')[:300]}"
        else:
            k = (now_.get(i) or {}).get("kept_because") or ""
            did = f"ROOT keeps it: {str(k)[:300]}" if k else "ROOT gave no valid answer: it stands"
        trust.record(ws, dec.PHASE, i, [why[:600], did, *([f"ROOT said: {said[:300]}"] if said else [])],
                     next="sent back once and not read again (REPORT.md lists the review and the changes)",
                     kind="decide.sent_back_once")
    return _finish(ws, "program-wide decisions reviewed" + (f"; changed: {', '.join(changed)}" if changed else ""))


def _root(ws, st: dict):
    if act := _send(ws, dec.PHASE, [ROOT], K.DECIDE_ROOT,
                    f"ROOT's program-wide decisions sent back: {', '.join(st['open'])}"):
        return act
    if not ws.is_done(dec.PHASE, ROOT):
        trust.record(ws, dec.PHASE, ROOT,
                     _errors(ws, dec.PHASE, ROOT, f"no valid answer on the decisions sent back: {', '.join(st['open'])}"),
                     next="the decisions sent back stand as they were", action="dropped", kind="decide.root_dropped")
        return _answered(ws, st, [])
    now_ = dec.by_id(ws)
    changed = [i for i in st["open"] if (now_.get(i) or {}).get("answer", "").strip()
               != ((st["before"].get(i) or {}).get("answer") or "").strip()]
    for i in changed:
        dec.record_change(ws, i, st["before"].get(i) or {}, now_[i], st["open"][i])
    st["changed"] = changed
    return _answered(ws, st, changed)
