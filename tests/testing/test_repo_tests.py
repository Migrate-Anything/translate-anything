"""Tests of a repo at the repo level: which module each kept-suite case tests, the
coverage of each module, the modules no case checked (no LLM)."""

from conftest import analysis, configure
from helpers.kept import ROLES
from helpers.repo_tests import (
    SUITE,
    baseline,
    files_of_the_repo,
    owners_table,
    three_modules,
)

from tak.boundary import casemap, design, linkage
from tak.core.util import read_json, write_json
from tak.phases.analyze import analysismd, gaps
from tak.run import modulesjson, sandbox
from tak.run.ws import ModuleWorkspace
from tak.source import analyze
from tak.source.analyze import keptbook
from tak.testing import kept, kepttarget, mixedbook, modcoverage
from tak.testing.diff import difftest
from tak.testing.translated import tests, testunits


def test_cases_go_to_the_module_that_holds_their_code(mws):
    ws = mws
    three_modules(ws)
    configure(ws, tests={"indirect_sample": 3})
    baseline(ws, {"eval": ["tests/test_eval.c"],             # tests/ holds no code: the root folder, core holds most
                  "cli": ["src/cli/main.c"],                 # a code file of cli
                  "both": ["src/cli/main.c", "src/core/eval.c", "src/core/lexer.c"],    # most files in core
                  "none": []})                               # no files: no module
    md = analysismd.render(ws).read_text()                      # the reviewer sees it before any baseline: files
    assert "| `core` | 1 | 0 |" in md and "| `util` | 0 (indirect cases only) | 0 |" in md
    cm = casemap.case_map(ws)
    assert {k: c["module"] for k, c in cm["cases"].items()} == {
        "tests:eval": "core", "tests:cli": "cli", "tests:both": "core", "tests:none": None}
    assert cm["by_module"]["core"] == {"own": ["tests:both", "tests:eval"], "indirect": []}
    ind = cm["by_module"]["util"]["indirect"]                # no own case: a fixed sample, its callers' cases first
    assert len(ind) == 3 and set(ind[:2]) == {"tests:both", "tests:eval"}
    assert casemap.case_map(ws)["by_module"]["util"]["indirect"] == ind        # the same sample every time
    # regression: the own cases of the done modules a module calls, directly or not
    assert casemap.module_cases(ws, "cli")["regression"] == []
    ws.state["modules_done"] = ["util", "core"]
    ws.save()
    assert casemap.module_cases(ws, "cli") == {"own": ["tests:cli"], "indirect": [], "callers": [],
                                              "regression": ["tests:both", "tests:eval"]}
    # a new modules.json: the map is made again
    m = modulesjson.modules(ws)
    m["modules"][1]["paths"].append("src/core/eval.c")
    m["modules"][0]["paths"].remove("src/core/eval.c")
    write_json(modulesjson.modules_path(ws), m)
    assert casemap.case_map(ws)["cases"]["tests:both"]["module"] == "cli"


def test_a_module_with_own_cases_also_runs_its_callers_cases(mws):
    """Sample callers' cases alongside a module's own cases; use indirect sampling when it has no own cases."""
    ws = mws
    three_modules(ws)                   # cli -> core -> util
    configure(ws, tests={"indirect_sample": 3, "caller_sample": 2})
    baseline(ws, {"eval": ["tests/test_eval.c"], "cli": ["src/cli/main.c"], "cli2": ["src/cli/main.c"],
                  "cli3": ["src/cli/main.c"]})
    core = casemap.module_cases(ws, "core")
    assert core["own"] == ["tests:eval"] and len(core["callers"]) == 2
    assert set(core["callers"]) < {"tests:cli", "tests:cli2", "tests:cli3"}
    assert casemap.module_cases(ws, "core") == core                          # the same sample every time
    assert casemap.module_cases(ws, "cli")["callers"] == []                  # nothing calls cli
    assert casemap.module_cases(ws, "util")["callers"] == []                 # no own case: `indirect` instead
    assert casemap.module_cases(ws, "util")["indirect"][:1] == ["tests:eval"]
    ws.state["config"]["tests"]["caller_sample"] = 0
    ws.save()
    assert casemap.module_cases(ws, "core")["callers"] == []


def test_one_module_every_case_is_its_own(mws):
    ws = mws
    analysis(ws, ROLES, [SUITE])
    write_json(modulesjson.modules_path(ws), {"modules": [{"id": "root", "paths": ["src/cli/main.c"]}], "edges": [],
                                          "order": ["root"]})
    baseline(ws, {"eval": ["tests/test_eval.c"], "none": []})
    assert casemap.case_map(ws)["by_module"] == {"root": {"own": ["tests:eval", "tests:none"], "indirect": []}}


def test_coverage_names_the_modules_no_case_checked(mws):
    ws = mws
    three_modules(ws)
    for m, th, ih in (("util", None, None),
                      ("core", {"round": 0, "tests_total": 4, "tests_passed": 3, "diff_total": 0, "diff_matched": 0,
                                "pass_rate": 0.75}, {"round": 1, "total": 10, "passed": 9})):
        mw = ModuleWorkspace(ws, m)
        mw.create()
        mw.state["testfix"]["history"] = [th] if th else []
        if ih:
            mw.state["integrate"] = {"history": [ih]}
        mw.save()
        assert modcoverage.record(mw)["total"] == (0 if m == "util" else 14)
    ws.state["modules_done"] = ["util", "core"]
    ws.save()
    t = "\n".join(modcoverage.table(ws))
    assert "**Not checked**" in t and "`util`" in t.split("**Not checked**")[1].splitlines()[0]
    assert "| `core` | 3/4 | 9/10 | 12/14 |" in t
    assert "Pass rate over the 1 checked modules (of 2): 12/14 = 85.7%" in t
    assert read_json(ws.state_path)["coverage"]["util"]["total"] == 0


def test_one_module_coverage_from_its_test_round(ws):
    ws.state["testfix"]["history"] = [{"round": 0, "tests_total": 0, "tests_passed": 0, "diff_total": 0,
                                       "diff_matched": 0, "pass_rate": 0.0}]
    ws.save()
    t = "\n".join(modcoverage.table(ws))
    assert "**Not checked**" in t and "`root`" in t


def source_half(ws=None):
    """The fake harness-builder's source half (its cases' files where the repo has them: tiny-c, or its folders)."""
    from conftest import mod_path
    from helpers.kept import config
    main = "src/main.c" if ws is None or (ws.source / "src/main.c").exists() else mod_path("src/main.c")
    return {k: v for k, v in config(main=main).items() if k not in kept.TARGET_KEYS}


def approved(ws, roles, suites):
    """The analysis approved: the next step is the repo-tests step, then docs (one module) or modules."""
    analysis(ws, roles, suites)
    analysismd.write_modules(ws)
    ws.state["phase"] = "analyze"
    ws.state["analyze"] = {"approved": True}
    configure(ws, acceptance={"kind": "off"})


