"""Running the run: the phase machine, jobs, dispatches, the runner's own calls, status and report."""

from __future__ import annotations

import signal
from pathlib import Path

from tak.cli import runloop, runwait, ws_of
from tak.cli.report import runlog
from tak.cli.report.reportmd import write_report
from tak.cli.report.status import status
from tak.core.util import TakError, emit, one_line
from tak.driver import job, journal, procs, side, swarm
from tak.driver.watch import watch
from tak.phases import table
from tak.phases.common.reviews import pending_review, text
from tak.phases.machine import next_action, review
from tak.run import dispatched, srclock
from tak.run.ws import Workspace
from tak.testing import deliver
from tak.testing.target import tfiles


def cmd_status(a, ws):
    s = status(ws, advice=a.advice)
    if a.text:
        print(f"phase: {s['phase']}  ({s['pair']}: {s['source']})")
        if s.get("stopped_after"):
            print(f"  stopped    after the {s['stopped_after']} phase (config stop_after)")
        for k in ("deps", "modules", "units", "plan", "scaffold", "testfix", "materials"):
            if k in s:
                print(f"  {k:10} {s[k]}")
        if s.get("advice"):
            print(f"  {'advice':10} {len(s['advice'])} units have advice in their code now: {sorted(s['advice'])[:10]}")
        if s.get("not_finished"):
            print(f"  {'not done':10} the new code is not finished: {s['not_finished']}")
        if s.get("known_failures"):
            print(f"  {'known':10} delivered with {s['known_failures']} known failures (REPORT.md, Known failures)")
        if w := s.get("warnings"):
            print(f"  {'warnings':10} {w['total']}: " + ", ".join(f"{n} {k}" for k, n in w.items() if k != "total")
                  + " (REPORT.md, How far to trust this delivery; .tak/warnings.jsonl)")
        if s.get("receipts"):
            print(f"  {'receipts':10} " + ", ".join(f"{ph} {c.get('ok', 0)} ok"
                                                     + "".join(f" {c[k]} {k.replace('_verify', '')}"
                                                               for k in ("warned", "unreadable", "failed_verify")
                                                               if c.get(k))
                                                     for ph, c in s["receipts"].items()))
        for i in s.get("interruptions", []):
            print(f"  interrupted: {i['phase']} at {i['at']} ({i['reason']}): {len(i['units'])} units {i['units'][:5]}")
        for d in s.get("agent_deaths", [])[-5:]:
            print(f"  died:      {d['phase']} {d['unit']} at {d['at']}: {one_line(d['why'], 100)}")
        if "cost_usd" in s:
            runs = [f"{d} driver runs"] if (d := s["driver_runs"]) or not s.get("process_agents") else []
            runs += [f"{n} agents run as processes of their own"] if (n := s.get("process_agents")) else []
            print(f"  {'cost':10} ${s['cost_usd']:,.2f} in {' and '.join(runs)}"
                  + (f" (no price for {', '.join(u)}: not in it)" if (u := s.get("cost_unpriced")) else ""))
        elif u := s.get("cost_unpriced"):       # tokens and no price: never "$0.00"
            print(f"  {'cost':10} not known: no price for {', '.join(u)} (set config `prices`)")
        by_model = {}
        for r in s["models"]:
            by_model.setdefault(r.get("model") or ("the program's default" if r.get("default") else "driver's model"),
                                []).append(f"{r['phase']}/{r['agent']}")
        for m, who in by_model.items():
            print(f"  {'model':10} {m}: {', '.join(who)}")
        print(f"  {'':10} (efforts: `tak models --text`)")
        for n in s["notes"]:
            print(f"  note: {n}")
        print("  " + job.text(ws).replace("\n", "\n  "))
        for x in s.get("side", []):
            print(f"  beside the phases: {x['phase']} {', '.join(x['units'][:5])} since {x['since']} "
                  f"({'at work' if x['at_work'] else 'its job is not running: the next `tak next` starts it'}; "
                  f"log: {x['log']})")
    else:
        emit(s)


def cmd_next(a, ws):
    emit(next_action(ws))


def cmd_job(a, ws):
    if a.action == "run":
        return job.run(ws)
    if a.action == "ended":
        if a.exit is None:
            raise TakError("`tak job ended` needs --exit <the runner's exit code>")
        emit(job.ended(ws, a.exit))
        return
    if a.text:
        print(job.text(ws))
    else:
        emit(job.status(ws))


def cmd_run(a):
    """The runner's loop with no driver (tak/cli/runloop.py): the answer it stopped at, as `tak next` gave it. Exit
    0 when the run ended or waits for a person (done, a review, stop_after), 1 when it stopped on a problem. `wait`
    (tak/cli/runwait.py): where the run stands once its runner stopped, or `running`; exit 1 on a stop alone."""
    if a.action == "wait":                   # before the workspace: the runner may not have made it yet
        if not a.ws:
            raise TakError("`tak run wait` needs --ws <the run's folder> (scripts/translate.sh's second argument)")
        d = runwait.wait(a.ws, a.minutes)
        if a.text:
            print(runwait.text(d))
        else:
            emit(d)
        return 1 if d["state"] == "stopped" else 0
    ws = ws_of(a)                              # the run's tools on the environment, as every command
    if a.action == "job":                      # scripts/lib.sh run_job, on either route: no answer, its lines alone
        _quiet_stop()
        runloop.run_job(ws, Workspace.locate(a.ws).root, held=False)
        return 0
    if swarm.route(ws) != swarm.PROCESS:
        raise TakError("this run takes the Workflow route (config swarm and harness): its agents are started by a "
                       "Claude Code session, the driver (/translate, or scripts/translate.sh); `tak run` cannot start them. "
                       "--set swarm=process at `tak init` gives the run the process route")
    try:
        end = runloop.loop(Workspace.locate(a.ws).root)
    finally:                                 # the run stops here, whatever the answer: so do the agents beside it
        side.stop(Workspace.locate(a.ws))
    emit(end)
    return 0 if end["action"] in ("done", "review") or end.get("kind") == "stop_after" else 1


