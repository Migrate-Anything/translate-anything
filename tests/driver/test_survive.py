"""Workflows survive: kills, stuck runs, session limits and crashes never burn a try."""

import json
import subprocess
import time
from pathlib import Path

import pytest
from conftest import configure, hand_in, report_open
from helpers.actions import units_of
from helpers.fake_program import until
from helpers.survive import nxt, plan_root, to_plan_root

from tak.cli.report.reportmd import write_report
from tak.cli.report.status import status
from tak.core import proc
from tak.core.util import read_json, write_json
from tak.driver import dispatch, watch
from tak.driver.programs import ends
from tak.phases.common.compose import DIED, INTERRUPTED, _died
from tak.phases.table import brief
from tak.run import dispatched


def test_dispatch_is_not_a_try(ws):
    to_plan_root(ws)
    assert ws.attempts("plan", "ROOT") == 0 and ws.interrupts("plan", "ROOT") == 0


def test_crashed_driver_recovers_without_a_try(ws, monkeypatch):
    a = to_plan_root(ws)
    plan_root(ws)                                       # the agent finished, but the driver died before `done`
    monkeypatch.setenv("TAK_DRIVER_RUN", "run2")
    b = nxt(ws)
    rec = dispatch.load(ws, a["label"])
    assert rec["status"] == "interrupted" and rec["reason"] == "driver_gone" and rec["interrupted_units"] == ["ROOT"]
    assert ws.attempts("plan", "ROOT") == 0 and ws.interrupts("plan", "ROOT") == 1
    assert ws.is_done("plan", "ROOT")                   # settled: the work was there
    assert b["action"] == "workflow" and "level 1" in b["why"]     # not resent; the phase moves on


def test_partial_work_is_resent_with_a_note(ws, monkeypatch):
    a = to_plan_root(ws)
    ws.write_receipt("plan", "ROOT", False, {"errors": ["half done"]})    # written mid-work, then killed
    dispatch.interrupt(ws, "stuck")                     # the runner closes the workflow the killed driver left
    assert ws.receipt("plan", "ROOT") is None           # the stale failed receipt is gone
    b = nxt(ws)
    assert b["action"] == "workflow" and b["label"] != a["label"]
    assert ws.attempts("plan", "ROOT") == 0 and ws.interrupts("plan", "ROOT") == 1
    assert ws.receipt("plan", "ROOT") is None           # settled as failed, then cleared again for the resend
    assert INTERRUPTED in brief(ws, "plan", "ROOT")
    report_open(ws)                                     # this time the agent really returned
    assert ws.attempts("plan", "ROOT") == 1
    assert INTERRUPTED not in brief(ws, "plan", "ROOT")
    st = status(ws)
    assert [(i["phase"], i["reason"], i["units"]) for i in st["interruptions"]] == [("plan", "stuck", ["ROOT"])]
    assert "## Interruptions" in write_report(ws) and "| plan |" in (ws.root / "REPORT.md").read_text()


def test_a_workflow_whose_agent_left_no_trace_is_closed_as_cut_short(ws):
    """The driver passes no result: its next `tak next` closes the workflow from what is on the disk. Nothing there
    (no words handed in, no log, no ok receipt): the unit was cut short."""
    a = to_plan_root(ws)
    nxt(ws)
    rec = dispatch.load(ws, a["label"])
    assert rec["status"] == "finished" and rec["interrupted_units"] == ["ROOT"] and "reason" not in rec
    assert rec["results"] == {"ROOT": {"interrupted": True}}
    assert ws.attempts("plan", "ROOT") == 0 and ws.interrupts("plan", "ROOT") == 1


