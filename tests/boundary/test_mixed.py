"""More than one source language in one run, and code already in the target language (no LLM)."""

import json

from conftest import analysis, configure
from helpers.analyze import fresh, nxt
from helpers.flow import tak

from tak.boundary import linkage
from tak.core.util import write_json
from tak.phases.analyze import analysismd, gaps
from tak.phases.table import brief
from tak.run import modulesjson
from tak.run.ws import ModuleWorkspace
from tak.source import analyze, deps

ROLES = [{"path": "src/", "role": "migrate"}, {"path": "cpp/", "role": "migrate"}, {"path": "tests/", "role": "test"},
         {"path": "Makefile", "role": "build"}, {"path": "rust/", "role": "target", "action": "keep"}]
SUITES = [{"path": "tests/", "lang": "c", "drives": "api", "strategy": "translate", "reason": "t", "confidence": "high"}]
WRAP = '#include "../src/parser.h"\n#include <string>\nNode *parse(const std::string &s) { int e; return parse_expr(s.c_str(), &e); }\n'


def mixed(ws):
    from tak.run import srclock
    srclock.unlock(ws)
    (ws.source / "cpp").mkdir()
    (ws.source / "cpp" / "wrap.cpp").write_text(WRAP)
    (ws.source / "rust" / "src").mkdir(parents=True)
    (ws.source / "rust" / "Cargo.toml").write_text('[package]\nname = "fast"\nversion = "0.1.0"\n')
    (ws.source / "rust" / "src" / "lib.rs").write_text("pub fn fast() -> u32 { 1 }\n")
    fresh(ws)
    configure(ws, acceptance={"kind": "off"})
    analysis(ws, ROLES, SUITES)
    analysismd.write_modules(ws)
    return ws


def test_one_module_in_two_languages(ws):
    """C and C++ code in one module: no stop; the profile is both languages' (exts, tests, tools, bridge rules)."""
    root = str(ws.root)
    mixed(ws)
    assert modulesjson.modules(ws)["modules"][0]["langs"] == ["c", "cpp"]
    assert gaps.gaps(ws) == []                       # C++ has a profile; the Rust code is kept
    prof = ws.profile
    assert [s.lang for s in prof.sides] == ["c", "cpp"] and ".cpp" in prof.source.exts and "c++" in prof.source.tools
    assert any(f.parent.name == "fake-cpp-rust" for f in prof.rule_files)
    ws.state["analyze"] = {"approved": True, "mode": "test"}
    ws.set_phase("deps")
    assert tak("deps", "scan", "--ws", root) == 0
    inv = json.loads(deps.draft_path(ws).read_text())
    assert inv["packages"] == []                             # <string> is the C++ standard library
    nxt(ws)                                                  # the dep-lister answers as the draft: nothing
    assert ws.state["phase"] == "plan" and (ws.target / "rust" / "src" / "lib.rs").exists()
    b = brief(ws, "plan", "ROOT")
    assert "kept as it is in the target repo (2 files: `rust/`)" in b and "fake c++ bridge rules" not in b
    assert "fake-cpp-rust/RULES.md" in b


def test_modules_in_different_languages(ws):
    root = str(ws.root)
    mixed(ws)
    configure(ws, analyze={"module_budget": 136})                  # src/ (136 lines) is one module
    assert tak("analyze", "scan-links", "--ws", root) == 0
    assert analyze.split.walk(ws)["rounds"]["root"] == ["cpp/", "src/"]          # rust/ is kept target code
    write_json(analyze.split.answer_path(ws, "root"), {"groups": [
        {"id": "core", "parts": ["src/"], "purpose": "the library", "reason": "r", "confidence": "high"},
        {"id": "wrap", "parts": ["cpp/"], "purpose": "C++ wrapper", "reason": "r", "confidence": "high"}]})
    assert tak("verify", "split", "root", "--ws", root) == 0
    assert tak("verify", "split", "--ws", root) == 0
    e = modulesjson.modules(ws)["edges"]
    assert [(x["from"], x["to"], linkage.draft_kind(ws, x)) for x in e] == [("wrap", "core", "c-abi")]
    assert [x["name"] for x in linkage.surface(ws, e[0], symbols=True)] == ["parse_expr"]
    assert gaps.gaps(ws) == []
    w = ModuleWorkspace(ws, "wrap")
    c = ModuleWorkspace(ws, "core")
    assert [s.lang for s in w.profile.sides] == ["c", "cpp"] and [s.lang for s in c.profile.sides] == ["c"]
    assert analyze.base.files_with(w, "migrate") == ["cpp/wrap.cpp"]
