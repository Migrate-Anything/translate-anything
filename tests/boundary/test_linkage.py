"""The linkage of the names that cross an edge, and the boundary kind that carries them (tak/boundary/linkage.py, open issue
8: a C++ class cannot cross c-abi). No LLM."""

import json
import shutil
from pathlib import Path

import pytest
import tomllib
from conftest import BOUNDARY, CPP_SOURCE, ROOT, analysis, configure, profiles_at
from helpers.analyze import fresh, nxt
from helpers.flow import tak

from tak.boundary import linkage
from tak.core import lexical
from tak.core.util import write_json
from tak.phases.analyze import analysismd, gaps
from tak.run import modulesjson
from tak.run.ws import Workspace
from tak.source import analyze

CPP = tomllib.loads((ROOT / "profiles" / "langs" / "cpp" / "lang.toml").read_text())["source"]
CALC_H = """#pragma once
#include <string>
namespace calc {
class Calc
{
public:
    explicit Calc(int base);
    std::string Name() const;
    long add(long x);
private:
    int base_;
};
}
"""
CALC_CPP = """#include "calc.h"
#include "../src/parser.h"
namespace calc {
Calc::Calc(int base) : base_(base) {}
std::string Calc::Name() const { return "calc"; }
long Calc::add(long x) { int e; Node *n = parse_expr("1", &e); (void)n; return x + base_; }
}
"""
MAIN_CPP = '#include "../cpp/calc.h"\nint main() { calc::Calc c(1); return (int)c.add(2) + (int)c.Name().size(); }\n'
ROLES = [{"path": "src/", "role": "migrate"}, {"path": "cpp/", "role": "migrate"}, {"path": "app/", "role": "migrate"},
         {"path": "tests/", "role": "test"}, {"path": "Makefile", "role": "build"}]
SUITES = [{"path": "tests/", "lang": "c", "drives": "api", "strategy": "translate", "reason": "t", "confidence": "high"}]
GROUPS = {"groups": [
    {"id": "core", "parts": ["src/"], "purpose": "the library", "reason": "r", "confidence": "high"},
    {"id": "calc", "parts": ["cpp/"], "purpose": "a C++ class over it", "reason": "r", "confidence": "high"},
    {"id": "app", "parts": ["app/"], "purpose": "a program using the class", "reason": "r", "confidence": "high"}]}


def toml_value(v) -> str:
    if isinstance(v, dict):
        return "{ " + ", ".join(f"{k} = {json.dumps(x)}" for k, x in v.items()) + " }"
    return json.dumps(v)


def profiles(tmp_path: Path, binding: bool) -> Path:
    """The test profiles with the real C++ name and linkage facts (a `.h` both C and C++ claim), C's linkage, a
    c-abi that carries C names only and, when asked, a binding kind."""
    from tak.profiles import folder
    d = tmp_path / "profiles"
    shutil.copytree(folder.profiles_dir(), d)
    keys = analyze.names.LINKAGE_FIELDS
    (d / "langs" / "fake-cpp" / "lang.toml").write_text(
        CPP_SOURCE.replace('exts = [".cpp", ".hpp"]', 'exts = [".cpp", ".hpp", ".h"]')
        .replace('\n[syntax]\ngrammar = "cpp"\n', '\n')
        + 'import_exts = [".h", ".hpp"]\n' + "".join(f"{k} = {toml_value(CPP[k])}\n" for k in keys)
        + '\n[syntax]\ngrammar = "cpp"\n')                    # the real C++ parser (tak/core/syntax.py)
    shutil.copy(ROOT / "profiles" / "langs" / "cpp" / "syntax.scm", d / "langs" / "fake-cpp" / "syntax.scm")
    c = d / "langs" / "fake" / "lang.toml"
    c.write_text(c.read_text().replace('native_build = "cc"\n', 'native_build = "cc"\nlinkage = "c"\n'))
    (d / "boundaries" / "c-abi" / "boundary.toml").write_text(
        BOUNDARY.replace('caller_langs = ["c"]', 'caller_langs = ["c", "cpp"]\nlinkages = ["c"]'))
    if binding:                                   # the kit's own card, and Rust's out face of it
        shutil.copytree(ROOT / "profiles" / "boundaries" / "binding", d / "boundaries" / "binding")
        rust = ROOT / "profiles" / "targets" / "rust"
        face = rust.joinpath("target.toml").read_text().split("# binding: ")[1].split("\n# python-module")[0]
        for f in ("binding-rules.md", "binding-hybrid.md"):
            shutil.copy(rust / f, d / "targets" / "rust" / f)
        t = d / "targets" / "rust" / "target.toml"
        t.write_text(t.read_text() + "\n# binding: " + face)
    profiles_at(d)
    return d


