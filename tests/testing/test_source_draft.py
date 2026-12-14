"""Draft source cases from the runner when available, otherwise from profile regex hints.
Keep runner-discovered cases available with hints disabled."""

import json
import shutil
import textwrap

import pytest
from conftest import configure, make_ws

from tak.core.util import TakError, read_json, write_json

GO = shutil.which("go")
UV = shutil.which("uv")
NODE = shutil.which("node")
needs_go = pytest.mark.skipif(not GO, reason="no `go` on PATH (source ~/.local/opt/toolchains.env)")
needs_uv = pytest.mark.skipif(not UV, reason="no `uv` on PATH")
needs_node = pytest.mark.skipif(not NODE, reason="no `node` on PATH")


def _init(tmp_path, pair, files: dict, fixture: str | None = None):
    return make_ws(tmp_path, fixture, pair, sets=(), docs=None, src="src", kit_profiles=True, analyzed=False,
                   files={rel: textwrap.dedent(text) for rel, text in files.items()})


def _inventory(ws, files: list[str], support: tuple = ()):
    from tak.core.util import slug
    units = [{"id": f"t.{slug(f)}", "source_files": [f], "bytes": 1, "candidates": [],
              **({"support": "a helper"} if f in support else {})} for f in files]
    write_json(ws.tak / "tests" / "inventory.json", {"at": "", "total_files": len(units), "units": units})
    return {u["source_files"][0]: u for u in units}


def _draft(ws, unit):
    from tak.testing.translated import testmap
    return [(d["source"], d["name"], d["by"]) for d in testmap.source_draft(ws, unit)]


def _step(ws):
    """The tests phase's own step before the agent that builds the measure is sent: the runner's listing, a job."""
    from tak.phases.measure import step_measure
    return step_measure._inventory(ws)


# ---- Python: pytest collects the cases (its own tests, classes, unittest), with the repo's test group installed

PY_A = """\
import unittest
import pytest


def test_plain():
    assert 1


class TestThing:
    def test_method(self):
        assert 1


class Case(unittest.TestCase):
    def test_unit(self):
        self.assertTrue(1)


@pytest.mark.parametrize("x", [1, 2, 3])
def test_param(x):
    assert x


class Helper:                       # no Test prefix: pytest collects nothing here, the regex does
    def test_not_collected(self):
        pass
"""
PY_B = "import yaml\n\n\ndef test_needs_yaml():\n    assert yaml.safe_load('a: 1') == {'a': 1}\n"
PY_C = "import not_a_package_xyz\n\n\ndef test_cannot_load():\n    pass\n"
PY_D = "import sys\n\nif sys.platform == 'no-such-platform':\n    def test_elsewhere():\n        pass\n"
PY_E = "import pytest\n\npytest.importorskip('not_here_abc')\n\n\ndef test_skipped_file():\n    pass\n"
PYPROJECT = '[project]\nname = "fake"\nversion = "0.1"\n\n[dependency-groups]\ntest = ["pyyaml"]\n'


@pytest.fixture
def pws(tmp_path, monkeypatch):
    monkeypatch.setenv("UV_OFFLINE", "1")              # pytest and pyyaml come from uv's cache: no network
    return _init(tmp_path, "python-rust",
                 {"pyproject.toml": PYPROJECT, "fake/__init__.py": "def add(a, b):\n    return a + b\n",
                  "tests/test_a.py": PY_A, "tests/test_b.py": PY_B, "tests/test_c.py": PY_C,
                  "tests/test_d.py": PY_D, "tests/test_e.py": PY_E})


@needs_uv
def test_python_cases_come_from_pytest_and_a_file_it_cannot_load_goes_to_the_regex(pws):
    from tak.testing.translated import sourcelist as SL
    u = _inventory(pws, ["tests/test_a.py", "tests/test_b.py", "tests/test_c.py", "tests/test_d.py",
                         "tests/test_e.py"])
    # before the runner listed them: the regex, which takes the helper's method for a case
    assert ("tests/test_a.py:25", "test_not_collected", "syntax") in _draft(pws, u["tests/test_a.py"])
    act = _step(pws)
    assert act["action"] == "job" and "tests source-list" in act["cmd"]
    r = SL.run_list(pws)
    assert r["ok"] and r["listed"] == 2
    assert sorted(r["not_listed"]) == ["tests/test_c.py", "tests/test_d.py", "tests/test_e.py"]
    assert "not_a_package_xyz" in r["not_listed"]["tests/test_c.py"]
    # tests defined only on another platform, a file skipped as a whole: still cases of the source, not "none"
    assert "lists no test case" in r["not_listed"]["tests/test_d.py"]
    assert "skipped the whole file" in r["not_listed"]["tests/test_e.py"]
    assert _draft(pws, u["tests/test_d.py"]) == [("tests/test_d.py:4", "test_elsewhere", "syntax")]
    assert _draft(pws, u["tests/test_a.py"]) == [
        ("tests/test_a.py:5", "test_plain", "runner"), ("tests/test_a.py:10", "test_method", "runner"),
        ("tests/test_a.py:15", "test_unit", "runner"), ("tests/test_a.py:20", "test_param", "runner")]
    # the repo's group `test` (pyyaml) was installed by the setup, so the file that imports it loads
    assert _draft(pws, u["tests/test_b.py"]) == [("tests/test_b.py:4", "test_needs_yaml", "runner")]
    by = SL.draft_by(pws, u["tests/test_c.py"])["tests/test_c.py"]
    assert by["by"] == "syntax" and "not_a_package_xyz" in by["runner_did_not_list"]
    # a file no runner lists sends no agent: its translator reads it, the regex is a hint
    assert _step(pws) is None
    # a second listing runs nothing again (same commands, same files)
    log = read_json(SL.list_path(pws))["run"]["log"]
    SL.run_list(pws)
    assert read_json(SL.list_path(pws))["run"]["log"] == log


