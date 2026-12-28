"""The process route (tak/driver/swarm.py): tak starts each unit's agent itself, a process of the run's agent program,
in a job, instead of Claude Code's Workflow tool. The program here is tests/helpers/agent_cli.py by the fake cards of
tests/conftest.py: $AGENT_PLAN says what each unit's agent does (sleep, print, exit), $AGENT_TRACE notes when each
started and ended."""

import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest
from conftest import ROOT, configure, hand_in
from helpers.actions import is_swarm_job
from helpers.fake_program import agent_plan, agent_trace, until
from helpers.survive import nxt, to_plan_root

from tak.cli import main, runloop
from tak.cli.report import runreport
from tak.cli.report.status import status
from tak.core import proc
from tak.driver import dispatch, job, journal, procs, swarm, watch, wf
from tak.driver.programs import harness
from tak.phases.machine import next_action


@pytest.fixture
def pws(ws, tmp_path, monkeypatch):
    """A run whose agent program is the fake one: the process route. Its agents note their starts and ends."""
    configure(ws, harness="fake")
    monkeypatch.setenv("AGENT_TRACE", str(tmp_path / "trace.jsonl"))
    monkeypatch.setenv("PYTHONPATH", str(ROOT))          # a job is `python -m tak ...` (tak/driver/job.py run)
    return ws


def unit(uid, *deps):
    return {"id": uid, "kind": "plan", "agent": "planner", "agent_type": "unit-reader", "deps": list(deps)}


def sent(ws, *units, phase="plan", models=None):
    """A dispatch of the process route as `tak next` makes it (tak/phases/common/send.py _dispatch), and its job offered.
    `models`: unit -> what tak asked for it ({"model": the program's name, ...}), as `tak next` records it."""
    label = dispatch.new_label(ws, phase)
    path = wf.write_units(ws, label, {"phase": phase, "round": None, "units": list(units)})
    dispatch.start(ws, phase, label, [u["id"] for u in units], path, models, route=swarm.PROCESS)
    assert swarm.offer(ws, label, "test", path, len(units))["action"] == "job"
    return label


def counts(ws, *ids, phase="plan"):
    return {u: (ws.attempts(phase, u), ws.interrupts(phase, u)) for u in ids}


def job_proc(ws, label):
    """The job as the runner starts it: a process of its own (its session), `tak swarm run`."""
    return subprocess.Popen([sys.executable, "-m", "tak", "swarm", "run", label, "--ws", str(ws.root)],
                            start_new_session=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)


# ---------------------------------------------------------------- the route, the offer, who owns the dispatch
def test_the_route_is_the_configs_and_any_program_but_the_workflow_drivers_takes_process(ws):
    assert swarm.route(ws) == "workflow"
    ws.state["config"]["swarm"] = "process"
    assert swarm.route(ws) == "process"
    ws.state["config"].update(swarm="workflow", harness="fake")
    assert swarm.route(ws) == "process"               # only Claude Code has the Workflow tool
    ws.state["config"]["harness"] = "/some/folder/of/my-card"
    assert swarm.route(ws) == "process"


def test_the_process_route_offers_a_job_and_a_units_file_until_the_dispatch_closes(pws):
    a = to_plan_root(pws)                              # the helpers see the job as the workflow it replaces
    assert a["swarm_job"] and a["cmd"] == f"tak swarm run {a['label']} --ws {pws.root}" and "warning" not in a
    rec = dispatch.load(pws, a["label"])
    assert rec["route"] == "process" and rec["script"] == a["script_path"] and a["script_path"].endswith(".json")
    assert [u["id"] for u in wf.read(a["script_path"])["units"]] == ["ROOT"]
    assert job.load(pws)["args"] == swarm.args(a["label"]) and job.load(pws)["status"] == "pending"
    # the driver ends its turn (the runner runs the job): `tak next` again offers the same job, nothing else
    pws._state = None
    b = next_action(pws)
    assert is_swarm_job(b) and b["cmd"] == a["cmd"] and job.load(pws)["n"] == job.load(pws)["n"]
    hand_in(pws, a["label"])                            # the job ran: the dispatch is closed, the phase goes on
    assert dispatch.load(pws, a["label"])["status"] == "finished" and pws.attempts("plan", "ROOT") == 1
    assert job.load(pws)["status"] == "ok"


def test_a_dispatch_of_the_process_route_outlives_the_driver_that_sent_it(pws, tmp_path, monkeypatch):
    """The driver ends its turn right after the offer: its end (`tak driver ended`), the next driver's `tak next`
    (another run id), and the watchdog of driver runs leave the job's dispatch alone, and count nothing."""
    a = to_plan_root(pws)
    log = tmp_path / "driver.log"
    log.write_text("")
    runloop.ended(pws, log, 0)
    monkeypatch.setenv("TAK_DRIVER_RUN", "run2")
    assert dispatch.recover(pws) is None
    assert watch.check(pws, log) is None
    dispatch.interrupt(pws, "stuck")                    # with no name: only the workflows of the driver run that ended
    assert dispatch.load(pws, a["label"])["status"] == "running"
    assert counts(pws, "ROOT") == {"ROOT": (0, 0)}
    assert dispatch.interrupt(pws, "stuck", a["label"])           # by its name it can be closed (a person's call)
    assert dispatch.load(pws, a["label"])["status"] == "interrupted"


def test_a_job_that_stopped_the_run_stops_it_until_it_is_run_again(pws, tmp_path, monkeypatch):
    a = to_plan_root(pws)
    rec = job.load(pws)
    rec.update(status="failed", exit=swarm.GAVE_UP)
    job.save(pws, rec)
    job.stop(pws, "deps scan", "not mine", "-")                   # another job's command: nothing
    assert "stop" not in job.load(pws)
    job.stop(pws, swarm.args(a["label"]), "the API refuses the key", "fix the key")
    pws._state = None
    act = next_action(pws)
    assert act["action"] == "stop" and "the API refuses the key" in act["why"] and "tak job run" in act["fix"]
    assert job.run(pws) == 0                                      # by hand, once fixed: the same job goes on
    assert "stop" not in job.load(pws) and dispatch.load(pws, a["label"])["status"] == "finished"
    assert [t["event"] for t in agent_trace(tmp_path) if t["unit"] == "ROOT"] == ["start", "end"]


def test_init_refuses_a_route_or_a_cap_it_cannot_use(tmp_path, capsys):
    src = ROOT / "tests" / "fixtures" / "tiny-c"
    for bad in ("swarm=threads", "swarm_agents=0", "swarm_agents=true", 'swarm_agents="4"'):
        assert main(["init", str(src), "--pair", "fake-rust", "--out", str(tmp_path / "o"), "--set", bad]) == 2, bad
        assert "swarm" in json.loads(capsys.readouterr().out)["error"]
        assert not (tmp_path / "o").exists()


