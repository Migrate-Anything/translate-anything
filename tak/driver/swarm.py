"""The process route: tak starts the agent of each unit of a dispatch itself, a process of its own, through the run's
agent program (its card, tak/driver/programs/harness.py), instead of Claude Code's Workflow tool running workflows/swarm.js.

Which route a run takes (`route`): config `swarm` ("workflow", the default, or "process"), and always the process
route for an agent program other than the one a Workflow driver is a session of: only that program has the tool.

On the process route `tak next` still opens the dispatch record, writes the units to `.tak/wf/<label>.json`, and
offers a job, `tak swarm run <label>` (`offer`): a job already has all a long step needs (the runner, or the driver
in the background, runs it with no time limit; `tak next` says `wait` while it runs). The job (`run`) does what the
workflow did:
- a unit starts once every unit it depends on has ended, however it ended (a failed dep does not hold it back);
- at most config `swarm_agents` agents at once. 10 by default: the Workflow tool never ran more than 10 agents at
  once, so the default gives the machine the load it had;
- each agent gets the task every agent gets (tak/driver/task.py) and logs to `.tak/logs/agents/<label>/<unit>.jsonl`.
And what the driver and its watchdog did around it:
- an agent whose log, whose errors and the run's files have not moved for `stall_minutes` is stopped, alone (the
  watchdog had to stop the driver and all its agents); it counts an interruption, as a workflow the watchdog found
  stuck. Its errors count: a program may say there alone that it asks the model again (mini-swe-agent does), and one
  that waits so on an API that is down would be stopped for the API's fault;
- an agent that handed in its words (`tak say`) and is still there `SAID_GRACE` seconds later is stopped, with what
  it left running: its work is in, and the unit counts as one that came back (`_handed_in`);
- a usage limit or the API down: no agent is started any more; once the running ones end, the job waits
  (ends.wait_out, as the CodeWiki job) and starts again the agents that cause cut, counting nothing for them. An API
  that refuses the key or the model, or a wait past its limit: the job stops the run (job.stop, which says the API
  caused it) and leaves the dispatch open; the job, run again, goes on. The runner runs it again by itself when it
  starts and the model answers one short question (tak/cli/runloop.py); a person runs `tak job run`.
The dispatch is the job's, not the driver's (dispatch.recover, interrupt, the watchdog leave it alone: the driver ends
its turn right after the offer). The job closes it (dispatch.close) from what each agent handed in and how each ended.

A job that is stopped (a signal, the machine restarted) stops its agents and leaves the dispatch open; run again (the
runner runs a job cut short again, `tak next` offers it again), it goes on from its book
`.tak/logs/agents/<label>/swarm.json`: a unit whose agent ended is not started again; one whose agent was at work when
the job died is not either (its leftovers are stopped, and it counts one interruption, as a unit a cut workflow lost;
the phase sends it again in a new dispatch); the units not started yet are started.

A unit that leads a team (`team` in its entry) may ask for more agents while it works: they join the dispatch as units
of it, and end with it (tak/driver/team.py, `_team`).

Each agent's tokens and cost go into the dispatch record when the job closes it (`agents`, tak/driver/agentrows.py
`process_rows`), from what the card's reader read in its log; a unit started again in the job counts every try.

Not covered: Claude Code's progress screen of a workflow (`/workflows`; here `tak job status` and the logs); a machine
short of memory for many agents at once (the cap is the only brake); an agent that starts agents of its own inside
its program (they have no record here; their model is held by the card, harness.own_model); an agent that hands in
its words and then goes on working: it is stopped after SAID_GRACE, its words being its last; a unit an outside cause
cut that was not started again when the job stopped handing out units stays on the record and counts one interruption.
"""
from __future__ import annotations

import glob
import os
import shlex
import signal
import subprocess
import threading
import time
from pathlib import Path

from tak.core import proc
from tak.core.util import (
    TakError,
    flock_or_raise,
    now,
    one_line,
    read_json,
    slug,
    write_json,
)
from tak.driver import agentrows, dispatch, frozen, job, procs, task, team, watch, wf
from tak.driver.programs import ends, harness
from tak.run import dispatched, models, scratch, trust
from tak.run.ws import Workspace