def calc_repo(ws, tmp_path, binding: bool) -> Workspace:
    """tiny-c with a C++ class over its parser (cpp/) and a program that uses the class (app/), split in three."""
    from tak.run import srclock
    d = profiles(tmp_path, binding)
    from tak.run import runcopy
    shutil.rmtree(runcopy.copy_dir(ws))             # the run reads its own copy: give it these profiles
    shutil.copytree(d, runcopy.copy_dir(ws))
    srclock.unlock(ws)
    for f, text in {"cpp/calc.h": CALC_H, "cpp/calc.cpp": CALC_CPP, "app/main.cpp": MAIN_CPP}.items():
        (ws.source / f).parent.mkdir(exist_ok=True)
        (ws.source / f).write_text(text)
    w = Workspace(ws.root)
    fresh(w)
    configure(w, acceptance={"kind": "off"}, analyze={"module_budget": 140})  # src/ (136 lines) is one module
    analysis(w, ROLES, SUITES)
    analysismd.write_modules(w)
    assert tak("analyze", "scan-links", "--ws", str(w.root)) == 0
    return w


def split(w, answer: dict) -> int:
    write_json(analyze.split.answer_path(w, "root"), answer)
    return tak("verify", "split", "root", "--ws", str(w.root))


def rule() -> dict:
    """The real C++ profile's reading rules: its parser and linkage."""
    return analyze.names._one_rule("cpp", {**CPP, "syntax": {"grammar": "cpp",
                                                            "dir": str(ROOT / "profiles" / "langs" / "cpp")}})


def test_the_linkage_of_each_name_a_cpp_header_declares():
    """A C header's `extern "C"` guard, one `extern "C"` line, a class's members (in a namespace), a free C++
    function; a comment or a string with `extern "C" {` changes nothing. (One header holding both the guard and a
    class whose head has a macro word, `class API Reader`, is not read right: the parser's error recovery takes the
    guard's `{` with it; seen on 2 of 123 real headers.)"""
    guard = ('#ifdef __cplusplus\nextern "C" {\n#endif\nint ini_parse(const char *f);\n#ifdef __cplusplus\n}\n'
             '#endif\nextern "C" void one_c(void);\n// extern "C" { not a block\nconst char *s = "extern \\"C\\" {";\n'
             'int helper(std::string s);\n')
    got = analyze.names._linked(guard, rule(), "x.h")
    assert got["ini_parse"] == {"linkage": ["c"], "qualified": []}
    assert got["one_c"]["linkage"] == ["c"]
    assert got["helper"] == {"linkage": ["cpp"], "qualified": []}
    text = ('extern "C" void one_c(void);\nnamespace ns {\nclass Reader : public Base\n{\npublic:\n'
            '    std::string Get(const std::string &k) const;\n    static std::vector<std::string> Sections();\n'
            '    class Inner {\n        void deep(int);\n    };\n};\nint helper(std::string s);\n}\n')
    got = analyze.names._linked(text, rule(), "x.h")
    assert got["Get"] == {"linkage": ["cpp"], "qualified": ["Reader::Get"]}
    assert got["Sections"]["qualified"] == ["Reader::Sections"]
    assert got["deep"]["qualified"] == ["Reader::Inner::deep"]
    assert got["helper"] == {"linkage": ["cpp"], "qualified": []}


