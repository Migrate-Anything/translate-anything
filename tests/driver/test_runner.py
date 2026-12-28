"""`tak run` (tak/cli/runloop.py): on the process route the runner asks `tak next` and runs each job it offers
itself, with no driver session and no `claude` on the machine, until an answer that is not a job. The agent program
is the fake one of tests/conftest.py (tests/helpers/agent_cli.py): its agents do no work."""

import json
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest
from conftest import ROOT, configure
from helpers.analyze import answer, fresh, nxt
from helpers.fake_program import agent_trace

from tak.cli import main, runloop
from tak.core import proc
from tak.core.util import write_json
from tak.driver import job, procs
from tak.phases.machine import next_action
from tak.run import env

TAK = ROOT / "bin" / "tak"


def no_claude_path(tmp_path) -> str:
    """PATH with no `claude` on it: the folders that hold one are left out (a machine with another agent program)."""
    keep = [d for d in os.environ.get("PATH", "").split(os.pathsep) if d and not (Path(d) / "claude").exists()]
    return os.pathsep.join(keep)


@pytest.fixture
def rws(ws, tmp_path, monkeypatch):
    return on_process(ws, tmp_path, monkeypatch)


def on_process(ws, tmp_path, monkeypatch):
    """A run on the process route (the fake agent program) with a runner, not a driver, around it."""
    # (`tak run` is a process of its own here: what the tests' fixtures change of the kit's defaults in this process
    # does not reach it, so the early send of the agent that builds the measure is turned off in the run's config)
    ws.state["config"].update(harness="fake", measure={"early": False})
    ws.save()
    monkeypatch.delenv("TAK_DRIVER_RUN", raising=False)
    monkeypatch.setenv("AGENT_TRACE", str(tmp_path / "trace.jsonl"))
    monkeypatch.setenv("PYTHONPATH", str(ROOT))
    monkeypatch.setenv("PATH", no_claude_path(tmp_path))
    assert not shutil.which("claude")
    return ws


def tak_run(ws, timeout=300) -> tuple[int, dict, str]:
    p = subprocess.run([str(TAK), "run", "--ws", str(ws.root)], capture_output=True, text=True, timeout=timeout,
                       check=False)
    return p.returncode, json.loads(p.stdout), p.stderr


# ---------------------------------------------------------------- the loop alone
def test_the_loop_runs_each_job_and_gives_back_the_first_answer_that_is_not_one(rws):
    for end in ({"action": "review", "kind": "analyze"}, {"action": "done", "report": "R"},
                {"action": "stop", "why": "w", "fix": "f"}, {"action": "stop", "kind": "stop_after", "why": "w"},
                {"action": "wait", "why": "w", "status_cmd": "s"}):
        answers = [{"action": "job", "cmd": "a"}, {"action": "job", "cmd": "b"}, end]
        ran, said = [], []
        got = runloop.loop(rws.root, nxt=lambda w, answers=answers: answers.pop(0),
                          step=lambda w, root, tell, ran=ran: ran.append(root), tell=said.append)
        assert got == end and ran == [rws.root, rws.root] and not answers


def test_a_job_offered_that_tak_job_run_does_not_take_stops_the_loop(rws):
    job.offer(rws, "deps scan", "the packages")
    ran = []
    got = runloop.loop(rws.root, step=lambda w, root, tell: ran.append(1), tell=lambda s: None)
    assert ran == [1] and got["action"] == "stop" and "did not take it" in got["why"] and "pending" in got["why"]
    assert f"tak job run --ws {rws.root}" in got["fix"]


def test_a_job_of_the_part_that_tak_next_just_opened_is_run_from_its_book(mws, monkeypatch):
    """The answer itself can switch the run to its first module, or to the next one: the job is then in that module's
    book. The step gets the workspace that is current after the answer, not the one that was asked."""
    from helpers.repo_tests import three_modules
    three_modules(mws)
    monkeypatch.setattr(env, "apply", lambda ws: None)
    asked, ran = [], []

    def answer_next(w):
        asked.append(w.module)
        if len(asked) > 1:
            return {"action": "done"}
        top = fresh(mws)
        top.state.update(phase="modules", module="core")            # what the switch leaves on disk
        top.save()
        write_json(top.tak / "modules/core/state.json", {"phase": "analyze"})
        return {"action": "job", "cmd": "docs source"}
    got = runloop.loop(mws.root, nxt=answer_next, step=lambda w, root, tell: ran.append(w.module), tell=lambda s: None)
    assert got == {"action": "done"}
    assert not asked[0] and ran == ["core"] and asked[1] == "core"


