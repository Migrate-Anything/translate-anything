"""Struct layouts C code reads straight from memory (tak/boundary/layout.py; no LLM). The old
build is compiled for real with cc -g and read with llvm-dwarfdump; one test builds a real crate with cargo."""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from conftest import ROOT, analysis
from helpers.kept import ROLES
from helpers.repo_tests import SUITE, baseline, three_modules

from tak.boundary import layout
from tak.core.util import read_json, write_json
from tak.run import modulesjson
from tak.run.ws import ModuleWorkspace
from tak.source.analyze import keptbook

pytestmark = pytest.mark.skipif(not (shutil.which("llvm-dwarfdump") and shutil.which("cc")),
                                reason="needs cc and llvm-dwarfdump")

SAMPLE_H = """typedef struct Opaque Opaque;
typedef enum { K_A = 1, K_B = 5 } Kind;
struct node { struct node *next; int type; char *s; double d; Kind k; };
typedef struct node node;
typedef union val { long l; double d; char c[3]; } val;
struct bits { int a:3; int b:5; char c; };
typedef struct zs { int rc; unsigned long len; char val[1]; } zs;
struct __attribute__((packed)) pk { char a; int b; };
struct anon { int x; union { int i; float f; }; struct { int p, q; } inner; };
extern node global_node;
"""
SAMPLE_C = """#include "t.h"
node global_node;
int use(node *n, val *v, struct bits *b, zs *z, struct pk *p, struct anon *a, Opaque *o)
{ return n->type + v->l + b->a + z->val[0] + p->b + a->i + a->inner.q + (o != 0); }
"""
# a kept test that reads Node's fields itself (tiny-c's parser.h: kind 0, value 8, op 16, lhs 24, rhs 32)
PEEK = '#include "../src/core/parser.h"\nint peek(Node *n) { return n->kind + (int)n->value + n->op; }\n'
NODE = {"kind": 0, "value": 8, "op": 16, "lhs": 24, "rhs": 32}


_PROBE: dict = {}


def c_probe(tmp: Path) -> dict:
    """This machine's C compiler's answers (tak/boundary/probe.py), once a session."""
    if not _PROBE:
        from tak.boundary import probe
        from tak.profiles.cards import load_boundary
        _PROBE.update(probe.run(load_boundary("c-abi"), tmp / "c_probe"))
    return _PROBE


def dump(o: Path) -> dict:
    from tak.profiles.cards import load_boundary
    return layout.read(load_boundary("c-abi"), subprocess.run(["llvm-dwarfdump", "--debug-info", "--show-children",
                                                              str(o)], capture_output=True, text=True,
                                                             check=True).stdout, c_probe(o.parent))


def test_parse_reads_sizes_offsets_and_what_rust_cannot_check(tmp_path):
    (tmp_path / "t.h").write_text(SAMPLE_H)
    (tmp_path / "t.c").write_text(SAMPLE_C)
    subprocess.run(["cc", "-g", "-O2", "-c", "t.c", "-o", "t.o"], cwd=tmp_path, check=True)
    subprocess.run(["cc", "-O2", "-c", "t.c", "-o", "nog.o"], cwd=tmp_path, check=True)
    r = dump(tmp_path / "t.o")
    assert r["debug_info"] and not dump(tmp_path / "nog.o")["debug_info"]
    t = {v["name"]: v for v in r["types"].values()}
    assert "Opaque" not in t                                   # only a pointer crosses: C cannot read it
    n = t["node"]
    assert (n["size"], n["align"]) == (40, 8)
    assert [(f["name"], f["offset"]) for f in n["fields"]] == [("next", 0), ("type", 8), ("s", 16), ("d", 24),
                                                                 ("k", 32)]
    assert t["Kind"]["enumerators"] == {"K_A": 1, "K_B": 5} and t["Kind"]["size"] == 4
    assert {f["name"] for f in t["val"]["fields"]} == {"l", "d", "c"} and t["val"]["size"] == 8
    assert [f["name"] for f in t["bits"]["fields"]] == ["c"] and t["bits"]["size"] == 4
    assert {w["field"] for w in t["bits"]["warnings"]} == {"a", "b"}
    assert t["zs"]["trailing_array"] and "end of the struct" in t["zs"]["warnings"][0]["why"]
    assert t["pk"]["packed"] and "align" not in t["pk"]
    assert [(f["name"], f["offset"]) for f in t["anon"]["fields"]] == [("x", 0), ("inner", 8), ("inner.p", 8),
                                                                       ("inner.q", 12)]
    assert "anonymous member" in t["anon"]["warnings"][0]["why"]
    assert r["vars"] == {"global_node": "node"}


