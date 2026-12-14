"""Agents at work beside the phases (tak/driver/side.py): a dispatch sent with `side` has its job started as a
process of its own, and `tak next` goes on with the phases while it is open. The agents' program is
tests/helpers/agent_cli.py (the fake card): $AGENT_PLAN says what each unit's agent does, $AGENT_TRACE notes its starts
and ends."""

import json
import os

import pytest
from conftest import ROOT, configure, side_back
from helpers.actions import is_swarm_job
from helpers.fake_program import agent_plan, agent_trace, until
from helpers.survive import to_plan_root

from tak.cli import main, runloop
from tak.core.util import read_json, write_json
from tak.driver import dispatch, job, procs, side, swarm
from tak.phases.common.send import _dispatch
from tak.phases.machine import next_action
from tak.run import env, trust

needs_proc = pytest.mark.skipif(not procs.PROC.is_dir(), reason="the marks are read from /proc")


@pytest.fixture
def pws(ws, tmp_path, monkeypatch):
    """A run whose agent program is the fake one. A lane's job is `python -m tak swarm run`, a process of its own:
    what a test leaves of it is stopped at the end."""
    configure(ws, harness="fake")
    monkeypatch.setenv("AGENT_TRACE", str(tmp_path / "trace.jsonl"))
    monkeypatch.setenv("PYTHONPATH", str(ROOT))
    yield ws
    ws._state = None
    side.stop(ws, grace=5)
    for w, rec in side.lanes(ws):
        procs.sweep(marker=str(swarm.log_dir(w, rec["label"])) + os.sep, grace=1)


def started(tmp_path, uid: str) -> bool:
    return any(x["unit"] == uid and x["event"] == "start" for x in agent_trace(tmp_path))


def unit(uid):
    return {"id": uid, "kind": "plan", "agent": "planner", "deps": []}


def beside(ws, *uids, phase="plan") -> str:
    """Units sent to work beside the phases, as a phase sends them; the label of their dispatch."""
    assert _dispatch(ws, phase, [unit(u) for u in uids], "work that does not wait for the phases", side=True) is None
    (lane,) = [rec for _, rec in side.lanes(ws) if rec["units"] == list(uids)]
    return lane["label"]


# ---------------------------------------------------------------- the lane and the phases
def test_a_side_dispatch_takes_no_job_and_tak_next_goes_on_with_the_phases(pws, tmp_path, monkeypatch):
    agent_plan(tmp_path, monkeypatch, {"S": {"sleep": 120}})
    label = beside(pws, "S")
    rec = dispatch.load(pws, label)
    assert rec["side"] is True and rec["route"] == swarm.PROCESS and rec["status"] == "running"
    assert job.load(pws) == {}                                    # the workspace's one job is not this one
    assert until(lambda: started(tmp_path, "S"))
    (lane,) = side.status(pws)
    assert lane["label"] == label and lane["at_work"] and lane["units"] == ["S"]
    # the phases: their own first step, the planner of ROOT, a job of its own (the process route), not the lane's
    a = to_plan_root(pws)
    assert a["swarm_job"] and a["label"] != label
    assert dispatch.load(pws, label)["status"] == "running"
    b = next_action(pws)                                          # asked again: the same step, never the lane's job
    assert is_swarm_job(b) and label not in b["cmd"]


def test_the_lane_closes_its_dispatch_when_its_agents_are_back(pws, tmp_path, monkeypatch):
    agent_plan(tmp_path, monkeypatch, {"S": {"sleep": 0.2}})
    label = beside(pws, "S")
    (rec,) = side_back(pws)
    assert rec["label"] == label and rec["status"] == "finished" and rec["results"]["S"]["by"] == "said"
    assert pws.attempts("plan", "S") == 1 and side.lanes(pws) == [] and side.status(pws) == []


def test_a_book_that_sets_pythonpath_does_not_keep_the_lanes_job_from_starting(pws, tmp_path, monkeypatch):
    """The lane's job is a tak of its own too. In the run whose book set PYTHONPATH to an installer's folder, its
    log held one line, "No module named tak", at each start."""
    lib = tmp_path / "lib"
    lib.mkdir()
    env.add(pws, "env.wanted.test", [{"tool": "a-package", "vars": {"PYTHONPATH": str(lib)}}])
    assert os.environ["PYTHONPATH"] == str(lib)             # the fixture's value is put back after the test
    agent_plan(tmp_path, monkeypatch, {"S": {"sleep": 0.2}})
    label = beside(pws, "S")
    (rec,) = side_back(pws)
    assert rec["label"] == label and rec["status"] == "finished", rec
    assert "No module named" not in (side._dir(pws, label) / side.LOG).read_text()


