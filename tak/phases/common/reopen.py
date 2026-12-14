"""The analysis opened again by a later step that found it wrong (the old build's check, the suite review, the
boundary-designer): once for each finding."""

from __future__ import annotations

from tak.core.util import now
from tak.run import trust
from tak.source import analyze


def reopen_analysis(ws, shown: str, key: str, why: list[str], *, kind: str, error: str,
                    late: str = "the analysis is taken as it is (no try left to show the analyst)") -> bool:
    """Open the approved analysis again, once for each set of facts (`key`, kept in the analysis state's list
    `shown`): the analyst sees `why` in its brief (tak/phases/analyze/brief_analysis.py _reopen, by `kind`), fixes its entries or
    keeps them and says why. Out of tries: the warnings book says what it was not shown. True when opened."""
    st = analyze.base.state(ws.top)
    if key in st.get(shown, []):
        return False                         # shown once: the analyst's answer stands
    st.setdefault(shown, []).append(key)
    top = ws.top
    if top.attempts("analyze", analyze.base.UID) >= top.config["max_attempts"]:
        top.save()
        trust.record(top, "analyze", kind.replace("_", "-"), why, next=late, kind="analyze.reopen_unanswered")
        return False
    st.update({"approved": False, "reopen": {"at": now(), "why": why, "kind": kind}})
    st.pop("review_at", None)
    # a failed receipt, not none: the unit goes back to the analyst (no receipt would be checked again at once, and
    # the answer passes: these facts are advice)
    top.write_receipt("analyze", analyze.base.UID, False, {"errors": [error], kind: why}, advice=False)
    top.save()
    top.note(f"the analysis is opened again once ({kind.replace('_', ' ')}): " + why[0], "warn", once=True)
    return True
