"""The measure as `tak next` gets it built (tak/phases/measure/step_measure.py): one agent, sent beside the phases for the half the
old code gives and in the tests phase for the rest; what tak does itself around it; how the phase ends."""

import json
import os

import pytest
from conftest import ROOT, configure, hand_in
from helpers.fake_program import agent_trace, until
from helpers.fixloop import loop
from helpers.flow import nxt, run_job, tak, verify_harness
from helpers.measure import hands_in, the_builder

from tak.core.util import read_json, write_json
from tak.driver import dispatch, procs, side, swarm
from tak.phases.common import master
from tak.phases.machine import next_action
from tak.phases.measure import measure, step_measure
from tak.phases.measure.loops import TESTFIX
from tak.phases.table import brief
from tak.run import dispatched, scratch, trust
from tak.testing.diff import difftest

E, L, U = measure.EARLY, measure.LATE, measure.UID


def at_tests(ws, **config):
    """A run whose new code is written: a difftest harness of 5 cases on disk, not checked yet, one source test
    file to translate (helpers/fixloop.py `loop`); the state at the start of the tests phase."""
    root = loop(ws, **config)
    ws.set_phase("tests")
    return root


def kinds(ws) -> dict:
    return {x["unit"]: x["kind"] for x in trust.lines(ws)}


# ---------------------------------------------------------------- the early send, beside the phases
@pytest.fixture
def ews(ws, tmp_path, monkeypatch):
    """A run that sends the early master (config `measure.early`), its agent the fake program: a process of its
    own. What a test leaves of it is stopped at the end."""
    ws.state["config"].update(harness="fake", measure={"early": True}, acceptance={"kind": "off"})
    ws.save()
    monkeypatch.setenv("AGENT_TRACE", str(tmp_path / "trace.jsonl"))
    monkeypatch.setenv("PYTHONPATH", str(ROOT))
    yield ws
    ws._state = None
    side.stop(ws, grace=5)
    for w, rec in side.lanes(ws):
        procs.sweep(marker=str(swarm.log_dir(w, rec["label"])) + os.sep, grace=1)


def agent_does(tmp_path, monkeypatch, ws, script: str | None, sleep: float = 0) -> None:
    """What the fake agent of the unit `master` does: a shell script run in the run's scratch folder (`$M` is this
    kit's tak, `$W` the run), then it sleeps."""
    todo = {"sleep": sleep}
    if script:
        todo["run"] = f"M='python -P -m tak'; W={ws.root}; {script}"
    (tmp_path / "plan.json").write_text(json.dumps({U: todo}))
    monkeypatch.setenv("AGENT_PLAN", str(tmp_path / "plan.json"))


HANDS_IN = ("$M brief measure master --ws $W > /dev/null && "
            "echo '- difftest.source: this program has no entry a case can run' > measure.master/left.md && "
            "echo 'nothing built' > measure.master/status.md && "
            "$M verify master measure --ws $W > /dev/null; "
            "echo '{\"summary\": \"the old code gives no part I could build\"}' | $M say measure master --ws $W")


def test_the_early_master_is_sent_once_the_docs_are_there_and_the_phases_go_on(ews, tmp_path, monkeypatch):
    ws = ews
    agent_does(tmp_path, monkeypatch, ws, HANDS_IN)
    a = next_action(ws)                   # the docs are there: the run enters deps, the first phase it works beside
    assert ws.state["phase"] == "deps" == step_measure.BESIDE[0]
    assert a["action"] == "job" and "deps scan" in a["cmd"]           # the phase's own step, in the same answer
    (lane,) = [rec for _, rec in side.lanes(ws)] or [dispatched.all_dispatches(ws)[-1]]
    assert (lane["phase"], lane["units"], lane["side"], lane["route"]) == (E, [U], True, swarm.PROCESS)
    assert lane["models"][U]["agent"] == "measure-master"
    assert until(lambda: dispatch.load(ws, lane["label"])["status"] != "running", 90)
    rec = dispatch.load(ws, lane["label"])
    # on a busy machine the agent's `tak say` once did not land: the trace's "end" holds what its commands printed
    assert rec["status"] == "finished" and rec["results"][U]["by"] == "said" and ws.attempts(E, U) == 1, \
        (rec, agent_trace(tmp_path))
    assert ws.is_done(E, U) and ws.receipt(E, U)["left"] == ["difftest.source", "source_rule"]
    assert "no entry a case can run" in measure.left_path(ws, E).read_text()
    assert [p.name for p in measure.notes(ws, E)] == [measure.STATUS, measure.LEFT]
    ws._state = None
    assert "deps scan" in next_action(ws)["cmd"] and len(dispatched.all_dispatches(ws)) == 1   # back and passed: once