def build_old(ws, debug: dict[str, bool]):
    """The kept suite's built source copy, as its baseline's source_build left it: object files, -g or not."""
    built = keptbook.suite_dir(ws, keptbook.suites(ws)[0]) / "source"
    shutil.copytree(ws.source, built, ignore=shutil.ignore_patterns(".git"))
    (built / "tests" / "peek.c").write_text(PEEK)
    for c, g in debug.items():
        subprocess.run(["cc", *(["-g"] if g else []), "-c", "-o", c[:-2] + ".o", c], cwd=built, check=True)
    return built


def test_split_repo_layouts_of_each_module(mws):
    """core defines Node; a kept test (tests/peek.c, no module's) and cli read its fields: core's part has Node,
    cli's has nothing; the plan must export Node in core's src/ffi/; an object with no -g is listed."""
    from tak.boundary.exportlayer import advice as export_advice
    ws = mws
    three_modules(ws)
    baseline(ws, {"eval": ["tests/test_eval.c"], "cli": ["src/cli/main.c"]})
    built = build_old(ws, {"src/core/eval.c": True, "src/core/lexer.c": True, "src/core/parser.c": True,
                           "src/cli/main.c": True, "tests/peek.c": True, "tests/test_eval.c": False})
    # a test that #includes a .c file has its own copy of the code: that file's types are not read across
    (built / "src/core/eval.c").chmod(0o644)
    (built / "src/core/eval.c").write_text((built / "src/core/eval.c").read_text()
                                           + "struct Internal { int a; long b; };\nstruct Internal internal_x;\n")
    (built / "tests/inc.c").write_text('#include "../src/core/eval.c"\n')
    subprocess.run(["cc", "-g", "-c", "-o", "tests/inc.o", "tests/inc.c"], cwd=built, check=True)
    from tak.phases.analyze import analysismd
    analysismd.link_surface(ws)
    assert layout.needed(ws) and layout.stale(ws)
    idx = layout.scan(ws)
    assert not layout.stale(ws)
    assert idx["missing_debug_info"] == {"tests": ["tests/test_eval.o"]} and "not_checked" not in idx
    node = idx["types"]["Node"]
    assert node["module"] == "core" and node["header"] == "src/core/parser.h" and node["size"] == 40
    assert {f["name"]: f["offset"] for f in node["fields"]} == NODE
    assert set(node["seen_by"]) == {"src/cli/main.o", "tests/inc.o", "tests/peek.o"}     # not core's own
    assert "Internal" not in idx["types"]
    assert idx["types"]["NodeKind"]["enumerators"] == {"NODE_NUM": 0, "NODE_BIN": 1, "NODE_NEG": 2}
    core, cli = ModuleWorkspace(ws, "core"), ModuleWorkspace(ws, "cli")
    assert set(layout.types(core)) >= {"Node", "NodeKind"} and layout.types(cli) == {}
    assert (core.tak / "layouts.json").exists()
    own = ["core/src/ffi/mod.rs", "core/src/ffi/types.rs"]
    errs = export_advice(core, {"exports": [{"name": "parse_expr", "file": "core/src/ffi/mod.rs"}],
                                  "owned_files": own})
    assert any("types C code outside the module reads" in e and "Node" in e for e in errs)
    errs = export_advice(core, {"exports": [{"name": n, "file": "core/src/types.rs"} for n in ("Node", "NodeKind")],
                                  "owned_files": own + ["core/src/types.rs"]})
    assert any("outside the export layer" in e for e in errs)
    # the planner's brief shows the table
    from tak.phases.build.brief_plan import _layout_note
    assert "| Node | struct | src/core/parser.h | 40 |" in _layout_note(core)
    # a re-split reads them again
    m = modulesjson.modules(ws)
    m["modules"][1]["paths"].append("tests/peek.c")
    write_json(modulesjson.modules_path(ws), m)
    assert layout.stale(ws)