# ---------------------------------------------------------------- the job: order, cap, ends
def test_a_unit_starts_once_its_deps_ended_also_a_failed_one(pws, tmp_path, monkeypatch):
    agent_plan(tmp_path, monkeypatch, {"A": {"exit": 1, "ticks": 2}, "*": {"ticks": 2}})
    label = sent(pws, unit("A"), unit("B", "A"), unit("C", "B"), unit("D"))
    assert swarm.run(pws, label, poll=0.01) == 0
    t = agent_trace(tmp_path)
    at = {(x["unit"], x["event"]): x["at"] for x in t}
    assert at["A", "end"] <= at["B", "start"] and at["B", "end"] <= at["C", "start"]
    assert at["D", "start"] < at["A", "end"]                         # no dep: it went with A
    rec = dispatch.load(pws, label)
    # A failed (no words, exit 1): one interruption; the others ended by themselves: a try each
    assert rec["status"] == "finished" and rec["interrupted_units"] == ["A"]
    assert counts(pws, "A", "B", "C", "D") == {"A": (0, 1), "B": (1, 0), "C": (1, 0), "D": (1, 0)}
    assert {u: r.get("by") for u, r in rec["results"].items()} == {"A": None, "B": "log", "C": "log", "D": "log"}
    logs = swarm.log_dir(pws, label)
    assert sorted(p.name for p in logs.glob("*.jsonl")) == ["A.jsonl", "B.jsonl", "C.jsonl", "D.jsonl"]
    assert (logs / "B.jsonl").read_text().count('"tick"') == 2
    assert swarm.run(pws, label) == 0 and len(agent_trace(tmp_path)) == len(t)    # closed: run again, nothing starts


def test_no_more_agents_at_once_than_the_cap(pws, tmp_path, monkeypatch):
    configure(pws, swarm_agents=2)
    agent_plan(tmp_path, monkeypatch, {"*": {"sleep": 0.4}})
    label = sent(pws, *(unit(f"U{i}") for i in range(5)))
    assert swarm.run(pws, label, poll=0.01) == 0
    peak = n = 0
    for x in sorted(agent_trace(tmp_path), key=lambda x: (x["at"], x["event"] == "start")):
        n += 1 if x["event"] == "start" else -1
        peak = max(peak, n)
    assert peak == 2 and len(agent_trace(tmp_path)) == 10


def test_the_agents_task_model_and_tool_set_are_the_units(pws, tmp_path, monkeypatch):
    monkeypatch.delenv("AGENT_TRACE")
    monkeypatch.setenv("AGENT_REC", str(tmp_path / "rec.json"))
    u = {**unit("A"), "model": "m-small", "effort": "low"}
    label = sent(pws, u)
    assert swarm.run(pws, label, poll=0.01) == 0
    rec = json.loads((tmp_path / "rec.json").read_text())
    from tak.driver import task
    assert rec["argv"][0] == task.text(pws, "plan", u)
    assert rec["argv"][1:6] == ["--model", "m-small", "--effort=low", "--toolset", "unit-reader"] or \
        rec["argv"][1:4] == ["--model", "m-small", "--effort=low"]
    assert rec["env"]["TAK_AGENT_LOG"] == str(swarm.log_dir(pws, label) / "A.jsonl")
    assert rec["env"]["TAK_PLUGIN_ROOT"] is None and rec["cwd"] == str(pws.root / ".scratch")


@pytest.mark.skipif(not procs.PROC.is_dir(), reason="the marks are read from /proc")
def test_what_an_agent_left_running_is_stopped_when_it_ends(pws, tmp_path, monkeypatch):
    agent_plan(tmp_path, monkeypatch, {"A": {"leave": True}})
    label = sent(pws, unit("A"))
    assert swarm.run(pws, label, poll=0.01) == 0
    (left,) = [x["pid"] for x in agent_trace(tmp_path) if x["event"] == "left"]
    try:
        assert until(lambda: not proc.alive(left), 10)
    finally:
        procs.stop([left], grace=0)


def test_an_agent_that_handed_in_and_stays_is_stopped_and_came_back(pws, tmp_path, monkeypatch):
    """H hands in its words, then its process stays for two minutes (as an agent's does when a `sleep` it left in
    the background keeps its session open after `tak say`). After SAID_GRACE the job stops it and what it left
    running, and the unit came back: a try, no interruption, not a stalled one. W says nothing and works on to its
    own end."""
    monkeypatch.setattr(swarm, "SAID_GRACE", 0.3)
    said = pws.said_path("plan", "H")
    said.parent.mkdir(parents=True, exist_ok=True)
    agent_plan(tmp_path, monkeypatch, {
        "H": {"leave": True, "write": {os.path.relpath(said, harness.cwd(pws)): json.dumps({"summary": "done"})},
              "sleep": 120},
        "W": {"ticks": 15}})
    label = sent(pws, unit("H"), unit("W"))
    t0 = time.time()
    assert swarm.run(pws, label, poll=0.02, look=0.1) == 0
    assert time.time() - t0 < 60
    rec = dispatch.load(pws, label)
    assert rec["status"] == "finished" and not rec.get("interrupted_units") and not rec.get("stalled")
    assert counts(pws, "H", "W") == {"H": (1, 0), "W": (1, 0)}
    events = {(x["unit"], x["event"]) for x in agent_trace(tmp_path)}
    assert ("W", "end") in events and ("H", "end") not in events
    (left,) = [x["pid"] for x in agent_trace(tmp_path) if x["event"] == "left"]
    try:
        assert until(lambda: not proc.alive(left), 10)              # what it started went with it
    finally:
        procs.stop([left], grace=0)


def test_an_agent_that_handed_in_has_the_grace_to_end_by_itself(pws, tmp_path, monkeypatch):
    """The words are in and the agent ends half a second later, within the grace: nothing stops it."""
    said = pws.said_path("plan", "H")
    said.parent.mkdir(parents=True, exist_ok=True)
    agent_plan(tmp_path, monkeypatch, {
        "H": {"write": {os.path.relpath(said, harness.cwd(pws)): json.dumps({"summary": "done"})}, "sleep": 0.5}})
    label = sent(pws, unit("H"))
    assert swarm.run(pws, label, poll=0.02, look=0.1) == 0
    assert ("H", "end") in {(x["unit"], x["event"]) for x in agent_trace(tmp_path)}
    assert counts(pws, "H") == {"H": (1, 0)}


# ---------------------------------------------------------------- an agent that stands still, a job that is stopped
def test_an_agent_that_stands_still_is_stopped_alone(pws, tmp_path, monkeypatch):
    """S prints nothing and the run's files do not move: stopped after stall_minutes, an interruption. T's log grows
    all the while (the logs of the agents are not the run's files: T does not keep S alive). E prints nothing but
    errors: a program that asks its model again may say so there alone, and is not stopped for an API that is down."""
    configure(pws, stall_minutes=1 / 60)
    agent_plan(tmp_path, monkeypatch, {"S": {"sleep": 60, "leave": True}, "T": {"ticks": 30},
                                       "E": {"err_ticks": 30}})
    label = sent(pws, unit("S"), unit("T"), unit("E"))
    t0 = time.time()
    assert swarm.run(pws, label, poll=0.02, look=0.2) == 0
    assert time.time() - t0 < 20
    rec = dispatch.load(pws, label)
    assert rec["stalled"] == ["S"] and rec["interrupted_units"] == ["S"]
    assert counts(pws, "S", "T", "E") == {"S": (0, 1), "T": (1, 0), "E": (1, 0)}
    assert ("S", "end") not in {(x["unit"], x["event"]) for x in agent_trace(tmp_path)}
    (left,) = [x["pid"] for x in agent_trace(tmp_path) if x["event"] == "left"]
    try:
        assert until(lambda: not proc.alive(left), 10)              # what it started went with it
    finally:
        procs.stop([left], grace=0)