def test_cpp_declarations_with_qualified_return_types_and_a_class_brace_on_the_next_line():
    code = ("class INIReader\n{\npublic:\n    INI_API std::string Get(const std::string& s) const;\n"
            "    std::vector<std::string> Sections() const;\n    const std::string& Ref(int);\n"
            "    std::map<std::string, std::vector<int>> M(int);\n};\nclass API_EXPORT Z final\n{\n};\n"
            "enum class Color { R };\nvoid f() {\n    std::cout << foo(1);\n    x = a < b ? g(2) : h(3);\n"
            "    return bar(x);\n}\n")
    names = analyze.names._declared(code, rule(), "x.h")
    assert {"Get", "Sections", "Ref", "M", "f"} <= {n for n, k in names.items() if k == "symbol"}
    assert {"INIReader", "Z", "Color"} <= {n for n, k in names.items() if k == "type"}
    assert not {"foo", "g", "h", "bar", "final"} & set(names)


def test_an_edge_gets_the_narrowest_kind_that_carries_its_names(ws, tmp_path):
    """app uses the C++ class Calc of calc: no kit kind carries it, so its drafted kind is `unknown` (no warning:
    the boundary-designer chooses the way), not c-abi; calc -> core carries C names only: c-abi."""
    w = calc_repo(ws, tmp_path, binding=False)
    n = json.loads(analyze.links.names_path(w).read_text())
    assert "linkage" not in n and "qualified" not in n          # the split reads no linker fact
    calc = linkage.names_of(w, "cpp/calc.h")                   # the boundary step does, when it needs it
    assert calc["linkage"]["add"] == ["cpp"] and calc["qualified"]["add"] == ["Calc::add"]
    assert linkage.names_of(w, "src/parser.h")["linkage"] == {}  # C's own linkage: not written
    assert split(w, GROUPS) == 0
    assert tak("verify", "split", "--ws", str(w.root)) == 0
    e = {(x["from"], x["to"]): x for x in modulesjson.modules(w)["edges"]}
    assert not any("kind" in x or "linkages" in x for x in e.values())
    assert linkage.draft_kind(w, e[("calc", "core")]) == "c-abi"
    app = e[("app", "calc")]
    assert linkage.draft_kind(w, app) == "unknown" and linkage.of_names(w, linkage.surface(w, app)) == {"cpp"}
    add = next(s for s in linkage.surface(w, app) if s["name"] == "add")
    assert add["linkage"] == ["cpp"] and add["qualified"] == ["Calc::add"]
    assert not any("app -> calc" in x for x in gaps.gaps(w))
    assert "| `app` | `calc` |  | " in analyze.base.md_path(w).read_text()      # the table says no kind


def test_with_a_binding_kind_the_cpp_edge_is_binding(ws, tmp_path):
    """The kind is tak's draft from the names' linkage; a round names none (a `kinds` an old answer holds is not
    read)."""
    w = calc_repo(ws, tmp_path, binding=True)
    assert split(w, {**GROUPS, "kinds": [{"from": "app", "to": "calc", "kind": "c-abi"}]}) == 0
    assert not [d for d in w.receipt("analyze", "split.root").get("lint", []) if "kind" in d["check"]]
    assert tak("verify", "split", "--ws", str(w.root)) == 0
    e = {(x["from"], x["to"]): x for x in modulesjson.modules(w)["edges"]}
    assert linkage.draft_kind(w, e[("app", "calc")]) == "binding" and linkage.draft_kind(w, e[("calc", "core")]) == "c-abi"
    assert gaps.gaps(w) == []
    sym = linkage.surface(w, e[("app", "calc")], symbols=True)
    assert {"Calc::add", "Calc::Name", "Calc::Calc"} <= {q for s in sym for q in s.get("qualified", [])}
    from tak.boundary import linksurface
    assert linksurface.boundary(w).kind == "c-abi"                # the nm net and layouts stay c-abi's