def test_a_closed_dispatch_never_counts_twice(ws):
    a = to_plan_root(ws)
    rec = dispatch.close(ws, dispatch.load(ws, a["label"]))
    assert rec["interrupted_units"] == ["ROOT"]
    assert ws.attempts("plan", "ROOT") == 0 and ws.interrupts("plan", "ROOT") == 1
    hand_in(ws, a["label"])                              # closed already: nothing is counted again
    assert ws.attempts("plan", "ROOT") == 0 and ws.interrupts("plan", "ROOT") == 1
    rec = read_json(dispatch.path(ws, "plan", a["label"]))
    rec["errors"] = {"ROOT": "You've hit your session limit · resets 12:40am"}
    write_json(dispatch.path(ws, "plan", a["label"]), rec)
    assert dispatch.interruptions(ws)[0]["reason"] == "session_limit"


def test_returned_failure_is_a_try(ws):
    a = to_plan_root(ws)
    hand_in(ws, a["label"], words={"ROOT": {"summary": "s", "blockers": ["b"]}})
    rec = dispatch.load(ws, a["label"])
    assert rec["results"]["ROOT"] == {"ok": False, "by": "said", "summary": "s", "blockers": ["b"]}
    assert ws.attempts("plan", "ROOT") == 1 and ws.interrupts("plan", "ROOT") == 0


def test_interrupt_cap_stops_a_unit_that_always_hangs(ws):
    to_plan_root(ws)
    for _ in range(ws.config["max_interrupts"]):
        assert not ws.is_failed("plan", "ROOT")
        dispatch.interrupt(ws, "stuck")
        a = nxt(ws)
    assert ws.is_failed("plan", "ROOT") and ws.attempts("plan", "ROOT") == 0
    assert a["action"] != "workflow" or units(a) != ["ROOT"]


CAP = ("API Error: Claude's response exceeded the 32000 output token maximum. To configure this behavior, "
       "set the CLAUDE_CODE_MAX_OUTPUT_TOKENS environment variable.")


def died_in_log(ws, tmp_path, monkeypatch, capsys, a, **agent):
    """The workflow returned and ROOT's agent handed in nothing; the driver's log says how it ended. The dispatch is
    closed as the driver's next `tak next` closes it."""
    log = tmp_path / "driver.log"
    log.write_text(progress_line([{"label": "plan:ROOT", "agentId": "a1", **agent}]) + "\n")
    monkeypatch.setenv("TAK_DRIVER_LOG", str(log))
    rec = dispatch.close(ws, dispatch.load(ws, a["label"]), agents=dispatch.driver_agents())
    return {"interrupted": rec.get("interrupted_units", []), **({"died": rec["died"]} if rec.get("died") else {})}


def test_an_agent_that_dies_of_its_own_doing_is_a_try_and_its_next_brief_says_why(ws, tmp_path, monkeypatch, capsys):
    """Count output-cap failures and empty agent returns as tries, with explanations in briefs and warnings."""
    from tak.run import trust
    a = to_plan_root(ws)
    out = died_in_log(ws, tmp_path, monkeypatch, capsys, a, state="error", error=CAP)
    assert out["interrupted"] == [] and out["died"] == {"ROOT": CAP}
    assert ws.attempts("plan", "ROOT") == 1 and ws.interrupts("plan", "ROOT") == 0
    assert dispatch.deaths(ws)[0]["unit"] == "ROOT" and dispatch.interruptions(ws) == []
    b = nxt(ws)
    assert b["action"] == "workflow" and units(b) == ["ROOT"]          # sent again, with the reason
    text = brief(ws, "plan", "ROOT")
    assert text.startswith("> " + DIED.split("{why}")[0]) and "output token maximum" in text
    assert INTERRUPTED not in text
    out = died_in_log(ws, tmp_path, monkeypatch, capsys, b, state="done")      # ended by itself, said nothing
    assert out == {"interrupted": []} and ws.attempts("plan", "ROOT") == 2
    assert dispatch.load(ws, b["label"])["results"]["ROOT"] == {"ok": False, "by": "log"}
    assert [x["unit"] for x in trust.lines(ws) if x.get("kind") == "dispatch.reports_missing"] == [b["label"]]
    assert ws.is_failed("plan", "ROOT") and ws.interrupts("plan", "ROOT") == 0     # max_attempts (2 here)
    assert dispatch.death({"state": "error", "error": "agent({schema}): StructuredOutput retry cap (5) exceeded"})
    write_report(ws)
    assert "## Agents that ended without a result" in (ws.root / "REPORT.md").read_text()


