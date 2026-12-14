"""Validate source-to-target test maps using citations and runner-discovered names rather than marker counts."""

import json
import re
import shutil

import pytest
import tomllib
from conftest import FIX, ROOT, make_ws
from helpers.core import lang_of_folder
from helpers.flow import put

from tak.core.util import read_json, write_json

NEXTEST = shutil.which("cargo-nextest")
GO = shutil.which("go")
needs_nextest = pytest.mark.skipif(not NEXTEST, reason="no cargo-nextest on PATH (source ~/.local/opt/toolchains.env)")
needs_go = pytest.mark.skipif(not GO, reason="no `go` on PATH (source ~/.local/opt/toolchains.env)")

EVAL = "t.tests_test_eval.c"
DATA = "t.tests_data.h"
CARGO = '[package]\nname = "calc"\nversion = "0.1.0"\nedition = "2021"\n\n[workspace]\n'
LIB = "pub fn add(a: f64, b: f64) -> f64 { a + b }\n"
# every test here is real, and none is written `#[test]`: the attribute by its path, and a macro that writes it so
EVAL_RS = """#[::core::prelude::v1::test]
fn precedence() { assert_eq!(calc::add(1.0, 6.0), 7.0); }
macro_rules! case { ($n:ident) => { #[::core::prelude::v1::test] fn $n() {} }; }
case!(parens);
case!(negation);
case!(div_zero);
case!(syntax_error);
// fn in_comment() {}
"""
FULL = {"test_precedence": ["precedence"], "test_parens": ["parens"], "test_negation": ["negation"],
        "test_div_zero": ["div_zero"], "test_syntax_error": ["syntax_error"]}
LINES = {"test_precedence": 8, "test_parens": 9, "test_negation": 10, "test_div_zero": 11, "test_syntax_error": 12}


def _init(tmp_path, fixture, pair, extra=None):
    return make_ws(tmp_path, fixture, pair, sets=(), docs=None, files=extra, kit_profiles=True, analyzed=False)


def _inventory(ws, units):
    write_json(ws.tak / "tests" / "inventory.json",
               {"at": "", "total_files": len(units),
                "units": [{"bytes": 1, "candidates": [], **u} for u in units]})


@pytest.fixture
def rws(tmp_path):
    """tiny-c to the kit's real Rust target: one test file (5 cases) and one data file the analysis calls support."""
    ws = _init(tmp_path, "tiny-c", "c-rust", {"tests/data.h": "static int rows[] = {1, 2, 3};\n"})
    _inventory(ws, [{"id": DATA, "source_files": ["tests/data.h"], "support": "a table of rows the tests read"},
                    {"id": EVAL, "source_files": ["tests/test_eval.c"]}])
    put(ws, {"Cargo.toml": CARGO, "src/lib.rs": LIB, "tests/eval.rs": EVAL_RS})
    return ws


def submit(ws, tid, cases, support=None, tmp=None):
    from tak.testing.translated import testmap
    p = ws.root / f"map-{tid}.json"
    p.write_text(json.dumps({"cases": cases, "support": support}))
    return testmap.submit(ws, tid, str(p))


def eval_cases(targets=None, **over):
    targets = targets or FULL
    out = []
    for name, line in LINES.items():
        c = {"source": f"tests/test_eval.c:{line}", "name": name, "target": targets.get(name, [])}
        out.append(c | over.get(name, {}))
    return out


def verify(ws, tid):
    from tak.testing.translated import testunits
    return testunits.verify_translation(ws, tid)


def names(rec) -> set[str]:
    return {c["check"] for c in rec.get("checks", [])}


# ---- the draft of source cases: every language's parser (@test.name)