API = {"kind": "session_limit", "model": "m1", "reset_at": 0}


def _stopped_loop(rws, first, then=(), answer=True):
    """The loop on a run whose first `tak next` is `first`: (its answer, jobs run, questions asked, lines said)."""
    answers = [first, *then]
    ran, said, asked = [], [], []
    got = runloop.loop(rws.root, nxt=lambda w: answers.pop(0), step=lambda w, root, tell: ran.append(root),
                      tell=said.append, ask=lambda card, model: asked.append((card.name, model)) or answer)
    assert not answers
    return got, ran, asked, said


def test_a_run_the_api_stopped_is_taken_up_once_when_the_model_answers(rws):
    """The runner starts again on a run a usage limit stopped: the model answers one question, so the job that holds
    the run is run again, with no command by hand, and the loop goes on. A job that stops the run again in this
    loop ends it: the model is not asked twice."""
    stop = {"action": "stop", "why": "job `tak swarm run x` stopped the run: the limit", "fix": "f", "api": API}
    got, ran, asked, said = _stopped_loop(rws, stop, [{"action": "job", "cmd": "b"}, dict(stop)])
    assert got == stop and asked == [("fake", "m1")] and ran == [rws.root, rws.root]
    assert any("running the job again" in x for x in said)


def test_a_run_the_api_stopped_stays_stopped_when_the_model_does_not_answer(rws):
    stop = {"action": "stop", "why": "job `tak swarm run x` stopped the run: the limit", "fix": "f", "api": API}
    got, ran, asked, _ = _stopped_loop(rws, stop, answer=False)
    assert ran == [] and asked == [("fake", "m1")]
    assert got == {**stop, "why": stop["why"] + "; asked the model again just now: no answer"}


def test_a_stop_a_person_must_fix_is_given_back_with_no_question(rws):
    stop = {"action": "stop", "why": "the agent program could not be started", "fix": "install it"}
    got, ran, asked, _ = _stopped_loop(rws, stop)
    assert got == stop and ran == [] and asked == []


def test_a_program_that_cannot_ask_does_not_run_the_job_before_the_limit_lifts(rws):
    """The card `fake` has no question to ask the model. With no time known the job is run again (its first agent
    shows whether the API is back); with a reset time still ahead it is not: its agents would only be cut again."""
    import time
    stop = {"action": "stop", "why": "w", "fix": "f", "api": {**API, "reset_at": int(time.time()) + 3600}}
    got, ran, asked, _ = _stopped_loop(rws, stop)
    assert ran == [] and asked == [] and "the limit lifts at" in got["why"] and got["fix"] == "f"
    passed = {**stop, "api": {**API, "reset_at": int(time.time()) - 60}}
    got, ran, asked, _ = _stopped_loop(rws, passed, [{"action": "done"}])
    assert got == {"action": "done"} and ran == [rws.root] and asked == [("fake", "m1")]


def test_tak_run_refuses_a_run_of_the_workflow_route(ws, capsys):
    assert main(["run", "--ws", str(ws.root)]) == 2
    assert "Workflow route" in json.loads(capsys.readouterr().out)["error"]