def test_an_agent_that_ended_while_the_job_was_busy_does_not_stand_still(pws, tmp_path, monkeypatch):
    """L ends while the job is busy with F, which ended first, for longer than stall_minutes: its log is old by the next
    look, but it stands still no more than any agent that has ended. It is one that came back, not an interruption."""
    configure(pws, stall_minutes=3 / 60)
    agent_plan(tmp_path, monkeypatch, {"L": {"sleep": 1.5}, "F": {}})
    check = swarm.Swarm._check

    def slow(self, uid):
        if uid == "F":
            assert until(lambda: ("L", "end") in {(x["unit"], x["event"]) for x in agent_trace(tmp_path)}, 30)
            time.sleep(4)
        check(self, uid)
    monkeypatch.setattr(swarm.Swarm, "_check", slow)
    label = sent(pws, unit("L"), unit("F"))
    assert swarm.run(pws, label, poll=0.02, look=0.1) == 0
    assert not dispatch.load(pws, label).get("stalled")
    assert counts(pws, "L", "F") == {"L": (1, 0), "F": (1, 0)}


@pytest.mark.skipif(not procs.PROC.is_dir(), reason="the marks are read from /proc")
def test_a_job_killed_and_run_again_goes_on_without_starting_twice(pws, tmp_path, monkeypatch):
    """One agent at a time: R ends, K is at work when the job is killed (SIGKILL: no time to stop anything), N never
    started. Run again: R and K are not started again (K's agent is stopped: it counts one interruption, the phase
    sends it again), N is."""
    configure(pws, swarm_agents=1)
    agent_plan(tmp_path, monkeypatch, {"K": {"sleep": 120}})
    label = sent(pws, unit("R"), unit("K"), unit("N"))
    p = job_proc(pws, label)
    try:
        assert until(lambda: ("K", "start") in {(x["unit"], x["event"]) for x in agent_trace(tmp_path)}, 30)
        os.killpg(p.pid, signal.SIGKILL)
        p.wait(10)
    finally:
        if p.poll() is None:
            p.kill()
    k_agent = json.loads((swarm.log_dir(pws, label) / swarm.BOOK).read_text())["units"]["K"]["pid"]
    assert proc.alive(k_agent)                                      # its own session: the kill did not reach it
    assert dispatch.load(pws, label)["status"] == "running"
    assert swarm.run(pws, label, poll=0.01) == 0
    assert until(lambda: not proc.alive(k_agent), 10)
    starts = [x["unit"] for x in agent_trace(tmp_path) if x["event"] == "start"]
    assert sorted(starts) == ["K", "N", "R"]
    rec = dispatch.load(pws, label)
    assert rec["interrupted_units"] == ["K"] and counts(pws, "R", "K", "N") == {"R": (1, 0), "K": (0, 1), "N": (1, 0)}
    assert swarm.run(pws, label) == 0 and len(agent_trace(tmp_path)) == len(starts) * 2 - 1


@pytest.mark.skipif(not procs.PROC.is_dir(), reason="the marks are read from /proc")
def test_a_job_told_to_stop_stops_its_agents_within_the_runners_grace(pws, tmp_path, monkeypatch):
    agent_plan(tmp_path, monkeypatch, {"*": {"sleep": 120}})
    label = sent(pws, unit("A"), unit("B"))
    p = job_proc(pws, label)
    try:
        assert until(lambda: len(agent_trace(tmp_path)) == 2, 30)
        t0 = time.time()
        p.send_signal(signal.SIGTERM)
        assert p.wait(10) == 128 + signal.SIGTERM and time.time() - t0 < 5
    finally:
        if p.poll() is None:
            p.kill()
    assert not (procs.marked(str(swarm.log_dir(pws, label)) + os.sep) or [])
    assert dispatch.load(pws, label)["status"] == "running"           # the job, run again, goes on


# ---------------------------------------------------------------- the model's API
LIMIT = "\n".join(json.dumps(x) for x in (
    {"type": "rate_limit_event", "rate_limit_info": {"status": "rejected", "resetsAt": "{reset}"}},
    {"type": "result", "subtype": "success", "is_error": True, "api_error": "usage_limit_reached",
     "result": "You've hit your limit"}))
DONE = json.dumps({"type": "result", "subtype": "success", "is_error": False, "result": "done"})


def limit(reset: int) -> str:
    return LIMIT.replace('"{reset}"', str(reset))


def test_a_usage_limit_waits_until_it_lifts_and_starts_the_cut_agents_again(pws, tmp_path, monkeypatch):
    """L hits the limit; M, already at work, ends. No agent starts until the limit lifts (reset + 2 min); then L
    starts again, and its cut try counts nothing. The log of the cut try is kept."""
    configure(pws, harness="fake-claude")
    reset = int(time.time()) + 3600
    agent_plan(tmp_path, monkeypatch, {"L": [{"out": limit(reset), "exit": 1}, {"out": DONE}],
                                 "M": {"out": DONE, "ticks": 3}, "N": {"out": DONE}})
    label = sent(pws, unit("L"), unit("M"), unit("N", "L"))
    slept = []
    assert swarm.run(pws, label, poll=0.01, sleep=slept.append) == 0
    assert len(slept) == 1 and reset + 120 - time.time() - 5 < slept[0] <= reset + 120 - time.time() + 5
    starts = [x["unit"] for x in agent_trace(tmp_path) if x["event"] == "start"]
    assert starts.count("L") == 2 and starts.count("N") == 1 and starts.index("N") > starts.index("L", 1)
    assert counts(pws, "L", "M", "N") == {"L": (1, 0), "M": (1, 0), "N": (1, 0)}
    logs = swarm.log_dir(pws, label)
    assert "usage_limit_reached" in (logs / "L.1.jsonl").read_text() and "done" in (logs / "L.jsonl").read_text()
    # the run log still says the limit, though L's last try ended well
    from tak.cli.report import runlog
    agents = dispatch.load(pws, label)["agents"]
    assert agents["L"]["api_errors"] == {"session_limit": 1} and "api_errors" not in agents["M"]
    assert runlog._calls(pws)["api_errors"] == {"agent session_limit": 1}
    # and the cut is one interruption of the run, with a cause outside it: nothing counted for L (above)
    (cut,) = dispatch.interruptions(pws)
    assert (cut["phase"], cut["reason"], cut["units"], cut["waited_s"]) == ("plan", "session_limit", ["L"], slept[0])
    assert "hit your limit" in cut["errors"]["L"] and "gave_up" not in cut


def test_a_limit_past_the_wait_stops_the_run_and_the_job_run_again_goes_on(pws, tmp_path, monkeypatch):
    configure(pws, harness="fake-claude")
    monkeypatch.setenv("GATEWAY_WAIT_MAX", "60")
    agent_plan(tmp_path, monkeypatch, {"L": [{"out": limit(int(time.time()) + 86400), "exit": 1}, {"out": DONE}]})
    label = sent(pws, unit("L"))
    assert job.run(pws) == swarm.GAVE_UP
    rec = job.load(pws)
    assert rec["status"] == "failed" and "past the wait limit" in rec["stop"]["why"]
    api = rec["stop"]["api"]                                          # the stop says the API caused it, and when
    assert api["kind"] == "session_limit" and api["reset_at"] > time.time() + 86000 and "model" in api
    assert dispatch.load(pws, label)["status"] == "running" and counts(pws, "L") == {"L": (0, 0)}
    (cut,) = status(pws)["interruptions"]                             # said while the run stands at the stop
    assert (cut["reason"], cut["units"], cut["gave_up"], cut["waited_s"]) == ("session_limit", ["L"], True, 0)
    pws._state = None
    assert next_action(pws)["action"] == "stop"
    assert job.run(pws) == 0                                          # by hand, the limit gone
    assert dispatch.load(pws, label)["status"] == "finished" and counts(pws, "L") == {"L": (1, 0)}
    assert dispatch.interruptions(pws) == [cut]                       # once: the job run again cut nothing
    pws._state = None
    assert next_action(pws)["action"] != "stop"