def test_an_agent_that_did_not_return_counts_an_interruption_whatever_its_error(ws, tmp_path, monkeypatch, capsys):
    """Quota, a server error, a refused key, an agent killed while it ran: not the agent's doing, so no try; and one
    agent's own error is never sorted further: a unit whose agent did not return counts one
    interruption, whatever it said. Its error still labels the interruption in the report."""
    a = to_plan_root(ws)
    out = died_in_log(ws, tmp_path, monkeypatch, capsys, a, state="error",
                      error="API Error: 403 This API key reached its weekly usage quota (100%).")
    assert out["interrupted"] == ["ROOT"] and "died" not in out
    assert ws.attempts("plan", "ROOT") == 0 and ws.interrupts("plan", "ROOT") == 1
    assert INTERRUPTED in brief(ws, "plan", "ROOT")
    assert dispatch.interruptions(ws)[-1]["reason"] == "session_limit"
    for n, (agent, label) in enumerate((({"state": "error", "error": GATEWAY_530}, "gateway_down"),
                                        ({"state": "error", "error": "API Error: 401 Invalid authentication credentials"},
                                         "refused"),
                                        ({"state": "running"}, "agents_died")), start=2):
        out = died_in_log(ws, tmp_path, monkeypatch, capsys, nxt(ws), **agent)
        assert out["interrupted"] == ["ROOT"] and ws.interrupts("plan", "ROOT") == n
        assert dispatch.interruptions(ws)[-1]["reason"] == label
    write_report(ws)
    assert "Error 1033: Cloudflare Tunnel error" in (ws.root / "REPORT.md").read_text()     # the first agent error


GATEWAY_530 = ("API Error: 530 litellm.APIError: APIError: OpenAIException - Error code: 530 - {'title': 'Error 1033: "
               "Cloudflare Tunnel error', 'status': 530, 'error_name': 'tunnel_error'}")


def test_a_driver_run_cut_by_an_outside_cause_counts_no_interruption(ws):
    """The runner marks the workflow of a driver run that ended on a cause outside the run (a usage limit, the model's
    API down or refusing, an API error no card places: ends.OUTSIDE): the units are cut short (their half-written
    receipts go) but count no interruption, so a long outage cannot use up a unit's max_interrupts; any other end
    (stuck, crash) still counts."""
    for reason, n in (("gateway_down", 0), ("session_limit", 0), ("gateway_config", 0), ("api_error", 0),
                      ("crash", 1), ("stuck", 2)):
        to_plan_root(ws) if reason == "gateway_down" else nxt(ws)
        assert dispatch.interrupt(ws, reason)[0]["interrupted_units"] == ["ROOT"]
        assert ws.interrupts("plan", "ROOT") == n and ws.attempts("plan", "ROOT") == 0
    assert ends.kind("API Error: Connection error.") == "gateway_down"
    assert ends.kind("API Error: Request rejected (429) · This API key reached its weekly usage quota") \
        == "session_limit"
    assert ends.kind(CAP) == "own_fault" and ends.kind("Bash failed: exit 1") is None


def test_with_no_driver_log_the_errors_the_watchdog_saw_tell(ws, monkeypatch):
    """With no log to read, the errors the watchdog wrote in the dispatch tell how an agent ended."""
    monkeypatch.delenv("TAK_DRIVER_LOG", raising=False)
    a = to_plan_root(ws)
    rec = dispatch.load(ws, a["label"])
    rec["errors"] = {"ROOT": CAP}
    write_json(dispatch.path(ws, "plan", a["label"]), rec)
    dispatch.close(ws, dispatch.load(ws, a["label"]))
    assert ws.attempts("plan", "ROOT") == 1 and ws.interrupts("plan", "ROOT") == 0
    b = nxt(ws)
    dispatch.close(ws, dispatch.load(ws, b["label"]))                     # nothing known: cut short, as before
    assert ws.attempts("plan", "ROOT") == 1 and ws.interrupts("plan", "ROOT") == 1


