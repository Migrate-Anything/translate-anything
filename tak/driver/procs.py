"""The processes a run leaves behind, found and stopped (`tak procs sweep`).

The runner (scripts/lib.sh, tak/cli/runloop.py) starts each driver run and each job with `setsid`: a session of its own, whose id is the
pid it started. An agent's shell command lives in that session, but not in its process group: Claude Code gives every
command a group of its own. Stopping the driver's process group alone does not stop these commands; cleanup must cover its session.

Two ways to find them, both exact, neither a guess from a name or a folder:
- `sid`: every process of that session (POSIX: os.getsid). After a driver run or a job, nothing of its session has
  any work left.
- `marker`: every process of this user whose environment holds TAK_DRIVER_LOG or TAK_AGENT_LOG starting with it
  (Linux only: /proc/<pid>/environ). The runner sets the first for the driver (its log's path), and every agent and
  command under it inherits it, even one that left the session (`setsid`, `nohup ... &`). The leftover above still
  had it. The second is set for an agent started as a process of its own (tak/driver/programs/harness.py: that agent's log's
  path), so the commands of one agent, of the agents of one folder, or of a whole run are found by one prefix. It is
  a variable of its own: TAK_DRIVER_LOG is also read as the driver's log (tak/driver/dispatch.py driver_agents), and
  an agent that had it set anew would take the driver's mark off all it starts. A process of the person's own (a
  shell open in the workspace) has neither, so it is never touched; a cwd in the workspace would have matched it.
Not covered: a process that cleared its environment and left the session; marks on a machine with no /proc."""

from __future__ import annotations

import os
import subprocess

from tak.core import proc
from tak.core.proc import PROC

VARS = (b"TAK_DRIVER_LOG=", b"TAK_AGENT_LOG=")


def _pids() -> list[int]:
    if PROC.is_dir():
        return [int(p.name) for p in PROC.iterdir() if p.name.isdigit()]
    out = subprocess.run(["ps", "-A", "-o", "pid="], capture_output=True, text=True, check=False).stdout
    return [int(x) for x in out.split() if x.isdigit()]


def in_session(sid: int) -> list[int]:
    out = []
    for pid in _pids():
        try:
            if os.getsid(pid) == sid:
                out.append(pid)
        except OSError:
            continue
    return out


def marked(prefix: str, keep: tuple[str, ...] | list[str] = ()) -> list[int] | None:
    """The processes of this user whose TAK_DRIVER_LOG or TAK_AGENT_LOG starts with `prefix`; None where there is no
    /proc. `keep`: marks that start with one of these are left out (the agents at work beside the phases, whose mark
    lies under the run's too: tak/driver/side.py)."""
    if not PROC.is_dir():
        return None
    want, uid, out = tuple(v + os.fsencode(prefix) for v in VARS), os.getuid(), []
    spare = tuple(v + os.fsencode(k) for v in VARS for k in keep)
    for pid in _pids():
        p = PROC / str(pid)
        try:
            if p.stat().st_uid != uid:
                continue
            env = (p / "environ").read_bytes()
        except OSError:
            continue
        vs = env.split(b"\0")
        if any(v.startswith(want) for v in vs) and not (spare and any(v.startswith(spare) for v in vs)):
            out.append(pid)
    return out


def cmdline(pid: int) -> str:
    try:
        return (PROC / str(pid) / "cmdline").read_bytes().replace(b"\0", b" ").decode(errors="replace").strip()
    except OSError:
        return subprocess.run(["ps", "-o", "args=", "-p", str(pid)], capture_output=True, text=True, check=False).stdout.strip()


def stop(pids: list[int], grace: float = 5) -> list[dict]:
    """SIGTERM, then SIGKILL after `grace` seconds for those still there. [{pid, cmd}] of the ones sent a signal."""
    cmds = {pid: cmdline(pid) for pid in pids}            # read before they go
    return [{"pid": pid, "cmd": cmds[pid][:300]} for pid in proc.terminate(pids, grace, then_kill=0)]


def sweep(sid: int | None = None, marker: str | None = None, grace: float = 5,
          keep: tuple[str, ...] | list[str] = ()) -> dict:
    """Stop what is left of a session and/or what carries a run's mark. {"killed": [{pid, cmd}], "marks_read": bool}
    (false: no /proc here, the marks were not looked for). `keep`: marks not to stop (`marked`)."""
    pids: set[int] = set()
    if sid:
        pids.update(in_session(sid))
    m = marked(marker, keep) if marker else []
    pids.update(m or [])
    pids -= proc.ancestors()      # this process and its parents: never swept (the runner calls the sweep)
    return {"killed": stop(sorted(pids), grace), "marks_read": m is not None}
