"""Read symbol definitions and body spans from target-language tools, with regex fallback for unmeasured files.
Distinguish methods by parent type and handle macro-generated definitions."""

import json
import shutil
import sys

import pytest
from conftest import ROOT, make_ws

from tak.testing.target import symbols
from tak.testing.target.symbols import Defs

CARGO = shutil.which("cargo")
GO = shutil.which("go")
needs_cargo = pytest.mark.skipif(not CARGO, reason="no `cargo` on PATH")
needs_go = pytest.mark.skipif(not GO, reason="no `go` on PATH (source ~/.local/opt/toolchains.env)")


def _real_ws(tmp_path, fixture: str, pair: str):
    ws = make_ws(tmp_path, fixture, pair, sets=(), docs=None, kit_profiles=True, analyzed=False)
    symbols._MEMO.clear()
    return ws


def _write(ws, rel, text):
    p = ws.target / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)


RUST_LIB = """mod gen;
mod other;
mod pipeline;
use gen::helper;
use std::fmt;

macro_rules! make_fn {
    ($n:ident) => { pub fn $n() -> i32 { 1 } };
}
make_fn!(made);

pub struct A;
pub struct B;

impl fmt::Display for A {
    fn fmt(&self, f: &mut fmt::Formatter) -> fmt::Result {
        write!(f, "a")?;
        write!(f, "b")?;
        write!(f, "c")
    }
}

impl fmt::Display for B {
    fn fmt(&self, _f: &mut fmt::Formatter) -> fmt::Result {
        // nothing yet
    }
}

pub fn calls() -> i32 {
    helper(1);
    let v = made();
    v
}

pub fn empty() {}
"""


@pytest.fixture
def rws(tmp_path):
    """tiny-c to the kit's real Rust target, with a small crate written in the target tree."""
    ws = _real_ws(tmp_path, "tiny-c", "c-rust")
    _write(ws, "Cargo.toml", '[package]\nname = "probe"\nversion = "0.1.0"\nedition = "2021"\n\n[workspace]\n')
    _write(ws, "src/lib.rs", RUST_LIB)
    _write(ws, "src/gen.rs", "pub fn helper(x: i32) -> i32 { x }\npub fn gen() {\n    helper(2);\n}\n")
    _write(ws, "src/other.rs", "use crate::gen::helper;\n\npub fn twice() -> i32 {\n    helper(1);\n    2\n}\n")
    # code moved to a module of the file the plan named, and brought back by a re-export rustdoc does not list
    _write(ws, "src/pipeline.rs", "mod stage;\npub(crate) use stage::{\n    run_stage,\n};\n")
    _write(ws, "src/pipeline/stage.rs", "pub fn run_stage() {}\npub fn other_stage() -> u8 { 1 }\n")
    _write(ws, "src/orphan.rs", "pub fn orphan() {}\n")          # no `mod orphan;`: not in the crate
    return ws


@needs_cargo
def test_rust_items_come_from_rustdoc_not_the_regex(rws):
    from tak.testing.target.review import fn_body_lines
    from tak.testing.target.symbols import defines
    d = Defs(rws)
    assert d.by == "symbols"
    # a function a macro writes: the parser does not see it, rustdoc does (at the macro's call)
    assert defines(rws, "src/lib.rs", "made", d)
    # a call at the start of a line is no definition (the old regex took it for one)
    assert not defines(rws, "src/other.rs", "helper", d) and defines(rws, "src/gen.rs", "helper", d)
    # defined in a module the file declares, and named by the file (a `pub(crate) use`): defined there, and its
    # body is the real function's; a function of that module the file never names is not
    st, = d.items("src/pipeline.rs", "run_stage")
    assert st["file"] == "src/pipeline/stage.rs" and d.body(st) == (1, True)
    assert not defines(rws, "src/pipeline.rs", "other_stage", d)
    # two `fmt` of two impls: each by its type; the empty one is not hidden by the longest
    a, = d.items("src/lib.rs", "A::fmt")
    b, = d.items("src/lib.rs", "B::fmt")
    assert (a["parent"], b["parent"]) == ("A", "B")
    assert d.body(b) == (2, True) and d.body(a) == (5, False)       # a comment is no code
    assert fn_body_lines(rws, "src/lib.rs", "B::fmt", d) == 2
    assert fn_body_lines(rws, "src/lib.rs", "A::fmt", d) == 5
    assert fn_body_lines(rws, "src/lib.rs", "fmt", d) == 5          # no type: the longest, as before
    assert d.body(d.items("src/lib.rs", "empty")[0]) == (1, True)
    assert d.body(d.items("src/lib.rs", "made")[0])[1] is None       # a macro's call has no body of its own
    # `mod gen;`: the module is defined in its own file and in the file that declares it
    assert defines(rws, "src/lib.rs", "gen", d) and defines(rws, "src/gen.rs", "gen", d)
    assert fn_body_lines(rws, "src/gen.rs", "gen", d) == 3             # the function, not the module of that name
    # a file the crate does not compile: the parser, and the receipt says which files
    assert defines(rws, "src/orphan.rs", "orphan", d)
    assert d.receipt() == {"defs_by": "symbols", "defs_by_syntax": ["src/orphan.rs"]}
    from tak.testing.target.symbols import file_items
    assert file_items(rws, "src/orphan.rs")["by"] == "syntax"
    assert {(i["name"], i["parent"]) for i in file_items(rws, "src/lib.rs")["items"]} >= {("fmt", "A"), ("fmt", "B")}


