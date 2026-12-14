"""The check of an answer file that lists items (the analysis's found code, tak/source/analyze/check.py; the deps
list, tak/source/deps.py; a split round's not_carried, tak/source/analyze/split.py). The caller tests each item and
fills two lists, in the order of its tests: `shape`, what the steps after cannot read (it fails the receipt), and
`form`, what is only written short of the rules (advice). Each caller keeps its tests and its words; this file says
what is done with the two lists and with the faults of an item's citations, and holds the two rules they share.
"""

from __future__ import annotations

from tak.core import checks

WHY_MIN = 20        # the characters of a "why" that is a sentence


def strs(x) -> bool:
    """A list of strings none of which is blank (an empty list is one)."""
    return isinstance(x, list) and all(isinstance(v, str) and v.strip() for v in x)


class ItemCheck:
    """The two checks of an answer's items: `shape_id` (protocol) and `form_id` (lint)."""

    def __init__(self, ws, shape_id: str, form_id: str, unit: str = ""):
        self.ws, self.shape_id, self.form_id, self.unit = ws, shape_id, form_id, unit

    def report(self, probs: list, case: str, where: str, shape: list[str], form: list[str],
               form_case: str | None = None) -> bool:
        """One item's two lists: a shape fault is an error in `probs` (False: the caller goes to the next item);
        else its form faults are advice (case `form_case` when the caller names it otherwise)."""
        if shape:
            probs.append(checks.fail(self.ws, self.shape_id, case, f"{where}: " + "; ".join(shape)))
            return False
        if form:
            checks.fail(self.ws, self.form_id, case if form_case is None else form_case, f"{where}: " + "; ".join(form),
                        unit=self.unit)
        return True

    def cited(self, probs: list, check_id: str, case: str, where: str, bad: list[str]) -> bool:
        """The faults of an item's citations (the first five) as one error of `check_id`; False when there are."""
        if bad:
            probs.append(checks.fail(self.ws, check_id, case, f"{where}: " + "; ".join(bad[:5])))
            return False
        return True
