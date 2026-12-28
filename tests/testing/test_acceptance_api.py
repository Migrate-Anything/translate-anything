"""Acceptance of a library's API from the source repo itself (no downstream repo): kind `both`, acceptance.mining=false,
the acc.api.<n> units, and a snippet's target side that is its own source file linked to the target's export layer."""

import dataclasses
import functools
import subprocess

import pytest
from conftest import configure
from helpers import flow
from helpers.acceptance import plan_calc
from helpers.flow import INT, plan, tak
from helpers.measure import in_place, the_builder

from tak.core.util import read_json, write_json
from tak.phases.measure import measure
from tak.phases.table import brief
from tak.run import srclock
from tak.source import moduletree
from tak.testing import acceptance

nxt = functools.partial(flow.nxt, place=False, rows=False)     # `tak next`, the job of either route as it is


def todo(ws) -> list[str]:
    """The parts of the measure the agent that builds it still has to build."""
    return [p.key for p in measure.todo(ws, "tests")]


def set_acc(ws, **kw):
    configure(ws, acceptance={**ws.config["acceptance"], **kw})


def first_batch(ws):
    """The tests phase sends the one agent that builds the measure; every part is in place but the acceptance
    cases, which the test writes as that agent."""
    a = nxt(ws)
    the_builder(a)
    in_place(ws, but=("acc.",))
    assert todo(ws) == ["acc.features"]
    return a


def no_mining(monkeypatch):
    def boom(ws):
        raise AssertionError("downstream repos must not be searched")
    monkeypatch.setattr(acceptance.mining, "mine", boom)


def snippet(ws, cid, unit, mods, **kw):
    fx = acceptance.base.acc_dir(ws) / "fixtures" / cid
    fx.mkdir(parents=True, exist_ok=True)
    (fx / "use.c").write_text(kw.pop("code", f'#include <stdio.h>\nint main(void) {{ puts("{cid}"); return 0; }}\n'))
    case = {"id": cid, "unit": unit, "task": f"use {mods}", "kind": "snippet", "source_snippet": f"fixtures/{cid}/use.c",
            "covers": {"modules": mods}, "judge": {"mode": "exact"}, **kw}
    write_json(acceptance.base.cases_dir(ws) / f"{cid}.json", case)


def test_both_without_mining_writes_feature_and_api_cases(ws, monkeypatch):
    """Create both CLI and API acceptance units without downstream mining when network research is disabled."""
    root = str(ws.root)
    no_mining(monkeypatch)
    set_acc(ws, kind="both", mining=False, api_batch=2)
    plan_calc(ws)
    ws.set_phase("testfix")
    first_batch(ws)
    b = brief(ws, "tests", "acc.features")
    assert "acceptance.kind=both" in b and "`package` is not needed" in b and "features" in b
    write_json(acceptance.base.features_path(ws), {"kind": "app", "features": [{"id": "eval", "title": "x",
                                                                                "group": "calc"}], "backends": []})
    assert tak("verify", "acceptance", "acc.features", "--ws", root) == 1           # the config says both
    write_json(acceptance.base.features_path(ws), {
        "kind": "both", "api_features_none_reason": "a test of something else", "reason": "README: run calc, or link libcalc and call eval_node",
        "modules": ["Evaluator", "Lexer", "Parser"],
        "features": [{"id": "eval", "title": "evaluate an expression", "group": "calc"}], "backends": []})
    assert tak("verify", "acceptance", "acc.features", "--ws", root) == 0           # no package: no mining
    api = acceptance.base.api_units(ws)
    assert api == {"acc.api.Lexer": ["Lexer", "Parser"], "acc.api.Evaluator": ["Evaluator"]}   # siblings together
    assert todo(ws) == ["acc.calc", *api, measure.RECORD]        # 1 feature group + 2 groups of API modules
    b = brief(ws, "tests", "acc.api.Lexer")
    assert "`Lexer`, `Parser`" in b and "do not copy their checks" in b and "src/lexer.h" in b
    assert "tests/test_eval.c" in b                                                 # read for how calls are made
    # ---------------- each module aimed at: a case, or a reason
    assert tak("verify", "acceptance", "acc.api.Lexer", "--ws", root) == 1
    errs = ws.receipt("tests", "acc.api.Lexer")["errors"]
    assert any("module 'Lexer' has no case" in e for e in errs) and any("'Parser'" in e for e in errs)
    snippet(ws, "lex", "acc.api.Lexer", ["Lexer"], target_snippet="calc/examples/acc_lex.rs")
    (ws.target / "calc/examples").mkdir(parents=True, exist_ok=True)
    (ws.target / "calc/examples/acc_lex.rs").write_text("fn main() {}\n")
    write_json(acceptance.base.api_notes_path(ws, "acc.api.Lexer"), {"Parser": "only reached through Lexer's tokens"})
    assert tak("verify", "acceptance", "acc.api.Lexer", "--ws", root) == 0
    snippet(ws, "ev", "acc.api.Evaluator", ["Evaluator"], target_snippet="calc/examples/acc_lex.rs")
    assert tak("verify", "acceptance", "acc.api.Evaluator", "--ws", root) == 0
    assert todo(ws) == ["acc.calc", measure.RECORD]                                  # no search for repos is a part
    assert not (acceptance.base.mined_dir(ws) / "status.json").exists()


