"""Jobs: the driver never runs command steps; a human or the runner runs them with no time limit."""

import functools
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest
from conftest import ROOT
from helpers import flow

from tak.cli import main
from tak.core import proc
from tak.core.util import TakError, read_jsonl
from tak.driver import job

nxt = functools.partial(flow.nxt, place=False, report=False, rows=False)   # `tak next`, nothing handed in first


@pytest.fixture(autouse=True)
def _pythonpath(monkeypatch):
    monkeypatch.setenv("PYTHONPATH", str(ROOT))


def test_offer_run_and_move_on(ws, monkeypatch):
    a = nxt(ws)
    assert a["action"] == "job" and a["cmd"] == f"tak deps scan --ws {ws.root}" and "background" not in a
    # Headless drivers receive no job command and must end their turn so the runner can execute the job.
    assert "run" not in a and a["then"].startswith("end your turn now") and a["status"] == "pending"
    monkeypatch.delenv("TAK_DRIVER_RUN")               # a session a person works in: the command to run
    a = nxt(ws)
    assert a["run"] == f"tak job run --ws {ws.root}" and "then" not in a and a["status"] == "pending"
    assert nxt(ws)["log"] == a["log"]                      # offered again unchanged until someone runs it
    assert job.run(ws) == 0
    rec = job.load(ws)
    assert rec["status"] == "ok" and rec["exit"] == 0 and rec["runs"] == 1
    assert "# " in Path(rec["log"]).read_text() and (ws.tak / "runlog" / "jobs.jsonl").exists()
    assert nxt(ws)["action"] != "job" or "deps scan" not in nxt(ws)["cmd"]
    assert job.run(ws) == 0 and job.load(ws)["status"] == "ok"     # nothing pending: no-op


def test_status_moves_with_jobs(ws):
    """The runner's progress check reads `tak status`: a job offered or run is progress, nothing done is not."""
    from tak.cli.report.status import status
    assert "job" not in status(ws)
    nxt(ws)
    s1 = status(ws)
    assert s1["job"] == {"n": 1, "status": "pending"} and status(ws) == s1     # a driver run that did nothing: same
    assert job.run(ws) == 0
    s2 = status(ws)
    assert s2["job"] == {"n": 1, "status": "ok"} and s2 != s1
    job.offer(ws, "phase plan", "another step")
    assert status(ws)["job"] == {"n": 2, "status": "pending"}


def _fail(ws):
    rec = job.load(ws)
    rec["args"] = "phase no-such-phase"        # argparse rejects it: exit 2
    job.save(ws, rec)


def test_failed_twice_stops(ws):
    nxt(ws)
    _fail(ws)
    assert job.run(ws) != 0 and job.load(ws)["status"] == "failed"
    a = nxt(ws)
    assert a["action"] == "job" and job.load(ws)["status"] == "pending"     # retried once
    _fail(ws)
    assert job.run(ws) != 0
    a = nxt(ws)
    assert a["action"] == "stop" and "failed 2 times" in a["why"] and job.load(ws)["log"] in a["fix"]
    assert f"tak job run --ws {ws.root}" in a["fix"]


def test_the_stop_after_failed_jobs_has_a_way_out(ws):
    """Allow explicit retries of failed jobs after their cause has been fixed."""
    nxt(ws)
    args = job.load(ws)["args"]
    for _ in range(2):
        _fail(ws)
        job.run(ws)
        nxt(ws)
    assert nxt(ws)["action"] == "stop"
    rec = job.load(ws)
    rec["args"] = args                          # the cause is fixed
    job.save(ws, rec)
    assert job.run(ws) == 0
    rec = job.load(ws)
    assert (rec["status"], rec["runs"]) == ("ok", 1)      # counted from 0: the failures before the fix are gone
    a = nxt(ws)
    assert a["action"] != "stop" and (a["action"] != "job" or "deps scan" not in a["cmd"])


def test_a_job_that_held_the_run_books_the_stop_when_it_is_run_again(ws):
    """A job failed twice and stopped the run; a person fixes the cause five hours later and runs it by hand: the
    hours since its end are booked as stopped, whoever starts the run again after. A job with a stop of its own
    books them the same way."""
    nxt(ws)
    args = job.load(ws)["args"]
    for _ in range(2):
        _fail(ws)
        job.run(ws)
        nxt(ws)
    assert not (ws.tak / "runlog" / "stopped.jsonl").exists()        # the retry the run made itself: no stop
    rec = job.load(ws)
    rec.update(args=args, ended="2026-01-01T10:00:00")              # the cause is fixed; it failed long ago
    job.save(ws, rec)
    assert job.run(ws) == 0
    (line,) = read_jsonl(ws.tak / "runlog" / "stopped.jsonl")
    assert line["from"] == "2026-01-01T10:00:00" and line["at"] > "2026-11" and "held the run" in line["why"]
    rec = job.load(ws)                                              # the same for a job that said stop itself
    rec.update(status="failed", runs=1, ended="2026-01-02T10:00:00", stop={"why": "w", "fix": "f"})
    job.save(ws, rec)
    job.run(ws)
    assert [x["from"] for x in read_jsonl(ws.tak / "runlog" / "stopped.jsonl")][1:] == ["2026-01-02T10:00:00"]


