"""`tak watch`: the runner's watchdog for one headless driver run (a stuck session cannot watch itself).

It only acts while a dispatch is `running`, so long bash actions (CodeWiki, test rounds) are never killed.
A workflow is stuck when nothing moves for `stall_minutes`. "Moves" means one of:
  - an agent made progress (`lastProgressAt` in the driver's stream-json `task_progress` events),
  - a new or changed receipt, a change in `.tak/logs/` or `.tak/acceptance/` (cases, verdicts), or a change
    to a source file under `target/`.
Wall-clock time alone is not stuck. When stuck: kill the driver's process group and mark the dispatch
`interrupted: stuck`; the next `tak next` settles its units and sends the rest again.
A look that fails is said on stderr (the run's log) and tried again at the next poll: one bad read must not leave
the driver unwatched for the rest of its run.
The watchdog lives as long as a driver run (hours) and keeps the kit's code of its start, while each look reads the
files of now (profiles, state, receipts). When the kit's code changes on disk it starts itself again (exec: same pid,
same stdout, nothing kept but the disk).
"""

from __future__ import annotations

import os
import sys
import time
import traceback
from pathlib import Path

from tak.core import proc
from tak.core.util import epoch
from tak.driver import dispatch
from tak.driver.programs import ends
from tak.run import dispatched
from tak.run.ws import Workspace
from tak.testing.target import tfiles

MAX_LOOK_ERRORS = 10   # failed looks in a row before the watchdog gives up (10 min at the default poll)


def code_stamp() -> float:
    """The newest change to the kit's code (tak/**/*.py)."""
    return max((p.stat().st_mtime for p in Path(__file__).resolve().parents[1].rglob("*.py")), default=0.0)


CODE_STAMP = code_stamp()   # the code this process runs


def restart_if_code_changed() -> None:
    """Start this process again with the same command when the kit's code changed since it started (in
    `proc.tak_env`: the run's book of installed tools is on this process's environment by now, and may have set the
    variable that puts the kit on the import path)."""
    if code_stamp() == CODE_STAMP:
        return
    print("tak watch: the kit's code changed, restarting the watchdog with it", file=sys.stderr, flush=True)
    sys.stdout.flush()
    os.execve(sys.executable, [sys.executable, *sys.orig_argv[1:]], proc.tak_env())


def _newest(root: Path, skip: set[str] = frozenset()) -> float:
    best = 0.0
    if not root.exists():
        return best
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in skip]
        for f in filenames:
            try:
                best = max(best, os.stat(os.path.join(dirpath, f)).st_mtime)
            except OSError:
                pass
    return best


def _build_dirs(ws: Workspace) -> set[str]:
    """Directories under target/ that hold build output, not source (tak's own lines: tak/testing/target/tfiles.py)."""
    out = {".git"}
    for g in tfiles.excludes(ws):
        g = g.strip("/")
        if g and not any(c in g for c in "*?["):
            out.add(g)
    return out


def moved(ws: Workspace, skip_logs: set[str] = frozenset()) -> float:
    """When the run's files last moved: a receipt, a log of what tak ran, an acceptance case or verdict, a source
    file of the target. `skip_logs`: folders of .tak/logs left out."""
    return max(_newest(ws.tak / "receipts"), _newest(ws.tak / "logs", skip_logs), _newest(ws.target, _build_dirs(ws)),
               _newest(ws.tak / "acceptance", {"mined"}))


def last_trace(ws: Workspace) -> float:
    """When anything of the run last moved: its files (`moved`), a dispatch sent or closed, an agent's words, the run
    log (driver runs, jobs, waits), its state. At a runner's start, the time since is the time nothing ran."""
    return max(moved(ws), *(_newest(ws.tak / d) for d in ("dispatch", "said", "runlog")),
               *(p.stat().st_mtime for p in (ws.state_path,) if p.exists()))


