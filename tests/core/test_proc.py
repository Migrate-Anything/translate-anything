"""Commands tak runs are in process groups of their own (util.run_proc): a signal a test sends to its whole group
stays there, a timeout kills the whole group, a test case's leftovers die with it, and a stopped tak stops them."""

import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest
from conftest import ROOT

from tak.core.util import run_proc


def alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    # a zombie (dead, its parent not told yet) is gone for us, and so is one that went between the two looks (its
    # /proc entry is no longer there to read); a machine with no /proc has only the signal's word
    try:
        with open(f"/proc/{pid}/stat") as f:
            return f.read().split(")")[-1].split()[0] != "Z"
    except (FileNotFoundError, ProcessLookupError):
        return not os.path.isdir("/proc")


def gone(pid: int, within: float = 5) -> bool:
    end = time.time() + within
    while time.time() < end:
        if not alive(pid):
            return True
        time.sleep(0.05)
    return False


def test_a_signal_to_the_whole_group_stays_in_the_case():
    """Isolate group-directed signals in a child process group so they cannot terminate tak."""
    code = ("from tak.testing import kept; import os\n"
            "r = kept.run_entry({'id': 'c', 'cmd': 'kill -USR2 0; echo still', 'check': 'same'}, '.', dict(os.environ))\n"
            "print(r['c']['stdout'].strip(), r['c']['exit_code'])\n")
    p = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, start_new_session=True,
                       env={**os.environ, "PYTHONPATH": str(ROOT)}, timeout=60, check=False)
    assert p.returncode == 0, (p.returncode, p.stderr)
    assert p.stdout.split()[-1] == "-12"            # the case's own sh died of it; tak did not


def test_a_timeout_kills_the_whole_group(tmp_path):
    t0 = time.time()
    with pytest.raises(subprocess.TimeoutExpired):
        run_proc(["sh", "-c", "sleep 300 & echo $! > pid; wait"], cwd=tmp_path, timeout=1)
    assert time.time() - t0 < 30                        # (killing only the sh waited for the sleep: 300 s)
    assert gone(int((tmp_path / "pid").read_text()))    # not only the sh: the sleep it started too


def test_a_test_case_leaves_nothing_running(tmp_path):
    """A case that starts a server and ends (php-fpm's master, left an orphan when its case died): reap kills what
    is left in its group. A build's leftovers stay (a build daemon on purpose)."""
    cmd = ["sh", "-c", "sleep 300 > /dev/null 2>&1 & echo $!"]
    r = run_proc(cmd, cwd=tmp_path, timeout=10, reap=True)
    assert r.returncode == 0 and gone(int(r.stdout))
    r = run_proc(cmd, cwd=tmp_path, timeout=10)
    try:
        assert alive(int(r.stdout))
    finally:
        os.kill(int(r.stdout), signal.SIGKILL)


def test_a_stopped_tak_stops_the_commands_it_runs(tmp_path):
    """The runner script stops a job with SIGTERM to the job's group; the commands are in groups of their own now,
    so tak's signal handler stops them."""
    code = ("import signal; from tak.cli import _on_signal; from tak.core.util import run_proc\n"
            "signal.signal(signal.SIGTERM, _on_signal)\n"
            "run_proc(['sh', '-c', 'echo $$ > pid; sleep 300'])\n")
    p = subprocess.Popen([sys.executable, "-c", code], cwd=tmp_path, env={**os.environ, "PYTHONPATH": str(ROOT)})
    pid = tmp_path / "pid"
    end = time.time() + 20
    while not (pid.exists() and pid.read_text().strip()) and time.time() < end:
        time.sleep(0.05)
    sh = int(pid.read_text())
    assert alive(sh)
    p.send_signal(signal.SIGTERM)
    assert p.wait(timeout=20) == 128 + signal.SIGTERM
    assert gone(sh)