# ---------------------------------------------------------------- the real thing: jobs as processes
def test_tak_run_stops_at_a_review_and_after_the_approval_runs_the_jobs_itself(ws, tmp_path, monkeypatch):
    """No `claude` on PATH. `tak run` goes up to the review of the analysis and gives it back (exit 0). Approved, it
    runs the jobs (a command step, then the agents of the plan, which do nothing), each a process of its own, until
    the run cannot go on with agents that hand in nothing: a stop, with why and what to do (exit 1)."""
    aws = fresh(ws)
    root = str(aws.root)
    main(["analyze", "facts", "--ws", root])
    nxt(aws)
    assert answer(aws) == 0                          # the analyst's answer, handed in
    on_process(aws, tmp_path, monkeypatch)
    rc, end, err = tak_run(aws)
    assert (rc, end["action"], end["kind"]) == (0, "review", "analyze"), (end, err)
    rc, end, err = tak_run(aws)                      # again: still the review, nothing run
    assert (rc, end["action"], end["kind"]) == (0, "review", "analyze") and "job:" not in err
    assert main(["analyze", "approve", "--ws", root]) == 0
    rc, end, err = tak_run(aws)
    assert end["action"] == "stop" and end["why"] and end["fix"] and rc == 1, (end, err)
    jobs = [x for x in err.splitlines() if "] job: " in x]
    assert any("deps scan" in x for x in jobs) and any("swarm run" in x for x in jobs), err
    assert err.count("] job ended: ") == len(jobs)
    assert job.load(aws)["status"] != "running"
    assert {x["unit"] for x in agent_trace(tmp_path)} >= {"ROOT"}                  # the planner's agent was started
    assert not procs.marked(runloop.mark(aws.root))                           # and nothing of the run is left


@pytest.mark.skipif(not procs.PROC.is_dir(), reason="the marks are read from /proc")
def test_tak_run_stopped_stops_its_job_and_the_jobs_agents(rws, tmp_path, monkeypatch):
    """The runner is stopped (its trap sends SIGTERM) while an agent works: the job's session and every process of
    the run's mark go with it, and the job is offered again next time (cut short, not failed)."""
    (tmp_path / "plan.json").write_text(json.dumps({"*": {"sleep": 120}}))
    monkeypatch.setenv("AGENT_PLAN", str(tmp_path / "plan.json"))
    p = subprocess.Popen([str(TAK), "run", "--ws", str(rws.root)], start_new_session=True, stdout=subprocess.PIPE,
                         stderr=subprocess.PIPE, text=True)
    try:
        end = time.time() + 60
        while time.time() < end and not any(x["event"] == "start" for x in agent_trace(tmp_path)):
            time.sleep(0.1)
        assert any(x["event"] == "start" for x in agent_trace(tmp_path)), \
            p.stderr.read() if p.poll() is not None else ""
        p.send_signal(signal.SIGTERM)
        assert p.wait(20) == 128 + signal.SIGTERM
    finally:
        if p.poll() is None:
            os.killpg(p.pid, signal.SIGKILL)
    assert not procs.marked(runloop.mark(rws.root))
    rws._state = None
    rec = job.status(rws)
    assert rec["status"] in runloop.WAITING and rec["args"].startswith("swarm run "), rec


# ---------------------------------------------------------------- `tak run job`: the job the driver handed over
def test_tak_run_job_runs_the_offered_job_and_says_it_in_the_runners_lines(ws):
    """scripts/lib.sh run_job, after a driver run of the Workflow route: the job runs once, its two lines go to the
    runner's log (stderr), nothing else is printed; with no job waiting, nothing at all."""
    job.offer(ws, "status", "a look")

    def run_job():
        return subprocess.run([str(TAK), "run", "job", "--ws", str(ws.root)], capture_output=True, text=True,
                              timeout=120, check=False)
    p = run_job()
    said = p.stderr.splitlines()
    assert p.returncode == 0 and p.stdout == "" and len(said) == 2, p.stdout + p.stderr
    assert all(proc.STAMP.match(x) for x in said)
    assert said[0].endswith(f"] job: a look (tak status --ws {ws.root}; log: {job.load(ws)['log']})")
    assert said[1].endswith("] job ended: ok (exit 0) after 0 min")
    p = run_job()
    assert (p.returncode, p.stdout, p.stderr) == (0, "", "")


def test_the_runners_run_job_leaves_a_failed_job_that_holds_the_run(ws):
    """Only the process route's loop takes up a job that stopped the run (once the model answers again): on the
    Workflow route the driver's `tak next` says the stop."""
    job.offer(ws, "status", "a look")
    rec = job.load(ws)
    rec.update(status="failed", stop={"why": "w", "fix": "f"})
    job.save(ws, rec)
    said = []
    assert runloop.run_job(ws, ws.root, said.append, held=False) is None and said == []


