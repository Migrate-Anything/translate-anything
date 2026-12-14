"""Read Go build diagnostics, test results, and dependencies with Go-specific profile rules."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest
import tomllib
from conftest import make_ws
from helpers.flow import put

from tak.core.util import TakError

GO = shutil.which("go")
needs_go = pytest.mark.skipif(not GO, reason="no `go` on PATH (source ~/.local/opt/toolchains.env)")

GO_MOD = "module example.com/probe\n\ngo 1.22\n"
CALC_BAD = """// Package calc adds.
package calc

func Add(a, b int) int { return a + b + undefinedThing }

func Sub(a, b int) int { var s string = 1; return a - b }
"""
CALC_OK = "// Package calc adds.\npackage calc\n\nfunc Add(a, b int) int { return a + b }\n"
UTIL = "// Package util helps.\npackage util\n\nfunc F() int { return 1 }\n"
UTIL_TEST = """package util

import "testing"

func TestF(t *testing.T) { if F() != 1 { t.Fatal("bad") } }
func TestBad(t *testing.T) { t.Log("hello"); t.Errorf("want 2 got %d", F()) }
func TestSub(t *testing.T) {
	t.Run("a", func(t *testing.T) {})
	t.Run("b c", func(t *testing.T) { t.Fatal("sub broke") })
}
func TestSkip(t *testing.T) { t.Skip("later") }
func TestPanic(t *testing.T) { var m map[string]int; m["x"] = 1 }
"""
CALC_TEST = 'package calc\n\nimport "testing"\n\nfunc TestAdd(t *testing.T) { if Add(1, 2) != 3 { t.Fatal() } }\n'


@pytest.fixture
def gows(tmp_path):
    """tiny-py to the kit's real Go target (profiles/, not the tests' fake ones)."""
    return make_ws(tmp_path, "tiny-py", "python-go", sets=(), docs=None, kit_profiles=True, analyzed=False)


@needs_go
def test_a_go_test_round_counts_top_level_tests_and_a_package_that_does_not_build(gows):
    from tak.testing.translated.tests import run_tests
    put(gows, {"go.mod": GO_MOD, "calc/calc.go": CALC_OK, "calc/calc_test.go": CALC_TEST,
               "util/u.go": UTIL, "util/u_test.go": UTIL_TEST})
    (gows.tak / "tests").mkdir(parents=True, exist_ok=True)
    d = run_tests(gows, 0)
    got = {t["name"]: t for t in d["tests"]}
    assert set(got) == {"TestAdd", "TestF", "TestBad", "TestSub", "TestPanic"}     # subtests are part of TestSub
    assert got["TestAdd"]["path"] == "example.com/probe/calc" and got["TestF"]["status"] == "pass"
    assert got["TestBad"]["status"] == "fail" and "want 2 got 1" in got["TestBad"]["stdout"]
    assert got["TestSub"]["status"] == "fail" and "sub broke" in got["TestSub"]["stdout"]
    assert got["TestPanic"]["status"] == "fail" and "panic" in got["TestPanic"]["stdout"]
    assert (d["total"], d["passed"], d["failed"]) == (6, 2, 3)         # TestSkip: not explained, so not passed
    assert d["ignored_unexplained"] == ["TestSkip"] and "build_error" not in d
    # one package does not build: the others still run, and the round says so
    put(gows, {"calc/calc.go": CALC_BAD})
    d = run_tests(gows, 1)
    assert "undefined: undefinedThing" in d["build_error"] and {t["name"] for t in d["tests"]} >= {"TestF"}


def test_test2json_a_test_cut_short_by_a_timeout_did_not_pass():
    from helpers.core import read_gotest
    ev = [{"Action": "run", "Package": "p", "Test": "TestSlow"},
          {"Action": "output", "Package": "p", "Test": "TestSlow", "Output": "=== RUN   TestSlow\n"},
          {"Action": "output", "Package": "p", "Output": "panic: test timed out after 1s\n"},
          {"Action": "fail", "Package": "p", "Elapsed": 1}]
    d = read_gotest("\n".join(json.dumps(e) for e in ev))
    (t,) = d["tests"]
    assert t["status"] == "fail" and "timed out" in t["stdout"] and d["total"] == 1


def test_std_only_finds_go_modules_from_outside(gows):
    from tak.run import targetpkgs
    put(gows, {"go.mod": GO_MOD, "a.go": "package a\n"})
    assert targetpkgs.foreign_packages(gows, gows.target) == []
    put(gows, {"go.mod": GO_MOD + "\nrequire (\n\tgolang.org/x/text v0.14.0\n\texample.com/local v0.0.0 // indirect\n)\n"
                         "require github.com/one/two v1.2.3\nreplace example.com/local => ./local\n",
               "go.sum": "golang.org/x/text v0.14.0 h1:abc=\n", "vendor/modules.txt": "# golang.org/x/text\n",
               "vendor/golang.org/x/text/x.go": "package text\n"})
    got = targetpkgs.foreign_packages(gows, gows.target)
    assert "go.mod depends on `golang.org/x/text`" in got and "go.mod depends on `github.com/one/two`" in got
    assert not any("example.com/local" in g for g in got)                 # replaced by a folder of the repo
    assert "go.sum pins `golang.org/x/text`" in got and sum("vendor/" in g for g in got) == 1


def test_go_raw_strings_are_text_not_code():
    from tak.core import lexical
    code = "x := `a // b \"c\n panic(nil)`\ny := 1 // panic(nil)\nz := \"`\"\nw := 2\n"
    from conftest import ROOT

    from tak.profiles.folder import read_toml
    from tak.profiles.pairs import target_of
    gf = ROOT / "profiles/targets/go/target.toml"
    out = lexical.strip(code, target_of(read_toml(gf), gf))
    assert "panic(nil)" not in out and "y := 1" in out and "w := 2" in out and out.count("\n") == code.count("\n")


def test_a_target_with_a_reader_tak_does_not_have_is_refused(tmp_path):
    from tak.profiles import pairs
    for bad, why in [('diagnostics = "go_json"', "diagnostics 'go_json'"),
                     ('test_parser = "trx"', "test_parser 'trx'"),
                     ('diagnostics = "regex"\ndiag_regex = "(.*):(\\\\d+)"', "groups")]:
        with pytest.raises(TakError, match=why):
            pairs.target_of({"target": tomllib.loads(f'lang = "x"\nexts = [".x"]\n{bad}')}, tmp_path / "target.toml")


def test_callers_of_a_go_module_get_a_way_of_their_own(gows, monkeypatch):
    """Compose Go's C ABI output face with boundary cards and treat unsupported card choices as advice."""
    from tak.boundary import design
    from tak.core.util import write_json
    from tak.phases.build import step_build
    from tak.profiles import cards
    assert cards.load_boundary("c-abi", "go").exports and not cards.load_boundary("binding", "go").exports
    monkeypatch.setattr("tak.boundary.callers.callers",
                        lambda ws: [{"kind": "c-abi", "from": "cli", "to": "core", "surface": []}])
    act = step_build._boundary(gows)
    assert act["action"] == "workflow" and "boundary-designer" in Path(act["script_path"]).read_text()
    write_json(design.answer_path(gows), {"groups": [{"callers": ["cli"], "way": "cgo-export",
                                                      "layer_files": ["export/export.go"], "notes": "//export"}]})
    r = design.verify(gows)
    mine = lambda r: [x["check"] for x in r.get("lint") or [] if x["check"].startswith("boundary.")]
    assert r["ok"] and not mine(r) and design.cards(gows) == []
    write_json(design.answer_path(gows), {"groups": [{"callers": ["cli"], "way": "c-abi"}]})
    r = design.verify(gows)
    assert r["ok"] and not mine(r) and [b.kind for b in design.cards(gows)] == ["c-abi"]
    assert "c-archive" in design.cards(gows)[0].build_cmd
    write_json(design.answer_path(gows), {"groups": [{"callers": ["cli"], "way": "binding"}]})
    r = design.verify(gows)
    assert r["ok"] and "boundary.card_target" in mine(r)
    monkeypatch.setattr("tak.boundary.callers.callers", lambda ws: [])
    assert step_build._boundary(gows) is None


