"""Acceptance tests (end-user use cases): build, needs, record, run, judge, route, report; stubs; mining."""

import dataclasses
import functools
import http.server
import json
import os
import stat
import subprocess
import sys
import threading
import urllib.request
from pathlib import Path
from typing import ClassVar

import pytest
from conftest import ROOT, configure, drop_materials, make_ws
from helpers import flow
from helpers.acceptance import back_cases, plan_calc
from helpers.flow import plan, tak, write
from helpers.measure import hands_in, in_place, the_builder

from tak.core.util import read_json, write_json
from tak.phases.common import master
from tak.phases.measure import measure
from tak.phases.measure.loops import TESTFIX
from tak.phases.table import brief
from tak.source import entrypoints
from tak.testing import acceptance

nxt = functools.partial(flow.nxt, place=False, rows=False)     # `tak next`, the job of either route as it is


def plan_py(ws):
    plan(ws, "ROOT", {"target_module": "", "integration_files": ["Cargo.toml", "tp/src/lib.rs"]})
    for n in ("Config", "Util", "CLI"):
        plan(ws, n, {"target_module": f"tp/src/{n.lower()}.rs", "owned_files": [f"tp/src/{n.lower()}.rs"]})


def builder_out(ws):
    """The tests phase sends the one agent that builds the measure. The parts not under test here (the translated
    tests, the difftest harness) are in place; the acceptance cases are what the test writes, as that agent."""
    a = nxt(ws)
    the_builder(a)
    in_place(ws, but=("acc.",))
    return a


CALC = """#!/bin/sh
case "$1" in
  *'/0'*) echo '{div}'; exit 1;;
  '1+2*3') echo 7;;
  '2+2') echo {sum};;
  *) echo 0;;
esac
echo "key=$ACC_TEST_KEY" >&2
"""


def calc(ws, div="error: div by zero", sum_="7"):
    write(ws, "bin/tinycalc", CALC.format(div=div, sum=sum_))
    os.chmod(ws.target / "bin/tinycalc", stat.S_IRWXU)


def case(ws, cid, **kw):
    write_json(acceptance.base.cases_dir(ws) / f"{cid}.json", {"id": cid, "unit": "acc.calc", "kind": "cli", "program": "calc", **kw})


def test_detect_kind_c(ws):
    assert entrypoints.entry_points(ws) == ["src/main.c::main"]
    assert acceptance.base.detect_kind(ws) == "ask"           # tiny-c: src/main.c::main; the acc.features agent decides


def test_detect_kind_py(pyws):
    assert acceptance.base.detect_kind(pyws) == "ask"         # tiny-py: click main
    pyws.state["config"]["acceptance"] = {"kind": "library"}
    assert acceptance.base.detect_kind(pyws) == "library"     # the config wins


def test_an_entry_is_what_the_profiles_parser_calls_one(tmp_path):
    """Python's profile (the kit's own) calls a module's `main` an entry; a component of that name in the docs is
    not asked, the code is."""
    kws = make_ws(tmp_path, "tiny-py", "python-rust", kit_profiles=True)
    assert entrypoints.entry_points(kws)[0] == "tinypy/cli.py::main"
    cli = kws.source / "tinypy" / "cli.py"
    cli.chmod(0o644)
    cli.write_text(cli.read_text().replace("def main(", "def run("))
    assert "tinypy/cli.py::main" not in entrypoints.entry_points(kws)


def test_detect_kind_library(pyws):
    assert entrypoints.entry_points(pyws) == []           # the fake Python profile has no parser: no entry known
    assert acceptance.base.detect_kind(pyws) == "ask"         # no entry point: the agent still decides, and lists the API
    pyws.state["config"]["acceptance"] = {**pyws.config["acceptance"], "kind": "library"}
    b = brief(pyws, "tests", "acc.features")
    assert "API modules" in b and "vendored" in b       # forced library: the agent still picks the API modules


def test_agent_decides_library(ws, monkeypatch):
    """A `main` that is only a test program: the acc.features agent says library, and mining (turned on) starts."""
    root = str(ws.root)
    configure(ws, acceptance={**ws.config["acceptance"], "mining": True})
    plan_calc(ws)
    ws.set_phase("tests")
    builder_out(ws)
    assert "acc.features" in [p.key for p in measure.todo(ws, "tests")]
    b = brief(ws, "tests", "acc.features")
    assert "src/main.c::main" in b and "fuzzers" in b
    write_json(acceptance.base.features_path(ws), {"kind": "library"})
    assert tak("verify", "acceptance", "acc.features", "--ws", root) == 1         # a reason is required
    assert '"package"' in b and "`yaml` for the package PyYAML" in b
    write_json(acceptance.base.features_path(ws), {"kind": "library", "api_features_none_reason": "a test of something else", "reason": "main.c is a test driver; README shows the API",
                                              "package": "nope", "modules": ["Evaluator", "Nope"]})
    assert tak("verify", "acceptance", "acc.features", "--ws", root) == 1         # API modules must be tree leaves
    errs = ws.receipt("tests", "acc.features")["errors"]
    assert 'is named "nope"' in errs[0] and "unknown modules ['Nope']" in errs[1]  # the package name is in the source
    write_json(acceptance.base.features_path(ws), {"kind": "library", "api_features_none_reason": "a test of something else", "reason": "main.c is a test driver; README shows the API",
                                              "modules": ["Evaluator", "Parser"]})
    assert tak("verify", "acceptance", "acc.features", "--ws", root) == 1
    assert 'give the "package"' in ws.receipt("tests", "acc.features")["errors"][0]
    write_json(acceptance.base.features_path(ws), {"kind": "library", "api_features_none_reason": "a test of something else", "reason": "main.c is a test driver; README shows the API",
                                              "package": "eval", "modules": ["Evaluator", "Parser"]})
    assert tak("verify", "acceptance", "acc.features", "--ws", root) == 0
    assert acceptance.mining.package_name(ws) == "eval"
    assert acceptance.base.detect_kind(ws) == "library"
    mine = next(p for p in measure.todo(ws, "tests") if p.key == measure.MINE)     # mining is on: a part of its own
    assert mine.check == "acceptance mine" and not mine.page
    fs = acceptance.base.features(ws)
    assert fs["reason"].startswith("main.c") and fs["modules"] == ["Evaluator", "Parser"]   # the agent's list is kept
    assert set(acceptance.checks.coverage(ws)) == {"Evaluator", "Parser"}


