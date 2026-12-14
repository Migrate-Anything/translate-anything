"""`tak run wait` (tak/cli/runwait.py): a session that started the runner (scripts/translate.sh) in the background
waits for it a stretch at a time, and is told where the run stands when it stopped: the end, stop_after, a review
(with how to talk it over), acceptance cases waiting for keys, or a stop with its reason from the runner's log. The
runner is going while its lock is held; nothing remembered is needed."""
import fcntl
import json
import os
import shutil
import subprocess

import pytest
from conftest import ROOT, configure
from helpers.analyze import answer, fresh, nxt
from helpers.fake_program import agent_trace
from test_runner import no_claude_path

from tak.cli import main, runloop, runwait
from tak.driver import procs
from tak.phases import machine
from tak.phases.common import reviews


@pytest.fixture
def held():
    """Holds a run's lock the way scripts/translate.sh does (an exclusive flock), until let go."""
    fds = []

    def hold(root):
        fd = os.open(runwait.lock_path(root), os.O_WRONLY | os.O_CREAT)
        fcntl.flock(fd, fcntl.LOCK_EX)
        fds.append(fd)

        def let_go():
            if fd in fds:
                fds.remove(fd)
                os.close(fd)
        return let_go
    yield hold
    for fd in fds:
        os.close(fd)


def test_the_runner_is_going_while_its_lock_is_held(tmp_path, held):
    root = tmp_path / "out"
    assert not runwait.going(root)                           # no lock file: never started
    let_go = held(root)
    assert runwait.going(root)
    let_go()
    assert not runwait.going(root)                           # the file stays, nobody holds it


class Clock:
    def __init__(self, on_sleep=None):
        self.t, self.on_sleep, self.slept = 0.0, on_sleep, []

    def now(self):
        return self.t

    def sleep(self, s):
        self.slept.append(s)
        self.t += s
        if self.on_sleep:
            self.on_sleep(self)


def test_the_wait_ends_when_the_time_is_up_or_the_runner_stops(tmp_path, held):
    root = tmp_path / "out"
    held(root)
    c = Clock()
    d = runwait.wait(root, 1, poll=7, sleep=c.sleep, now=c.now)
    assert d["state"] == "running" and d["phase"] is None and "no workspace yet" in d["job"]
    assert sum(c.slept) == 60 and max(c.slept) == 7
    assert runwait.text(d).startswith("state: running\n")
    root2 = tmp_path / "out2"
    let_go = held(root2)
    runwait.log_path(root2).write_text("[11-21 01:00:00] FAILED: missing: ['git'] (see out2.doctor.json)\n")
    c = Clock(on_sleep=lambda clock: let_go() if clock.t >= 10 else None)
    d = runwait.wait(root2, 60, poll=5, sleep=c.sleep, now=c.now)
    assert c.t == 10 and d["state"] == "stopped" and "FAILED: missing" in d["why"]


def test_a_stop_is_said_from_the_runners_log(tmp_path):
    root = tmp_path / "out"
    assert "left no log" in runwait.where(root)["why"]
    log = runwait.log_path(root)
    log.write_text("[11-21 01:00:00] FAILED: an old run\n[11-21 02:00:00] tak run ended (exit 1): stop\n"
                   "  phase: plan\n[11-21 02:00:01] FAILED: the planner handed in nothing; fix: see its log\n"
                   "  (the source repo stays read-only)\n")
    d = runwait.where(root)
    assert d["state"] == "stopped" and d["why"].startswith("[11-21 02:00:01] FAILED: the planner")
    assert "read-only" in d["why"] and "an old run" not in d["why"]
    log.write_text(log.read_text() + "[11-21 03:00:00] tak init ...\n  ok\n")       # started again, then killed
    d = runwait.where(root)
    assert "ended without saying why" in d["why"] and "  ok" in d["why"]
    assert runwait.text(d).startswith("state: stopped\n")


@pytest.fixture
def at_review(ws):
    aws = fresh(ws)
    main(["analyze", "facts", "--ws", str(aws.root)])
    nxt(aws)
    assert answer(aws) == 0
    assert nxt(aws)["kind"] == "analyze"
    aws._state = None
    return aws