def test_one_module_kept_suite_source_half_right_after_the_analysis(ws):
    """Struct layouts need the old build before plan/scaffold: a repo of one module writes the source half of its
    kept suites and their baseline right after the analysis, with no CodeWiki docs yet; the target half comes in
    the tests phase, and the test rounds run the two together."""
    import json

    from helpers.acceptance import plan_calc
    from helpers.flow import nxt, tak, units_of, write
    from helpers.kept import SUITE as KS
    from helpers.kept import target_programs
    root = str(ws.root)
    docs = ws.source_docs / "module_tree.json"
    tree = docs.read_text()
    docs.unlink()                                            # no docs yet at this point of a real run
    approved(ws, ROLES, [KS])
    a = nxt(ws)
    assert [(u["id"], u["agent"]) for u in units_of(a)] == [("kept.tests", "harness-builder")]
    assert ws.state["phase"] == "analyze"
    from tak.phases.table import brief
    b = brief(ws, "tests", "kept.tests")                     # no tree needed
    assert "SOURCE half" in b and "Leave `target_prebuild` and `target_build` out" in b
    write_json(keptbook.config_path(ws, KS), source_half())
    assert tak("verify", "kept", "kept.tests", "--ws", root) == 0
    a = nxt(ws)
    assert a["action"] == "job" and "kept baseline tests" in a["cmd"]
    assert tak("kept", "baseline", "tests", "--ws", root) == 0
    a = nxt(ws)                                              # the suite calls the C code: its link surface
    assert a["action"] == "job" and "kept link-surface" in a["cmd"]
    assert tak("kept", "link-surface", "--ws", root) == 0
    a = nxt(ws)                                              # and the struct layouts it reads
    assert a["action"] == "job" and "kept layouts" in a["cmd"]
    assert tak("kept", "layouts", "--ws", root) == 0
    nxt(ws)
    assert ws.state["phase"] == "docs" and ws.state["repo_tests"]["finished"]
    assert any("9 cases of 1 kept suites recorded on the old code" in n["msg"] for n in ws.state["notes"])
    assert kepttarget.ready(ws) == []                              # no target half yet: no test round runs it
    # the tests phase: only the target half is left to write
    docs.write_text(tree)
    plan_calc(ws)
    ws.set_phase("tests")
    from helpers.measure import hands_in, in_place, the_builder

    from tak.phases.measure import measure
    the_builder(nxt(ws))                                     # the one agent that builds the measure
    ids = [p.key for p in measure.todo(ws, "tests")]
    assert "kept.tests.target" in ids and "kept.tests" not in ids and "kept.tests.baseline" not in ids
    in_place(ws, but=("kept.",))
    assert "Write `" in brief(ws, "tests", "kept.tests.target")
    write_json(keptbook.target_path(ws, KS), {"target_build": "cp \"$TAK_TARGET/bin/test_eval\" ./test_eval && "
                                                          "cp \"$TAK_TARGET/bin/tinycalc\" ./tinycalc", "cases": []})
    assert tak("verify", "kept", "kept.tests.target", "--ws", root) == 1     # only the target keys
    write_json(keptbook.target_path(ws, KS), {"target_build": "cp \"$TAK_TARGET/bin/test_eval\" ./test_eval && "
                                                          "cp \"$TAK_TARGET/bin/tinycalc\" ./tinycalc"})
    assert tak("verify", "kept", "kept.tests.target", "--ws", root) == 0
    from helpers.kept import ANSWERS
    target_programs(ws, ANSWERS)
    write(ws, ".fake_tests.json", json.dumps({}))
    assert hands_in(ws) == 0
    a = nxt(ws)
    assert ws.state["phase"] == "testfix" and "the kept suites" in a["why"]
    assert tak("check", "run", "0", "--ws", root) == 0
    res = read_json(kepttarget.results_path(ws, 0))
    assert res["total"] == 9 and res["passed"] == 9          # the source half's cases, built by the target half


def test_split_repo_source_half_has_no_target_side(mws):
    ws = mws
    three_modules(ws)
    s = keptbook.suites(ws)[0]
    from helpers.kept import config
    assert any("leave target_prebuild and target_build out" in p for p in kept.schema(ws, s, config()))
    assert not kept.schema(ws, s, source_half(ws))


def test_split_repo_runs_the_repo_tests_step_before_the_first_module(mws):
    from helpers.flow import nxt, tak, units_of
    ws, root = mws, str(mws.root)
    (ws.source_docs / "module_tree.json").unlink()           # a split repo has no docs at the top
    ws.state["phase"] = "analyze"
    ws.state["analyze"] = {"approved": True}
    configure(ws, acceptance={"kind": "off"})
    three_modules(ws)
    a = nxt(ws)
    assert [u["id"] for u in units_of(a)] == ["kept.tests"]
    from conftest import mod_path
    cfg = source_half(ws)
    for c in cfg["cases"]:
        c["files"] = [mod_path(f) for f in c["files"]]     # src/cli/main.c here
    write_json(keptbook.config_path(ws, SUITE), cfg)
    assert tak("verify", "kept", "kept.tests", "--ws", root) == 0
    assert tak("kept", "baseline", "tests", "--ws", root) == 0
    a = nxt(ws)
    assert a["action"] == "job" and "kept link-surface" in a["cmd"]
    assert tak("kept", "link-surface", "--ws", root) == 0
    a = nxt(ws)
    assert a["action"] == "job" and "kept layouts" in a["cmd"]
    assert tak("kept", "layouts", "--ws", root) == 0
    nxt(ws)
    assert ws.state["phase"] == "modules" and ws.state["repo_tests"]["finished"]
    assert any("2 of 3 modules have cases of their own" in n["msg"] for n in ws.state["notes"])
    cm = read_json(casemap.map_path(ws))
    assert (len(cm["by_module"]["core"]["own"]), len(cm["by_module"]["cli"]["own"])) == (1, 8)
    assert cm["by_module"]["util"]["own"] == [] and len(cm["by_module"]["util"]["indirect"]) == 9


KEEP = {"suites": [{"path": "tests/", "lang": "c", "drives": "api", "strategy": "keep", "runner": ["cc", "make"],
                    "reason": "the repo's own tests", "confidence": "high"}]}
CALC_SH = "#!/bin/sh\ncase \"$1\" in {cases} *) echo 0;; esac\n"


def split_with_kept_suite(ws, monkeypatch):
    """tiny-c split into core and cli (cli -> core), its tests/ kept as they are; the repo-tests step done."""
    from conftest import mod_path
    from helpers import modules as modules_helpers
    from helpers.flow import nxt, tak, units_of
    monkeypatch.setattr(modules_helpers, "SUITES", KEEP)
    modules_helpers.to_modules(ws)
    a = nxt(ws)
    assert [u["id"] for u in units_of(a)] == ["kept.tests"]
    cfg = source_half(ws)
    for c in cfg["cases"]:
        c["files"] = [mod_path(f) for f in c["files"]]
    write_json(keptbook.config_path(ws, SUITE), cfg)
    root = str(ws.root)
    assert tak("verify", "kept", "kept.tests", "--ws", root) == 0
    assert tak("kept", "baseline", "tests", "--ws", root) == 0
    assert tak("kept", "link-surface", "--ws", root) == 0
    assert tak("kept", "layouts", "--ws", root) == 0


