"""Drive the whole phase machine with simulated agents (no LLM, fake toolchain)."""

import json
import os
import re
import stat

import helpers.flow
import pytest
from conftest import HERE, configure, drop_materials
from helpers.actions import tally
from helpers.flow import (
    FILES,
    INT,
    do_plans,
    last_try,
    nxt,
    run_job,
    tak,
    units_of,
    write,
)
from helpers.snapshot import same_as_golden
from helpers.testmaps import submit_map

from tak.core.util import read_json, write_json
from tak.phases.common import master
from tak.phases.measure.loops import TESTFIX
from tak.phases.table import brief
from tak.source import moduletree

GOLDEN = HERE / "golden" / "full_flow_trace.json"
TALLY = HERE / "golden" / "full_flow_tally.json"
STAMP = re.compile(r"_\d{4}-\d\d-\d\dT\d{6}(-\d+)?")


NO_CORPUS = "this test is about the hand-written cases (corpus: tests/testing/test_corpus.py)"


def golden(ws, trace, route="workflow"):
    """The run's steps and the files it left in .tak, the same as recorded (TAK_GOLDEN=update records, on the Workflow
    route). The process route (tak/driver/swarm.py) must give the same: its units files are the workflow scripts, and
    what only it writes is left out (its agents' logs; env.sh, the PATH tak gives an agent it starts). On the
    Workflow route one dispatch is the process route's too, the fix loop's master (tak/phases/common/fixloop.py): read alike."""
    files = sorted(STAMP.sub("_<t>", str(f.relative_to(ws.tak))) for f in ws.tak.rglob("*")
                   if f.is_file() and "locks" not in f.parts and f.name != "locks.jsonl"   # (a lock held a second
                   # or longer is written there: on a busy machine, not on an idle one)
                   and f.relative_to(ws.tak).parts[:2] != ("rules", "profiles"))    # the run's copy of the profiles
    files = sorted(re.sub(r"^(wf/.*)\.json$", r"\1.js", f) for f in files
                   if not f.startswith("logs/agents/") and f != "env/env.sh")
    got = {"steps": trace, "tak_files": files}
    if os.environ.get("TAK_GOLDEN") == "update" and route == "workflow":
        GOLDEN.parent.mkdir(exist_ok=True)
        GOLDEN.write_text(json.dumps(got, indent=1) + "\n")
    want = json.loads(GOLDEN.read_text())
    assert got["steps"] == want["steps"]
    from collections import Counter
    more, less = Counter(got["tak_files"]) - Counter(want["tak_files"]), Counter(want["tak_files"]) - Counter(got["tak_files"])
    assert got["tak_files"] == want["tak_files"], f"more: {dict(more)}, less: {dict(less)}"
    same_tally(ws)
    if route == "workflow":         # last: building the briefs writes files the list above would see
        same_as_golden("full_flow", ws, ws.root.parent)


def same_tally(ws):
    got = tally(ws)
    if os.environ.get("TAK_GOLDEN") == "update":
        TALLY.write_text("{\n" + ",\n".join(f" {json.dumps(k)}: {json.dumps(v)}" for k, v in got.items()) + "\n}\n")
    assert got == json.loads(TALLY.read_text())


