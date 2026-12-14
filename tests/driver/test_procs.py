"""Clean up agent command groups throughout the driver's session when a run ends."""
from __future__ import annotations

import os
import subprocess
import sys
import textwrap
import time
from pathlib import Path

import pytest
from helpers.shell import fake_bin, lib_sh, watch_tak

from tak.core import proc
from tak.driver import journal, procs

# a session leader that starts a child in a process group of its own (as Claude Code starts a command), says its
# pid, and ends: the child is left, its parent is init, it is still in the leader's session
LEADER = textwrap.dedent("""
    import subprocess, sys
    c = subprocess.Popen(["sleep", "300"], process_group=0)
    print(c.pid, flush=True)
""")


def alive(pid: int) -> bool:
    return proc.alive(pid)


def gone(pid: int, wait: float = 10) -> bool:
    end = time.time() + wait
    while time.time() < end:
        if not alive(pid):
            return True
        time.sleep(0.1)
    return False


def test_a_child_in_a_group_of_its_own_is_stopped_by_its_session():
    lead = subprocess.Popen([sys.executable, "-c", LEADER], start_new_session=True, stdout=subprocess.PIPE, text=True)
    child = int(lead.stdout.readline())
    lead.wait()
    try:
        assert alive(child) and os.getpgid(child) != lead.pid and os.getsid(child) == lead.pid
        got = procs.sweep(sid=lead.pid, grace=2)
        assert [x["pid"] for x in got["killed"]] == [child] and "sleep" in got["killed"][0]["cmd"]
        assert gone(child)
    finally:
        if alive(child):
            os.kill(child, 9)


@pytest.mark.skipif(not Path("/proc").is_dir(), reason="marks are read in /proc")
def test_a_process_that_left_the_session_is_found_by_its_mark_and_no_other_is(tmp_path):
    def start(log):
        return subprocess.Popen(["sleep", "300"], start_new_session=True,
                                env={**os.environ, "TAK_DRIVER_LOG": str(log)})
    mine, other = start(tmp_path / "out.run1108-1.log"), start(tmp_path / "other.run1108-1.log")
    try:
        time.sleep(0.2)
        got = procs.sweep(marker=str(tmp_path / "out.run"), grace=2)
        assert [x["pid"] for x in got["killed"]] == [mine.pid] and got["marks_read"]
        mine.wait(timeout=10)
        assert other.poll() is None
    finally:
        for p in (mine, other):
            p.kill()
            p.wait()


def test_the_runner_stops_what_a_driver_run_left(ws, tmp_path):
    """scripts/lib.sh run_driver, with a `claude` that leaves a `sleep` behind and ends: after the run, nothing of it
    is left, and the log says what was stopped."""
    pidfile = tmp_path / "left.pid"
    bin_ = fake_bin(tmp_path, {"claude": f"#!/usr/bin/env python3\n{LEADER.replace('print(c.pid, flush=True)', '')}\n"
                                         f"open({str(pidfile)!r}, 'w').write(str(c.pid))\n", "tak": watch_tak()})
    r = subprocess.run(lib_sh(f'TAK={bin_}/tak; run_driver {ws.root} {tmp_path}/out.run1-1.log {tmp_path} -p x; '
                              'echo "WHY=$DRIVER_WHY"', strict=False, log="LOG: "),
                       capture_output=True, text=True, timeout=120, check=False,
                       env={**os.environ, "PATH": f"{bin_}:{os.environ['PATH']}"})
    left = int(pidfile.read_text())
    try:
        assert gone(left), r.stdout + r.stderr
        assert "LOG: stopped 1 processes left by the driver run: sleep 300" in r.stdout, r.stdout + r.stderr
    finally:
        if alive(left):
            os.kill(left, 9)


def test_a_headless_driver_may_not_schedule_a_wakeup(ws, tmp_path):
    """Disable scheduled wakeups in headless driver runs so the process ends when its turn ends."""
    argv, run_env, watch_argv = tmp_path / "argv.txt", tmp_path / "run.txt", tmp_path / "watch.txt"
    bin_ = fake_bin(tmp_path, {"claude": f"#!/usr/bin/env python3\nimport os, sys\nopen({str(argv)!r}, 'w').write("
                                         "'\\n'.join(sys.argv[1:]))\n"
                                         f"open({str(run_env)!r}, 'w').write(os.environ['TAK_DRIVER_RUN'])\n",
                               "tak": watch_tak(f'echo "$@" > {watch_argv}')})
    r = subprocess.run(lib_sh(f'TAK={bin_}/tak; run_driver {ws.root} {tmp_path}/out.run1-1.log {tmp_path} '
                              '"/translate x" --model m', strict=False, log="LOG: "),
                       capture_output=True, text=True, timeout=120, check=False,
                       env={**os.environ, "PATH": f"{bin_}:{os.environ['PATH']}"})
    got = argv.read_text().split("\n")
    assert got[:4] == ["-p", "/translate x", "--model", "m"], r.stdout + r.stderr
    deny = got[got.index("--disallowedTools") + 1].split(",")
    assert {"ScheduleWakeup", "CronCreate"} <= set(deny)
    # the watchdog watches only the workflows this driver run sends: its id is the driver's TAK_DRIVER_RUN
    assert run_env.read_text() == "out.run1-1" and "--run out.run1-1" in watch_argv.read_text()


def test_the_runner_asks_tak_once_how_the_driver_run_ended(ws, tmp_path):
    """Record an API outage, close the driver's workflow, and request a wait without counting an agent interruption."""
    import json

    from helpers.survive import to_plan_root

    from tak.driver import dispatch
    a = to_plan_root(ws)
    rec = dispatch.load(ws, a["label"])
    rec["driver"] = "out.run1-1"
    dispatch.save(ws, rec)
    lines = [{"type": "system", "subtype": "init", "session_id": "s1", "model": "claude-opus-5-5"},
             {"type": "result", "subtype": "success", "is_error": True, "api_error_status": 530, "total_cost_usd": 0.1,
              "result": "API Error: 530 tunnel error", "session_id": "s1"}]
    bin_ = fake_bin(tmp_path, {"claude": "#!/usr/bin/env bash\ncat <<'EOF'\n" + "\n".join(json.dumps(x) for x in lines)
                                         + "\nEOF\nexit 1\n", "tak": watch_tak()})
    r = subprocess.run(lib_sh(f'TAK={bin_}/tak; run_driver {ws.root} {tmp_path}/out.run1-1.log {tmp_path} -p x; '
                              'echo "WHY=$DRIVER_WHY"; echo "SAID=$(field \'d["wait"]\' <<< "$DRIVER_END")"',
                              strict=False, log="LOG: "),
                       capture_output=True, text=True, timeout=120, check=False,
                       env={**os.environ, "PATH": f"{bin_}:{os.environ['PATH']}"})
    assert "WHY=gateway_down" in r.stdout and "SAID=gateway_down" in r.stdout, r.stdout + r.stderr
    assert "marked interrupted" in r.stdout and "exit 1" in r.stdout, r.stdout
    assert ws.interrupts("plan", "ROOT") == 0 and dispatch.load(ws, a["label"])["reason"] == "gateway_down"
    assert [x["why"] for x in journal.runs(ws)] == ["gateway_down"]
