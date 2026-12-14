"""Kept test suites (tak/testing/kept.py): the source's own tests, run as they are against the target (no LLM).
The source side really builds tiny-c with cc; the target's "programs" are shell scripts."""

import json
import os

from conftest import analysis, drop_materials
from helpers.acceptance import plan_calc
from helpers.flow import nxt, tak, write
from helpers.kept import (
    ANSWERS,
    ROLES,
    SUITE,
    config,
    source_half,
    target_programs,
    write_config,
)
from helpers.measure import hands_in, in_place, the_builder

from tak.boundary import design
from tak.core.util import read_json, write_json
from tak.phases.common import master
from tak.phases.measure import measure
from tak.phases.measure.loops import TESTFIX
from tak.source.analyze import keptbook
from tak.testing import kept, kepttarget


def to_tests(ws):
    """A run at its tests phase whose analysis kept the suite `tests/`: the one agent that builds the measure is
    out; the parts that are not the kept suite's are in place, the suite is what the test builds, as that agent."""
    ws.state["config"]["acceptance"] = {"kind": "off"}
    analysis(ws, ROLES, [SUITE])
    plan_calc(ws)
    ws.set_phase("tests")
    a = nxt(ws)
    the_builder(a)
    keys = [p.key for p in measure.todo(ws, "tests")]
    assert {"kept.tests", "kept.tests.baseline", "kept.tests.target"} <= set(keys)
    assert not any(k.startswith("t.") for k in keys)             # a kept suite is not translated
    in_place(ws, but=("kept.",))
    return a


def test_kept_suite_flow(ws):
    root = str(ws.root)
    to_tests(ws)
    assert "Kept test suite `tests/`" in tak_brief(ws, "kept.tests")
    flaky = {"id": "clock", "cmd": "date +%s%N", "check": "same"}
    write_config(ws, config([flaky]))
    assert tak("verify", "kept", "kept.tests", "--ws", root) == 0       # its builder runs the suite's own check
    assert not (ws.source / "test_eval").exists()               # built in a copy, never in the source
    assert tak("kept", "baseline", "tests", "--ws", root) == 1  # a case with no steady answer: said to its builder
    # the builder leaves it and says why; the phase then runs the baseline once more, as its last try
    assert hands_in(ws, {"kept.tests.baseline": "the case `clock` prints the time of the run"}) == 0
    a = nxt(ws)
    assert a["action"] == "job" and "kept baseline tests" in a["cmd"] and "last try" in a["why"]
    assert tak("kept", "baseline", "tests", "--ws", root) == 0
    base = read_json(keptbook.baseline_path(ws, SUITE))
    assert len(base["cases"]) == 9 and [e["id"] for e in base["excluded"]] == ["clock"]
    # flaky on the suite's last try: left out as unanswered, the suite still runs
    assert base["excluded"][0]["state"] == "flaky" and base["excluded"][0]["left_out"]["kind"] == "unanswered"
    assert base["cases"]["calc3"]["stdout"] == "7\n"           # the real C program's output is the oracle

    # ---- round 0: one answer is wrong on the target side
    target_programs(ws, {**ANSWERS, "14/2": "8"})
    write(ws, ".fake_tests.json", json.dumps({}))
    a = nxt(ws)
    assert ws.state["phase"] == "testfix" and "check run 0" in a["cmd"] and "the kept suites" in a["why"]
    assert tak("check", "run", "0", "--ws", root) == 0
    res = read_json(kepttarget.results_path(ws, 0))
    assert res["total"] == 9 and res["passed"] == 8 and res["failures"][0]["id"] == "calc3"
    a = nxt(ws)                                                 # the fix loop's one agent
    from helpers.fixloop import master_returns

    assert master.failing(ws, TESTFIX, 0)["failing"] == {"kept": ["kept:tests:calc3"]}
    assert master.failing(ws, TESTFIX, 0)["totals"]["kept"] == {"passed": 8, "total": 9}
    assert "tak kept baseline <suite>" in tak_brief_of(ws, "testfix", "master")       # the suite's answers: its command
    assert master_returns(ws, a, fix=lambda: target_programs(ws, ANSWERS)) == 1
    a = nxt(ws)
    assert ws.state["phase"] == "materials"
    h = ws.state["testfix"]["history"]
    assert [(x["kept_total"], x["kept_passed"]) for x in h] == [(9, 8), (9, 9)]
    drop_materials(ws)
    nxt(ws)
    assert tak("report", "--ws", root) == 0
    rep = (ws.root / "REPORT.md").read_text()
    assert "kept suites passed" in rep and "| 9/9 |" in rep and "Kept source test suites | 9/9 passed" in rep


