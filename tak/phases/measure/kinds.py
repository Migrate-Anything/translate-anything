"""The kinds of unit of the measure and of the writing of the code: the measure's master, the parts of the measure it builds (the harness, the acceptance cases, the test list, the judge of tests
left out, a translated test file), tak's own first checks of the tests (the gate compiles them, reach runs the
harness, confirm lists them), the lead and its team."""

from __future__ import annotations

from tak.core.util import TakError
from tak.driver import team
from tak.phases.common import master
from tak.phases.common.record import DOCS_UNLESS_SPLIT, Check, Kind, is_, starts
from tak.phases.measure import brief_lead, lead, measure
from tak.phases.measure.brief_acceptance import (
    _api,
    _coverage,
    _features,
    _group,
    _needs,
    _repo_unit,
)
from tak.phases.measure.brief_measure import brief as _measure
from tak.phases.measure.brief_tests import (
    _harness_source,
    _harness_target,
    _judge_na,
    _test_list,
    _translate,
)
from tak.run.ws import Workspace
from tak.testing import acceptance
from tak.testing.acceptance import checks as acc_checks
from tak.testing.diff import harnesscheck, reach, sourceside
from tak.testing.translated import sourcelist, testcmd, testmap, tests, testunits
from tak.testing.translated import tests as T

ACC = acceptance.base


def _translation(ws: Workspace, phase: str, uid: str) -> dict:
    return testunits.check_unit(ws, uid) or testunits.verify_translation(ws, uid)


def _harness_args(ws, id_, extra):
    if id_ not in (None, "", "source"):
        raise TakError("usage: tak verify harness (the whole harness) | tak verify harness source (its source "
                       "side alone: unit difftest.source)")
    return "tests", sourceside.UNIT if id_ == "source" else sourceside.TARGET_UNIT


def _tests_args(ws, i, x):
    return "tests", i


def _member_args(ws, id_, extra):
    if not id_ or not team.is_member(id_) or extra:
        raise TakError("usage: tak verify member <your unit id>")
    return "testfix", id_


SLOW = True
# ---- the agent that owns the writing of the code: its check builds, so its step settles it in a job itself
TESTFIX_MASTER = Kind("testfix.master", "testfix", is_(master.UID),
                      brief_lead.brief, Check("master", lambda ws, ph, u: lead.verify(ws), args=master.verb_args),
                      ((master.KIND, "master-fixer"),))
# an agent of its team (tak/driver/team.py): the job that runs the lead sends it, no step does
MEMBER = Kind("testfix.member", "testfix", team.is_member, brief_lead.member,
              Check("member", lambda ws, ph, u: lead.verify_member(ws, u), SLOW, args=_member_args),
              (("member", team.ROLE),))
# ---- the measure's master: what it hands in can be read (each part's own command checked the part)
EARLY_MASTER = Kind("measure.master", "measure", is_(measure.UID),
                    _measure,
                    Check("master", lambda ws, ph, u: measure.verify(ws, ph, u), args=master.verb_args),
                    ((measure.KIND, "measure-master"),), DOCS_UNLESS_SPLIT)
# ---- the parts of the measure (its master builds them: no step sends them)
# builds the harness and runs every case on the source
HARNESS_TARGET = Kind("tests.harness.target", "tests", is_(sourceside.TARGET_UNIT),
                      lambda ws, tree, uid, r: _harness_target(ws, tree),
                      Check("harness", lambda ws, ph, u: harnesscheck.verify_harness(ws, ""), SLOW, args=_harness_args),
                      docs=DOCS_UNLESS_SPLIT)
HARNESS_SOURCE = Kind("tests.harness.source", "tests", is_(sourceside.UNIT),
                      lambda ws, tree, uid, r: _harness_source(ws, tree),
                      Check("harness", lambda ws, ph, u: harnesscheck.verify_harness(ws, "source"), SLOW,
                            args=_harness_args),
                      docs=DOCS_UNLESS_SPLIT)
_ACC = Check("acceptance", lambda ws, ph, u: acc_checks.verify_unit(ws, u), args=_tests_args)
ACCEPTANCE = (
    Kind("tests.acc.features", "tests", is_(ACC.FEATURES), _features, _ACC, docs=DOCS_UNLESS_SPLIT),
    Kind("tests.acc.coverage", "tests", is_(ACC.COVERAGE), _coverage, _ACC, docs=DOCS_UNLESS_SPLIT),
    Kind("tests.acc.needs", "tests", is_(ACC.NEEDS), _needs, _ACC, docs=DOCS_UNLESS_SPLIT),
    Kind("tests.acc.api", "tests", starts(ACC.API), _api, _ACC, docs=DOCS_UNLESS_SPLIT),
    Kind("tests.acc.repo", "tests", starts(ACC.REPO), _repo_unit, _ACC, docs=DOCS_UNLESS_SPLIT),
    Kind("tests.acc.group", "tests", starts(ACC.PREFIX), _group, _ACC, docs=DOCS_UNLESS_SPLIT),
)
ACCEPTANCE_ANY = Kind("acceptance.any", None, check=Check("acceptance", lambda ws, ph, u: acc_checks.verify_unit(ws, u),
                                                          args=_tests_args))
SOURCE_RULE = Kind("tests.source_rule", "tests", is_(sourcelist.RULE), lambda ws, tree, uid, r: _test_list(ws),
                   Check("tests", lambda ws, ph, u: sourcelist.verify_rule(ws), args=_tests_args),
                   docs=DOCS_UNLESS_SPLIT)
NA = Kind("tests.na", "tests", is_(T.NA), _judge_na,
          Check("tests", lambda ws, ph, u: tests.verify_na(ws), args=_tests_args), docs=DOCS_UNLESS_SPLIT)
# ---- tak's own first checks of the tests, run before or without an agent: no brief. Kept as it was before the
# two tables became one: `tak brief tests gate` reaches the brief of a translated test file below.
TESTS_GATE = Kind("tests.gate", "tests", is_(testcmd.GATE),
                  check=Check("tests", lambda ws, ph, u: testcmd.gate(ws), SLOW, args=_tests_args))
REACH = Kind("tests.reach", "tests", is_(reach.UNIT),
             check=Check("tests", lambda ws, ph, u: reach.measure(ws), SLOW, args=_tests_args))
CONFIRM = Kind("tests.confirm", "tests", is_(testmap.CONFIRM),
               check=Check("tests", lambda ws, ph, u: testmap.verify_confirm(ws), SLOW, args=_tests_args))
TRANSLATE = Kind("tests", "tests", None, _translate, Check("tests", _translation, args=_tests_args),
                 docs=DOCS_UNLESS_SPLIT)                          # a translated test file

KINDS = (TESTFIX_MASTER, MEMBER, EARLY_MASTER, HARNESS_TARGET, HARNESS_SOURCE, *ACCEPTANCE, SOURCE_RULE, NA,
         TESTS_GATE, REACH, CONFIRM, TRANSLATE, ACCEPTANCE_ANY)