def test_a_module_no_code_calls_gets_a_mixed_build_for_its_tests(mws, monkeypatch):
    """Run a module's kept cases even without C callers, plus regression cases for completed dependencies."""
    import os
    import stat

    from helpers.flow import nxt, tak, units_of, write
    from helpers.kept import ANSWERS

    from tak.phases.modules import donecheck, hybrid
    from tak.phases.table import brief
    ws, root = mws, str(mws.root)
    split_with_kept_suite(ws, monkeypatch)
    cm = casemap.case_map(ws)
    assert len(cm["by_module"]["cli"]["own"]) == 8 and cm["by_module"]["core"]["own"] == ["tests:eval"]
    ws.state["modules_done"] = ["core"]                     # core's own work is tests/boundary/test_modules.py's
    ws.state["phase"] = "modules"
    ws.save()
    nxt(ws)
    ws._state = None
    cli = ModuleWorkspace(ws, "cli")
    assert ws.state["module"] == "cli"
    from tak.boundary.callers import callers
    assert callers(cli) == [] and hybrid.needed(cli)
    assert hybrid.kept_cases(cli) == {"own": cm["by_module"]["cli"]["own"], "indirect": [], "callers": [],
                                      "regression": ["tests:eval"]}
    cli.state["phase"] = "integrate"
    cli.state["testfix"]["restored"] = True
    cli.save()
    a = nxt(ws)
    assert [u["id"] for u in units_of(a)] == ["hyb.cli"]
    b = brief(cli, "integrate", "hyb.cli")
    assert "No code in the old language calls it" in b and "8 its own" in b and "1 the own cases of the modules" in b
    assert "`make -s test_eval tinycalc`" in b
    # the "target": cli as a program in the target repo; the mixed build puts it where the cases run it
    answers = {**ANSWERS, "2*3": "5"}
    write(cli, "cli/tinycalc.sh", CALC_SH.format(cases=" ".join(f"'{e}') echo {v};;" for e, v in answers.items())
                                                + " *'/0'*) echo 'error: division by zero'; exit 1;;"))
    os.chmod(cli.target / "cli" / "tinycalc.sh", stat.S_IRWXU)
    t = mixedbook.tree(cli)
    (t / "src" / "cli" / "main.c").unlink()
    cfg = {"suite": "integrate", "needs": ["cc", "make"], "source_build": "make -s tinycalc test_eval",
           "target_prebuild": "mkdir -p target/release && cp cli/tinycalc.sh target/release/tinycalc",
           "target_build": "make -s test_eval"}
    # a config that is a list, or cut short, fails the receipt with the file named (it raised: no receipt)
    for text, said in (("[1]", "must hold one JSON object"), ("{cut", "is not JSON: ")):
        mixedbook.config_path(cli).write_text(text)
        assert tak("verify", "hybrid", "--ws", root) == 1
        assert cli.receipt("integrate", "hyb.cli")["errors"][0].startswith(f"{mixedbook.config_path(cli)} {said}")
    write_json(mixedbook.config_path(cli), cfg)
    assert tak("verify", "hybrid", "--ws", root) == 1        # tinycalc is not in the mixed copy: cannot start
    assert any("cannot start on the mixed build" in e for e in cli.receipt("integrate", "hyb.cli")["errors"])
    cfg["target_build"] = 'make -s test_eval && cp "$TAK_TARGET_DIR/release/tinycalc" ./tinycalc'
    write_json(mixedbook.config_path(cli), cfg)
    assert tak("verify", "hybrid", "--ws", root) == 0, cli.receipt("integrate", "hyb.cli")["errors"]
    a = nxt(ws)
    assert "integrate baseline" in a["cmd"]
    assert tak("integrate", "baseline", "--ws", root) == 0  # no case of its own: nothing to run on the source
    a = nxt(ws)
    assert "integrate run 0" in a["cmd"]
    assert tak("integrate", "run", "0", "--ws", root) == 0
    res = read_json(hybrid.results_path(cli, 0))
    assert res["groups"] == {"own": [7, 8], "regression": [1, 1]} and res["total"] == 9
    (f,) = hybrid.failures(cli, 0)
    assert f["key"] == "integrate:tests:calc4" and f["group"] == "own"
    from helpers.fixloop import master_returns, the_master
    a = nxt(ws)
    the_master(a)                                   # one agent owns the mixed build's fix loop
    assert hybrid.entry(cli, 0)["groups"] == {"own": [7, 8], "regression": [1, 1]}
    # a regression case that fails goes to the module that just came in, saying whose case it is
    write_json(hybrid.results_path(cli, 9), {"total": 1, "passed": 0, "build_errors": [], "failures": [
        {"suite": "tests", "id": "eval", "cmd": "./test_eval", "files": ["tests/test_eval.c"], "check": "exit",
         "group": "regression", "case_module": "core", "expected": {"stdout": "", "exit_code": 0},
         "actual": {"stdout": "", "exit_code": 1, "stderr": ""}}]})
    (f,) = hybrid.failures(cli, 9)
    assert "module core's: it passed before module cli came into the mixed build" in f["why"]
    # A module done before, changed by this loop's agent: the next round runs its own tests again, and what passed
    # in its delivered round and fails now is a failure of that round.
    assert "You may also change the code of a module done before" in brief(cli, "intfix", "master")
    assert donecheck.done_before_path(cli).exists()            # taken when round 0 was measured
    core = ModuleWorkspace(ws, "core")
    core.create()
    core.state["testfix"] = {"round": 0, "history": [{"round": 0}]}
    core.save()
    write_json(testunits.tests_dir(core) / "results_0.json", {"total": 2, "passed": 2, "tests": [
        {"path": "core/eval", "name": "adds", "status": "pass", "stdout": ""},
        {"path": "core/eval", "name": "mul", "status": "pass", "stdout": ""}]})
    assert donecheck.recheck(cli, 0) == {}                     # nothing changed yet
    write(cli, "core/src/fix.rs", "// the agent's change\n")
    monkeypatch.setattr(tests, "run_tests", lambda w, n, out=None: {"total": 2, "passed": 1, "tests": [
        {"path": "core/eval", "name": "adds", "status": "pass", "stdout": ""},
        {"path": "core/eval", "name": "mul", "status": "fail", "stdout": "left: 5, right: 6"}]})
    monkeypatch.setattr(difftest, "run_cases", lambda w, n, out=None: {"total": 0, "matched": 0, "mismatches": []})
    rc = donecheck.recheck(cli, 1)["core"]                     # a part of round 1's measure (`tak integrate run 1`)
    assert rc["files"] == ["core/src/fix.rs"] and rc["tests"] == [1, 2] and len(rc["broken"]) == 1
    write_json(hybrid.results_path(cli, 1), {"total": 9, "passed": 9, "build_errors": [], "failures": []})
    (f,) = hybrid.failures(cli, 1)
    assert f["key"] == "recheck:core:core/eval$mul" and "changed module core's files (core/src/fix.rs)" in f["why"]
    assert f["detail"] == "left: 5, right: 6" and "candidates" in f          # no plan here: no unit to rank
    # the agent hands in with that failure left: the loop is closed, and the change of a done module is a warning
    master_returns(ws, a, left={f["key"]: "core's mul is wrong since my change"}, measure=False, phase="intfix")
    nxt(ws)
    ws._state = None
    assert any("module core (done) was changed by module cli's" in n["msg"] and n["level"] == "warn"
               for n in ws.state["notes"])
    cli._state = None
    assert cli.state["integrate"]["history"][0]["groups"] == {"own": [7, 8], "regression": [1, 1]}
    assert [h["round"] for h in cli.state["integrate"]["history"]] == [0, 1, 9]
    # the same failures two rounds in a row: the warning names the done module whose code they run
    from tak.phases.modules.step_modules import _same_failures_why
    why = _same_failures_why(cli, 1, [f])
    assert "`core` (1: recheck:core:core/eval$mul); 0 of the 1 reach this module's code" in why
    assert "setting chosen at build time" not in why
    # Follow transitive calls when identifying completed modules reached by a failing case.
    own = {"key": "integrate:tests:calc4", "kind": "integrate", "files": ["src/cli/main.c"]}
    assert "`core` (1: integrate:tests:calc4); 1 of the 1 reach" in _same_failures_why(cli, 1, [own])
    ws.state["modules_done"] = []
    ws.save()
    assert "setting chosen at build time" in _same_failures_why(cli, 1, [own])


def test_link_surface_finds_a_name_only_a_generated_table_uses(mws, monkeypatch):
    """php: nothing #includes ext/curl, main/internal_functions.c (written by configure) names curl_module_entry.
    Here ext_a defines ext_entry (the table the build writes uses it) and ext_helper (nobody uses it): its link
    surface is ext_entry, and a kept suite with cases in ext_a is its caller with that surface."""
    import shutil
    import subprocess

    from tak.boundary import linksurface
    from tak.boundary.callers import kept_caller_kinds, kept_callers
    from tak.boundary.exportlayer import advice as export_advice
    ws = mws
    analysis(ws, ROLES, [SUITE])
    core = ["src/core/eval.c", "src/core/eval.h", "src/core/lexer.c", "src/core/lexer.h", "src/core/parser.c",
            "src/core/parser.h"]
    write_json(modulesjson.modules_path(ws), {
        "modules": [{"id": "core", "paths": core, "loc": 300}, {"id": "cli", "paths": ["src/cli/main.c"], "loc": 40},
                    {"id": "ext_a", "paths": ["src/ext_a/ext.c"], "loc": 5},
                    {"id": "util", "paths": ["src/util/x.c"], "loc": 1}],
        "edges": [{"from": "cli", "to": "core", "kind": "c-abi"}], "order": ["core", "ext_a", "util", "cli"]})
    files_of_the_repo(monkeypatch, "src/ext_a/ext.c", "src/util/x.c")
    owners_table(ws, {"tests/test_eval.c": "core", "src/ext_a/tests/one.t": "ext_a"})
    baseline(ws, {"eval": ["tests/test_eval.c"], "ext1": ["src/ext_a/tests/one.t"]})
    built = keptbook.suite_dir(ws, keptbook.suites(ws)[0]) / "source"          # what the baseline's source_build left
    shutil.copytree(ws.source, built, ignore=shutil.ignore_patterns(".git"))
    (built / "src" / "ext_a" / ".libs").mkdir(parents=True)
    (built / "src" / "ext_a" / "ext.c").write_text("int ext_entry = 1;\nint ext_helper(void) { return 2; }\n")
    (built / "gen").mkdir()
    (built / "gen" / "table.c").write_text("extern int ext_entry;\nint *table[] = {&ext_entry};\n")
    for c, o in (("src/core/eval.c", "src/core/eval.o"), ("src/core/lexer.c", "src/core/lexer.o"),
                 ("src/core/parser.c", "src/core/parser.o"), ("src/cli/main.c", "src/cli/main.o"),
                 ("src/ext_a/ext.c", "src/ext_a/.libs/ext.o"), ("gen/table.c", "gen/table.o")):
        subprocess.run(["cc", "-c", "-o", o, c], cwd=built, check=True)
    assert linksurface.stale(ws)
    idx = analysismd.link_surface(ws)
    assert not linksurface.stale(ws)
    assert idx["unmatched"] == ["gen/table.o"] and idx["kind"] == "c-abi"
    assert linksurface.surface(ws, "ext_a")["names"] == ["ext_entry"]
    assert {"parse_expr", "eval_node", "node_free"} <= set(linksurface.surface(ws, "core")["names"])
    assert linksurface.surface(ws, "cli")["names"] == []
    assert "no object file" in linksurface.surface(ws, "util")["reason"]
    ext = ModuleWorkspace(ws, "ext_a")
    (e,) = kept_callers(ext)
    assert e["link_surface"] and e["kind"] == "c-abi" and e["surface"] == [{"name": "ext_entry"}]
    assert kept_caller_kinds(ext) == {"c-abi"} and "ext_a/src/ffi/**" in design.forbidden_allowed_in(ext)
    assert "exports miss 1 names the callers use: ['ext_entry']" in export_advice(
        ext, {"exports": [{"name": "x", "file": "ext_a/src/ffi/mod.rs"}], "owned_files": ["ext_a/src/ffi/mod.rs"]})
    assert kept_callers(ModuleWorkspace(ws, "util")) == []    # no case of its own in util
    # a new split: the surface is read again
    m = modulesjson.modules(ws)
    m["modules"][2]["paths"].append("gen/table.c")
    files_of_the_repo(monkeypatch, "gen/table.c")
    write_json(modulesjson.modules_path(ws), m)
    assert linksurface.stale(ws)
    analysismd.link_surface(ws)
    assert linksurface.surface(ws, "ext_a")["names"] == []    # the table is ext_a's own now