def test_a_case_that_signals_its_whole_group_does_not_kill_the_job(ws):
    """Keep a suite case's group-directed signals isolated from tak and its job runner."""
    import subprocess
    import sys

    from conftest import ROOT

    from tak.driver import job
    root = str(ws.root)
    to_tests(ws)
    usr2 = {"id": "usr2", "cmd": "kill -USR2 0; echo survived", "check": "same"}
    write_config(ws, config([usr2]))
    assert tak("verify", "kept", "kept.tests", "--ws", root) == 0
    # its builder leaves the baseline to the phase's own run of it (a job, as the runner runs one)
    assert hands_in(ws, {"kept.tests.baseline": "left to the phase's own run"}) == 0
    a = nxt(ws)
    assert a["action"] == "job" and "kept baseline tests" in a["cmd"]
    p = subprocess.run(["setsid", sys.executable, "-m", "tak", "job", "run", "--ws", root], capture_output=True,
                       text=True, env={**os.environ, "PYTHONPATH": str(ROOT)}, timeout=600, check=False)
    assert p.returncode == 0, p.stderr[-2000:]
    assert job.load(ws)["status"] == "ok"
    base = read_json(keptbook.baseline_path(ws, SUITE))
    assert "usr2" in base["cases"] or "usr2" in [e["id"] for e in base["excluded"]]


def tak_brief(ws, uid):
    from tak.phases.table import brief
    return brief(ws, "tests", uid)


def tak_brief_of(ws, phase, uid):
    from tak.phases.table import brief
    return brief(ws, phase, uid)


def test_kept_baseline_fails_is_its_builders_to_fix_and_build_error_is_routed(ws):
    root = str(ws.root)
    to_tests(ws)
    bad = [{"id": f"bad{i}", "cmd": "false", "check": "exit"} for i in range(4)]
    write_config(ws, config(bad))         # 4 of 13 cases fail on the source, unanswered
    assert tak("verify", "kept", "kept.tests", "--ws", root) == 0  # the first cases are fine
    assert tak("kept", "baseline", "tests", "--ws", root) == 1
    assert "kept.tests.baseline" in [p.key for p in measure.todo(ws, "tests")]
    assert "The last baseline on the source failed" in tak_brief(ws, "kept.tests")   # the suite's page says why
    write_config(ws, config())           # the builder drops the cases that cannot pass
    assert tak("verify", "kept", "kept.tests", "--ws", root) == 0
    assert tak("kept", "baseline", "tests", "--ws", root) == 0  # the suite changed: its baseline, again
    assert measure.todo(ws, "tests") == [] and hands_in(ws) == 0
    # the target side does not build: one failure, routed like any other
    write(ws, ".fake_tests.json", json.dumps({}))
    a = nxt(ws)
    assert "check run 0" in a["cmd"]
    assert tak("check", "run", "0", "--ws", root) == 0
    res = read_json(kepttarget.results_path(ws, 0))
    assert res["build_errors"] and res["build_errors"][0]["suite"] == "tests" and res["passed"] == 0
    items = kepttarget.failures(ws, 0)
    assert [i["key"] for i in items] == ["kept:tests:build"] and items[0]["candidates"]