def test_a_case_that_prints_without_end_is_stopped_at_its_output_cap():
    """Stop a case and its process group when output exceeds its cap; discard the capped output."""
    from tak.core.util import OutputCapped
    t0 = time.monotonic()
    with pytest.raises(OutputCapped) as e:
        run_proc(["sh", "-c", "yes"], timeout=30, reap=True, raw=True, max_output=1 << 20)
    assert time.monotonic() - t0 < 10
    assert isinstance(e.value, subprocess.TimeoutExpired)            # every caller's "did not end" path takes it
    assert "1048576 bytes" in str(e.value) and e.value.output is None


def test_a_case_under_its_cap_keeps_its_bytes_input_and_timeout():
    big = run_proc(["sh", "-c", "head -c 3000000 /dev/zero; echo err >&2"], timeout=30, reap=True, raw=True,
                   max_output=4 << 20)
    assert len(big.stdout) == 3000000 and big.stderr == "err\n" and big.returncode == 0
    from tak.core import octets
    echo = run_proc(["cat"], input=octets.decode(b"a\x80b\r\n"), timeout=30, reap=True, raw=True)
    assert octets.encode(echo.stdout) == b"a\x80b\r\n"                # byte for byte, as before
    with pytest.raises(subprocess.TimeoutExpired) as e:
        run_proc(["sh", "-c", "echo part; sleep 30"], timeout=1, reap=True, raw=True)
    assert e.value.output == "part\n"


def test_a_difftest_run_over_its_cap_is_a_run_that_did_not_end(tmp_path):
    from tak.testing import answers
    from tak.testing.diff import difftest
    prog = tmp_path / "endless"
    prog.write_text("#!/bin/sh\nyes deflate\n")
    prog.chmod(0o755)
    r = difftest.exec_case(prog, {"args": [], "timeout": 30}, max_output=1 << 20)
    assert r["exit_code"] == "output_cap" and answers.no_run(r)
    assert "prints without end" in r["stderr"] and r["stdout"] == ""


# Memory: a case's tree of processes is watched (util.MEM_POLL) and stopped over its cap. `b"x" * n` makes n bytes
# the program's own at once (a zeroed bytearray would not be resident until written).
HOG = "import time; b = b'x' * ({mb} << 20); print('held', flush=True); time.sleep({sleep})"
needs_proc = pytest.mark.skipif(not os.path.isdir("/proc/self/task"), reason="the memory cap reads /proc")


@pytest.fixture
def fast_poll(monkeypatch):
    from tak.core import util
    monkeypatch.setattr(util, "MEM_POLL", 0.02)


@needs_proc
def test_a_case_over_its_memory_cap_is_stopped_with_its_whole_group(fast_poll, tmp_path):
    from tak.core.util import MemoryCapped
    pidf = tmp_path / "pid"
    t0 = time.monotonic()
    with pytest.raises(MemoryCapped) as e:
        run_proc([sys.executable, "-c", f"import os; open({str(pidf)!r}, 'w').write(str(os.getpid())); "
                  + HOG.format(mb=300, sleep=30)], timeout=30, reap=True, raw=True, max_memory=100 << 20)
    assert time.monotonic() - t0 < 10
    assert isinstance(e.value, subprocess.TimeoutExpired)           # every caller's "did not end" path takes it
    assert "100 MiB" in str(e.value) and "tests.case_memory" in str(e.value)
    assert gone(int(pidf.read_text()))


@needs_proc
def test_a_case_under_its_memory_cap_gives_its_answer(fast_poll):
    r = run_proc([sys.executable, "-c", HOG.format(mb=20, sleep=0.3)], timeout=30, reap=True, raw=True,
                 max_memory=200 << 20)
    assert r.returncode == 0 and r.stdout == "held\n"