def _a_book_that_sets_pythonpath(ws, tmp_path, monkeypatch) -> str:
    """The run's book of installed tools sets PYTHONPATH to an installer's own folder, as one did after a
    `pip install --target` of a package: this process's variable now holds that folder and nothing else."""
    monkeypatch.setenv("PYTHONPATH", str(ROOT))             # as bin/tak starts tak; put back after the test
    lib = tmp_path / "prefix" / "wanted" / "lib" / "python"
    lib.mkdir(parents=True)
    env.add(ws, "env.wanted.test", [{"tool": "a-package", "vars": {"PYTHONPATH": str(lib)}}])
    assert os.environ["PYTHONPATH"] == str(lib)
    return str(lib)


def test_a_book_that_sets_pythonpath_does_not_keep_a_job_from_starting(ws, tmp_path, monkeypatch):
    """A run stopped here: an env-installer answered `vars: {"PYTHONPATH": <its folder>}`, the book set the variable
    whole, the kit was no longer on the import path, and `tak job run` (`python -P -m tak`) ended at once with "No
    module named tak": "job ended: pending (exit 1) after 0 min", then the loop's stop. Both starts are real here:
    the runner's `tak job run`, and the step that one starts."""
    _a_book_that_sets_pythonpath(ws, tmp_path, monkeypatch)
    plain = subprocess.run(proc.tak_argv("--help"), capture_output=True, text=True, timeout=120, check=False)
    assert plain.returncode == 1 and "No module named tak" in plain.stderr, plain.stderr       # what stopped the run
    job.offer(ws, "status", "a look")
    said = []
    assert runloop.run_job(ws, ws.root, said.append) == 0, said
    rec = job.load(ws)
    assert rec["status"] == "ok" and said[-1].startswith("job ended: ok (exit 0)"), (rec, said)
    log = Path(rec["log"]).read_text()
    assert "No module named" not in log and "exit 0" in log, log


@pytest.mark.parametrize("held", [True, False], ids=["the loop of the process route", "tak run job"])
def test_a_job_killed_by_a_signal_ends_as_the_shell_gives_it_on_both_routes(ws, monkeypatch, held):
    """A job killed by signal N ends with 128+N, the number a shell gives, whichever route runs it; the job record
    turns it into the signal's name, and the second death in a row stops the run and says which signal."""
    monkeypatch.setattr(proc, "tak_argv", lambda *a: ["sh", "-c", "kill -KILL $$"])
    said = []
    for _ in range(job.MAX_FAILS):
        a = job.offer(ws, "status", "a look")
        assert a["action"] == "job", a
        rec = job.load(ws)
        rec["status"] = "interrupted"           # as `tak job run` leaves it when it dies: it wrote no result
        job.save(ws, rec)
        assert runloop.run_job(ws, ws.root, said.append, held=held) == 128 + signal.SIGKILL
        rec = job.load(ws)
        assert (rec["status"], rec["exit"], rec["signal"]) == ("failed", 128 + signal.SIGKILL, "SIGKILL"), rec
        assert said[-1].startswith(f"job ended: failed (exit {128 + signal.SIGKILL})")
    a = job.offer(ws, "status", "a look")
    assert a["action"] == "stop" and "(exit 137, killed by SIGKILL: " in a["why"], a


def _a_job_that_dies(ws, monkeypatch):
    job.offer(ws, "status", "a look")
    rec = job.load(ws)
    rec["status"] = "interrupted"               # as `tak job run` leaves it when it dies: it wrote no result
    job.save(ws, rec)
    monkeypatch.setattr(proc, "tak_argv", lambda *a: ["sh", "-c", "exit 3"])


SAID = "`tak job run` ended without writing the job's end; it said: "


def _words(said: list[str]) -> list[str]:
    return [x[len(SAID):] for x in said if x.startswith(SAID)]


@pytest.mark.parametrize("held", [True, False], ids=["the loop of the process route", "tak run job"])
def test_a_job_run_that_could_not_start_leaves_its_last_words(ws, monkeypatch, held):
    """A run stopped with "job ended: pending (exit 1) after 0 min" and no other word: `tak job run` had printed
    "No module named tak", and the runner dropped what it prints. Its last lines are said in the runner's log now,
    just before the line of the job's end, and written to the job's log, where the stop that follows points."""
    job.offer(ws, "status", "a look")
    monkeypatch.setattr(proc, "tak_argv", lambda *a: [
        "sh", "-c", "echo 'first line' >&2; echo >&2; echo '/kit/.venv/bin/python: No module named tak' >&2; exit 1"])
    said = []
    assert runloop.run_job(ws, ws.root, said.append, held=held) == 1
    assert _words(said) == ["first line | /kit/.venv/bin/python: No module named tak"], said
    assert said[-2].startswith(SAID) and said[-1].startswith("job ended: pending (exit 1)"), said
    rec = job.load(ws)
    assert rec["status"] == "pending"                           # never taken: offered again, and the loop stops on it
    log = Path(rec["log"]).read_text()
    assert "`tak job run` ended (exit 1) without writing the job's end; it said:\n" in log
    assert "#   first line\n#   /kit/.venv/bin/python: No module named tak\n" in log, log