def test_symbols_of_object_files(ws, tmp_path):
    """A mangled symbol is C++'s, by its readable name; a plain one C's (the old build's nm net)."""
    if not shutil.which("c++filt"):
        pytest.skip("no c++filt")
    w = calc_repo(ws, tmp_path, binding=True)
    assert linkage.of_symbol(w, "_ZN4calc4Calc3addEl") == "cpp" and linkage.of_symbol(w, "parse_expr") == "c"
    assert linkage.pretty(w, ["_ZNK4calc4Calc4NameB5cxx11Ev"]) == {"_ZNK4calc4Calc4NameB5cxx11Ev": "calc::Calc::Name"}
    assert linkage.symbol_entries(w, ["_ZN4calc4Calc3addEl", "parse_expr"], link=True) == [
        {"name": "add", "qualified": ["calc::Calc::add"], "linkage": ["cpp"], "link": True},
        {"name": "parse_expr", "link": True}]
    assert linkage.covers({"calc::Calc::add"}, "Calc::add") and not linkage.covers({"calc::Calc::add"}, "Calc::ad")
    assert linkage.edge_kind(w, {"cpp"}, {"cpp"}) == "binding" and linkage.edge_kind(w, {"c"}, {"c"}) == "c-abi"
    assert linkage.edge_kind(w, {"c"}, {"cpp"}) == "unknown"     # C code cannot call a C++ class


def one_module_with_suites(ws, tmp_path, binding: bool) -> Workspace:
    """One module (C and C++) with two kept suites: a C one that calls parse_expr, a C++ one that uses Calc."""
    from tak.run import srclock
    profiles(tmp_path, binding)
    srclock.unlock(ws)
    for f, text in {"cpp/calc.h": CALC_H, "cpp/calc.cpp": CALC_CPP,
                    "cpptests/t.cpp": '#include "../cpp/calc.h"\n#include "../src/parser.h"\nint main() { '
                                      'calc::Calc c(2); int e; parse_expr("1", &e); return (int)c.add(1); }\n',
                    "ctests/t.c": '#include "../src/parser.h"\nint main(void) { int e; parse_expr("1", &e); }\n'}.items():
        (ws.source / f).parent.mkdir(exist_ok=True)
        (ws.source / f).write_text(text)
    w = Workspace(ws.root)
    graph = next((w.source_docs / "temp" / "dependency_graphs").glob("*.json"))
    g = {k: {**v, "component_type": "struct" if k.endswith(("::Node", "::Token")) else "function"}
         for k, v in json.loads(graph.read_text()).items()}
    for k, t in (("cpp/calc.h::Calc", "class"), ("cpp/calc.cpp::Calc.add", "method"),
                 ("cpp/calc.cpp::Calc.Calc", "method"), ("cpp/calc.cpp::Calc.Name", "method")):
        g[k] = {"id": k, "name": k.rsplit(".", 1)[-1].rsplit("::", 1)[-1], "relative_path": k.partition("::")[0],
                "depends_on": [], "component_type": t}
    write_json(graph, g)
    analysis(w, [{"path": "src/", "role": "migrate"}, {"path": "cpp/", "role": "migrate"},
                 {"path": "tests/", "role": "test"}, {"path": "ctests/", "role": "test"},
                 {"path": "cpptests/", "role": "test"}, {"path": "Makefile", "role": "build"}],
             [{"path": "ctests/", "lang": "c", "drives": "api", "strategy": "keep", "runner": ["cc"], "reason": "r",
               "confidence": "high"},
              {"path": "cpptests/", "lang": "cpp", "drives": "api", "strategy": "keep", "runner": ["c++"],
               "reason": "r", "confidence": "high"}])
    return w


def test_a_kept_suite_gets_its_kind_from_the_names_it_uses(ws, tmp_path):
    """inih's examples/ (C++) use INIReader and ini_parse, its tests/ (C) only ini_parse: one kind per suite, by
    the names, not one per language (the first kind in name order)."""
    from tak.boundary.callers import kept_caller_kinds, kept_callers
    w = one_module_with_suites(ws, tmp_path, binding=True)
    got = {e["kept_suite"]: e for e in kept_callers(w)}
    assert got["ctests/"]["kind"] == "c-abi" and [x["name"] for x in got["ctests/"]["surface"]] == ["parse_expr"]
    cs = got["cpptests/"]
    assert cs["kind"] == "binding"
    assert {q for x in cs["surface"] for q in x.get("qualified", [])} == {"Calc::add", "Calc::Calc"}  # not Name
    assert {"parse_expr", "Calc"} <= {x["name"] for x in cs["surface"]}
    assert kept_caller_kinds(w) == {"c-abi", "binding"}


