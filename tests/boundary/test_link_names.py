"""The names that cross between modules: the code's reading is a draft.
- an object of the old build is paired with its source file by what the compiler wrote in it (debug info), the
  name rules only where it wrote nothing;
- the old build's linker is the final word on an edge's functions and variables when it built both modules;
- an include the reading resolved only as "the one file of that name anywhere" is checked on the headers the old
  build compiled the file with;
- a split round may say a name of a link is no use of the called group's code (not_carried), with lines tak checks;
- the standard headers are the C and C++ profiles' own (stdlib), never another language's."""

import json
import re
import shutil
import subprocess

import pytest
from helpers.analyze import nxt, split_repo, units_of
from helpers.repo_tests import baseline, files_of_the_repo, three_modules

from tak.boundary import linkage
from tak.cli import main
from tak.core.util import read_json, write_json
from tak.phases.analyze import analysismd, gaps
from tak.run import modulesjson, trust
from tak.run.ws import ModuleWorkspace
from tak.source import analyze
from tak.source.analyze import keptbook


def built_copy(ws):
    """The kept suite's built source copy, as its baseline's source_build would leave it (files writable)."""
    built = keptbook.suite_dir(ws, keptbook.suites(ws)[0]) / "source"
    shutil.copytree(ws.source, built, ignore=shutil.ignore_patterns(".git"))
    for p in built.rglob("*"):
        p.chmod(0o755 if p.is_dir() else 0o644)
    return built


def cc(built, src: str, obj: str, *flags: str):
    (built / obj).parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["cc", *flags, "-c", "-o", obj, src], cwd=built, check=True)


@pytest.mark.skipif(not (shutil.which("cc") and shutil.which("llvm-dwarfdump")),
                    reason="reads the debug info of real objects: needs cc and llvm-dwarfdump")
def test_an_object_is_paired_by_the_source_its_debug_info_names(mws, monkeypatch):
    """Two util.c in two folders built in a build folder: the name rules tie and pair none, the debug info pairs
    each. A file the build wrote from a grammar (#line) is the grammar's; a copy of a module's file built in a test
    folder (lz4's tests/lz4.o) is that file's; an object with no -g keeps the old rules."""
    from tak.boundary import linksurface
    ws = mws
    three_modules(ws)
    built = built_copy(ws)
    for d in ("a", "b"):
        (built / "src" / d).mkdir(parents=True)
        (built / "src" / d / "util.c").write_text(f"int util_{d}(void) {{ return 1; }}\n")
        cc(built, f"src/{d}/util.c", f"build/obj_{d}/util.o", "-g")
    (built / "src/core/gram.y").write_text("%%\nexpr: ;\n")
    (built / "src/core/gram.tab.c").write_text('#line 1 "src/core/gram.y"\nint gram_parse(void) { return 0; }\n')
    cc(built, "src/core/gram.tab.c", "src/core/gram.tab.o", "-g")
    cc(built, "src/core/eval.c", "tests/eval_copy.o", "-g")
    cc(built, "src/core/lexer.c", "src/core/lexer.o")                     # no debug info
    objs = {str(o.relative_to(built)): o for o in linksurface.objects(built, linksurface.boundary(ws))}
    files_of_the_repo(monkeypatch, "src/a/util.c", "src/b/util.c", "src/core/gram.y")
    how: dict = {}
    got = linksurface.pair(ws, objs, how=how)
    assert got["build/obj_a/util.o"] == ["src/a/util.c"] and got["build/obj_b/util.o"] == ["src/b/util.c"]
    assert how["build/obj_a/util.o"] == {"by": "debug_info", "rules": []}            # the old rules tied
    assert got["src/core/gram.tab.o"] == ["src/core/gram.y"] and how["src/core/gram.tab.o"]["rules"] == []
    assert got["tests/eval_copy.o"] == ["src/core/eval.c"] and how["tests/eval_copy.o"]["rules"] == []
    assert got["src/core/lexer.o"] == ["src/core/lexer.c"] and how["src/core/lexer.o"] == {"by": "rules"}


