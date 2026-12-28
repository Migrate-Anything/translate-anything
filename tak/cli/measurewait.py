"""A measure an agent starts runs in a process of its own; the agent's command only waits for it.

The agent that owns a fix loop measures a round with one command (`tak check run <n>`, `tak integrate run <n>`, `tak
wire check --round <n>`). How long a measure takes is the repo's (seconds to hours), and how long one shell command of
an agent may run is its program's (a ceiling the program sets, or a wait its shell tool gives up on): the two have
nothing to do with each other. A measure that runs inside the command dies with it, so one longer than the ceiling
can never end: each try is cut at the ceiling, nothing of it is recorded, and the agent starts it again.

So the command starts the measure as a worker, the same command with `--worker`, in a session of its own and with no
parent left (started by a process that ends at once: a program that stops a command by its process group, or by the
tree of its children, does not reach it), and waits:
- the worker ended: what the measure printed, and its exit code, as if it had run here;
- a stretch passed (`TAK_MEASURE_WAIT_S` seconds, WAIT by default): `{"running": true, ...}`, exit 0, and the same
  command again waits on;
- the command is stopped by a signal while it waits: the worker goes on, and the stop's words say so.
A stretch is shorter than the ceilings of the agent programs (an hour on the one that has it set) and than an hour of
prompt cache, so a wait ends by itself before either cuts it; a command cut anyway loses nothing.

One measure at a time in a workspace: the worker holds a lock (flock on `.tak/measure/lock`, the open file handed down
to it) for as long as it lives. The lock, not a pid, says "a measure is running". Each round has a record:
.tak/measure/<name>_<n>.json  {name, round, started, pid?, ended?, exit?, out?}
`ended` is written by the worker with what it printed. A record with no `ended` and no worker holding the lock is a
measure that died (killed, out of memory): its round is not measured, and the command says so each time; what the
round left on the disk is of code the agent may have changed since, so a new number is measured, not the rest of
this one.

`--here` runs the measure in the command itself, as a job of the run does (the runner waits for a job with no time
limit), and so does `TAK_MEASURE_WAIT_S=0`.

Not covered: a measure that hangs (each case has its own time limit; the worker has none); the parts a dead measure
finished (measured again under the new number); a machine without flock(2) or sessions; a worker whose environment
was cleared (the run's sweep of an agent's processes finds it by the agent's mark, tak/driver/procs.py).
"""
from __future__ import annotations

import fcntl
import os
import subprocess
import sys
import time
import traceback
from collections.abc import Callable
from pathlib import Path

from tak.core import proc
from tak.core.util import NotJson, TakError, emit, now, read_json, stop_note, write_json
from tak.run.ws import Workspace

WAIT = 2700             # seconds one command waits for a measure before it says "running"
STARTS_WITHIN = 30      # seconds a worker has to take the lock's file and write its pid
# Starts the worker and ends: the worker is then nobody's child. argv: the log's path, the lock's fd, the worker's
# command line.
_STARTER = ("import subprocess, sys\n"
            "log = open(sys.argv[1], 'ab')\n"
            "subprocess.Popen(sys.argv[3:], stdin=subprocess.DEVNULL, stdout=log, stderr=log,\n"
            "                 start_new_session=True, pass_fds=(int(sys.argv[2]),))\n")


def stretch() -> int:
    """Seconds one command waits (`TAK_MEASURE_WAIT_S`, default WAIT); 0: the measure runs in the command."""
    try:
        return max(0, int(os.environ.get("TAK_MEASURE_WAIT_S", "") or WAIT))
    except ValueError:
        return WAIT


def _dir(ws: Workspace) -> Path:
    return ws.tak / "measure"


def record_path(ws: Workspace, name: str, n: int) -> Path:
    return _dir(ws) / f"{name}_{n}.json"


def log_path(ws: Workspace, name: str, n: int) -> Path:
    return ws.tak / "logs" / f"measure_{name}_{n}.log"


def _lock(ws: Workspace):
    """The lock's file, open and locked for this process, or None: a worker holds it."""
    _dir(ws).mkdir(parents=True, exist_ok=True)
    fh = open(_dir(ws) / "lock", "a")  # noqa: SIM115
    try:
        fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        fh.close()
        return None
    return fh


def _running(ws: Workspace) -> dict | None:
    """The record of the measure a worker is at (the newest with no `ended`), or None."""
    recs = [r for p in _dir(ws).glob("*.json") if not (r := read_json(p, default={})).get("ended") and r]
    return max(recs, key=lambda r: r.get("started", ""), default=None)


