"""`tak run`: the runner's loop on the process route, with no driver session.

On the Workflow route the runner (scripts/translate.sh) starts a driver, a Claude Code session, because only it has the
tool that starts a workflow's agents. On the process route (tak/driver/swarm.py) tak starts every agent itself, in a
job, so what `tak next` can answer is only `job`, `wait`, `review`, `stop` or `done`: none needs a model to act on it.
A driver there would only read JSON and end its turn, cost tokens only one agent program pays (a skew when two are
compared), and need `claude` on a machine that may only have another agent program.

So this loop asks `tak next` and runs each job it offers with `run_job`, the one the runner of the Workflow route
runs too (scripts/lib.sh, through `tak run job`): `tak job run` in a session of its own, then what it left (its
session, and what carries the run's mark: the swarm's agents, which lead sessions of their own) is stopped, and a job
that died without a word is told to the job record (`tak job ended`), with the last lines `tak job run` printed
said in the runner's log and written to the job's log. It ends at the first answer that is not a job and gives it back as it is; the runner acts on it with the steps
it has for both routes (done, stop_after, a review stop, acceptance waiting for keys).

What keeps it from going round for ever is the job's own latches (tak/driver/job.py: a job that failed twice in a row,
or ran three times without moving the run, is a `stop`), plus one here: a job offered that `tak job run` did not take
(its record still waits after the run) is a stop, as it would be offered again and again. The runner's "two driver
runs with no progress" does not apply: here every step runs a job, so the run's status moves every time.

A run the model's API stopped is taken up again here, once, when the loop starts. A job that could not go on for the
API (a usage limit that lifts past the wait limit, the API down too long, a refused key or model) leaves a stop on its
record that says so (tak/driver/job.py `stop`, `api`), and `tak next` answers `stop` until that job is run again. The
runner started again is someone saying "try now": it asks the model one short question through the run's agent program
(tak/driver/programs/harness.py `probe`); an answer means the cause is gone, and the job is run again as any job; no answer,
and the stop is given back with that said. Only the first answer of `tak next` is looked at: a job that stops the run
again in this loop ends it, so nothing goes round. On the Workflow route the same incident needs no step by hand
either: the runner started again starts a driver.

There is no driver log to read: the cost and tokens of the agents are each agent's own, which the job of each
dispatch writes into its record (tak/driver/swarm.py, tak/driver/agentrows.py `process_rows`).

Not covered: talking a review over with a person (the runner stops and says how to approve); a job some other process
is running (`wait`: given back, the runner stops and says which, it does not wait on another's job); waiting here for
an API that does not answer yet (the job waited its GATEWAY_WAIT_MAX already: the runner stops, and whoever starts it
again later asks again); a session a person works in, where the job is run by hand (`tak job run`).

The two calls the runner of the Workflow route makes around a driver run are here too (`ended`, `wait_driver`: `tak
driver ended`, `tak wait`): they need the run log, the report and the dispatch records, which the module that only
places an API error (tak/driver/programs/ends.py) does not.
"""
from __future__ import annotations

import os
import signal
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Callable
from pathlib import Path

from tak.cli.report import runlog
from tak.cli.report.reportmd import write_report
from tak.core import proc
from tak.core.util import TakError
from tak.driver import dispatch, job, procs, side
from tak.driver.programs import ends, harness
from tak.phases.machine import next_action
from tak.run import env
from tak.run.ws import Workspace

WAITING = ("pending", "interrupted")       # a job record `tak job run` takes


def say(line: str) -> None:
    """A line of the runner's log, as scripts/lib.sh `log` writes its own (the loop's stderr goes to the same log)."""
    print(f"{proc.stamp()} {line}", file=sys.stderr, flush=True)


def mark(root) -> str:
    """The run's mark: every agent of a job carries TAK_AGENT_LOG under the run's .tak/ (tak/driver/procs.py)."""
    return f"{os.path.realpath(root)}/.tak/"


