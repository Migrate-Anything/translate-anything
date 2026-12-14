"""Translate support files without inventing tests; make dependent tests wait for and import their translation."""

import json

import pytest
from helpers.analyze import ROLES, SUITES, answer
from helpers.flow import nxt
from helpers.testmaps import submit_map

from tak.core.util import TakError, slug
from tak.phases.table import brief
from tak.run import srclock
from tak.source import analyze
from tak.testing.translated import testunits

COMMON = '#ifndef COMMON_H\n#define COMMON_H\nstatic const char *CASES[] = {"1+2*3", "(1+2)*3"};\n#endif\n'


def support_repo(ws):
    """tiny-c with a helper header the test includes, a data table no test names, and a second real test."""
    srclock.unlock(ws)
    t = ws.source / "tests"
    (t / "common.h").write_text(COMMON)
    (t / "table.inc").write_text('{"1+1", 2.0},\n{"2*3", 6.0},\n')
    (t / "test_more.c").write_text('#include <assert.h>\nvoid test_more(void) { assert(1); }\n'
                                   "int main(void) { test_more(); return 0; }\n")
    src = (t / "test_eval.c").read_text()
    (t / "test_eval.c").write_text(src.replace('#include <stdio.h>\n', '#include <stdio.h>\n#include "common.h"\n'))


def with_support(support, suites=SUITES):
    return {**suites, "support": support}


SUPPORT = [{"path": "tests/common.h", "reason": "the expressions test_eval.c runs"},
           {"path": "tests/table.inc", "reason": "a data table"}]


def test_the_analysis_checks_support_entries(ws):
    support_repo(ws)
    assert answer(ws, ROLES, with_support(SUPPORT)) == 0
    assert "Support files" in analyze.base.md_path(ws).read_text()
    assert analyze.base.support_reason(ws, "tests/common.h") == "the expressions test_eval.c runs"
    assert analyze.base.support_reason(ws, "tests/test_eval.c") is None

    def errors(support, suites=SUITES):
        answer(ws, ROLES, with_support(support, suites))
        return " ".join(ws.receipt("analyze", analyze.base.UID)["errors"])
    assert "not the root" in errors([{"path": "tests/nope.h", "reason": "x"}])
    assert "not the root" in errors([{"path": "./", "reason": "x"}])
    assert 'give the "reason"' in errors([{"path": "tests/common.h"}])
    assert "covers every test file" in errors([{"path": "tests/", "reason": "x"}])
    assert "must be" not in errors([])                     # [] is fine, like no key
    kept = {"suites": [{**SUITES["suites"][0], "strategy": "keep", "runner": ["cc"]}]}
    assert "holds no `test` file of a translate or both suite" in errors(SUPPORT[:1], kept)


def test_a_support_unit_asks_for_no_test_and_refuses_one_made_up(ws):
    support_repo(ws)
    assert answer(ws, ROLES, with_support(SUPPORT)) == 0
    inv = testunits.inventory(ws)["units"]
    ids = [u["id"] for u in inv]
    sup = {u["id"] for u in inv if "support" in u}
    assert sup == {"t.tests_common.h", "t.tests_table.inc"}
    assert set(ids[:2]) == sup                                         # support first
    by = {u["id"]: u for u in inv}
    assert by["t.tests_test_eval.c"]["uses"] == ["t.tests_common.h"]    # it includes common.h
    assert "uses" not in by["t.tests_test_more.c"]                      # names neither
    # a support unit: a translation with no test passes; a test made up gets advice
    (ws.target / "tests").mkdir(parents=True)
    (ws.target / "tests" / "common.rs").write_text('pub const CASES: [&str; 2] = ["1+2*3", "(1+2)*3"];\n')
    testunits.register(ws, "t.tests_common.h", ["tests/common.rs"])
    submit_map(ws, "t.tests_common.h", {})
    r = testunits.verify_translation(ws, "t.tests_common.h")
    assert r["ok"] and r["cases"] == 0 and r["support"]
    (ws.target / "tests" / "common_check.rs").write_text("#[test]\nfn cases_kept() { assert_eq!(2, 2); }\n")
    testunits.register(ws, "t.tests_common.h", ["tests/common_check.rs"])
    r = testunits.verify_translation(ws, "t.tests_common.h")    # the analysis may be wrong about the file: advice
    assert r["ok"] and "but the runner sees 1 in your files" in r["lint"][0]["text"]
    # a test unit with no test passes (the advice never spoke in 49 runs; a test file the map gives no case
    # has no case for the rounds to run, which the measures count)
    (ws.target / "tests" / "eval.rs").write_text("mod common;\n")
    testunits.register(ws, "t.tests_test_eval.c", ["tests/eval.rs"])
    submit_map(ws, "t.tests_test_eval.c", {})
    assert testunits.verify_translation(ws, "t.tests_test_eval.c")["ok"]