@needs_uv
def test_python_all_listed_sends_no_agent(pws):
    _inventory(pws, ["tests/test_a.py", "tests/test_b.py"])
    from tak.testing.translated import sourcelist as SL
    SL.run_list(pws)
    assert _step(pws) is None


# ---- Go: go test lists the test functions; a commented-out one is no case

GO_MOD = "module example.com/fake\n\ngo 1.21\n"
GO_T = """\
package calc

import "testing"

func TestSum(t *testing.T) {}

/*
func TestOld(t *testing.T) {}
*/

func TestMain(m *testing.M) { m.Run() }

func helper(t *testing.T) {}
"""
GO_BAD = "package broken\n\nimport \"testing\"\n\nfunc TestX(t *testing.T) { undefined() }\n"


@needs_go
def test_go_lists_what_go_test_sees(tmp_path):
    ws = _init(tmp_path, "go-rust", {"go.mod": GO_MOD, "calc/calc.go": "package calc\n",
                                     "calc/calc_test.go": GO_T, "broken/b_test.go": GO_BAD})
    u = _inventory(ws, ["calc/calc_test.go", "broken/b_test.go"])
    # before the runner lists it, the parser does: the test in the comment is no case to it either
    assert _draft(ws, u["calc/calc_test.go"]) == [("calc/calc_test.go:5", "TestSum", "syntax")]
    from tak.testing.translated import sourcelist as SL
    r = SL.run_list(ws)
    assert r["listed"] == 1 and "broken/b_test.go" in r["not_listed"]
    assert _draft(ws, u["calc/calc_test.go"]) == [("calc/calc_test.go:5", "TestSum", "runner")]
    assert _draft(ws, u["broken/b_test.go"]) == [("broken/b_test.go:5", "TestX", "syntax")]


# ---- JS: node:test files are listed without running them; another runner's file is never given to it

JS_NODE = """\
const { test, describe, it } = require('node:test');
const assert = require('node:assert');

test('adds', () => { assert.equal(1 + 1, 2); });

describe('group', () => {
  it('nested', () => {});
});

for (const x of [1, 2, 3]) {
  test(`loop ${x}`, () => {});
}
"""
JS_TAP = """\
require('fs').writeFileSync(require('path').join(__dirname, 'RAN'), 'yes');
const t = require('tap');
t.test('tap case', (t) => t.end());
"""


@needs_node
def test_js_node_test_is_listed_and_a_tap_file_is_not_run(tmp_path):
    ws = _init(tmp_path, "js-rust", {"package.json": '{"name": "fake", "version": "0.1.0"}\n',
                                     "index.js": "module.exports = 1;\n",
                                     "test/a.test.js": JS_NODE, "test/t.test.js": JS_TAP})
    u = _inventory(ws, ["test/a.test.js", "test/t.test.js"])
    from tak.testing.translated import sourcelist as SL
    r = SL.run_list(ws)
    assert r["listed"] == 1 and r["not_given"] == 1, r
    # the loop's tests hold no line of their own: the call site stands for them (the regex's line)
    assert _draft(ws, u["test/a.test.js"]) == [("test/a.test.js:4", "adds", "runner"),
                                               ("test/a.test.js:7", "nested", "runner"),
                                               ("test/a.test.js:11", "loop ${x}", "syntax")]
    assert SL.draft_by(ws, u["test/t.test.js"])["test/t.test.js"]["by"] == "syntax"
    env = read_json(ws.tak / "deps" / "env.json")
    assert not list((tmp_path / "out").rglob("RAN")) and not (ws.source / "test" / "RAN").exists(), env


# ---- C has no runner: the regex is the draft, a hint; no agent writes a rule of the repo

UNITY = """\
#include "unity.h"

static void adds_numbers(void) { TEST_ASSERT(1); }
static void parses_input(void) { TEST_ASSERT(1); }
static int helper(int x) { return x; }

int main(void)
{
    UNITY_BEGIN();
    RUN_TEST(adds_numbers);
    RUN_TEST(parses_input);
    return UNITY_END();
}
"""
PROG = "#include <stdio.h>\n\nint main(int argc, char **argv)\n{\n    return 0;\n}\n"