def test_a_run_at_a_review_gives_the_words_of_tak_review(at_review, capsys):
    root = str(at_review.root)
    d = runwait.where(root)
    assert d["state"] == "review" and d["kind"] == "analyze"
    assert d["text"] == reviews.text(machine.review(at_review, "analyze"), at_review.root)
    capsys.readouterr()
    assert main(["run", "wait", "--ws", root, "--minutes", "0", "--text"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("state: review\n") and "How to review:" in out


def test_the_places_a_runner_stops_at(ws, monkeypatch):
    root = str(ws.root)
    # the runner ended with no failure (at a review approved since, or stopped): nothing holds the run, start it again
    runwait.log_path(root).write_text("[11-21 01:23:36] REVIEW (analyze): review the source analysis\n")
    d = runwait.where(root)
    assert d["state"] == "ready" and "start the runner again" in d["go_on"]
    assert runwait.text(d).startswith("state: ready\n")
    assert main(["run", "wait", "--ws", root, "--minutes", "0"]) == 0
    runwait.log_path(root).write_text("[11-21 01:30:00] FAILED: job `deps scan` failed twice in a row\n")
    d = runwait.where(root)
    assert d["state"] == "stopped" and d["phase"] == ws.state["phase"] and d["job"].startswith("job: ")
    assert "failed twice" in d["why"]
    ws.state["config"]["stop_after"] = "analyze"
    ws.state["phase"] = "deps"
    ws.save()
    d = runwait.where(root)
    assert d["state"] == "stop_after" and "after the analyze phase" in d["why"] and "--stop-after" in d["go_on"]
    ws.state["config"]["stop_after"] = ""
    ws.state["phase"] = "tests"
    ws.save()
    (ws.tak / "acceptance").mkdir(parents=True, exist_ok=True)
    (ws.tak / "acceptance" / "NEEDS.md").write_text("# needs\n")
    from tak.testing import acceptance
    monkeypatch.setattr(acceptance.checks, "waiting_for_human", lambda w: True)
    d = runwait.where(root)
    assert d["state"] == "needs" and d["file"].endswith("NEEDS.md") and "secrets.env" in d["fix"]
    configure(ws, yolo=True)                                 # yolo: unmet cases are skipped, no stop
    assert runwait.where(root)["state"] == "stopped"
    ws.state["phase"] = "done"
    ws.save()
    d = runwait.where(root)
    assert d["state"] == "done" and d["report"] == str(ws.root / "REPORT.md")
    assert runwait.text(d).startswith("state: done\nreport: ")


def test_tak_run_wait_needs_the_runs_folder_and_exits_1_on_a_stop(tmp_path, capsys):
    assert main(["run", "wait"]) == 2
    assert "needs --ws" in json.loads(capsys.readouterr().out)["error"]
    assert main(["run", "wait", "--ws", str(tmp_path / "none"), "--minutes", "0"]) == 1
    assert json.loads(capsys.readouterr().out)["state"] == "stopped"


def test_the_runner_started_in_the_background_holds_its_lock_and_is_waited_for(tmp_path):
    """scripts/translate.sh without --fg: it returns at once, the runner holding the run's lock already, so a second
    start is refused there and then, and `tak run wait` waits for the runner. The fake agents hand in nothing: the
    run stops, and the wait says so with the runner's own words."""
    from conftest import FIX
    src = tmp_path / "tiny-c"
    shutil.copytree(FIX / "tiny-c", src)
    out = tmp_path / "out"
    env = {**os.environ, "PATH": no_claude_path(tmp_path), "TAK_REGISTRY": str(tmp_path / "registry.json"),
           "AGENT_TRACE": str(tmp_path / "trace.jsonl")}
    env.pop("TAK_DRIVER_RUN", None)
    start = ["bash", str(ROOT / "scripts" / "translate.sh"), str(src), str(out), "--pair", "fake-rust", "--harness",
             "fake", "--yolo", "--set", "max_attempts=1"]
    p = subprocess.run(start, capture_output=True, text=True, timeout=120, env=env, check=False)
    assert p.returncode == 0 and "migration started" in p.stdout, p.stdout + p.stderr
    try:
        assert runwait.going(out)
        again = subprocess.run(start, capture_output=True, text=True, timeout=120, env=env, check=False)
        assert again.returncode == 2 and "another run holds" in again.stderr, again.stdout + again.stderr
        w = subprocess.run([str(ROOT / "bin" / "tak"), "run", "wait", "--ws", str(out), "--minutes", "10", "--text"],
                           capture_output=True, text=True, timeout=700, env=env, check=False)
    finally:
        if runwait.going(out):
            subprocess.run(["pkill", "-f", f"scripts/translate.sh {src} {out}"], check=False)
    assert w.stdout.startswith("state: stopped\n") and "FAILED: " in w.stdout and w.returncode == 1, w.stdout
    assert agent_trace(tmp_path)                                   # its agents were started, by tak
    assert not runwait.going(out) and not procs.marked(runloop.mark(out))