def test_the_reason_stays_with_the_unit_until_a_run_returns(ws):
    """A unit whose implementer died of its own doing: its next brief in that phase says why. A later run that
    returned clears it. (The finishing step it once went on to is gone: .)"""
    s = ws.tak / "wf" / "x.js"
    dispatch.start(ws, "implement", "implement_1", ["Evaluator"], s)
    rec = dispatch.load(ws, "implement_1")
    rec["errors"] = {"Evaluator": CAP}
    write_json(dispatch.path(ws, "implement", "implement_1"), rec)
    dispatch.close(ws, dispatch.load(ws, "implement_1"))
    assert _died(ws, "implement", "Evaluator") == CAP
    assert _died(ws, "implement", "Lexer") is None
    assert _died(ws, "review", "Evaluator") is None
    dispatch.start(ws, "implement", "implement_2", ["Evaluator"], s)
    rec = dispatch.load(ws, "implement_2")
    rec["started"] = "2999-01-01T00:00:00"                   # later than implement_1 (same second in a test)
    write_json(dispatch.path(ws, "implement", "implement_2"), rec)
    hand_in(ws, "implement_2", words={"Evaluator": {"summary": "x"}})
    assert _died(ws, "implement", "Evaluator") is None


def units(a):
    return [u["id"] for u in units_of(a)]


def test_live_other_driver_stops(ws):
    a = to_plan_root(ws)
    p = subprocess.Popen(["sleep", "30"])
    try:
        rec = dispatch.load(ws, a["label"])
        rec.update(driver="other", driver_pid=p.pid)
        write_json(dispatch.path(ws, "plan", a["label"]), rec)
        b = nxt(ws)
        assert b["action"] == "stop" and "another driver" in b["why"]
        assert dispatch.load(ws, a["label"])["status"] == "running"
    finally:
        p.kill()
        p.wait()


@pytest.mark.skipif(not proc.PROC.is_dir(), reason="a zombie is told from /proc")
def test_a_driver_that_died_and_was_not_reaped_does_not_stop_the_next_one(ws):
    """The driver that sent a workflow has exited, and its parent has not read its exit yet (a zombie): it runs
    nothing, so the dispatch is closed as the work of a driver that is gone."""
    a = to_plan_root(ws)
    p = subprocess.Popen(["true"])
    try:
        stat = proc.PROC / str(p.pid) / "stat"
        while stat.read_text().rsplit(")", 1)[1].split()[0] != "Z":
            time.sleep(0.05)
        rec = dispatch.load(ws, a["label"])
        rec.update(driver="other", driver_pid=p.pid)
        write_json(dispatch.path(ws, "plan", a["label"]), rec)
        b = nxt(ws)
        assert b["action"] != "stop", b
        rec = dispatch.load(ws, a["label"])
        assert (rec["status"], rec["reason"]) == ("interrupted", "driver_gone")
    finally:
        p.wait()


# ---------------------------------------------------------------- watchdog
def progress_line(agents):
    return json.dumps({"type": "system", "subtype": "task_progress",
                       "workflow_progress": [{"type": "workflow_phase", "index": 1, "title": "Swarm"}] +
                                            [{"type": "workflow_agent", **a} for a in agents]})