def test_a_held_job_run_again_that_could_not_start_leaves_its_last_words(ws, monkeypatch):
    """The job that stopped the run for the model's API is run again by the loop once the model answers: its record
    is `failed` with a stop, and a `tak job run` that cannot start leaves it so. Its words are said all the same."""
    job.offer(ws, "status", "a look")
    rec = job.load(ws)
    rec.update(status="failed", stop={"why": "w", "fix": "f"}, pid=1)
    job.save(ws, rec)
    monkeypatch.setattr(proc, "tak_argv", lambda *a: ["sh", "-c", "echo 'cannot start' >&2; exit 1"])
    said = []
    assert runloop.run_job(ws, ws.root, said.append, held=True) == 1
    assert _words(said) == ["cannot start"] and said[-1].startswith("job ended: failed (exit 1)"), said
    assert job.load(ws)["stop"] == {"why": "w", "fix": "f"}
    assert "#   cannot start\n" in Path(rec["log"]).read_text()


def test_a_job_run_that_died_on_the_way_leaves_its_last_words(ws, monkeypatch):
    """`tak job run` took the job (the record is `running`, with its pid) and died before it wrote the end: the
    record is told how it ended, as before, and what it printed last is said."""
    job.offer(ws, "status", "a look")
    took = ("import json, os, sys; p = sys.argv[1]; r = json.load(open(p)); r.update(status='running', pid=os.getpid());"
            " json.dump(r, open(p, 'w')); print('Traceback: it broke', file=sys.stderr); os._exit(4)")
    monkeypatch.setattr(proc, "tak_argv", lambda *a: [sys.executable, "-c", took, str(job.path(ws))])
    said = []
    assert runloop.run_job(ws, ws.root, said.append) == 4
    assert _words(said) == ["Traceback: it broke"] and said[-1].startswith("job ended: failed (exit 4)"), said
    log = Path(job.load(ws)["log"]).read_text()
    assert "the runner died (exit 4)" in log and "#   Traceback: it broke\n" in log, log


def test_much_printed_by_a_job_run_does_not_hold_it_and_only_its_end_is_said(ws, monkeypatch):
    """What `tak job run` prints goes to a file, not a pipe the runner would have to read: a megabyte of it does not
    make the job wait, and the last few lines of it are what is said."""
    job.offer(ws, "status", "a look")
    monkeypatch.setattr(proc, "tak_argv", lambda *a: [
        "sh", "-c", "yes 'a line of words that says nothing' | head -n 30000 >&2; echo 'the end' >&2; exit 1"])
    said = []
    assert runloop.run_job(ws, ws.root, said.append) == 1
    (words,) = _words(said)
    assert words.endswith(" | the end") and len(words) <= runloop.WORDS_CHARS, words
    assert words.count(" | ") == runloop.WORDS_LINES - 1
    log = Path(job.load(ws)["log"]).read_text()
    assert log.count("#   ") == runloop.WORDS_LINES and log.endswith("#   the end\n")


def test_a_job_that_fails_in_the_usual_way_says_its_two_lines_only(ws):
    """`tak job run` ran the step, the step failed, and the record says so: the job's log has the step's output.
    Nothing of what `tak job run` printed is said again."""
    job.offer(ws, "no-such-command", "a look")
    said = []
    rc = runloop.run_job(ws, ws.root, said.append)
    rec = job.load(ws)
    assert rc != 0 and (rec["status"], rec["exit"]) == ("failed", rc), rec
    assert len(said) == 2 and said[1].startswith(f"job ended: failed (exit {rc})") and not _words(said), said
    assert "without writing the job's end" not in Path(rec["log"]).read_text()