def plan_exports(mw, names, file="core/src/ffi/types.rs"):
    p = mw.tak / "plan" / "ROOT.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    write_json(p, {"exports": [{"name": n, "file": file} for n in names]})


def scaffolder(mw) -> str:
    """A fake scaffolder that follows the hint layout.draft: writes the file as drafted and declares it."""
    d = layout.draft(mw)
    (mw.target / d["path"]).parent.mkdir(parents=True, exist_ok=True)
    (mw.target / d["path"]).write_text(d["text"])
    m = next(mw.target / f for f in d["declare_in"] if (mw.target / f).exists())
    m.write_text(m.read_text() + d["declare"] + "\n")
    return d["path"]


def test_layout_rs_text_and_error_routing(mws, monkeypatch):
    """tak drafts the layout file: it writes nothing in the target; the scaffolder follows the
    hint, and the gate's advice says when the file is not the draft."""
    from tak.run import hints
    ws = mws
    three_modules(ws)
    baseline(ws, {"eval": ["tests/test_eval.c"]})
    build_old(ws, {"src/core/parser.c": True, "tests/peek.c": True})
    layout.scan(ws)
    core = ModuleWorkspace(ws, "core")
    assert layout.draft(core) is None                        # no plan yet: no crate to put it in
    plan_exports(core, ["Node", "NodeKind"])
    d = layout.draft(core)
    assert d["path"] == "core/src/ffi/layout.rs" and d["declare_in"][0] == "core/src/ffi/mod.rs"
    txt = d["text"]
    assert 'assert!(size_of::<super::types::Node>() == 40, "Node: C sees 40 bytes");' in txt
    assert 'assert!(offset_of!(super::types::Node, value) == 8, "Node.value: C reads it at byte 8");' in txt
    assert 'assert!(super::types::NODE_NEG as i64 == 2, "NodeKind: NODE_NEG is 2 in C");' in txt
    assert "seen_by" not in txt and "tests/peek.o" in txt
    assert not (ws.target / d["path"]).exists()              # tak writes nothing in the target
    # the hint goes to the brief of the unit that owns the file, and to no other
    hints.start(core, "scaffold", "int.ROOT")
    layout.offer(core, ["core/src/ffi/types.rs"])
    assert hints.brief_section(core, "scaffold", "int.ROOT") == ""
    hints.start(core, "scaffold", "int.ROOT")
    layout.offer(core, ["core/src/ffi/layout.rs"])
    sec = hints.brief_section(core, "scaffold", "int.ROOT")
    assert "### `layout.draft`" in sec and "Node.value: C reads it at byte 8" in sec and "mod layout;" in sec
    assert layout.draft_file(core, d).read_text() == txt and str(layout.draft_file(core, d)) in sec   # to copy whole
    # the gate's advice: missing, not declared, then nothing once the scaffolder followed the draft
    assert any("is not there" in p for p in layout.rs_problems(core))
    (ws.target / "core/src/ffi").mkdir(parents=True)
    (ws.target / "core/src/ffi/mod.rs").write_text("pub mod types;\n")
    (ws.target / d["path"]).write_text(txt)
    assert any("does not declare the layout file" in p for p in layout.rs_problems(core))
    (ws.target / d["path"]).unlink()
    assert scaffolder(core) == d["path"]
    assert layout.rs_problems(core) == []
    (ws.target / "core/src/ffi/layout.rs").write_text(txt.replace("== 8", "== 9"))
    (p,) = layout.rs_problems(core)
    assert "differs from the draft in 4 lines" in p and "== 9" in p      # value at 8, align 8: two lines each
    (ws.target / "core/src/ffi/layout.rs").write_text("// written by the scaffolder\n\n" + txt.replace("// ", "//  "))
    assert layout.rs_problems(core) == []                    # comments and blank lines may differ
    (ws.target / "core/src/ffi/layout.rs").write_text(txt)
    assert layout.owned_problems(core, {"core/src/ffi/layout.rs"}) == []
    assert "no unit owns `core/src/ffi/layout.rs`" in layout.owned_problems(core, set())[0]
    # an error in layout.rs is the error of the file that declares the type
    line = next(i for i, x in enumerate(txt.splitlines(), 1) if "Node.value" in x)
    diags = [{"level": "error", "file": "core/src/ffi/layout.rs", "line": line, "text": "evaluation panicked"},
             {"level": "error", "file": "core/src/lib.rs", "line": 1, "text": "x"}]
    layout.remap(core, diags)
    assert [d["file"] for d in diags] == ["core/src/ffi/types.rs", "core/src/lib.rs"]
    # which type a line checks is what tak wrote there, not a word of the target's message: a target whose checks
    # read another way (the type not first in the message, a check on several lines) is routed the same
    other = {**layout.cfg(core),
             "field": 'static_assert(offsetof({path}, {field}) == {offset}, "C reads {type}.{name} at byte {offset}");',
             "size": 'static_assert(\n    sizeof({path}) == {size},\n    "C sees {size} bytes of {type}"\n);',
             "align": 'static_assert(\n    alignof({path}) == {align},\n    "{type}"\n);',
             "enum_size": 'static_assert(\n    sizeof({path}) == {size},\n    "{type}"\n);'}
    monkeypatch.setattr(layout, "cfg", lambda w: other)
    txt = layout.render(core)
    (ws.target / "core/src/ffi/layout.rs").write_text(txt)
    at = {want: next(i for i, x in enumerate(txt.splitlines(), 1) if want in x and "Node" in x)
          for want in ("C reads Node.value", "sizeof(super::types::Node) ==")}
    shared = next(i for i, x in enumerate(txt.splitlines(), 1) if x == ");")     # the last line of two types' checks
    diags = [{"level": "error", "file": "core/src/ffi/layout.rs", "line": n, "text": "static assertion failed"}
             for n in (*at.values(), shared)]
    layout.remap(core, diags)
    assert [d["file"] for d in diags] == ["core/src/ffi/types.rs", "core/src/ffi/types.rs", "core/src/ffi/layout.rs"]