def test_forced_app_rejects_library(ws):
    configure(ws, acceptance={**ws.config["acceptance"], "kind": "app"})
    assert "skip step 1" in brief(ws, "tests", "acc.features")
    write_json(acceptance.base.features_path(ws), {"kind": "library", "api_features_none_reason": "a test of something else", "reason": "x"})
    assert not acceptance.checks.verify_features(ws)["ok"]


@pytest.mark.parametrize("fix_score", [0.9, 0.2])
def test_app_flow(ws, fix_score):
    root = str(ws.root)
    plan_calc(ws)
    ws.set_phase("tests")
    builder_out(ws)                                       # the one agent that builds the measure: the test is its hands
    assert [p.key for p in measure.todo(ws, "tests")] == ["acc.features"]
    dt = ws.tak / "difftest"
    write_json(dt / "config.json", {"source_build": "make -s tinycalc", "target_build": "",
                                    "programs": {"calc": {"source": "tinycalc", "target": "bin/tinycalc"}}})
    calc(ws)
    assert "user-facing feature" in brief(ws, "tests", "acc.features")
    # ---------------- feature list
    assert tak("verify", "acceptance", "acc.features", "--ws", root) == 1        # nothing written yet
    write_json(acceptance.base.features_path(ws), {"kind": "app", "features": [
        {"id": "eval", "title": "evaluate an expression", "group": "calc"},
        {"id": "errors", "title": "report errors", "group": "calc"},
        {"id": "help", "title": "usage text", "group": "usage", "no_case_reason": "covered by difftest"}],
        "backends": [{"id": "svc", "title": "the sum service, by key"}]})
    assert tak("verify", "acceptance", "acc.features", "--ws", root) == 0
    # the groups the features name are parts now, and the answers a part of their own
    assert [p.key for p in measure.todo(ws, "tests")] == ["acc.calc", "acc.usage", measure.RECORD]
    b = brief(ws, "tests", "acc.calc")
    assert "`eval`" in b and "['calc']" in b and "Never write expected output" in b
    # ---------------- cases (one bad one first)
    case(ws, "add", args=["1+2*3"], covers={"features": ["eval"], "modules": ["Evaluator"]}, judge={"mode": "exact"})
    case(ws, "div0", task="divide by zero", args=["1/0"], covers={"features": ["errors"], "modules": ["CLI"]},
         judge={"mode": "exact", "compare": ["stdout", "exit_code"]})
    case(ws, "live", task="add two numbers with the service key", args=["2+2"], needs={"env": ["ACC_TEST_KEY"]},
         covers={"features": ["eval"], "modules": ["Parser"]}, judge={"mode": "llm", "intent": "prints the sum, 4"})
    assert tak("verify", "acceptance", "acc.calc", "--ws", root) == 1
    errs = ws.receipt("tests", "acc.calc")["errors"]
    assert any("add: missing task" in e for e in errs)
    case(ws, "add", task="evaluate with precedence", args=["1+2*3"], expected="7",
         covers={"features": ["eval"], "modules": ["Nope"]}, judge={"mode": "exact"})
    acceptance.checks.verify_unit(ws, "acc.calc")
    errs = ws.receipt("tests", "acc.calc")["errors"]
    assert any("do not write expected" in e for e in errs) and any("unknown modules ['Nope']" in e for e in errs)
    case(ws, "add", task="evaluate with precedence", args=["1+2*3"],
         covers={"features": ["eval"], "modules": ["Evaluator"]}, judge={"mode": "exact"})
    assert tak("verify", "acceptance", "acc.calc", "--ws", root) == 0
    assert tak("verify", "acceptance", "acc.usage", "--ws", root) == 0          # its feature has a no_case_reason
    # ---------------- every backend needs a live case: the coverage, the agent's own to check
    assert tak("verify", "acceptance", "acc.coverage", "--ws", root) == 1
    assert any("backend 'svc' has no live case" in e for e in ws.receipt("tests", "acc.coverage")["errors"])
    cb = brief(ws, "tests", "acc.coverage")
    assert "live end-to-end case per backend" in cb and "- backend 'svc' has no live case" in cb
    case(ws, "live", task="add two numbers with the service key", args=["2+2"], needs={"env": ["ACC_TEST_KEY"]},
         services=[{"env": "ACC_TEST_URL", "upstream": "https://sum.example/v1"}],
         covers={"features": ["eval"], "modules": ["Parser"], "backends": ["nope"]},
         judge={"mode": "llm", "intent": "prints the sum, 4"})
    assert tak("verify", "acceptance", "acc.coverage", "--ws", root) == 1
    assert any("unknown backends ['nope']" in e for e in ws.receipt("tests", "acc.coverage")["errors"])
    case(ws, "live", task="add two numbers with the service key", args=["2+2"], needs={"env": ["ACC_TEST_KEY"]},
         services=[{"env": "ACC_TEST_URL", "upstream": "https://sum.example/v1"}], env={"ACC_MODEL": "small"},
         covers={"features": ["eval"], "modules": ["Parser"], "backends": ["svc"]},
         judge={"mode": "llm", "intent": "prints the sum, 4"})
    assert tak("verify", "acceptance", "acc.coverage", "--ws", root) == 0
    # ---------------- needs: a how-to first (a part of the measure while this machine lacks one)
    assert "acc.needs" in [p.key for p in measure.todo(ws, "tests")]
    nb = brief(ws, "tests", "acc.needs")
    assert "`env:ACC_TEST_KEY`" in nb and "https://sum.example/v1" in nb and "ACC_MODEL" in nb
    assert "Still missing:\n- env:ACC_TEST_KEY: write an entry" in nb
    # a how-to cut short, or a list: the check says so (it raised), and NEEDS.md is still written without the steps
    gp = acceptance.checks.needs_guide_path(ws)
    gp.write_text("{cut")
    assert tak("verify", "acceptance", "acc.needs", "--ws", root) == 1
    assert acceptance.checks.verify_needs(ws)["errors"][0].startswith(f"{gp} is not JSON: ")
    assert acceptance.checks.write_needs_md(ws, acceptance.checks.unmet(ws)).is_file()
    gp.write_text("[1]")
    assert "write an entry" in acceptance.checks.verify_needs(ws)["errors"][0]
    # the features file read as a list is one with no feature to every reader (they called `.get` on the list)
    fp = acceptance.base.features_path(ws)
    kept_features = fp.read_text()
    fp.write_text("[1]")
    assert acceptance.base.features(ws) == {} and acceptance.base.groups(ws) == {}
    assert not acceptance.checks.verify_features(ws)["ok"]
    fp.write_text(kept_features)
    assert acceptance.checks.verify_features(ws)["ok"]
    gp.unlink()
    write_json(acceptance.checks.needs_guide_path(ws), {"env:ACC_TEST_KEY": {"title": "Sum service key", "steps": ["get one"],
                                                                      "settings": [{"name": "ACC_TEST_KEY"}]}})
    assert tak("verify", "acceptance", "acc.needs", "--ws", root) == 1
    assert "ACC_TEST_URL" in ws.receipt("tests", "acc.needs")["errors"][0]
    write_json(acceptance.checks.needs_guide_path(ws), {"env:ACC_TEST_KEY": {
        "title": "Sum service key", "why": "one case adds numbers on the sum service",
        "steps": ["sign up at sum.example and copy the key", "add the lines below to secrets.env"],
        "settings": [{"name": "ACC_TEST_KEY", "required": True, "meaning": "your key"},
                     {"name": "ACC_TEST_URL", "default": "https://sum.example/v1", "meaning": "the service URL"},
                     {"name": "ACC_MODEL", "default": "small", "meaning": "the model"}]}})
    assert tak("verify", "acceptance", "acc.needs", "--ws", root) == 0
    # ---------------- the answers, from the old program; a case that compares the exit code alone is weak: a
    # program that prints nothing and exits 1 passes it too
    fails = {"task": "divide by zero fails", "args": ["2/0"], "covers": {"features": ["errors"], "modules": ["CLI"]}}
    case(ws, "fails", **fails, judge={"mode": "exact", "compare": ["exit_code"]})
    assert tak("acceptance", "record", "--ws", root) == 0
    exp = read_json(acceptance.base.expected_path(ws, "add"))
    assert exp["stdout"] == "7\n" and exp["exit_code"] == 0 and "weak" not in exp
    assert read_json(acceptance.base.expected_path(ws, "div0"))["exit_code"] == 1
    assert read_json(acceptance.base.expected_path(ws, "fails"))["weak"] == "quiet1"
    assert not (ws.source / "tinycalc").exists()                                  # built in the scratch copy only
    assert back_cases(ws) == {"acc.calc": ["fails", "div0"]}       # what the page of the group shows
    b = brief(ws, "tests", "acc.calc")
    assert "## Weak cases to fix" in b and "`fails`" in b
    assert "## Cases that gave no answer on the source" in b and "- `div0` (fails: `error: division by zero`)" in b
    case(ws, "fails", **fails, judge={"mode": "exact", "compare": ["stdout", "exit_code"]},
         expect_error={"sign": "division by zero", "why": "the user divides by zero and sees an error"})
    assert tak("verify", "acceptance", "acc.calc", "--ws", root) == 1                # div0 is not answered yet
    assert any(e.startswith("[acc.unanswered]") and "1 cases" in e for e in ws.receipt("tests", "acc.calc")["errors"])
    div0 = read_json(acceptance.base.cases_dir(ws) / "div0.json")
    write_json(acceptance.base.cases_dir(ws) / "div0.json", {**div0, "expect_error": {
        "sign": "Segmentation fault", "why": "the user divides by zero and sees an error"}})
    assert tak("verify", "acceptance", "acc.calc", "--ws", root) == 1                # a sign it never printed
    assert any(e.startswith("[acc.expect_error]") for e in ws.receipt("tests", "acc.calc")["errors"])
    write_json(acceptance.base.cases_dir(ws) / "div0.json", {**div0, "expect_error": {
        "sign": "division by zero", "why": "the user divides by zero and sees an error"}})
    assert tak("verify", "acceptance", "acc.calc", "--ws", root) == 0
    assert tak("acceptance", "record", "--ws", root) == 0                           # its new definition is recorded
    assert "weak" not in read_json(acceptance.base.expected_path(ws, "fails")) and not acceptance.run.weak_cases(ws)
    # ---------------- it hands in; then the needs stop for a person (the live case was recorded with no key: the
    # program printed what it prints without one)
    assert hands_in(ws) == 0 and ws.receipt("tests", "master")["found"] == []
    a = nxt(ws)
    assert a["action"] == "review" and a["file"].endswith("NEEDS.md") and "skip unmet" in a["approve"]
    md = Path(a["file"]).read_text()
    assert "## Sum service key" in md and "env:ACC_TEST_KEY" in md and "`live`" in md
    assert "Is `ACC_TEST_KEY` alone enough?** Yes, if the defaults" in md
    assert "ACC_TEST_KEY=<your value>\n# the service URL\n# ACC_TEST_URL=https://sum.example/v1" in md
    assert "1. sign up at sum.example" in md and "beats the case's own default" in md
    (ws.tak / "secrets.env").write_text("# keys\nACC_TEST_KEY='supersecretvalue123'\n")
    # ---------------- round 0: exact pass + exact fail; the llm case waits for the judge
    write(ws, ".fake_tests.json", json.dumps({"test_a": True}))
    a = nxt(ws)
    assert ws.state["phase"] == "testfix" and "check run 0" in a["cmd"] and "acceptance" in a["why"]
    assert tak("check", "run", "0", "--ws", root) == 0
    res = read_json(acceptance.base.acc_dir(ws) / "results_0.json")["cases"]
    assert res["add"]["status"] == "pass" and res["div0"]["status"] == "fail" and res["live"]["status"] == "needs_judge"
    out = (acceptance.base.acc_dir(ws) / "round_0" / "out" / "live.json").read_text()
    assert "supersecretvalue123" not in out and "key=***" in out                  # the secret reached the program, redacted
    # ---------------- the fix loop's one agent: a failing case, and one that waits for a judge
    from helpers.actions import as_workflow
    from helpers.fixloop import master_returns, the_master

    from tak.testing import rounds
    a = as_workflow(nxt(ws))
    the_master(a)
    assert "2 cases fail in round 0 of the measure, 1 wait for a judge" in a["why"]
    b = brief(ws, "testfix", "master")
    assert "## Cases a judge scores" in b and "tak acceptance verdict <n> <case>" in b
    assert "tak acceptance record <case ids>" in b and "acceptance/expected/" in b      # the answers: tak's commands
    f0 = master.failing(ws, TESTFIX, 0)
    assert f0["failing"] == {"acceptance": ["acc:div0", "acc:fails"]} and f0["not_judged"] == ["live"]
    assert f0["totals"]["acceptance"] == {"passed": 1, "total": 3}                       # not judged: not counted
    # the judge (a sub agent of the master's) scores round 0's output of the llm case
    assert tak("acceptance", "verdict", "0", "live", "--score", "1.5", "--reason", "looks fine to me", "--ws", root) == 2
    assert tak("acceptance", "verdict", "0", "add", "--score", "1", "--reason", "looks fine to me", "--ws", root) == 2
    assert tak("acceptance", "verdict", "0", "live", "--score", "0.2", "--reason", "prints 7, the source prints 4",
               "--ws", root) == 0
    f0 = master.failing(ws, TESTFIX, 0)
    assert f0["failing"] == {"acceptance": ["acc:div0", "acc:fails", "acc:live"]} and "not_judged" not in f0
    live = next(it for it in rounds.items(ws, 0) if it["key"] == "acc:live")
    assert "judge score 0.20" in live["detail"] and "prints 7, the source prints 4" in live["detail"]
    # ---------------- the master's fix, and a round of its own: the llm case has a new output, not judged yet
    calc(ws, div="error: division by zero", sum_="4")
    assert tak("check", "run", "1", "--ws", root) == 0
    f1 = master.failing(ws, TESTFIX, 1)
    assert f1["failures"] == 0 and f1["not_judged"] == ["live"]
    assert tak("acceptance", "verdict", "1", "live", "--score", str(fix_score), "--reason",
               "prints 4 like the source does" if fix_score > 0.5 else "prints 7, the source prints 4",
               "--ws", root) == 0
    # ---------------- an output that did not change keeps its score: the same output is never judged twice
    assert tak("check", "run", "2", "--ws", root) == 0
    assert read_json(acceptance.judge.verdict_path(ws, 2, "live"))["cached_from"] == 1
    assert "not_judged" not in master.failing(ws, TESTFIX, 2)
    if fix_score < 0.5:         # the judge says the new output is wrong: a failing case of the round, as any other
        assert master.failing(ws, TESTFIX, 2)["failing"] == {"acceptance": ["acc:live"]}
        master_returns(ws, a, measure=False, left={"acc:live": "the judge reads the sum as wrong; I see no cause"})
        nxt(ws)
        assert ws.state["phase"] == "materials"
        assert [f["key"] for f in master.known(ws, TESTFIX)] == ["acc:live"]
        return
    master_returns(ws, a, measure=False)
    a = nxt(ws)
    assert ws.state["phase"] == "materials"
    drop_materials(ws)
    a = nxt(ws)
    assert ws.state["phase"] == "report"
    h = ws.state["testfix"]["history"]
    assert [x["round"] for x in h] == [0, 1, 2]
    assert (h[0]["acc_passed"], h[0]["acc_total"], h[2]["acc_passed"], h[2]["acc_total"]) == (1, 4, 4, 4)
    assert tak("report", "--ws", root) == 0
    rep = (ws.root / "REPORT.md").read_text()
    assert "## Acceptance tests" in rep and "Round 2: 4/4 passed" in rep and "| eval | 2 | 2/2 | 0 |" in rep
    assert "- `help`: covered by difftest" in rep and "| 2 | 100.00% | 0/0 | 4/4 |" in rep
    assert "supersecretvalue123" not in rep
    rl = read_json(ws.tak / "runlog.json")
    assert rl["acceptance"]["passed"] == 4 and rl["acceptance"]["pass_rate"] == 1.0
    assert rl["wall"]["acceptance_review_hours"] is not None                     # the needs stop was a wait