DRAFTS = {"c": ("tiny-c/tests/test_eval.c", ["test_precedence", "test_parens", "test_negation", "test_div_zero",
                                              "test_syntax_error"]),
          "cpp": ("tiny-cpp/tests/calc_test.cpp", ["Calc, SumsAList", "Calc, OneNumber", "Calc, BadNumberThrows"]),
          "go": ("tiny-go/calc/calc_test.go", ["TestSum", "TestBadNumber"]),
          "java": ("tiny-java/src/test/java/com/example/calc/CalcTest.java", ["addsTwoNumbers", "parsesAList"]),
          "js": ("tiny-js/test/calc.test.ts", ["sums a list", "takes one number", "throws on %s"]),
          "python": ("tiny-py/tests/test_util.py", ["test_merge", "test_merge_none"]),
          "csharp": ("tiny-cs/Calc.Tests/CalcTests.cs", ["AddsTwoNumbers", "ParsesAList", "WritesJson"]),
          "kotlin": ("tiny-kotlin/src/test/kotlin/com/example/calc/CalcTest.kt", ["sumsAList", "badNumberThrows"]),
          "scala": ("tiny-scala/src/test/scala/tiny/calc/CalcSuite.scala", ["sums a list", "a bad number is an error"]),
          "php": ("tiny-php/tests/CalcTest.php", ["testSumsAList", "testBadNumberThrows"]),
          "ruby": ("tiny-ruby/test/tiny_calc_test.rb", ["test_sums_a_list", "test_bad_number_raises"]),
          "dart": ("tiny-dart/test/calc_test.dart", ["sums a list", "a bad number throws"]),
          "zig": ("tiny-zig/tests/calc_test.zig", ["sums a list", "a bad number is an error"]),
          "ts": ("tiny-ts/test/calc.test.ts", ["sums a list", "throws on a bad number"]),
          "rust": ("tiny-rust/tests/calc.rs", ["sums_a_list", "bad_number_is_an_error"])}
# ordinary code of each language that is no test case
PLAIN = {"c": "static double run(const char *s) { return 0; }\nint main(void) { test_x(); return 0; }\n",
         "cpp": "int sum(const char *s);\nvoid helper() {}\n",
         "go": "func TestMain(m *testing.M) {}\nfunc ExampleSum() {}\nfunc BenchmarkSum(b *testing.B) {}\n"
               "func helper(t *testing.T) {}\n",
         "java": "void helper() {}\nprivate int count() { return 1; }\n",
         "js": "const ok = /a/.exec('x')\nfunction it2() {}\n",
         "python": "def helper():\n    pass\nclass Thing:\n    def run(self): pass\n",
         "csharp": "public void Helper() {}\n[Obsolete] public void Old() {}\n",
         "kotlin": "fun helper() {}\n@Suppress(\"x\") fun other() {}\n",
         "scala": "def helper(): Unit = ()\nval tested = latest(\"x\")\n",
         "php": "private function helper() {}\npublic function setUp(): void {}\n",
         "ruby": "def helper\nend\ndef tested?\nend\n",
         "dart": "void helper() {}\nfinal tested = contest('x');\n",
         "zig": "fn helper() void {}\nconst tested = 1;\n",
         "ts": "const ok = /a/.exec('x')\nfunction it2() {}\n",
         "rust": "fn helper() {}\n#[inline]\nfn other() {}\n#[cfg(test)]\nmod tests {}\n"}


def test_every_language_has_a_test_case_draft():
    langs = sorted(p.parent.name for p in (ROOT / "profiles" / "langs").glob("*/lang.toml")
                   if not p.parent.name.startswith("_"))
    from tak.core import syntax
    for lang in langs:
        lg = lang_of_folder(lang, ROOT / "profiles" / "langs" / lang)
        if lang not in DRAFTS:
            assert lang == "asm" and "@test.name" not in lg.text    # no common way to write one: cited by hand
            continue
        f, want = DRAFTS[lang]
        assert [n for _, n in syntax.read(lg, (FIX / f).read_text(), f).tests] == want, lang
        ext = tomllib.loads((ROOT / "profiles" / "langs" / lang / "lang.toml").read_text())["source"]["exts"][0]
        assert [n for _, n in syntax.read(lg, PLAIN[lang], "x" + ext).tests] == [], lang


# ---- Rust, with the real cargo-nextest