def test_guard_locks_layout_data_not_the_layout_file(mws):
    """The old build's layouts are tak's records; the layout file in the target is the scaffolder's."""
    import tak.run.registry as mreg_
    ws = mws
    mreg_.register(ws)
    guard = Path(ROOT) / "hooks" / "guard.py"
    env = {**os.environ, "TAK_REGISTRY": str(mreg_.REGISTRY)}

    def denied(p):
        call = {"tool_name": "Write", "tool_input": {"file_path": str(p), "content": "x"}}
        return "deny" in subprocess.run([sys.executable, str(guard)], input=json.dumps(call), capture_output=True,
                                        text=True, env=env, check=False).stdout
    assert not denied(ws.target / "core/src/ffi/layout.rs") and not denied(ws.target / "src/ffi/layout.rs")
    assert not denied(ws.target / "core/src/ffi/types.rs")
    assert denied(ws.tak / "analyze/layouts.json") and denied(ws.tak / "modules/core/layouts.json")


def test_one_module_repo_kept_c_suite(ws):
    """cJSON's shape: one module, its kept C tests read the struct: the layouts are the root module's, and layout.rs
    goes in the crate the plan's exports name."""
    analysis(ws, [{"path": "src/", "role": "migrate"}, {"path": "tests/", "role": "test"},
                  {"path": "Makefile", "role": "build"}], [SUITE])
    write_json(modulesjson.modules_path(ws), {"modules": [{"id": "root", "paths": [
        "src/eval.c", "src/eval.h", "src/lexer.c", "src/lexer.h", "src/main.c", "src/parser.c", "src/parser.h"]}],
        "edges": [], "order": ["root"]})
    baseline(ws, {"eval": ["tests/test_eval.c"]})
    built = keptbook.suite_dir(ws, keptbook.suites(ws)[0]) / "source"
    shutil.copytree(ws.source, built, ignore=shutil.ignore_patterns(".git"))
    for c in ("src/parser.c", "tests/test_eval.c"):
        subprocess.run(["cc", "-g", "-c", "-o", c[:-2] + ".o", c], cwd=built, check=True)
    assert layout.wanted(ws) and layout.needed(ws)
    layout.scan(ws)
    assert layout.types(ws)["Node"]["seen_by"] == ["tests/test_eval.o"]
    from tak.boundary import design
    assert layout.layout_path(ws) is None                        # no plan, no layer: no crate to put it in
    write_json(design.answer_path(ws), {"groups": [{"callers": [SUITE["path"]], "way": "c-abi",
                                                    "layer_files": ["src/ffi/mod.rs"]}]})
    assert layout.layout_path(ws) == "src/ffi/layout.rs"         # no exports (advice): the layer files' crate
    design.answer_path(ws).unlink()
    plan_exports(ws, ["Node", "NodeKind"], file="src/ffi/mod.rs")
    d = layout.draft(ws)
    assert d["path"] == "src/ffi/layout.rs" and "offset_of!(super::Node, op) == 16" in d["text"]
    from tak.boundary import casemap
    from tak.cli.report import reportmd
    from tak.testing import modcoverage
    assert layout.per_module(ws) == {"root": "2 types"}
    sec = "\n".join(layout.section(ws))
    assert "### Struct layout" in sec and "`Node`" in sec
    assert casemap and modcoverage and reportmd


