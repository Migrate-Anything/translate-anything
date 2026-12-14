"""Jobs: every bash step of the phase machine is a `tak job run`, never a command the driver runs by itself.

A step's length depends on the repo (seconds to hours) and cannot be known in advance, and the driver (Claude) has
time limits on its Bash calls: a foreground call always, a background one in a headless `claude -p` run (10 minutes
by default, 2 hours at most). So `tak next` offers a job, and the action itself says who runs it
(skills/translate/SKILL.md):
- a driver the runner started (`TAK_DRIVER_RUN` set, headless): the action has no `run`, its `then` says to end
  the turn; the runner (`scripts/translate.sh`) runs the job with no time limit, then starts the driver again;
- a session a person works in: the action's `run` is run as a background command, which has no time limit there;
  the driver waits for it to end and goes on. When it
  ends with an exit code other than 0 the driver tells `tak job ended`, as the runner does;
- a human can always run it in a terminal.

.tak/job.json  {n, args, cmd, why, phase, status, pid, offered, started, ended, exit, signal?, stop?, log, runs}
status: pending -> running -> ok | failed
        running -> interrupted (the runner died; offered again, no failure counted)
        running | interrupted -> failed (the runner died and the runner's run_job gave its exit: `tak job ended`)
`runs` counts finished runs of the same command offered back to back; it resets when another command or a
workflow comes in between. A command that failed twice in a row, or ran three times without moving the phase
machine, stops the migration.
`stop`: the job itself said the run must stop (`stop`), with `api` when the model's API caused it.
A failed job that held the run, run again (`run`), books the time since its end as time the run was stopped
(tak/driver/journal.py `log_stopped`): however the run is taken up again, by hand or by the runner.
"""

from __future__ import annotations

import os
import shlex
import signal
import subprocess
import sys
import time
from pathlib import Path

from tak.core import proc
from tak.core.util import epoch, flock_or_raise, now, read_json, slug, write_json
from tak.driver import journal
from tak.run.ws import Workspace

MAX_FAILS = 2
MAX_RUNS = 3
LOG_NAME = 80       # Limit command text in job log names. Headless job actions omit run so the runner executes the job.
RUNNER_RUNS = ("end your turn now; do not run the job yourself. The runner that started this driver run runs it with "
               "no time limit and then starts the next driver run (a background command of this run is stopped after "
               "10 minutes)")


def path(ws: Workspace) -> Path:
    return ws.tak / "job.json"


def load(ws: Workspace) -> dict:
    return read_json(path(ws), default={})


def save(ws: Workspace, rec: dict) -> None:
    write_json(path(ws), rec)


def last_line(log: str | None) -> str:
    """The last non-empty line of a job log ('' if none)."""
    if not log or not Path(log).exists():
        return ""
    with open(log, "rb") as fh:
        fh.seek(0, 2)
        fh.seek(max(0, fh.tell() - 4096))
        lines = [x for x in fh.read().decode(errors="replace").splitlines() if x.strip()]
    return lines[-1][-300:] if lines else ""


def tail(log: str | None, n: int = 30) -> str:
    if not log or not Path(log).exists():
        return ""
    return "\n".join(Path(log).read_text(errors="replace").splitlines()[-n:])


def _elapsed(since: str) -> str:
    s = max(0, int(time.time() - epoch(since)))
    return f"{s // 3600}h{s % 3600 // 60:02d}m" if s >= 3600 else f"{s // 60}m{s % 60:02d}s"


def reset(ws: Workspace) -> None:
    """Something else moved the phase machine (a workflow went out): the next job starts fresh."""
    rec = load(ws)
    if rec.get("runs") and rec.get("status") != "running":
        rec["runs"] = 0
        save(ws, rec)


def offer(ws: Workspace, args: str, why: str) -> dict:
    """The next step is the command `tak <args>`: offer it as a job (or stop if it keeps going nowhere). The offer
    goes in the record of the workspace at work (a module's, while a repo split into modules runs one), whichever
    workspace the step was given: that is the record `tak job run` and the runner read. An offer in the top's record
    while a module ran was never taken, and the runner asked for it again and again, hours on end."""
    ws = ws.top.current()
    cmd = f"tak {args} --ws {ws.root}"
    rec = load(ws)
    same = rec.get("cmd") == cmd
    runs = rec.get("runs", 0) if same else 0
    if same and rec.get("status") == "failed" and runs >= MAX_FAILS:
        sig = (f", killed by {rec['signal']}: a process sent it to the job, or to the job's whole process group"
               if rec.get("signal") else "")
        return {"action": "stop", "why": f"job `{cmd}` failed {runs} times in a row (exit {rec.get('exit')}{sig})",
                "fix": f"read {rec.get('log')}, fix the cause, then `tak job run --ws {ws.root}` and re-run /translate."
                       f"\nLast lines:\n{tail(rec.get('log'), 20)}"}
    if same and rec.get("status") == "ok" and runs >= MAX_RUNS:
        return {"action": "stop", "why": f"job `{cmd}` ran {runs} times in a row without moving the migration on",
                "fix": f"read {rec.get('log')}; the step's output was not what `tak next` needs"}
    if not (same and rec.get("status") in ("pending", "interrupted")):
        n = rec.get("n", 0) + 1
        rec = {"n": n, "args": args, "cmd": cmd, "why": why, "phase": ws.state["phase"], "status": "pending",
               "offered": now(), "runs": runs,
               "log": str(ws.tak / "logs" / "jobs" / f"{n:03d}-{slug(args)[:LOG_NAME]}.log")}
        save(ws, rec)
    a = {"action": "job", "cmd": cmd, "why": why, "log": rec["log"], "status": rec["status"]}
    if os.environ.get("TAK_DRIVER_RUN"):
        a["then"] = RUNNER_RUNS
    else:
        a["run"] = f"tak job run --ws {ws.root}"
    return a