@pytest.mark.parametrize("route", ["workflow", "process"])
def test_full_flow(ws, monkeypatch, route):
    """The whole run, on both ways of starting the agents: the Workflow tool, or tak itself (the run's agent program
    a fake one, tests/conftest.py). The same steps, the same files, the same tries for every unit."""
    if route == "process":
        configure(ws, harness="fake")
    trace = []
    monkeypatch.setattr(helpers.flow, "TRACE", trace)
    root = str(ws.root)
    configure(ws, acceptance={"kind": "off"})               # acceptance tests: tests/testing/test_acceptance.py
    # ---------------- deps: tiny-c only uses the C standard library -> passes straight through
    a = nxt(ws)
    assert ws.state["phase"] == "deps" and a["action"] == "job" and "deps scan" in a["cmd"]
    assert tak("deps", "scan", "--ws", root) == 0
    assert read_json(ws.tak / "deps" / "draft.json")["packages"] == []
    # ---------------- plan (top-down, level-synchronous)
    a = do_plans(ws)
    assert ws.state["phase"] == "scaffold"
    us = {u["id"]: u for u in units_of(a)}
    assert set(us) == {"Lexer", "Parser", "Evaluator", "CLI", "int.ROOT", "int.Expression_Frontend"}
    assert us["Lexer"]["deps"] == [] and set(us["int.Expression_Frontend"]["deps"]) == {"Lexer", "Parser"}

    # ---------------- scaffold: stubs + wiring (no stubs in wiring), then the compile gate
    for n, fs in {**FILES, **INT}.items():
        for f in fs:
            write(ws, f, ("todo!()\n" if n in FILES else "pub mod x;\n") if f.endswith(".rs") else "[package]\n")
    a = nxt(ws)
    assert a["action"] == "job" and "verify scaffold gate" in a["cmd"]
    write(ws, "calc/src/lib.rs", "COMPILE_ERROR\n")
    assert tak("verify", "scaffold", "gate", "--ws", root) == 1
    a = nxt(ws)
    assert a["action"] == "workflow" and [u["id"] for u in units_of(a)] == ["gate"]
    write(ws, "calc/src/lib.rs", "pub mod frontend;\n")
    assert tak("verify", "scaffold", "gate", "--ws", root) == 0

    # ---------------- implement (DAG)
    a = nxt(ws)
    assert ws.state["phase"] == "implement"
    us = {u["id"]: u for u in units_of(a)}
    assert us["Parser"]["deps"] == ["Lexer"]
    # small leaf (models.small_leaf): the tier `mid`, named by the run's agent program (the fake card on the process
    # route has names of its own)
    mid = {"workflow": "claude-sonnet-5-5", "process": "fake-mid"}[route]
    assert us["Lexer"]["model"] == mid
    from tak.driver import dispatch
    assert dispatch.load(ws, a["label"])["models"]["Lexer"]["size"] <= 6000
    assert us["CLI"]["deps"] == []                 # it calls the Evaluator and the Parser: no plan wrote a wait
    assert set(us["int.ROOT"]["deps"]) >= {"CLI", "int.Expression_Frontend", "Lexer"}
    for n, fs in FILES.items():
        for f in fs:
            write(ws, f, f"// {n}\npub fn run() {{}}\n")
    write(ws, FILES["Evaluator"][0], "COMPILE_ERROR\npub fn eval() { todo!() }\n")
    a = nxt(ws)
    assert a["action"] == "job" and "settle implement " in a["cmd"]      # one job, the units to check in its command
    assert tak("settle", "implement", "--ws", root) == 2                 # no unit named: an error, nothing built
    assert tak("settle", "nosuchphase", "Lexer", "--ws", root) == 2      # no check known for it: the same
    assert ws.receipt("implement", "Lexer") is None
    assert run_job(a) == 0
    assert ws.is_done("implement", "Lexer") and not ws.is_done("implement", "Evaluator")
    rc = ws.receipt("implement", "Evaluator")
    errs = rc["errors"]
    assert "[build] build errors" in errs and not any("stub marker" in e for e in errs)
    assert any("stub marker" in x["text"] for x in rc["lint"])          # advice: the build is what fails it
    assert not ws.is_done("implement", "int.ROOT")      # whole build is red
    a = nxt(ws)
    assert sorted(u["id"] for u in units_of(a)) == ["Evaluator", "int.ROOT"]
    write(ws, FILES["Evaluator"][0], "pub fn eval() -> f64 { 1.0 }\n")
    assert tak("settle", "implement", "Evaluator", "int.ROOT", "--ws", root) == 0

    # ---------------- done is the build and the declared tests; a stub left is advice: no
    # finishing step, no sweep; the warnings book and REPORT.md say what tak's rules still see
    write(ws, FILES["Lexer"][0], "pub fn lex() { todo!() }\n")
    from tak.phases.build.verify import code_advice
    assert list(code_advice(ws)) == ["Lexer"] and "stub marker" in code_advice(ws)["Lexer"][0]
    from tak.run import trust
    # Evaluator's stub line cleared when its code was fixed; the Lexer stub came after its receipt (the fresh scan
    # above and REPORT.md see it): no line is left
    assert trust.counts(ws) == {}
    assert not (ws.tak / "receipts" / "complete").exists()

    # ---------------- the measure: one agent builds all of it (tak/phases/measure/step_measure.py): the translated tests, the
    # difftest harness; tak only wrote the list of the tests to translate
    a = nxt(ws)
    assert ws.state["phase"] == "tests" and a.get("swarm_job")        # a process of its own, whatever the route
    assert [(u["id"], u["kind"], u["agent"], u["agent_type"]) for u in units_of(a)] == [
        ("master", "master", "measure-master", "unit-master")]
    from tak.phases.measure import measure
    assert [p.key for p in measure.todo(ws, "tests")] == ["difftest.source", "difftest.harness",
                                                          "t.tests_test_eval.c", "gate"]
    inv = read_json(ws.tak / "tests" / "inventory.json")
    assert [u["source_files"] for u in inv["units"]] == [["tests/test_eval.c"]] and "est_cases" not in inv
    cases = ["test_precedence", "test_parens", "test_negation", "test_div_zero", "test_syntax_error"]
    write(ws, "calc/tests/eval.rs", "".join(f"#[test] fn {c}(){{}}\n" for c in cases))
    assert tak("tests", "register", "t.tests_test_eval.c", "calc/tests/eval.rs", "--ws", root) == 0
    submit_map(ws, "t.tests_test_eval.c", {c: [c] for c in cases})
    assert tak("verify", "tests", "t.tests_test_eval.c", "--ws", root) == 0
    # harness: source is really compiled from the scratch copy; target "binary" is a script
    dt = ws.tak / "difftest"
    write_json(dt / "config.json", {"corpus_none_reason": NO_CORPUS, "source_build": "make -s tinycalc",
                                    "programs": {"calc": {"source": "tinycalc"}}})
    impl = "#!/bin/sh\ncase \"$1\" in *'/0'*) echo 'error: div by zero'; exit 1;; esac\necho 7\n"
    write(ws, "bin/tinycalc", impl)
    os.chmod(ws.target / "bin/tinycalc", stat.S_IRWXU)
    for i, expr in enumerate(["1+2*3", "7", "3+4", "14/2", "1/0"]):
        write_json(dt / "cases" / f"c{i}.json", {"id": f"c{i}", "args": [expr]})
    assert tak("verify", "harness", "source", "--ws", root) == 0     # the old code alone: no target key, none run
    assert not (ws.source / "tinycalc").exists()          # never built inside the source
    cfg = read_json(dt / "config.json")
    write_json(dt / "config.json", {**cfg, "target_build": "",
                                    "programs": {"calc": {**cfg["programs"]["calc"], "target": "bin/tinycalc"}}})
    assert tak("verify", "harness", "--ws", root) == 0
    assert tak("verify", "tests", "gate", "--ws", root) == 0
    # it hands in: every part is in place, and tak's own measures of the measure (the runner's list against the
    # map, what the difftest reaches) find nothing
    assert tak("verify", "master", "tests", "--ws", root) == 0
    rc = ws.receipt("tests", "master")
    assert rc["left"] == [] and rc["found"] == [] and ws.is_done("tests", "confirm")

    # ---------------- test-fix loop
    write(ws, ".fake_tests.json", json.dumps({"test_precedence": True, "test_div_zero": False}))
    a = nxt(ws)
    assert ws.state["phase"] == "testfix" and "check run 0" in a["cmd"]
    assert tak("check", "run", "0", "--ws", root) == 0
    dr = read_json(dt / "results_0.json")
    assert dr["total"] == 5 and dr["matched"] == 4 and dr["mismatches"][0]["id"] == "c4"
    # one agent owns the loop from here: it reads what fails, fixes, measures round 1 itself, and hands in
    from helpers.fixloop import master_returns

    a = nxt(ws)
    assert master.failing(ws, TESTFIX, 0)["failing"] == {"difftest": ["diff:c4"], "test": ["test:calc/eval_tests$test_div_zero"]}

    def fix():
        write(ws, "bin/tinycalc", impl.replace("div by zero", "division by zero"))
        write(ws, ".fake_tests.json", json.dumps({"test_precedence": True, "test_div_zero": True}))
    assert master_returns(ws, a, fix=fix) == 1
    a = nxt(ws)
    assert ws.state["phase"] == "materials" and ws.state["testfix"]["round"] == 1
    drop_materials(ws)
    a = nxt(ws)
    assert ws.state["phase"] == "report" and "report" in a["cmd"]
    assert tak("report", "--ws", root) == 0
    a = nxt(ws)
    assert a["action"] == "done"
    rep = (ws.root / "REPORT.md").read_text()
    assert "| 1 | 100.00% | 5/5 |" in rep and "- 1 units with advice now: stub 1." in rep
    assert "`Lexer`: [stub] calc/src/frontend/lexer.rs still contains stub marker 'todo!('" in rep
    assert "## Contracts" in rep and "No unit's code breaks a contract" in rep
    assert "## Run log" in rep and "## Models" in rep and "| Difftest | 5/5 matched" in rep
    rl = read_json(ws.tak / "runlog.json")
    assert rl["tests"]["pass_rate"] == 1.0 and rl["stubs"]["advice_units"] == 1
    ft = {g["model"]: g for g in rl["first_try"]}
    assert ft[mid]["size"].startswith("small") and "First try of implementer units" in rep
    hist = ws.state["testfix"]["history"]               # each round: how long each measure took, what none counts
    assert {"tests", "difftest"} <= set(hist[0]["seconds"]) and all(h["uncounted"] == 0 for h in hist)
    golden(ws, trace, route)