def test_side_wait_is_over_when_no_lane_is_open(pws, tmp_path, monkeypatch, capsys):
    agent_plan(tmp_path, monkeypatch, {"S": {"sleep": 0.5}})
    label = beside(pws, "S")
    dispatch.say(pws, "plan", "S", {"summary": "ok"})
    assert main(["side", "wait", "--ws", str(pws.root)]) == 0
    assert dispatch.load(pws, label)["status"] == "finished" and label in capsys.readouterr().out
    assert main(["side", "wait", "--ws", str(pws.root)]) == 0     # none open: over at once


# ---------------------------------------------------------------- what stops it, and what must not
@needs_proc
def test_the_sweep_after_a_job_leaves_the_lane_and_a_runner_that_stops_does_not(pws, tmp_path, monkeypatch):
    agent_plan(tmp_path, monkeypatch, {"S": {"sleep": 120}})
    label = beside(pws, "S")
    assert until(lambda: started(tmp_path, "S"))
    d = str(swarm.log_dir(pws, label)) + os.sep
    assert side.marks(pws) == [d]
    mine = procs.marked(d)
    assert len(mine) >= 2                                         # the lane's job and its agent
    # the runner after a job (tak/cli/runloop.py run_job)
    assert procs.sweep(marker=runloop.mark(pws.root), keep=side.marks(pws))["killed"] == []
    assert sorted(procs.marked(d)) == sorted(mine) and side.status(pws)[0]["at_work"]
    # the run stops: nothing of the lane is left, and its dispatch stays open
    assert side.stop(pws)[0]["label"] == label
    assert until(lambda: not procs.marked(d), 15) and not side.status(pws)[0]["at_work"]
    assert dispatch.load(pws, label)["status"] == "running" and pws.interrupts("plan", "S") == 0


@needs_proc
def test_a_lane_stopped_with_the_run_goes_on_from_its_book_at_the_next_look(pws, tmp_path, monkeypatch):
    """S was at work when the run stopped, T had not started (one agent at a time). The next `tak next` starts the
    lane's job again: S is not started twice (one interruption, as a job killed and run again counts it), T is."""
    configure(pws, swarm_agents=1)
    agent_plan(tmp_path, monkeypatch, {"S": {"sleep": 120}, "T": {"sleep": 0.1}})
    label = beside(pws, "S", "T")
    assert until(lambda: started(tmp_path, "S"))
    side.stop(pws)
    assert dispatch.load(pws, label)["status"] == "running"
    dispatch.say(pws, "plan", "T", {"summary": "ok"})
    pws._state = None
    next_action(pws)                                              # any look at the run: the lane's job runs again
    assert until(lambda: dispatch.load(pws, label)["status"] != "running")
    rec = dispatch.load(pws, label)
    assert rec["interrupted_units"] == ["S"] and (pws.attempts("plan", "T"), pws.interrupts("plan", "S")) == (1, 1)
    assert [x["unit"] for x in agent_trace(tmp_path) if x["event"] == "start"] == ["S", "T"]
    assert read_json(swarm.log_dir(pws, label) / side.BOOK)["starts"] == 2


def test_a_lane_whose_job_keeps_dying_is_closed_as_cut(pws, tmp_path, monkeypatch):
    agent_plan(tmp_path, monkeypatch, {"S": {"sleep": 120}})
    label = beside(pws, "S")
    assert until(lambda: started(tmp_path, "S"))
    side.stop(pws)
    book = swarm.log_dir(pws, label) / side.BOOK
    write_json(book, {**read_json(book), "starts": side.STARTS})
    assert side.ensure(pws) == []
    rec = dispatch.load(pws, label)
    assert rec["status"] == "interrupted" and rec["reason"] == "side_lost" and pws.interrupts("plan", "S") == 1
    line = next(x for x in trust.lines(pws) if x["unit"] == f"{label}:side")
    assert line["kind"] == "side.lost"