def test_an_early_master_that_says_nothing_of_what_it_left_is_sent_again(ews, tmp_path, monkeypatch):
    ws = ews
    agent_does(tmp_path, monkeypatch, ws, "echo '{\"summary\": \"done\"}' | $M say measure master --ws $W")
    next_action(ws)
    (first,) = dispatched.all_dispatches(ws)
    assert until(lambda: dispatch.load(ws, first["label"])["status"] != "running", 90)
    ws._state = None
    next_action(ws)                       # its check is read in place: nothing said of the part left, so it goes again
    recs = dispatched.all_dispatches(ws)
    assert len(recs) == 2 and recs[1]["side"] and ws.attempts(E, U) == 1
    assert "An agent worked on this before you" in brief(ws, E, U)


def test_no_early_master_before_the_docs_with_the_config_off_or_with_nothing_to_build(ews):
    ws = ews
    loop(ws, measure={"early": True})
    for phase in ("analyze", "docs", "tests", "testfix"):
        ws.set_phase(phase)
        step_measure.early(ws)
    ws.set_phase("plan")
    ws.state["config"]["measure"] = {"early": False}
    step_measure.early(ws)
    ws.state["config"]["measure"] = {"early": True}
    assert tak("verify", "harness", "source", "--ws", str(ws.root)) == 0      # the parts the old code gives are
    ws.write_receipt("tests", "source_rule", True, {})                        # in place already
    assert measure.todo(ws, E) == []
    step_measure.early(ws)
    assert dispatched.all_dispatches(ws) == []


def test_the_tests_phase_waits_for_an_early_master_still_at_work(ews, tmp_path, monkeypatch):
    ws = ews
    agent_does(tmp_path, monkeypatch, ws, None, sleep=120)
    loop(ws, harness="fake", measure={"early": True})
    ws.set_phase("implement")
    step_measure.early(ws)
    (lane,) = [rec for _, rec in side.lanes(ws)]
    ws.set_phase("tests")
    ws._state = None
    a = next_action(ws)
    assert a["action"] == "job" and a["cmd"].startswith("tak side wait") and "still at work" in a["why"]
    assert dispatch.load(ws, lane["label"])["status"] == "running"


# ---------------------------------------------------------------- the tests phase
def test_the_late_master_is_sent_with_the_parts_left_and_the_phase_ends_when_it_is_back(ws):
    root = at_tests(ws)
    a = nxt(ws)
    u = the_builder(a)
    assert u["kind"] == master.KIND and "4 parts of the measure are to build" in a["why"]
    assert dispatch.load(ws, a["label"]).get("route") == swarm.PROCESS and not dispatch.load(ws, a["label"]).get("side")
    assert read_json(ws.tak / "tests" / "inventory.json")["by"] == "draft"        # tak wrote the list of units
    # it builds the harness and leaves the translation, with its words
    assert verify_harness(ws)["ok"]
    assert hands_in(ws) == 1                               # two parts left and nothing said of them
    assert hands_in(ws, {"t.tests_test_eval.c": "the test file needs `Parser::peek`, which the new code lacks",
                         "gate": "no test file to build"}) == 0
    a = nxt(ws)                                            # back: the phase is over, the fix loop starts
    assert ws.state["phase"] == "testfix" and "check run 0" in a["cmd"]
    assert ws.attempts(L, U) == 1 and len([r for r in dispatched.all_dispatches(ws) if r["phase"] == L]) == 1
    ks = kinds(ws)
    assert ks["t.tests_test_eval.c"] == "tests.part_not_built" and ks["gate"] == "tests.gate_fails"
    line = next(x for x in trust.lines(ws) if x["unit"] == "gate")
    assert "its builder said: no test file to build" in line["next"]
    assert any("the measure: 2 parts not in place (t.tests_test_eval.c, gate)" in n["msg"] for n in ws.state["notes"])
    assert tak("check", "run", "0", "--ws", root) == 0     # the round runs what is in place: the difftest
    assert master.failing(ws, TESTFIX, 0)["totals"]["difftest"] == {"passed": 4, "total": 5}


def test_no_master_is_sent_when_every_part_is_in_place(ws):
    at_tests(ws)
    assert verify_harness(ws)["ok"]
    step_measure._inventory(ws)
    for k in ("t.tests_test_eval.c", "gate"):
        ws.write_receipt("tests", k, True, {})
    a = nxt(ws)
    assert ws.state["phase"] == "testfix" and "check run 0" in a["cmd"]
    assert [r for r in dispatched.all_dispatches(ws) if r["phase"] == L] == []
    assert any("every part in place (no agent was needed)" in n["msg"] for n in ws.state["notes"])


def test_a_late_master_that_was_cut_is_sent_again_and_reads_what_the_one_before_left(ws):
    at_tests(ws)
    a = nxt(ws)
    the_builder(a)
    d = scratch.start(ws, L, U)
    (d / measure.STATUS).write_text("the source side passes; the target side is half written\n")
    hand_in(ws, a["label"], lost=[U])                      # its session was cut
    assert ws.interrupts(L, U) == 1
    a = nxt(ws)                                            # tak runs its check for it (a job: it runs measures)
    assert a["action"] == "job" and "settle tests master" in a["cmd"] and run_job(a) == 0
    assert "[measure.left]" in ws.receipt(L, U)["errors"][0]
    a = nxt(ws)
    the_builder(a)
    assert "sent again: try 2" in a["why"]
    b = brief(ws, L, U)
    assert "An agent worked on this before you" in b and str(d / measure.STATUS) in b