def test_skip_and_not_checked(ws):
    root = str(ws.root)
    plan_calc(ws)
    ws.set_phase("tests")
    builder_out(ws)
    write_json(ws.tak / "difftest" / "config.json", {"source_build": "make -s tinycalc", "target_build": "",
                                                     "programs": {"calc": {"source": "tinycalc", "target": "bin/tinycalc"}}})
    calc(ws)
    write_json(acceptance.base.features_path(ws), {"kind": "app", "features": [{"id": "eval", "title": "x", "group": "calc"}],
                                              "backends": []})
    assert tak("verify", "acceptance", "acc.features", "--ws", root) == 0
    case(ws, "add", task="evaluate", args=["1+2*3"], covers={"features": ["eval"], "modules": ["Evaluator"]},
         judge={"mode": "exact"})
    case(ws, "cloud", task="needs a login", args=["2+2"], covers={"features": ["eval"], "modules": ["Parser"]},
         needs={"checks": [{"name": "fake login", "cmd": "false"}]}, judge={"mode": "exact"})
    assert tak("verify", "acceptance", "acc.calc", "--ws", root) == 0
    # the agent that builds the measure leaves the how-to of the need unwritten, and says so
    assert [p.key for p in measure.todo(ws, "tests")] == ["acc.needs", measure.RECORD]
    assert hands_in(ws, {"acc.needs": "I do not know how one gets this login",
                         measure.RECORD: "the case `cloud` cannot run before a person logs in"}) == 0
    a = nxt(ws)                                           # no how-to: the short text, still a review
    md = Path(a["file"]).read_text()
    assert a["action"] == "review" and "check:fake login" in md and "tak checks it with `false`" in md
    assert tak("acceptance", "skip", "unmet", "--ws", root) == 2                  # a reason is required
    assert tak("acceptance", "skip", "unmet", "--reason", "no account on CI", "--ws", root) == 0
    a = nxt(ws)
    assert "acceptance record" in a["cmd"]
    assert tak("acceptance", "record", "--ws", root) == 0
    assert not acceptance.base.expected_path(ws, "cloud").exists()
    assert tak("check", "run", "0", "--ws", root) == 0
    sm = acceptance.judge.summary(ws, 0)
    assert (sm["passed"], sm["total"], sm["skipped"], sm["not_checked"]) == (1, 1, 1, 1)
    assert acceptance.judge.final(ws, 0)["cloud"]["reason"] == "no account on CI"