def test_the_old_build_adds_the_names_and_pairs_the_code_reading_missed(mws, monkeypatch):
    """The edges read in the code, checked on the old build's objects (pairs.json): an edge gets the names its
    objects link that its surface lacks; a pair linked with no edge becomes a caller (cli calls ext_entry through a
    table, no include line); a pair against the order (ext_a, done before util, calls util_fn) waits for the final
    wire as a deferred edge. A name the platform declares too (util's own getpid, called by cli) links no pair.
    modules.json is not written: the link surface stays fresh."""
    import shutil
    import subprocess

    from tak.boundary import linksurface
    from tak.boundary.callers import callers
    from tak.boundary.exportlayer import advice as export_advice
    from tak.phases.modules import wire
    ws = mws
    analysis(ws, ROLES, [SUITE])
    core = ["src/core/eval.c", "src/core/eval.h", "src/core/lexer.c", "src/core/lexer.h", "src/core/parser.c",
            "src/core/parser.h"]
    write_json(modulesjson.modules_path(ws), {
        "modules": [{"id": "core", "paths": core, "loc": 300}, {"id": "cli", "paths": ["src/cli/main.c"], "loc": 40},
                    {"id": "ext_a", "paths": ["src/ext_a/ext.c"], "loc": 5},
                    {"id": "util", "paths": ["src/util/x.c"], "loc": 1}],
        "edges": [{"from": "cli", "to": "core", "kind": "c-abi", "surface": [{"name": "parse_expr"}]}],
        "order": ["core", "ext_a", "util", "cli"]})
    assert "No old-build check of the edges" in linksurface.edges_check(ws)
    files_of_the_repo(monkeypatch, "src/ext_a/ext.c", "src/util/x.c")
    baseline(ws, {"eval": ["tests/test_eval.c"]})
    built = keptbook.suite_dir(ws, keptbook.suites(ws)[0]) / "source"
    shutil.copytree(ws.source, built, ignore=shutil.ignore_patterns(".git"))
    for d in ("ext_a", "util"):
        (built / "src" / d).mkdir(parents=True, exist_ok=True)
    (built / "src" / "ext_a" / "ext.c").write_text("int util_fn(void);\nint ext_entry(void) { return util_fn(); }\n")
    (built / "src" / "util" / "x.c").write_text("int util_fn(void) { return 1; }\nint getpid(void) { return 2; }\n")
    main_c = built / "src" / "cli" / "main.c"
    main_c.chmod(0o644)                                           # the copy of the locked source
    main_c.write_text(main_c.read_text() + "\nint ext_entry(void);\nint (*cli_table[])(void) = {ext_entry};\n"
                      "int getpid(void);\nint cli_pid(void) { return getpid(); }\n")
    for c in ("src/core/eval.c", "src/core/lexer.c", "src/core/parser.c", "src/cli/main.c", "src/ext_a/ext.c",
              "src/util/x.c"):
        subprocess.run(["cc", "-c", "-o", c[:-2] + ".o", c], cwd=built, check=True)
    idx = analysismd.link_surface(ws)
    assert not linksurface.stale(ws)
    p = linksurface.pairs(ws)
    assert p["cli"]["ext_a"] == ["ext_entry"] and p["ext_a"] == {"util": ["util_fn"]}
    assert "util" not in p["cli"] and idx["system"] == ["getpid"]
    assert "parse_expr" in p["cli"]["core"] and "eval_node" in p["cli"]["core"]
    es = {(e["from"], e["to"]): e for e in linksurface.all_edges(ws)}
    assert "eval_node" in es[("cli", "core")]["link_names"] and "parse_expr" not in es[("cli", "core")]["link_names"]
    assert "eval_node" in [x["name"] for x in linkage.surface(ws, es[("cli", "core")], symbols=True)]
    assert es[("cli", "ext_a")]["link_pair"] and not es[("cli", "ext_a")].get("deferred")
    assert es[("ext_a", "util")]["late"] and es[("ext_a", "util")]["deferred"]
    assert modulesjson.modules(ws)["edges"] == [{"from": "cli", "to": "core", "kind": "c-abi",
                                             "surface": [{"name": "parse_expr"}]}]     # the code's, untouched
    ext = ModuleWorkspace(ws, "ext_a")
    assert [e["from"] for e in callers(ext) if e.get("link_pair")] == ["cli"]
    assert "ext_entry" in "".join(export_advice(ext, {"exports": [], "owned_files": []}))
    assert not any(e.get("late") for e in callers(ModuleWorkspace(ws, "util")))       # deferred: the final wire
    assert "wire.ext_a.util" in [wire.uid(e) for e in wire.edges(ws)]
    check = linksurface.edges_check(ws)
    assert "2 pairs of modules linked with no edge, 1 of them against the order" in check and "`ext_a` → `util`" in check
    assert "found only by the old build, against the order" in analyze.base.md_path(ws).read_text()


def test_an_expand_case_names_its_own_file(mws):
    """php's .phpt suite is one `expand` entry; each case must name its own file, or no case maps to a module."""
    cfg = {"expand": [{"glob": "tests/*.c", "id": "t:{stem}", "cmd": "run {path}", "check": "exit"},
                      {"glob": "tests/*.c", "id": "u:{stem}", "cmd": "run {path}", "check": "exit",
                       "files": ["{path}", "tests/run.sh"]}]}
    a, b = kept.cases(cfg, mws.source)
    assert a["files"] == ["tests/test_eval.c"] and a["id"] == "t:test_eval"
    assert b["files"] == ["tests/test_eval.c", "tests/run.sh"]


def test_a_suite_at_the_root_has_an_id_of_its_own():
    assert keptbook.sid({"path": "./"}) == keptbook.sid("") == "root" and keptbook.sid("tests/") == "tests"


def test_a_runner_that_prints_its_time_is_not_flaky(ws):
    """php's run-tests.php prints the time it took: with check `exit`, only the exit code counts, so two runs that
    print different times are the same run (231 of 257 .phpt cases were left out as flaky); stderr never counts."""
    cfg = {"cases": [{"id": "time", "cmd": "echo took $(date +%N)", "check": "exit"},
                     {"id": "err", "cmd": "echo out; date +%N >&2", "check": "same"},
                     {"id": "clock", "cmd": "date +%N", "check": "same"}]}
    keep, excluded, _ = kept.source_runs(ws, ws.tak / "probe", cfg)
    assert sorted(keep) == ["err", "time"] and [e["id"] for e in excluded] == ["clock"]


def test_regression_cases_are_capped_per_done_module(mws):
    ws = mws
    three_modules(ws)
    baseline(ws, {f"e{i}": ["tests/test_eval.c"] for i in range(5)} | {"cli": ["src/cli/main.c"]})
    ws.state["modules_done"] = ["util", "core"]
    configure(ws, tests={"regression_per_module": 2})
    reg = casemap.module_cases(ws, "cli")["regression"]
    assert len(reg) == 2 and casemap.module_cases(ws, "cli")["regression"] == reg     # the same two every time


