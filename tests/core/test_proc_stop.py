"""tak/core/proc.py: the one rule of "alive" (a zombie is not), the SIGTERM-then-SIGKILL stop with the caller's
times, the command line of a child tak and the log stamp."""

import os
import subprocess
import sys
import time

import pytest

from tak.core import proc

needs_proc = pytest.mark.skipif(not proc.PROC.is_dir(), reason="the states are read from /proc")


def _until(f, secs=10.0):
    end = time.monotonic() + secs
    while time.monotonic() < end:
        if f():
            return True
        time.sleep(0.05)
    return False


@needs_proc
def test_a_zombie_is_not_alive():
    """A process that has exited and waits only for its parent to read its exit runs nothing: it is gone, though a
    signal still reaches it."""
    p = subprocess.Popen(["true"])
    try:
        assert _until(lambda: not proc.alive(p.pid))               # exited, not reaped: a zombie
        os.kill(p.pid, 0)                                           # signal 0 still reaches it
    finally:
        p.wait()
    assert not proc.alive(p.pid)
    assert not any(proc.alive(x) for x in (0, None))


def test_where_proc_cannot_be_read_signal_0_tells(monkeypatch, tmp_path):
    """No /proc on the machine (or a pid's folder that cannot be read): the process is alive when a signal reaches
    it."""
    monkeypatch.setattr(proc, "PROC", tmp_path / "no-proc")
    assert proc.alive(os.getpid())
    p = subprocess.Popen(["true"])
    p.wait()
    assert not proc.alive(p.pid)


@needs_proc
def test_terminate_waits_then_kills_or_not_as_the_caller_says():
    p = subprocess.Popen(["sh", "-c", "trap '' TERM; sleep 30"], start_new_session=True)
    try:
        time.sleep(0.3)                                             # the trap is set
        assert proc.terminate([p.pid], 0.3, group=True, then_kill=None) == [p.pid]
        assert proc.alive(p.pid)                                    # SIGTERM only, and it is ignored
        t0 = time.monotonic()
        assert proc.terminate([p.pid], 0.2, then_kill=5) == [p.pid]
        assert time.monotonic() - t0 < 4 and not proc.alive(p.pid)
    finally:
        p.kill()
        p.wait()
    assert proc.terminate([p.pid], 1) == []                         # gone: not reached


def test_ancestors_hold_this_process_and_its_parent():
    assert {os.getpid(), os.getppid()} <= proc.ancestors() or os.getppid() <= 1


def test_tak_argv_and_stamp():
    assert proc.tak_argv("job", "run") == [sys.executable, "-P", "-m", "tak", "job", "run"]


def test_a_child_tak_has_this_checkout_first_on_its_import_path(monkeypatch):
    """`python -P -m tak` finds the package through PYTHONPATH alone, and a run's book of installed tools may set
    that variable whole (tak/run/env.py): every start of a child tak puts this checkout first again, whatever is
    there."""
    root, sep = str(proc.ROOT), os.pathsep
    assert (proc.ROOT / "tak" / "core" / "proc.py").samefile(proc.__file__)
    assert proc.tak_env({})["PYTHONPATH"] == root
    assert proc.tak_env({"PYTHONPATH": ""})["PYTHONPATH"] == root
    assert proc.tak_env({"PYTHONPATH": f"/a{sep}/b"})["PYTHONPATH"] == f"{root}{sep}/a{sep}/b"
    # moved to the front, not only added when missing: a value an agent composed may hold another checkout first
    assert proc.tak_env({"PYTHONPATH": f"/other-kit{sep}{root}{sep}/b"})["PYTHONPATH"] == f"{root}{sep}/other-kit{sep}/b"
    base = {"PYTHONPATH": "/a", "HOME": "/h"}
    assert proc.tak_env(base) == {"PYTHONPATH": f"{root}{sep}/a", "HOME": "/h"}       # nothing else set or lost
    assert base == {"PYTHONPATH": "/a", "HOME": "/h"}                                # the caller's is not changed
    monkeypatch.setenv("PYTHONPATH", "/x")
    monkeypatch.setenv("TAK_TEST_KEPT", "1")
    assert proc.tak_env()["PYTHONPATH"] == f"{root}{sep}/x" and proc.tak_env()["TAK_TEST_KEPT"] == "1"
    assert os.environ["PYTHONPATH"] == "/x"


def test_every_start_of_a_child_tak_sets_its_import_path():
    """A file of the kit that builds the command line of a child tak also gives it `tak_env`: a start that only
    inherits the environment dies with "No module named tak" once a book has set PYTHONPATH."""
    users = [p for p in sorted((proc.ROOT / "tak").rglob("*.py"))
             if "tak_argv(" in p.read_text() and p.name != "proc.py"]
    assert len(users) >= 3, users
    for p in users:
        text = p.read_text()
        assert text.count("tak_env(") >= text.count("tak_argv("), p
    watch = (proc.ROOT / "tak" / "driver" / "watch.py").read_text()        # it starts itself again, by exec
    assert "os.execve(" in watch and "proc.tak_env()" in watch and "os.execv(" not in watch
    assert proc.STAMP.match(proc.stamp() + " a line")
