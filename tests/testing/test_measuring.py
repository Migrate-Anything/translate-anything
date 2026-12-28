"""The measure as `tak next` gets it built (tak/phases/measure/step_measure.py): one agent, sent beside the phases for the half the
old code gives, and the lead for the rest."""

import json
import os

import pytest
from conftest import ROOT, configure, hand_in
from helpers.fake_program import agent_trace, until
from helpers.fixloop import RIGHT, calc, loop
from helpers.flow import nxt, tak, verify_harness
from helpers.measure import lead_hands_in, the_builder

from tak.core.util import read_json
from tak.driver import dispatch, procs, side, swarm
from tak.phases.machine import next_action
from tak.phases.measure import measure, step_measure
from tak.phases.measure.loops import TESTFIX
from tak.phases.table import brief
from tak.run import dispatched, trust

E, U = measure.EARLY, measure.UID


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
    for phase in ("analyze", "docs"):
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


def test_the_lead_waits_for_an_early_master_still_at_work(ews, tmp_path, monkeypatch):
    ws = ews
    agent_does(tmp_path, monkeypatch, ws, None, sleep=120)
    loop(ws, harness="fake", measure={"early": True})
    ws.set_phase("scaffold")
    step_measure.early(ws)
    (lane,) = [rec for _, rec in side.lanes(ws)]
    ws.set_phase("testfix")
    ws._state = None
    a = next_action(ws)
    assert a["action"] == "job" and a["cmd"].startswith("tak side wait") and "still at work" in a["why"]
    assert dispatch.load(ws, lane["label"])["status"] == "running"


# ---------------------------------------------------------------- the rest of it, the lead's
def test_the_lead_is_sent_with_the_parts_left_and_the_ones_it_leaves_are_booked_with_its_words(ws):
    loop(ws)
    a = nxt(ws)
    the_builder(a)
    assert read_json(ws.tak / "tests" / "inventory.json")["by"] == "draft"        # tak wrote the list of units
    b = brief(ws, TESTFIX.phase, U)
    assert all(f"- `{k}`: " in b for k in ("difftest.source", "difftest.harness", "t.tests_test_eval.c", "gate"))
    calc(ws, RIGHT)
    assert verify_harness(ws)["ok"]
    assert "master.left" in lead_hands_in(ws)              # two parts left and nothing said of them
    assert lead_hands_in(ws, {"t.tests_test_eval.c": "the test file needs a tool this machine lacks",
                              "gate": "no test file to build"}) == []
    hand_in(ws, a["label"])
    a = nxt(ws)
    assert ws.state["phase"] == "materials" and ws.attempts(TESTFIX.phase, U) == 1
    lines = {x["unit"]: x for x in trust.lines(ws)}
    assert lines["t.tests_test_eval.c"]["kind"] == "tests.part_not_built" and lines["gate"]["kind"] == "tests.gate_fails"
    assert "its builder said: [platform] no test file to build" in lines["gate"]["next"]


# ---------------------------------------------------------------- a repo split in modules
def test_a_module_has_its_send_and_the_top_one_for_the_whole_repos_cases(mws):
    from helpers import modules as mh

    from tak.run.ws import ModuleWorkspace
    ws = mws
    mh.to_modules(ws)                                       # a split repo, its acceptance tests off
    configure(ws, measure={"early": True})
    mod = ModuleWorkspace(ws, analyze_order(ws)[0])
    assert step_measure._on(mod) and not step_measure._on(ws)     # a module is a run of its own phases; the top is not
    assert measure.parts(ws, E) == [] and step_measure.repo(ws) is None and step_measure.repo_ready(ws) is None
    configure(ws, acceptance={"kind": "app"})
    assert [p.key for p in measure.parts(ws, E)] == ["acc.features"]


def analyze_order(ws) -> list[str]:
    from tak.run import modulesjson
    return modulesjson.modules(ws)["order"]