PROCESS = "process"
BOOK = "swarm.json"
WAITS_MAX = 10          # waits on the API in one job, as the runner's MAX_WAITS for driver runs (scripts/translate.sh)
KILL_GRACE = 2          # seconds an agent has to stop after SIGTERM: the runner gives the job 5 (tak/driver/procs.py)
GAVE_UP = 3             # the job's exit code when it stops the run on the API
# Seconds an agent has to end by itself after it handed in its words. `tak say` is the last thing its task asks for
# (tak/driver/task.py); what is left is its closing message. An agent that owned the test-fix loop handed in and its
# turn ended 3 seconds later, but its process stayed almost half an hour: it had started `sleep 1500` and `sleep 1800`
# in the background to wait for its sub agents, and Claude Code keeps a session open while a background command runs
# (the card sets no ceiling on that wait, so that a long build is not cut). The job waited for the process, so the
# run stood still for half of the loop's time.
SAID_GRACE = 60
AGAIN = "when the model's API answers again, the job, run again, goes on"      # what a stop on the API waits for


def route(ws: Workspace) -> str:
    """The way this run starts its agents: "process" when config `swarm` says so or the run's agent program is not the
    Workflow driver's (a card of another name, or a card of the run's own, a path), else "workflow"."""
    return route_of(ws.config)


def route_of(cfg: dict) -> str:
    """`route` from a config alone: `tak doctor` asks it before the run is made (its --set), so the runner knows
    whether it needs a driver."""
    return PROCESS if cfg.get("swarm") == PROCESS or (cfg.get("harness") or harness.DEFAULT) != harness.DRIVER \
        else "workflow"


def card_of(w: Workspace) -> harness.Card:
    """The card of the agents a job starts: the run's. One place, so that a test of a run on the Workflow route can
    give the one dispatch that is always a job (tak/phases/common/fixloop.py) a program that is not Claude Code."""
    return harness.of(w)


def args(label: str) -> str:
    """The job's command (after `tak`): one per dispatch, so the job's latches (failed twice, ran three times) count
    one dispatch's job, never two dispatches in a row."""
    return shlex.join(["swarm", "run", label])


def offer(ws: Workspace, label: str, why: str, units_file: Path, n: int) -> dict:
    """The job that starts the dispatch's agents, offered on the workspace at work (in a split repo a module's
    job.json is not the top's, and a unit of the whole repo is sent on the top while a module is at work)."""
    act = job.offer(ws.top.current(), args(label), why)
    if act["action"] == "job":
        act |= {"label": label, "units": n, "script_path": str(units_file)}
    return act


def pending(ws: Workspace) -> dict | None:
    """A dispatch of the process route still open: its job is offered again (it never ran, or it was stopped and goes
    on from its book). The route is the record's, whatever the config says now. Not one that works beside the phases:
    its job is not the workspace's (tak/driver/side.py `ensure` runs it)."""
    for w in ws.top.current().both():
        for rec in dispatched.open_dispatches(w):
            if dispatch.by_job(rec) and not dispatch.is_side(rec):
                return offer(w, rec["label"], f"start the agents of {rec['phase']} ({len(rec['units'])} units); "
                             "they were not all started yet", Path(rec["script"]), len(rec["units"]))
    return None


def log_dir(w: Workspace, label: str) -> Path:
    return w.tak / "logs" / "agents" / slug(label)


def _find(ws: Workspace, label: str) -> tuple[Workspace, dict]:
    for w in ws.both():
        try:
            return w, dispatch.load(w, label)
        except TakError:
            continue
    raise TakError(f"no dispatch record for '{label}' (see `tak dispatch list --ws {ws.root}`)")


def run(ws: Workspace, label: str, *, poll: float = 1.0, look: float = 60.0, sleep=None) -> int:
    """`tak swarm run <label>`, the job: start the dispatch's agents, wait for them, close the dispatch. 0 when the
    dispatch is closed (whatever its agents did: a unit's failures are counted in its tries, not by the job's
    latches), or was already; GAVE_UP when it stops the run on the API."""
    w, rec = _find(ws, label)
    if rec["status"] != "running":
        print(f"swarm {label}: the dispatch is {rec['status']} already; no agent to start", flush=True)
        return 0
    return Swarm(ws, w, rec, poll=poll, look=look, sleep=sleep).go()