def test_an_api_that_refuses_the_key_stops_the_run_at_once(pws, tmp_path, monkeypatch):
    configure(pws, harness="fake-claude")
    refused = json.dumps({"type": "result", "subtype": "success", "is_error": True, "api_error_status": 401,
                          "result": "API Error: 401 invalid x-api-key"})
    agent_plan(tmp_path, monkeypatch, {"L": {"out": refused, "exit": 1}, "M": {"out": DONE, "sleep": 0.3}})
    label = sent(pws, unit("L"), unit("M", "L"))
    slept = []
    assert swarm.run(pws, label, poll=0.01, sleep=slept.append) == swarm.GAVE_UP
    assert slept == [] and [x["unit"] for x in agent_trace(tmp_path) if x["event"] == "start"] == ["L"]
    assert dispatch.load(pws, label)["status"] == "running" and counts(pws, "L") == {"L": (0, 0)}
    assert job.load(pws)["stop"]["api"]["kind"] == "refused"
    (cut,) = dispatch.interruptions(pws)                              # named as the Workflow route names it
    assert (cut["reason"], cut["units"], cut["gave_up"]) == ("gateway_config", ["L"], True)
    assert "401 invalid x-api-key" in cut["errors"]["L"]


@pytest.mark.parametrize("how", ["runner", "by_hand"])
def test_a_run_a_limit_stopped_goes_on_and_its_run_log_tells_the_stop(pws, tmp_path, monkeypatch, how):
    """The whole incident, as a real run had it: a usage limit that lifts past the wait limit stops the run. The
    runner started again asks the model: no answer, the run stays stopped; five hours later it answers, and the
    runner runs the job again by itself (`runner`), or a person does (`by_hand`). Either way the run log says five
    hours stopped and one hour of work in the phase, the limit as an API error, and one interruption that counts
    nothing for the unit."""
    import datetime as dt

    from tak.cli.report import runlog
    configure(pws, harness="fake-claude")
    monkeypatch.setenv("GATEWAY_WAIT_MAX", "60")
    tries = [{"out": limit(int(time.time()) + 86400), "exit": 1}, {"out": DONE}]
    no_answer = json.dumps({"type": "result", "subtype": "success", "is_error": True, "result": "You've hit your limit"})
    agent_plan(tmp_path, monkeypatch, {"L": tries, "--probe": {"out": no_answer}})
    label = sent(pws, unit("L"))
    said = []

    def loop():     # the phase machine while the dispatch is open; the run is over once its job closed it
        return runloop.loop(pws.root, tell=said.append, nxt=lambda w: next_action(w) if dispatch.load(
            w, label)["status"] == "running" else {"action": "done"})

    def starts():
        return [x["unit"] for x in agent_trace(tmp_path) if x["event"] == "start"]
    got = loop()                                                      # the job stops the run
    assert got["action"] == "stop" and got["api"]["kind"] == "session_limit" and "past the wait limit" in got["why"]
    again = loop()                                                    # started again too early: asked, no answer
    assert again["action"] == "stop" and again["why"].endswith("asked the model again just now: no answer")
    assert starts() == ["L"] and job.load(pws)["stop"]

    def ago(hours):
        t = dt.datetime.now(dt.timezone.utc).replace(tzinfo=None) - dt.timedelta(hours=hours)
        return t.isoformat(timespec="seconds")
    rec = job.load(pws)                                               # all of it six hours back: one hour of work,
    rec["ended"] = ago(5)                                             # then five hours at the stop
    job.save(pws, rec)
    st = pws.state
    st["created"], st["history"] = ago(6), [{"phase": "plan", "at": ago(6)}]
    pws.save()
    drec = dispatch.load(pws, label)
    drec["started"] = ago(6)
    drec["outside_cuts"][0]["at"] = ago(5)
    dispatch.save(pws, drec)
    agent_plan(tmp_path, monkeypatch, {"L": tries})                         # the limit lifted: the model answers
    if how == "runner":
        # what `tak init` writes when the runner starts: nothing moved since the job ended. The job run again tells
        # the same hours, which count once
        journal.append(pws.tak / "runlog" / "kit.jsonl", {"at": ago(0), "kind": "resume", "idle_from": ago(5)})
        assert loop() == {"action": "done"}
        assert any("running the job again" in x for x in said)
    else:
        assert job.run(pws) == 0
    assert starts() == ["L", "L"] and "stop" not in job.load(pws)
    assert dispatch.load(pws, label)["status"] == "finished" and counts(pws, "L") == {"L": (1, 0)}
    w = runlog._wall(pws, ago(0))
    assert w["stopped_hours"] == pytest.approx(5.0, abs=0.02) and w["per_phase_hours"]["plan"] == pytest.approx(
        1.0, abs=0.02)
    assert runlog._calls(pws)["api_errors"] == {"agent session_limit": 1}
    assert [(i["phase"], i["reason"], i["units"]) for i in w["interruptions"]] == [("plan", "session_limit", 1)]


# ---------------------------------------------------------------- tokens and cost of the agents
AGENT_LOG = (ROOT / "tests" / "driver" / "logs" / "claude-code-agent.jsonl").read_text()   # a real agent's, cut down
RESULT = AGENT_LOG.strip().splitlines()[-1]
MESSAGES = "\n".join(AGENT_LOG.strip().splitlines()[:-1])
HAIKU = {"in": 10, "cw5m": 0, "cw1h": 6009, "cr": 179210, "out": 2291}


def test_each_agents_tokens_and_cost_go_into_the_dispatch_record(pws, tmp_path, monkeypatch):
    """What the reader read in each agent's log, priced: Claude Code's own cost. An agent whose result carries no
    counts ended all the same: its messages are counted (none here)."""
    configure(pws, harness="fake-claude")
    agent_plan(tmp_path, monkeypatch, {"A": {"out": AGENT_LOG}, "B": {"out": DONE}})
    label = sent(pws, unit("A"), unit("B"))
    assert swarm.run(pws, label, poll=0.01) == 0
    rec = dispatch.load(pws, label)
    a = rec["agents"]["A"]
    assert (a["model"], a["tokens"], a["cost_usd"], a["tries"], a["turns"], a["api_ms"]) == \
        ("claude-haiku-5-5", HAIKU, 0.00414, 1, 5, 14023)
    assert a["models"]["claude-haiku-5-5"]["priced_by"] == "harness" and a["version"] == "2.1.325"
    assert a["harness"] == "fake-claude" and a["log"] == str(swarm.log_dir(pws, label) / "A.jsonl")
    assert a["state"] == "done" and a["started"] and a["duration_ms"] >= 0
    b = rec["agents"]["B"]
    assert b["tokens"] == {k: 0 for k in HAIKU} and b["cost_usd"] is None and "not_measured" not in b
    assert rec["harness"] == {"name": "fake-claude", "version": None}


def test_an_agent_whose_program_says_no_tokens_is_not_measured_never_free(pws, tmp_path, monkeypatch):
    label = sent(pws, unit("A"))                                   # the card `fake`: no reader, the exit code alone
    assert swarm.run(pws, label, poll=0.01) == 0
    a = dispatch.load(pws, label)["agents"]["A"]
    assert a["not_measured"] and a["tokens"] is None and a["cost_usd"] is None and a["model"] == "?"