def test_the_old_build_is_the_final_word_on_an_edge_s_symbols(mws):
    """cli -> core: the reading gave parse_expr, eval_node, node_free and lexer_init (only an #ifdef branch the old
    build left out calls it); a function made by a macro the reading never saw is linked. With both modules built,
    the edge's symbols are the linked ones: core must export made_by_macro, not lexer_init. Once cli has no object,
    the reading's names stay."""
    from tak.boundary import linksurface
    from tak.boundary.exportlayer import advice as export_advice
    ws = mws
    three_modules(ws)
    md = modulesjson.modules(ws)
    md["edges"][0]["surface"] = [{"name": n, "file": "src/core/parser.h"} for n in
                                 ("parse_expr", "node_free", "lexer_init")] + [
        {"name": "eval_node", "file": "src/core/eval.h"}, {"name": "Node", "file": "src/core/parser.h",
                                                           "kind": "type"}]
    write_json(modulesjson.modules_path(ws), md)
    baseline(ws, {"eval": ["tests/test_eval.c"], "cli": ["src/cli/main.c"]})
    built = built_copy(ws)
    (built / "src/core/eval.c").write_text((built / "src/core/eval.c").read_text()
                                           + "#define DEF(n) int n(void) { return 7; }\nDEF(made_by_macro)\n")
    main_c = (built / "src/cli/main.c").read_text()
    main_c = main_c.replace("int main(", "int made_by_macro(void);\n#ifdef NEVER\nvoid lexer_init(void *, const char *);"
                            "\nstatic void never(void) { lexer_init(0, 0); }\n#endif\nint main(", 1)
    main_c = main_c.replace("node_free(n);", "node_free(n); v += made_by_macro();", 1)
    (built / "src/cli/main.c").write_text(main_c)
    for c in ("src/core/eval.c", "src/core/lexer.c", "src/core/parser.c", "src/cli/main.c"):
        cc(built, c, c[:-2] + ".o", "-g")
    analysismd.link_surface(ws)
    e = next(x for x in linksurface.all_edges(ws) if (x["from"], x["to"]) == ("cli", "core"))
    assert e["link_names"] == ["made_by_macro"] and e["unlinked"] == ["lexer_init"]
    syms = {x["name"] for x in linkage.surface(ws, e, symbols=True)}
    assert syms == {"parse_expr", "eval_node", "node_free", "made_by_macro"}
    assert "Node" in {x["name"] for x in linkage.surface(ws, e)}       # a type: nm never sees one
    errs = export_advice(ModuleWorkspace(ws, "core"), {"exports": [{"name": "x", "file": "core/src/ffi/mod.rs"}],
                                                         "owned_files": ["core/src/ffi/mod.rs"]})
    assert any("made_by_macro" in x for x in errs) and not any("lexer_init" in x for x in errs)
    assert "1 functions and variables on 1 edges that the reading gave and the old build does not link" \
        in linksurface.edges_check(ws)
    # cli not built on this machine: its names are the reading's
    for o in (built / "src/cli").glob("*.o"):
        o.unlink()
    analysismd.link_surface(ws)
    e = next(x for x in linksurface.all_edges(ws) if (x["from"], x["to"]) == ("cli", "core"))
    assert "unlinked" not in e and "lexer_init" in {x["name"] for x in linkage.surface(ws, e, symbols=True)}
    assert "keep the reading's names" in linksurface.edges_check(ws)


@pytest.mark.skipif(not (shutil.which("cc") and shutil.which("llvm-dwarfdump")),
                    reason="reads the debug info of real objects: needs cc and llvm-dwarfdump")
def test_an_include_guessed_by_its_name_is_checked_on_the_old_build(mws):
    """src/cli/main.c includes "conf.h": the repo's one conf.h is src/util/conf.h, so the reading links cli to
    util; the old build compiled it with gen/conf.h, a header the build wrote (-Igen). The guess is booked and
    said; the split is not changed."""
    from tak.boundary import linksurface
    ws = mws
    src = ws.source
    for p in (src / "src", src / "src/cli"):
        p.chmod(0o755)
    (src / "src/util").mkdir(exist_ok=True)
    (src / "src/util/conf.h").write_text("typedef long conf_t;\n")
    (src / "src/cli/main.c").chmod(0o644)
    (src / "src/cli/main.c").write_text('#include "conf.h"\nconf_t conf_value = 0;\n' + (src / "src/cli/main.c").read_text())
    if (src / ".git").exists():
        subprocess.run(["git", "add", "-A"], cwd=src, check=True)
    three_modules(ws)
    assert analyze.links.scan_links(ws)
    assert {"file": "src/cli/main.c", "ref": "conf.h", "target": "src/util/conf.h"} in \
        read_json(analyze.links.links_path(ws))["guessed"]
    baseline(ws, {"eval": ["tests/test_eval.c"], "cli": ["src/cli/main.c"]})
    built = built_copy(ws)
    (built / "gen").mkdir()
    (built / "gen/conf.h").write_text("typedef int conf_t;\n")
    for c in ("src/core/eval.c", "src/core/lexer.c", "src/core/parser.c"):
        cc(built, c, c[:-2] + ".o", "-g")
    cc(built, "src/cli/main.c", "src/cli/main.o", "-g", "-Igen")
    idx = analysismd.link_surface(ws)
    g = idx["guesses"]
    assert g["checked"] >= 1 and [(w["file"], w["target"], w["built"]) for w in g["wrong"]] == [
        ("src/cli/main.c", "src/util/conf.h", ["gen/conf.h"])]
    assert "`src/cli/main.c`: `conf.h` is `gen/conf.h`, not `src/util/conf.h`" in linksurface.edges_check(ws)