def test_yolo_skips_unmet(ws):
    configure(ws, yolo=True)
    plan_calc(ws)
    ws.set_phase("tests")
    builder_out(ws)
    write_json(ws.tak / "difftest" / "config.json", {"programs": {"calc": {"source": "tinycalc", "target": "bin/tinycalc"}}})
    write_json(acceptance.base.features_path(ws), {"kind": "app", "features": [{"id": "eval", "title": "x", "group": "calc"}],
                                              "backends": []})
    acceptance.checks.verify_unit(ws, "acc.features")
    case(ws, "live", task="needs a key", args=["2+2"], covers={"features": ["eval"]}, needs={"env": ["NOPE_KEY_X"]},
         judge={"mode": "exact"})
    acceptance.checks.verify_unit(ws, "acc.calc")
    assert "acc.needs" not in [p.key for p in measure.parts(ws, "tests")]      # --yolo: no person to write a how-to for
    assert hands_in(ws, {measure.RECORD: "the case needs a key this machine lacks"}) == 0
    a = nxt(ws)
    assert a["action"] != "review"
    assert acceptance.checks.skips(ws)["cases"] == {"live": "yolo: need not met"}
    assert not acceptance.run.pending_record(ws)


def test_backends_app_error_library_listed(ws):
    plan_calc(ws)
    write_json(ws.tak / "difftest" / "config.json", {"programs": {"calc": {"source": "tinycalc", "target": "bin/tinycalc"}}})
    case(ws, "add", task="evaluate", args=["1+2*3"], covers={"features": ["eval"], "modules": ["Evaluator"]},
         judge={"mode": "exact"})
    write_json(acceptance.base.features_path(ws), {"kind": "app", "features": [{"id": "eval", "title": "x", "group": "calc"}]})
    errs, _ = acceptance.checks.coverage_problems(ws)              # made by an older tak: no backends list yet
    assert any('list "backends"' in e for e in errs)
    write_json(acceptance.base.features_path(ws), {"kind": "library", "api_features_none_reason": "a test of something else", "reason": "users call it", "modules": ["Evaluator"],
                                              "backends": [{"id": "db", "title": "a database"}]})
    case(ws, "add", task="evaluate", args=["1+2*3"], covers={"modules": ["Evaluator"]}, judge={"mode": "exact"})
    r = acceptance.checks.verify_coverage(ws)
    assert r["ok"] and r["backends_without_live_case"] == ["db"]