def test_library_without_mining(ws, monkeypatch):
    no_mining(monkeypatch)
    set_acc(ws, kind="library", mining=False)
    plan_calc(ws)
    ws.set_phase("testfix")
    first_batch(ws)
    write_json(acceptance.base.features_path(ws), {"kind": "library", "api_features_none_reason": "a test of something else", "reason": "the API is documented",
                                                   "modules": ["Evaluator", "Parser"]})
    assert acceptance.checks.verify_features(ws)["ok"]
    assert set(acceptance.base.api_units(ws)) == {"acc.api.Parser", "acc.api.Evaluator"}
    assert todo(ws) == [*acceptance.base.api_units(ws), measure.RECORD]


def test_a_package_named_only_in_the_build_file_of_a_drafted_language_is_found(ws, monkeypatch):
    """The package's name may stand in a build file alone. Which files are build files is each language's profile's
    to say, the run's drafted ones too: the check read the kit's profiles only, and refused the name."""
    no_mining(monkeypatch)
    set_acc(ws, kind="library", mining=False)
    plan_calc(ws)
    ws.set_phase("testfix")
    first_batch(ws)
    srclock.unlock(ws)
    (ws.source / "calc.zzbuild").write_text('package "zzpkg"\n')
    write_json(acceptance.base.features_path(ws), {"kind": "library", "api_features_none_reason": "a test of something else", "reason": "the API is documented",
                                                   "package": "zzpkg", "modules": ["Evaluator", "Parser"]})
    r = acceptance.checks.verify_features(ws)
    assert r["errors"] == ['library: "package": no file, directory or build file in the source is named "zzpkg"']
    d = ws.drafts / "langs" / "zzlang"
    d.mkdir(parents=True)
    (d / "lang.toml").write_text('[source]\nlang = "zzlang"\nexts = [".zzl"]\nbuild_files = ["*.zzbuild"]\n')
    assert acceptance.checks.verify_features(ws)["ok"]


def test_a_search_for_repos_that_failed_is_the_builders_to_skip(ws, capsys):
    """Mining is on and the search fails (no network): the command says how to go on without it, and once the agent
    that builds the measure skipped it the API cases come from the source repo itself. No rule skips it for the
    agent and the run does not stop for a person."""
    set_acc(ws, kind="library", mining=True)
    plan_calc(ws)
    ws.set_phase("testfix")
    first_batch(ws)
    write_json(acceptance.base.features_path(ws), {"kind": "library", "api_features_none_reason": "a test of something else", "reason": "x", "package": "eval",
                                                   "modules": ["Evaluator"]})
    assert acceptance.checks.verify_features(ws)["ok"]
    assert todo(ws) == [measure.MINE, measure.RECORD]                                # mining on: searched first
    prof = ws.profile
    bad = dataclasses.replace(prof, source=dataclasses.replace(prof.source, dependents="false"))
    type(ws).profile, old = property(lambda self: bad), type(ws).profile
    try:
        capsys.readouterr()
        assert tak("acceptance", "mine", "--ws", str(ws.root)) == 1
    finally:
        type(ws).profile = old
    out = capsys.readouterr().out
    assert "tak acceptance skip mining --reason" in out
    assert tak("acceptance", "skip", "mining", "--reason", "no network here", "--ws", str(ws.root)) == 0
    assert todo(ws) == ["acc.api.Evaluator", measure.RECORD]
    assert not acceptance.checks.waiting_for_human(ws)