def test_a_harness_whose_build_fails_is_told_the_build_output(ws):
    """Include each failed harness build's output in the builder's feedback."""
    from helpers.acceptance import plan_calc
    plan_calc(ws)
    ws.set_phase("tests")
    dt = ws.tak / "difftest"
    write_json(dt / "config.json", {"corpus_none_reason": NO_CORPUS, "source_build": "make -s tinycalc",
                                    "target_build": "echo 'stat ./cmd/the_bridge: directory not found' >&2; exit 1",
                                    "programs": {"calc": {"source": "tinycalc", "target": "bin/tinycalc",
                                                          "no_errors_reason": "a test of the message"}}})
    for i in range(5):
        write_json(dt / "cases" / f"c{i}.json", {"id": f"c{i}", "args": [str(i)]})
    assert tak("verify", "harness", "--ws", str(ws.root)) == 1
    errs = " ".join(ws.receipt("tests", "difftest.harness")["errors"])
    assert "target build failed" in errs and "cmd/the_bridge: directory not found" in errs
    assert "programs missing: []" not in errs


def test_a_harness_blocked_by_the_target_build_is_checked_again_when_a_round_builds(ws):
    """Recheck an unverified harness when the target becomes buildable in a test round."""
    from helpers.acceptance import plan_calc

    from tak.run import trust
    from tak.testing.diff import difftest
    root = str(ws.root)
    plan_calc(ws)
    ws.set_phase("tests")
    dt = ws.tak / "difftest"
    write_json(dt / "config.json", {"corpus_none_reason": NO_CORPUS, "source_build": "make -s tinycalc",
                                    "target_build": "test ! -f broken",
                                    "programs": {"calc": {"source": "tinycalc", "target": "bin/tinycalc",
                                                          "no_errors_reason": "a test of the re-check"}}})
    write(ws, "bin/tinycalc", "#!/bin/sh\necho 7\n")
    os.chmod(ws.target / "bin/tinycalc", stat.S_IRWXU)
    for i in range(5):
        write_json(dt / "cases" / f"c{i}.json", {"id": f"c{i}", "args": [str(i)]})
    write(ws, "broken", "")                                   # the code units' code does not build yet
    assert tak("verify", "harness", "--ws", root) == 1
    assert ws.receipt("tests", "difftest.harness")["blocked_by"] == "target build"
    ws.set_phase("testfix")
    (ws.target / "broken").unlink()                           # round 0's fixers made it build
    data = difftest.round_cases(ws, 0)
    assert "skipped" not in data and data["total"] == 5
    assert ws.is_done("tests", "difftest.harness")
    assert not [x for x in trust.lines(ws) if x.get("kind") == "testfix.difftest_not_run"]
    # a harness that fails for its own reason stays out
    ws.write_receipt("tests", "difftest.harness", False, {"errors": ["case c0: bad"]})
    data = difftest.round_cases(ws, 1)
    assert data.get("skipped") and not ws.is_done("tests", "difftest.harness")