class _Upstream(http.server.BaseHTTPRequestHandler):
    calls: ClassVar[list] = []

    def do_POST(self):
        body = self.rfile.read(int(self.headers["content-length"]))
        _Upstream.calls.append((self.path, body, self.headers.get("authorization")))
        raw = json.dumps({"n": len(_Upstream.calls), "echo": body.decode()}).encode()
        self.send_response(200)
        self.send_header("content-type", "application/json")
        self.send_header("set-cookie", "s=1")
        self.send_header("content-length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def log_message(self, *a):
        pass


def test_stub_record_then_replay(tmp_path):
    from tak.testing.stub import RecordingProxy, StubServer
    up = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Upstream)
    threading.Thread(target=up.serve_forever, daemon=True).start()

    def post(base, path, body):
        req = urllib.request.Request(base + path, data=body, method="POST",
                                     headers={"authorization": "Bearer sk-secret-1234", "content-type": "application/json"})
        with urllib.request.urlopen(req) as r:
            return json.loads(r.read())

    d = tmp_path / "stubs"
    with RecordingProxy(d, f"http://127.0.0.1:{up.server_address[1]}/v1",
                        redact=lambda t: t.replace("sk-secret-1234", "***")) as p:
        assert p.url.endswith("/v1")
        assert post(p.url, "/chat", b'{"q": 1}')["n"] == 1
        assert post(p.url, "/chat", b'{"q": 1}')["n"] == 2                 # same request, a different answer
        assert post(p.url, "/chat", b'{"q": "sk-secret-1234"}')["n"] == 3
    assert _Upstream.calls[0][0] == "/v1/chat" and _Upstream.calls[0][2] == "Bearer sk-secret-1234"
    stubs = [read_json(f) for f in sorted(d.glob("*.json"))]
    assert len(stubs) == 3 and stubs[0]["path"] == "/v1/chat" and stubs[0]["headers"] == {"content-type": "application/json"}
    assert "sk-secret-1234" not in (d / "0002.json").read_text()
    up.shutdown()                                                           # replay works offline
    with StubServer(d, seq=True) as s:
        base = f"http://127.0.0.1:{s.port}/v1"
        assert post(base, "/chat", b'{"q": 1}')["n"] == 1
        assert post(base, "/chat", b'{"q": 1}')["n"] == 2                   # in recorded order
        assert post(base, "/chat", b'{"q": "a different body"}')["n"] == 3  # seq fallback on a changed body
        assert post(base, "/chat", b'{"q": 1}')["n"] == 3                   # all used: the last match again


class _SSE(http.server.BaseHTTPRequestHandler):
    first_seen = threading.Event()
    waited: ClassVar[list] = []

    def do_POST(self):
        self.rfile.read(int(self.headers["content-length"]))
        self.send_response(200)
        self.send_header("content-type", "text/event-stream")
        self.end_headers()
        self.wfile.write(b"data: one\n\n")
        self.wfile.flush()
        # the second event goes out only after the client has read the first: a proxy that buffers the
        # whole answer would make this wait time out
        _SSE.waited.append(_SSE.first_seen.wait(5))
        self.wfile.write(b"data: two\n\ndata: [DONE]\n\n")
        self.wfile.flush()

    def log_message(self, *a):
        pass