@needs_proc
def test_the_memory_of_a_case_is_its_whole_tree_and_is_watched_after_its_streams_close(fast_poll, tmp_path):
    from tak.core.util import run_case
    child = run_case(["sh", "-c", f"{sys.executable} -c \"{HOG.format(mb=300, sleep=30)}\"; echo after"],
                     cwd=tmp_path, timeout=30, max_memory=100 << 20)
    assert child["exit_code"] == "mem_cap" and child["stdout"] == ""
    # a program that closes its stdout and stderr, then allocates: the wait for its exit is watched too
    closed = run_case([sys.executable, "-c", "import os; os.close(1); os.close(2); " + HOG.format(mb=300, sleep=30)],
                      cwd=tmp_path, timeout=30, max_memory=100 << 20)
    assert closed["exit_code"] == "mem_cap"


@needs_proc
def test_no_memory_cap_lets_a_big_case_end(fast_poll):
    r = run_proc([sys.executable, "-c", HOG.format(mb=150, sleep=0.2)], timeout=30, reap=True, raw=True,
                 max_memory=0)
    assert r.returncode == 0


@needs_proc
def test_a_difftest_run_over_its_memory_cap_is_a_run_that_did_not_end(fast_poll, tmp_path, monkeypatch):
    from tak.core import util
    from tak.testing import answers
    from tak.testing.diff import difftest
    monkeypatch.setattr(util, "_CASE_MEMORY", 100 << 20)             # as the config sets it (ws_of)
    monkeypatch.delenv(util.CASE_MEMORY_ENV, raising=False)
    prog = tmp_path / "hog"
    prog.write_text(f"#!{sys.executable}\n" + HOG.format(mb=300, sleep=30) + "\n")
    prog.chmod(0o755)
    r = difftest.exec_case(prog, {"args": [], "timeout": 30, "expect_files": ["out.txt"]})
    assert r["exit_code"] == "mem_cap" and answers.no_run(r)
    assert "MiB" in r["stderr"] and r["stdout"] == "" and r["file:out.txt"] is None


@needs_proc
def test_a_case_killed_while_the_kernel_killed_for_memory_did_not_end(monkeypatch, tmp_path):
    from tak.core import proc, util
    counts = iter([4, 5])
    monkeypatch.setattr(proc, "oom_kills", lambda: next(counts))
    r = util.run_case(["sh", "-c", "kill -9 $$"], cwd=tmp_path, timeout=30)
    assert r["exit_code"] == "mem_cap" and "kernel" in r["stderr"]
    monkeypatch.setattr(proc, "oom_kills", lambda: 4)                 # no kill of the kernel's: the case's own end
    assert util.run_case(["sh", "-c", "kill -9 $$"], cwd=tmp_path, timeout=30)["exit_code"] == -signal.SIGKILL


@needs_proc
def test_a_case_and_its_children_are_the_kernels_first_pick_and_tak_is_not(fast_poll, tmp_path):
    from tak.core.util import run_case
    # tak marks the case's process right after it starts, so the case reads its score after a pause: its first
    # instant may still have the score it was born with (a runner whose own score is not 0 shows it)
    r = run_case(["sh", "-c", "sleep 0.3; cat /proc/self/oom_score_adj; sleep 0.3; sh -c 'cat /proc/self/oom_score_adj'"],
                 cwd=tmp_path, timeout=30)
    assert r["stdout"] == "1000\n1000\n"
    mine = Path("/proc/self/oom_score_adj").read_text()
    assert run_proc(["cat", "/proc/self/oom_score_adj"], timeout=30).stdout == mine     # a build: as tak is