def test_cases_run_at_the_same_time_and_keep_their_order(ws):
    import time
    configure(ws, tests={"jobs": 8})
    cs = [{"id": f"c{i}", "cmd": f"sleep 0.3; echo {i}", "check": "same"} for i in range(8)]
    t = time.time()
    out = kept.run_all(ws, cs, ws.source, sandbox.env(ws, "source"))
    assert time.time() - t < 1.5                              # one at a time: 2.4 s
    assert [r[f"c{i}"]["stdout"] for i, r in enumerate(out)] == [f"{i}\n" for i in range(8)]


def test_the_final_wire_runs_every_kept_case_and_routes_failures_by_the_map(mws, monkeypatch):
    """Run repository-level kept baselines during the final check and route source paths to their modules."""
    import json

    from helpers.flow import nxt, tak, units_of, write
    from helpers.kept import ANSWERS, target_programs

    from tak.phases.modules import wire, wireplace
    from tak.phases.table import brief
    ws, root = mws, str(mws.root)
    split_with_kept_suite(ws, monkeypatch)
    ws.state.update({"modules_done": ["core", "cli"], "phase": "wire", "module": None})
    ws.save()
    a = nxt(ws)
    assert {(u["id"], u["agent"]) for u in units_of(a)} == {("wire.cli.core", "integrator"),
                                                            ("wire.kept.tests", "harness-builder")}
    assert "build 1 kept test suites or acceptance programs" in a["why"]
    b = brief(ws, "wire", "wire.kept.tests")
    assert "`./test_eval`" in b and str(wire.kept_path(ws, SUITE)) in b
    ws.write_receipt("wire", "wire.cli.core", True, {})       # tests/boundary/test_modules.py checks the edges
    target_programs(ws, {**ANSWERS, "2*3": "5"})
    write_json(wire.kept_path(ws, SUITE), {"target_build": 'cp "$TAK_TARGET/bin/tinycalc" ./tinycalc'})
    assert tak("verify", "wire", "wire.kept.tests", "--ws", root) == 1
    assert any("case eval cannot start" in e for e in ws.receipt("wire", "wire.kept.tests")["errors"])
    write_json(wire.kept_path(ws, SUITE), {"target_build": 'cp "$TAK_TARGET/bin/tinycalc" ./tinycalc && '
                                                           'cp "$TAK_TARGET/bin/test_eval" ./test_eval'})
    assert tak("verify", "wire", "wire.kept.tests", "--ws", root) == 0
    write(ws, ".fake_tests.json", json.dumps({}))
    write(ws, "Cargo.toml", "[workspace]\n")
    a = nxt(ws)
    assert "wire check --round 0" in a["cmd"] and "kept suites" in a["why"]
    assert tak("wire", "check", "--round", "0", "--ws", root) == 0
    f = read_json(wire.final_path(ws, 0))
    assert (f["kept_total"], f["kept_passed"]) == (9, 8)
    (k,) = [i for i in f["failures"] if i["kind"] == "kept"]
    assert k["key"] == "kept:tests:calc4" and f["build_ok"]
    assert k["module"] == "cli"                                # the map: src/cli/main.c is cli's
    from helpers.fixloop import the_master
    the_master(nxt(ws))                                        # the final check's one agent; the module is its hint
    brief(ws, "wirefix", "master")
    from tak.run import hints
    h = read_json(hints.path(ws, "wirefix", "master"))["fix.owners"]
    assert [(d["unit"], d["keys"]) for d in h["data"]] == [("cli", ["kept:tests:calc4"])]
    assert wire.entry(ws, 0)["kept_total"] == 9
    # a failure no map knows, named by a source folder of one module
    assert wireplace._owner(ws, {"kind": "kept", "detail": {"cmd": "./x", "files": ["src/cli/main.c"]}}) == "cli"
    assert wireplace._owner(ws, {"kind": "build", "detail": "error in domain/src/core.rs"}) is None
    # a std_only run: a crate from outside the workspace is a failure of the module whose folder holds it
    configure(ws, std_only=True)
    write(ws, "cli/Cargo.toml", '[package]\nname = "cli"\n[dependencies]\nlibc = "0.2"\n')
    f = wire.final_check(ws, 7)
    (d,) = [i for i in f["failures"] if i["kind"] == "deps"]
    assert d["module"] == "cli" and "cli/Cargo.toml depends on `libc`" in d["detail"] and "std_only" in d["detail"]
    assert f["foreign_packages"] == ["cli/Cargo.toml depends on `libc`"]


def test_a_split_repo_writes_acceptance_cases_at_the_repo_level(mws, monkeypatch):
    """Build acceptance cases at repository level, run relevant cases in mixed builds, and run all cases at final wiring."""
    import os
    import stat

    from helpers.flow import nxt, tak

    from tak.phases.modules import wire
    from tak.phases.table import brief
    from tak.source import entrypoints
    from tak.testing import acceptance
    ws, root = mws, str(mws.root)
    split_with_kept_suite(ws, monkeypatch)
    (ws.source_docs / "module_tree.json").unlink()            # the top of a split repo has no docs
    configure(ws, acceptance={"kind": "auto"})
    assert modulesjson.split_top(ws) and entrypoints.entry_points(ws) == ["src/cli/main.c::main"]
    from helpers.measure import hands_in, the_builder

    from tak.phases.measure import measure
    # the modules start: the whole repo's acceptance cases are one agent's (the top's only send of the master of the
    # measure; with config `measure.early` it works beside the modules, here the run waits for it)
    the_builder(nxt(ws))
    assert ws.state["phase"] == "modules" and ws.state["repo_tests"]["finished"] and not ws.state.get("module")
    assert [p.key for p in measure.todo(ws, measure.EARLY)] == ["acc.features"]      # no difftest at the top
    mb = brief(ws, measure.EARLY, measure.UID)                # no docs at the top: its brief needs none
    assert "tak brief tests acc.features" in mb and "difftest.source" not in mb
    b = brief(ws, "tests", "acc.features")
    assert "programs.json" in b and str(keptbook.kdir(ws) / "tests" / "source") in b and "ANALYSIS.md" in b
    d = acceptance.base.acc_dir(ws)
    write_json(d / "features.json", {"kind": "app", "backends": [],
                                     "features": [{"id": "calc", "title": "evaluate an expression", "group": "calc"}]})
    write_json(acceptance.base.programs_path(ws), {"tinycalc": {"suite": "tests", "path": "nope"}})
    assert tak("verify", "acceptance", "acc.features", "--ws", root) == 1
    write_json(acceptance.base.programs_path(ws), {"tinycalc": {"suite": "tests", "path": "tinycalc"}})
    assert tak("verify", "acceptance", "acc.features", "--ws", root) == 0
    assert [p.key for p in measure.todo(ws, measure.EARLY)] == ["acc.calc", measure.RECORD]
    case = {"unit": "acc.calc", "task": "multiply two numbers", "kind": "cli", "program": "tinycalc", "args": ["2*3"],
            "covers": {"features": ["calc"], "modules": ["calc_cli"]}, "judge": {"mode": "exact"}}
    write_json(acceptance.base.cases_dir(ws) / "mul.json", case)
    assert tak("verify", "acceptance", "acc.calc", "--ws", root) == 1     # module ids of modules.json
    write_json(acceptance.base.cases_dir(ws) / "mul.json", {**case, "covers": {"features": ["calc"], "modules": ["cli"]}})
    assert tak("verify", "acceptance", "acc.calc", "--ws", root) == 0
    assert tak("acceptance", "record", "--ws", root) == 0
    assert read_json(acceptance.base.expected_path(ws, "mul"))["stdout"] == "6\n"     # the old build's program
    assert hands_in(ws, phase=measure.EARLY) == 0 and ws.receipt(measure.EARLY, measure.UID)["found"] == []
    nxt(ws)                                                   # it is back: the first module starts
    assert ws.state["phase"] == "modules" and ws.state["module"]
    # a step that runs the repo's cases (a module's mixed build, the final wire) asks first: back, recorded, booked
    from tak.phases.measure import step_measure
    assert step_measure.repo_ready(ws.current()) is None and ws.state["measure"]["booked"]
    assert any("the whole repo's acceptance cases: every part in place" in n["msg"] for n in ws.state["notes"])
    # cli's mixed build runs the case on the program its copy built
    cli = ModuleWorkspace(ws, "cli")
    assert [c["id"] for c in acceptance.run.mixed_cases(cli, "cli")[0]] == ["mul"]
    copy = ws.tak / "fake_mixed"
    copy.mkdir()
    (copy / "tinycalc").write_text("#!/bin/sh\necho 5\n")
    os.chmod(copy / "tinycalc", stat.S_IRWXU)
    data = {"total": 0, "passed": 0, "failures": [], "build_errors": [], "suites": {}}
    acceptance.run.run_mixed(cli, copy, data)
    assert data["groups"]["acceptance"] == [0, 1] and data["failures"][0]["id"] == "mul"
    # the final wire: every case on the wire's copy of the suite; the failure goes to cli
    ws.state.update({"modules_done": ["core", "cli"], "phase": "wire"})
    ws.save()
    t = mixedbook.wdir(ws) / "kept" / "tests" / "target"
    t.mkdir(parents=True)
    (t / "tinycalc").write_text("#!/bin/sh\necho 7\n")
    os.chmod(t / "tinycalc", stat.S_IRWXU)
    assert acceptance.run.run_cases(ws, 0)["cases"]["mul"]["status"] == "fail"
    (item,) = wire.acc_items(ws, 0)
    assert item["key"] == "acc:mul" and item["module"] == "cli"