def test_stub_streams_events(tmp_path):
    from tak.testing.stub import RecordingProxy, StubServer
    up = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _SSE)
    threading.Thread(target=up.serve_forever, daemon=True).start()

    def stream(base, on_first=lambda: None):
        req = urllib.request.Request(base + "/chat", data=b'{"stream": true}', method="POST")
        lines = []
        with urllib.request.urlopen(req, timeout=10) as r:
            assert r.headers["content-type"] == "text/event-stream" and r.headers["content-length"] is None
            while line := r.readline():
                lines.append(line.decode())
                if line == b"data: one\n":
                    on_first()
        return "".join(lines)

    d = tmp_path / "stubs"
    with RecordingProxy(d, f"http://127.0.0.1:{up.server_address[1]}/v1") as p:
        got = stream(p.url, _SSE.first_seen.set)
    assert _SSE.waited == [True]                                    # the first event came through on its own
    assert got == "data: one\n\ndata: two\n\ndata: [DONE]\n\n"
    stub = read_json(d / "0000.json")
    assert stub["stream"] is True and stub["body"] == got
    up.shutdown()
    with StubServer(d, seq=True) as s:
        assert stream(f"http://127.0.0.1:{s.port}/v1") == got


def test_guard_acceptance_and_secrets(tmp_path):
    reg = tmp_path / "reg.json"
    ws = tmp_path / "out"
    (ws / ".tak" / "acceptance" / "cases").mkdir(parents=True)
    (ws / ".tak" / "acceptance" / "cases" / "a.json").write_text(json.dumps({"target_snippet": "calc/examples/acc_a.rs"}))
    reg.write_text(json.dumps({str(ws): str(tmp_path / "src")}))

    def call(payload, phase):
        (ws / ".tak" / "state.json").write_text(json.dumps({"phase": phase, "source_lang": "c", "target_lang": "rust"}))
        r = subprocess.run([sys.executable, str(ROOT / "hooks" / "guard.py")], input=json.dumps(payload),
                           capture_output=True, text=True,
                           env={"TAK_REGISTRY": str(reg), "CLAUDE_PLUGIN_ROOT": str(ROOT), "PATH": "/usr/bin:/bin"}, check=False)
        return json.loads(r.stdout)["hookSpecificOutput"]["permissionDecision"] if r.stdout.strip() else "allow"
    edit = lambda p: {"tool_name": "Write", "tool_input": {"file_path": str(p)}, "cwd": str(tmp_path)}
    read = lambda p: {"tool_name": "Read", "tool_input": {"file_path": str(p)}, "cwd": str(tmp_path)}
    acc = ws / ".tak" / "acceptance"
    assert call(edit(acc / "cases" / "a.json"), "tests") == "allow"
    assert call(edit(acc / "cases" / "a.json"), "testfix") == "allow"              # the fix loop's agent owns the
    assert call(edit(ws / "target" / "calc" / "examples" / "acc_a.rs"), "testfix") == "allow"       # cases too
    assert call(edit(acc / "expected" / "a.json"), "testfix") == "deny"            # the answer: the old code's only
    assert call(edit(ws / "target" / "calc" / "src" / "lib.rs"), "testfix") == "allow"
    for owned in ("expected/a.json", "stubs/a/0/0000.json", "results_0.json", "round_0/judge/a.json", "skips.json"):
        assert call(edit(acc / owned), "tests") == "deny", owned
    assert call(read(acc / "expected" / "a.json"), "testfix") == "allow"           # reading is fine
    assert call(read(ws / ".tak" / "secrets.env"), "tests") == "deny"
    assert call(edit(ws / ".tak" / "secrets.env"), "tests") == "deny"
    bash = lambda c: {"tool_name": "Bash", "tool_input": {"command": c}, "cwd": str(ws / "target")}
    assert call(bash("cat ../.tak/secrets.env"), "tests") == "deny"
    assert call(bash("grep KEY .tak/secrets.env"), "tests") == "deny"
    assert call(bash("cat ../.tak/acceptance/NEEDS.md"), "tests") == "allow"


