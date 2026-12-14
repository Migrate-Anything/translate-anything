"""A dispatch that works beside the phase machine: its agents are at work while `tak next` goes on with the phases.

Every other dispatch holds the run until it closes. On the Workflow route the driver waits for its workflow. On the
process route its agents are a job (tak/driver/swarm.py), and a workspace has one job at a time: while it runs,
`tak next` only says `wait` (tak/driver/job.py). So an agent whose work does not depend on the phase at work (the one
that builds the measure from the old code while the new code is planned and written) had to wait all the same.

A dispatch started with `side` (tak/phases/common/send.py `_dispatch`) is of the process route too: the same record, the same
units file, the same `tak swarm run <label>` that starts its agents, watches them and closes it. Only who runs that
command differs. It is not the workspace's job: `ensure` starts it, a process and a session of its own, and no one
waits for it. `tak next` and the runner call `ensure` each time they look at the run, so a lane whose process is gone
(the machine restarted, the runner was stopped) is started again and goes on from its book, as a job run again does.

What keeps the two lanes apart:
- the job's slot: a side dispatch never touches `.tak/job.json`; `swarm.pending` does not offer it;
- the runner's sweep after a job (tak/cli/runloop.py run_job) stops what carries the run's mark: the
  marks of the open side dispatches are kept (`marks`), so a short job of the phases does not stop the lane;
- the check of the frozen files (tak/driver/frozen.py) blames the one unit of a dispatch only when no other dispatch
  was open with it; the files agents left outside their folders are moved when the last open dispatch closes
  (tak/driver/dispatch.py `_sweep`);
- the lock on the target's history stays until the last open dispatch closes (dispatch `_unlock`, as before).

When the run stops (it is done, `stop_after`, a review, a signal to the runner), the lane stops too (`stop`): a run
that stopped has no process left. Its dispatch stays open; started again, its job counts each unit that was at work
one interruption and closes it, and the phase that sent it decides whether to send it again.

A lane whose job gives up on the model's API (it refuses the key, or the waits on a limit ran out: swarm.py) has no
job record to hold the run with, and must not: the phases may go on without it. Its dispatch is closed as cut
(`gave_up`), one line of the warnings book. A lane whose process dies again and again without closing its dispatch
(STARTS times) is closed the same way.

`wait` is the job a phase offers when it can go no further without the lane (`tak side wait`): it ends when no side
dispatch is open any more.

Not covered: a side dispatch on the Workflow route (only tak can start an agent no driver waits for); two side
lanes that change the same files (the phase that sends them must not); the hours of a lane in the run log's time
per phase, which follows the one phase of the state (tak/cli/report/runlog.py reads the lane's own hours from its
dispatch record instead); a machine where a process cannot outlive the command that started it (a container that
ends with the driver's shell): the lane's job is started again at each `tak next` and its units soon run out of
interruptions; `tak status` shows a lane that is not at work.
"""
from __future__ import annotations

import os
import subprocess
import time
from pathlib import Path

from tak.core import proc
from tak.core.util import now, read_json, write_json
from tak.driver import dispatch, procs, swarm
from tak.run import dispatched, trust
from tak.run.ws import Workspace

BOOK = "side.json"          # {pid, started, starts}: the process that runs the lane's job, in the job's log folder
LOG = "side.log"            # what that process prints; its path is its mark too (TAK_AGENT_LOG, tak/driver/procs.py)
# How many times a lane's job is started for one dispatch. A job that ends closes its dispatch, whatever its agents
# did, so a second start is already a job that died; five covers a machine restarted a few times in a long run.
STARTS = 5
STOP_GRACE = 12             # seconds a lane's job has to stop its agents (swarm.py: 2 s, then 5 s) before the sweep


def _spaces(ws: Workspace) -> list[Workspace]:
    """The workspaces whose dispatches belong to the run at work: the one at work and, in a split repo, the top."""
    return ws.top.current().both()


def lanes(ws: Workspace) -> list[tuple[Workspace, dict]]:
    """The side dispatches still open: (the workspace that holds the record, the record)."""
    return [(w, rec) for w in _spaces(ws) for rec in dispatched.open_dispatches(w) if dispatch.is_side(rec)]


def _dir(w: Workspace, label: str) -> Path:
    return swarm.log_dir(w, label)


def marks(ws: Workspace) -> list[str]:
    """The marks of the open lanes: every process of a lane (its job, its agents, what they start) carries
    TAK_AGENT_LOG under its folder. The runner's sweep after a job keeps them."""
    return [str(_dir(w, rec["label"])) + os.sep for w, rec in lanes(ws)]


def at_work(w: Workspace, label: str) -> bool:
    """Is the lane's job running: the process `ensure` started is still there (alive, and its command line names the
    label: a pid given to another process is not it). The job's own lock is not tried here: taking it for a moment
    would make a job that starts at that moment find it held, and die."""
    pid = (read_json(_dir(w, label) / BOOK, default={}) or {}).get("pid")
    return bool(pid) and proc.alive(pid) and label in procs.cmdline(pid)