def test_a_case_that_passes_on_a_program_that_does_nothing_is_said_to_its_builder(ws):
    """Detect weak checks by replacing the tested program with stand-ins; exclude unresolved weak cases after retries."""
    root = str(ws.root)
    to_tests(ws)
    runs = {"id": "runs", "cmd": "./tinycalc '1+2'", "check": "exit"}                      # weak (exit 0)
    quiet = {"id": "quiet", "cmd": "./tinycalc '1/0' >&2", "check": "same"}                # weak (exit 1, stderr)
    diffed = {"id": "diffed", "cmd": "test \"$(./tinycalc '2*3')\" = 6", "check": "exit"}   # the command checks
    write_config(ws, config([runs, quiet, diffed]))
    assert tak("verify", "kept", "kept.tests", "--ws", root) == 0       # the first 5 cases are strong
    assert tak("kept", "baseline", "tests", "--ws", root) == 1
    errs = ws.receipt("tests", "kept.tests.baseline")["errors"]
    assert len(errs) == 1 and "2 of 12 cases are weak" in errs[0] and "runs, quiet" in errs[0]
    assert "prints nothing and exits 0" in errs[0] and "compare stderr too" in errs[0]
    assert (ws.tak / "kept" / "tests" / "source" / "tinycalc").read_bytes()[:4] == b"\x7fELF"   # put back
    assert "2 of 12 cases are weak" in tak_brief(ws, "kept.tests")
    base = read_json(keptbook.baseline_path(ws, SUITE))
    assert {e["id"]: e.get("weak") for e in base["excluded"]} == {"runs": "quiet0", "quiet": "quiet1"}

    # the builder makes them strong: compare the output, and stderr for the error
    write_config(ws, config([{**runs, "check": "same"}, {**quiet, "stderr": True}, diffed]))
    assert tak("verify", "kept", "kept.tests", "--ws", root) == 0
    assert tak("kept", "baseline", "tests", "--ws", root) == 0
    base = read_json(keptbook.baseline_path(ws, SUITE))
    assert len(base["cases"]) == 12 and not base["excluded"]
    assert base["cases"]["quiet"]["stderr_n"] == "error: division by zero\n"

    # the first cases are checked by the suite's own check; on the baseline's last try (the phase runs it once the
    # builder is back with it not in place: tak/phases/measure/step_measure.py `_last`) weak cases are left out
    write_config(ws, {**config(), "cases": [runs, *config()["cases"]]})
    assert tak("verify", "kept", "kept.tests", "--ws", root) == 1
    errs = ws.receipt("tests", "kept.tests")["errors"]
    assert errs[0].startswith("case runs: weak: passes when `tinycalc` is replaced") and "A weak case" in errs[1]
    ws.state.setdefault("tests", {})["last"] = ["kept.tests"]
    ws.save()
    assert tak("kept", "baseline", "tests", "--ws", root) == 0
    rec = ws.receipt("tests", "kept.tests.baseline")
    assert (rec["cases"], rec["weak"]) == (9, 1)

    # the shape: programs must be given ([] is allowed), inside the copy, and made by the build
    s = keptbook.suites(ws)[0]
    src = source_half(config())
    assert any('"programs" must list' in e for e in kept.schema(ws, s, {k: v for k, v in src.items()
                                                                        if k != "programs"}))
    assert not kept.schema(ws, s, {**src, "programs": []})
    assert any("not a path inside the copy" in e for e in kept.schema(ws, s, {**src, "programs": ["../x"]}))
    assert any("the target half is written after this one" in e for e in kept.schema(ws, s, config()))
    write_config(ws, {**config(), "programs": ["calc"]})
    assert tak("verify", "kept", "kept.tests", "--ws", root) == 1
    assert "names files source_build did not make" in ws.receipt("tests", "kept.tests")["errors"][0]


def test_guard_protects_kept_files(ws):
    import subprocess
    import sys
    from pathlib import Path

    from conftest import ROOT

    import tak.run.registry as mreg
    mreg.register(ws)
    guard = Path(ROOT) / "hooks" / "guard.py"
    env = {**os.environ, "TAK_REGISTRY": str(mreg.REGISTRY)}

    def denied(rel):
        call = {"tool_name": "Write", "tool_input": {"file_path": str(ws.tak / rel), "content": "x"}}
        out = subprocess.run([sys.executable, str(guard)], input=json.dumps(call), capture_output=True, text=True,
                             env=env, check=False).stdout
        return "deny" in out
    assert denied("kept/results_0.json") and denied("kept/tests/baseline.json") and denied("kept/tests/source/a.c")
    assert not denied("kept/tests/config.json")
    assert denied("kept/map.json") and denied("link/core.json") and denied("wire/kept/tests/target/x")
    assert not denied("wire/kept/tests.json") and not denied("kept/tests/target.json")
    ws.set_phase("testfix")                             # the fix loop's agent owns the suite's commands and cases:
    assert not denied("kept/tests/config.json")         # the answers (the baseline, the old code's copy) stay tak's
    assert denied("kept/tests/baseline.json") and denied("kept/tests/source/a.c")