def test_library_mining(pyws, tmp_path, monkeypatch):
    ws = pyws
    root = str(ws.root)
    configure(ws, acceptance={"kind": "library", "mining": True, "cases_per_module": 1, "repos_per_round": 1})
    repos = {"big/one": ("from tinypy.config import load\nload('a.yml')\n", 100),
             "mid/two": ("import tinypy.config\nimport tinypy.util\ntinypy.util.merge({}, {})\n", 50),
             "low/three": ("from tinypy.cli import main\n", 10),
             "vendor/five": ("import tinypy\n", 900),           # only a vendored copy uses it
             "none/four": ("import yaml\n", 500)}
    lines = []
    for name, (code, stars) in repos.items():
        d = tmp_path / "dl" / name.replace("/", "_")
        d.mkdir(parents=True)
        (d / "app.py").write_text(code)
        if name == "vendor/five":
            (d / "third_party" / "tinypy").mkdir(parents=True)
            (d / "third_party" / "tinypy" / "config.py").write_text("# tinypy\ndef load(p): pass\ndef dump(d): pass\n")
        lines.append(json.dumps({"repo": name, "path": str(d), "stars": stars}))
    (tmp_path / "deps.txt").write_text("\n".join(lines) + "\n")
    prof = ws.profile
    good = dataclasses.replace(prof, source=dataclasses.replace(prof.source, dependents="false"),
                               target=dataclasses.replace(prof.target, snippet_run="sh {file}"))
    monkeypatch.setattr(type(ws), "profile", property(lambda self: good))
    plan_py(ws)
    ws.set_phase("tests")
    builder_out(ws)
    assert "acc.features" in [p.key for p in measure.todo(ws, "tests")]      # forced library: the API is still listed
    write_json(acceptance.base.features_path(ws), {"kind": "library", "api_features_none_reason": "a test of something else", "reason": "README: import tinypy",
                                              "package": "tinypy", "modules": ["CLI", "Config", "Util"]})
    assert tak("verify", "acceptance", "acc.features", "--ws", root) == 0
    # ---------------- the search for repos is a part of its own, a command; it fails, then finds, and names the
    # repo that adds the most modules
    assert [p.key for p in measure.todo(ws, "tests")] == [measure.MINE, measure.RECORD]
    assert tak("acceptance", "mine", "--ws", root) == 1
    good.source.dependents = f"cat {tmp_path / 'deps.txt'}  # {{pkg}}"
    assert tak("acceptance", "mine", "--ws", root) == 0
    cands = {c["repo"]: c["modules"] for c in read_json(acceptance.base.mined_dir(ws) / "candidates.json")}
    assert cands == {"big/one": ["Config"], "mid/two": ["Config", "Util"], "low/three": ["CLI"],
                     "vendor/five": []}     # names the library, no match word: kept, tried last (see below)
    status = read_json(acceptance.base.mined_dir(ws) / "status.json")
    assert status["skipped"] == ["none/four: no use found"] and status["unmatched"] == ["vendor/five"]
    assert not (acceptance.base.mined_dir(ws) / "none_four").exists()                  # its clone is gone
    assert (acceptance.base.mined_dir(ws) / "vendor_five").exists()
    assert read_json(acceptance.base.features_path(ws))["modules"] == ["CLI", "Config", "Util"]
    assert [p.key for p in measure.todo(ws, "tests")] == ["acc.repo.mid_two", measure.RECORD]
    b = brief(ws, "tests", "acc.repo.mid_two")
    assert "UNTRUSTED" in b and "Config, Util" in b and "mined/mid_two" in b

    def snippet(cid, unit, mods, line):
        fx = acceptance.base.acc_dir(ws) / "fixtures" / cid
        fx.mkdir(parents=True, exist_ok=True)
        (fx / "use.py").write_text(f"print('{cid} ok')\n")
        write(ws, f"tp/examples/acc_{cid}.sh", f"echo '{cid} ok'\n")
        write_json(acceptance.base.cases_dir(ws) / f"{cid}.json", {
            "id": cid, "unit": unit, "task": f"use {mods}", "kind": "snippet", "source_snippet": f"fixtures/{cid}/use.py",
            "target_snippet": f"tp/examples/acc_{cid}.sh", "covers": {"modules": mods}, "judge": {"mode": "exact"},
            "from": [f"app.py:{line}"]})
    snippet("cfg", "acc.repo.mid_two", ["Config"], 1)
    snippet("util", "acc.repo.mid_two", ["Util"], 2)
    assert tak("verify", "acceptance", "acc.repo.mid_two", "--ws", root) == 0
    assert tak("acceptance", "mine", "--ws", root) == 0                             # asked again: the next repo
    assert [p.key for p in measure.todo(ws, "tests")] == ["acc.repo.low_three", measure.RECORD]   # big/one adds none
    (acceptance.base.acc_dir(ws) / "notes").mkdir()
    assert tak("verify", "acceptance", "acc.repo.low_three", "--ws", root) == 1
    snippet("cli", "acc.repo.low_three", ["CLI"], 1)
    assert tak("verify", "acceptance", "acc.repo.low_three", "--ws", root) == 0
    assert tak("acceptance", "mine", "--ws", root) == 0                             # every module covered: no more
    assert set(acceptance.mining.repos(ws)) == {"acc.repo.mid_two", "acc.repo.low_three"}
    assert tak("acceptance", "record", "--ws", root) == 0
    assert read_json(acceptance.base.expected_path(ws, "cfg"))["stdout"] == "cfg ok\n"
    assert measure.todo(ws, "tests") == [] and hands_in(ws) == 0
    write(ws, ".fake_tests.json", json.dumps({"test_a": True}))
    a = nxt(ws)
    assert "check run 0" in a["cmd"]
    assert tak("check", "run", "0", "--ws", root) == 0
    assert acceptance.judge.summary(ws, 0)["passed"] == 3


def test_record_sets_the_source_up_again_and_never_stops_when_every_case_fails_there(pyws, tmp_path, monkeypatch):
    """Refresh the source environment before recording cases and return setup failures to their builder for classification."""
    ws, root = pyws, str(pyws.root)
    prof = ws.profile
    good = dataclasses.replace(prof, source=dataclasses.replace(prof.source,
                                                                env_setup=f"echo x >> {tmp_path / 'setups'}"))
    monkeypatch.setattr(type(ws), "profile", property(lambda self: good))
    for cid in ("a", "b", "c"):
        fx = acceptance.base.acc_dir(ws) / "fixtures" / cid
        fx.mkdir(parents=True, exist_ok=True)
        (fx / "use.py").write_text("import tinypy_not_installed\n")
        write_json(acceptance.base.cases_dir(ws) / f"{cid}.json", {
            "id": cid, "unit": "acc.x", "task": "use it", "kind": "snippet", "source_snippet": f"fixtures/{cid}/use.py",
            "target_snippet": f"tp/examples/acc_{cid}.sh", "judge": {"mode": "exact"}})
    assert tak("acceptance", "record", "--ws", root) == 0
    a = read_json(acceptance.base.expected_path(ws, "a"))
    assert a["state"] == "fails" and "tinypy_not_installed" in a["setup_hint"]
    assert back_cases(ws) == {"acc.x": ["a", "b", "c"]}
    assert acceptance.run.pending_record(ws) == []
    (acceptance.base.acc_dir(ws) / "fixtures" / "a" / "use.py").write_text("print('ok')\n")
    assert tak("acceptance", "record", "--ws", root) == 0
    assert read_json(acceptance.base.expected_path(ws, "a"))["stdout"] == "ok\n"
    assert back_cases(ws) == {"acc.x": ["b", "c"]}
    assert (tmp_path / "setups").read_text().count("x") == 2          # set up before each recording


def test_the_source_env_puts_back_what_a_later_install_undid(pyws, tmp_path, monkeypatch):
    """Bug 16's gap: setting up again before recording fixed the expected output, but a later install (an agent's
    `npm install` in the copy) can undo the setup's link before any other use. The profile's env_refresh runs before
    each use of the env (probes, acceptance on the source) and its line goes to the env log."""
    from tak.source import deps
    ws = pyws
    prof = ws.profile
    link = tmp_path / "link"
    good = dataclasses.replace(prof, source=dataclasses.replace(
        prof.source, env_setup="mkdir -p {env}", env_refresh=f"[ -e {link} ] || (touch {link} && echo put back)"))
    monkeypatch.setattr(type(ws), "profile", property(lambda self: good))
    assert deps.setup_env(ws)["ok"]
    assert acceptance.run._source_env(ws)["ok"] and link.exists()
    assert "put back" in (ws.tak / "logs" / "deps_env.log").read_text()
    log = (ws.tak / "logs" / "deps_env.log").read_text()
    acceptance.run._source_env(ws)                                         # nothing undone: nothing logged
    assert (ws.tak / "logs" / "deps_env.log").read_text() == log


