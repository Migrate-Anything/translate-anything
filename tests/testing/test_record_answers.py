"""Return source cases without reliable answers to their writers, preserving both runs and explicit dispositions."""

import dataclasses
import os
import stat

from helpers.acceptance import back_cases, plan_calc
from helpers.flow import last_try, tak, write
from testing.test_kept_answers import said

from tak.core import logs
from tak.core.util import read_json, write_json
from tak.phases.table import brief
from tak.testing import acceptance
from tak.testing.diff import difftest

NO_CORPUS = "this test is about the hand-written cases"
DRIVER = """#!/bin/sh
case "$1" in
  clock) echo "now $(date +%s%N)";;
  sleep) sleep 3;;
  *) echo "v:$1";;
esac
"""


# ---------------------------------------------------------------- difftest
def _difftest(ws):
    plan_calc(ws)
    ws.set_phase("tests")
    dt = ws.tak / "difftest"
    (ws.source / "driver.sh").write_text(DRIVER)            # the old program (the test's copy of the source)
    write_json(dt / "config.json", {"corpus_none_reason": NO_CORPUS, "target_build": "",
                                    "source_build": "chmod +x driver.sh",
                                    "programs": {"calc": {"source": "driver.sh", "target": "bin/calc"}}})
    write(ws, "bin/calc", DRIVER)
    os.chmod(ws.target / "bin/calc", stat.S_IRWXU)
    for i in range(5):
        write_json(dt / "cases" / f"c{i}.json", {"id": f"c{i}", "args": [str(i)]})
    write_json(dt / "cases" / "c5.json", {"id": "c5", "args": ["sleep"], "timeout": 1})
    write_json(dt / "cases" / "c6.json", {"id": "c6", "args": ["clock"]})
    return dt


def _cfg(dt, **kw):
    cfg = read_json(dt / "config.json")
    write_json(dt / "config.json", {**{k: v for k, v in cfg.items() if k != "cannot_run"}, **kw})


def test_every_difftest_case_runs_twice_on_the_source_and_goes_back_until_fixed_or_answered(ws):
    root = str(ws.root)
    dt = _difftest(ws)
    assert tak("verify", "harness", "--ws", root) == 1        # Check all cases, including those after the first five.
    errs = ws.receipt("tests", "difftest.harness")["errors"]
    un = next(e for e in errs if e.startswith("[diff.unanswered]"))
    assert "2 cases" in un and "1 did_not_run" in un and "1 flaky" in un and "(c5; `tak show " in un
    recs = read_json(difftest.check_path(ws))["cases"]
    assert {i: r["state"] for i, r in recs.items()} == {"c5": "did_not_run", "c6": "flaky"}
    assert "--- run 2: exit timeout ---" in logs.text_of(logs.find(ws, recs["c5"]["log"])[-1])
    b = brief(ws, "tests", "difftest.source")                    # the source side's builder answers them
    assert "found 2 such cases not answered yet" in b and "IMPOSSIBLE here, never one that is HARD" in b
    # the flaky one gets a normalize rule; the slow one an answer, refused while it does not hold
    write_json(dt / "cases" / "c6.json", {"id": "c6", "args": ["clock"], "normalize": [["[0-9]+", "N", "the clock's nanoseconds"]]})
    log5 = recs["c5"]["log"]
    good = {"cases": ["c5"], "kind": "fails_on_source", "sign": "exit timeout", "evidence": [f"cmd:{log5}:1"],
            "why": "it waits longer than its timeout on the old program on this machine"}
    for bad, check in (({**good, "kind": "changes_each_run"}, "[diff.cannot_run]"),     # its two runs agree
                       ({**good, "cases": ["c5", "c0"]}, "[diff.can_run]"),             # c0 gave one answer
                       ({**good, "sign": "Network is unreachable"}, "[diff.sign]"),
                       ({**good, "evidence": ["cmd:nope:1"]}, "[diff.cannot_run]"),
                       ({**good, "why": "slow"}, "cannot_run[0]: \"why\"")):
        _cfg(dt, cannot_run=[bad])
        assert tak("verify", "harness", "--ws", root) == 1
        assert any(e.startswith(check) for e in ws.receipt("tests", "difftest.harness")["errors"]), (bad, check)
    _cfg(dt, cannot_run=[good])
    assert tak("verify", "harness", "--ws", root) == 0
    d = difftest.run_cases(ws, 0)
    assert d["left_out"] == {"c5": "fails_on_source"} and d["total"] == 6 and d["matched"] == 6
    assert said(difftest.exclusions(ws)) == [("- `difftest`: 1 fails_on_source (`c5`): it waits longer than its "
                                           "timeout on the old program on this machine")]
    from tak.cli.report import reportmd
    assert "Difftest cases that give no answer on the source here" in "\n".join(reportmd._left_out_section(ws))