def test_the_cap_of_a_case_comes_from_the_env_the_config_or_the_machine(monkeypatch, tmp_path):
    from types import SimpleNamespace

    from tak.core import proc, util
    from tak.run import config, sandbox
    assert [util.size_bytes(v) for v in ("2G", "512M", "512MiB", "1gb", "64k", 1000, 0, " 3 G ")] == \
        [2 << 30, 512 << 20, 512 << 20, 1 << 30, 64 << 10, 1000, 0, 3 << 30]
    assert [util.size_bytes(v) for v in ("auto", "", "-1", -1, True, 1.5, "2X")] == [None] * 7
    monkeypatch.setattr(proc, "PROC", tmp_path)
    (tmp_path / "meminfo").write_text("MemTotal:       32000000 kB\nMemFree: 1 kB\n")
    ws = SimpleNamespace(config={"tests": {"jobs": 2, "case_memory": "auto"}})
    assert sandbox.case_memory(ws) == 32000000 * 1024 // 2 // 2                 # half the machine, by the jobs
    ws.config["tests"]["jobs"] = 64
    assert sandbox.case_memory(ws) == util.CASE_MEMORY_FLOOR                     # never under the floor
    (tmp_path / "meminfo").unlink()
    ws.config["tests"]["jobs"] = 1
    assert sandbox.case_memory(ws) == util.CASE_MEMORY_FLOOR                     # the machine does not say
    for v, n in (("512M", 512 << 20), (123456, 123456), (0, 0)):
        ws.config["tests"]["case_memory"] = v
        assert sandbox.case_memory(ws) == n
    assert config.value_error({"tests": {"case_memory": "lots"}}).startswith("tests.case_memory")
    assert config.value_error({"tests": {"case_memory": "4G"}}) is None
    assert config.value_error({"tests": {"case_memory": "auto"}}) is None
    monkeypatch.setattr(util, "_CASE_MEMORY", 7 << 20)
    monkeypatch.delenv(util.CASE_MEMORY_ENV, raising=False)
    assert util.case_memory() == 7 << 20
    monkeypatch.setenv(util.CASE_MEMORY_ENV, "9M")
    assert util.case_memory() == 9 << 20                                         # the env beats the config


def test_a_command_on_a_workspace_takes_its_case_memory(ws, monkeypatch):
    import argparse

    from tak import cli
    from tak.core import util
    monkeypatch.setattr(util, "_CASE_MEMORY", None)
    monkeypatch.delenv(util.CASE_MEMORY_ENV, raising=False)
    ws.state.setdefault("config", {}).setdefault("tests", {})["case_memory"] = "300M"
    ws.save()
    cli.ws_of(argparse.Namespace(ws=str(ws.root)))
    assert util.case_memory() == 300 << 20


def test_the_launcher_runs_its_own_kit_from_any_folder(tmp_path):
    """bin/tak runs the tak of its own checkout even from a folder that holds another `tak` package (a run started
    from another kit's checkout once ran that one's code in its jobs: `python -m` puts the current folder first)."""
    import subprocess

    from conftest import ROOT
    (tmp_path / "tak").mkdir()
    (tmp_path / "tak" / "__init__.py").write_text("raise SystemExit('the wrong tak')\n")
    (tmp_path / "tak" / "__main__.py").write_text("raise SystemExit('the wrong tak')\n")
    r = subprocess.run([str(ROOT / "bin" / "tak"), "--help"], cwd=tmp_path, capture_output=True, text=True,
                       check=False)
    assert "the wrong tak" not in r.stdout + r.stderr and r.returncode == 0, r.stderr[-400:]


def test_the_launcher_leaves_the_commands_tak_runs_their_own_folder(tmp_path):
    """bin/tak keeps the current folder off tak's import path with the flag -P, not PYTHONSAFEPATH=1: the variable
    reached every command tak runs, and a kept suite's `python -m pytest` no longer found the package in its folder."""
    import os
    import subprocess

    from conftest import ROOT
    fake = tmp_path / "python"
    fake.write_text('#!/bin/sh\necho "args: $*"\necho "PYTHONSAFEPATH=${PYTHONSAFEPATH-unset}"\n')
    fake.chmod(0o755)
    env = {k: v for k, v in os.environ.items() if k != "PYTHONSAFEPATH"} | {"TAK_PYTHON": str(fake)}
    r = subprocess.run([str(ROOT / "bin" / "tak"), "status"], cwd=tmp_path, capture_output=True, text=True, env=env,
                       check=False)
    assert "args: -P -m tak status" in r.stdout and "PYTHONSAFEPATH=unset" in r.stdout, r.stdout + r.stderr