def test_root_code_is_a_unit_of_its_own_and_wiring_has_no_stubs(ws):
    """Code that belongs to no module (a C-ABI layer) is ROOT's own impl unit: it calls into every module (their
    contracts are in its brief) and waits for none, since no plan wrote a wait; the ROOT wiring waits for it.
    An integration file with a stub left in it is unfinished, like any other code."""
    from helpers.acceptance import plan_calc

    from tak.phases.build.verify import code_advice
    from tak.units.plan import build_units
    plan_calc(ws)
    write_json(ws.plan_json("ROOT"), {**read_json(ws.plan_json("ROOT")), "owned_files": ["calc/src/ffi.rs"],
                                      "api": []})
    write(ws, "calc/src/ffi.rs", "pub fn x() {}\n")
    assert tak("verify", "plan", "ROOT", "--ws", str(ws.root)) == 0
    us = {u.id: u for u in build_units(ws, moduletree.tree(ws))}
    assert us["ROOT"].deps == []
    assert set(us["ROOT"].uses) == {"Lexer", "Parser", "Evaluator", "CLI", "int.Expression_Frontend"}
    assert "ROOT" in us["int.ROOT"].deps
    assert code_advice(ws) == {}
    write(ws, "calc/src/lib.rs", "pub mod frontend;\npub fn api() { todo!() }\n")
    assert list(code_advice(ws)) == ["int.ROOT"]
    assert tak("verify", "implement", "int.ROOT", "--ws", str(ws.root)) == 0    # a stub: advice, for the review
    assert any("stub marker" in x["text"] for x in ws.receipt("implement", "int.ROOT")["lint"])