def test_a_harness_its_builder_left_gets_one_more_check_as_its_last_try(ws):
    """The master is back with a side of the differential test not in place: its check runs once more as a last try
    (a job), where a case that passes on a program that does nothing is left out with a warning instead of failing
    the whole harness."""
    root = at_tests(ws)
    weak = difftest.dt_dir(ws) / "cases" / "weak.json"
    write_json(weak, {"id": "weak", "args": ["7"], "compare": ["exit_code"]})     # passes on a program that prints nothing
    a = nxt(ws)
    the_builder(a)
    assert tak("verify", "harness", "source", "--ws", root) == 1
    assert any("weak" in str(e) for e in ws.receipt("tests", "difftest.source")["errors"])
    assert hands_in(ws, {"difftest.source": "left as it is", "difftest.harness": "left", "gate": "left",
                         "t.tests_test_eval.c": "left"}) == 0
    a = nxt(ws)
    assert a["action"] == "job" and "verify harness source" in a["cmd"] and "last try" in a["why"]
    assert run_job(a) == 0 and ws.is_done("tests", "difftest.source")
    a = nxt(ws)
    assert a["action"] == "job" and a["cmd"].startswith("tak verify harness --ws") and run_job(a) == 0
    a = nxt(ws)
    assert ws.state["phase"] == "testfix" and "difftest.source" not in kinds(ws) and "difftest.harness" not in kinds(ws)
    assert ws.state["tests"]["last"] == ["difftest.source", "difftest.harness"]


def test_the_fix_loop_starts_from_a_round_after_the_ones_the_master_measured(ws):
    root = at_tests(ws)
    a = nxt(ws)
    the_builder(a)
    assert verify_harness(ws)["ok"]
    for k in ("t.tests_test_eval.c", "gate"):
        ws.write_receipt("tests", k, True, {})
    assert tak("check", "run", "0", "--ws", root) == 0     # the master runs the whole measure for itself
    assert hands_in(ws) == 0
    a = nxt(ws)
    assert ws.state["phase"] == "testfix" and ws.state["testfix"]["first_round"] == 1
    assert master.base(ws, TESTFIX) == 1 and "check run 1" in a["cmd"] and "round 1 of the measure" in a["why"]
    assert any("the test-fix loop starts from round 1" in n["msg"] for n in ws.state["notes"])


def test_a_master_sent_after_one_that_was_told_what_tak_found_reads_it_in_its_brief(ws):
    at_tests(ws)
    a = nxt(ws)
    the_builder(a)
    for i in (4,):                                         # no case makes the old program fail any more
        (difftest.dt_dir(ws) / "cases" / f"c{i}.json").unlink()
    assert verify_harness(ws)["ok"]
    assert hands_in(ws) == 1                               # parts left with no word, and tak's measures find something
    told = measure.told(ws)
    assert [f["id"] for f in told] == ["calc: the old code never fails"] and told[0]["kind"] == "tests.error_side_unseen"
    hand_in(ws, a["label"], lost=[U])                      # it died before it could answer
    a = nxt(ws)                                            # its check, run for it: still nothing said of the parts
    assert "settle tests master" in a["cmd"] and run_job(a) == 0 and not ws.is_done(L, U)
    a = nxt(ws)
    the_builder(a)
    b = brief(ws, L, U)
    assert "## What tak measured in the measure" in b and "`calc: the old code never fails`" in b
    assert hands_in(ws, {"gate": "left", "t.tests_test_eval.c": "left",
                         "calc: the old code never fails": "it has no error to print: any input is a number"}) == 0
    nxt(ws)
    line = next(x for x in trust.lines(ws) if x["kind"] == "tests.error_side_unseen")
    assert "said once to the agent that builds the measure" in line["next"] and "any input is a number" in line["next"]


# ---------------------------------------------------------------- a repo split in modules
def test_a_module_has_both_sends_and_the_top_one_for_the_whole_repos_cases(mws):
    from helpers import modules as mh

    from tak.run.ws import ModuleWorkspace
    ws = mws
    mh.to_modules(ws)                                       # a split repo, its acceptance tests off
    configure(ws, measure={"early": True})
    mod = ModuleWorkspace(ws, analyze_order(ws)[0])
    assert step_measure._on(mod) and not step_measure._on(ws)     # a module is a run of its own phases; the top is not
    assert measure.parts(ws, E) == [] and step_measure.repo(ws) is None and step_measure.repo_ready(ws) is None
    configure(ws, acceptance={"kind": "app"})
    assert [p.key for p in measure.parts(ws, E)] == ["acc.features"] and measure.last_send(ws, E)
    assert not measure.last_send(mod, E) and measure.last_send(mod, L)


def analyze_order(ws) -> list[str]:
    from tak.run import modulesjson
    return modulesjson.modules(ws)["order"]