@needs_nextest
def test_with_no_list_a_map_is_read_by_name_as_advice(rws, monkeypatch):
    """A recipe that lists no tests: each target name of the map is looked for in the unit's files, comments left
    out. That is advice (a name in the text is no proof of a test); the runner's list is the check."""
    from tak.testing.translated import testmap, testunits
    testunits.register(rws, EVAL, ["tests/eval.rs"])
    no_map = verify(rws, EVAL)
    assert not no_map["ok"] and "tak tests list" in no_map["errors"][0]
    shown = testmap.show(rws, EVAL)
    assert [d["name"] for d in shown["draft"]] == list(LINES)
    assert {t["name"] for t in shown["runner"]["tests"]} == {"precedence", "parens", "negation", "div_zero",
                                                             "syntax_error"}
    submit(rws, EVAL, eval_cases({**FULL, "test_syntax_error": ["syntax_error", "in_comment"]}))
    with monkeypatch.context() as m:                  # no list: each name looked for in the files
        m.setattr(testmap, "runner_checked", lambda ws: False)
        by_name = verify(rws, EVAL)
    said = [x["text"] for x in by_name["lint"] if x["check"] == "tests.map_name"]
    assert by_name["ok"] and by_name["listed"] == "names" and len(said) == 1
    assert "in_comment" in said[0] and "parens" not in said[0]          # a macro's test is found, a comment is not
    submit(rws, EVAL, eval_cases())
    r = verify(rws, EVAL)
    assert r["ok"], r["errors"]
    assert "by" not in r and r["listed"] == "runner" and r["cases"] == 5 and r["source_cases"] == 5


@needs_nextest
def test_a_name_in_a_comment_or_a_test_no_case_maps_is_refused(rws):
    from tak.testing.translated import testunits
    testunits.register(rws, EVAL, ["tests/eval.rs"])
    submit(rws, EVAL, eval_cases({**FULL, "test_syntax_error": ["syntax_error", "in_comment"]}))
    r = verify(rws, EVAL)
    assert not r["ok"] and names(r) == {"tests.map_unknown_target"} and "in_comment" in r["errors"][0]
    put(rws, {"tests/eval.rs": EVAL_RS + "#[test] fn bonus() {}\n"})
    submit(rws, EVAL, eval_cases())
    r = verify(rws, EVAL)
    assert not r["ok"] and names(r) == {"tests.map_extra"} and "bonus" in r["errors"][0]


@needs_nextest
def test_the_source_side_holds_by_citation_and_answers_the_draft(rws):
    from tak.testing.translated import testmap, tests, testunits
    testunits.register(rws, EVAL, ["tests/eval.rs"])
    wrong_line = eval_cases(test_precedence={"source": "tests/test_eval.c:9"})
    submit(rws, EVAL, wrong_line)                     # a line that is there but does not hold the name: advice
    r = verify(rws, EVAL)
    assert r["ok"] and any(x["check"] == "cite.name" and "`test_precedence` is not on line 9" in x["text"]
                           for x in r["lint"])
    submit(rws, EVAL, eval_cases(test_precedence={"source": "tests/test_eval.c:99"}))
    r = verify(rws, EVAL)                             # a line that is not there: an error
    assert not r["ok"] and names(r) == {"tests.map_source"} and "has" in r["errors"][0]
    submit(rws, EVAL, eval_cases()[:4])               # the draft's test_syntax_error is not in the map
    put(rws, {"tests/eval.rs": EVAL_RS.replace("case!(syntax_error);\n", "")})
    r = verify(rws, EVAL)                             # the draft is a hint: never an error, kept in the receipt
    assert r["ok"], r["errors"]
    assert [d["check"] for d in r["lint"]] == ["tests.map_draft"]
    assert "test_syntax_error" in r["lint"][0]["text"]
    # a case the draft missed (cited), and a match of the draft that is no test case (for the judge)
    put(rws, {"tests/eval.rs": EVAL_RS + "#[test] fn runs_all() {}\n"})
    cases = eval_cases(test_parens={"target": [], "none": "not_a_test", "why": "a helper the other tests call"})
    cases[0]["target"] = ["precedence", "parens"]     # several cases may be one test, one case several tests
    cases.append({"source": "tests/test_eval.c:14", "name": "main", "target": ["runs_all"]})
    submit(rws, EVAL, cases)
    r = verify(rws, EVAL)
    assert r["ok"], r["errors"]
    assert r["none"] == 1 and r["source_cases"] == 6
    na = read_json(tests.na_path(rws))
    key = "tests/test_eval.c::test_parens"
    assert na[key]["kind"] == "not_a_test" and na[key]["unit"] == EVAL and na[key]["verdict"] is None
    # the judge disagrees: a test lost, counted as not passed until the map gives it its tests
    tests.na_verdict(rws, key, "disagree", "line 9 is a test case of its own")
    assert key in testmap.refused(rws, EVAL)
    counted = tests.count_ignored(rws, {"total": 5, "passed": 5, "tests": [], "ignored_names": []})
    assert counted["not_written"] == [key] and counted["total"] == 6
    submit(rws, EVAL, eval_cases())
    assert key not in testmap.refused(rws, EVAL)