def test_another_job_run_at_work_keeps_its_log_to_itself(ws):
    """The record is another live `tak job run`'s (the lock refused this one): what this one printed is for the
    runner's log, and the log of the job at work is left alone."""
    job.offer(ws, "status", "a look")
    rec = job.load(ws)
    rec.update(status="running", pid=os.getpid())
    job.save(ws, rec)
    assert job.closed_by(ws, os.getpid()) is False
    job.last_words(ws, 1, ["another is running"])
    assert not Path(rec["log"]).exists()


@pytest.mark.parametrize("held", [True, False], ids=["the loop of the process route", "tak run job"])
def test_a_machine_with_no_proc_is_said_on_both_routes(ws, monkeypatch, held):
    """Where the marks cannot be read, what left the job's session is not looked for: the runner's log says so,
    whichever route ran the job."""
    _a_job_that_dies(ws, monkeypatch)
    monkeypatch.setattr(procs, "sweep", lambda *a, **k: {"killed": [], "marks_read": False})
    said = []
    assert runloop.run_job(ws, ws.root, said.append, held=held) == 3
    assert said[1].startswith("no /proc on this machine: processes that left the session of the job are not "), said
    assert job.load(ws)["status"] == "failed"


@pytest.mark.parametrize("held", [True, False], ids=["the loop of the process route", "tak run job"])
def test_a_sweep_that_fails_is_said_and_the_jobs_end_is_still_booked(ws, monkeypatch, held):
    """Looking for what the job left can fail (no /proc and no ps, a record that does not read). The job has ended
    all the same: the runner says the look failed and tells the job record how the job ended."""
    _a_job_that_dies(ws, monkeypatch)

    def sweep(*a, **k):
        raise FileNotFoundError(2, "No such file or directory", "ps")
    monkeypatch.setattr(procs, "sweep", sweep)
    said = []
    assert runloop.run_job(ws, ws.root, said.append, held=held) == 3
    assert said[1].startswith("could not look for processes left by the job: ") and "ps" in said[1], said
    rec = job.load(ws)
    assert (rec["status"], rec["exit"]) == ("failed", 3) and said[-1].startswith("job ended: failed (exit 3)")


@pytest.mark.parametrize("sig", [signal.SIGTERM, signal.SIGHUP, signal.SIGINT])
def test_a_stop_that_comes_while_the_job_starts_still_stops_the_job(ws, monkeypatch, sig):
    """The runner is stopped at the very moment it starts the job (the signal lands before the start has returned):
    the job is in a session of its own, so nothing else would reach it. It is stopped all the same, and the stop
    goes on as tak's own handler makes it (here: the command ends)."""
    job.offer(ws, "status", "a look")
    monkeypatch.setattr(proc, "tak_argv", lambda *a: ["sleep", "60"])
    real, started = subprocess.Popen, []

    def popen(*a, **k):
        p = real(*a, **k)
        if not started:                     # the job; what looks for processes after it starts some too
            started.append(p)
            os.kill(os.getpid(), sig)
            time.sleep(0.05)                # the handler runs here, inside the start
        return p

    def stop(signum, frame):
        raise SystemExit(128 + signum)
    sigs = (signal.SIGTERM, signal.SIGHUP, signal.SIGINT)
    old = {s: signal.signal(s, stop) for s in sigs}
    monkeypatch.setattr(subprocess, "Popen", popen)
    try:
        with pytest.raises(SystemExit) as e:
            runloop.run_job(ws, ws.root, lambda s: None)
        assert e.value.code == 128 + sig
        assert started and started[0].poll() is not None        # stopped and reaped
        assert job.status(ws)["status"] in runloop.WAITING        # offered again next time
    finally:
        for s, h in old.items():
            signal.signal(s, h)
        for p in started:
            if p.poll() is None:
                p.kill()
                p.wait()