def test_a_kept_suite_that_calls_the_c_api_is_a_caller(ws):
    """Treat kept suites as callers so their required compatibility layer is planned and build errors are routed."""
    import glob
    from pathlib import Path

    from conftest import analysis
    from helpers.acceptance import plan_calc
    from helpers.flow import plan

    from tak.boundary.callers import kept_callers
    from tak.boundary.exportlayer import export_unit
    from tak.phases.build.verify import verify_plan
    from tak.phases.table import brief
    from tak.source.analyze import keptbook
    for f in glob.glob(str(ws.source_docs / "temp" / "dependency_graphs" / "*.json")):   # CodeWiki gives the kind
        g = json.loads(Path(f).read_text())
        write_json(Path(f), {k: {**v, "component_type": "struct" if k.endswith(("::Node", "::Token")) else "function"}
                             for k, v in g.items()})
    analysis(ws, [{"path": "src/", "role": "migrate"}, {"path": "tests/", "role": "test"},
                  {"path": "Makefile", "role": "build"}],
             [{"path": "tests/", "lang": "c", "drives": "api", "strategy": "keep", "runner": ["cc"], "reason": "r",
               "confidence": "high"}])
    (e,) = kept_callers(ws)
    assert e["kind"] == "c-abi" and {x["name"] for x in e["surface"]} == {"parse_expr", "eval_node", "node_free"}
    assert "**/src/ffi/**" in design.forbidden_allowed_in(ws)
    plan_calc(ws)
    root = json.loads(ws.plan_json("ROOT").read_text())
    r = verify_plan(ws, "ROOT")                               # no exports: advice, not a refusal
    assert not [x for x in r["errors"] if "export" in x] and any('ROOT lists no "exports"' in x["text"]
                                                                 for x in r["lint"])
    assert "The kept test suite `tests/`" in brief(ws, "plan", "ROOT")
    plan(ws, "ROOT", {**root, "owned_files": ["calc/src/ffi/mod.rs"], "api": [],
                      "exports": [{"name": n, "file": "calc/src/ffi/mod.rs"}
                                  for n in ("parse_expr", "eval_node", "node_free")]})
    assert not [x for x in verify_plan(ws, "ROOT")["errors"] if "export" in x]
    s = keptbook.suites(ws)[0]                                       # the target half says what to link
    write_json(keptbook.config_path(ws, s), {"suite": "tests/", "needs": ["cc"], "source_build": "true",
                                      "cases": [{"id": "x", "cmd": "true", "check": "exit"}]})
    ws.write_receipt("tests", keptbook.uid_of(s), True, {})
    assert [keptbook.target_uid(s) for s in keptbook.suites(ws)] == ["kept.tests.target"]
    assert "This suite calls the code through c-abi" in brief(ws, "tests", "kept.tests.target")
    assert "The layer gives those same names in the old language" in brief(ws, "tests", "kept.tests.target")
    assert "the suite's target build leaves that file out" in brief(ws, "tests", "kept.tests.target")
    assert "calls the code through" not in brief(ws, "tests", "kept.tests")
    write_json(kepttarget.results_path(ws, 0), {"total": 1, "passed": 0, "failures": [], "suites": {},
                                       "build_errors": [{"suite": "tests/", "exit_code": 1,
                                                         "tail": "ld: cannot find target/release/libcalc.a"}]})
    (item,) = kepttarget.failures(ws, 0)
    assert item["candidates"] == [{"unit": export_unit(ws), "score": 1.0}] and export_unit(ws)


def test_a_run_with_no_test_to_translate_has_no_test_build_failure(ws, monkeypatch):
    """Skip translated-test execution when analysis leaves no tests to translate; do not invent a build failure."""
    from tak.core.util import write_json
    from tak.testing.translated import testcmd, tests, testunits
    monkeypatch.setattr(testcmd, "test_command", lambda prof, d, f="": "echo 'error: no tests to run' >&2; exit 4")
    write_json(testunits.tests_dir(ws) / "inventory.json", {"at": "x", "total_files": 0, "units": []})
    d = tests.run_tests(ws, 0)
    assert d["total"] == 0 and "build_error" not in d and "no translated tests" in d["none"]
    assert tests.failures(ws, 0) == []
    # once a translated test file exists, the same exit is a build error again
    (ws.target / "tests").mkdir(parents=True, exist_ok=True)
    (ws.target / "tests" / "t.rs").write_text("#[test] fn t() {}\n")
    testunits.register(ws, "t.x", ["tests/t.rs"])
    d = tests.run_tests(ws, 1)
    assert "no tests to run" in d["build_error"] and "none" not in d
    assert [i["key"] for i in tests.failures(ws, 1)] == ["tests:build"]