@needs_nextest
def test_a_support_unit_has_no_test_the_runner_sees(rws):
    from tak.testing.translated import testunits
    put(rws, {"tests/data.rs": "pub const ROWS: [i32; 3] = [1, 2, 3];\n#[test] fn table_has_rows() {}\n"})
    testunits.register(rws, DATA, ["tests/data.rs"])
    submit(rws, DATA, [], support="a table of rows the tests read")
    r = verify(rws, DATA)                             # the analysis may be wrong about the file: advice
    assert r["ok"] and [x["check"] for x in r["lint"]] == ["tests.support_has_tests"]
    assert "table_has_rows" in r["lint"][0]["text"]
    put(rws, {"tests/data.rs": "pub const ROWS: [i32; 3] = [1, 2, 3];\n"})
    assert "lint" not in verify(rws, DATA)


@needs_nextest
def test_a_unit_whose_files_do_not_build_waits_for_the_gate(rws):
    from tak.testing.translated import testmap, testunits
    put(rws, {"tests/data.rs": "pub const ROWS: [i32; 3] = [1, 2, 3]\n"})          # another unit's broken file
    testunits.register(rws, EVAL, ["tests/eval.rs"])
    testunits.register(rws, DATA, ["tests/data.rs"])
    submit(rws, EVAL, eval_cases())
    submit(rws, DATA, [], support="a table of rows the tests read")
    mine = verify(rws, EVAL)                          # its own binary builds: checked now
    assert mine["ok"] and mine["listed"] == "runner"
    theirs = verify(rws, DATA)                        # does not build: not failed, checked after the gate
    assert theirs["ok"] and theirs["listed"] == testmap.WAIT and "tests/data.rs:1:36" in theirs["list_error"]
    c = testmap.verify_confirm(rws)                   # (the gate would not pass; the runner cannot list)
    assert not c["ok"] and not c["bad"] and "could not list" in c["errors"][0]

    from tak.phases.common.send import _pending
    from tak.phases.measure import measure
    from tak.phases.measure.brief_tests import _confirm_note
    rws.write_receipt("tests", "gate", True, {"errors": []})
    put(rws, {"tests/data.rs": "pub const ROWS: [i32; 3] = [1, 2, 3];\n",
              "tests/eval.rs": EVAL_RS + "#[test] fn made_up() {}\n"})        # a test the source does not have
    # the tests build now: when the agent that builds the measure hands in, tak's own measure lists every test with
    # the runner and checks every map again; what does not hold is said to that agent
    fs, off = measure.measured(rws)
    assert not off and [(f.id, f.kind, f.unit) for f in fs] == [(f"map {EVAL}", "tests.map_unconfirmed", EVAL)]
    c = rws.receipt("tests", testmap.CONFIRM)
    assert not c["ok"] and list(c["bad"]) == [EVAL] and c["checked"] == 2
    assert not rws.is_done("tests", EVAL) and rws.is_done("tests", DATA)
    assert _pending(rws, "tests", [EVAL, DATA]) == [EVAL] and "made_up" in _confirm_note(rws, EVAL)
    put(rws, {"tests/eval.rs": EVAL_RS})
    assert testmap.verify_confirm(rws)["ok"] and rws.is_done("tests", EVAL)
    assert measure.measured(rws) == ([], {})