def run_job(ws: Workspace, root, tell: Callable[[str], None] = say, *, held: bool = True) -> int | None:
    """The job `tak next` offered, run as `tak job run` in a session of its own (its commands, and a stop of the
    runner, reach its whole session); then what it left is stopped, and a machine where that cannot be looked for
    (no /proc), or a look that failed, is said. The exit code as a shell gives it (`job.exit_of`: 128+N for a job
    signal N killed), or None when no job waits. A `tak job run` that ended badly without writing the job's end
    into its record (it never took the job, or died on the way) has the last lines it printed said (`_last_words`).
    `held`: a failed job that holds the run with a stop is taken too (`tak run job`, the runner of the Workflow
    route, leaves it: there the driver's `tak next` says the stop)."""
    rec = job.status(ws)
    # a failed job that holds the run with a stop is taken too: `tak next` never offers it, so only `loop` comes here
    # with one, once the model answers again (`tak job run` runs it again and lifts the stop)
    if rec["status"] not in WAITING and not (held and rec["status"] == "failed" and rec.get("stop")):
        return None
    tell(f"job: {rec['why']} ({rec['cmd']}; log: {rec['log']})")
    t0 = time.time()
    errs = _kept()
    # a stop of the runner that lands while the job starts (the job exists, its Popen has not returned) is kept
    # until the start is over and then sent again: the handler runs with the job known, and the job is stopped below
    got: list[int] = []
    old = _defer(got)
    p = rc = None
    try:
        try:
            p = subprocess.Popen(proc.tak_argv("job", "run", "--ws", str(root)), start_new_session=True,
                                 env=proc.tak_env(), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL if errs is None else errs)
        finally:
            for s, h in old.items():
                signal.signal(s, signal.SIG_DFL if h is None else h)     # None: a handler Python did not set
        if got:
            os.kill(os.getpid(), got[0])
        rc = job.exit_of(p.wait())
    finally:
        if p is not None:
            if rc is None:      # the runner is stopping (a signal): the job's session first, then what it left
                _hold_signals()
                try:
                    os.killpg(p.pid, signal.SIGTERM)
                except (ProcessLookupError, PermissionError):
                    pass
            # a job that ended leaves the agents at work beside the phases alone (tak/driver/side.py); a runner that
            # is stopping stops them too: nothing of the run is left running
            try:
                left = procs.sweep(sid=p.pid, marker=mark(root), keep=side.marks(ws) if rc is not None else ())
            except Exception as e:  # noqa: BLE001 (the look failed, the job ended all the same: its end is booked below)
                left = None
                tell(f"could not look for processes left by the job: {type(e).__name__}: {e}"[:300])
            if rc is None:
                p.wait()
            if left and left["killed"]:
                tell(f"stopped {len(left['killed'])} processes left by the job: "
                     + "; ".join(x["cmd"][:100] for x in left["killed"][:5]))
            if left and rc is not None and not left["marks_read"]:
                tell("no /proc on this machine: processes that left the session of the job are not looked for")
    # a job that died (a signal) wrote nothing: say how it ended, so the same death twice stops the run
    if rc != 0:
        words = [] if job.closed_by(ws, p.pid) else _last_words(errs)
        job.ended(ws, rc)
        if words:
            job.last_words(ws, rc, words)
            tell("`tak job run` ended without writing the job's end; it said: " + " | ".join(words)[-WORDS_CHARS:])
    if errs is not None:
        errs.close()
    tell(f"job ended: {job.status(ws)['status']} (exit {rc}) after {int(time.time() - t0) // 60} min")
    return rc


# What `tak job run` prints on its own stderr is a few lines (which job, its end); the step's output goes to the
# job's log. The runner's log has its own two lines for a job, so those were dropped, and with them the only words
# of a `tak job run` that could not start: a run stopped with "job ended: pending (exit 1) after 0 min" and nothing
# else, while the line it had printed was "No module named tak". They are kept in a file now, and said when the job
# record shows that `tak job run` did not write the job's end itself.
WORDS_LINES, WORDS_CHARS = 5, 600        # what is said of them: the last lines, cut to this many characters


def _kept():
    """A file with no name for what `tak job run` prints on stderr, or None where none can be made (a full temp
    folder: the job runs all the same, its words are dropped as before). A file, not a pipe: nothing has to read it
    while the job runs, so a job that prints much never waits on the runner."""
    try:
        return tempfile.TemporaryFile()
    except OSError:
        return None


def _last_words(errs) -> list[str]:
    """The last WORDS_LINES lines that are not empty of what was written to `errs` (its last 4096 bytes are read),
    each cut to 300 characters."""
    if errs is None:
        return []
    try:
        errs.seek(0, 2)
        errs.seek(max(0, errs.tell() - 4096))
        lines = [x.strip() for x in errs.read().decode(errors="replace").splitlines() if x.strip()]
    except OSError:
        return []
    return [x[-300:] for x in lines[-WORDS_LINES:]]


STOPS = (signal.SIGTERM, signal.SIGHUP, signal.SIGINT)      # the signals that stop the runner


def _defer(got: list[int]) -> dict:
    """The signals that stop the runner are only noted in `got` from here on; the handlers that were there, to be
    put back (none off the main thread, where Python runs no handler and sets none). Not a blocked signal mask: a
    process started under one inherits it, and the job would then not hear the SIGTERM that stops it."""
    if threading.current_thread() is not threading.main_thread():
        return {}
    return {s: signal.signal(s, lambda signum, _frame: got.append(signum)) for s in STOPS}


def _hold_signals() -> None:
    """A second signal while the job is being stopped would cut the stop short and leave its agents running."""
    if threading.current_thread() is threading.main_thread():
        for s in STOPS:
            signal.signal(s, signal.SIG_IGN)


