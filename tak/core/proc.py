"""The processes tak looks at and stops, written once: is a pid alive, which pids are this process's own line, stop
some with SIGTERM and then SIGKILL, the memory a tree of processes holds and the kernel's word on memory, the command
line and the environment that start a tak of this checkout, and the time stamp of a log line. Only the standard library: tak/core/util.py and every layer above it may use it.

Each caller keeps its own times (how long it waits after SIGTERM, whether it sends SIGKILL and waits after it).
"Alive" is one rule for all of them (`alive`)."""
from __future__ import annotations

import os
import re
import signal
import sys
import time
from pathlib import Path

PROC = Path("/proc")

def _signal(pid: int | None) -> bool:
    if not pid:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def alive(pid: int | None) -> bool:
    """The process is running: /proc says it is neither a zombie (Z: it has exited and waits only for its parent to
    read its exit, though a signal still reaches it) nor dead (X). Where /proc cannot be read (a machine with none,
    a pid it does not show), signal 0 tells. No pid (0, None) is alive."""
    if not pid:
        return False
    try:
        state = (PROC / str(pid) / "stat").read_text().rsplit(")", 1)[1].split()[0]
    except (OSError, IndexError):
        return _signal(pid)
    return state not in ("Z", "X")


def ancestors() -> set[int]:
    """This process and the ones above it (never to be stopped: tak, the driver, the shell that runs them)."""
    out, pid = {os.getpid()}, os.getppid()
    while pid > 1 and pid not in out:
        out.add(pid)
        try:
            pid = int((PROC / str(pid) / "stat").read_text().rsplit(")", 1)[1].split()[1])
        except (OSError, IndexError, ValueError):
            break
    return out


def _send(pid: int, sig: int, group: bool) -> bool:
    try:
        if group:
            os.killpg(os.getpgid(pid), sig)
        else:
            os.kill(pid, sig)
    except (ProcessLookupError, PermissionError):
        return False
    return True


def _gone(pids: list[int], secs: float) -> bool:
    """Wait up to secs (asking every 0.1 s) until none of pids is alive; True when none is."""
    end = time.monotonic() + secs
    while any(alive(p) for p in pids):
        if time.monotonic() >= end:
            return False
        time.sleep(0.1)
    return True


def terminate(pids: list[int], grace: float, *, group: bool = False, then_kill: float | None = 1.0) -> list[int]:
    """SIGTERM to each pid (`group`: to the process group it is in, and it is the one watched), wait up to `grace`
    seconds while one is alive, then SIGKILL the ones still alive and wait up to `then_kill` seconds more (0: no
    wait; None: no SIGKILL). A pid gone, or not this user's, is passed over. The pids the SIGTERM reached."""
    hit = [p for p in pids if _send(p, signal.SIGTERM, group)]
    if then_kill is not None and not _gone(hit, grace):
        left = [p for p in hit if alive(p)]
        for p in left:
            _send(p, signal.SIGKILL, group)
        _gone(left, then_kill)
    elif then_kill is None:
        _gone(hit, grace)
    return hit


# What a test case's programs take of the machine's memory (util.run_proc watches a case by it), and the kernel's
# own word when the machine ran out of it.
PAGE = os.sysconf("SC_PAGE_SIZE") if hasattr(os, "sysconf") else 4096
OOM_FIRST = "1000"        # oom_score_adj: the first the kernel kills when the machine runs out of memory


def _children(pid: int) -> list[int]:
    out = []
    try:
        for t in (PROC / str(pid) / "task").iterdir():
            try:
                out += [int(c) for c in (t / "children").read_text().split()]
            except (OSError, ValueError):
                pass
    except OSError:
        pass
    return out


def tree(pid: int) -> list[int]:
    """pid and every process below it that /proc shows (a process whose parent ended is no longer below it)."""
    out, todo = [], [pid]
    while todo:
        p = todo.pop()
        if p not in out:
            out.append(p)
            todo += _children(p)
    return out