def test_a_map_of_the_wrong_shape_is_not_written(rws):
    """The shape a reader needs: a target or a none, a none says why (the judge reads it). A none of a kind of the
    translator's own, or a short reason, is written (advice, tests.map_form)."""
    from tak.core.util import TakError
    from tak.testing.translated import testmap
    for bad, word in [([{"source": "tests/test_eval.c:8", "name": "test_precedence"}], "give `target`"),
                      ([{"source": "tests/test_eval.c:8", "name": "x", "target": [], "none": "",
                         "why": "a long enough reason"}], "`none` says in a word"),
                      ([{"source": "tests/test_eval.c:8", "name": "x", "target": [], "none": "na"}],
                       "`why` says why")]:
        with pytest.raises(TakError, match=re.escape(word)):
            submit(rws, EVAL, bad)
    assert testmap.load(rws, EVAL) is None
    with pytest.raises(TakError, match="unknown test unit"):
        submit(rws, "t.nope", [])
    submit(rws, EVAL, [{"source": "tests/test_eval.c:8", "name": "x", "target": [], "none": "gone", "why": "no"}])
    assert testmap.load(rws, EVAL)["cases"][0]["none"] == "gone"


def _runner_lists(ws, rel, names_lines):
    """The source's runner listed these cases of `rel` (.tak/tests/source_list.json)."""
    from tak.testing.translated import sourcelist as SL
    write_json(SL.list_path(ws), {"files": {rel: {"ok": True, "key": "", "cases": [
        {"line": line, "name": n} for n, line in names_lines.items()]}}})


def test_a_case_the_source_runner_lists_is_in_the_map_and_the_form_is_advice(rws):
    """the source's runner counts the old code's tests, so a case it lists and the map leaves out fails
    (tests.map_runner); a case only the profile's regex or a rule finds is advice (tests.map_draft)."""
    from tak.testing.translated import testunits
    testunits.register(rws, EVAL, ["tests/eval.rs"])
    _runner_lists(rws, "tests/test_eval.c", LINES)
    submit(rws, EVAL, eval_cases()[:4])
    r = verify(rws, EVAL)
    assert not r["ok"] and names(r) == {"tests.map_runner"} and "test_syntax_error" in r["errors"][0]
    from tak.core import checks, checks_table
    assert checks_table.CHECKS["tests.map_runner"].layer == "outcome" and checks_table.CHECKS["tests.map_form"].layer == "lint"
    from tak.testing.translated import testmap
    with checks.capture() as found:     # a none of the translator's own word, a short reason: advice on wording
        testmap.form_advice(rws, EVAL, {"cases": eval_cases(test_parens={"target": [], "none": "gone",
                                                                          "why": "short"})})
    assert [x["check"] for x in found] == ["tests.map_form", "tests.map_form"]


@needs_nextest
def test_a_map_that_says_support_sends_the_draft_to_the_judge(rws):
    """the map's `support` (the translator: the file holds no test of its own) is read: no tests.map_empty,
    no tests.map_draft; each case of the draft is a not_a_test the test-judge rules on."""
    from tak.testing.translated import tests, testunits
    testunits.register(rws, EVAL, ["tests/eval.rs"])
    submit(rws, EVAL, [], support="helpers the other tests call")
    r = verify(rws, EVAL)
    assert r["ok"], r["errors"]
    assert r["support_said"] == "helpers the other tests call" and r["support"]
    assert {x["check"] for x in r["lint"]} == {"tests.support_has_tests"}      # eval.rs holds tests: advice
    na = read_json(tests.na_path(rws))
    assert {k for k, e in na.items() if e["kind"] == "not_a_test"} == {f"tests/test_eval.c::{n}" for n in LINES}


# ---- Go, with the real go tool

GO_MOD = "module example.com/probe\n\ngo 1.22\n"
UTIL = "package util\n\nfunc Merge(a, b map[string]int) map[string]int { return a }\n"
UTIL_TEST = """package util

import (
	"os"
	"testing"
)

func TestMain(m *testing.M) { os.Exit(m.Run()) }
func TestMerge(t *testing.T) { t.Run("one", func(t *testing.T) {}) }
func TestMergeNone(t *testing.T) {}
// func TestGhost(t *testing.T) {}
"""