def test_watch_check(ws, tmp_path):
    log = tmp_path / "driver.log"
    log.write_text("not json\n")
    assert watch.check(ws, log) is None                 # nothing running: never stuck
    to_plan_root(ws)
    t = time.time()
    stall = ws.config["stall_minutes"] * 60
    old = (t - 2 * stall) * 1000
    log.write_text(progress_line([{"label": "plan:ROOT", "state": "running", "startedAt": old, "lastProgressAt": old},
                                  {"label": "implement:other", "state": "running", "lastProgressAt": t * 1000}]) + "\n")
    st = watch.check(ws, log, now=t + 3 * stall)        # far in the future: files and agents all old
    d = st["dispatches"][0]
    assert d["idle"] > stall and d["stalled"] == ["ROOT"]
    assert dispatched.open_dispatches(ws)[0]["stalled"] == ["ROOT"]
    log.write_text(progress_line([{"label": "plan:ROOT", "state": "running", "lastProgressAt": (t + 3 * stall) * 1000}]) + "\n")
    d = watch.check(ws, log, now=t + 3 * stall)["dispatches"][0]
    assert d["idle"] < 5 and d["stalled"] == []          # a fresh agent step is a move


def test_watch_kills_a_stuck_driver(ws, tmp_path):
    a = to_plan_root(ws)
    st = read_json(ws.state_path)
    st["config"]["stall_minutes"] = 0.02                # 1.2 s
    write_json(ws.state_path, st)
    ws._state = None
    p = subprocess.Popen(["sleep", "60"], start_new_session=True)
    try:
        time.sleep(1.5)
        out = watch.watch(ws, p.pid, tmp_path / "none.log", poll=0.2, grace=2)
        assert out["why"] == "stuck" and out["dispatches"] == [a["label"]]
        assert p.wait(timeout=5) is not None
        rec = dispatch.load(ws, a["label"])
        assert rec["status"] == "interrupted" and rec["reason"] == "stuck"
    finally:
        if p.poll() is None:
            p.kill()


def test_a_failed_look_does_not_stop_the_watch(ws, tmp_path, monkeypatch, capsys):
    """A look that fails (a file read while it changed) once: the watchdog says it and goes on watching, so a stuck
    driver is still killed; only MAX_LOOK_ERRORS failures in a row give up, with the error for the run's log."""
    from tak.core.util import TakError
    a = to_plan_root(ws)
    st = read_json(ws.state_path)
    st["config"]["stall_minutes"] = 0.02                # 1.2 s
    write_json(ws.state_path, st)
    ws._state = None
    real, calls = watch.check, []

    def flaky(w, log, now=None, driver=None):
        calls.append(1)
        if len(calls) == 1:
            raise TakError("missing file: .tak/x.json")
        return real(w, log, now, driver)
    monkeypatch.setattr(watch, "check", flaky)
    p = subprocess.Popen(["sleep", "60"], start_new_session=True)
    try:
        time.sleep(1.5)
        out = watch.watch(ws, p.pid, tmp_path / "none.log", poll=0.2, grace=2)
        assert out["why"] == "stuck" and out["dispatches"] == [a["label"]] and len(calls) >= 2
        assert "a look failed (1 in a row)" in capsys.readouterr().err
    finally:
        if p.poll() is None:
            p.kill()

    monkeypatch.setattr(watch, "check",
                        lambda w, log, now=None, driver=None: (_ for _ in ()).throw(ValueError("half a file")))
    p = subprocess.Popen(["sleep", "60"])
    try:
        out = watch.watch(ws, p.pid, tmp_path / "none.log", poll=0.01)
        assert out == {"why": "watch_failed", "error": "ValueError: half a file"}
        assert p.poll() is None                         # giving up never kills the driver
    finally:
        p.kill()


def test_watch_returns_when_driver_exits(ws, tmp_path):
    p = subprocess.Popen(["true"])
    p.wait()
    assert watch.watch(ws, p.pid, tmp_path / "none.log", poll=0.1) == {"why": "exited"}


def test_watch_sees_the_driver_exit_within_a_second_while_it_looks_every_poll(ws, tmp_path):
    """the watchdog slept `poll` (60 s) between asking whether the driver lived, so a driver run that
    only handed over a job took 66 s instead of about 20."""
    p = subprocess.Popen(["sleep", "1.5"])
    t0 = time.monotonic()
    try:
        assert watch.watch(ws, p.pid, tmp_path / "none.log", poll=60) == {"why": "exited"}
        assert time.monotonic() - t0 < 5
    finally:
        p.kill()
        p.wait()