def test_a_split_repo_with_no_kept_suite_builds_its_acceptance_programs(mws):
    """No kept suite builds the old program at the repo level: acc.features says how (build.json), tak builds it to
    record the cases, each mixed build must make it too, and a wire unit builds it against the whole target."""
    import os
    import stat

    from helpers import modules as modules_helpers
    from helpers.flow import nxt, tak

    from tak.phases.modules import hybrid, wire
    from tak.phases.table import brief
    from tak.testing import acceptance
    ws, root = mws, str(mws.root)
    modules_helpers.to_modules(ws)                              # tests/ is translated: no kept suite
    ws._state = None                                         # the CLI approved the analysis
    (ws.source_docs / "module_tree.json").unlink()
    configure(ws, acceptance={"kind": "app"})
    from helpers.measure import hands_in, the_builder

    from tak.phases.measure import measure
    the_builder(nxt(ws))                                        # the agent that builds the whole repo's cases
    assert [p.key for p in measure.todo(ws, measure.EARLY)] == ["acc.features"]
    assert "build.json" in brief(ws, "tests", "acc.features")
    write_json(acceptance.base.acc_dir(ws) / "features.json", {"kind": "app", "backends": [], "features": [
        {"id": "calc", "title": "evaluate", "group": "calc"}]})
    write_json(acceptance.base.programs_path(ws), {"tinycalc": {"path": "tinycalc"}})
    assert tak("verify", "acceptance", "acc.features", "--ws", root) == 1       # no build.json
    write_json(acceptance.base.build_path(ws), {"source_build": "make -s tinycalc"})
    assert tak("verify", "acceptance", "acc.features", "--ws", root) == 0
    assert os.access(acceptance.base.build_dir(ws) / "tinycalc", os.X_OK)
    write_json(acceptance.base.cases_dir(ws) / "mul.json", {
        "unit": "acc.calc", "task": "multiply", "kind": "cli", "program": "tinycalc", "args": ["2*3"],
        "covers": {"features": ["calc"], "modules": ["cli"]}, "judge": {"mode": "exact"}})
    assert tak("verify", "acceptance", "acc.calc", "--ws", root) == 0
    assert tak("acceptance", "record", "--ws", root) == 0
    assert read_json(acceptance.base.expected_path(ws, "mul"))["stdout"] == "6\n"
    assert hands_in(ws, phase=measure.EARLY) == 0
    nxt(ws)
    assert ws.state["phase"] == "modules"
    cli = ModuleWorkspace(ws, "cli")
    assert hybrid.acc_programs(cli) == {"tinycalc": "tinycalc"}
    empty = ws.tak / "empty_copy"
    empty.mkdir()
    assert "the mixed build does not make it" in hybrid._no_programs(cli, empty)[0]
    # the final wire: the programs' target build
    ws.state.update({"modules_done": ["core", "cli"], "phase": "wire", "module": None})
    ws.save()
    assert wire.acc_units(ws) == ["wire.acc.build"]
    assert "`tinycalc` at `tinycalc`" in brief(ws, "wire", "wire.acc.build")
    (ws.target / "bin").mkdir(parents=True, exist_ok=True)
    (ws.target / "bin" / "tinycalc").write_text("#!/bin/sh\necho 6\n")
    os.chmod(ws.target / "bin" / "tinycalc", stat.S_IRWXU)
    write_json(wire.acc_build_path(ws), {"target_build": "true"})
    assert tak("verify", "wire", "wire.acc.build", "--ws", root) == 1           # the program is not put in place
    write_json(wire.acc_build_path(ws), {"target_build": 'cp "$TAK_TARGET/bin/tinycalc" ./tinycalc'})
    assert tak("verify", "wire", "wire.acc.build", "--ws", root) == 0
    assert acceptance.run.run_cases(ws, 0)["cases"]["mul"]["status"] == "pass"


def test_a_library_split_into_modules_mines_by_the_names_its_modules_declare(mws):
    """No docs at the top of a split repo: a downstream repo's use maps to a module by the names the module's
    interface files declare; snippet cases have their source side only, and a wire unit writes the target side."""
    from helpers.flow import tak

    from tak.phases.modules import wire
    from tak.phases.table import brief
    from tak.testing import acceptance
    ws, root = mws, str(mws.root)
    three_modules(ws)
    (ws.source_docs / "module_tree.json").unlink()
    configure(ws, acceptance={"kind": "library"})
    d = acceptance.base.acc_dir(ws)
    write_json(d / "features.json", {"kind": "library", "api_features_none_reason": "a test of something else", "reason": "users call its API", "package": "eval",
                                     "modules": ["core"]})
    assert tak("verify", "acceptance", "acc.features", "--ws", root) == 0
    toks = acceptance.mining._module_tokens(ws)["core"]
    assert {"eval.h", "eval_node", "parse_expr"} <= toks              # header names, declared names
    # a downstream repo that calls parse_expr: picked for core
    clone = acceptance.base.mined_dir(ws) / "user-repo"
    clone.mkdir(parents=True)
    (clone / "main.c").write_text('#include "eval.h"\nint main(void){return parse_expr("1+2") ? 0 : 1;}\n')
    write_json(acceptance.base.mined_dir(ws) / "candidates.json",
               [{"repo": "u/user-repo", "stars": 3, "dir": str(clone), "modules": ["core"], "files_using": 1}])
    assert acceptance.mining.pick_repos(ws) == ["acc.repo.u_user-repo"]
    b = brief(ws, "tests", "acc.repo.u_user-repo")
    assert "Interface files of the aimed modules" in b and "src/core/eval.h" in b
    assert "leave `target_snippet` out" in b
    (d / "fixtures" / "s1").mkdir(parents=True)
    (d / "fixtures" / "s1" / "use.c").write_text('#include <stdio.h>\nint main(void){puts("7");return 0;}\n')
    write_json(acceptance.base.cases_dir(ws) / "s1.json", {
        "unit": "acc.repo.u_user-repo", "task": "parse and evaluate", "kind": "snippet",
        "source_snippet": "fixtures/s1/use.c", "covers": {"modules": ["core"]}, "judge": {"mode": "exact"},
        "from": ["main.c:2"]})
    assert tak("verify", "acceptance", "acc.repo.u_user-repo", "--ws", root) == 0    # no target side yet: fine
    ws.state.update({"modules_done": ["util", "core", "cli"], "phase": "wire"})
    ws.save()
    assert wire.acc_units(ws) == ["wire.snip.acc.repo.u_user-repo"]
    assert "use.c" in brief(ws, "wire", "wire.snip.acc.repo.u_user-repo")
    assert tak("verify", "wire", "wire.snip.acc.repo.u_user-repo", "--ws", root) == 1
    (ws.target / "core" / "examples").mkdir(parents=True)
    (ws.target / "core" / "examples" / "acc_s1.rs").write_text('fn main() { println!("7"); }\n')
    write_json(acceptance.base.target_snippets_path(ws), {"s1": "core/examples/acc_s1.rs"})
    assert tak("verify", "wire", "wire.snip.acc.repo.u_user-repo", "--ws", root) == 0