def _start(w: Workspace, label: str) -> int:
    """Start the lane's job, `tak swarm run <label>`: a session of its own, so that nothing that stops the caller's
    session (the end of a driver's command, of a job) reaches it; without the driver's mark, which the sweep after a
    driver run looks for; with its own mark, the lane's."""
    d = _dir(w, label)
    d.mkdir(parents=True, exist_ok=True)
    book = read_json(d / BOOK, default={}) or {}
    env = {k: v for k, v in os.environ.items() if k not in ("TAK_DRIVER_LOG", "TAK_AGENT_LOG")}
    env["TAK_AGENT_LOG"] = str(d / LOG)
    with open(d / LOG, "a") as log:
        log.write(f"# {now()} the lane's job starts (start {int(book.get('starts') or 0) + 1})\n")
        log.flush()
        p = subprocess.Popen(proc.tak_argv("swarm", "run", label, "--ws", str(w.top.root)),
                             start_new_session=True, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                             env=proc.tak_env(env))
    write_json(d / BOOK, {"pid": p.pid, "started": now(), "starts": int(book.get("starts") or 0) + 1})
    return p.pid


def ensure(ws: Workspace) -> list[str]:
    """Every open lane has its job running: one that has none is started (the first time, or again after its process
    was stopped). The labels started now. A lane started STARTS times whose dispatch is still open is closed as cut:
    its job dies before it can close it."""
    out = []
    for w, rec in lanes(ws):
        label = rec["label"]
        if at_work(w, label):
            continue
        d = _dir(w, label)
        if int((read_json(d / BOOK, default={}) or {}).get("starts") or 0) >= STARTS:
            # the warning first, the closing after: a process stopped between the two leaves a lane still open,
            # which is closed at the next look (the equal line is written once); the other order left a closed
            # lane that no line of the warnings ever told of
            trust.record(w, rec["phase"], f"{label}:side",
                         [(f"the job of the agents that work beside the phases ended {STARTS} times without "
                           f"closing their dispatch (its log: {d / LOG})")],
                         next="their units count as cut; the phase that sent them decides what to do without them",
                         kind="side.lost")
            dispatch.close(w, rec, reason="side_lost")
            continue
        _start(w, label)
        out.append(label)
    return out


def gave_up(w: Workspace, label: str, why: str, agents: dict | None = None, logs: dict | None = None,
            card=None) -> None:
    """The lane's job stops on the model's API (swarm.py `go`): no job record holds the run for it, so its dispatch is
    closed as cut here and the phases go on. `agents`, `logs`, `card`: as the job gives them to `dispatch.close`."""
    rec = dispatch.load(w, label)
    if rec["status"] != "running":
        return
    # the warning first, the closing after, as in `ensure`
    trust.record(w, rec["phase"], f"{label}:side", [f"the agents that work beside the phases were stopped: {why}"],
                 next="their units count as cut; the phase that sent them decides what to do without them",
                 kind="side.gave_up")
    dispatch.close(w, rec, reason="side_gave_up", agents=agents, logs=logs, card=card)


def stop(ws: Workspace, grace: float = STOP_GRACE) -> list[dict]:
    """The run stops: each lane's job is told to stop (it stops its agents and leaves the dispatch open), then what
    still carries the lane's mark is stopped. [{label, killed}] of the lanes that had something running."""
    out = []
    for w, rec in lanes(ws):
        d = _dir(w, rec["label"])
        pid = (read_json(d / BOOK, default={}) or {}).get("pid")
        was = at_work(w, rec["label"])
        if was and pid and proc.alive(pid):
            proc.terminate([pid], grace, group=True, then_kill=None)    # the lane's job leads its group
        left = procs.sweep(marker=str(d) + os.sep, grace=1)["killed"]
        if was or left:
            out.append({"label": rec["label"], "killed": len(left)})
    return out


def wait(ws: Workspace, poll: float = 2.0, say=print) -> int:
    """`tak side wait`, a job: until no side dispatch is open. A lane whose job is gone is started again on the way
    (`ensure`), so a wait never hangs on a dead one. 0."""
    said: set[str] = set()
    while True:
        ws.reload()
        ensure(ws)
        open_ = lanes(ws)
        if not open_:
            return 0
        for _, rec in open_:
            if rec["label"] not in said:
                said.add(rec["label"])
                say(f"{proc.stamp()} waiting for {rec['label']} ({rec['phase']}: "
                    f"{', '.join(rec['units'][:5])}), at work since {rec['started']}", flush=True)
        time.sleep(poll)


def status(ws: Workspace) -> list[dict]:
    """For `tak status`: each open lane, and whether its job runs."""
    return [{"label": rec["label"], "phase": rec["phase"], "units": rec["units"], "since": rec["started"],
             "at_work": at_work(w, rec["label"]), "log": str(_dir(w, rec["label"]) / LOG)} for w, rec in lanes(ws)]