def test_a_difftest_case_not_answered_in_the_builders_tries_is_left_out_and_said(ws):
    root = str(ws.root)
    dt = _difftest(ws)
    write_json(dt / "cases" / "c6.json", {"id": "c6", "args": ["clock"], "normalize": [["[0-9]+", "N", "the clock's nanoseconds"]]})
    last_try(ws, "tests", "difftest.harness")          # the builder's last try
    assert tak("verify", "harness", "--ws", root) == 0
    assert difftest.left_out(ws) == {"c5": {"kind": "unanswered", "why": "not answered in the unit's tries"}}
    d = difftest.run_cases(ws, 0)
    assert d["left_out"] == {"c5": "unanswered"} and d["total"] == 6
    write_json(dt / "cases" / "c5.json", {"id": "c5", "args": ["5"]})              # a new definition: not left out
    assert difftest.left_out(ws) == {}


# ---------------------------------------------------------------- acceptance
CALC = """#!/bin/sh
case "$1" in
  '1/0') echo 'error: division by zero'; exit 1;;
  '1+') echo 'syntax error at 2'; exit 1;;
  '1+2*3') echo 7;;
  *) echo 0;;
esac
"""


def _acc(ws):
    plan_calc(ws)
    ws.set_phase("tests")
    write_json(ws.tak / "difftest" / "config.json", {"source_build": "make -s tinycalc", "target_build": "",
                                                     "programs": {"calc": {"source": "tinycalc",
                                                                           "target": "bin/tinycalc"}}})
    write(ws, "bin/tinycalc", CALC)
    os.chmod(ws.target / "bin/tinycalc", stat.S_IRWXU)
    write_json(acceptance.base.features_path(ws), {"kind": "app", "backends": [], "features": [
        {"id": "eval", "title": "evaluate", "group": "calc"}, {"id": "errors", "title": "errors", "group": "calc"}]})
    for cid, args in (("syn", ["1+"]), ("div0", ["1/0"]), ("usage", []), ("add", ["1+2*3"])):
        case(ws, cid, args=args)
    case(ws, "add", covers={"features": ["eval"], "modules": ["Evaluator"]})


def case(ws, cid, **kw):
    p = acceptance.base.cases_dir(ws) / f"{cid}.json"
    old = read_json(p) if p.exists() else {"id": cid, "unit": "acc.calc", "kind": "cli", "program": "calc",
                                           "task": f"run {cid}", "judge": {"mode": "exact"},
                                           "covers": {"features": ["errors"], "modules": ["CLI"]}}
    write_json(p, {**old, **kw})