def not_back(ws: Workspace, api: dict, tell: Callable[[str], None] = say, ask: Callable | None = None) -> str | None:
    """Whether the model's API, which stopped the run (`api`: the stop's, tak/driver/job.py), serves again: None when
    the model answers one short question, asked through the run's agent program with the model that was cut
    (`ask(card, model)`: harness.probe); else why the run stays stopped, in words. A card with no question to ask
    counts as an answer (the job, run again, shows it with its first agent), unless the API said when the limit lifts
    and that time has not come: then running the job would only cut its agents once more."""
    try:
        card = harness.of(ws)
    except TakError as e:
        return f"the run's agent program could not be asked ({e})"
    reset = int(api.get("reset_at") or 0)
    if not card.probe and reset > time.time():
        return (f"the limit lifts at {time.strftime('%m-%d %H:%M', time.localtime(reset))}, and the agent program "
                f"{card.name} has no question to ask the model before")
    tell(f"the run stopped on the model's API ({api.get('kind')}): asking the model one short question")
    if (ask or harness.probe)(card, api.get("model")):
        return None
    return "asked the model again just now: no answer"


def loop(root, *, nxt: Callable | None = None, step: Callable | None = None,
         tell: Callable[[str], None] = say, ask: Callable | None = None) -> dict:
    """`tak next`, and each job it offers run, until an answer that is not a job: that answer. A first answer that is
    a stop the model's API caused: the model is asked (`not_back`), and when it answers the job that holds the run is
    run again and the loop goes on. `nxt(ws)`, `step(ws, root, tell)` and `ask(card, model)` are `next_action`,
    `run_job` and `harness.probe` (others in tests)."""
    nxt = nxt or next_action
    step = step or run_job
    root = Path(root)
    first = True
    while True:
        ws = Workspace.locate(str(root)).current()      # read anew: each job changed the run on disk
        env.apply(ws)
        a = nxt(ws)
        if first and a.get("action") == "stop" and a.get("api"):
            first = False
            if why := not_back(ws, a["api"], tell, ask):
                tell(f"the run stays stopped: {why}")
                return {**a, "why": f"{a['why']}; {why}"}
            tell("the model answers: running the job again")
            step(ws, root, tell)
            continue
        first = False
        if a.get("action") != "job":
            return a
        # the answer may have opened another part of the run (the first module after the analysis, the next one after
        # a module that is done): the job is in the book of the part that is current now, not of the one asked
        step(Workspace.locate(str(root)).current(), root, tell)
        ws = Workspace.locate(str(root)).current()
        rec = job.status(ws)
        if rec["status"] in WAITING:
            return {"action": "stop", "why": f"job `{rec['cmd']}` was offered but `tak job run` did not take it (its "
                                             f"record is still {rec['status']}): it would be offered again and again",
                    "fix": f"see `tak job status --text --ws {root}` and the job's log {rec.get('log')}; run it by "
                           f"hand with `tak job run --ws {root}`, then run this again"}


def ended(ws: Workspace, log, rc: int = 0, watched: str = "exited") -> dict:
    """`tak driver ended`, the runner's one call after each driver run: how it ended (`run_end`), its cost and tokens
    into the run log, REPORT.md written again when the run is done (it was written before this run's cost was read),
    and the workflow it left running closed: an agent that ended by itself before the driver did returned (a try), the
    others were cut (tak/driver/dispatch.py interrupt)."""
    log = Path(log)
    out = ends.run_end(ws, log, rc, watched)
    try:
        runlog.ingest(ws, log, out["why"])
    except Exception as e:        # the cost of one run must not stop the run  # noqa: BLE001
        out["ingest_error"] = f"{type(e).__name__}: {e}"[:300]
    if ws.state["phase"] == "done":
        write_report(ws, runlog.build(ws))
    recs = dispatch.interrupt(ws, out["why"], agents=ends.runtime().agents(log))
    out["interrupted"] = [{"label": r["label"], "units": r["interrupted_units"]} for r in recs
                          if r.get("interrupted_units")]
    return out


def wait_driver(ws: Workspace, why: str, reset_at: int = 0, detail: str = "", model: str | None = None) -> dict:
    """`tak wait`: the runner, after a driver run whose end says to wait (`run_end` `wait`): asks the model one short
    question after each sleep and goes on once it answers. The question goes through the driver's own program (its
    card's `probe`, tak/driver/programs/harness.py), not the run's config `harness`: it was the driver that hit the limit."""

    incident = {"why": why, "detail": detail, "reset_at": reset_at}
    card = harness.load(harness.DRIVER)

    def say(text: str) -> None:
        print(f"{proc.stamp()} tak wait: {text}", file=sys.stderr, flush=True)
    return harness.wait_answer(ws, card, model, incident, label="", say=say)