def _cc(*args):
    subprocess.run(["cc", *map(str, args)], check=True, capture_output=True)


def _lib(d, name, code):
    """A static library of C code, as a build would make it."""
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{name}.c").write_text(code)
    _cc("-c", "-o", d / f"{name}.o", d / f"{name}.c")
    subprocess.run(["ar", "rcs", str(d / f"lib{name}.a"), str(d / f"{name}.o")], check=True)
    return d / f"lib{name}.a"


@pytest.mark.skipif(subprocess.run(["sh", "-c", "command -v cc && command -v ar"], capture_output=True, check=False).returncode,
                    reason="needs cc and ar")
def test_c_snippet_runs_unchanged_on_the_targets_export_layer(ws, tmp_path, monkeypatch):
    """A one-module C repo whose plan has an export layer (c-abi): an API case's target side is the very C file
    that ran on the old library, built on the target's static library. A name the layer does not export yet goes
    to the layer's unit."""
    root = str(ws.root)
    monkeypatch.delenv("CARGO_TARGET_DIR", raising=False)
    prof = ws.profile
    good = dataclasses.replace(prof, source=dataclasses.replace(prof.source, probe_run="cc -o {tmp}/probe {file} {flags} && {tmp}/probe"),
                               target=dataclasses.replace(prof.target, build="true"))
    monkeypatch.setattr(type(ws), "profile", property(lambda self: good))
    set_acc(ws, kind="library", mining=False)
    plan_calc(ws)
    snippet(ws, "early", "acc.api.Evaluator", ["Evaluator"], target_flags="-lm")
    assert acceptance.base.api_boundary(ws) is None                                 # no export layer in the plan
    assert any("needs an export layer" in e for e in acceptance.checks.validate_case(ws, read_json(
        acceptance.base.cases_dir(ws) / "early.json")))
    (acceptance.base.cases_dir(ws) / "early.json").unlink()
    from tak.boundary import design
    write_json(design.answer_path(ws), {"groups": [{"callers": ["the kept test suite tests/"], "way": "c-abi",
                                                    "layer_files": ["calc/src/ffi/mod.rs"]}]})
    assert acceptance.base.api_boundary(ws).kind == "c-abi"     # no exports (advice): the layer files say it
    design.answer_path(ws).unlink()
    plan(ws, "ROOT", {"target_module": "", "integration_files": INT["ROOT"],
                      "exports": [{"name": "add", "file": "calc/src/eval.rs"}]})
    assert acceptance.base.api_boundary(ws).kind == "c-abi"
    ws.set_phase("testfix")
    first_batch(ws)
    write_json(acceptance.base.features_path(ws), {"kind": "library", "api_features_none_reason": "a test of something else", "reason": "x", "modules": ["Evaluator"]})
    assert acceptance.checks.verify_features(ws)["ok"]
    assert "write `target_flags`" in brief(ws, "tests", "acc.api.Evaluator")
    old = _lib(tmp_path / "old", "calc", "int add(int a, int b) { return a + b; }\nint mul(int a, int b) { return a * b; }\n")
    new = _lib(ws.target / "target" / "release", "calc", "int add(int a, int b) { return b + a; }\n")
    assert new.is_file()
    use = '#include <stdio.h>\nint add(int, int);\nint main(void) { printf("%d\\n", add(2, 3)); return 0; }\n'
    write_json(acceptance.base.api_notes_path(ws, "acc.api.Evaluator"), {"#threads": "plain values, no objects"})
    snippet(ws, "add", "acc.api.Evaluator", ["Evaluator"], code=use, flags=str(old),
            target_flags="{target_dir}/release/nope.a")
    assert tak("verify", "acceptance", "acc.api.Evaluator", "--ws", root) == 1     # its flags do not build
    assert "does not build on the target's library" in ws.receipt("tests", "acc.api.Evaluator")["errors"][0]
    snippet(ws, "add", "acc.api.Evaluator", ["Evaluator"], code=use, flags=str(old),
            target_flags="{target_dir}/release/libcalc.a")
    mul = use.replace("add", "mul")
    snippet(ws, "mul", "acc.api.Evaluator", ["Evaluator"], code=mul, flags=str(old),
            target_flags="{target_dir}/release/libcalc.a")
    assert tak("verify", "acceptance", "acc.api.Evaluator", "--ws", root) == 0     # `mul` not exported yet: not the case's
    assert acceptance.run.record(ws)["usable"] == 2
    assert read_json(acceptance.base.expected_path(ws, "mul"))["stdout"] == "6\n"
    res = acceptance.run.run_cases(ws, 0)["cases"]
    assert res["add"]["status"] == "pass" and res["mul"]["status"] == "fail"
    item = next(i for i in acceptance.judge.failures(ws, 0) if i["case"] == "mul")
    assert item["candidates"][0] == {"unit": "Evaluator", "score": 1.0, "exports": ["mul"]}
    assert "does not export mul" in item["detail"]