@needs_cargo
def test_rust_a_broken_signature_falls_back_to_the_parser_and_a_body_error_does_not(rws, capsys):
    from tak.testing.target.symbols import defines
    assert Defs(rws).by == "symbols"
    runs = len(symbols.runs(rws))
    assert Defs(rws).by == "symbols" and len(symbols.runs(rws)) == runs        # same code: the table is kept
    symbols._MEMO.clear()
    assert Defs(rws).by == "symbols" and len(symbols.runs(rws)) == runs        # kept on disk too
    # an error inside a body: rustdoc does not read bodies
    _write(rws, "src/gen.rs", "pub fn helper(x: i32) -> i32 { let s: String = 1; x }\n")
    assert Defs(rws).by == "symbols" and len(symbols.runs(rws)) == runs + 1
    # an unknown type in a signature: no table, the parser decides, a warning and a log say why
    _write(rws, "src/gen.rs", "pub fn helper(x: Missing) -> i32 { 1 }\n")
    d = Defs(rws)
    assert d.by.startswith("syntax: the symbols command exited")
    assert "tak show" in d.by and "[warn]" in capsys.readouterr().err
    last = symbols.runs(rws)[-1]
    assert not last["ok"] and last["log"]
    assert not defines(rws, "src/lib.rs", "helper", d)              # the parser: lib.rs only uses it
    assert defines(rws, "src/gen.rs", "helper", d)
    assert d.receipt()["defs_by"].startswith("syntax:")


GO_CALC = """package calc

type A struct {
	Name string
}

type B struct{}

func (a *A) Close() error {
	a.Name = ""
	a.Name = "x"
	return nil
}

func (b B) Close() error {
}

func Use() {
	Other(1)
}

func helper(x int) int { return x }
"""


@pytest.fixture
def gws(tmp_path):
    ws = _real_ws(tmp_path, "tiny-py", "python-go")
    _write(ws, "go.mod", "module example.com/probe\n\ngo 1.22\n")
    _write(ws, "calc/calc.go", GO_CALC)
    _write(ws, "calc/calc_test.go", 'package calc\n\nimport "testing"\n\nfunc TestUse(t *testing.T) { Use() }\n')
    _write(ws, "calc/bad.go", "package calc\n\nfunc Broken( {\n")
    return ws


@needs_go
def test_go_items_come_from_go_ast(gws):
    from tak.testing.target.review import fn_body_lines
    from tak.testing.target.symbols import defines
    d = Defs(gws)
    assert d.by == "symbols", d.by
    # a call at the start of a line is no definition (the old regex took it for one)
    assert not defines(gws, "calc/calc.go", "Other", d)
    assert defines(gws, "calc/calc.go", "Use", d) and not defines(gws, "calc/calc.go", "Missing", d)
    a, = d.items("calc/calc.go", "A.Close")
    b, = d.items("calc/calc.go", "B.Close")
    assert d.body(b)[1] is True and d.body(a)[1] is False
    assert fn_body_lines(gws, "calc/calc.go", "B.Close", d) == 2
    assert {i["parent"] for i in d.items("calc/calc.go", "Name")} == {"A"}
    assert defines(gws, "calc/calc_test.go", "TestUse", d)            # test files are read too
    # a file go/ast cannot read: the parser reads what it can (not `Broken(`, whose signature never closes)
    assert not d.covered("calc/bad.go") and d.file_items("calc/bad.go") is not None
    assert d.receipt()["defs_by_syntax"] == ["calc/bad.go"]


def test_a_symbols_profile_needs_a_reader_tak_has(tmp_path):
    import tomllib

    from tak.core.util import TakError
    from tak.profiles import pairs
    tf = ROOT / "profiles" / "targets" / "rust" / "target.toml"
    raw = tomllib.loads(tf.read_text())
    assert pairs.target_of(raw, tf).symbols["parser"] == "tak_json"
    raw["target"]["symbols"] = {"cmd": "x", "parser": "nm"}
    with pytest.raises(TakError, match="symbols is"):
        pairs.target_of(raw, tf)


# ---- the checks, through a run of the fake pair whose symbols command prints a table the test writes