@needs_go
def test_go_lists_its_tests_not_test_main_nor_a_comment(tmp_path):
    from tak.testing.translated import testmap, testunits
    ws = _init(tmp_path, "tiny-py", "python-go")
    tid = "t.tests_test_util.py"
    _inventory(ws, [{"id": tid, "source_files": ["tests/test_util.py"]}])
    put(ws, {"go.mod": GO_MOD, "util/util.go": UTIL, "util/util_test.go": UTIL_TEST})
    testunits.register(ws, tid, ["util/util_test.go"])
    seen = testmap.show(ws, tid)["runner"]["tests"]
    assert [t["name"] for t in seen] == ["TestMerge", "TestMergeNone"]
    assert {t["file"] for t in seen} == {"util/util_test.go"}
    cases = [{"source": "tests/test_util.py:6", "name": "test_merge", "target": ["TestMerge"]},
             {"source": "tests/test_util.py:10", "name": "test_merge_none", "target": ["TestMergeNone", "TestGhost"]}]
    submit(ws, tid, cases)
    r = verify(ws, tid)
    assert not r["ok"] and names(r) == {"tests.map_unknown_target"} and "TestGhost" in r["errors"][0]
    cases[1]["target"] = ["TestMergeNone"]
    submit(ws, tid, cases)
    r = verify(ws, tid)
    assert r["ok"] and r["cases"] == 2, r["errors"]


# ---- TypeScript (node:test), with the real node and tsc: the kit's lister runs no test body

NODE, TSC, JAVA = shutil.which("node"), shutil.which("tsc"), shutil.which("javac")
needs_ts = pytest.mark.skipif(not (NODE and TSC), reason="no `node`/`tsc` on PATH (source ~/.local/opt/toolchains.env)")
needs_java = pytest.mark.skipif(not JAVA, reason="no JDK on PATH (source ~/.local/opt/toolchains.env)")

TS_ID, TS_OTHER = "t.test_calc.test.ts", "t.test_helpers.ts"
TS_FILES = {
    "package.json": '{"name": "calc", "version": "0.1.0", "private": true}\n',
    "tsconfig.json": '{"compilerOptions": {"strict": true, "target": "ES2022", "module": "commonjs", "rootDir": ".", '
                     '"outDir": "dist", "types": []}, "include": ["src"]}\n',
    "tsconfig.test.json": '{"extends": "./tsconfig.json", "compilerOptions": {"noEmit": true}, '
                          '"include": ["src", "test/**/*.ts"]}\n',
    "src/index.ts": 'export function sum(s: string): number { return s.split(",").map(Number).reduce((a, b) => a + b, '
                    '0); }\n',
    # a name in a comment or a string is no test; a skipped test is one; no body runs when listed (it writes RAN)
    "test/calc.test.ts": """import { test, describe } from "node:test";
import * as fs from "node:fs";
import { sum } from "../src/index";

// test("ghost in a comment", () => {});
const label = 'test("ghost in a string")';

describe("sum", () => {
  test("sums a list", () => { fs.writeFileSync("RAN", label); });
  test("takes one number", () => { if (sum("42") !== 42) throw new Error("no"); });
  test.skip("throws on bad input", () => {});
});
""",
}
TS_MAP = {"sums a list": ("test/calc.test.ts:6", ["sum > sums a list"]),
          "takes one number": ("test/calc.test.ts:10", ["sum > takes one number"]),
          "throws on %s": ("test/calc.test.ts:14", ["sum > throws on bad input"])}


def ts_cases(add=None, **over):
    out = [{"source": s, "name": n, "target": over.get(n.split()[0], t)} for n, (s, t) in TS_MAP.items()]
    if add:
        out[0]["target"] = [*out[0]["target"], add]
    return out


