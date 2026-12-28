"""A measure an agent starts runs in a process of its own, and the command waits for it (tak/cli/measurewait.py)."""

import json
import os
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest
from helpers.fixloop import RIGHT, calc, loop
from helpers.flow import tak

from tak.cli import measurewait
from tak.core import proc
from tak.core.util import now, read_json, write_json
from tak.testing import rounds

# Holds the lock as a worker does (the open file handed down), until its stdin closes; then writes the round's end,
# whole and at once as a worker does: a command that waits may read the record at any moment.
HOLDER = ("import fcntl, json, os, sys\n"
          "fh = open(sys.argv[1], 'a'); fcntl.flock(fh, fcntl.LOCK_EX); print('held', flush=True)\n"
          "end = sys.stdin.read().strip()\n"
          "if end:\n"
          "    rec = json.load(open(sys.argv[2])); rec.update(json.loads(end))\n"
          "    with open(sys.argv[2] + '.new', 'w') as f:\n        json.dump(rec, f)\n"
          "    os.replace(sys.argv[2] + '.new', sys.argv[2])\n")


@pytest.fixture
def root(ws, monkeypatch):
    """A workspace whose round 0 is measured (by the run's job), with one failing case; commands wait 60 s."""
    r = loop(ws)
    assert tak("check", "run", "0", "--here", "--ws", r) == 0        # a job measures in its own process
    assert not (ws.tak / "measure").exists()
    monkeypatch.setenv("TAK_MEASURE_WAIT_S", "60")
    return r


def holder(ws, n, name="check"):
    """A measure of round n "running": its record, and a process that holds the lock."""
    (ws.tak / "measure").mkdir(parents=True, exist_ok=True)
    write_json(measurewait.record_path(ws, name, n), {"name": name, "round": n, "started": now()})
    p = subprocess.Popen([sys.executable, "-c", HOLDER, str(ws.tak / "measure" / "lock"),
                          str(measurewait.record_path(ws, name, n))], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                         text=True)
    assert p.stdout.readline().strip() == "held"
    return p


def out_of(capsys) -> dict:
    return json.loads(capsys.readouterr().out)


def test_the_measure_runs_in_a_process_of_its_own_and_the_command_prints_what_it_printed(ws, root, capsys):
    calc(ws, RIGHT)
    capsys.readouterr()
    assert tak("check", "run", "1", "--ws", root) == 0
    out = out_of(capsys)
    assert out["round"] == 1 and out["difftest"]["mismatches"] == 0
    rec = read_json(measurewait.record_path(ws, "check", 1))
    assert rec["pid"] != os.getpid() and rec["exit"] == 0 and rec["out"] == out
    assert rounds.numbers(ws) == [0, 1]
    assert tak("check", "run", "1", "--ws", root) == 0 and out_of(capsys) == out     # the same number: read back
    assert tak("check", "run", "0", "--ws", root) == 0 and out_of(capsys)["round"] == 0   # a job's round: read too


def test_a_stretch_passes_and_the_command_says_running_then_the_next_one_gets_the_result(ws, root, capsys, monkeypatch):
    h = holder(ws, 1)
    monkeypatch.setenv("TAK_MEASURE_WAIT_S", "1")
    capsys.readouterr()
    assert tak("check", "run", "1", "--ws", root) == 0
    out = out_of(capsys)
    assert out["running"] is True and out["round"] == 1 and out["parts_done"] == []
    assert f"tak check run 1 --ws {root}" in out["then"]
    assert tak("check", "run", "2", "--ws", root) == 2               # only one measure at a time
    assert "round 1 (since " in out_of(capsys)["error"]
    assert tak("check", "failing", "0", "--ws", root) == 0           # what a round left is read meanwhile
    capsys.readouterr()
    h.communicate(json.dumps({"ended": now(), "exit": 0, "out": {"round": 1, "it": "ended"}}))
    assert tak("check", "run", "1", "--ws", root) == 0 and out_of(capsys) == {"round": 1, "it": "ended"}


def test_a_command_stopped_while_it_waits_leaves_the_measure_running(ws, root):
    h = holder(ws, 1)
    w = subprocess.Popen(proc.tak_argv("check", "run", "1", "--ws", str(root)), env=proc.tak_env(),
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, start_new_session=True)
    time.sleep(1.5)
    os.killpg(w.pid, signal.SIGTERM)                                # as an agent program stops a command
    said = w.communicate(timeout=20)[0]
    assert w.returncode == 128 + signal.SIGTERM and h.poll() is None
    assert "goes on in a process of its own" in said and "nothing of this command is recorded" not in said
    assert f"tak check run 1 --ws {root}" in said
    h.communicate("")


def test_a_measure_that_died_is_said_and_its_number_is_used(ws, root, capsys):
    h = holder(ws, 1)
    h.communicate("")                                                # gone, and no end written
    capsys.readouterr()
    for _ in range(2):
        assert tak("check", "run", "1", "--ws", root) == 2
        out = out_of(capsys)
        assert "stopped before its end" in out["error"] and "measure a new round number" in out["error"]
    calc(ws, RIGHT)
    assert tak("check", "run", "2", "--ws", root) == 0 and out_of(capsys)["round"] == 2
    assert rounds.numbers(ws) == [0, 2]


def test_the_worker_is_no_child_of_the_command_and_holds_the_lock_while_it_lives(ws, root, monkeypatch, tmp_path):
    at = tmp_path / "pid"                                            # a worker that lasts, and says its pid
    code = f"import os, time; open({str(at)!r}, 'w').write(str(os.getpid())); time.sleep(60)"
    monkeypatch.setattr(measurewait.proc, "tak_argv", lambda *a: [sys.executable, "-c", code, *a])
    lock = measurewait._lock(ws)
    measurewait._start(ws, "check", 5, ["check", "run", "5"], lock)
    lock.close()
    t0 = time.monotonic()
    while not (at.exists() and at.read_text()) and time.monotonic() - t0 < 20:
        time.sleep(0.1)
    pid = int(at.read_text())
    assert pid and proc.alive(pid)
    try:
        status = Path(f"/proc/{pid}/status").read_text().splitlines()
        assert int(next(x for x in status if x.startswith("PPid:")).split()[1]) != os.getpid()
        assert os.getsid(pid) != os.getsid(0)
        assert measurewait._lock(ws) is None
    finally:
        os.kill(pid, signal.SIGKILL)
    t0 = time.monotonic()
    while not (lk := measurewait._lock(ws)) and time.monotonic() - t0 < 10:
        time.sleep(0.1)
    assert lk
    lk.close()


def test_a_worker_that_wrote_its_end_and_did_not_exit_yet_refuses_no_other_round(ws, root):
    """It holds the lock until it is gone: the next command takes the lock then."""
    p = holder(ws, 1)
    rec = measurewait.record_path(ws, "check", 1)
    write_json(rec, read_json(rec) | {"ended": now(), "exit": 0, "out": {"round": 1}})
    threading.Timer(1, lambda: p.communicate("{}\n")).start()
    assert tak("check", "run", "0", "--ws", root) == 0