def test_the_old_build_checks_what_the_analysis_calls_unbuilt(ws, monkeypatch):
    """php-src: win32/ and Zend/zend_dtrace.d are not compiled on Linux (`unbuilt`). Only the old build can tell:
    a file the analyst called `unbuilt` that it does compile opens the analysis again, once, and the analyst gets
    the list. It is a fact to look at, not a rule to match: its check's advice, never an error; an answer kept as it is is not sent back again."""
    import shutil
    import subprocess

    from conftest import report_open

    from tak.boundary import linksurface
    from tak.cli import main
    from tak.phases import machine
    from tak.phases.analyze import step_analyze
    from tak.phases.analyze.reportsection import unbuilt_section
    from tak.phases.table import brief
    from tak.run import srclock
    from tak.source.analyze import oldbuild
    srclock.unlock(ws)
    (ws.source / "win32").mkdir()
    (ws.source / "win32" / "io.c").write_text("int win_io(void) { return 0; }\n")
    (ws.source / "src" / "main.d").write_text("provider calc { probe start(); };\n")   # main.o is main.c's
    roles = [*ROLES, {"path": "win32/", "role": "unbuilt", "reason": "Windows only"},
             {"path": "src/main.d", "role": "unbuilt", "reason": "DTrace is off by default"},
             {"path": "src/lexer.c", "role": "unbuilt", "reason": "a guess"}]
    main(["analyze", "facts", "--ws", str(ws.root)])
    analysis(ws, roles, [SUITE])
    analysismd.write_modules(ws)
    ws.state["analyze"] = {"approved": True, "mode": "test"}
    ws.state["phase"] = "analyze"                             # right after the approval: the repo-tests step
    ws.state.pop("repo_tests", None)
    ws.bump_attempt("analyze", analyze.base.UID)
    ws.save()
    baseline(ws, {"eval": ["tests/test_eval.c"]})
    built = keptbook.suite_dir(ws, keptbook.suites(ws)[0]) / "source"
    shutil.copytree(ws.source, built, ignore=shutil.ignore_patterns(".git"))
    for c in ("eval", "lexer", "main"):                      # parser.c is not compiled here
        subprocess.run(["cc", "-c", "-o", f"src/{c}.o", f"src/{c}.c"], cwd=built, check=True)
    assert linksurface.needed(ws) and linksurface.stale(ws)    # a split repo or not: the analysis has `unbuilt`
    analysismd.link_surface(ws)
    assert oldbuild.built(ws) == {"src/eval.c", "src/lexer.c", "src/main.c"}      # not eval.h next to eval.o
    (p,) = analyze.oldbuild.unbuilt_problems(ws)
    assert "src/lexer.c" in p and "win32" not in p
    assert analyze.oldbuild.not_built_code(ws) == ["src/parser.c"]
    analyze.links.scan_links(ws)                                    # includes into unbuilt code make no link
    assert not any("win32" in x["to_dir"] for x in read_json(analyze.links.links_path(ws))["links"])
    for i in keptbook.unit_ids(ws):                               # the repo-tests step's units are done
        ws.write_receipt("tests", i, True, {})
    ws._state = None
    report_open(ws)
    monkeypatch.setattr(step_analyze, "_kept_baselines", lambda w: None)          # this test's baseline is made by hand
    a = machine.next_action(ws)                                     # the analysis opens again; its unit goes back
    assert a["action"] == "workflow" and "analyze the source" in a["why"]
    assert not analyze.base.state(ws)["approved"] and ws.state["phase"] == "analyze"
    r = analysismd.verify_and_write(ws)                                   # what `tak verify analyze` tells the analyst
    assert r["ok"] and r["errors"] == []
    assert any("`unbuilt` files are compiled by the old build" in d["text"] and "src/lexer.c" in d["text"]
               for d in r["lint"] if d["check"] == "analyze.old_build")
    b = brief(ws, "analyze", analyze.base.UID)
    assert "What the old build shows" in b and "src/parser.c" in b and "keep it and say in its" in b
    analyze.base.state(ws)["approved"] = True                    # kept as it was, approved: not opened again
    ws.save()
    assert step_analyze._unbuilt_check(ws) is None and analyze.base.state(ws)["approved"]
    roles[-1]["role"] = "migrate"
    write_json(analyze.base.roles_path(ws), {"found": [], "entries": [{"reason": "test", "confidence": "high", **e} for e in roles]})
    assert analysismd.verify_and_write(ws)["ok"]
    assert ws.receipt("analyze", analyze.base.UID)["migrate_not_built"] == {"count": 1, "items": ["src/parser.c"]}
    sec = "\n".join(unbuilt_section(ws))
    assert "checked against the old build" in sec and "| `win32/` | 1 | 1 | Windows only |" in sec


LEX_RE = '#include "eval.h"\n/*!re2c\n  [0-9]+ { return 1; }\n  * { return 0; }\n*/\n'


def _old_build(ws, roles):
    """tiny-c with a re2c scanner, src/lex.re, and the C re2c made from it, src/lex.c, both in the repo; the
    Makefile runs re2c only in a target someone runs by hand (cmark). The analysis is approved with `roles`, the
    kept suite's baseline passed; its built copy is made here (shutil.copytree keeps the files' times, as
    sandbox.copy does), with src/lex.c compiled as it is. Returns the copy."""
    import shutil
    import subprocess

    from tak.cli import main
    from tak.run import srclock
    srclock.unlock(ws)
    (ws.source / "src" / "lex.re").write_text(LEX_RE)
    (ws.source / "src" / "lex.c").write_text("/* Generated by re2c */\nint lex(const char *s) { return *s > 0; }\n")
    mk = ws.source / "Makefile"
    mk.write_text(mk.read_text() + "regen:\n\tre2c -o src/lex.c src/lex.re\n")
    main(["analyze", "facts", "--ws", str(ws.root)])
    analysis(ws, roles, [SUITE])
    analysismd.write_modules(ws)
    ws.state["analyze"] = {"approved": True, "mode": "test"}
    ws.state["phase"] = "analyze"
    ws.state.pop("repo_tests", None)
    ws.bump_attempt("analyze", analyze.base.UID)
    ws.save()
    baseline(ws, {"eval": ["tests/test_eval.c"]})
    built = keptbook.suite_dir(ws, keptbook.suites(ws)[0]) / "source"
    shutil.copytree(ws.source, built, ignore=shutil.ignore_patterns(".git"))
    subprocess.run(["cc", "-c", "-o", "src/lex.o", "src/lex.c"], cwd=built, check=True)
    return built


OLD_WAY = [*ROLES, {"path": "src/lex.re", "role": "migrate", "generator": "re2c"},
           {"path": "src/lex.c", "role": "generated", "generator": "re2c"}]
NEW_WAY = [*ROLES, {"path": "src/lex.re", "role": "material"}, {"path": "src/lex.c", "role": "migrate"}]


def test_a_made_file_the_old_build_compiles_as_it_is_is_code_to_migrate(ws, monkeypatch):
    """Reopen analysis when the build compiles a tracked generated file without rerunning its declared generator."""
    from conftest import report_open

    from tak.phases import machine
    from tak.phases.analyze import step_analyze
    from tak.phases.table import brief
    from tak.units import grammar
    _old_build(ws, OLD_WAY)
    r = analyze.oldbuild.remade(ws)
    assert r["inputs"] == {"src/lex.re": {"made": ["src/lex.c"], "writes": []}} and r["generated"] == {"src/lex.c": []}
    (p,) = analyze.oldbuild.remade_problems(ws)
    assert p.startswith("1 input files of an outside code generator: the old build (kept suite tests: ``) wrote nothing")
    assert "`src/lex.re` (migrate; made files in git: `src/lex.c` (generated))" in p
    assert gaps.needed_tools(ws) == ["re2c"]
    for i in keptbook.unit_ids(ws):
        ws.write_receipt("tests", i, True, {})
    ws._state = None
    report_open(ws)
    monkeypatch.setattr(step_analyze, "_kept_baselines", lambda w: None)
    monkeypatch.setattr(step_analyze, "_link_surface", lambda w: None)
    monkeypatch.setattr(step_analyze.env, "absent", lambda w, tools: [])   # re2c may not be on this machine's PATH
    a = machine.next_action(ws)                                 # the analysis opens again; its unit goes back
    assert a["action"] == "workflow" and "analyze the source" in a["why"]
    assert not analyze.base.state(ws)["approved"]
    assert "wrote nothing for them" in brief(ws, "analyze", analyze.base.UID)
    r = analysismd.verify_and_write(ws)                                   # the old way kept: advice, not an error
    assert r["ok"] and any(d["check"] == "analyze.remade" for d in r["lint"])
    write_json(analyze.base.roles_path(ws), {"found": [], "entries": [{"reason": "test", "confidence": "high", **e}
                                                         for e in NEW_WAY]})
    r = analysismd.verify_and_write(ws)
    assert r["errors"] == [] and not any(d["check"] == "analyze.remade" for d in r.get("lint", []))
    assert gaps.needed_tools(ws) == [] and grammar.grammar_files(ws) == {}
    assert grammar.committed(ws) == {"src/lex.c": ("src/lex.re", "re2c")}
    assert "| `src/lex.c` | `src/lex.re` | re2c |" in analyze.base.md_path(ws).read_text()
    from tak.phases.analyze.reportsection import generated_lines
    assert "`src/lex.c` (from `src/lex.re`)" in "\n".join(generated_lines(ws))
    assert "checked against the old build: it wrote none of them" in "\n".join(generated_lines(ws))
    analysis(ws, [*NEW_WAY, {"path": "src/lexer.c", "role": "generated", "generator": "flex"}], [SUITE])
    (p,) = analyze.oldbuild.remade_problems(ws)                  # a made file of an outside tool, no input known
    assert p.startswith("1 `generated` files of an outside tool") and "src/lexer.c" in p