def own_memory(pid: int) -> int:
    """Bytes of memory the process holds that are its own: resident pages less the ones shared with others (a
    library's code, a file mapped by many), so a tree of processes does not count a library once per process. 0
    when /proc cannot tell (the process is gone, no /proc)."""
    try:
        f = (PROC / str(pid) / "statm").read_text().split()
        return max(0, int(f[1]) - int(f[2])) * PAGE
    except (OSError, IndexError, ValueError):
        return 0


def tree_memory(pids: list[int]) -> int:
    """own_memory summed over the processes."""
    return sum(own_memory(p) for p in pids)


def oom_first(pid: int) -> bool:
    """Make the kernel kill this process first when the machine runs out of memory (a process it starts later
    inherits it); False when it could not (gone, no /proc). Raising one's own child's score needs no privilege."""
    try:
        (PROC / str(pid) / "oom_score_adj").write_text(OOM_FIRST)
        return True
    except OSError:
        return False


def oom_kills() -> int | None:
    """How many processes the kernel has killed for want of memory since the machine started (/proc/vmstat
    oom_kill); None when it does not say."""
    try:
        for line in (PROC / "vmstat").read_text().splitlines():
            if line.startswith("oom_kill "):
                return int(line.split()[1])
    except (OSError, ValueError):
        pass
    return None


def mem_total() -> int | None:
    """The machine's memory in bytes (/proc/meminfo MemTotal); None when it does not say."""
    try:
        for line in (PROC / "meminfo").read_text().splitlines():
            if line.startswith("MemTotal:"):
                return int(line.split()[1]) * 1024
    except (OSError, ValueError, IndexError):
        pass
    return None


def tak_argv(*args: str) -> list[str]:
    """The command line of a tak of this checkout. -P as bin/tak: this checkout's tak, not a `tak` in the current
    folder; a flag, so the repo's commands a step runs keep their own folder on the import path. Started with
    `tak_env` as its environment: that is what puts this checkout on the import path."""
    return [sys.executable, "-P", "-m", "tak", *args]


ROOT = Path(__file__).resolve().parents[2]      # the checkout whose tak this process runs


def tak_env(base: dict | None = None) -> dict:
    """The environment a tak of this checkout is started in (with `tak_argv`): `base` (default: this process's
    environment) with this checkout first on PYTHONPATH and what was there after it. With -P that variable is the
    only way Python finds the package (the kit is not installed in its Python), and it is not tak's to keep: the
    run's book of installed tools is put on this process's environment (tak/run/env.py `apply`) and sets a variable
    whole. A run stopped there: an installer's answer set PYTHONPATH to the folder of the package it installed, and
    every tak started after it ended at once with "No module named tak". The checkout is moved to the front, not
    only added when missing: a value an agent composed may hold another checkout before it. The started tak puts
    the book on its own environment again, so the commands it runs see the agent's folders as before.
    The checkout is where this file is, not TAK_PLUGIN_ROOT (a copy of the package run with the kit's profiles
    starts the copy again); nothing else is set (bin/tak sets TAK_PLUGIN_ROOT, which a child inherits when it is
    there).
    Not covered: a variable that keeps the interpreter itself from starting (PYTHONHOME, a library path), and a
    package in a folder after the checkout that carries the name of one tak imports from its own Python."""
    out = dict(os.environ if base is None else base)
    root = str(ROOT)
    rest = [p for p in out.get("PYTHONPATH", "").split(os.pathsep) if p and p != root]
    out["PYTHONPATH"] = os.pathsep.join([root, *rest])
    return out


# The time stamp that starts a line of tak's logs, in the machine's time; scripts/lib.sh `log` writes the same one.
STAMP = re.compile(r"^\[\d\d-\d\d \d\d:\d\d:\d\d\] ")


def stamp() -> str:
    """`[11-26 21:54:37]`, the time now as STAMP reads it."""
    return time.strftime("[%m-%d %H:%M:%S]")