@pytest.fixture
def tws(tmp_path):
    """tiny-js to the kit's real TS target: a test file (3 cases) and a helper unit."""
    ws = _init(tmp_path, "tiny-js", "js-ts", {"test/helpers.js": "module.exports = {}\n"})
    _inventory(ws, [{"id": TS_ID, "source_files": ["test/calc.test.ts"]},
                    {"id": TS_OTHER, "source_files": ["test/helpers.js"], "support": "helpers the tests import"}])
    put(ws, TS_FILES)
    return ws


@needs_ts
def test_ts_lists_the_tests_node_sees_without_running_them(tws):
    from tak.testing.translated import testmap, testunits
    testunits.register(tws, TS_ID, ["test/calc.test.ts"])
    seen = testmap.show(tws, TS_ID)["runner"]
    assert [(t["name"], t["file"], t.get("ignored", False)) for t in seen["tests"]] == [
        ("sum > sums a list", "test/calc.test.ts", False), ("sum > takes one number", "test/calc.test.ts", False),
        ("sum > throws on bad input", "test/calc.test.ts", True)], seen
    assert not (tws.target / "RAN").exists()                          # listed, not run
    submit(tws, TS_ID, ts_cases(add="ghost in a comment"))
    r = verify(tws, TS_ID)
    assert not r["ok"] and names(r) == {"tests.map_unknown_target"} and "ghost in a comment" in r["errors"][0]
    submit(tws, TS_ID, ts_cases(takes=["sum > sums a list"]))          # one listed test no case has
    r = verify(tws, TS_ID)
    assert not r["ok"] and names(r) == {"tests.map_extra"} and "sum > takes one number" in r["errors"][0]
    submit(tws, TS_ID, ts_cases())
    r = verify(tws, TS_ID)
    assert r["ok"] and r["listed"] == "runner" and r["cases"] == 3, r["errors"]


@needs_ts
def test_ts_a_file_that_does_not_load_waits_alone(tws):
    from tak.testing.translated import testmap, testunits
    put(tws, {"test/helpers.test.ts": 'throw new Error("broken at load");\nexport {};\n'})
    testunits.register(tws, TS_ID, ["test/calc.test.ts"])
    testunits.register(tws, TS_OTHER, ["test/helpers.test.ts"])
    submit(tws, TS_ID, ts_cases())
    submit(tws, TS_OTHER, [], support="helpers the tests import")
    assert verify(tws, TS_ID)["listed"] == "runner"
    theirs = verify(tws, TS_OTHER)
    assert theirs["ok"] and theirs["listed"] == testmap.WAIT and "broken at load" in theirs["list_error"]
    assert "broken at load" in json.dumps(testmap.show(tws, TS_OTHER)["runner"]["did_not_load"])
    c = testmap.verify_confirm(tws)                   # every other file is listed: the unit is named, not sent back
    assert c["ok"] and c["checked"] == 2 and list(c["waiting"]) == [TS_OTHER] and not c["bad"]
    assert tws.is_done("tests", TS_ID) and tws.is_done("tests", TS_OTHER)
    # the measure's own look at the maps, once the tests build (tak/phases/measure/measure.py measured), asks the same
    # listing: a unit that still waits is no finding there (the test round reports the file that does not load)
    from tak.phases.measure import measure
    from tak.testing.translated import testcmd
    tws.write_receipt(measure.LATE, testcmd.GATE, True, {"errors": []})
    assert testmap.runner_checked(tws) and testmap.confirmable(tws)
    found, off = measure.measured(tws)
    assert not [f for f in found if f.kind.startswith("tests.map") or f.kind == "tests.runner_cannot_list"], found
    assert "the maps of the translated tests" not in off, off


@needs_ts
def test_ts_lister_reads_an_es_module_too(tmp_path):
    import subprocess
    (tmp_path / "e.test.mjs").write_text('import test, { describe } from "node:test";\n'
                                         'describe("e", () => test("one", () => { throw new Error("ran"); }));\n')
    out = subprocess.run([NODE, str(ROOT / "profiles/targets/ts/runner/list.mjs"), "e.test.mjs"], cwd=tmp_path,
                         capture_output=True, text=True, check=True).stdout
    o = json.loads(out)
    from tak.testing.translated.junit import parse_junit
    assert o["exit"] == 0 and [t["name"] for t in parse_junit(o["junit"])["tests"]] == ["e > one"]