def test_a_translated_or_dropped_suite_reads_no_struct(ws):
    """A C test of a suite the run translates (or drops) is no C code after the run: it reads no struct and links no
    name, though the old build compiled it. Only the kept suite's object counts; with no kept reader, nothing is
    checked and nothing must be exported."""
    from tak.boundary import linksurface
    from tak.phases.analyze import analysismd
    peek = '#include "../src/parser.h"\nNode *parse_expr(const char *s, int *e);\n' \
           'int peek(Node *n) { int e; return n->kind + (int)n->value + (parse_expr("1", &e) != 0); }\n'
    for d in ("api", "fuzz"):
        (ws.source / d).mkdir()
        (ws.source / d / "peek.c").write_text(peek)
    analysis(ws, [{"path": "src/", "role": "migrate"}, {"path": "tests/", "role": "test"},
                  {"path": "api/", "role": "test"}, {"path": "fuzz/", "role": "test"},
                  {"path": "Makefile", "role": "build"}],
             [SUITE, {**SUITE, "path": "api/", "strategy": "translate"}, {**SUITE, "path": "fuzz/", "strategy": "drop"}])
    write_json(modulesjson.modules_path(ws), {"modules": [{"id": "root", "paths": [
        "src/eval.c", "src/eval.h", "src/lexer.c", "src/lexer.h", "src/main.c", "src/parser.c", "src/parser.h"], "loc": 300}],
        "edges": [], "order": ["root"]})
    baseline(ws, {"eval": ["tests/test_eval.c"]})
    built = keptbook.suite_dir(ws, keptbook.suites(ws)[0]) / "source"
    shutil.copytree(ws.source, built, ignore=shutil.ignore_patterns(".git"))
    objs = ["src/parser.c", "api/peek.c", "fuzz/peek.c"]
    for c in objs:
        subprocess.run(["cc", "-g", "-c", "-o", c[:-2] + ".o", c], cwd=built, check=True)
    idx = analysismd.link_surface(ws)
    assert idx["gone"] == ["api/peek.o", "fuzz/peek.o"]
    assert "parse_expr" not in linksurface.surface(ws, "root")["names"]
    lay = layout.scan(ws)
    assert lay["gone"] == ["api/peek.o", "fuzz/peek.o"] and layout.types(ws) == {}
    sec = "\n".join(layout.section(ws))
    assert "0 types" in sec and "2 object files of a test suite the run translates or drops" in sec
    # the kept suite's own test reads Node: it counts, the translated one still does not
    subprocess.run(["cc", "-g", "-c", "-o", "tests/test_eval.o", "tests/test_eval.c"], cwd=built, check=True)
    analysismd.link_surface(ws)
    assert "parse_expr" in linksurface.surface(ws, "root")["names"]
    assert layout.scan(ws)["types"]["Node"]["seen_by"] == ["tests/test_eval.o"]