class Swarm:
    def __init__(self, job_ws: Workspace, w: Workspace, rec: dict, *, poll: float, look: float, sleep=None):
        self.job_ws, self.w, self.rec = job_ws, w, rec
        self.label, self.phase = rec["label"], rec["phase"]
        self.poll, self.look_every = poll, look
        self.sleep = sleep or time.sleep        # the waits on the API (a test gives its own)
        self.card = card_of(w)
        listed = {u["id"]: u for u in wf.read(rec["script"])["units"]}
        self.units = {uid: listed.get(uid) or {"id": uid} for uid in rec["units"]}
        self.cap = max(1, int(w.config.get("swarm_agents") or 1))
        self.stall = float(w.config["stall_minutes"]) * 60
        self.dir = log_dir(w, self.label)
        self.book_path = self.dir / BOOK
        self.book = read_json(self.book_path, default={}) or {}
        self.book.setdefault("units", {})
        self.live: dict[str, harness.Agent] = {}
        self.queue: list[str] = []
        self.incident: dict | None = None      # a usage limit or the API down: no agent starts until it passes
        self.give_up: tuple[str, str, dict | None] | None = None
        self.refusal: dict | None = None       # the refusal that made the job give up: {why, detail}
        self.cut_noted = False                 # the agents the cause at hand cut are on the dispatch record (_cut)
        self.waiter: threading.Thread | None = None     # asks the API again while the other agents work on (_wait)
        self.waited: dict | None = None        # what the waiter came back with
        self.stalled: list[str] = list(rec.get("stalled") or [])
        self.since: set[str] = set()           # units at work since the last check of the frozen files (_check)
        # the unit that leads a team (tak/driver/team.py): the agents it asks for are units of this same dispatch
        self.lead: str | None = next((uid for uid, u in self.units.items() if u.get("team")), None)
        for t in team.requests(w, self.label) if self.lead else []:
            self.units.setdefault(t["id"], t["unit"])
        self.lead_waits = 0.0                 # the last look at which it stood still for a reason (_team_moves)
        self.never: list[str] = list(self.book.get("never") or [])  # members the lead's end left with no agent started

    # ------------------------------------------------------------ the book
    def _save(self) -> None:
        write_json(self.book_path, self.book)

    def _b(self, uid: str) -> dict:
        return self.book["units"].setdefault(uid, {})

    def say(self, text: str) -> None:
        print(f"{proc.stamp()} swarm {self.label}: {text}", flush=True)

    def _finished(self, uid: str) -> bool:
        b = self.book["units"].get(uid) or {}
        return bool(b.get("end")) and not b.get("outside")

    # ------------------------------------------------------------ the units at the start
    def _place(self) -> None:
        cut = []
        for uid in self.rec["units"]:
            b = self.book["units"].get(uid)
            if not b or not b.get("started"):
                self.queue.append(uid)
            elif not b.get("end"):
                # its agent was at work when a job before this one died: not started again, its leftovers stopped;
                # dispatch.close counts it one interruption, and the phase sends it again
                procs.sweep(marker=b["log"], grace=1)
                b["end"] = _cut_end("cut", int(b["started"] * 1000), int(_mtime(b["log"], b["started"]) * 1000),
                                    self.card, b["log"])       # with what it spent until then
                cut.append(uid)
            elif b.get("outside"):
                self._again(uid)
        if cut:
            self.say(f"{len(cut)} agents were at work when the job before was stopped: not started again "
                     f"({', '.join(cut[:10])})")
        self._save()

    def _again(self, uid: str) -> None:
        """A unit an outside cause cut (a usage limit, the API down) starts over: its failed receipt was written
        mid-work, its log is kept under another name."""
        b = self._b(uid)
        if not self.w.is_done(self.phase, uid):
            self.w.receipt_path(self.phase, uid).unlink(missing_ok=True)
        self.w.said_path(self.phase, uid).unlink(missing_ok=True)
        k = int(b.get("tries") or 1)
        cut_log = b.get("cut_log")
        # and every file beside it that is named after it: its errors, what the program wrote to a file of its own (the
        # hole `{log}` of its card), the note of the session it went on in (harness.SINCE: the new agent starts a
        # session of its own, whose counts have nothing to take out)
        if b.get("log"):
            name = Path(b["log"]).name
            for old in sorted(self.dir.glob(glob.escape(name) + "*")):
                old.rename(self.dir / f"{slug(uid)}.{k}.jsonl{old.name.removeprefix(name)}")
            # the session to go on with: this try's, or the one before when this try died before it had one
            kept = self.dir / f"{slug(uid)}.{k}.jsonl"
            cut_log = str(kept) if harness.session_of(self.card, kept) else cut_log
        # the tries cut before are kept with their ends: their tokens were spent all the same (the run log counts them)
        spent = [*(b.get("spent") or []), *([b["end"]] if b.get("end") else [])]
        self.book["units"][uid] = {"tries": k + 1, **({"spent": spent} if spent else {}),
                                   **({"cut_log": cut_log} if cut_log else {})}
        if uid not in self.queue:
            self.queue.append(uid)
            self._line_up()

    def _line_up(self) -> None:
        """The line, in the dispatch's order."""
        order = self.rec["units"]
        self.queue.sort(key=order.index)

    # ------------------------------------------------------------ starting and ending agents
    def _ready(self) -> str | None:
        for uid in self.queue:
            deps = [d for d in (self.units[uid].get("deps") or []) if d in self.units]
            if all(self._finished(d) for d in deps):
                return uid
        return None

    def _fill(self) -> None:
        while self.queue and len(self.live) - (self.lead in self.live) < self.cap and not self.incident \
                and not self.give_up:
            if self.lead and any(u != self.lead for u in self.queue) and team.measuring(self.w):
                return                    # a file written under a measure is put back (tak/driver/team.py)
            uid = self._ready()
            if uid is None:
                if self.live:
                    return
                uid = self.queue[0]       # deps that can never end (a cycle): the first in line goes, said
                self.say(f"no unit is free of its deps and none runs: {uid} starts anyway")
            self._start(uid)

    def _start(self, uid: str) -> None:
        u = self.units[uid]
        log = self.dir / f"{slug(uid)}.jsonl"
        b = self._b(uid)
        b.update(started=time.time(), log=str(log), end=None, outside=False, tries=int(b.get("tries") or 1))
        self._save()
        self.queue.remove(uid)
        cmd = self._command(uid, u)
        try:
            ag = harness.start(self.w, self.card, cmd, log=log, run_id=f"swarm:{self.label}")
        except OSError as e:
            b["end"] = _cut_end(f"not started: {e}", int(b["started"] * 1000), int(b["started"] * 1000))
            self._save()
            # no `api`: a program that is not there is a person's to fix, no question to the model tells it is back
            self.give_up = (f"the agent program could not be started ({self.card.program}: {e})",
                            f"see `tak doctor --ws {self.job_ws.root}`, fix the program of the card {self.card.path}",
                            None)
            return
        b["pid"] = ag.proc.pid
        self._save()
        self.live[uid] = ag
        self.since.add(uid)
        self.say(f"started {uid} ({len(self.live)} at work, {len(self.queue)} waiting)")

    def _command(self, uid: str, u: dict) -> harness.Command:
        """The command that starts the unit's agent: with its task in a new session; or, for a unit whose sender
        asks it (`resume`: the log of the session to go on with, tak/phases/common/fixloop.py), in that session,
        summed up first when the card says how. A card that cannot go on in a session, a log that names none, and
        a unit this job starts a second time (the session it went on in was cut) start a new session; but for a unit
        whose sender asks for it (`go_on`), which goes on in the session the API cut. A summing up that fails is
        said, and the agent goes on in the session as long as it is: the program sums up by itself when it must. A
        sender that wants the session as it is says so (`compact`: False)."""
        how = {"model": u.get("model"), "effort": u.get("effort"), "toolset": u.get("agent_type")}
        log = self.dir / f"{slug(uid)}.jsonl"
        text = task.text(self.w, self.phase, u)
        b = self._b(uid)
        before = b.get("cut_log") if u.get("go_on") and b.get("cut_log") else \
            u.get("resume") if int(b.get("tries") or 1) == 1 or u.get("go_on") else None
        sid = harness.session_of(self.card, Path(before)) if before else None
        if not sid:
            return harness.command(self.card, self.w, prompt=text, log=log, **how)
        try:
            done = None if u.get("compact") is False or before == b.get("cut_log") else harness.compact(self.w, self.card, sid, log=self.dir / f"{slug(uid)}.compact.jsonl",
                                   run_id=f"swarm:{self.label}", **how)
        except OSError:
            done = False
        b["resumed"] = {"session": sid, "compacted": done}
        # the counts of the session before are not this agent's (harness.usage); the summing up is counted in it
        Path(str(log) + harness.SINCE).write_text(before + "\n")
        self._save()
        self.say(f"{uid} goes on in the session it had" + ("" if done is None else ", summed up" if done
                                                           else " (summing it up failed: as long as it is)"))
        return harness.command(self.card, self.w, prompt=text, key="resume", session=sid, log=log, **how)

    def _check(self, uid: str) -> None:
        """An agent ended: the files no agent may change are compared now, while the others work on, and put back
        (tak/driver/frozen.py); any unit at work since the last look can have changed one, its log tells which. The
        commands of the agent that ended are read for what the guard's command rules deny (frozen.review). Never
        stops the job: dispatch.close checks once more."""
        logs = {u: Path(self.book["units"][u]["log"]) for u in self.since if (self.book["units"].get(u) or {}).get("log")}
        try:
            frozen.check(self.w, self.label, self.phase, sorted(self.since), logs, self.card)
            if uid in logs:
                frozen.review(self.w, self.label, self.phase, uid, logs[uid], self.card)
        except Exception as e:  # noqa: BLE001
            trust.record(self.w, self.phase, f"{self.label}:guard", [f"the check after {uid} failed: {e}"],
                         "the dispatch's close checks once more", kind="guard.check_failed")
        self.since = set(self.live) - {uid}

    def _reap(self) -> None:
        for uid, ag in list(self.live.items()):
            if ag.proc.poll() is None:
                continue
            del self.live[uid]
            self._ended(uid, harness.end(self.card, ag))
            procs.sweep(marker=str(ag.log), grace=1)          # what it started and left running

    def _ended(self, uid: str, e: dict) -> None:
        b = self._b(uid)
        b["end"] = e
        self._check(uid)
        back = dispatch.said(self.w, self.phase, uid) is not None or self.w.is_done(self.phase, uid) \
            or dispatch.ended(e)
        k = ends.kind(e.get("error") or "", e.get("status"), self.w) if not back and (e.get("error") or e.get("status")) \
            else None
        if back and not k:
            self.book["waits"] = 0       # the API answers: the waits before were of a cause that is over
        if k in ("session_limit", "gateway_down"):
            b["outside"] = True
            reset = max(int((self.incident or {}).get("reset_at") or 0), int(e.get("reset_at") or 0))
            self.incident = {"why": k, "detail": e.get("error") or "", "reset_at": reset, "model": self.units[uid].get(
                "model")}
        elif k == "refused":
            b["outside"] = True           # no fault of the unit's: started again once it is fixed, as a limit's
            why = f"the model's API refuses the requests ({(e.get('error') or '')[:200]}): a wrong key, model or gateway"
            self.give_up = (why, "fix it: the job, run again, goes on with the agents not started",
                            {"kind": k, "model": self.units[uid].get("model"), "reset_at": 0})
            self.refusal = {"why": k, "detail": e.get("error") or ""}
        self._save()
        self.say(f"{uid} ended: {e.get('end')}" + (f" ({k})" if k else ""))
        if self.lead and uid != self.lead and not self._b(uid).get("outside"):
            scratch.drop_caches(self.w, self.phase, uid)

    # ------------------------------------------------------------ the team of a lead (tak/driver/team.py)
    def _team(self) -> None:
        """The members the lead asked for since the last look go in line, the ones it asked to stop are stopped; and
        once the lead has ended (not cut by the API: it then starts again) its team ends with it."""
        for t in team.requests(self.w, self.label):
            if t["id"] not in self.rec["units"]:
                self._join(t)
        for uid in team.to_stop(self.w, self.label):
            if uid in self.live:
                self.say(f"{uid}: the lead stops it")
                self._drop([uid])
            elif uid in self.queue:
                self._leave(uid)
        if self._finished(self.lead):
            if self.live:
                self.say(f"the lead has ended: its team is stopped ({', '.join(sorted(self.live))})")
                self._drop(list(self.live))
            for uid in self.rec["units"]:
                b = self._b(uid)
                if b.get("outside"):              # not started again: nobody waits for it any more
                    b["outside"] = False
            for uid in list(self.queue):
                self._leave(uid)
            if self.incident and not self.waiter:
                self.incident = None

    def _join(self, t: dict) -> None:
        uid, u = t["id"], t["unit"]
        self.units[uid] = u
        rec = dispatch.load(self.w, self.label)
        rec["units"].append(uid)
        rec.setdefault("models", {})[uid] = {k: u[k] for k in ("agent", "model", "effort") if u.get(k)}
        if on := models.runs_on(self.w, u.get("model")):
            rec["models"][uid]["runs_on"] = on
        dispatch.save(self.w, rec)
        self.rec = rec
        self.queue.append(uid)

    def _drop(self, uids: list[str]) -> None:
        ags = [self.live.pop(uid) for uid in uids]
        self._stop(ags)
        for uid, ag in zip(uids, ags, strict=True):
            self._ended(uid, harness.end(self.card, ag))
            self._b(uid)["outside"] = False
        self._save()

    def _leave(self, uid: str) -> None:
        """A member in line that will not start: it has an end, so that nobody waits for it, and leaves the
        dispatch when it never ran."""
        self.queue.remove(uid)
        b, t = self._b(uid), int(time.time() * 1000)
        if not b.get("spent"):
            self.never.append(uid)
            self.book["never"] = self.never
        b.update(end=_cut_end("not started", t, t), outside=False)
        self._save()

    def _cut_lead(self) -> None:
        """The job gives up on the API: the lead and its team stop as cut by it. Run again, the job goes on with each
        in its session."""
        uids = list(self.live)
        self._drop(uids)
        for uid in uids:
            if dispatch.said(self.w, self.phase, uid) is None and not self.w.is_done(self.phase, uid):
                self._b(uid)["outside"] = True
        self._save()

    def _team_moves(self, uid: str) -> bool:
        """The lead stands still for a reason: it waits for its team, for a measure, or for the API."""
        return uid == self.lead and (len(self.live) > 1 or bool(self.queue) or bool(self.incident)
                                     or team.measuring(self.w))

    def _stop(self, ags: list[harness.Agent], grace: float = KILL_GRACE) -> None:
        """Stop agents and all they started: SIGTERM to each one's session, SIGKILL to those still there after
        `grace`, then what left their sessions, by their marks."""
        # not proc.terminate: these are this process's children, and Popen.wait reaps each one as it goes
        for sig in (signal.SIGTERM, signal.SIGKILL):
            for ag in ags:
                if ag.proc.poll() is None:
                    try:
                        os.killpg(ag.proc.pid, sig)
                    except (ProcessLookupError, PermissionError):
                        pass
            end = time.monotonic() + (grace if sig == signal.SIGTERM else 5)
            for ag in ags:
                try:
                    ag.proc.wait(timeout=max(0.0, end - time.monotonic()))
                except subprocess.TimeoutExpired:
                    pass
            if all(ag.proc.poll() is not None for ag in ags):
                break
        for ag in ags:
            procs.sweep(marker=str(ag.log), grace=1)

    # ------------------------------------------------------------ looking around
    def _look(self) -> bool:
        """False when someone else closed the dispatch. An agent whose log, errors and the run's files have not moved for
        stall_minutes is stopped, alone (the logs of the other agents and of the jobs are not the run's files: an
        agent that writes its log would keep every other one alive)."""
        try:
            if dispatch.load(self.w, self.label)["status"] != "running":
                return False
        except TakError:
            return False
        now = time.time()
        files = max(watch.moved(x, skip_logs={"agents", "jobs"}) for x in self.w.both())
        for uid, ag in list(self.live.items()):
            if ag.proc.poll() is not None:
                continue                          # it has ended, its log grows no more: _reap takes it, not a stall
            idle = now - max(ag.started, _mtime(ag.log, ag.started), _mtime(ag.err, ag.started), files)
            if self._team_moves(uid):
                self.lead_waits = now             # its own clock starts when what it waits for has ended
            if min(idle, now - self.lead_waits if uid == self.lead else idle) <= self.stall:
                continue
            self.say(f"{uid}: its log and the run's files have not moved for {round(idle / 60)} min "
                     f"(stall_minutes {self.w.config['stall_minutes']}): stopped")
            self._stop([ag])
            del self.live[uid]
            self.stalled.append(uid)
            self._ended(uid, harness.end(self.card, ag, timed_out=True))
        return True

    def _handed_in(self) -> None:
        """Stop each agent that handed in its words SAID_GRACE seconds ago or more and is still there, and all it
        started. It ended as its log says (the turn that handed in is in it); with no end in the log yet, the unit
        still counts as one that came back, by its words (dispatch.close). A unit that says its words again (a
        correction) starts the wait again: the file's time is the last one's."""
        now = time.time()
        for uid, ag in list(self.live.items()):
            said = _mtime(self.w.said_path(self.phase, uid), 0.0)
            if not said or said < ag.started or now - said < SAID_GRACE or ag.proc.poll() is not None:
                continue
            self.say(f"{uid}: handed in {round(now - said)} s ago and its process is still there (something it "
                     "left running keeps it): stopped")
            self._stop([ag])
            del self.live[uid]
            self._ended(uid, harness.end(self.card, ag))

    def _wait(self) -> None:
        """Wait for the API from the moment it cut an agent, in a thread: the agents still at work go on, and one that
        waits itself for the cut one (a lead for the agents of its team) would otherwise hold the wait for ever.
        No agent is started until the API answers (`_answered`)."""
        self.book["waits"] = int(self.book.get("waits") or 0) + 1
        self._save()
        inc = dict(self.incident)
        cut = self._cut(inc)                   # before the wait: a job killed while it sleeps has said it all the same
        if self.book["waits"] > WAITS_MAX:
            why = f"the model's API stopped the agents {WAITS_MAX} times in this job ({inc['why']}: " \
                  f"{one_line(inc['detail'], 200)})"
            self.give_up = (why, AGAIN, self._api(inc))
            self._cuts(cut, gave_up=True)
            return
        self.waited = None

        def ask() -> None:
            try:
                got = harness.wait_answer(self.w, self.card, inc.get("model"),
                                          {k: inc[k] for k in ("why", "detail", "reset_at")},
                                          label=f"swarm {self.label}", say=self.say, sleep=self.sleep, still=inc)
            except Exception as e:  # noqa: BLE001 - a wait that breaks must stop the run, not hang it
                got = {"ok": False, "waited_s": 0, "stop": f"the wait for the model's API broke ({type(e).__name__}: {e})"}
            self.waited = {**got, "cut": cut, "inc": inc}
        self.waiter = threading.Thread(target=ask, daemon=True)
        self.waiter.start()

    def _answered(self) -> None:
        """The wait is over: the cut units go back in line when the API answers, else the job gives up."""
        got, self.waiter = self.waited, None
        cut, inc = got["cut"], got["inc"]
        cut["units"] = self._outside()         # and the ones it cut while the job waited
        if not got["ok"]:
            self.give_up = (got["stop"], AGAIN, self._api(inc))
            self._cuts(cut, waited_s=got["waited_s"], gave_up=True)
            return
        self._cuts(cut, waited_s=got["waited_s"])
        self.cut_noted = False                 # this cause is over: the next one is another cut
        self.incident = None
        for uid in cut["units"]:
            self._again(uid)
        self._save()

    def _outside(self) -> list[str]:
        """The units an outside cause cut that were not started again."""
        return [uid for uid in self.rec["units"] if (self.book["units"].get(uid) or {}).get("outside")]

    def _cut(self, cause: dict, **more) -> dict:
        """The agents an outside cause (`cause`: {why, detail}) cut just now, said on the dispatch record
        (dispatch.outside_cuts): the job starts them again in this same dispatch, or stops the run and leaves it
        open, so nothing else of the record tells the run was cut. The run log's interruptions read it."""
        units = self._outside()
        cut = {"at": now(), "reason": ends.end_name(cause["why"]), "units": units,
               "error": one_line(str(cause.get("detail") or ""), 300)}
        self.book.setdefault("cuts", []).append(cut)
        self.cut_noted = True
        self._cuts(cut, **more)
        return cut

    def _cuts(self, cut: dict, **more) -> None:
        """How a cut went on (`waited_s`, `gave_up`), into the book and the dispatch record."""
        cut.update(more)
        self._save()
        dispatch.outside_cuts(self.w, self.label, self.book["cuts"])

    @staticmethod
    def _api(inc: dict) -> dict:
        """What the job's stop says of the API that caused it (tak/driver/job.py `stop`)."""
        return {"kind": inc["why"], "model": inc.get("model"), "reset_at": int(inc.get("reset_at") or 0)}

    # ------------------------------------------------------------ the job
    def go(self) -> int:
        self.dir.mkdir(parents=True, exist_ok=True)
        lock = flock_or_raise(self.dir / "swarm.lock", f"another `tak swarm run {self.label}` is at work")
        procs.sweep(marker=str(self.dir) + os.sep, grace=1)     # what a job before this one left running

        def stop(signum, _frame):
            raise SystemExit(128 + signum)
        before = {s: signal.signal(s, stop) for s in (signal.SIGTERM, signal.SIGINT)}
        try:
            self.book["waits"] = 0          # a job run again (by hand, once the API answers) waits afresh
            self.book["version"] = harness.version(self.card)  # the program may have been updated since a job before
            self._place()
            self.say(f"{len(self.queue)} of {len(self.rec['units'])} units to start, {self.cap} at most at once, "
                     f"agent program {self.card.name}")
            next_look = time.monotonic() + self.look_every
            while True:
                self._reap()
                if self.lead:
                    self._team()
                if time.monotonic() >= next_look:
                    next_look = time.monotonic() + self.look_every
                    if not self._look():
                        self.say("the dispatch was closed by someone else: its agents are stopped")
                        return 0
                    self._handed_in()
                if self.waited is not None and self.waiter:
                    self.waiter.join()
                    self._answered()
                if self.incident and not self.waiter and not self.give_up:
                    self._wait()
                if self.lead in self.live and self.give_up:       # it would wait for members nobody starts
                    self._cut_lead()
                if not self.live and self.give_up:
                    why, fix, api = self.give_up
                    self.say(f"stops the run: {why}")
                    if self.refusal and not self.cut_noted:       # a refusal stops at once, with no wait to say it
                        self._cut(self.refusal, gave_up=True)
                    if dispatch.is_side(self.rec):  # no job record holds the run for it: closed as cut, the phases go on
                        # not at the top: tak.driver.side imports this file
                        from tak.driver import side
                        side.gave_up(self.w, self.label, why, **self._ends())
                    else:
                        job.stop(self.job_ws, args(self.label), why, fix, api)
                    return GAVE_UP
                self._fill()
                if not self.live and not self.waiter and not self.queue and not self.incident:
                    break
                if self.live or self.waiter:
                    time.sleep(self.poll)
        finally:
            if self.live:
                self._stop(list(self.live.values()))
            for s, h in before.items():
                signal.signal(s, h)
            lock.close()
        self._close()
        return 0

    def _ends(self) -> dict:
        """What `dispatch.close` reads of the job's agents: how each ended, each one's log, the card that wrote it."""
        return {"agents": {f"{self.phase}:{uid}": b["end"] for uid, b in self.book["units"].items() if b.get("end")},
                "logs": {uid: Path(b["log"]) for uid, b in self.book["units"].items() if b.get("log")},
                "card": self.card}

    def _close(self) -> None:
        rec = dispatch.load(self.w, self.label)
        if rec["status"] != "running":
            return
        if self.stalled:
            rec["stalled"] = sorted(set(self.stalled))
        self._book_agents(rec)
        if self.never:
            rec["units"] = [u for u in rec["units"] if u not in self.never]
        rec = dispatch.close(self.w, rec, **self._ends())
        back = sum(1 for r in (rec.get("results") or {}).values() if "interrupted" not in r)
        self.say(f"closed: {back} of {len(rec['units'])} units returned, "
                 f"{len(rec.get('interrupted_units') or [])} interrupted")


    def _book_agents(self, rec: dict) -> None:
        """Each agent's tokens and cost into the dispatch record (`agents`, as `tak runlog ingest` writes them for a
        workflow's agents), and the program that ran them. Numbers that cannot be made are a warning, never a
        dispatch left open."""
        try:
            rows = agentrows.process_rows(self.w, rec, self.book, self.card, self.book.get("version"))
        except Exception as e:  # noqa: BLE001 - the cost of the agents must not stop the run
            # a key of its own: the dispatch's close keeps one line per (phase, label) of its own in the same book
            trust.record(self.w, self.phase, f"{self.label}:cost", [f"the agents' tokens and cost were not read: {e}"],
                         "the run log counts these agents as not measured", kind="runlog.agents_not_read")
            return
        rec["agents"] = {**(rec.get("agents") or {}), **rows}
        rec["harness"] = {"name": self.card.name, "version": self.book.get("version")}


def _cut_end(word: str, started_ms: int, last_ms: int, card=None, log=None) -> dict:
    """The end of an agent that tak writes itself (cut when a job before died, or not started): failed, with no
    error and no status; with a `card`, what the agent's `log` says it spent until then (`usage`, `calls`)."""
    e = {"state": "failed", "error": None, "status": None, "end": word, "startedAt": started_ms,
         "lastProgressAt": last_ms}
    if card is not None:
        e |= {"usage": harness.usage(card, log), "calls": harness.calls(card, log)}
    return e


def _mtime(path, default: float) -> float:
    try:
        return Path(path).stat().st_mtime
    except (OSError, TypeError):
        return default