def _settle(ws: Workspace) -> dict:
    """The record, with a job whose runner died marked interrupted."""
    rec = load(ws)
    if rec.get("status") == "running" and not proc.alive(rec.get("pid")):
        rec.update(status="interrupted", ended=now())
        save(ws, rec)
    return rec


def _signame(n: int) -> str:
    try:
        return signal.Signals(n).name
    except ValueError:
        return f"signal {n}"


def exit_of(rc: int) -> int:
    """The exit of a process as a shell gives it: 128+N for one that signal N killed (Popen.wait gives -N). A job's
    exit is this number wherever it is written."""
    return 128 - rc if rc < 0 else rc


def _signal(rc: int) -> dict:
    """The `signal` field of a job record for the exit `rc` (as `exit_of` gives it): the name of the signal the
    exit says ended it, nothing for an exit no signal gives."""
    return {"signal": _signame(rc - 128)} if 128 < rc < 128 + signal.NSIG else {}


def ended(ws: Workspace, rc: int) -> dict:
    """Record a runner that exits without writing a job result as failed (128+N means signal N).
    Repeated failures stop at MAX_FAILS. Intentional stops, live runners, and completed records are left alone."""
    rec = load(ws)
    if rec.get("status") not in ("running", "interrupted") or proc.alive(rec.get("pid")) or rc == 0:
        return rec
    sig = _signal(rc)
    rec.update(status="failed", ended=now(), exit=rc, runs=rec.get("runs", 0) + 1, **sig)
    save(ws, rec)
    if rec.get("log"):
        Path(rec["log"]).parent.mkdir(parents=True, exist_ok=True)
        with open(rec["log"], "a") as fh:
            fh.write(f"# {now()} the runner died (exit {rc}{', ' + sig['signal'] if sig else ''})\n")
    return rec


def closed_by(ws: Workspace, pid: int) -> bool:
    """The `tak job run` that was process `pid` took the job and wrote its end into the record (ok or failed). One
    that could not start, found no job to take, or died on the way did not."""
    rec = load(ws)
    return rec.get("pid") == pid and rec.get("status") in ("ok", "failed")


def last_words(ws: Workspace, rc: int, words: list[str]) -> None:
    """What a `tak job run` that ended without writing the job's end printed last (the runner kept it:
    tak/cli/runloop.py run_job), into the job's log: a stop that names the job points there, and a job that was
    never taken has written nothing in it. Not when another `tak job run` is at work on the record: the log is
    that job's."""
    rec = load(ws)
    if not rec.get("log") or (rec.get("status") == "running" and proc.alive(rec.get("pid"))):
        return
    Path(rec["log"]).parent.mkdir(parents=True, exist_ok=True)
    with open(rec["log"], "a") as fh:
        fh.write(f"# {now()} `tak job run` ended (exit {rc}) without writing the job's end; it said:\n")
        fh.writelines(f"#   {w}\n" for w in words)


def stop(ws: Workspace, args: str, why: str, fix: str, api: dict | None = None) -> None:
    """The job of `args`, at work now, stops the run when it ends (a job that cannot go on as things are: the process
    route's agents on an API that does not serve them, tak/driver/swarm.py): `check` says `stop` until `tak job run`
    runs it again. `fix`: what must be true before it can go on; how to go on is `check`'s to say.
    `api`: the stop is the model's API's doing, {kind, model, reset_at}: how the error sorted (tak/driver/programs/ends.py
    `kind`), the model that was asked, when the limit lifts if the API said (0: not known). Such a stop is over once
    the model answers again, which one short question tells (tak/cli/runloop.py asks it when the runner starts
    again); a stop with no `api` waits for a person. Nothing when the record is another job's (the command was run by
    hand)."""
    rec = load(ws)
    if rec.get("args") == args:
        rec["stop"] = {"why": why, "fix": fix, **({"api": api} if api else {})}
        save(ws, rec)