def test_a_lane_the_api_refuses_is_closed_and_holds_no_run(pws, tmp_path, monkeypatch):
    """The model's API refuses the key: a job of the phases stops the run until it is fixed (tak/driver/job.py
    `stop`). The lane has no job record, and the phases must be free to go on: its dispatch is closed as cut."""
    configure(pws, harness="fake-claude")
    refused = json.dumps({"type": "result", "subtype": "success", "is_error": True, "api_error_status": 401,
                          "result": "API Error: 401 invalid x-api-key"})
    agent_plan(tmp_path, monkeypatch, {"S": {"out": refused, "exit": 1}})
    label = beside(pws, "S")
    assert until(lambda: dispatch.load(pws, label)["status"] != "running")
    rec = dispatch.load(pws, label)
    assert rec["status"] == "interrupted" and rec["reason"] == "side_gave_up" and pws.interrupts("plan", "S") == 1
    assert job.load(pws) == {} and next(x for x in trust.lines(pws) if x["unit"] == f"{label}:side")["kind"] == \
        "side.gave_up"
    pws._state = None
    assert next_action(pws)["action"] != "stop"


@pytest.mark.parametrize("kind", ["side.gave_up", "side.lost"])
def test_a_lane_closed_as_cut_has_its_warning_before_it_is_closed(pws, tmp_path, monkeypatch, kind):
    """Who waits for the lane to close then reads its warning (a test did, and failed on a busy machine); and a job
    stopped between the two steps must not leave a closed lane with no warning."""
    agent_plan(tmp_path, monkeypatch, {"S": {"sleep": 120}})
    label = beside(pws, "S")
    assert until(lambda: started(tmp_path, "S"))
    side.stop(pws)
    seen = []
    real = dispatch.close
    monkeypatch.setattr(dispatch, "close", lambda w, rec, **kw: seen.append(
        [x["kind"] for x in trust.lines(w) if x["unit"] == f"{label}:side"]) or real(w, rec, **kw))
    if kind == "side.gave_up":
        side.gave_up(pws, label, "the key is refused")
    else:
        book = swarm.log_dir(pws, label) / side.BOOK
        write_json(book, {**read_json(book), "starts": side.STARTS})
        assert side.ensure(pws) == []
    assert seen == [[kind]] and dispatch.load(pws, label)["status"] == "interrupted"


# ---------------------------------------------------------------- the status and the run log
def test_the_status_and_the_run_log_tell_the_lane_apart(pws, tmp_path, monkeypatch, capsys):
    from tak.cli.report import runlog
    agent_plan(tmp_path, monkeypatch, {"S": {"sleep": 120}})
    label = beside(pws, "S")
    assert until(lambda: started(tmp_path, "S"))
    assert main(["status", "--text", "--ws", str(pws.root)]) in (0, None)
    out = capsys.readouterr().out
    assert "beside the phases: plan S since" in out and "at work" in out
    side.stop(pws)
    rec = dispatch.load(pws, label)
    rec.update(status="finished", started="2026-01-01T00:00:00", finished="2026-01-01T03:00:00")
    dispatch.save(pws, rec)
    pws.state.update(created="2025-12-31T00:00:00", history=[{"phase": "plan", "at": "2025-12-31T00:00:00"}])
    pws.save()
    w = runlog._wall(pws, "2026-01-01T04:00:00")
    assert w["side_hours"] == {"plan": 3.0}


# ---------------------------------------------------------------- two dispatches open: who is blamed, what is moved
def test_files_left_outside_are_moved_when_the_last_open_dispatch_closes(ws):
    """A file changed since a dispatch began may be one the agents beside it are still writing: the dispatch that
    closes while another is open moves nothing, and the last one to close moves what changed since the first began."""
    from pathlib import Path

    from conftest import hand_in
    lane = dispatch.start(ws, "plan", "S1", ["s"], Path("units.json"), route=swarm.PROCESS, side=True)
    dispatch.start(ws, "implement", "L1", ["a"], Path("swarm.js"))
    (ws.root / "probe.c").write_text("")
    out = hand_in(ws, "L1")
    assert "strays" not in out and out["strays_later"] is True and (ws.root / "probe.c").exists()
    dispatch.say(ws, "plan", "s", {"summary": "ok"})
    out = dispatch.close(ws, dispatch.load(ws, lane["label"]))
    assert out["strays"] == ["probe.c"] and (ws.root / ".scratch" / "strays" / "S1" / "probe.c").exists()
    assert "strays_later" not in dispatch.load(ws, "L1")