def cmd_review(a, ws):
    """The review the run waits for (the source analysis or the dependency decisions), as the driver shows it."""
    kind = pending_review(ws)
    if not kind:
        emit({"ok": True, "review": None})
        return 0
    r = review(ws, kind)
    if a.text:
        print(text(r, ws.root))
    else:
        emit(r)


def cmd_settle(a, ws):
    """`tak settle <phase> <unit>...`: the checks of units whose agents returned without one (no receipt), run for
    them. The job `tak next` offers for the slow checks of a batch (tak/phases/common/send.py `_settle`); the unit ids are
    in the command, and each unit's check is its row of tak/phases/table.py, the one `tak verify` runs. A check
    that fails is a failed receipt, not a failed job: exit 0 once the checks ran."""
    if not a.ids:
        raise TakError("usage: tak settle <phase> <unit> [<unit> ...] (the units to check: `tak next` gives the command)")
    res = table.settle(ws, a.phase, a.ids)
    emit({uid: {"ok": r["ok"], "errors": (r.get("errors") or [])[:5]} for uid, r in res.items()})


def cmd_dispatch(a, ws):
    emit([{k: r.get(k) for k in ("label", "phase", "status", "started", "reason", "driver")}
          | {"units": len(r["units"])} for r in dispatched.all_dispatches(ws)])


def cmd_swarm(a, ws):
    return swarm.run(ws, a.label)


def cmd_side(a, ws):
    """The agents at work beside the phases (tak/driver/side.py). `wait`, a job: until none is; `stop`: the runner's
    last call when the run stops."""
    if a.action == "wait":
        return side.wait(ws)
    emit(side.stop(ws))
    return 0


def cmd_log(a, ws):
    emit(journal.log_human(ws, float(a.amount), " ".join(a.what)))


def cmd_runlog(a, ws):
    if a.action == "ingest" and a.unread and not a.log:
        emit({"ingested": runlog.ingest_unread(ws, Path(a.ws) if a.ws else None, a.why or "stopped")})
    elif a.action == "ingest":
        if not a.log:
            raise TakError("usage: tak runlog ingest --log <driver stream-json log> [--why <why>], or "
                           "tak runlog ingest --unread (every driver run log next to the workspace with no record)")
        r = runlog.ingest(ws, Path(a.log), a.why)
        emit({k: r[k] for k in ("run", "cost_usd", "estimated", "agents", "agents_without_transcript", "dispatches")})


def cmd_driver(a, ws):
    """`tak driver ended`: the runner's one call after a driver run (scripts/lib.sh run_driver)."""
    emit(runloop.ended(ws, Path(a.log), a.exit, a.watched))


def _quiet_stop() -> None:
    """SIGTERM ends the command with 128+N and prints nothing, where tak's own handler would print that it was
    stopped: the runner stopped it, and the runner's log says so already."""
    def stop(signum, _frame):
        raise SystemExit(128 + signum)
    signal.signal(signal.SIGTERM, stop)


def cmd_wait(a):
    """`tak wait`: the runner waits for the model's API (scripts/lib.sh outside_wait). It runs in the background of the
    runner, which `wait`s on it: stopping the runner stops it at once (SIGTERM ends the sleep and a probe in flight)."""

    _quiet_stop()
    emit(runloop.wait_driver(ws_of(a), a.why, a.reset_at, a.detail, a.model or None))


def cmd_watch(a, ws):
    emit(watch(ws, a.pid, Path(a.log), poll=a.poll, restart=True, driver=a.run or None))


def cmd_procs(a):
    if not (a.sid or a.marker):
        raise TakError("usage: tak procs sweep [--sid N] [--marker PREFIX]  (at least one)")
    emit(procs.sweep(a.sid, a.marker or None, a.grace))


def cmd_report(a, ws):
    """REPORT.md and the run log, written. As the run's last step (the whole run is at `report`; or asked again
    after it, at `done`) it also ends the run: the target's final commit and tag, the files on no book said once,
    the phase `done`, the source unlocked. Asked before that, by a person who wants to read where the run stands, it
    ends nothing: it once took the workspace of the module at work, set that module's phase to `done` and unlocked
    the whole run's source."""
    top = ws.top
    last = top.state["phase"] in ("report", "done")
    if last:
        tfiles.snapshot(top, "tak: final", tag=top.tag("final"))
        deliver.place.say_unheld(top)     # the files on no book that are handed over: one line of the warnings, said here
        deliver.place.say_own_tests(top)  # and the files of units' own tests that are handed over
    text = write_report(ws, runlog.build(ws))
    if last:
        top.set_phase("done")
        srclock.unlock(top)
    print(text)
