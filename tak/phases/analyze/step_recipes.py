"""A frozen recipe opened again by units' reports (tak/run/recipewrong.py): before any other step, the
recipe-writer of that side answers them; then the units that reported go out again."""

from __future__ import annotations

from tak.phases.analyze import kinds as K
from tak.phases.common.send import _errors, _send
from tak.run import recipewrong, trust

PHASE = "analyze"            # the recipe units' receipts (recipe.<side>, recipe.<side>.<n>) live there


def reopen(ws) -> dict | None:
    """The action that has the open reports answered, or None (none open, or the batch just settled)."""
    top = ws.top
    for side in recipewrong.SIDES:
        if act := _side(top, side):
            return act
    return None


def _side(top, side: str) -> dict | None:
    """Batch after batch while reports are open: one settled, the reports taken while it was out open the next."""
    while recipewrong.open_reports(top, side):
        uid = recipewrong.start_batch(top, side)
        n = int(uid.rsplit(".", 1)[1])
        if act := _send(top, PHASE, [uid], K.RECIPE,
                        f"units report the frozen {side} recipe wrong or missing for their work: its "
                        "recipe-writer changes it, and the sample check runs again",
                        check=f"run the {side} recipe written again on the sample program: its writer returned "
                              "without its verify step"):
            return act
        if top.is_done(PHASE, uid):           # passed: changed, or kept as it was (the writer found it right)
            recipewrong.close_batch(top, side, n, "fixed" if recipewrong.changed(top, side, n) else "kept")
            continue
        done = recipewrong.close_batch(top, side, n, "unanswered")
        trust.record(top, PHASE, uid, [f"{r['unit']} on `{r['key']}`: {r['why'][:300]}" for r in done]
                     + [str(e)[:300] for e in _errors(top, PHASE, uid, "the recipe-writer never ran its check")[:3]],
                     next=f"the old {side} recipe stands; the units that reported go on without the change",
                     kind="recipe.report_out_of_tries")
    return None