def check(ws: Workspace) -> dict | None:
    """A job is running: the driver waits (ends its run). A job whose runner died is marked interrupted. A failed job
    that said the run must stop (`stop`): the run stops, until `tak job run` runs it again; the answer carries the
    stop's `api` when the model's API caused it, and its `fix` says the two ways on."""
    rec = _settle(ws)
    if rec.get("status") == "failed" and (held := rec.get("stop")):
        by_hand = f"`tak job run --ws {ws.root}`, then /translate again"
        how = (f"then run the runner again, the same command: it asks the model one short question and, once it "
               f"answers, runs this job again by itself; in a session: {by_hand}") if held.get("api") else by_hand
        return {"action": "stop", "why": f"job `{rec['cmd']}` stopped the run: {held['why']}",
                "fix": f"{held['fix']} ({how}; log: {rec['log']})", **({"api": held["api"]} if held.get("api") else {})}
    if rec.get("status") == "running":
        line = last_line(rec.get("log"))
        return {"action": "wait", "why": f"job `{rec['cmd']}` ({rec['why']}) is running since {rec['started']} "
                                         f"({_elapsed(rec['started'])}, pid {rec['pid']})"
                                         + (f"; last log line: {line}" if line else ""),
                "log": rec["log"], "status_cmd": f"tak job status --text --ws {ws.root}"}
    return None


def run(ws: Workspace) -> int:
    """Run the offered job in the foreground without a time limit and return its exit code (`exit_of`: 128+N when
    signal N killed the step). Explicitly retrying a failed job resets its failure count."""
    ws.tak.mkdir(parents=True, exist_ok=True)
    _lock = flock_or_raise(ws.tak / "job.lock", f"another `tak job run` is running on {ws.root} "
                                                f"(see `tak job status --ws {ws.root}`)")     # held until run returns
    rec = _settle(ws)
    if rec.get("status") == "failed":
        # a failed job that held the run (its stop, or failed MAX_FAILS times: `tak next` said `stop` on it) is run
        # again: nothing of the run ran since it ended, and the run log takes those hours off the phases. Not any
        # failed record: one that failed once may be old, the run went on with other work after it.
        if (rec.get("stop") or rec.get("runs", 0) >= MAX_FAILS) and rec.get("ended"):
            journal.log_stopped(ws, rec["ended"], f"job `tak {rec['args']}` held the run")
        rec["runs"] = 0
    elif rec.get("status") not in ("pending", "interrupted"):
        print(f"no job to run (last: {rec.get('status', 'none')}); run /translate (or `tak next`) to get the next step",
              file=sys.stderr)
        return 0
    log = Path(rec["log"])
    log.parent.mkdir(parents=True, exist_ok=True)
    rec.update(status="running", pid=os.getpid(), started=now(), ended=None, exit=None)
    rec.pop("signal", None)
    rec.pop("stop", None)
    save(ws, rec)
    t0 = time.time()
    print(f"job {rec['n']}: {rec['cmd']}\n  why: {rec['why']}\n  log: {log}", file=sys.stderr, flush=True)
    with open(log, "a") as fh:
        fh.write(f"\n# {now()} $ {rec['cmd']}\n")
        fh.flush()
        p = subprocess.Popen(proc.tak_argv(*shlex.split(rec["args"]), "--ws", str(ws.root)), env=proc.tak_env(),
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        for line in p.stdout:
            fh.write(line.decode(errors="replace"))
            fh.flush()
            sys.stdout.buffer.write(line)
            sys.stdout.flush()
        rc = exit_of(p.wait())
        fh.write(f"# {now()} exit {rc}\n")
    rec = load(ws)
    rec.update(status="ok" if rc == 0 else "failed", ended=now(), exit=rc, runs=rec.get("runs", 0) + 1, **_signal(rc))
    save(ws, rec)
    journal.log_job(ws, time.time() - t0, rec["args"], rc)
    print(f"job {rec['n']} {rec['status']} (exit {rc}) after {_elapsed(rec['started'])}", file=sys.stderr)
    return rc


def status(ws: Workspace) -> dict:
    rec = _settle(ws)
    if not rec:
        return {"status": "none"}
    return rec | {"last_line": last_line(rec.get("log"))}


def text(ws: Workspace) -> str:
    s = status(ws)
    if s["status"] == "none":
        return "job: none yet"
    st = s["status"]
    when = (f"offered {s.get('offered')}" if st == "pending" else
            f"since {s['started']} ({_elapsed(s['started'])}, pid {s.get('pid')})" if st == "running" else
            f"cut short, started {s.get('started')}" if st == "interrupted" else
            f"exit {s.get('exit')}, ended {s.get('ended')}")
    out = f"job {s['n']}: {s['status']} ({when}): {s['cmd']}\n  why: {s['why']}\n  log: {s['log']}"
    if st == "failed" and s.get("stop"):
        out += f"\n  it stopped the run: {s['stop']['why']}"
    return out + (f"\n  last: {s['last_line']}" if s["last_line"] else "")