FAKE_TOOL = """import json, pathlib, sys
here = pathlib.Path(sys.argv[1])
(here / "calls").open("a").write("1\\n")
if (here / "fail").exists():
    print("boom", file=sys.stderr); sys.exit(2)
print(json.dumps(json.loads((here / "table.json").read_text())))
"""


def _fake_symbols(ws, tmp_path, monkeypatch, table):
    tool = tmp_path / "symtool"
    tool.mkdir(exist_ok=True)
    (tool / "tool.py").write_text(FAKE_TOOL)
    (tool / "table.json").write_text(json.dumps(table))
    import tak.run.ws as mws
    from tak.profiles import pairs
    orig = pairs.load_profile

    def load(*a, **k):
        p = orig(*a, **k)
        p.target.symbols = {"cmd": f"{sys.executable} {tool}/tool.py {tool}", "parser": "tak_json"}
        return p
    monkeypatch.setattr(pairs, "load_profile", load)
    monkeypatch.setattr(mws, "load_profile", load)
    symbols._MEMO.clear()
    return tool


def _item(name, f, line, end_line, parent="", kind="fn", col=1, end_col=2):
    return {"name": name, "kind": kind, "parent": parent, "file": f, "line": line, "col": col,
            "end_line": end_line, "end_col": end_col}


def test_a_defined_item_is_read_by_its_parent_and_receipts_say_how_items_were_read(ws, tmp_path, monkeypatch):
    """The symbols table reads `A::eval` and `B::eval` by their parents; a name the table does not have in a file it
    read is not defined, whatever a regex would say. A failed command falls back to the
    regexes, is run once per state of the code, and REPORT.md says so."""
    from helpers.acceptance import plan_calc
    from helpers.analyze import answer, fresh
    from helpers.flow import write

    from tak.testing.target.symbols import Defs, defines
    aws = fresh(ws)
    assert answer(aws) == 0
    plan_calc(aws)
    f = json.loads(aws.plan_json("Evaluator").read_text())["owned_files"][0]
    code = ("pub struct A;\npub struct B;\nimpl A {\n    pub fn eval(&self) -> f64 {\n        1.0 + 2.0\n    }\n}\n"
            "impl B {\n    pub fn eval(&self) -> f64 {\n    }\n}\n")
    write(aws, f, code)
    assert defines(aws, f, "B::eval")                                   # the parser (no symbols yet)
    table = {"files": [f], "items": [_item("A", f, 1, 1, kind="type"), _item("B", f, 2, 2, kind="type"),
                                      _item("eval", f, 4, 6, "A", end_col=6), _item("eval", f, 9, 10, "B", end_col=6)]}
    tool = _fake_symbols(aws, tmp_path, monkeypatch, table)
    d = Defs(aws)
    assert defines(aws, f, "A::eval", d) and defines(aws, f, "B::eval", d)
    assert not defines(aws, f, "run", d)                                # in a file the table read: not there
    assert d.receipt() == {"defs_by": "symbols"}
    # the command fails: the parser, the receipt and REPORT.md say so; it is run once per state of the code
    (tool / "fail").write_text("")
    write(aws, f, code + "\n")
    calls = len((tool / "calls").read_text().split())
    d = Defs(aws)
    assert defines(aws, f, "run", d) is False and d.receipt()["defs_by"].startswith("syntax: the symbols command exited 2")
    defines(aws, f, "run", Defs(aws))
    assert len((tool / "calls").read_text().split()) == calls + 1
    from tak.cli.report.reportmd import write_report
    rep = write_report(aws)
    assert "symbols command failed on 1 of" in rep
    with open(symbols.sdir(aws) / "runs.jsonl", "a") as fh:            # a writer killed mid-line: the rest is read
        fh.write('{"key": "ab')
    assert "symbols command failed on 1 of" in write_report(aws)


def test_a_file_of_another_language_is_not_read_with_the_targets_parser(ws, monkeypatch):
    """Do not infer missing definitions in foreign-language files using the target's lexical rules."""
    monkeypatch.setattr(symbols, "table", lambda ws: (None, "no symbols tool here"))
    assert Defs(ws).parser() is not None and ".rs" in ws.profile.target.exts
    (ws.target / "src").mkdir(parents=True, exist_ok=True)
    (ws.target / "src" / "facade.h").write_text("class INIReader {\n  INI_API explicit INIReader(const char *f);\n};\n")
    (ws.target / "src" / "lib.rs").write_text("pub fn parse() {}\n")
    d = Defs(ws)
    assert symbols.defines(ws, "src/facade.h", "INIReader::INIReader", d)
    assert symbols.defines(ws, "src/facade.h", "anything_at_all", d)
    assert symbols.defines(ws, "src/lib.rs", "parse", d)
    assert not symbols.defines(ws, "src/lib.rs", "missing", d)