def test_a_made_file_the_old_build_writes_is_made_again_by_the_target(ws):
    """php-src: the build runs re2c every time, on a file of the same name in the tree or in a build folder, or
    under another name that says where it came from (#line 1 "src/lex.re"). Then the old way stands, and the
    new one comes back."""
    import os
    import shutil
    built = _old_build(ws, NEW_WAY)
    lex = built / "src" / "lex.c"
    os.utime(lex, ns=(lex.stat().st_atime_ns, lex.stat().st_mtime_ns + 10**9))      # same bytes, written again
    (p,) = analyze.oldbuild.remade_problems(ws)
    assert "runs the tool on them" in p and "`src/lex.re` (material; the build wrote `src/lex.c`" in p
    assert "`migrate`: `src/lex.c`" in p
    analysis(ws, OLD_WAY, [SUITE])
    assert analyze.oldbuild.remade_problems(ws) == []
    analysis(ws, NEW_WAY, [SUITE])
    shutil.copy2(ws.source / "src" / "lex.c", lex)                  # untouched again; re2c writes in build/
    (built / "build").mkdir()
    (built / "build" / "lex.c").write_text("int lex(const char *s) { return 0; }\n")
    ws.write_receipt("tests", keptbook.baseline_uid(keptbook.suites(ws)[0]), True, {})     # a new baseline: read again
    assert analyze.oldbuild.remade(ws)["inputs"]["src/lex.re"]["writes"] == ["build/lex.c"]
    (built / "build" / "lex.c").unlink()
    (built / "build" / "scan_gen.c").write_text('#line 1 "src/lex.re"\nint lex(const char *s) { return 0; }\n')
    ws.write_receipt("tests", keptbook.baseline_uid(keptbook.suites(ws)[0]), True, {})
    assert analyze.oldbuild.remade(ws)["inputs"]["src/lex.re"]["writes"] == ["build/scan_gen.c"]
    assert "runs the tool on them" in analyze.oldbuild.remade_problems(ws)[0]


def test_the_files_of_a_git_submodule_are_not_files_the_old_build_wrote(ws):
    """The built copy of the source holds the submodules' files (a copy of the disk) and git lists none of them:
    they are a dependency's, not new files the build wrote (wabt: 1258 of the 1261 "new" files were the
    submodules')."""
    import shutil

    from helpers.submodules import with_submodules
    built = _old_build(ws, NEW_WAY)
    with_submodules(ws.source, {}, {"ext/zz": {"zz.c": "int zz(void) { return 1; }\n"}})
    (built / "ext" / "zz").mkdir(parents=True)
    shutil.copy2(ws.source / "ext" / "zz" / "zz.c", built / "ext" / "zz" / "zz.c")
    (built / "build").mkdir()
    (built / "build" / "made.c").write_text("int made;\n")
    analyze.oldbuild.remade_path(ws).unlink(missing_ok=True)
    assert analyze.oldbuild.old_build_writes(ws)["new"] == ["build/made.c"]


def test_no_kept_suite_built_the_old_code_nothing_is_checked(ws):
    analysis(ws, OLD_WAY, [SUITE])
    assert analyze.oldbuild.remade(ws) is None and analyze.oldbuild.remade_problems(ws) == []


def test_objects_of_a_build_outside_the_source_tree_pair_with_their_files(ws):
    """Pair out-of-tree objects with source files through dependency metadata or object-path evidence."""
    import subprocess

    from tak.boundary import linksurface
    from tak.run import srclock
    srclock.unlock(ws)
    for d in ("src", "tools"):
        (ws.source / d).mkdir(exist_ok=True)
        (ws.source / d / "util.c").write_text(f"int util_{d}(void) {{ return 0; }}\n")
    analysis(ws, [*ROLES, {"path": "tools/", "role": "build"}], [SUITE])
    baseline(ws, {"eval": ["tests/test_eval.c"]})
    built = keptbook.suite_dir(ws, keptbook.suites(ws)[0]) / "source"
    import shutil
    shutil.copytree(ws.source, built, ignore=shutil.ignore_patterns(".git"))
    obj = built / "build" / "src" / "CMakeFiles" / "calc.dir"
    obj.mkdir(parents=True)
    other = built / "build" / "CMakeFiles" / "z.dir"
    other.mkdir(parents=True)
    run = lambda *a: subprocess.run(["cc", "-c", *a], cwd=built / "build", check=True)
    run("-MD", "-MF", "src/CMakeFiles/calc.dir/eval.c.o.d", "-o", "src/CMakeFiles/calc.dir/eval.c.o",
        str(built / "src" / "eval.c"))                                 # a dependency file, absolute paths
    run("-o", "src/CMakeFiles/calc.dir/lexer.c.o", "../src/lexer.c")    # none: the only lexer.c
    run("-o", "src/CMakeFiles/calc.dir/util.c.o", "../src/util.c")      # src/util.c, not tools/util.c
    run("-o", "CMakeFiles/z.dir/util.c.o", "../tools/util.c")           # neither folder named: a tie, no pair
    (built / "src" / "main.o").write_bytes(b"")                          # in the tree: the same folder, as before
    objs = {str(o.relative_to(built)): o for o in linksurface.objects(built, linksurface.boundary(ws))}
    got = linksurface.pair(ws, objs)
    assert got == {"build/CMakeFiles/z.dir/util.c.o": [],
                   "build/src/CMakeFiles/calc.dir/eval.c.o": ["src/eval.c"],
                   "build/src/CMakeFiles/calc.dir/lexer.c.o": ["src/lexer.c"],
                   "build/src/CMakeFiles/calc.dir/util.c.o": ["src/util.c"],
                   "src/main.o": ["src/main.c"]}


def test_a_file_the_old_build_wrote_shows_by_its_time_not_its_bytes(ws):
    """old_build_writes reads the files' time and size only: the built copy keeps each file's time (sandbox.copy), so
    a file the build wrote again, even with the same bytes, has another time, and one it left alone is not read."""
    import os
    built = _old_build(ws, OLD_WAY)
    sandbox.copy(ws, built)                                     # the kit's own copy, as a kept baseline makes it
    for f in ("src/eval.c", "src/eval.h"):
        assert os.stat(built / f).st_mtime_ns == os.stat(ws.source / f).st_mtime_ns
    (built / "src" / "eval.h").write_bytes((ws.source / "src" / "eval.h").read_bytes())    # written again, same bytes
    w = analyze.oldbuild.old_build_writes(ws)
    assert "src/eval.h" in w["rewritten"] and "src/eval.c" not in w["rewritten"]


def test_the_kit_s_copy_is_writable_and_keeps_times_and_links(ws, tmp_path):
    import os
    import stat
    src = tmp_path / "ro"
    (src / "d").mkdir(parents=True)
    (src / "d" / "f.txt").write_text("x\n")
    os.symlink("f.txt", src / "d" / "l")
    t = os.stat(src / "d" / "f.txt").st_mtime_ns
    for p in (src / "d" / "f.txt", src / "d", src):
        p.chmod(stat.S_IRUSR | (stat.S_IXUSR if p.is_dir() else 0))
    try:
        c = sandbox.copy(ws, tmp_path / "copy", src=src)
        for p in (c, c / "d", c / "d" / "f.txt"):
            assert os.stat(p).st_mode & stat.S_IWUSR
        assert os.stat(c / "d" / "f.txt").st_mtime_ns == t and os.readlink(c / "d" / "l") == "f.txt"
        (c / "d" / "new").write_text("a build writes here\n")
    finally:
        for p in (src, src / "d", src / "d" / "f.txt"):
            p.chmod(p.stat().st_mode | stat.S_IWUSR)