def test_a_unit_started_again_in_the_job_counts_every_try(pws, tmp_path, monkeypatch):
    """L's first try hits a usage limit after it spent tokens; started again once it lifts, it spends them again."""
    configure(pws, harness="fake-claude")
    cut = json.loads(RESULT) | {"is_error": True, "api_error": "usage_limit_reached", "result": "You've hit your limit"}
    first = limit(int(time.time()) + 60).splitlines()[0] + "\n" + json.dumps(cut)
    agent_plan(tmp_path, monkeypatch, {"L": [{"out": first, "exit": 1}, {"out": AGENT_LOG}]})
    label = sent(pws, unit("L"))
    assert swarm.run(pws, label, poll=0.01, sleep=lambda s: None) == 0
    a = dispatch.load(pws, label)["agents"]["L"]
    assert a["tries"] == 2 and a["tokens"] == {k: 2 * n for k, n in HAIKU.items()} and a["cost_usd"] == 0.008281


@pytest.mark.skipif(not procs.PROC.is_dir(), reason="the marks are read from /proc")
def test_an_agent_a_killed_job_left_counts_what_it_spent_estimated(pws, tmp_path, monkeypatch):
    """K is at work when the job is killed: its log has its messages, no result. Run again, the job counts what they
    say, priced by what R, of the same model, cost per token (K's output is short: its log's lines, no transcript)."""
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "no-claude"))
    pws.state["config"].update(harness="fake-claude", swarm_agents=1)
    pws.save()
    agent_plan(tmp_path, monkeypatch, {"R": {"out": AGENT_LOG}, "K": {"first": MESSAGES, "sleep": 120}})
    label = sent(pws, unit("R"), unit("K"))
    p = job_proc(pws, label)
    try:
        assert until(lambda: '"assistant"' in _text(swarm.log_dir(pws, label) / "K.jsonl"), 30)
        os.killpg(p.pid, signal.SIGKILL)
        p.wait(10)
    finally:
        if p.poll() is None:
            p.kill()
    assert swarm.run(pws, label, poll=0.01) == 0
    k = dispatch.load(pws, label)["agents"]["K"]
    assert k["tokens"] == {**HAIKU, "out": 30} and k["estimated"]
    assert k["models"]["claude-haiku-5-5"]["priced_by"] == "rate" and 0 < k["cost_usd"] < 0.00414


def test_numbers_that_cannot_be_made_are_a_warning_and_the_dispatch_closes(pws, tmp_path, monkeypatch):
    from tak.driver import agentrows
    from tak.run import trust

    def broken(*a, **k):
        raise ValueError("a book of another shape")
    monkeypatch.setattr(agentrows, "process_rows", broken)
    label = sent(pws, unit("A"))
    assert swarm.run(pws, label, poll=0.01) == 0
    rec = dispatch.load(pws, label)
    assert rec["status"] == "finished" and "agents" not in rec
    assert any(x.get("kind") == "runlog.agents_not_read" for x in trust.lines(pws))


# ---------------------------------------------------------------- the run log of a run of the process route
def test_a_process_route_runs_cost_and_tokens_are_its_agents_own(pws, tmp_path, monkeypatch):
    """No driver run: the run's totals are its agents' rows added up, and REPORT names the program they ran on."""
    from tak.cli.report import runlog
    configure(pws, harness="fake-claude")
    agent_plan(tmp_path, monkeypatch, {"*": {"out": AGENT_LOG}})
    label = sent(pws, unit("A"), unit("B"))
    assert swarm.run(pws, label, poll=0.01) == 0
    c = runlog._cost(pws)
    assert c["total_usd"] == round(2 * 0.0041404, 4) and c["process_agents"] == 2 and not c["estimated"]
    assert c["tokens_per_model"] == {"claude-haiku-5-5": {k: 2 * n for k, n in HAIKU.items()}}
    assert c["per_model_usd"] == {"claude-haiku-5-5": 0.0083} and "driver" not in c["per_phase_usd"]
    assert sum(g["units"] for g in c["per_phase_agent_model"]) == 2
    k = runlog._calls(pws)
    assert k["harnesses"] == {"fake-claude": {"versions": ["2.1.325"], "driver": False, "agents": 2}}
    assert k["api_hours"] == round(2 * 14023 / 3.6e6, 3)
    md = "\n".join(runreport.markdown(runlog.build(pws)))
    assert "| Agent program | fake-claude 2.1.325 (2 agents, each a process of its own) |" in md
    assert "| Cost | $0.01" in md and "at list prices" in md and "agents not measured" not in md
    s = status(pws)
    assert (s["cost_usd"], s["driver_runs"], s["process_agents"]) == (0.01, 0, 2)
    # rows the job could not write (someone closed the dispatch first) are made from its book
    rec = dispatch.load(pws, label)
    del rec["agents"]
    from tak.core.util import write_json
    write_json(dispatch.path(pws, "plan", label), rec)
    assert runlog._cost(pws)["tokens_per_model"] == c["tokens_per_model"]
    # a clone counts from when it was made: these agents are the original run's
    from tak.core.util import now
    time.sleep(1.1)                                       # times are kept to the second
    pws.state["cloned"] = {"at": now(), "from": "/the/original"}
    pws.save()
    c2 = runlog._cost(pws)
    assert c2["total_usd"] == 0 and c2["inherited"]["total_usd"] == round(2 * 0.0041404, 4)


def test_agents_not_measured_or_unpriced_are_said_never_free(pws, tmp_path, monkeypatch):
    from tak.cli.report import runlog
    label = sent(pws, unit("A"))                              # the card `fake`: no reader
    assert swarm.run(pws, label, poll=0.01) == 0
    c = runlog._cost(pws)
    assert c["not_measured_agents"] == 1 and c["per_phase_agent_model"][0]["cost_usd"] is None
    md = "\n".join(runreport.markdown(runlog.build(pws)))
    assert "| Cost | not known (CodeWiki not measured for 1 of its runs" in md and c["total_usd"] is None
    assert "(1 of 1 agents not measured: their program's card reads no tokens) |" in md
    assert "| Cost per phase | plan not measured, codewiki not measured |" in md and "$0.00" not in md
    assert "| plan | ? | ? | ? | 0/1 | not measured |" in md     # the role: `sent` gives none
    assert "cost_usd" not in status(pws)                     # not "$0.00": nothing was measured
    # a program that prints no cost, a model config `prices` does not know: its tokens alone, named
    configure(pws, harness="fake-claude")
    d = json.loads(RESULT)
    d["modelUsage"] = {"gpt-like": {**d["modelUsage"]["claude-haiku-5-5"], "costUSD": None}}
    d["total_cost_usd"] = None
    agent_plan(tmp_path, monkeypatch, {"B": {"out": json.dumps(d)}})
    label = sent(pws, unit("B"))
    assert swarm.run(pws, label, poll=0.01) == 0
    c = runlog._cost(pws)
    assert c["unpriced"] == ["gpt-like"] and c["tokens_per_model"]["gpt-like"]["out"] == 2291
    assert "no price for gpt-like" in "\n".join(runreport.markdown(runlog.build(pws)))
    assert c["total_usd"] is None and (c["unpriced_agents"], c["not_measured_agents"]) == (1, 1)