def check(ws: Workspace, log: Path, now: float | None = None, driver: str | None = None) -> dict | None:
    """Inspect running workflows; return None or {label, idle, stalled, errors}.
    Record stalled agents and errors. When `driver` is supplied, inspect only dispatches from that driver run."""
    recs = [r for r in dispatched.open_dispatches(ws) if (driver is None or r.get("driver") == driver)
            and not dispatch.by_job(r)]              # a job's agents: the job watches them (tak/driver/swarm.py)
    if not recs:
        return None
    now = time.time() if now is None else now
    stall = ws.config["stall_minutes"] * 60
    ags = ends.runtime().live_agents(log)
    files = moved(ws)
    out = []
    for rec in recs:
        mine = {lab.split(":", 1)[1]: a for lab, a in ags.items()
                if lab.startswith(rec["phase"] + ":") and lab.split(":", 1)[1] in rec["units"]}
        progress = max([a.get("lastProgressAt") or a.get("startedAt") or 0 for a in mine.values()] or [0]) / 1000
        started = epoch(rec["started"])         # UTC (tak.core.util.now), not the local time of this machine
        last = max(started, progress, files)
        stalled = sorted(u for u, a in mine.items() if a.get("state") == "running"
                         and now - (a.get("lastProgressAt") or a.get("startedAt") or 0) / 1000 > stall)
        errors = {u: a["error"] for u, a in mine.items() if a.get("error")}
        if stalled != rec.get("stalled", []) or errors != rec.get("errors", {}):
            rec.update(stalled=stalled, errors=errors)
            dispatch.save(ws, rec)
        out.append({"label": rec["label"], "idle": round(now - last), "stalled": stalled, "errors": errors})
    return {"stall": stall, "dispatches": out}


def kill_group(pid: int, grace: float = 30) -> None:
    proc.terminate([pid], grace, group=True, then_kill=5)


def watch(ws: Workspace, pid: int, log: Path, poll: float = 60, grace: float = 30, restart: bool = False,
          driver: str | None = None) -> dict:
    """Block until the driver exits (-> {"why": "exited"}) or is stuck (-> killed, {"why": "stuck"}).
    MAX_LOOK_ERRORS failed looks in a row -> {"why": "watch_failed", "error": ...}. `restart`: start again when the
    kit's code changes (`tak watch`; never inside another program, such as a test run). `driver`: the run id of the
    driver watched (its TAK_DRIVER_RUN): only its dispatches are looked at, and only they are cut when it is stuck.
    Whether the driver is alive is asked every second, the workflow looked at every `poll` seconds."""
    fails, next_look = 0, 0.0
    while proc.alive(pid):      # not a zombie: the runner's shell reaps the driver only after we return
        if time.monotonic() < next_look:
            time.sleep(min(1.0, poll))
            continue
        next_look = time.monotonic() + poll
        if restart:
            restart_if_code_changed()
        try:
            st = check(ws, log, driver=driver)
        except Exception as e:                              # a file read while it changed, a state not yet whole...  # noqa: BLE001
            fails += 1
            err = f"{type(e).__name__}: {e}"
            print(f"tak watch: a look failed ({fails} in a row), looking again in {poll:g} s: {err}"
                  + ("\n" + traceback.format_exc() if fails == 1 else ""), file=sys.stderr, flush=True)
            if fails >= MAX_LOOK_ERRORS:
                return {"why": "watch_failed", "error": err}
            ws.reload()                                     # read the state again next time
            continue
        fails = 0
        if st and all(d["idle"] > st["stall"] for d in st["dispatches"]):
            kill_group(pid, grace)
            agents_ = dispatch.driver_agents(log)
            recs = [r for d in st["dispatches"] for r in dispatch.interrupt(ws, "stuck", label=d["label"],
                                                                            agents=agents_)]
            return {"why": "stuck", "idle": min(d["idle"] for d in st["dispatches"]),
                    "dispatches": [r["label"] for r in recs]}
    return {"why": "exited"}