def test_the_tests_wait_for_their_support_files_and_import_them(ws):
    from helpers.acceptance import plan_calc
    support_repo(ws)
    assert answer(ws, ROLES, with_support(SUPPORT)) == 0
    ws.state["config"]["acceptance"] = {"kind": "off"}
    plan_calc(ws)
    ws.set_phase("tests")
    nxt(ws)                                # the agent that builds the measure is out; tak wrote the list of units
    us = {u["id"]: u for u in testunits.inventory(ws)["units"]}
    assert us["t.tests_test_eval.c"]["uses"] == ["t.tests_common.h"]      # it waits for the helper it names
    assert "uses" not in us["t.tests_common.h"] and "uses" not in us["t.tests_test_more.c"]
    b = brief(ws, "tests", "t.tests_common.h")
    assert "SUPPORT file" in b and "the expressions test_eval.c runs" in b and "Translate every test case" not in b
    b = brief(ws, "tests", "t.tests_test_eval.c")
    assert "Translate every test case" in b and "`tests/common.h` (unit `t.tests_common.h`): not translated" in b
    (ws.target / "tests").mkdir(parents=True, exist_ok=True)
    (ws.target / "tests" / "common.rs").write_text("pub const N: usize = 2;\n")
    testunits.register(ws, "t.tests_common.h", ["tests/common.rs"])
    assert "`tests/common.h` (unit `t.tests_common.h`): `tests/common.rs`" in brief(ws, "tests", "t.tests_test_eval.c")
    assert "Support files this test uses" not in brief(ws, "tests", "t.tests_test_more.c")


def test_no_support_entry_changes_nothing(ws):
    """A run whose analysis lists no support file: one unit per test file in file order, no waits, a test unit's
    check."""
    support_repo(ws)
    assert answer(ws, ROLES, SUITES) == 0
    inv = testunits.inventory(ws)["units"]
    assert [u["id"] for u in inv] == ["t.tests_common.h", "t.tests_table.inc", "t.tests_test_eval.c",
                                      "t.tests_test_more.c"]
    assert not any("support" in u or "uses" in u for u in inv)
    (ws.target / "tests").mkdir(parents=True)
    (ws.target / "tests" / "common.rs").write_text("pub const N: usize = 2;\n")
    testunits.register(ws, "t.tests_common.h", ["tests/common.rs"])
    submit_map(ws, "t.tests_common.h", {})
    r = testunits.verify_translation(ws, "t.tests_common.h")
    assert r["ok"] and json.dumps(r).count('"support"') == 0


def lister_repo(ws):
    """The test folder of support_repo, plus files with nothing to translate, and common.h used by both tests."""
    support_repo(ws)
    t = ws.source / "tests"
    (t / "README.md").write_text("# The tests\nRun `make test`.\n")
    (t / ".gitignore").write_text("*.o\n")
    (t / "data.expected").write_text("7\n9\n")
    src = (t / "test_more.c").read_text()
    (t / "test_more.c").write_text('#include "common.h"\n' + src)
    srclock.lock(ws)