def test_a_module_that_names_root_waits_for_roots_base_units(ws, monkeypatch):
    """A module waits for ROOT's code only where its plan names ROOT, and then for ROOT's "base" units; that modules
    use ROOT's code (the source graph) makes no one wait and asks for no base unit. Dependency cycles are reported
    with unit and plan-file details."""
    import pytest
    from helpers.acceptance import plan_calc

    from tak.core.util import TakError
    from tak.source.tree import ModuleTree
    from tak.units.plan import Unit, build_units, topo

    def lint(node):
        return " ".join(x["text"] for x in ws.receipt("plan", node).get("lint") or [])
    root = str(ws.root)
    plan_calc(ws)
    sc = read_json(ws.plan_json("ROOT"))
    write_json(ws.plan_json("ROOT"), {**sc, "owned_files": ["calc/src/ffi.rs", "calc/src/shared.rs"], "api": []})
    assert tak("verify", "plan", "ROOT", "--ws", root) == 0              # the graph shows no module using ROOT
    ev = read_json(ws.plan_json("Evaluator"))
    write_json(ws.plan_json("Evaluator"), {**ev, "depends_on": ["ROOT"]})
    assert tak("verify", "plan", "Evaluator", "--ws", root) == 0        # waits for ROOT's base: there is none
    assert "[plan.root_dep] depends_on names ROOT" in lint("Evaluator")
    monkeypatch.setattr(ModuleTree, "root_users", property(lambda self: {"Evaluator": ["src/eval.c::eval_node"]}))
    assert tak("verify", "plan", "ROOT", "--ws", root) == 0 and "base" not in lint("ROOT")    # no advice asks for one
    units = [{"id": "ROOT__base", "base": True, "owned_files": ["calc/src/shared.rs"]},
             {"id": "ROOT__top", "owned_files": ["calc/src/ffi.rs"]}]
    api = [{"source": "eval_node", "target": "eval_node", "file": "calc/src/shared.rs"}]
    write_json(ws.plan_json("ROOT"), {**sc, "units": units, "api": api})
    assert tak("verify", "plan", "ROOT", "--ws", root) == 0
    assert tak("verify", "plan", "Evaluator", "--ws", root) == 0 and "[plan.root_dep]" not in lint("Evaluator")
    us = {u.id: u for u in build_units(ws, moduletree.tree(ws))}
    assert us["ROOT__base"].deps == [] and us["Evaluator"].deps == ["ROOT__base"]
    assert us["ROOT__top"].deps == [] and "Evaluator" in us["ROOT__top"].uses    # ROOT's other code waits for no one
    write_json(ws.plan_json("Evaluator"), ev)                    # the plan no longer names ROOT: no wait, a note
    us = {u.id: u for u in build_units(ws, moduletree.tree(ws))}
    assert us["Evaluator"].deps == [] and "ROOT__base" in us["Evaluator"].uses
    write_json(ws.plan_json("Evaluator"), {**ev, "depends_on": ["ROOT"]})
    order = [u.id for u in topo(build_units(ws, moduletree.tree(ws)))]
    assert order.index("ROOT__base") < order.index("Evaluator")
    # the base unit waits for a module that waits for it: a loop, the planner's to fix
    write_json(ws.plan_json("ROOT"), {**sc, "units": [{**units[0], "deps": ["Evaluator"]}, units[1]],
                                      "api": [{**api[0], "file": "calc/src/shared.rs"}]})
    assert tak("verify", "plan", "ROOT", "--ws", root) == 1
    assert "[plan.cycle]" in ws.receipt("plan", "ROOT")["errors"][0]
    with pytest.raises(TakError, match=r"dependency cycle: a -> b -> a .*\.tak/plan/A\.json, \.tak/plan/B\.json"):
        topo([Unit("a", "impl", "A", [], ["b"]), Unit("b", "impl", "B", [], ["a"])])


def test_api_map_is_checked_at_plan(ws):
    """The api map at plan time: advice to the planner on what it names (`plan.api`), a refusal only of a shape the
    steps after cannot read. Whether the code defines each item is the build's, the tests' and the review's to say."""
    from helpers.acceptance import plan_calc

    root = str(ws.root)
    plan_calc(ws)
    sc = read_json(ws.plan_json("Evaluator"))
    def advice():                 # the api map at plan time is advice (`plan.api`): never a refusal
        assert tak("verify", "plan", "Evaluator", "--ws", root) == 0
        return [x["text"] for x in ws.receipt("plan", "Evaluator")["lint"] if x["check"] == "plan.api"]
    write_json(ws.plan_json("Evaluator"), {**sc, "api": [{"source": "no_such_name", "target": "eval", "file": "calc/src/main.rs"}]})
    said = advice()
    assert any("not one of this node's implementation files" in e for e in said)
    assert any("'no_such_name' is not in the source code" in e for e in said)
    write_json(ws.plan_json("Evaluator"), {**sc, "api": [{"source": "eval_node", "target": "Node (PartialEq derive)",
                                                         "file": "calc/src/eval.rs"}]})
    assert "is not an item path" in advice()[0]                                # semver4j: Range.equals -> prose
    del sc["api"]
    write_json(ws.plan_json("Evaluator"), sc)
    assert '"api" missing' in advice()[0]
    write_json(ws.plan_json("Evaluator"), {**sc, "api": "eval_node"})       # its shape: the steps after read it
    assert tak("verify", "plan", "Evaluator", "--ws", root) == 1
    assert "[plan.shape] api must be a list" in ws.receipt("plan", "Evaluator")["errors"][0]
    write_json(ws.plan_json("Evaluator"), {**sc, "api": [{"source": "eval_node", "target": "Node::eval",
                                                         "file": "calc/src/eval.rs"}]})
    assert tak("verify", "plan", "Evaluator", "--ws", root) == 0
    assert not [x for x in ws.receipt("plan", "Evaluator").get("lint") or [] if x["check"] == "plan.api"]