OLD = """#include <stdlib.h>
#include <string.h>
typedef struct node { int type; char *text; char *buf; } node;
node *node_new(int t) { node *n = malloc(sizeof *n); n->type = t; n->text = strdup("hi"); n->buf = malloc(64);
                        return n; }
int node_type(node *n) { return n->type; }
const char *node_text(node *n) { return n->text; }
void node_free(node *n) { free(n->buf); free(n->text); free(n); }
"""
LEAKS = OLD.replace("free(n->buf); ", "")                              # never frees what the object owns
PER_THREAD = """#include <stdlib.h>
#include <string.h>
typedef struct node { int type; char *text; } node;
static __thread node *reg[16];
static __thread long nreg;
node *node_new(int t) { node *n = malloc(sizeof *n); n->type = t; n->text = strdup("hi"); reg[nreg++] = n;
                        return (node *)nreg; }
static node *look(node *h) { long i = (long)h; return i > 0 && i <= nreg ? reg[i - 1] : 0; }
int node_type(node *h) { node *n = look(h); return n ? n->type : 0; }
const char *node_text(node *h) { node *n = look(h); return n ? n->text : "(null)"; }
void node_free(node *h) { node *n = look(h); if (n) { free(n->text); free(n); } }
"""
HEAD = '#include <stdio.h>\ntypedef struct node node;\nnode *node_new(int); int node_type(node *); ' \
       'const char *node_text(node *); void node_free(node *);\n'
ONE = HEAD + 'int main(void) { node *n = node_new(1); printf("%d %s\\n", node_type(n), node_text(n)); ' \
             'node_free(n); return 0; }\n'
TWO = HEAD + '#include <pthread.h>\nstatic node *g;\nstatic void *mk(void *a) { g = node_new(2); return 0; }\n' \
             'int main(void) { pthread_t t; pthread_create(&t, 0, mk, 0); pthread_join(t, 0);\n' \
             '  printf("%d %s\\n", node_type(g), node_text(g)); node_free(g); return 0; }\n'


def _sanitizer_works():
    r = subprocess.run("d=$(mktemp -d) && echo 'int main(void){return 0;}' > $d/a.c && "
                       "cc -fsanitize=address -o $d/a $d/a.c && $d/a; s=$?; rm -rf $d; exit $s", shell=True,
                       capture_output=True, check=False)
    return r.returncode == 0