def test_with_hints_off_a_root_plan_without_exports_is_not_refused(ws, monkeypatch, tmp_path):
    """With hints disabled, missing lexical rules produce no kept-suite names and no export advice."""
    from tak.boundary.callers import kept_callers
    from tak.boundary.exportlayer import advice
    from tak.run import hints
    from tak.source.analyze import names
    from tak.units import testuse
    w = one_module_with_suites(ws, tmp_path, binding=True)
    for lang in ("c", "cpp"):
        monkeypatch.setitem(names.name_rules(w)["rules"][lang], "lexical", lexical.NONE)
    testuse._OCC.clear()
    assert all(e["surface"] == [] for e in kept_callers(w) if e.get("kept_suite"))
    monkeypatch.setattr(hints, "off", lambda ws: True)
    assert advice(w, {}) == []
    ok = {"exports": [{"name": "parse_expr", "file": "src/ffi/mod.rs"}], "owned_files": ["src/ffi/mod.rs"]}
    assert not any("exports miss" in e for e in advice(w, ok))


def test_without_a_card_for_the_cpp_suite_the_boundary_designer_chooses(ws, tmp_path):
    """Let the boundary designer choose a custom layer when no profile card supports the kept suite."""
    w = one_module_with_suites(ws, tmp_path, binding=False)
    from tak.boundary.callers import kept_callers
    from tak.phases.table import brief
    assert {e["kept_suite"]: e["kind"] for e in kept_callers(w)} == {"ctests/": "c-abi", "cpptests/": "unknown"}
    w.set_phase("plan")
    a = nxt(w)
    assert a["action"] == "workflow" and "boundary-designer" in Path(a["script_path"]).read_text()
    b = brief(w, "boundary", "root")
    assert "Calc::add" in b and "no card of the kit carries its names" in b


def test_the_binding_export_check_reads_cpp_names_of_a_static_library(ws, tmp_path):
    """nm -C of the crate's library: a member by its class and name, GCC's ABI tag left out; a member the callers
    use and the library lacks is named."""
    import subprocess
    if not (shutil.which("c++") and shutil.which("nm") and shutil.which("ar")):
        pytest.skip("no c++, nm or ar")
    from tak.boundary import exportlayer
    from tak.profiles.cards import load_boundary
    one_module_with_suites(ws, tmp_path, binding=True)       # the binding profile
    (tmp_path / "f.cc").write_text('#include <string>\nnamespace calc { struct Calc { Calc(int); std::string Name() '
                                   'const; long add(long); int b; };\nCalc::Calc(int x) : b(x) {}\n'
                                   'std::string Calc::Name() const { return "c"; }\n}\nextern "C" int calc_v(void) '
                                   '{ return 1; }\n')
    subprocess.run(["c++", "-c", "-o", str(tmp_path / "f.o"), str(tmp_path / "f.cc")], check=True)
    subprocess.run(["ar", "rcs", str(tmp_path / "libcalc.a"), str(tmp_path / "f.o")], check=True)
    names, err = exportlayer._export_check(load_boundary("binding"), tmp_path / "libcalc.a")
    assert not err and {"calc::Calc::Calc", "calc::Calc::Name", "calc_v"} <= names
    assert not linkage.covers(names, "Calc::add") and linkage.covers(names, "Calc::Name")