def test_status_counts_units_of_every_phase(ws):
    """The runner's progress check reads `tak status`: a unit settled in the tests phase must change it."""
    from tak.cli.report.status import status
    before = status(ws).get("receipts", {})
    ws.write_receipt("tests", "t.a", True, {})
    ws.write_receipt("tests", "gate", False, {})
    after = status(ws)["receipts"]
    assert after != before and after["tests"] == {"ok": 1, "failed_verify": 1}


def test_stop_after(ws):
    """stop_after: the run stops once it moves past the phase; clearing the key goes on from there."""
    root = str(ws.root)
    assert tak("init", str(ws.source), "--pair", "fake-rust", "--out", root, "--set", "stop_after=nope") == 2
    assert tak("init", str(ws.source), "--pair", "fake-rust", "--out", root, "--set", "stop_after=deps") == 0
    a = nxt(ws)
    assert a["action"] == "job" and "deps scan" in a["cmd"]       # still in deps: no stop yet
    assert tak("deps", "scan", "--ws", root) == 0
    a = nxt(ws)
    assert a["action"] == "stop" and a["kind"] == "stop_after" and ws.state["phase"] == "plan"
    assert not list((ws.tak / "dispatch").glob("plan/*.json"))   # nothing of plan was sent out
    from tak.cli.report.status import status
    assert status(ws)["stopped_after"] == "deps"
    assert tak("init", str(ws.source), "--pair", "fake-rust", "--out", root, "--set", "stop_after=") == 0
    a = nxt(ws)
    assert a["action"] == "workflow" and [u["id"] for u in units_of(a)] == ["ROOT"]
    assert status(ws)["stopped_after"] is None


def test_clone(ws, tmp_path):
    """A clone runs on its own: its paths point at itself, the original is not touched, the phase can be set."""
    import tak.run.registry as mreg
    import tak.run.ws as mws
    root = str(ws.root)
    a = nxt(ws)
    assert "deps scan" in a["cmd"]                       # a job offered: job.json names the workspace
    write_json(ws.tak / "runlog" / "runs" / "r1.json", {"at": "2026-01-01T00:00:00", "cost_usd": 1.5, "models": {}})
    out = tmp_path / "clone"
    assert tak("clone", str(out), "--phase", "plan", "--ws", root) == 0
    c = mws.Workspace(out)
    # the original run's cost came with the copy: the clone counts from when it was made, and says the rest
    from tak.cli.report.runlog import _cost
    from tak.cli.report.status import status
    assert status(ws)["cost_usd"] == 1.5 and "cost_usd_before_clone" not in status(ws)
    assert "cost_usd" not in status(c) and status(c)["cost_usd_before_clone"] == 1.5
    assert _cost(c)["total_usd"] == 0 and _cost(c)["inherited"]["total_usd"] == 1.5
    assert c.state["phase"] == "plan" and ws.state["phase"] == "deps"
    assert c.source == ws.source
    assert root not in (c.tak / "job.json").read_text() and str(out) in (c.tak / "job.json").read_text()
    assert str(out) in read_json(mreg.REGISTRY)
    assert tak("clone", str(out), "--ws", root) == 2      # not over a clone that is there
    a = nxt(c)
    assert a["action"] == "workflow" and [u["id"] for u in units_of(a)] == ["ROOT"]
    assert str(out) in a["script_path"]


def test_harness_source_program_that_cannot_start(ws):
    """A source program the OS cannot run (a script with no #! or exec bit) fails the harness check, and a test
    round leaves such cases out instead of counting them as mismatches."""
    from helpers.acceptance import plan_calc

    from tak.testing.diff import difftest
    root = str(ws.root)
    ws.state["config"]["acceptance"] = {"kind": "off"}
    plan_calc(ws)
    ws.set_phase("tests")
    dt = ws.tak / "difftest"
    write_json(dt / "config.json", {"corpus_none_reason": NO_CORPUS, "source_build": "printf 'echo 7\\n' > driver.sh", "target_build": "",
                                    "programs": {"calc": {"source": "driver.sh", "target": "bin/tinycalc"}}})
    write(ws, "bin/tinycalc", "#!/bin/sh\necho 7\n")
    os.chmod(ws.target / "bin/tinycalc", stat.S_IRWXU)
    for i in range(5):
        write_json(dt / "cases" / f"c{i}.json", {"id": f"c{i}", "args": [str(i)]})
    assert tak("verify", "harness", "--ws", root) == 1
    assert any(e.startswith("[diff.unanswered]") and "5 did_not_run" in e and "#! line" in e
               for e in ws.receipt("tests", "difftest.harness")["errors"])
    d = difftest.run_cases(ws, 7)
    assert d["total"] == 0 and d["mismatches"] == [] and len(d["source_did_not_run"]) == 5
    write_json(dt / "config.json", {"corpus_none_reason": NO_CORPUS, "source_build": "printf '#!/bin/sh\\necho 7\\n' > driver.sh && chmod +x driver.sh",
                                    "target_build": "",
                                    "programs": {"calc": {"source": "driver.sh", "target": "bin/tinycalc"}}})
    assert tak("verify", "harness", "--ws", root) == 0