def test_the_list_says_what_each_test_file_is_and_the_units_follow_it(ws):
    """The agent that builds the measure says what each source test file is, from the old code alone, before tak
    writes the list of the units (the tests phase's first step). A README, a .gitignore, an output file get no
    unit; a helper two tests use goes with the first of them, the other waits for it; a helper no test names is a
    unit of its own."""
    from helpers.acceptance import plan_calc
    from helpers.testlist import submit

    from tak.testing.translated import sourcelist as SL
    lister_repo(ws)
    assert answer(ws, ROLES, with_support(SUPPORT)) == 0
    ws.state["config"]["acceptance"] = {"kind": "off"}
    plan_calc(ws)
    from tak.phases.measure import measure
    assert "source_rule" in [p.key for p in measure.todo(ws, measure.EARLY)]   # a part the old code alone gives
    assert not testunits.inventory_path(ws).exists()
    cands = testunits.candidate_files(ws)
    assert {"tests/README.md", "tests/.gitignore", "tests/data.expected"} <= set(cands)
    b = brief(ws, "tests", SL.RULE)
    assert "`tests/README.md`" in b and '"kind": "skip"' in b and "tests.files_draft" in b
    files = [{"path": "tests/README.md", "kind": "skip", "why": "how to run the tests"},
             {"path": "tests/.gitignore", "kind": "skip", "why": "a git file"},
             {"path": "tests/data.expected", "kind": "skip", "why": "output no test reads"},
             {"path": "tests/common.h", "kind": "support", "why": "the expressions",
              "used_by": ["tests/test_eval.c", "tests/test_more.c"]},
             {"path": "tests/table.inc", "kind": "support", "why": "a data table"},
             {"path": "tests/test_eval.c", "kind": "tests"},
             {"path": "tests/test_more.c", "kind": "tests"}]
    others = [f for f in cands if f not in {e["path"] for e in files}]
    files += [{"path": f, "kind": "tests"} for f in others]
    # a file left out, a used_by that names a helper, a shape the inventory cannot read: protocol
    r = submit(ws, {"files": files[1:]})
    assert not r["ok"] and "[tests.list_files]" in r["errors"][0] and "tests/README.md" in r["errors"][0]
    bad = [{**e, "used_by": ["tests/table.inc"]} if e["path"] == "tests/common.h" else e for e in files]
    assert "[tests.list_files]" in " ".join(map(str, submit(ws, {"files": bad})["errors"]))
    with pytest.raises(TakError, match="a skip file says `why`"):         # a shape the inventory cannot read
        submit(ws, {"files": [{"path": "tests/README.md", "kind": "skip"}]})
    # the analysis calls table.inc a support file: calling it a tests file is advice, never a failure
    lint = submit(ws, {"files": [{"path": e["path"], "kind": "tests"} if e["path"] == "tests/table.inc" else e
                                 for e in files]})
    assert lint["ok"] and [x["check"] for x in lint["lint"]] == ["tests.list_draft"]
    r = submit(ws, {"files": files})
    assert r["ok"], r["errors"]
    ws.set_phase("tests")
    nxt(ws, place=False)                                         # the tests phase: the list of units is written
    assert "source_rule" not in [p.key for p in measure.parts(ws, measure.LATE)]      # no longer a part
    us = inv = {u["id"]: u for u in testunits.inventory(ws)["units"]}
    assert not any("README" in i or "gitignore" in i or "expected" in i for i in us)
    assert testunits.inventory_path(ws).exists() and testunits.inventory(ws)["by"] == "list"
    assert {x["path"] for x in testunits.inventory(ws)["skipped"]} == {"tests/.gitignore", "tests/README.md",
                                                                   "tests/data.expected"}
    ev = inv["t.tests_test_eval.c"]
    assert ev["source_files"] == ["tests/test_eval.c", "tests/common.h"] and ev["helpers"] == ["tests/common.h"]
    assert "t.tests_common.h" not in inv and inv["t.tests_table.inc"]["support"] == "a data table"
    assert us["t.tests_test_more.c"]["uses"] == ["t.tests_test_eval.c"] and "uses" not in us["t.tests_test_eval.c"]
    assert testunits.unit_test_files(ev) == ["tests/test_eval.c"]
    from tak.cli.report import runlog
    assert runlog._checked_by(ws)["files"] == {"tests": 2, "helpers": 2, "skipped": 3}
    b = brief(ws, "tests", "t.tests_test_eval.c")
    assert "also translates the helper files `tests/common.h`" in b
    b = brief(ws, "tests", "t.tests_test_more.c")
    assert "`tests/common.h` (unit `t.tests_test_eval.c`)" in b


def test_with_no_list_the_units_are_the_draft(ws):
    """The agent that builds the measure was sent beside the phases and left no list: a unit per test file (the
    analysis's support files their own units), and a line of the warnings book."""
    from helpers.acceptance import plan_calc

    from tak.phases.measure import measure
    from tak.run import trust
    from tak.testing.translated import sourcelist as SL
    lister_repo(ws)
    assert answer(ws, ROLES, with_support(SUPPORT)) == 0
    ws.state["config"]["acceptance"] = {"kind": "off"}
    plan_calc(ws)
    ws.bump_attempt(measure.EARLY, measure.UID)                   # it came back, the list not among what it built
    ws.set_phase("tests")
    nxt(ws, place=False)
    inv = testunits.inventory(ws)
    assert inv["by"] == "draft" and "skipped" not in inv
    ids = {u["id"] for u in inv["units"]}
    assert ids == {"t." + slug(f) for f in testunits.candidate_files(ws)}, ids     # the README too
    assert {u["id"] for u in inv["units"] if "support" in u} == {"t.tests_common.h", "t.tests_table.inc"}
    assert any(x["unit"] == SL.RULE and x["action"] == "draft" for x in trust.lines(ws))