def worker(ws: Workspace, name: str, n: int, here: Callable[[], dict]) -> int:
    """The measure itself, in the process the command started for it (`--worker`): what it printed and its exit code
    go to the round's record, where the command that waits reads them. A worker stopped by a signal writes nothing."""
    p = record_path(ws, name, n)
    write_json(p, read_json(p, default={"name": name, "round": n, "started": now()}) | {"pid": os.getpid()})
    try:
        end = {"exit": 0, "out": here()}
    except (TakError, NotJson) as e:
        end = {"exit": 2, "out": {"ok": False, "error": str(e)}}
    except Exception as e:  # noqa: BLE001
        traceback.print_exc()
        end = {"exit": 1, "out": {"ok": False, "error": f"the measure of round {n} broke ({type(e).__name__}: {e}); "
                                                        f"its log: {log_path(ws, name, n)}"}}
    write_json(p, read_json(p) | {"ended": now()} | end)
    return end["exit"]


def _start(ws: Workspace, name: str, n: int, args: list[str], lock) -> None:
    log = log_path(ws, name, n)
    log.parent.mkdir(parents=True, exist_ok=True)
    write_json(record_path(ws, name, n), {"name": name, "round": n, "started": now()})
    cmd = proc.tak_argv(*args, "--worker", "--ws", str(ws.root))
    subprocess.run([sys.executable, "-c", _STARTER, str(log), str(lock.fileno()), *cmd], env=proc.tak_env(),
                   stdin=subprocess.DEVNULL, pass_fds=(lock.fileno(),), check=True)


def _dead(ws: Workspace, name: str, n: int) -> tuple[dict, int]:
    return {"ok": False, "round": n,
            "error": f"the measure of round {n} stopped before its end (its process is gone; its log: "
                     f"{log_path(ws, name, n)}). Round {n} is not measured and its number is used: measure a new "
                     "round number"}, 2


def _wait(ws: Workspace, name: str, n: int, cmd: str, secs: int, progress: Callable[[], dict] | None) -> tuple[dict, int]:
    """Wait for the worker of round n to end, `secs` at most: what to print, and the exit code."""
    w = f"`tak {cmd} --ws {ws.root}`"
    stop_note(f"while it waited. The measure of round {n} goes on in a process of its own: run the same command "
              f"again ({w}) to wait for its end and read its result")
    t0, p = time.monotonic(), record_path(ws, name, n)
    try:
        while True:
            if (rec := read_json(p, default={})).get("ended"):
                return rec["out"], rec["exit"]
            if lock := _lock(ws):                     # no worker any more: it ended since the read, or it died
                lock.close()
                rec = read_json(p, default={})
                return (rec["out"], rec["exit"]) if rec.get("ended") else _dead(ws, name, n)
            if time.monotonic() - t0 >= secs:
                return {"running": True, "round": n, "started": rec.get("started"), **(progress() if progress else {}),
                        "then": f"the measure of round {n} is still running, in a process of its own. Run the same "
                                f"command again ({w}) to wait for its end and read its result. No other round is "
                                "measured until it ends"}, 0
            time.sleep(min(1.0, 0.05 + (time.monotonic() - t0) / 10))
    finally:
        stop_note(None)


def run(ws: Workspace, a, name: str, n: int, cmd: str, args: list[str], here: Callable[[], dict], *,
        measured: bool = False, progress: Callable[[], dict] | None = None) -> int:
    """The command of a measure. `name`: the measure (a file name); `cmd`: the command as the agent types it, without
    `--ws`; `args`: its words; `here`: the measure itself, what it prints returned; `measured`: round n was measured
    to its end (then `here` only reads it back); `progress`: what to say of a round still running."""
    if getattr(a, "worker", False):
        return worker(ws, name, n, here)
    secs = stretch()
    if getattr(a, "here", False) or not secs:
        emit(here())
        return 0
    rec = read_json(record_path(ws, name, n), default={})
    if rec.get("ended") and not rec["exit"]:          # measured by a worker: what it printed, read back
        emit(rec["out"])
        return 0
    lock, cur, t0 = _lock(ws), None, time.monotonic()
    while not lock and not (cur := _running(ws)) and time.monotonic() - t0 < STARTS_WITHIN:
        time.sleep(0.2)             # a worker just started has its record a moment later, one that ended is about to exit
        lock = _lock(ws)
    if lock:
        try:
            if rec and not rec.get("ended"):
                out, rc = _dead(ws, name, n)
                emit(out)
                return rc
            if measured:
                emit(here())
                return 0
            _start(ws, name, n, args, lock)
        finally:
            lock.close()
    else:
        if not cur or (cur["name"], cur["round"]) != (name, n):
            what = f"round {cur['round']} (since {cur['started']})" if cur else "a round"
            raise TakError(f"{what} is being measured in this workspace, and only one measure runs at a time: wait "
                           "for its end with the command that started it, then measure a new round")
    out, rc = _wait(ws, name, n, cmd, secs, progress)
    emit(out)
    return rc