@pytest.mark.skipif(not _sanitizer_works(), reason="needs cc with AddressSanitizer")
def test_linked_cases_run_under_the_memory_checker_and_in_two_threads(ws, tmp_path, monkeypatch):
    """an API case linked to the export layer runs again under the boundary's memory checker, on the old
    library and on the target. A target that never frees what it handed C fails at step "memory" and goes to the
    layer's unit; one that looks C's pointers up per thread fails the two-thread case each acc.api unit writes (no
    such case, or one that starts no thread, is advice in the receipt, not an error); a
    leak the old library has too is not the target's; no checker on this machine: not run, not failed."""
    from tak.testing.acceptance.report import memory_threads_lines
    root = str(ws.root)
    monkeypatch.delenv("CARGO_TARGET_DIR", raising=False)
    prof = ws.profile
    good = dataclasses.replace(prof, source=dataclasses.replace(prof.source, probe_run="cc -o {tmp}/probe {file} {flags} && {tmp}/probe"),
                               target=dataclasses.replace(prof.target, build="true"))
    monkeypatch.setattr(type(ws), "profile", property(lambda self: good))
    set_acc(ws, kind="library", mining=False)
    plan_calc(ws)
    plan(ws, "ROOT", {"target_module": "", "integration_files": INT["ROOT"],
                      "exports": [{"name": "node_new", "file": "calc/src/eval.rs"}]})
    ws.set_phase("testfix")
    first_batch(ws)
    write_json(acceptance.base.features_path(ws), {"kind": "library", "api_features_none_reason": "a test of something else", "reason": "x", "modules": ["Evaluator"]})
    assert acceptance.checks.verify_features(ws)["ok"]
    assert '"threads": true' in brief(ws, "tests", "acc.api.Evaluator")
    old = _lib(tmp_path / "old", "calc", OLD)
    old_leaks = _lib(tmp_path / "oldleaks", "calc", LEAKS)
    rel = ws.target / "target" / "release"
    _lib(rel, "calc", OLD)                                                           # a right target
    lib = "{target_dir}/release/libcalc.a"
    snippet(ws, "one", "acc.api.Evaluator", ["Evaluator"], code=ONE, flags=str(old), target_flags=lib)
    snippet(ws, "oldleak", "acc.api.Evaluator", ["Evaluator"], code=ONE, flags=str(old_leaks), target_flags=lib)
    def threads_lint():
        return [x["text"] for x in ws.receipt("tests", "acc.api.Evaluator").get("lint") or []
                if x.get("check") == "acc.threads"]
    assert tak("verify", "acceptance", "acc.api.Evaluator", "--ws", root) == 0     # advice, not an error
    assert "no two-thread case" in threads_lint()[0]
    snippet(ws, "thr", "acc.api.Evaluator", ["Evaluator"], code=ONE, flags=f"{old} -pthread",
            target_flags=f"{lib} -pthread", threads=True)
    assert tak("verify", "acceptance", "acc.api.Evaluator", "--ws", root) == 0     # marked, but starts no thread
    assert "starts no thread" in threads_lint()[0]
    snippet(ws, "thr", "acc.api.Evaluator", ["Evaluator"], code=TWO, flags=f"{old} -pthread",
            target_flags=f"{lib} -pthread", threads=True)
    assert tak("verify", "acceptance", "acc.api.Evaluator", "--ws", root) == 0
    assert not threads_lint()

    assert acceptance.run.record(ws)["usable"] == 3
    mem = {c: read_json(acceptance.base.expected_path(ws, c))["memory"] for c in ("one", "oldleak", "thr")}
    assert mem["one"] == mem["thr"] == {"clean": True}
    assert mem["oldleak"]["clean"] is False and "LeakSanitizer" in mem["oldleak"]["report"]

    res = acceptance.run.run_cases(ws, 0)["cases"]                                    # the right target
    assert {c: (x["status"], x.get("memory")) for c, x in res.items()} == {
        "one": ("pass", "clean"), "thr": ("pass", "clean"), "oldleak": ("pass", "old library not clean")}

    _lib(rel, "calc", LEAKS)                                                         # same output, leaks
    res = acceptance.run.run_cases(ws, 1)["cases"]
    assert res["one"]["status"] == "fail" and res["one"]["step"] == "memory"
    assert "LeakSanitizer" in res["one"]["reason"] and "node_new" in res["one"]["reason"]   # with the stack
    assert res["oldleak"]["status"] == "pass"
    item = next(i for i in acceptance.judge.failures(ws, 1) if i["case"] == "one")
    assert item["candidates"][0] == {"unit": "Evaluator", "score": 1.0, "memory": True}
    assert "one.memory.json" in item["detail"]
    lines = "\n".join(memory_threads_lines(ws, acceptance.judge.final(ws, 1), {c["id"]: c for c in acceptance.base.load_cases(ws)}))
    assert "0 clean, 2 with a leak" in lines and "1 not judged" in lines and "Two-thread cases" in lines

    _lib(rel, "calc", PER_THREAD)                                                    # C's pointers looked up per thread
    res = acceptance.run.run_cases(ws, 2)["cases"]
    assert res["one"]["status"] == "pass" and res["one"]["memory"] == "clean"
    assert res["thr"]["status"] == "fail" and res["thr"]["step"] == 2

    b = acceptance.base.api_boundary(ws)                                             # no checker on this machine
    monkeypatch.setattr(acceptance.run, "api_boundary",
                        lambda w: dataclasses.replace(b, snippet_sanitize="-fsanitize=no-such-checker"))
    _lib(rel, "calc", OLD)
    snippet(ws, "one", "acc.api.Evaluator", ["Evaluator"], code=ONE + "/* again */\n", flags=str(old), target_flags=lib)
    acceptance.run.record(ws)
    assert read_json(acceptance.base.expected_path(ws, "one"))["memory"]["clean"] is None
    res = acceptance.run.run_cases(ws, 3)["cases"]
    assert res["one"]["status"] == "pass" and res["one"]["memory"].startswith("not checked")