def test_secrets_override_case_settings(ws, monkeypatch):
    from tak.testing.acceptance import secretenv
    for k in ("APP_KEY", "APP_MODEL", "APP_URL", "OTHER"):
        monkeypatch.delenv(k, raising=False)
    secretenv.path(ws).write_text("APP_KEY=sk-123456\nAPP_MODEL=mine\nAPP_URL=https://my.endpoint/v1\nOTHER=x\n")
    case = {"needs": {"env": ["APP_KEY"]}, "env": {"APP_MODEL": "openai/gpt-4o-mini"},
            "services": [{"env": "APP_URL", "upstream": "https://api.openai.com/v1"}]}
    plain = {k: v for k, v in case.items() if k != "services"}
    assert secretenv.env_for(ws, plain) == {"APP_KEY": "sk-123456", "APP_MODEL": "mine"}   # not OTHER
    assert set(secretenv.env_for(ws, case)) == {"APP_KEY", "APP_MODEL", "APP_URL", "OTHER"}  # live service: all
    assert secretenv.lookup(ws, "APP_URL") == "https://my.endpoint/v1"


def test_pick_skips_repos_that_add_nothing(ws):
    """A repo whose modules an earlier pick already aims at is not picked with an empty aim."""
    plan_calc(ws)
    write_json(acceptance.base.features_path(ws), {"kind": "library", "api_features_none_reason": "a test of something else", "reason": "x", "modules": ["Evaluator", "Parser"]})
    write_json(acceptance.base.mined_dir(ws) / "candidates.json", [
        {"repo": "a/big", "stars": 9, "dir": "/x/a", "modules": ["Evaluator", "Parser"]},
        {"repo": "b/small", "stars": 5, "dir": "/x/b", "modules": ["Parser"]}])
    assert acceptance.mining.pick_repos(ws) == ["acc.repo.a_big"]
    assert acceptance.mining.repos(ws)["acc.repo.a_big"]["aim"] == ["Evaluator", "Parser"]


def test_pick_tries_unmatched_repos_last(ws):
    """A repo that names the library but matched no module word is tried only when no matched repo adds a module;
    its agent is told the word match found nothing."""
    plan_calc(ws)
    write_json(acceptance.base.features_path(ws), {"kind": "library", "api_features_none_reason": "a test of something else", "reason": "x", "modules": ["Evaluator", "Parser"]})
    write_json(acceptance.base.mined_dir(ws) / "candidates.json", [
        {"repo": "a/sure", "stars": 1, "dir": "/x/a", "modules": ["Parser"]},
        {"repo": "b/maybe", "stars": 9, "dir": "/x/b", "modules": [], "files_using": 2}])
    assert acceptance.mining.pick_repos(ws) == ["acc.repo.a_sure"]
    ws.write_receipt("tests", "acc.repo.a_sure", True, {})
    assert acceptance.mining.pick_repos(ws) == ["acc.repo.b_maybe"]
    r = acceptance.mining.repos(ws)["acc.repo.b_maybe"]
    assert r["guess"] and r["aim"] == ["Evaluator", "Parser"]
    assert "word match found no use" in brief(ws, "tests", "acc.repo.b_maybe")
    ws.write_receipt("tests", "acc.repo.b_maybe", True, {})
    assert acceptance.mining.pick_repos(ws) == []                                          # nothing left to try


def test_the_package_name_is_never_guessed_from_the_folders(pyws):
    """With no answer of the acc.features agent, the name is the manifest's or the source folder's: the kit holds
    no rule of which folder of a repo is its package (a first folder `src`, a folder named `tests`...)."""
    assert not acceptance.base.features(pyws).get("package")
    assert acceptance.mining.package_name(pyws) == pyws.source.name != "tinypy"
    write_json(acceptance.base.features_path(pyws), {"kind": "library", "package": "tinypy"})
    assert acceptance.mining.package_name(pyws) == "tinypy"


def test_import_name_follows_the_profile():
    from tak.profiles.pairs import Side
    from tak.testing.acceptance.mining import import_name
    py = Side(lang="python", exts=[".py"], import_form="dotted", import_exts=[".py", ".pyi"], index_stem="__init__",
              import_roots=["src/"])
    assert import_name(py, "src/pkg/__init__.py") == "pkg" and import_name(py, "pkg/sub/mod.pyi") == "pkg.sub.mod"
    assert import_name(py, "setup.cfg") == "" and import_name(py, "__init__.py") == ""
    c = Side(lang="c", exts=[".c", ".h"], import_form="basename", import_exts=[".h"])
    assert import_name(c, "include/cJSON.h") == "cJSON.h" and import_name(c, "cJSON.c") == ""
    js = Side(lang="js", exts=[".js", ".ts"], import_form="path", index_stem="index", import_roots=["src/"])
    assert import_name(js, "src/functions/satisfies.js") == "functions/satisfies" and import_name(js, "lib/index.ts") == "lib"
    go = Side(lang="go", exts=[".go"], import_form="dir")
    assert import_name(go, "internal/x/a.go") == "internal/x" and import_name(go, "gjson.go") == ""


def test_entry_hints_come_from_the_profile(pyws, monkeypatch):
    prof = pyws.profile
    hints = [{"glob": "pyproject.toml", "regex": "name", "label": "scripts"}, {"glob": "**/cli.py"},
             {"glob": "pyproject.toml", "regex": "no such words"}]
    p2 = dataclasses.replace(prof, source=dataclasses.replace(prof.source, entry_hints=hints))
    monkeypatch.setattr(type(pyws), "profile", property(lambda self: p2))
    assert entrypoints.entry_points(pyws) == ["pyproject.toml: scripts", "tinypy/cli.py"]