def test_no_debug_info_is_not_checked(ws):
    analysis(ws, ROLES[:1] + [{"path": "tests/", "role": "test"}], [SUITE])
    write_json(modulesjson.modules_path(ws), {"modules": [{"id": "root", "paths": ["src/parser.c", "src/parser.h"]}],
                                          "edges": [], "order": ["root"]})
    baseline(ws, {"eval": ["tests/test_eval.c"]})
    built = keptbook.suite_dir(ws, keptbook.suites(ws)[0]) / "source"
    shutil.copytree(ws.source, built, ignore=shutil.ignore_patterns(".git"))
    subprocess.run(["cc", "-c", "-o", "tests/test_eval.o", "tests/test_eval.c"], cwd=built, check=True)
    idx = layout.scan(ws)
    assert "none has debug info" in idx["not_checked"] and idx["types"] == {}
    assert layout.view(ws)["not_checked"] and layout.per_module(ws) == {"root": "not checked"}
    assert "Layout: not checked" in "\n".join(layout.section(ws))
    from tak.phases.analyze.brief_kept import _kept_debug_note
    note = _kept_debug_note(ws, keptbook.suites(ws)[0])
    assert "-g" in note and "tests/test_eval.o" in note


@pytest.mark.skipif(not shutil.which("cargo"), reason="needs cargo")
def test_cargo_build_fails_on_a_field_out_of_place(mws, tmp_path):
    """The point of it all: a #[repr(C)] Node with value and op swapped builds without layout.rs; with it, cargo
    names the field; the right order passes."""
    from helpers.core import read_cargo
    ws = mws
    three_modules(ws)
    baseline(ws, {"eval": ["tests/test_eval.c"]})
    build_old(ws, {"src/core/parser.c": True, "tests/peek.c": True})
    layout.scan(ws)
    core = ModuleWorkspace(ws, "core")
    plan_exports(core, ["Node", "NodeKind"])
    crate = ws.target / "core"
    (crate / "src/ffi").mkdir(parents=True)
    (crate / "Cargo.toml").write_text('[package]\nname = "coremod"\nversion = "0.1.0"\nedition = "2021"\n')
    (crate / "src/lib.rs").write_text("pub mod ffi;\n")
    (crate / "src/ffi/mod.rs").write_text("pub mod types;\n")
    fields = ["kind: NodeKind", "value: f64", "op: core::ffi::c_char", "lhs: *mut Node", "rhs: *mut Node"]

    def types(order):
        (crate / "src/ffi/types.rs").write_text(
            "#![allow(non_camel_case_types, non_upper_case_globals)]\npub type NodeKind = u32;\n"
            "pub const NODE_NUM: NodeKind = 0;\npub const NODE_BIN: NodeKind = 1;\npub const NODE_NEG: NodeKind = 2;\n"
            "#[repr(C)]\npub struct Node { " + ", ".join(f"pub {f}" for f in order) + " }\n")

    def cargo():
        return subprocess.run(["cargo", "build", "--offline", "--message-format=json"], cwd=crate,
                              capture_output=True, text=True, check=False,
                              env={**os.environ, "CARGO_TARGET_DIR": str(tmp_path / "cargo")})
    types([fields[0], fields[2], fields[1], *fields[3:]])
    r = cargo()
    assert r.returncode == 0, r.stdout[-3000:]                            # names and links fine: nothing caught it before
    scaffolder(core)
    r = cargo()
    assert r.returncode != 0
    diags = [d for d in read_cargo(core, r.stdout) if d["level"] == "error"]
    msgs = " ".join(d["text"] for d in diags)
    assert "Node.op: C reads it at byte 16" in msgs and "Node: C sees 40 bytes" in msgs and "Node.value" not in msgs
    layout.remap(core, diags)
    assert {d["file"] for d in diags} == {"core/src/ffi/types.rs"}
    types(fields)
    assert cargo().returncode == 0
    shutil.rmtree(tmp_path / "cargo")                         # /tmp is a shared tmpfs, short of inodes