# ---- Java, with the real JDK: the kit's runner lists in its --list mode, initialising no class

J_ID, J_OTHER = EVAL, DATA
J_FILES = {
    "src/main/java/calc/Calc.java": "package calc;\n\npublic final class Calc {\n"
                                    "    public static double add(double a, double b) { return a + b; }\n}\n",
    "src/test/java/calc/EvalTest.java": """package calc;

public class EvalTest {
    static { try { java.nio.file.Files.writeString(java.nio.file.Path.of("RAN"), "x"); } catch (Exception e) { } }
    public void testPrecedence() { if (Calc.add(1, 6) != 7) throw new AssertionError("no"); }
    public void testParens() { }
    public void testNegation() { }
    public void testWithArg(int x) { }
    void helper() { }
    // public void testGhost() { }
    public static class DivTest {
        public void testDivZero() { }
        public void testSyntaxError() { }
    }
}
""",
}
J_FULL = {"test_precedence": ["testPrecedence"], "test_parens": ["testParens"], "test_negation": ["testNegation"],
          "test_div_zero": ["DivTest > testDivZero"], "test_syntax_error": ["DivTest > testSyntaxError"]}


@pytest.fixture
def jws(tmp_path):
    """tiny-c to the kit's real Java target: one test file (5 cases) and a data file the analysis calls support."""
    ws = _init(tmp_path, "tiny-c", "c-java", {"tests/data.h": "static int rows[] = {1, 2, 3};\n"})
    _inventory(ws, [{"id": J_OTHER, "source_files": ["tests/data.h"], "support": "a table of rows the tests read"},
                    {"id": J_ID, "source_files": ["tests/test_eval.c"]}])
    put(ws, J_FILES)
    return ws


@needs_java
def test_java_lists_the_runners_tests_without_running_them(jws):
    from tak.testing.translated import testmap, testunits
    testunits.register(jws, J_ID, ["src/test/java/calc/EvalTest.java"])
    seen = testmap.show(jws, J_ID)["runner"]
    assert sorted(t["name"] for t in seen["tests"]) == sorted(n for v in J_FULL.values() for n in v), seen
    assert not (jws.target / "RAN").exists()                          # no class was initialised
    submit(jws, J_ID, eval_cases({**J_FULL, "test_parens": ["testParens", "testGhost"]}))
    r = verify(jws, J_ID)
    assert not r["ok"] and names(r) == {"tests.map_unknown_target"} and "testGhost" in r["errors"][0]
    submit(jws, J_ID, eval_cases(J_FULL))
    r = verify(jws, J_ID)
    assert r["ok"] and r["listed"] == "runner" and r["cases"] == 5, r["errors"]


@needs_java
def test_java_another_units_file_that_does_not_compile_waits_alone(jws):
    from tak.testing.translated import testmap, testunits
    put(jws, {"src/test/java/calc/RowsTest.java": 'package calc;\n\npublic class RowsTest { int x = "no"; }\n'})
    testunits.register(jws, J_ID, ["src/test/java/calc/EvalTest.java"])
    testunits.register(jws, J_OTHER, ["src/test/java/calc/RowsTest.java"])
    submit(jws, J_ID, eval_cases(J_FULL))
    submit(jws, J_OTHER, [], support="a table of rows the tests read")
    mine = verify(jws, J_ID)
    assert mine["ok"] and mine["listed"] == "runner", mine["errors"]
    theirs = verify(jws, J_OTHER)
    assert theirs["ok"] and theirs["listed"] == testmap.WAIT and "RowsTest.java:3" in theirs["list_error"]
    c = testmap.verify_confirm(jws)
    assert c["ok"] and list(c.get("waiting") or {}) == [J_OTHER] and c["tests"] == 5
    put(jws, {"src/main/java/calc/Calc.java": "package calc;\npublic final class Calc {\n"})   # the program breaks
    r = verify(jws, J_ID)
    assert r["ok"] and r["listed"] == testmap.WAIT                    # as a crate that does not build: the gate