def test_a_difftest_case_that_passes_on_a_program_that_does_nothing_goes_back(ws):
    """A difftest case is weak when its compared fields still match the source's with the program replaced by a
    program that does nothing (here: only the exit code of a division by zero, which a program that exits 1 gives
    too). The harness's verify step names it while the builder has tries; on its last try it passes, and each round
    leaves the weak case out instead of counting it."""
    from helpers.acceptance import plan_calc

    from tak.testing.diff import difftest
    root = str(ws.root)
    ws.state["config"]["acceptance"] = {"kind": "off"}
    plan_calc(ws)
    ws.set_phase("tests")
    dt = ws.tak / "difftest"
    write_json(dt / "config.json", {"corpus_none_reason": NO_CORPUS, "source_build": "make -s tinycalc", "target_build": "",
                                    "programs": {"calc": {"source": "tinycalc", "target": "bin/tinycalc"}}})
    write(ws, "bin/tinycalc", "#!/bin/sh\necho 7\n")
    os.chmod(ws.target / "bin/tinycalc", stat.S_IRWXU)
    for i, e in enumerate(["1+2*3", "7", "3+4", "14/2", "2*3"]):
        write_json(dt / "cases" / f"c{i}.json", {"id": f"c{i}", "args": [e]})
    write_json(dt / "cases" / "div0.json", {"id": "div0", "args": ["1/0"], "compare": ["exit_code"]})
    assert tak("verify", "harness", "--ws", root) == 1
    errs = ws.receipt("tests", "difftest.harness")["errors"]
    assert errs[0] == ("case div0: weak: its compared fields match the source's when `calc` is replaced by a program "
                       "that prints nothing and exits 1") and errs[1].startswith("A weak case")
    d = difftest.run_cases(ws, 0)
    assert d["weak"] == ["div0"] and d["total"] == 5 and d["matched"] == 4         # 7 for 1+2*3, 7, 3+4, 14/2
    last_try(ws, "tests", "difftest.harness")          # the builder's last try
    assert tak("verify", "harness", "--ws", root) == 0
    write_json(dt / "cases" / "div0.json", {"id": "div0", "args": ["1/0"]})          # stdout too: strong
    assert difftest.source_check(ws) == ([], [])


def test_a_module_file_owns_the_folder_of_its_name(ws, monkeypatch):
    """Recognize target module-directory layouts and treat placement outside the suggested directory as advice."""
    import dataclasses

    from helpers.acceptance import plan_calc

    from tak.core.paths import under_module
    from tak.phases.build.verify import verify_plan
    assert under_module("src/a/b.rs", "src/a.rs", True) and not under_module("src/a/b.rs", "src/a.rs")
    assert not under_module("src/ab/c.rs", "src/a.rs", True) and under_module("src/a.rs", "src/a.rs", True)
    plan_calc(ws)
    sc = json.loads(ws.plan_json("Evaluator").read_text())
    tm = sc["target_module"]
    assert tm.endswith(".rs")
    write_json(ws.plan_json("Evaluator"), {**sc, "units": [
        {"id": "Evaluator__core", "sources": ["src/eval.c"], "owned_files": [tm], "summary": "the evaluator"},
        {"id": "Evaluator__ops", "sources": [], "owned_files": [tm[:-3] + "/ops.rs"], "summary": "the operators"}]})
    rc = verify_plan(ws, "Evaluator")
    assert rc["ok"] and any("[plan.place]" in x["text"] and "outside target_module" in x["text"] for x in rc["lint"])
    prof = ws.profile
    rust = dataclasses.replace(prof, target=dataclasses.replace(prof.target, module_dir=True))
    monkeypatch.setattr(type(ws), "profile", property(lambda self: rust))
    rc = verify_plan(ws, "Evaluator")
    assert rc["ok"] and not any("[plan.place]" in x["text"] for x in rc.get("lint") or []), rc
    assert "keeps its submodules in the folder of its name" in brief(ws, "plan", "Evaluator")


def _plans_out_of_tries(ws, node: str, sidecar) -> None:
    from helpers.acceptance import plan_calc

    from tak.phases.build.verify import verify_plan
    plan_calc(ws)
    for n in moduletree.tree(ws).nodes:
        assert verify_plan(ws, n)["ok"], n
    if isinstance(sidecar, str):
        ws.plan_json(node).write_text(sidecar)
    else:
        write_json(ws.plan_json(node), sidecar(json.loads(ws.plan_json(node).read_text())))
    assert not verify_plan(ws, node)["ok"]
    for _ in range(ws.config["max_attempts"]):
        ws.bump_attempt("plan", node)
    ws.set_phase("plan")


