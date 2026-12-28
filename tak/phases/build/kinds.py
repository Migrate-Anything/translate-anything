"""The kinds of unit before the new code is written: the plan, the boundary-designer's answer, the program-wide
decisions, the skeleton."""

from __future__ import annotations

from tak.boundary import design
from tak.phases.build import plancheck, verify
from tak.phases.build.brief_boundary import _boundary_brief
from tak.phases.build.brief_plan import _decide_root, _decision_review, _plan
from tak.phases.build.brief_scaffold import _scaffold_unit
from tak.phases.common.record import Check, Kind, is_
from tak.units import decisions

PLAN = Kind("plan", "plan", None, _plan, Check("plan", lambda ws, ph, u: verify.verify_plan(ws, u)),
            (("plan", "planner"),))
BOUNDARY = Kind("boundary", "boundary", None, _boundary_brief,
                Check("boundary", lambda ws, ph, u: design.verify(ws),
                      args=lambda ws, i, x: ("boundary", design.uid(ws))),
                (("plan", "boundary-designer"),))
DECIDE_REVIEW = Kind("decide.review", "decide", is_(decisions.REVIEW), lambda ws, tree, uid, r: _decision_review(ws),
                     Check("decide", lambda ws, ph, u: decisions.verify_review(ws)),
                     (("review", "decision-reviewer"),))
DECIDE_ROOT = Kind("decide", "decide", None, _decide_root,
                   Check("decide", lambda ws, ph, u: plancheck.verify_decide(ws, u)), (("plan", "planner"),))
DECIDE = (DECIDE_REVIEW, DECIDE_ROOT)
SCAFFOLD = Kind("scaffold", "scaffold", None, _scaffold_unit,
                     Check("scaffold", lambda ws, ph, u: verify.verify_scaffold(ws, u)),
                     (("impl", "scaffolder"), ("int", "scaffolder")))

KINDS = (PLAN, BOUNDARY, *DECIDE, SCAFFOLD)