def test_report_shows_features_and_modules_for_both(ws):
    from tak.testing.acceptance.report import section
    set_acc(ws, kind="both", mining=False)
    plan_calc(ws)
    write_json(acceptance.base.features_path(ws), {
        "kind": "both", "api_features_none_reason": "a test of something else", "reason": "x", "modules": ["Evaluator", "Parser"],
        "features": [{"id": "eval", "title": "evaluate", "group": "calc"}], "backends": []})
    acceptance.base.api_units(ws)
    write_json(acceptance.base.api_notes_path(ws, "acc.api.Parser"), {"Parser": "internal only"})
    snippet(ws, "ev", "acc.api.Evaluator", ["Evaluator"])
    rep = "\n".join(section(ws))
    assert "a program and a library" in rep and "API cases written from the source repo itself" in rep
    assert "| feature | cases |" in rep and "| module | cases |" in rep and "| Evaluator | 1 |" in rep
    assert "- `Parser`: internal only" in rep and "- `eval`" in rep


@pytest.mark.skipif(subprocess.run(["sh", "-c", "command -v cc && command -v ar && command -v nm"],
                                   capture_output=True, check=False).returncode, reason="needs cc, ar and nm")
def test_each_public_function_is_called_through_the_export_layer(ws, tmp_path, monkeypatch):
    """Require a linked call or documented reason for every exported API function, attributed to its defining module."""
    from tak.testing.acceptance import calls
    from tak.testing.acceptance.report import calls_lines
    root = str(ws.root)
    monkeypatch.delenv("CARGO_TARGET_DIR", raising=False)
    prof = ws.profile
    good = dataclasses.replace(prof, source=dataclasses.replace(prof.source, probe_run="cc -o {tmp}/probe {file} {flags} && {tmp}/probe"),
                               target=dataclasses.replace(prof.target, build="true"))
    monkeypatch.setattr(type(ws), "profile", property(lambda self: good))
    set_acc(ws, kind="library", mining=False)
    plan_calc(ws)
    plan(ws, "ROOT", {"target_module": "", "integration_files": INT["ROOT"],
                      "exports": [{"name": "eval_node", "file": "calc/src/eval.rs"}]})
    ws.set_phase("testfix")
    first_batch(ws)
    write_json(acceptance.base.features_path(ws), {"kind": "library", "api_features_none_reason": "a test of something else", "reason": "x", "modules": ["Evaluator", "Parser"]})
    assert acceptance.checks.verify_features(ws)["ok"]
    assert not calls.active(ws) and calls.called(ws) == {}                           # no public API kept: as before
    configure(ws, public_api=["src/parser.h", "src/eval.h"])
    assert calls.active(ws)
    assert calls.owners(ws) == {"eval_node": "acc.api.Evaluator", "parse_expr": "acc.api.Parser",
                                "node_free": "acc.api.Parser"}                       # by the defining file
    assert "Not called by any case yet: `node_free`, `parse_expr`" in brief(ws, "tests", "acc.api.Parser")
    _lib(ws.target / "target" / "release", "calc", "int unrelated(void) { return 0; }\n")
    inc = f"-I{ws.source / 'src'}"
    lib = "{target_dir}/release/libcalc.a"
    for uid in ("acc.api.Evaluator", "acc.api.Parser"):
        write_json(acceptance.base.api_notes_path(ws, uid), {"#threads": "plain values"})
    snippet(ws, "ev", "acc.api.Evaluator", ["Evaluator"], flags=f"{inc} {ws.source / 'src' / 'main.c'}",
            target_flags=f"{inc} {lib}",              # Calls from extra linked source files do not count as calls made by the case.
            code='#include "eval.h"\nint main(void) { double d; return eval_node(0, &d); }\n')
    parse = '#include "parser.h"\n/* then node_free(n) */\nint main(void) { int e; return parse_expr("1", &e) == 0; }\n'
    snippet(ws, "pa", "acc.api.Parser", ["Parser"], flags=inc, target_flags=f"{inc} {lib}", code=parse)
    assert tak("verify", "acceptance", "acc.api.Evaluator", "--ws", root) == 0
    assert tak("verify", "acceptance", "acc.api.Parser", "--ws", root) == 1        # node_free: only in a comment
    err = ws.receipt("tests", "acc.api.Parser")["errors"][0]
    assert "['node_free']" in err and "does not count" in err
    assert "\n".join(calls_lines(ws)).startswith("Public API names called through the export layer: 2/3 (by API "
                                                  "cases 2, by kept test suites 0).\n\nCalled by no program:\n- `node_free`")
    write_json(acceptance.base.api_notes_path(ws, "acc.api.Parser"), {"#threads": "plain values",
                                                                      "node_free": "only frees"})
    assert tak("verify", "acceptance", "acc.api.Parser", "--ws", root) == 0         # a reason
    assert "- `node_free`: only frees" in calls_lines(ws)
    write_json(acceptance.base.api_notes_path(ws, "acc.api.Parser"), {"#threads": "plain values"})
    snippet(ws, "pa", "acc.api.Parser", ["Parser"], flags=inc, target_flags=f"{inc} {lib}",
            code=parse.replace("return parse_expr(\"1\", &e) == 0;", "node_free(parse_expr(\"1\", &e)); return 0;"))
    assert tak("verify", "acceptance", "acc.api.Parser", "--ws", root) == 0         # called (the case changed)
    assert calls_lines(ws)[0].startswith("Public API names called through the export layer: 3/3")
    assert set(read_json(calls.cache_path(ws))) == {"ev", "pa"}
    snippet(ws, "pa", "acc.api.Parser", ["Parser"], flags=inc + " -DBROKEN", target_flags=f"{inc} {lib}",
            code="#ifdef BROKEN\n#error no\n#endif\n" + parse)
    assert tak("verify", "acceptance", "acc.api.Parser", "--ws", root) == 1         # does not compile: not read
    assert "did not compile" in ws.receipt("tests", "acc.api.Parser")["errors"][0]