PY_FILES = {
    "pkg/a/__init__.py": "",
    "pkg/a/core.py": "def a_one():\n    return 1\n" + "".join(f"\n\ndef a_pad{i}():\n    return {i}\n"
                                                             for i in range(12)),
    "pkg/b/__init__.py": "",
    "pkg/b/parse.py": "from pkg.a.core import a_one\n\n\ndef b_parse(s):\n    return a_one() + len(s)\n" + "".join(
        f"\n\ndef b_pad{i}():\n    return {i}\n" for i in range(12)),
}
PY_ROLES = {"entries": [{"path": "pkg/", "role": "migrate", "reason": "code", "confidence": "high"}]}
G = {"purpose": "p", "reason": "r", "confidence": "high"}


def test_a_split_round_leaves_out_a_name_the_link_does_not_carry(tmp_path):
    """A language with no linker to ask (the fake Python profile reads no declarations: every word of a file it
    includes counts): b -> a carries `a_one`, but also `def` and `return`. Deferred, the link is over a cap of 1
    (advice); the round says `def` and `return` are not carried, with lines of b's code: the link carries 1 name.
    tak checks each answer's link and lines (a short reason or a line without the name is advice), and the edge's
    surface leaves it out."""
    w = split_repo(tmp_path, PY_FILES, PY_ROLES, {"suites": []}, pair="fake-py-rust", budget=60)
    nxt(w)
    assert main(["analyze", "scan-links", "--ws", str(w.root)]) == 0
    bid = units_of(nxt(w))[0]["id"].split(".", 1)[1]
    parts = analyze.split.walk(w)["rounds"][bid]
    w.state["config"]["analyze"]["max_deferred_names"] = 1
    w.save()
    base = {"groups": [{"id": "a", "parts": [p for p in parts if "a/" in p], **G},
                       {"id": "b", "parts": [p for p in parts if "a/" not in p], **G}],
            "deferred": [{"from": "b", "to": "a", "reason": "b only calls a_one", "confidence": "medium"}]}
    assert analyze.links.crossing(w, {"a": base["groups"][0]["parts"], "b": base["groups"][1]["parts"]},
                                  [("b", "a")])[("b", "a")].keys() == {"a_one", "def", "return"}

    def line(word: str) -> str:
        n = next(i for i, x in enumerate((w.source / "pkg/b/parse.py").read_text().splitlines(), 1)
                 if re.search(rf"\b{word}\b", x))
        return f"pkg/b/parse.py:{n}"
    why = "a keyword of the language, not a name the module a defines"

    def verify(nc) -> list[str]:
        write_json(analyze.split.answer_path(w, bid), {**base, **({"not_carried": nc} if nc is not None else {})})
        main(["verify", "split", bid, "--ws", str(w.root)])
        return [str(x) for x in w.receipt("analyze", analyze.split.round_uid(bid))["errors"]]
    assert verify(None) == []                                # over the cap: advice of the round
    assert any("carry 3 names, over analyze.max_deferred_names (1)" in x["text"]
               for x in w.receipt("analyze", analyze.split.round_uid(bid))["lint"])
    # a name the draft does not give the link: nothing to take out, never an error (the draft is a hint), one line
    # of the warnings book
    errs = verify([{"from": "b", "to": "a", "name": "zzz", "why": why, "at": [line("def")]}])
    assert not any("not a name this link carries" in e for e in errs)
    assert any("split.not_carried_draft" in x["checks"] and x["action"] == "lint" for x in trust.lines(w))
    bad = [({"from": "b", "to": "a", "name": "def", "why": why, "at": ["pkg/a/core.py:1"]}, "[split.not_carried] ",
            "not a file of group b's code"),
           ({"from": "a", "to": "b", "name": "def", "why": why, "at": [line("def")]}, "[split.not_carried_shape]",
            "no link from group a to group b")]
    for item, check, msg in bad:
        errs = verify([item])
        assert any(e.startswith(check.strip()) and msg in e for e in errs), (item, errs)
    # a short reason, a line that does not hold the name: advice (lint), never an error; the name is left out
    for item, check, msg in [({"from": "b", "to": "a", "name": "def", "why": "kw", "at": [line("def")]},
                              "split.not_carried_form", '"why"'),
                             ({"from": "b", "to": "a", "name": "def", "why": why, "at": ["pkg/b/parse.py:1"]},
                              "cite.name", "`def` is not on line 1")]:
        verify([item])
        rc = w.receipt("analyze", analyze.split.round_uid(bid))
        assert any(x["check"] == check and msg in x["text"] for x in rc["lint"]), (item, rc.get("lint"))
        assert not any(check in str(e) for e in rc["errors"])
    good = [{"from": "b", "to": "a", "name": n, "why": why, "at": [line(n)]} for n in ("def", "return")]
    assert verify(good) == []
    r = w.receipt("analyze", analyze.split.round_uid(bid))
    assert r["deferred_names"] == 1 and r["not_carried"] == 2
    assert analysismd.end_split(w, force=True)["ok"]
    e = next(x for x in modulesjson.modules(w)["edges"] if (x["from"], x["to"]) == ("b", "a"))
    assert [x["name"] for x in e["surface"]] == ["a_one"] and set(e["not_carried"]) == {"def", "return"}
    assert "not_carried, left out" in analyze.base.md_path(w).read_text()