def test_mixed_build_with_other_flags_is_caught(mws):
    """The mixed build compiled the C side with a -D that changes Node: the same objects, read again, say so."""
    ws = mws
    three_modules(ws)
    baseline(ws, {"eval": ["tests/test_eval.c"]})
    build_old(ws, {"src/core/parser.c": True, "tests/peek.c": True})
    layout.scan(ws)
    core = ModuleWorkspace(ws, "core")
    copy = ws.root / "mixed"
    shutil.copytree(ws.source, copy, ignore=shutil.ignore_patterns(".git"))
    (copy / "tests" / "peek.c").write_text(PEEK)
    h = copy / "src/core/parser.h"
    h.chmod(0o644)
    h.write_text(h.read_text().replace("double value;", "\n#ifdef SMALL\nfloat value;\n#else\ndouble value;\n#endif\n"))
    subprocess.run(["cc", "-g", "-c", "-o", "tests/peek.o", "tests/peek.c"], cwd=copy, check=True)
    assert layout.mixed_problems(core, copy) == []
    subprocess.run(["cc", "-g", "-DSMALL", "-c", "-o", "tests/peek.o", "tests/peek.c"], cwd=copy, check=True)
    (p,) = layout.mixed_problems(core, copy)
    assert "layout of Node" in p and "tests/peek.o" in p and "32 bytes (40)" in p and "value at byte 4 (8)" in p
    subprocess.run(["cc", "-c", "-o", "tests/peek.o", "tests/peek.c"], cwd=copy, check=True)
    assert layout.mixed_problems(core, copy) == []           # no debug info there: nothing to compare


def test_wire_drop_takes_layout_rs_with_the_layer(mws):
    """Dropping a module's export layer: the layout file is part of the layer, so the agent removes it too (tak
    deletes nothing in the target)."""
    from tak.phases.modules import wire
    ws = mws
    three_modules(ws)
    write_json(ws.tak / "modules/core/layouts.json", {"types": {"Node": {}}})
    write_json(ws.tak / "modules/core/plan/ROOT.json", {"exports": [{"name": "Node", "file": "core/src/ffi/types.rs"}]})
    e = {"from": "cli", "to": "core", "kind": "c-abi"}
    unit = wire.uid(e)
    rs = ws.target / "core/src/ffi/layout.rs"
    rs.parent.mkdir(parents=True)
    rs.write_text("// tak\n")
    (ws.target / "core/src/ffi/types.rs").write_text("")
    write_json(wire.decision_path(ws, unit), {"action": "drop", "files": [], "reason": "r", "confidence": "high"})
    r = wire.verify_unit(ws, unit)
    assert any("still in the target" in p and "types.rs" in p for p in r["errors"])
    assert rs.exists()                                       # the agent's files first
    (ws.target / "core/src/ffi/types.rs").unlink()
    r = wire.verify_unit(ws, unit)
    assert rs.exists() and any("still in the target" in p and "layout.rs" in p for p in r["errors"])
    rs.unlink()
    assert not any("still in the target" in p for p in wire.verify_unit(ws, unit)["errors"])
    assert read_json(ws.tak / "modules/core/layouts.json")


def test_an_error_in_a_std_macro_is_the_callers_file(mws):
    """A failed assert! (or a bad format!) has its primary span in the standard library's source: the error is the
    file that calls the macro, or no unit's scoped build would see it (found with layout.rs)."""
    from helpers.core import read_cargo
    ws = mws
    sp = {"file_name": "/rustc/abc/library/core/src/panic.rs", "line_start": 62, "is_primary": True,
          "expansion": {"span": {"file_name": "src/main.rs", "line_start": 10, "expansion": None}}}
    line = json.dumps({"reason": "compiler-message", "manifest_path": str(ws.target / "cli" / "Cargo.toml"),
                       "message": {"level": "error", "spans": [sp], "rendered": "error[E0080]: x"}})
    (d,) = read_cargo(ws, line)
    assert (d["file"], d["line"]) == ("cli/src/main.rs", 10)


def test_a_wire_decision_that_is_not_there_fails_the_check_with_the_shape_of_the_file(mws):
    """The agent of an edge ended without its decision file: the check says what the file must hold (before:
    "missing file" out of the read, and no receipt)."""
    from tak.phases.modules import wire
    ws = mws
    three_modules(ws)
    unit = wire.uid({"from": "cli", "to": "core", "kind": "c-abi"})
    r = wire.verify_unit(ws, unit)
    assert r["ok"] is False and ws.receipt("wire", unit)["ok"] is False
    assert f'{wire.decision_path(ws, unit)} must hold {{"action": ' in r["errors"][0]
