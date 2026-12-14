"""The kinds of unit of the measure and the test-fix loop: the measure's master (sent early in `measure`, late in
`tests`), the parts of the measure it builds (the harness, the acceptance cases, the test list, the judge of tests
left out, a translated test file), tak's own first checks of the tests (the gate compiles them, reach runs the
harness, confirm lists them), and the master of the test-fix loop."""

from __future__ import annotations

from tak.core.util import TakError
from tak.phases.common import master
from tak.phases.common.brief_master import brief as _master
from tak.phases.common.record import DOCS_UNLESS_SPLIT, Check, Kind, is_, starts
from tak.phases.measure import measure
from tak.phases.measure.brief_acceptance import (
    _api,
    _coverage,
    _features,
    _group,
    _needs,
    _repo_unit,
    _review_cases,
)
from tak.phases.measure.brief_measure import brief as _measure
from tak.phases.measure.brief_tests import (
    _harness_source,
    _harness_target,
    _judge_na,
    _test_list,
    _translate,
)
from tak.phases.measure.loops import TESTFIX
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


SLOW = True
# ---- a fix loop's master: what it hands in can be read (no measure runs)
TESTFIX_MASTER = Kind("testfix.master", "testfix", is_(master.UID),
                      lambda ws, tree, uid, r: _master(ws, tree, uid, r, TESTFIX),
                      Check("master", lambda ws, ph, u: master.verify(ws, TESTFIX, u), args=master.verb_args),
                      ((master.KIND, "master-fixer"),))
# ---- the measure's master: what it hands in can be read (each part's own command checked the part);
# the late one's then runs tak's own measures of the measure: the runner's list, the reach, the coverage
EARLY_MASTER = Kind("measure.master", "measure", is_(measure.UID),
                    lambda ws, tree, uid, r: _measure(ws, tree, uid, r, measure.EARLY),
                    Check("master", lambda ws, ph, u: measure.verify(ws, ph, u), args=master.verb_args),
                    ((measure.KIND, "measure-master"),), DOCS_UNLESS_SPLIT)
LATE_MASTER = Kind("tests.master", "tests", is_(measure.UID),
                   lambda ws, tree, uid, r: _measure(ws, tree, uid, r, measure.LATE),
                   Check("master", lambda ws, ph, u: measure.verify(ws, ph, u), SLOW, args=master.verb_args),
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
    Kind("tests.acc.review", "tests", starts(ACC.REVIEW), _review_cases, _ACC, docs=DOCS_UNLESS_SPLIT),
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

KINDS = (TESTFIX_MASTER, EARLY_MASTER, LATE_MASTER, HARNESS_TARGET, HARNESS_SOURCE, *ACCEPTANCE, SOURCE_RULE, NA,
         TESTS_GATE, REACH, CONFIRM, TRANSLATE, ACCEPTANCE_ANY)