@needs_go
def test_the_parser_reads_real_go(tmp_path):
    """The definitions and empty bodies the plan and review checks look for, on code `gofmt` accepts."""
    from helpers.core import parsed
    code = ("// Package lexer reads.\npackage lexer\n\n// Lexer reads.\ntype Lexer struct {\n\tSrc      string\n"
            "\tpos, end int\n}\n\nconst (\n\tMaxDepth   = 100\n\tOther, Two = 1, 2\n)\n\n"
            "// New makes one.\nfunc New() *Lexer { return &Lexer{} }\n\n"
            "// Next reads.\nfunc (l *Lexer) Next() (int, error) {\n\tif l.pos > 0 {\n\t\treturn 1, nil\n\t}\n"
            "\treturn 0, nil\n}\n\n// Empty does nothing.\nfunc Empty() {}\n")
    f = tmp_path / "lexer.go"
    f.write_text(code)
    assert subprocess.run([shutil.which("gofmt"), "-l", str(f)], capture_output=True, text=True, check=False).stdout == ""
    items = parsed("go", code, "lexer.go")
    assert {"Lexer", "Src", "pos", "end", "MaxDepth", "Other", "Two", "New", "Next", "Empty"} <= set(items)
    assert "Missing" not in items
    assert items["Empty"][0]["empty"] is True and items["Next"][0]["empty"] is False