def test_a_plan_that_fails_after_every_try_is_taken_with_a_warning(ws):
    """Accept a readable plan after retries are exhausted and warn about its remaining validation failures."""
    from tak.run import trust
    _plans_out_of_tries(ws, "Evaluator", lambda sc: {**sc, "depends_on": ["Nowhere"]})
    a = nxt(ws)
    assert a["action"] != "stop" and ws.state["phase"] == "scaffold", a
    assert ws.receipt_state("plan", "Evaluator") == "warned"
    [line] = [x for x in trust.lines(ws) if x["action"] != "lint"]   # ROOT: decisions.none
    assert (line["phase"], line["unit"], line["action"]) == ("plan", "Evaluator", "accepted") and line["errors"]


def test_a_plan_nobody_can_read_is_set_aside(ws):
    """A node's plan that does not load after its tries is set aside (no unit translates its files) and the run goes
    on; the warning says so. ROOT's own plan is the one the run cannot do without: it still stops."""
    from tak.run import trust
    _plans_out_of_tries(ws, "Evaluator", "{not json")
    a = nxt(ws)
    assert a["action"] != "stop" and ws.state["phase"] == "scaffold", a
    assert ws.receipt_state("plan", "Evaluator") == "unreadable" and not ws.plan_json("Evaluator").exists()
    line, graph = [x for x in trust.lines(ws) if x["action"] != "lint"]   # ROOT: decisions.none
    assert line["action"] == "dropped" and "no unit translates" in line["next"]
    # the whole plan's check: the file nobody translates now is named, not left out in silence
    assert (graph["phase"], graph["unit"]) == ("plan", "graph") and "src/eval.c" in graph["errors"][0]


def test_an_unreadable_root_plan_stops_the_run(ws):
    _plans_out_of_tries(ws, "ROOT", "{not json")
    a = nxt(ws)
    assert a["action"] == "stop" and "ROOT plan cannot be read" in a["why"], a


def test_a_unit_out_of_tries_is_delivered_with_a_warning(ws):
    """a unit is done when its files build and its declared tests pass; a stub left is advice.
    The finishing step, the sweep and planning again after it are gone: a unit that still fails after its tries is
    taken as it is when its files are there (the warning says what its check still says), and dropped when they are
    not; the run goes on to the review and the tests."""
    from helpers.acceptance import plan_calc

    from tak.phases.build.verify import verify_plan
    from tak.run import trust
    from tak.units.plan import build_units
    plan_calc(ws)
    for n in moduletree.tree(ws).nodes:
        assert verify_plan(ws, n)["ok"], n
    for u in build_units(ws, moduletree.tree(ws)):
        ws.write_receipt("scaffold", u.id, True, {})
        if u.id not in ("Lexer", "Parser"):
            ws.write_receipt("implement", u.id, True, {})
    ws.write_receipt("scaffold", "gate", True, {})
    write(ws, FILES["Lexer"][0], "COMPILE_ERROR\npub fn lex() { todo!() }\n")
    (ws.target / FILES["Parser"][0]).unlink(missing_ok=True)
    for uid in ("Lexer", "Parser"):
        for _ in range(ws.config["max_attempts"]):
            ws.bump_attempt("implement", uid)
        ws.write_receipt("implement", uid, False, {"errors": ["[build] build errors in owned files"]})
    ws.set_phase("implement")
    nxt(ws)
    ws._state = None
    assert ws.state["phase"] == "tests" and not ws.state.get("replan")
    assert ws.receipt_state("implement", "Lexer") == "warned"           # its file is there: taken as it is
    assert ws.receipt_state("implement", "Parser") == "unreadable"      # its file is missing: dropped
    got = {x["unit"]: x["action"] for x in trust.lines(ws) if x["phase"] == "implement"}
    assert got == {"Lexer": "accepted", "Parser": "dropped"}
    assert not (ws.tak / "receipts" / "complete").exists()


def test_a_scaffold_unit_out_of_tries_is_in_the_warnings(ws):
    """Warn when accepting a scaffold unit after its retries are exhausted."""
    from helpers.acceptance import plan_calc

    from tak.run import trust
    plan_calc(ws)
    ws.set_phase("scaffold")
    a = nxt(ws)
    ids = [u["id"] for u in units_of(a)]
    assert "Lexer" in ids
    for i in ids:
        ws.write_receipt("scaffold", i, i != "Lexer", {"errors": [] if i != "Lexer" else ["Lexer: missing file x.rs"]})
    for _ in range(ws.config["max_attempts"]):
        ws.bump_attempt("scaffold", "Lexer")
    a = nxt(ws)
    assert a["action"] == "job" and "verify scaffold gate" in a["cmd"], a
    assert ws.receipt_state("scaffold", "Lexer") == "warned"
    [line] = trust.lines(ws)
    assert (line["phase"], line["unit"], line["errors"]) == ("scaffold", "Lexer", ["Lexer: missing file x.rs"])