def test_watch_looks_only_at_the_workflows_of_its_driver(ws, tmp_path, monkeypatch):
    """Watch only workflows dispatched by the current driver; let tak next close stale dispatches."""
    a = to_plan_root(ws)                                 # sent by driver "test" (tests/conftest.py _driver)
    rec = dispatch.load(ws, a["label"])
    rec["started"] = "2020-01-01T00:00:00"
    dispatch.save(ws, rec)
    st = read_json(ws.state_path)
    st["config"]["stall_minutes"] = 0.02
    write_json(ws.state_path, st)
    ws._state = None
    monkeypatch.setattr(watch, "_newest", lambda *a, **k: 0.0)       # no file moved since
    assert watch.check(ws, tmp_path / "none.log")["dispatches"][0]["idle"] > 1000     # all: it looks stuck
    assert watch.check(ws, tmp_path / "none.log", driver="new") is None
    p = subprocess.Popen(["sleep", "2"], start_new_session=True)
    try:
        assert watch.watch(ws, p.pid, tmp_path / "none.log", poll=0.2, driver="new") == {"why": "exited"}
    finally:
        p.kill()
        p.wait()
    assert dispatch.load(ws, a["label"])["status"] == "running"
    monkeypatch.setenv("TAK_DRIVER_RUN", "new")
    from tak.phases.machine import next_action
    next_action(ws)
    rec = dispatch.load(ws, a["label"])
    assert rec["status"] == "interrupted" and rec["reason"] == "driver_gone"


def test_watch_reads_a_dispatch_start_as_utc(ws, tmp_path, monkeypatch):
    """Interpret UTC record timestamps consistently regardless of the watchdog process timezone."""
    monkeypatch.setenv("TZ", "Asia/Ho_Chi_Minh")
    time.tzset()
    try:
        to_plan_root(ws)
        monkeypatch.setattr(watch, "_newest", lambda *a, **k: 0.0)
        assert watch.check(ws, tmp_path / "none.log")["dispatches"][0]["idle"] < 60
    finally:
        monkeypatch.undo()
        time.tzset()