def test_a_failed_job_that_did_not_hold_the_run_books_no_stop(ws):
    """A job that failed once does not stop the run: the run went on, and its record may be old. Run by hand later,
    it takes no hour off the phases."""
    nxt(ws)
    _fail(ws)
    assert job.run(ws) != 0
    rec = job.load(ws)
    assert (rec["status"], rec["runs"]) == ("failed", 1)
    rec["ended"] = "2026-01-01T10:00:00"
    job.save(ws, rec)
    job.run(ws)
    assert not (ws.tak / "runlog" / "stopped.jsonl").exists()


def test_a_stop_says_when_the_models_api_caused_it(ws):
    """A job that stops the run says whether the model's API caused it: the answer of `tak next` carries it (the
    runner asks the model on it), and its words say both ways on. A stop with no `api` waits for a person."""
    nxt(ws)
    rec = job.load(ws)
    rec.update(status="failed", exit=3, ended="2026-01-01T10:00:00")
    job.save(ws, rec)
    job.stop(ws, rec["args"], "the program is not there", "install it")
    a = nxt(ws)
    assert a["action"] == "stop" and "api" not in a and "run the runner again" not in a["fix"]
    assert a["fix"].startswith("install it (") and a["fix"].count("tak job run") == 1
    api = {"kind": "session_limit", "model": "m1", "reset_at": 1795514400}
    job.stop(ws, rec["args"], "the limit lifts in 84 h", "when the model's API answers again", api)
    a = nxt(ws)
    assert a["action"] == "stop" and a["api"] == api and job.load(ws)["stop"]["api"] == api
    assert "run the runner again" in a["fix"] and a["fix"].count("tak job run") == 1
    assert "it stopped the run: the limit lifts in 84 h" in job.text(ws)


def test_running_job_makes_the_driver_wait(ws):
    nxt(ws)
    p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    try:
        rec = job.load(ws)
        rec.update(status="running", pid=p.pid, started=rec["offered"])
        job.save(ws, rec)
        a = nxt(ws)
        assert a["action"] == "wait" and "deps scan" in a["why"] and f"pid {p.pid}" in a["why"]
        assert "running" in job.text(ws)
    finally:
        p.kill()
        p.wait()
    assert job.status(ws)["status"] == "interrupted"      # the runner died: what status shows, run() runs
    assert job.run(ws) == 0 and job.load(ws)["status"] == "ok" and job.load(ws)["runs"] == 1


def test_dead_runner_is_offered_again(ws):
    nxt(ws)
    rec = job.load(ws)
    rec.update(status="running", pid=2 ** 22 + 12345, started=rec["offered"])
    job.save(ws, rec)
    a = nxt(ws)                               # offered again, no failure counted
    assert a["action"] == "job" and "deps scan" in a["cmd"]
    assert job.load(ws)["status"] == "interrupted" and job.load(ws).get("runs", 0) == 0


def test_one_runner_at_a_time(ws):
    import fcntl
    nxt(ws)
    with open(ws.tak / "job.lock", "w") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with pytest.raises(TakError, match="another"):
            job.run(ws)


def test_cli(ws, capsys):
    nxt(ws)
    assert main(["job", "status", "--text", "--ws", str(ws.root)]) == 0
    assert "pending" in capsys.readouterr().out
    assert main(["status", "--text", "--ws", str(ws.root)]) == 0
    assert "job 1: pending" in capsys.readouterr().out


def _died(ws, rc):
    rec = job.load(ws)
    rec.update(status="running", pid=2 ** 22 + 12345, started=rec["offered"])
    job.save(ws, rec)
    assert main(["job", "ended", "--exit", str(rc), "--ws", str(ws.root)]) == 0