def test_a_cost_with_no_price_is_said_in_words_never_as_zero(pws, tmp_path, monkeypatch, capsys):
    """A run on a model nobody has a price for (Codex prints no cost, config `prices` lacks the model) once read
    "$0.00" in every cell, next to the words "no price for": the total, each model, each phase, each role, the cost
    per 1K lines, and `tak status`. With a price for some agents the total is theirs, and says it is not the whole."""
    from tak.cli.report import runlog
    pws.state["config"]["harness"] = "fake-codex"
    pws.state["loc"] = {"source": {"code": 1000, "tool": "tokei 0"}}
    pws.save()
    agent_plan(tmp_path, monkeypatch, {"*": {"out": CODEX["work"]}})
    label = sent(pws, unit("A"), unit("B"), models={u: {"model": "gpt-fake-cheap", "agent": "planner"} for u in "AB"})
    assert swarm.run(pws, label, poll=0.01) == 0
    r = runlog.build(pws)
    c = r["cost"]
    assert c["total_usd"] is None and c["per_model_usd"] == {"gpt-fake-cheap": None}
    assert c["per_phase_usd"]["plan"] is None and c["per_phase_missing"]["plan"] == {"unpriced": 2}
    assert c["per_phase_agent_model"][0]["cost_usd"] is None and c["per_phase_agent_model"][0]["unpriced"] == 2
    assert r["loc"]["usd_per_1k_source_lines"] is None and c["unpriced_agents"] == 2
    md = "\n".join(runreport.markdown(r))
    assert "$0.00" not in md and "per 1K source lines" not in md and "at list prices" not in md
    assert "| Cost | not known (CodeWiki not measured for 1 of its runs" in md
    assert ("(no price for gpt-fake-cheap: 2 of 2 agents have no cost and are not in this sum; set config `prices`) |"
            in md)
    assert "| Cost per model | gpt-fake-cheap unpriced |" in md and "| Cost per phase | plan unpriced, " in md
    assert "| plan | planner | gpt-fake-cheap | ? | 0/2 | unpriced |" in md
    s = status(pws)
    assert "cost_usd" not in s and s["cost_unpriced"] == ["gpt-fake-cheap"]
    capsys.readouterr()
    assert main(["status", "--text", "--ws", str(pws.root)]) == 0
    said = capsys.readouterr().out
    assert "not known: no price for gpt-fake-cheap" in said and "$0.00" not in said
    # some agents with a price: the total is theirs, the others are named, and no cost per 1K lines is made of it
    configure(pws, harness="fake-claude")
    agent_plan(tmp_path, monkeypatch, {"C": {"out": AGENT_LOG}})
    label = sent(pws, unit("C"), models={"C": {"agent": "planner"}})
    assert swarm.run(pws, label, poll=0.01) == 0
    r = runlog.build(pws)
    c = r["cost"]
    assert c["total_usd"] == 0.0041 and c["per_phase_usd"]["plan"] == 0.0041
    assert c["per_model_usd"] == {"gpt-fake-cheap": None, "claude-haiku-5-5": 0.0041}
    assert r["loc"]["usd_per_1k_source_lines"] is None
    md = "\n".join(runreport.markdown(r))
    assert "| Cost | $0.00 (not the whole run) " in md and "(no price for gpt-fake-cheap: 2 of 3 agents have no cost" in md
    assert "at list prices" in md and "per 1K source lines" not in md
    assert "| Cost per phase | plan $0.00 (+2 unpriced), " in md
    assert "| Cost per model | gpt-fake-cheap unpriced, claude-haiku-5-5 $0.00 |" in md
    assert status(pws)["cost_usd"] == 0.0 and status(pws)["cost_unpriced"] == ["gpt-fake-cheap"]
    # a price in config `prices`: every cell is a number again
    pws.state["config"] |= {"harness": "fake-codex", "prices": {"gpt-fake": {"in": 100, "out": 1000, "cache_read": 10}}}
    pws.save()
    agent_plan(tmp_path, monkeypatch, {"D": {"out": CODEX["work"]}})
    label = sent(pws, unit("D"), models={"D": {"model": "gpt-fake-cheap", "agent": "judge"}})
    assert swarm.run(pws, label, poll=0.01) == 0
    row = next(g for g in runlog._cost(pws)["per_phase_agent_model"] if g["agent"] == "judge")
    assert row["cost_usd"] == round((9295 * 100 + 82176 * 10 + 584 * 1000) / 1e6, 4) and "unpriced" not in row


CODEX = {n: (ROOT / "tests" / "driver" / "logs" / f"codex-{n}.jsonl").read_text()     # real logs of Codex 0.170.0
         for n in ("ok", "work", "bad-model", "no-network")}


def test_a_codex_agents_tokens_are_its_turns_on_the_model_tak_asked_priced_by_the_config(pws, tmp_path, monkeypatch):
    """Codex's log names no model and no cost: the row's model is the one tak asked for (the card's name of the
    unit's tier), its tokens are the turn's, and its price is config `prices`; without one, its tokens alone."""
    configure(pws, harness="fake-codex")
    agent_plan(tmp_path, monkeypatch, {"A": {"out": CODEX["work"]}})
    label = sent(pws, unit("A"), models={"A": {"model": "gpt-fake-cheap"}})
    assert swarm.run(pws, label, poll=0.01) == 0
    a = dispatch.load(pws, label)["agents"]["A"]
    assert a["model"] == "gpt-fake-cheap" and a["unpriced"] and a["cost_usd"] is None
    assert a["tokens"] == {"in": 9295, "cw5m": 0, "cw1h": 0, "cr": 82176, "out": 584} and a["turns"] == 1
    assert a["harness"] == "fake-codex" and a["state"] == "done"
    configure(pws, prices={"gpt-fake": {"in": 1, "out": 10, "cache_read": 0.1}})
    agent_plan(tmp_path, monkeypatch, {"B": {"out": CODEX["work"]}})
    label = sent(pws, unit("B"), models={"B": {"model": "gpt-fake-cheap"}})
    assert swarm.run(pws, label, poll=0.01) == 0
    b = dispatch.load(pws, label)["agents"]["B"]
    assert b["cost_usd"] == round((9295 * 1 + 82176 * 0.1 + 584 * 10) / 1e6, 6) and "unpriced" not in b


def test_a_model_codex_refuses_stops_the_run_at_once_and_no_network_waits(pws, tmp_path, monkeypatch):
    """Sorted by Codex's provider card: a model the account lacks is refused, said in words with no status (the job
    stops, nothing waits); the network down is the API down (the job waits, asks Codex again, then starts the cut
    agent again, counting nothing for it)."""
    configure(pws, harness="fake-codex")
    agent_plan(tmp_path, monkeypatch, {"L": {"out": CODEX["bad-model"], "exit": 1}, "M": {"out": CODEX["ok"]}})
    label = sent(pws, unit("L"), unit("M", "L"))
    slept = []
    assert swarm.run(pws, label, poll=0.01, sleep=slept.append) == swarm.GAVE_UP
    assert slept == [] and [x["unit"] for x in agent_trace(tmp_path) if x["event"] == "start"] == ["L"]
    assert counts(pws, "L") == {"L": (0, 0)} and job.load(pws)["stop"]["api"]["kind"] == "refused"
    (tmp_path / "trace.jsonl").unlink()
    agent_plan(tmp_path, monkeypatch, {"N": [{"out": CODEX["no-network"], "exit": 1}, {"out": CODEX["ok"]}],
                                 "--probe": {"out": CODEX["ok"]}})
    label = sent(pws, unit("N"))
    slept = []
    assert swarm.run(pws, label, poll=0.01, sleep=slept.append) == 0
    assert len(slept) == 1 and [x["unit"] for x in agent_trace(tmp_path) if x["event"] == "start"] == ["N", "N"]
    assert counts(pws, "N") == {"N": (1, 0)}


MINI = {n: (ROOT / "tests" / "driver" / "logs" / f"mini-{n}.jsonl.traj.json").read_text()     # of mini-swe-agent 3.1.0
        for n in ("ok", "overloaded", "timed-out", "no-connection", "limit", "bad-key")}