@pytest.mark.parametrize("book", [False, True], ids=["no book", "a book that sets PYTHONPATH"])
def test_the_watchdog_starts_again_when_the_kits_code_changes(ws, tmp_path, book):
    """A watchdog lives as long as a driver run and keeps the code of its start, while each look reads today's
    profiles: a commit that added a profile key and the code to read it made every look of the watchdogs started
    before it fail. Now `tak watch` starts itself again (same pid, same stdout) when the kit's code changes.
    With a book of installed tools that sets PYTHONPATH whole (the watchdog has it on its environment once it has
    opened the workspace), the new start still finds the code it runs."""
    import os
    import shutil
    import sys

    from tak.run import env as runenv
    if book:
        (tmp_path / "lib").mkdir()
        write_json(runenv.book_path(ws), {"path": [], "vars": {"PYTHONPATH": str(tmp_path / "lib")}, "tools": {}})
    kit = Path(watch.__file__).resolve().parents[2]
    copy = tmp_path / "kit"
    shutil.copytree(kit / "tak", copy / "tak", ignore=shutil.ignore_patterns("__pycache__"))
    # the copy's watchdog says when it has loaded its code (after CODE_STAMP is set): the test waits for that, not
    # for a fixed time (a start slower than the wait once put the change before the stamp: no restart, a failure)
    loaded = tmp_path / "loaded"
    with (copy / "tak" / "driver" / "watch.py").open("a") as fh:
        fh.write(f"\nwith open({str(loaded)!r}, 'a') as _fh:\n    _fh.write('x')\n")
    env = dict(os.environ, PYTHONPATH=str(copy), TAK_PLUGIN_ROOT=str(kit))
    driver = subprocess.Popen(["sleep", "60"])
    w = subprocess.Popen([sys.executable, "-m", "tak", "watch", "--ws", str(ws.root), "--pid", str(driver.pid),
                          "--log", str(tmp_path / "none.log"), "--poll", "0.2"],
                         env=env, cwd=tmp_path, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        assert until(loaded.exists, 60) and w.poll() is None
        later = time.time() + 10
        os.utime(copy / "tak" / "core" / "util.py", (later, later))       # the kit is updated while the watchdog runs
        assert until(lambda: len(loaded.read_text()) >= 2, 60)   # the new process loaded the code again
        assert w.poll() is None                                  # it started again; it did not end
        driver.kill()
        driver.wait()
        out, err = w.communicate(timeout=20)
        assert w.returncode == 0 and json.loads(out) == {"why": "exited"}
        assert err.count("restarting the watchdog") == 1         # once: the new process runs the new code
    finally:
        for p in (driver, w):
            if p.poll() is None:
                p.kill()


def test_a_watchdog_in_another_program_never_restarts(ws, tmp_path, monkeypatch):
    monkeypatch.setattr(watch, "CODE_STAMP", -1.0)              # as if the code changed since the start
    monkeypatch.setattr(watch.os, "execve", lambda *a: (_ for _ in ()).throw(AssertionError("exec")))
    p = subprocess.Popen(["sleep", "0.5"])
    assert watch.watch(ws, p.pid, tmp_path / "none.log", poll=0.1) == {"why": "exited"}
    p.wait()


ODD = "API Error: 418 the gateway is a teapot"


def test_an_error_no_card_places_is_an_interruption_like_any_other(ws, tmp_path, monkeypatch, capsys):
    """Count an unrecognized agent error as one interruption; let the run's no-progress limit handle repeated failures."""
    a = to_plan_root(ws)
    out = died_in_log(ws, tmp_path, monkeypatch, capsys, a, state="error", error=ODD)
    assert out["interrupted"] == ["ROOT"] and "died" not in out
    assert ws.attempts("plan", "ROOT") == 0 and ws.interrupts("plan", "ROOT") == 1
    assert dispatch.interruptions(ws)[-1]["reason"] == "other"
    for n in (2, 3):
        b = nxt(ws)
        assert b["action"] == "workflow"
        died_in_log(ws, tmp_path, monkeypatch, capsys, b, state="error", error="something new broke")
        assert ws.interrupts("plan", "ROOT") == n
    assert nxt(ws)["action"] == "workflow"                  # no stop of its own
    assert dispatch.interruptions(ws)[-1]["reason"] == "agents_died"


def test_a_record_from_before_with_an_unknown_end_still_reads(ws):
    """Read legacy unknown dispatch statuses as interrupted and ignore the obsolete streak record."""
    a = to_plan_root(ws)
    rec = dispatch.load(ws, a["label"])
    rec.update(status="finished", finished=rec["started"], interrupted_units=["ROOT"], unknown={"ROOT": ODD},
               errors={"ROOT": ODD}, results={"ROOT": {"interrupted": True, "unknown": ODD}})
    write_json(dispatch.path(ws, "plan", a["label"]), rec)
    write_json(ws.tak / "dispatch" / "unknown_ends.json", [ODD] * 5)
    assert dispatch.was_interrupted(ws, "plan", "ROOT")
    assert dispatch.interruptions(ws)[-1]["reason"] == "other" and "unknown_ends" not in status(ws)
    assert "teapot" in write_report(ws)
    assert nxt(ws)["action"] == "workflow"


def test_words_added_by_config_place_an_end(ws, tmp_path, monkeypatch, capsys):
    configure(ws, api_errors={"own_fault": ["teapot"]})
    a = to_plan_root(ws)
    out = died_in_log(ws, tmp_path, monkeypatch, capsys, a, state="error", error=ODD)
    assert out == {"interrupted": [], "died": {"ROOT": ODD}}
    assert ws.attempts("plan", "ROOT") == 1 and ws.interrupts("plan", "ROOT") == 0
