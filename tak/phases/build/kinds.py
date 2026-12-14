"""The kinds of unit that write the new code: the plan, the boundary-designer's answer, the program-wide decisions,
scaffold (the gate builds the skeleton), implement (its check builds), the code review (reads only), and the
build's master (the agent sent for a failed build no unit's file holds)."""

from __future__ import annotations

from tak.boundary import design
from tak.phases.build import buildfix, plancheck, verify
from tak.phases.build.brief_boundary import _boundary_brief
from tak.phases.build.brief_implement import _gate, _implement, _review, _scaffold_unit
from tak.phases.build.brief_plan import _decide_root, _decision_review, _plan
from tak.phases.common import master
from tak.phases.common.brief_master import build_brief
from tak.phases.common.record import Check, Kind, is_
from tak.testing.target import review
from tak.units import decisions

SLOW = True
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
# the gate and a unit's skeleton have one check; the gate's builds the skeleton, so it is settled in a job
GATE = Kind("scaffold.gate", "scaffold", is_(verify.GATE), _gate,
            Check("scaffold", lambda ws, ph, u: verify.verify_scaffold(ws, u), SLOW), (("int", "integrator"),))
SCAFFOLD_UNIT = Kind("scaffold", "scaffold", None, _scaffold_unit,
                     Check("scaffold", lambda ws, ph, u: verify.verify_scaffold(ws, u)),
                     (("impl", "scaffolder"), ("int", "scaffolder")))
SCAFFOLD = (GATE, SCAFFOLD_UNIT)
IMPLEMENT = Kind("implement", "implement", None, _implement,
                 Check("implement", lambda ws, ph, u: verify.verify_implement(ws, u), SLOW,
                       # settle: one build for them all
                       batch=lambda ws, ph, us: verify.verify_implement_batch(ws, us, phase=ph)),
                 (("impl", "implementer"), ("int", "integrator")))
REVIEW = Kind("review", "review", None, _review, Check("review", lambda ws, ph, u: review.verify(ws, u)),
              (("impl", "code-reviewer"),))
BUILDFIX = Kind("buildfix.master", "buildfix", is_(master.UID), build_brief,
                Check("master", lambda ws, ph, u: buildfix.verify_master(ws, u), SLOW, args=master.verb_args),
                ((master.KIND, "master-fixer"),))

KINDS = (PLAN, BOUNDARY, *DECIDE, *SCAFFOLD, IMPLEMENT, REVIEW, BUILDFIX)