@pytest.mark.parametrize("cut, reason", [("overloaded", "gateway_down"), ("timed-out", "gateway_down"),
                                         ("no-connection", "gateway_down"), ("limit", "session_limit")])
def test_an_agent_of_mini_swe_agent_the_api_cut_waits_and_counts_nothing(pws, tmp_path, monkeypatch, cut, reason):
    """The model overloaded, a question that timed out, a dropped connection, a used up quota: the agent died on
    litellm's words for it. The job waits, asks the model, then starts the unit again; no try and no interruption is
    counted for the API's fault, and the tokens are those of the try that worked, at the price of the model asked."""
    configure(pws, harness="fake-mini", prices={"openai/m": {"in": 1, "out": 10, "cache_read": 0.1}})
    label = sent(pws, unit("A"), models={"A": {"model": "openai/m"}})
    f = str(swarm.log_dir(pws, label) / "A.jsonl.traj.json")
    agent_plan(tmp_path, monkeypatch, {"A": [{"write": {f: MINI[cut]}, "exit": 1}, {"write": {f: MINI["ok"]}}]})
    slept = []
    assert swarm.run(pws, label, poll=0.01, sleep=slept.append) == 0
    assert len(slept) == 1 and counts(pws, "A") == {"A": (1, 0)}
    rec = dispatch.load(pws, label)
    assert [c["reason"] for c in rec["outside_cuts"]] == [reason]
    a = rec["agents"]["A"]
    assert (a["model"], a["tries"], a["version"], a["tokens"]["in"], a["tokens"]["out"]) == ("openai/m", 2, "3.1.0", 7472,
                                                                                            1239)
    assert a["cost_usd"] == pytest.approx((7472 + 12390) / 1e6) and a["tools"] == {"bash": 5}
    assert a["answered"] == {"gemini-3.8-flash": 5}                      # the model that answered, by its own name
    assert Path(f).with_name("A.1.jsonl.traj.json").read_text() == MINI[cut]


def test_a_key_the_api_refuses_stops_a_run_of_mini_swe_agent_at_once(pws, tmp_path, monkeypatch):
    configure(pws, harness="fake-mini")
    label = sent(pws, unit("A"))
    f = str(swarm.log_dir(pws, label) / "A.jsonl.traj.json")
    agent_plan(tmp_path, monkeypatch, {"A": {"write": {f: MINI["bad-key"]}, "exit": 1}})
    slept = []
    assert swarm.run(pws, label, poll=0.01, sleep=slept.append) == swarm.GAVE_UP
    assert slept == [] and counts(pws, "A") == {"A": (0, 0)} and job.load(pws)["stop"]["api"]["kind"] == "refused"


def test_how_the_calls_went_is_each_agents_logs_word_or_not_measured_never_zero(pws, tmp_path, monkeypatch):
    """The rows a driver's transcripts gave (models that answered, tool calls, context compactions, time waiting on
    the model) once read 0 on the process route, which has no driver: a run's report said "Tool calls 0 (0
    failed)". Each is now what the agents' own logs say, by the card's reader, and "not measured" for what no log
    says: a card with no reader, Codex's log for the model and the time."""
    from tak.cli.report import runlog

    def cells() -> dict:
        r = runlog.build(pws)
        return {x.split(" | ")[0][2:]: x.split(" | ", 1)[1][:-2] for x in runreport.markdown(r) if x.startswith("| ")}
    rows = ("Time waiting on the model", "Models that answered", "Context compactions", "Tool calls")
    got = cells()                                              # nothing ran yet, no driver log either
    assert {got[k] for k in rows} == {"not measured (no driver run log was read)"}
    label = sent(pws, unit("A"))                               # the card `fake`: no reader
    assert swarm.run(pws, label, poll=0.01) == 0
    got, k = cells(), runlog._calls(pws)
    assert {got[n] for n in rows} == {"not measured (the agent program's log does not say)"}
    assert (k["api_hours"], k["answered"], k["tools"], k["tool_errors"], k["compactions"]) == (None,) * 5
    assert k["not_measured"] == {"api_hours": 1, "answered": 1, "tools": 1, "compactions": 1}
    configure(pws, harness="fake-codex")                       # Codex: its tools, no model and no time
    agent_plan(tmp_path, monkeypatch, {"B": {"out": CODEX["work"]}})
    label = sent(pws, unit("B"), models={"B": {"model": "gpt-fake-cheap"}})
    assert swarm.run(pws, label, poll=0.01) == 0
    b = dispatch.load(pws, label)["agents"]["B"]
    assert (b["tools"], b["tool_errors"]) == ({"command_execution": 3}, 0) and "answered" not in b
    got = cells()
    assert got["Tool calls"] == "3 (0 failed); not measured for 1 of 2 agents"
    assert got["Models that answered"] == got["Time waiting on the model"] == got["Context compactions"] == \
        "not measured (the agent program's log does not say)"
    configure(pws, harness="fake-claude")                      # Claude Code: all of them, from its stream of events
    agent_plan(tmp_path, monkeypatch, {"C": {"out": AGENT_LOG}})
    label = sent(pws, unit("C"))
    assert swarm.run(pws, label, poll=0.01) == 0
    c = dispatch.load(pws, label)["agents"]["C"]
    assert (c["answered"], c["tools"], c["tool_errors"], c["compactions"]) == ({"claude-haiku-5-5": 5}, {"?": 4}, 0, 0)
    got, k = cells(), runlog._calls(pws)
    assert got["Tool calls"] == "7 (0 failed); not measured for 1 of 3 agents"
    assert got["Models that answered"] == "claude-haiku-5-5 (5 messages); not measured for 2 of 3 agents"
    assert got["Context compactions"] == "0 in 0 agent logs; not measured for 2 of 3 agents"
    assert got["Time waiting on the model"] == ("0.0 h (the agents' summed: they run side by side); not measured for "
                                                "2 of 3 agents")
    assert k["tools"] == {"command_execution": 3, "?": 4} and k["not_measured"]["tools"] == 1


def test_the_agents_of_a_modules_dispatches_count_in_the_run(pws):
    """A repo split in modules: each module keeps its own dispatch records; its agents cost the run all the same."""
    from tak.cli.report import runlog
    from tak.core.util import now, write_json
    from tak.run.ws import ModuleWorkspace
    m = ModuleWorkspace(pws, "m1")
    m.create()
    (m.tak / "dispatch").mkdir(parents=True)
    label = sent(m, unit("A"))
    rec = dispatch.load(m, label)
    rec |= {"status": "finished", "agents": {"A": {
        "model": "claude-haiku-5-5", "tokens": HAIKU, "cost_usd": 0.5, "started": now(), "harness": "fake-claude",
        "models": {"claude-haiku-5-5": {"tokens": HAIKU, "cost_usd": 0.5, "priced_by": "harness"}}}}}
    write_json(dispatch.path(m, "plan", label), rec)
    c = runlog._cost(pws)
    assert c["total_usd"] == 0.5 and c["tokens_per_model"]["claude-haiku-5-5"] == HAIKU


def _text(p) -> str:
    try:
        return Path(p).read_text()
    except OSError:
        return ""


def test_a_cut_unit_is_sent_again_by_the_phase(pws, tmp_path, monkeypatch):
    """The whole loop: the job's agent of ROOT ends with no words (exit 1): one interruption, and `tak next` sends it
    again in a new dispatch, whose job is a new one."""
    a = to_plan_root(pws)
    hand_in(pws, a["label"], lost=("ROOT",))
    assert counts(pws, "ROOT") == {"ROOT": (0, 1)}
    b = nxt(pws)
    assert b.get("swarm_job") and b["label"] != a["label"] and Path(b["script_path"]).exists()