def test_a_split_repo_of_a_language_no_card_serves_has_no_gap_and_no_linkage(tmp_path):
    """A Python repo split in two: no boundary card names Python callers, which is no warning (the boundary-designer
    chooses the way; a card only adds checks); names.json holds no linker facts (Python has none); REPORT's edge
    row says the way and what checked it."""
    from tak.cli.report import reportmd
    w = split_repo(tmp_path, PY_FILES, PY_ROLES, {"suites": []}, pair="fake-py-rust", budget=60)
    nxt(w)
    assert main(["analyze", "scan-links", "--ws", str(w.root)]) == 0
    bid = units_of(nxt(w))[0]["id"].split(".", 1)[1]
    parts = analyze.split.walk(w)["rounds"][bid]
    write_json(analyze.split.answer_path(w, bid),
               {"groups": [{"id": "a", "parts": [p for p in parts if "a/" in p], **G},
                           {"id": "b", "parts": [p for p in parts if "a/" not in p], **G}]})
    assert main(["verify", "split", bid, "--ws", str(w.root)]) == 0
    assert analysismd.end_split(w, force=True)["ok"]
    names = json.loads(analyze.links.names_path(w).read_text())
    assert "linkage" not in names and "qualified" not in names
    assert [(e["from"], e["to"]) for e in modulesjson.modules(w)["edges"]] == [("b", "a")]
    assert not any("edge" in x for x in gaps.gaps(w))
    assert not any("edge" in str(x.get("errors")) for x in trust.lines(w))
    rows = [x for x in reportmd.edge_rows(w, modulesjson.modules(w)["edges"]) if x.startswith("| `b` → `a`")]
    assert rows == ["| `b` → `a` | none said | not built yet | —:  |"], rows


def test_standard_headers_are_the_c_profiles_own(tmp_path):
    """C's standard headers (stdio.h, signal.h ...) are the C and C++ profiles' stdlib, not a list every language
    reads: a file of another language that names `signal.h` names the repo's file of that name."""
    import tomllib
    from conftest import ROOT

    from tak.source.analyze.imports import Ref, Resolver
    c = tomllib.loads((ROOT / "profiles/langs/c/lang.toml").read_text())["source"]["stdlib"]
    cpp = tomllib.loads((ROOT / "profiles/langs/cpp/lang.toml").read_text())["source"]["stdlib"]
    assert {"stdio.h", "signal.h", "sys/types.h"} <= set(c) <= set(cpp) and "vector" in cpp
    idx = Resolver(["lib/signal.h", "src/main.x"])
    rule = {"lang": "x", "std": set(), "std_rx": None, "form": "path", "code": (".x",), "ifx": (), "names_from": []}
    assert idx.targets(Ref("signal.h", False, 0, 'load "signal.h"'), "src/main.x", (), rule) == ["lib/signal.h"]
    assert idx.guesses == {("src/main.x", "signal.h"): "lib/signal.h"}       # the one file of that name: a guess
    assert idx.targets(Ref("signal.h", True, 0, "#include <signal.h>"), "src/main.c", (), {**rule, "std": set(c)}) == []
    assert json.dumps(sorted(c))       # a list, not a set: the profile's own order