@pytest.fixture
def cws(tmp_path):
    ws = _init(tmp_path, "c-rust", {"tests/unity_t.c": UNITY, "tests/prog.c": PROG,
                                    "tests/helpers.c": "int h(void) { return 1; }\n"},
               fixture="tiny-c")
    _inventory(ws, ["tests/helpers.c", "tests/test_eval.c", "tests/unity_t.c", "tests/prog.c"],
               support=("tests/helpers.c",))
    return ws


def _listed(ws, rel: str, cases: list[tuple[int, str]]):
    """The source's runner listed `rel` (as `tak tests source-list` writes it): a C runner the kit does not have."""
    from tak.testing.translated import sourcelist as SL
    data = read_json(SL.list_path(ws), default={"files": {}})
    data["files"][rel] = {"key": "", "ok": True, "cases": [{"line": n, "name": c} for n, c in cases]}
    write_json(SL.list_path(ws), data)


def _units(ws):
    from tak.testing.translated import testunits
    return {u["source_files"][0]: u for u in testunits.inventory(ws)["units"]}


def test_a_repo_with_no_runner_sends_no_agent_before_the_translators(cws):
    units = _units(cws)
    assert _draft(cws, units["tests/unity_t.c"]) == []            # the C regex finds nothing (as on cJSON)
    assert _draft(cws, units["tests/test_eval.c"])[0] == ("tests/test_eval.c:8", "test_precedence", "syntax")
    assert _step(cws) is None                                     # no listing job, no rule to write
    # a map that leaves out a case of the regex's draft: advice (tests.map_draft), never an error
    from tak.testing.translated import testmap
    m = {"cases": [{"source": "tests/test_eval.c:8", "name": "test_precedence", "target": ["x"]}]}
    sp = testmap.source_problems(cws, units["tests/test_eval.c"], m)
    assert sp["missed"] and {d["by"] for d in sp["missed"]} == {"syntax"} and not sp["refs"]


def test_the_lister_answers_the_files_only(cws):
    from tak.phases.measure.brief_tests import _test_list
    from tak.testing.translated import sourcelist as SL
    b = _test_list(cws)
    assert "tak tests rule" in b and "tak verify tests source_rule" in b and '"rules"' not in b
    assert SL.verify_rule(cws)["ok"] is True                      # the inventory is built: its list is closed
    p = cws.root / "rule.json"
    for bad in ({"rules": [{"files": ["tests/*.c"], "case": r"RUN_TEST\((\w+)\)", "why": "Unity: main runs each"}]},
                {}):
        p.write_text(json.dumps(bad))
        with pytest.raises(TakError, match="JSON object"):
            SL.submit_rule(cws, str(p))
    assert not SL.rule_path(cws).exists()


def test_with_hints_off_the_runners_cases_stay(cws):
    """The runner's listing is a count of the old code's own tests, not a hint: with hints off a map that leaves one
    of its cases out still does not hold (tests.map_runner); the regex's cases are not offered."""
    from tak.run import hints
    from tak.testing.translated import testmap
    _listed(cws, "tests/unity_t.c", [(10, "adds_numbers"), (11, "parses_input")])
    configure(cws, hints="off")
    assert hints.off(cws)
    units = _units(cws)
    assert _draft(cws, units["tests/unity_t.c"]) == [("tests/unity_t.c:10", "adds_numbers", "runner"),
                                                     ("tests/unity_t.c:11", "parses_input", "runner")]
    assert _draft(cws, units["tests/test_eval.c"]) == []
    m = {"cases": [{"source": "tests/unity_t.c:10", "name": "adds_numbers", "target": ["x"]}]}
    sp = testmap.source_problems(cws, units["tests/unity_t.c"], m)
    assert [(d["name"], d["by"]) for d in sp["missed"]] == [("parses_input", "runner")]


def test_a_run_whose_units_are_translated_does_not_change(cws):
    from tak.testing.translated import testunits
    for u in testunits.inventory(cws)["units"]:
        cws.write_receipt("tests", u["id"], True, {"errors": [], "listed": "runner", "cases": 1, "none": 0})
    assert _step(cws) is None
    from tak.cli.report import runlog
    assert "draft" not in runlog._checked_by(cws)                 # the report's line is as before


def test_the_report_says_where_the_drafts_came_from(cws):
    from tak.cli.report import runlog, runreport
    from tak.testing.translated import testunits
    _listed(cws, "tests/unity_t.c", [(10, "adds_numbers"), (11, "parses_input")])
    for u in testunits.inventory(cws)["units"]:
        cws.write_receipt("tests", u["id"], True, {"errors": [], "listed": "runner", "cases": 1, "none": 0})
    b = runlog._checked_by(cws)
    assert b["draft"] == {"runner": 1, "syntax": 2}
    cws.state["testfix"] = {"history": [{"round": 1, "tests_total": 3, "tests_passed": 3, "pass_rate": 1.0,
                                         "diff_total": 0, "diff_matched": 0, "diff_flaky": 0, "failures": 0}]}
    cws.save()
    md = "\n".join(runreport.markdown(runlog.build(cws)))
    assert "source cases drafted by the source's runner in 1 files, by the parser in 2" in md
