"""bin/pgrep (and its links pkill, pidwait): what an agent of a run finds under those names. The system's program,
but it never answers with the shell that asks: a loop that waits on `pgrep -f <words>` ends when the process it
waits for ends, and `pkill -f <words>` does not end the shell that typed it."""
import os
import shutil
import subprocess
import sys
import time

import pytest
from conftest import ROOT
from helpers.shell import fake_bin, lib_sh, watch_tak

BIN = ROOT / "bin"
REST = os.pathsep.join(p for p in os.environ["PATH"].split(os.pathsep) if p and os.path.realpath(p) != str(BIN))
SYSTEM = shutil.which("pgrep", path=REST)
KNOWS = bool(SYSTEM) and "--ignore-ancestors" in subprocess.run([SYSTEM, "--help"], capture_output=True, text=True,
                                                                check=False).stdout
needs_flag = pytest.mark.skipif(not KNOWS, reason="the system's pgrep has no --ignore-ancestors (or there is none)")
ENV = {**os.environ, "PATH": f"{BIN}{os.pathsep}{REST}"}


BASH = shutil.which("bash")


def sh(script: str, env: dict | None = None, timeout: float = 30) -> subprocess.CompletedProcess:
    """`script` as an agent's shell tool runs it: one `bash -c`, whose command line holds every word of it."""
    return subprocess.run([BASH, "-c", script], capture_output=True, text=True, timeout=timeout, check=False,
                          env=env or ENV)


def victim(words: str, seconds: float) -> subprocess.Popen:
    """A process whose command line holds `words`, alive for `seconds`."""
    return subprocess.Popen([sys.executable, "-c", f"import time; time.sleep({seconds})", words])


def stop(p: subprocess.Popen) -> None:
    p.kill()
    p.wait()


def test_the_three_names_are_one_file():
    assert os.access(BIN / "pgrep", os.X_OK)
    for name in ("pkill", "pidwait"):
        assert (BIN / name).is_symlink() and os.readlink(BIN / name) == "pgrep"


@needs_flag
@pytest.mark.parametrize("loop", [
    'while pgrep -f "{w}" > /dev/null 2>&1; do sleep 0.2; done',
    'until ! pgrep -f "{w}" > /dev/null; do sleep 0.2; done',
    'until ! kill -0 $(pgrep -f "{w}" | head -1) 2> /dev/null; do sleep 0.2; done',
    "timeout 20 bash -c 'sleep 0.3; while pgrep -f \"{w}\" > /dev/null 2>&1; do sleep 0.2; done'",
])
def test_a_wait_on_the_words_of_a_command_ends_when_the_command_does(loop):
    """The loops agents wrote (seen in the saved steps of runs). With the system's
    pgrep each of them finds the shell it runs in, and only the command's time limit ends it."""
    words = f"tak-wait-probe-{os.getpid()}-{time.time_ns()}"
    p = victim(words, 1.5)
    try:
        t0 = time.time()
        r = sh(loop.format(w=words) + "; echo rc=$?", timeout=15)
        took = time.time() - t0
        assert r.stdout == "rc=0\n" and 1.0 < took < 10, (r.stdout, r.stderr, took)
    finally:
        stop(p)


@needs_flag
def test_the_systems_own_pgrep_finds_the_shell_that_waits():
    """What the kit's file is for: the same loop on the system's program runs until its time limit, with nothing
    left to wait for."""
    words = f"tak-wait-probe-{os.getpid()}-{time.time_ns()}"
    r = sh(f"timeout 2 bash -c 'while pgrep -f \"{words}\" > /dev/null; do sleep 0.2; done'; echo rc=$?",
           env={**os.environ, "PATH": REST})
    assert r.stdout == "rc=124\n"


@needs_flag
def test_a_count_and_a_list_leave_out_the_shell_that_asks():
    words = f"tak-count-probe-{os.getpid()}-{time.time_ns()}"
    p = victim(words, 30)
    try:
        r = sh(f'pgrep -c -f "{words}"; pgrep -f "{words}"; pgrep -a -f "{words}" | wc -l')
        assert r.stdout.split() == ["1", str(p.pid), "1"], r.stdout + r.stderr
        assert sh(f'pgrep -f "{words}-nobody"; echo rc=$?').stdout == "rc=1\n"       # the system's exit code
    finally:
        stop(p)


@needs_flag
def test_pkill_ends_the_process_and_not_the_shell_that_asks():
    words = f"tak-kill-probe-{os.getpid()}-{time.time_ns()}"
    p = victim(words, 30)
    try:
        r = sh(f'pkill -f "{words}"; echo "rc=$? still here"')
        assert r.stdout == "rc=0 still here\n", r.stdout + r.stderr
        assert p.wait(timeout=10) != 0
    finally:
        stop(p)


def test_a_system_program_without_the_flag_runs_as_it_is(tmp_path):
    """An older procps, or BSD's pgrep (which leaves its ancestors out by itself): the arguments go through
    unchanged. A second checkout of the kit on the PATH is stepped over, not started. No such program at all: 127."""
    other = tmp_path / "other-kit" / "bin"
    other.mkdir(parents=True)
    shutil.copy(BIN / "pgrep", other / "pgrep")
    old = fake_bin(tmp_path, {"pgrep": '#!/bin/sh\ncase "$1" in --help) echo "usage: pgrep [-flvx] pattern";; '
                                       '*) echo "old pgrep: $*"; exit 3;; esac\n'})
    tools = tmp_path / "tools"          # what the file itself runs, and no pgrep or pkill
    tools.mkdir()
    for name in ("bash", "env", "basename", "dirname", "grep", "sh"):
        (tools / name).symlink_to(shutil.which(name))
    r = sh('pgrep -f "some words"; echo rc=$?', env={**os.environ, "PATH": f"{BIN}:{other}:{old}:{tools}"})
    assert r.stdout == "old pgrep: -f some words\nrc=3\n", r.stdout + r.stderr
    r = sh("pkill -f x; echo rc=$?", env={**os.environ, "PATH": f"{BIN}:{old}:{tools}"})
    assert r.stdout == "rc=127\n" and "pkill: not found on PATH" in r.stderr, r.stdout + r.stderr


def test_a_driver_finds_the_kits_folder_before_the_systems(ws, tmp_path):
    """scripts/lib.sh run_driver: the agents of a workflow have the driver's PATH, and Claude Code adds a plugin's
    bin/ at its end, behind the system's pgrep. The folder of the runner's `tak` goes first."""
    seen = tmp_path / "path.txt"
    for d in ("kit", "progs"):
        (tmp_path / d).mkdir()
    kit = fake_bin(tmp_path / "kit", {"tak": watch_tak()})
    progs = fake_bin(tmp_path / "progs", {"claude": f"#!/usr/bin/env python3\nimport os\nopen({str(seen)!r}, 'w')"
                                                    ".write(os.environ['PATH'])\n"})
    r = subprocess.run(lib_sh(f'TAK={kit}/tak; run_driver {ws.root} {tmp_path}/out.run1-1.log {tmp_path} -p x',
                              strict=False, log="LOG: "),
                       capture_output=True, text=True, timeout=120, check=False,
                       env={**os.environ, "PATH": f"{progs}:{REST}"})
    path = seen.read_text().split(os.pathsep)
    assert path[:2] == [str(kit), str(progs)], r.stdout + r.stderr