@pytest.mark.skipif(not procs.PROC.is_dir(), reason="the marks are read from /proc")
def test_tak_run_job_stopped_stops_the_job_and_its_agents_and_says_nothing(rws, tmp_path, monkeypatch):
    """The runner is stopped (its trap sends SIGTERM to the group of `tak run job`) while an agent of the job works:
    the job's session and every process of the run's mark go, the job is offered again next time, and no line of
    tak's own goes to the runner's log (the runner says it stopped)."""
    (tmp_path / "plan.json").write_text(json.dumps({"*": {"sleep": 120}}))
    monkeypatch.setenv("AGENT_PLAN", str(tmp_path / "plan.json"))
    for _ in range(10):                 # the jobs before the first that starts agents (deps scan, ...), run here
        a = next_action(rws)
        assert a["action"] == "job", a
        if " swarm run " in a["cmd"]:
            break
        runloop.run_job(rws, rws.root, lambda s: None)
    p = subprocess.Popen([str(TAK), "run", "job", "--ws", str(rws.root)], start_new_session=True,
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        end = time.time() + 60
        while time.time() < end and not any(x["event"] == "start" for x in agent_trace(tmp_path)):
            time.sleep(0.1)
        assert any(x["event"] == "start" for x in agent_trace(tmp_path)), \
            p.stderr.read() if p.poll() is not None else ""
        p.send_signal(signal.SIGTERM)
        assert p.wait(20) == 128 + signal.SIGTERM
    finally:
        if p.poll() is None:
            os.killpg(p.pid, signal.SIGKILL)
    out, err = p.communicate()
    assert out == "" and '"stopped"' not in err and "] job: " in err and "job ended" not in err, err
    assert not procs.marked(runloop.mark(rws.root))
    rws._state = None
    rec = job.status(rws)
    assert rec["status"] in runloop.WAITING and rec["args"].startswith("swarm run "), rec


# ---------------------------------------------------------------- the runner knows its route before the run is made
def test_doctor_takes_the_runs_set_and_says_its_route(tmp_path, capsys, ws):
    def doctor(*args):
        capsys.readouterr()
        main(["doctor", "--pair", "fake-rust", *args])
        return json.loads(capsys.readouterr().out)
    out = doctor("--ws", str(tmp_path / "not-made-yet"), "--set", "harness=fake")
    assert out["harness"]["name"] == "fake" and out["harness"]["route"] == "process"
    assert any(k.startswith("harness 'fake'") for k in out["checks"])           # its program is needed: a check
    assert out["harness"]["session"] is None
    out = doctor("--ws", str(tmp_path / "not-made-yet"), "--set", "harness=codex")
    assert out["harness"]["session"].startswith("cd {dir} && codex")              # the runner says it at a review
    assert doctor("--set", "swarm=process")["harness"]["route"] == "process"
    assert doctor()["harness"]["route"] == "workflow"
    # a run made with them, asked again without them (the runner run again with fewer flags): its stored config
    configure(ws, swarm="process")
    out = doctor("--ws", str(ws.root))
    assert out["harness"]["route"] == "process" and out["harness"]["name"] == "claude-code"


# ---------------------------------------------------------------- the runner, end to end
def test_the_runner_takes_the_process_route_with_no_claude_and_no_driver(tmp_path, monkeypatch):
    """scripts/translate.sh --harness fake on a machine with no `claude`: it gets past its checks (the route is known
    before the run is made), starts no driver run, has `tak run` run the jobs, and ends on the run's own stop (the fake
    agents hand in nothing), saying why and what to do."""
    from conftest import FIX
    src = tmp_path / "tiny-c"
    shutil.copytree(FIX / "tiny-c", src)
    env = {**os.environ, "PATH": no_claude_path(tmp_path), "TAK_REGISTRY": str(tmp_path / "registry.json"),
           "AGENT_TRACE": str(tmp_path / "trace.jsonl")}
    env.pop("TAK_DRIVER_RUN", None)
    p = subprocess.run(["bash", str(ROOT / "scripts" / "translate.sh"), str(src), str(tmp_path / "out"), "--pair",
                        "fake-rust", "--harness", "fake", "--fg", "--yolo", "--set", "max_attempts=1"],
                       capture_output=True, text=True, timeout=600, env=env, check=False)
    log = p.stdout + p.stderr
    assert "claude CLI is not on PATH" not in log and "driver run" not in log, log[-3000:]
    assert "no driver: the process route" in log and "] job: " in log and "tak run ended" in log, log[-3000:]
    assert p.returncode == 1 and "FAILED: " in log, log[-3000:]
    assert agent_trace(tmp_path)                                         # agents were started, by tak
    assert not procs.marked(runloop.mark(tmp_path / "out"))