def test_cpp_build_errors_name_what_the_crate_must_export(ws, tmp_path):
    from tak.boundary import exportlayer
    w = one_module_with_suites(ws, tmp_path, binding=True)
    text = ("main.cpp:(.text+0x1f): undefined reference to `calc::Calc::add(long)'\n"
            "ld.lld: error: undefined symbol: calc::Calc::Name[abi:cxx11]() const\n"
            "t.cpp:3:7: error: \u2018class calc::Calc\u2019 has no member named \u2018sub\u2019\n"
            "t.cpp:4:7: error: no member named 'mul' in 'calc::Calc'\n"
            "x.c:(.text+0x5): undefined reference to `parse_expr'\n")
    assert exportlayer.missing_exports(w, text) == ["calc::Calc::Name", "calc::Calc::add", "calc::Calc::mul",
                                                "calc::Calc::sub", "parse_expr"]


def test_the_headers_with_cpp_names_get_a_facade_tak_copies_into_the_callers_builds(ws, tmp_path):
    """cpp/calc.h declares the class the C++ suite uses: a facade replaces it; src/parser.h only declares C
    functions: it stays as it is. The plan must export the members by class and own the facade."""
    from tak.boundary import exportlayer
    from tak.boundary.exportlayer import advice
    from tak.phases.modules import hybrid
    from tak.phases.table import brief
    w = one_module_with_suites(ws, tmp_path, binding=True)
    assert exportlayer.facade_headers(w) == {"cpp/calc.h": "src/ffi/include/cpp/calc.h"}
    assert "write src/ffi/include/cpp/calc.h" in exportlayer.facade_problems(w)[0]
    (why,) = advice(w, {})                                      # no exports: one line of advice, what they serve
    assert 'ROOT lists no "exports"' in why and "Calc::add" in why and "src/ffi/include/cpp/calc.h" in why
    errs = advice(w, {"exports": [{"name": "parse_expr", "file": "src/ffi/mod.rs"}],
                             "owned_files": ["src/ffi/mod.rs"]})       # advice: the shape is right
    assert any("exports miss" in e and "Calc::add" in e and "Class::name" in e for e in errs)
    assert any("facade headers" in e and "src/ffi/include/cpp/calc.h" in e for e in errs)
    ok = {"exports": [{"name": n, "file": f} for n, f in (("parse_expr", "src/ffi/mod.rs"),
                                                          ("calc::Calc::add", "src/ffi/include/cpp/calc.h"),
                                                          ("Calc::Calc", "src/ffi/include/cpp/calc.h"))],
          "owned_files": ["src/ffi/mod.rs", "src/ffi/include/cpp/calc.h"]}
    assert advice(w, ok) == []
    (w.target / "src/ffi/include/cpp").mkdir(parents=True)
    (w.target / "src/ffi/include/cpp/calc.h").write_text("// the facade\n")
    assert exportlayer.facade_problems(w) == []
    copy = tmp_path / "copy"
    shutil.copytree(w.source, copy)
    assert exportlayer.sync_facades(w, copy) == ["cpp/calc.h"]
    assert (copy / "cpp/calc.h").read_text() == "// the facade\n" and (copy / "src/parser.h").read_text() == \
        (w.source / "src/parser.h").read_text()
    assert "cxx" in {c for b in hybrid.boundaries(w) for c in b.crates}
    b = brief(w, "plan", "ROOT")
    assert "Facade headers" in b and "`cpp/calc.h` -> `src/ffi/include/cpp/calc.h`" in b and "Calc::add" in b


def test_the_kits_boundary_profiles_load():
    from tak.profiles import cards
    profiles_at(ROOT / "profiles")
    kinds = {k: cards.load_boundary(k, "rust") for k in cards.boundary_kinds()}
    assert kinds["c-abi"].linkages == ["c"] and kinds["binding"].linkages == ["cpp", "c"]
    assert kinds["binding"].facade_dir and kinds["binding"].rules.exists() and kinds["binding"].hybrid.exists()
    c = kinds["c-abi"]                     # what a delivered library may take besides the old one's
    c.library_imports.format(artifact="A")
    assert c.library_imports_runtime and all(v for v in c.library_imports_groups.values())
    assert not [p for v in c.library_imports_groups.values() for p in v if p in c.library_imports_runtime]