# ---------------------------------------------------------------- a unit whose tests wait for another unit's file
def waits_for(ws, uid, *who, phase="plan"):
    """What the agent of `uid` writes: the receipt of a check that could not build the unit's tests because the
    build fails in the files of the units `who` (tak/testing/target/buildwait.py)."""
    p = ws.receipt_path(phase, uid)
    p.parent.mkdir(parents=True, exist_ok=True)
    rc = {"phase": phase, "unit": uid, "ok": False, "state": "failed", "errors": ["[build.elsewhere] did not run"],
          "checks": [{"check": "build.elsewhere", "case": "t"}], "waits_for": list(who)}
    return {"write": {str(p): json.dumps(rc)}}


def starts(tmp_path):
    return [x["unit"] for x in sorted(agent_trace(tmp_path), key=lambda x: x["at"]) if x["event"] == "start"]


# ---------------------------------------------------------------- a unit that goes on in the session it had
def _goes_on(ws, tmp_path):
    """The fake program with a card that can go on in a session and sum it up, and Codex's reader for its logs."""
    from conftest import FAKE_HARNESS
    cli = json.dumps(str(ROOT / "tests" / "helpers" / "agent_cli.py"))
    d = tmp_path / "card"
    d.mkdir()
    (d / "harness.toml").write_text(FAKE_HARNESS["fake"].replace("[harness.models]", (
        'reader = "codex"\n'
        f'resume = [{cli}, "again", "{{session}}", "{{prompt}}"]\n'
        f'compact = [{cli}, "sum-up", "{{session}}"]\n[harness.models]'), 1))
    configure(ws, harness=str(d))


def test_a_unit_sent_to_go_on_is_started_in_the_session_of_the_log_it_names_summed_up_first(pws, tmp_path, monkeypatch):
    """The sender names the log of the session to go on with (`resume`). The job reads the session's name from it,
    has the program sum the session up, then starts the agent in that session with its task. A log that names no
    session, or a unit with no `resume`, starts a new session."""
    _goes_on(pws, tmp_path)
    agent_plan(tmp_path, monkeypatch, {"*": {"out": json.dumps({"type": "turn.completed", "usage": {}})}})
    before = tmp_path / "before.jsonl"
    before.write_text('{"type":"thread.started","thread_id":"s-42"}\n')
    u = {**unit("A"), "resume": str(before)}
    label = sent(pws, u, unit("B"), {**unit("C"), "resume": str(tmp_path / "gone.jsonl")})
    assert swarm.run(pws, label, poll=0.01) == 0
    from tak.driver import task
    starts = {d["unit"]: d["argv"] for d in agent_trace(tmp_path) if d["event"] == "start"}
    assert starts["A.compact"] == ["sum-up", "s-42"]
    assert starts["A"] == ["again", "s-42", task.text(pws, "plan", u)]
    assert starts["B"][0] == task.text(pws, "plan", unit("B")) and "again" not in starts["B"]
    assert "again" not in starts["C"] and "C.compact" not in starts
    order = [d["unit"] for d in agent_trace(tmp_path) if d["unit"].startswith("A")]
    assert order == ["A.compact", "A.compact", "A", "A"]                 # summed up to its end, then started
    book = json.loads((swarm.log_dir(pws, label) / swarm.BOOK).read_text())
    assert book["units"]["A"]["resumed"] == {"session": "s-42", "compacted": True}
    assert "resumed" not in book["units"]["B"] and "resumed" not in book["units"]["C"]
    assert (swarm.log_dir(pws, label) / ("A.jsonl" + harness.SINCE)).read_text().strip() == str(before)
    assert not (swarm.log_dir(pws, label) / ("B.jsonl" + harness.SINCE)).exists()


def test_a_unit_started_again_has_no_file_of_the_try_before_beside_its_log(pws, tmp_path, monkeypatch):
    """The API cut a unit that went on in a kept session: it is started again in a session of its own. Every file
    named after its log goes away with that log: what the program wrote there itself (its card's `{log}`), and the
    note of the session before (harness.SINCE), by which the new agent's tokens would lose that session's."""
    _goes_on(pws, tmp_path)
    before = tmp_path / "before.jsonl"
    before.write_text('{"type":"thread.started","thread_id":"s-42"}\n' + CODEX["ok"])
    label = sent(pws, {**unit("A"), "resume": str(before)})
    d = swarm.log_dir(pws, label)
    agent_plan(tmp_path, monkeypatch, {
        "A": [{"out": CODEX["no-network"], "exit": 1, "write": {str(d / "A.jsonl.steps"): "first"}},
              {"out": CODEX["ok"]}], "A.compact": {"out": CODEX["ok"]}})
    assert swarm.run(pws, label, poll=0.01, sleep=lambda s: None) == 0
    assert (d / "A.1.jsonl.steps").read_text() == "first" and not (d / "A.jsonl.steps").exists()
    assert (d / ("A.1.jsonl" + harness.SINCE)).is_file() and not (d / ("A.jsonl" + harness.SINCE)).exists()
    end = json.loads((d / swarm.BOOK).read_text())["units"]["A"]["end"]
    assert end["usage"]["models"]["null"]["tokens"]["out"] > 0          # its own turn, whole


def test_a_unit_that_asks_for_it_goes_on_in_the_session_the_api_cut(pws, tmp_path, monkeypatch):
    """`go_on`: the try after a cut goes on in the session of the cut one, as it is (nothing summed up), and what the
    session had used before is not counted twice. A unit that does not ask starts a new session, as before."""
    _goes_on(pws, tmp_path)
    label = sent(pws, {**unit("A"), "go_on": True}, unit("B"))
    first = '{"type":"thread.started","thread_id":"s-7"}\n'
    agent_plan(tmp_path, monkeypatch, {"*": [{"out": first + CODEX["no-network"], "exit": 1}, {"out": CODEX["ok"]}]})
    assert swarm.run(pws, label, poll=0.01, sleep=lambda s: None) == 0
    argv = {}
    for d in agent_trace(tmp_path):
        if d["event"] == "start":
            argv.setdefault(d["unit"], []).append(d["argv"])
    assert argv["A"][1][:2] == ["again", "s-7"] and "A.compact" not in argv
    assert "again" not in argv["B"][1]
    d = swarm.log_dir(pws, label)
    assert (d / ("A.jsonl" + harness.SINCE)).read_text().strip() == str(d / "A.1.jsonl")
    assert counts(pws, "A", "B") == {"A": (1, 0), "B": (1, 0)}


def test_the_wait_for_the_api_starts_while_other_agents_work(pws, tmp_path, monkeypatch):
    """An agent still at work can be waiting for the one the API cut: the cut one starts again before it ends."""
    configure(pws, harness="fake-claude")
    label = sent(pws, unit("W"), unit("L"))
    said = pws.said_path("plan", "L")
    said.parent.mkdir(parents=True, exist_ok=True)
    rel = os.path.relpath(said, harness.cwd(pws))
    agent_plan(tmp_path, monkeypatch, {
        "W": {"run": f"for i in $(seq 200); do test -e {said} && exit 0; sleep 0.1; done; exit 1", "out": DONE},
        "L": [{"out": limit(int(time.time()) + 3600), "exit": 1},
              {"write": {rel: json.dumps({"summary": "x"})}, "out": DONE}]})
    assert swarm.run(pws, label, poll=0.01, sleep=lambda s: None) == 0
    (end,) = [x for x in agent_trace(tmp_path) if x["unit"] == "W" and x["event"] == "end"]
    assert end["run_exit"] == 0