def test_cases_that_end_with_an_error_on_the_source_are_recorded_and_go_back_to_their_unit(ws):
    root = str(ws.root)
    _acc(ws)
    acceptance.checks.verify_unit(ws, "acc.calc")
    assert tak("acceptance", "record", "--ws", root) == 0       # Record every source result, including failing cases.
    exps = {c: read_json(acceptance.base.expected_path(ws, c)) for c in ("syn", "div0", "usage", "add")}
    assert {c: e.get("state") for c, e in exps.items()} == {"syn": "fails", "div0": "fails", "usage": "fails",
                                                           "add": None}
    assert back_cases(ws) == {"acc.calc": ["div0", "syn", "usage"]}
    assert acceptance.run.recorded(ws, read_json(acceptance.base.cases_dir(ws) / "syn.json")) is None
    assert tak("verify", "acceptance", "acc.calc", "--ws", root) == 1
    errs = ws.receipt("tests", "acc.calc")["errors"]
    assert any(e.startswith("[acc.unanswered]") and "3 cases" in e for e in errs)
    # answers: two error paths, one case that cannot run; refused while they do not hold
    case(ws, "syn", expect_error={"sign": "syntax error", "why": "the user types half an expression and sees where"})
    case(ws, "div0", expect_error={"sign": "division by zero", "why": "the user divides by zero and sees an error"})
    log = exps["usage"]["log"]
    good = {"kind": "fails_on_source", "sign": "usage: tinycalc", "evidence": [f"cmd:{log}:1-6"],
            "why": "the program needs an expression and the case gives none"}
    for cid, bad, check in (("add", {"expect_error": {"sign": "7", "why": "this is no error path at all here"}},
                             "[acc.expect_error]"),
                            ("usage", {"cannot_run": {**good, "sign": "Network is unreachable"}}, "[acc.sign]"),
                            ("usage", {"cannot_run": {**good, "evidence": ["src/main.c:1"]}}, "[acc.cannot_run]"),
                            ("add", {"cannot_run": good}, "[acc.can_run]")):
        case(ws, cid, **bad)
        assert tak("verify", "acceptance", "acc.calc", "--ws", root) == 1
        assert any(e.startswith(check) for e in ws.receipt("tests", "acc.calc")["errors"]), (cid, check)
        p = acceptance.base.cases_dir(ws) / f"{cid}.json"
        write_json(p, {k: v for k, v in read_json(p).items() if k not in bad})
    case(ws, "usage", cannot_run=good)
    assert tak("verify", "acceptance", "acc.calc", "--ws", root) == 0
    assert acceptance.run.pending_record(ws) == [] and back_cases(ws) == {}   # no new record
    res = acceptance.run.run_cases(ws, 0)["cases"]
    assert res["syn"]["status"] == "pass" and res["div0"]["status"] == "pass" and res["add"]["status"] == "pass"
    assert res["usage"]["status"] == "left_out" and res["usage"]["kind"] == "fails_on_source"
    assert said(acceptance.run.exclusions(ws)) == [("- `acceptance acc.calc`: 1 fails_on_source (`usage`): the program "
                                                 "needs an expression and the case gives none")]


def test_an_unanswered_case_is_left_out_once_the_units_tries_are_used_and_an_old_record_keeps_its_meaning(ws,
                                                                                                         monkeypatch):
    root = str(ws.root)
    _acc(ws)
    assert tak("acceptance", "record", "--ws", root) == 0
    for _ in range(ws.config["max_attempts"]):
        ws.bump_attempt("tests", "acc.calc")
    assert back_cases(ws) == {}
    assert tak("verify", "acceptance", "acc.calc", "--ws", root) == 1    # its own check still says so
    res = acceptance.run.run_cases(ws, 0)["cases"]
    assert {c: res[c]["status"] for c in ("syn", "div0", "usage", "add")} == {
        "syn": "unanswered", "div0": "unanswered", "usage": "unanswered", "add": "pass"}
    assert "does not say it checks an error" in res["syn"]["reason"]
    assert said(acceptance.run.exclusions(ws))[0].startswith("- `acceptance acc.calc`: 3 unanswered")
    # a record of an older tak has no state: an exit other than 0 is its answer, as before
    p = acceptance.base.expected_path(ws, "syn")
    write_json(p, {k: v for k, v in read_json(p).items() if k not in ("state", "sig", "log")})
    c = read_json(acceptance.base.cases_dir(ws) / "syn.json")
    assert acceptance.run.recorded(ws, c) is not None and "syn" not in acceptance.run.settle(ws)[0]
    # a sign that looks like the env's own error (the profile's setup_error): advice now, the unit's word
    prof = ws.profile
    bad = dataclasses.replace(prof, source=dataclasses.replace(prof.source, setup_error="^error: "))
    monkeypatch.setattr(type(ws), "profile", property(lambda self: bad))
    exp = read_json(acceptance.base.expected_path(ws, "div0"))
    assert acceptance.run.expect_error_problem(ws, {"expect_error": {"sign": "error: division", "why": "x" * 30}},
                                               exp) == ""
    from tak.core import checks
    c = read_json(acceptance.base.cases_dir(ws) / "div0.json")
    write_json(acceptance.base.cases_dir(ws) / "div0.json", {**c, "expect_error": {"sign": "error: division",
                                                                                      "why": "x" * 30}})
    with checks.capture() as found:
        acceptance.run.settle(ws)
    assert not [x for x in found if x["case"] == "div0"]          # a sign like a setup error: no advice