def test_the_api_modules_follow_the_plan_and_the_agent_may_group_them(ws):
    """the API modules of a library's cases are a draft from the plan's units (a parent that
    takes its children's files is one module), not the tree's leaves. The acc.features agent may name any module of
    the tree (one the plan does not translate is advice) and batch them its own way (`api_groups`)."""
    from helpers.flow import FILES

    from tak.core import checks
    from tak.units import plan as mplan
    root = str(ws.root)
    set_acc(ws, kind="library", mining=False, api_batch=2)
    plan_calc(ws)
    assert acceptance.base.modules(ws) == ["CLI", "Evaluator", "Lexer", "Parser"]
    tree = moduletree.tree(ws)
    lex, par = (sorted(mplan.subtree_files(ws, tree, n)) for n in ("Lexer", "Parser"))
    ef = read_json(ws.plan_json("Expression_Frontend"))
    plan(ws, "Expression_Frontend", {**ef,
                                     "units": [
        {"id": "Expression_Frontend__lex", "sources": lex, "owned_files": FILES["Lexer"]},
        {"id": "Expression_Frontend__parse", "sources": par, "owned_files": FILES["Parser"]}]})
    for n in ("Lexer", "Parser"):
        ws.plan_json(n).unlink()
    assert acceptance.base.modules(ws) == ["CLI", "Evaluator", "Expression_Frontend"]
    ws.set_phase("testfix")
    first_batch(ws)
    feats = {"kind": "library", "api_features_none_reason": "a test of something else", "reason": "README: link libcalc and call eval_node",
             "modules": ["Evaluator", "Lexer", "Nope"]}
    write_json(acceptance.base.features_path(ws), feats)
    assert tak("verify", "acceptance", "acc.features", "--ws", root) == 1       # a name the tree does not have
    assert "unknown modules ['Nope']" in ws.receipt("tests", "acc.features")["errors"][0]
    feats["modules"] = ["Evaluator", "Lexer", "Expression_Frontend"]
    write_json(acceptance.base.features_path(ws), {**feats, "api_groups": [["Evaluator"], ["Lexer"]]})
    assert tak("verify", "acceptance", "acc.features", "--ws", root) == 1       # every module in one group
    write_json(acceptance.base.features_path(ws), {**feats, "api_groups": [["Evaluator", "Lexer", "Expression_Frontend"]]})
    with checks.capture():
        assert tak("verify", "acceptance", "acc.features", "--ws", root) == 0
    rc = ws.receipt("tests", "acc.features")
    assert [x["check"] for x in rc["lint"]] == ["acc.module_name"] and "Lexer" in rc["lint"][0]["text"]
    assert acceptance.base.api_units(ws) == {"acc.api.Evaluator": ["Evaluator", "Lexer", "Expression_Frontend"]}