def test_a_runner_killed_by_a_signal_twice_stops_and_says_which(ws):
    """Record a runner killed by a signal as failed when it leaves no job result."""
    nxt(ws)
    _died(ws, 140)
    rec = job.load(ws)
    assert (rec["status"], rec["exit"], rec["signal"], rec["runs"]) == ("failed", 140, "SIGUSR2", 1)
    assert "the runner died (exit 140, SIGUSR2)" in Path(rec["log"]).read_text()
    a = nxt(ws)
    assert a["action"] == "job" and job.load(ws)["status"] == "pending"     # once more
    _died(ws, 140)
    a = nxt(ws)
    assert a["action"] == "stop" and "failed 2 times in a row (exit 140, killed by SIGUSR2" in a["why"]


def test_job_ended_changes_nothing_when_the_runner_said_it_or_lives(ws):
    nxt(ws)
    assert job.run(ws) == 0
    assert main(["job", "ended", "--exit", "1", "--ws", str(ws.root)]) == 0
    assert job.load(ws)["status"] == "ok"
    job.offer(ws, "phase plan", "x")
    rec = job.load(ws)
    rec.update(status="running", pid=os.getpid(), started=rec["offered"])     # alive
    job.save(ws, rec)
    assert main(["job", "ended", "--exit", "143", "--ws", str(ws.root)]) == 0
    assert job.load(ws)["status"] == "running"


def _zombie(p):
    """Wait until the process has exited (it is not reaped: a zombie)."""
    stat = proc.PROC / str(p.pid) / "stat"
    for _ in range(200):
        if stat.read_text().rsplit(")", 1)[1].split()[0] == "Z":
            return
        time.sleep(0.05)
    raise AssertionError("the process did not exit")


@pytest.mark.skipif(not proc.PROC.is_dir(), reason="a zombie is told from /proc")
def test_a_runner_that_died_and_was_not_reaped_is_not_waited_for(ws):
    """The runner of a job has exited and its parent has not read its exit yet (a zombie): it runs nothing, so the
    job is not "running", and the exit its parent gives is booked."""
    nxt(ws)
    p = subprocess.Popen(["true"])
    try:
        _zombie(p)
        rec = job.load(ws)
        rec.update(status="running", pid=p.pid, started=rec["offered"])
        job.save(ws, rec)
        assert job.check(ws) is None and job.load(ws)["status"] == "interrupted"
        rec.update(status="running")
        job.save(ws, rec)
        assert main(["job", "ended", "--exit", "137", "--ws", str(ws.root)]) == 0
        rec = job.load(ws)
        assert (rec["status"], rec["exit"], rec["signal"]) == ("failed", 137, "SIGKILL")
    finally:
        p.wait()


def test_a_step_killed_by_a_signal_names_it(ws, tmp_path, monkeypatch):
    nxt(ws)
    sh = tmp_path / "dies"
    sh.write_text("#!/bin/sh\nkill -USR2 $$\n")
    sh.chmod(0o755)
    monkeypatch.setattr(job.sys, "executable", str(sh))
    assert job.run(ws) == 140                  # 128 + 12, the number a shell gives for a command a signal killed
    rec = job.load(ws)
    assert (rec["status"], rec["exit"], rec["signal"]) == ("failed", 140, "SIGUSR2")
    assert "exit 140" in Path(rec["log"]).read_text()


def test_only_an_exit_a_signal_can_give_names_one():
    assert [job.exit_of(rc) for rc in (0, 2, 137, -9, -15)] == [0, 2, 137, 137, 143]
    assert job._signal(137) == {"signal": "SIGKILL"} and job._signal(143) == {"signal": "SIGTERM"}
    assert job._signal(1) == job._signal(128) == job._signal(255) == {}      # 255: a command's own exit, no signal


def test_a_step_runs_this_kit_and_leaves_the_repo_its_folder(ws, tmp_path, monkeypatch):
    """A step re-runs tak with -P (this checkout's tak, not a `tak` in the current folder), a flag and not
    PYTHONSAFEPATH: what the step runs for the repo inherits its environment, and a repo's `python -m pytest` lost its
    own folder on the import path (a kept suite failed every case with "No module named <its package>")."""
    nxt(ws)
    monkeypatch.delenv("PYTHONSAFEPATH", raising=False)
    sh = tmp_path / "python"
    sh.write_text('#!/bin/sh\necho "args: $*"\necho "PYTHONSAFEPATH=${PYTHONSAFEPATH-unset}"\n')
    sh.chmod(0o755)
    monkeypatch.setattr(job.sys, "executable", str(sh))
    assert job.run(ws) == 0
    out = Path(job.load(ws)["log"]).read_text()
    assert "args: -P -m tak " in out and "PYTHONSAFEPATH=unset" in out, out