def test_a_library_lists_its_api_features_and_each_gets_a_case(ws, monkeypatch):
    """Count documented API behaviors per module, requiring a case or an explicit reason for each."""
    no_mining(monkeypatch)
    root = str(ws.root)
    set_acc(ws, kind="library", mining=False)
    plan_calc(ws)
    ws.set_phase("testfix")
    first_batch(ws)
    feats = {"kind": "library", "reason": "the API is documented", "modules": ["Evaluator", "Parser"]}
    write_json(acceptance.base.features_path(ws), feats)
    r = acceptance.checks.verify_features(ws)
    assert not r["ok"] and any("api_features_none_reason" in e for e in r["errors"])
    api = [{"id": "api-eval", "title": "evaluate a tree", "group": "eval", "surface": "api", "module": "Evaluator",
            "evidence": "README"},
           {"id": "api-eval-error", "title": "an error for a bad tree", "group": "eval", "surface": "api",
            "module": "Evaluator", "evidence": "README"},
           {"id": "api-parse", "title": "parse a text", "group": "parse", "surface": "api", "module": "Nope"}]
    write_json(acceptance.base.features_path(ws), {**feats, "features": api})
    r = acceptance.checks.verify_features(ws)
    assert r["errors"] == ["api feature 'api-parse': \"module\" 'Nope' is not a module of the source tree"]
    api[2]["module"] = "Parser"
    write_json(acceptance.base.features_path(ws), {**feats, "features": api})
    assert acceptance.checks.verify_features(ws)["ok"]
    assert acceptance.base.groups(ws) == {}                          # no app feature group unit for an API feature
    assert acceptance.base.feature_unit(ws, api[0]) == "acc.api.Evaluator"
    b = brief(ws, "tests", "acc.api.Evaluator")
    assert "- `api-eval`: evaluate a tree (README)" in b and "api-parse" not in b
    write_json(acceptance.base.api_notes_path(ws, "acc.api.Evaluator"), {"api-eval-error": "needs a broken tree"})
    snippet(ws, "ev", "acc.api.Evaluator", ["Evaluator"])
    errs, _ = acceptance.checks.coverage_problems(ws)
    assert any("API feature 'api-eval' (evaluate a tree) has no case" in e for e in errs)
    assert not any("api-eval-error" in e for e in errs)              # its reason is in the unit's notes
    assert any("API feature 'api-parse'" in e and "acc_api_parser" in e.lower().replace(".", "_") for e in errs)
    snippet(ws, "ev", "acc.api.Evaluator", ["Evaluator"], covers={"modules": ["Evaluator"], "features": ["api-eval"]})
    errs, details = acceptance.checks.coverage_problems(ws)
    assert not any("api-eval'" in e for e in errs) and details["api_features"] == 3
    assert tak("verify", "acceptance", "acc.coverage", "--ws", root) == 1     # api-parse is still left
