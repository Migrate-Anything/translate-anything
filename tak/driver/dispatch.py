"""Dispatch records: one file per workflow sent out, so an interrupted run can be found and recovered.

.tak/dispatch/<phase>/<label>.json
  {label, phase, script, units, started, driver, driver_pid, status, ...}
status: running -> finished    (the workflow returned: the driver's next `tak next` closed it, `close`)
        running -> interrupted (killed, stuck, session limit, crash: closed with a reason, and units were cut short)
.tak/said/<phase>/<unit>.json
  {at, summary, blockers, hints_ignored}: what the unit's agent handed in with `tak say`, its last step (`say`)

No one passes a workflow's result to tak. Each agent hands in its own words with `tak say`, and a dispatch is closed
from what is on the disk (`close`).

A try (`attempts`) counts only when an agent really returned: it handed in its words, the driver's log says it ended
by itself, or its receipt is ok. An interrupted unit counts in
`interrupts` instead, which has its own cap, so a unit that always hangs still stops in the end.
An agent that died of its own doing (its reply went over the output cap, its conversation outgrew the model's
window) did return in that sense: the same brief fails the same way again, so it counts a try (max_attempts,
model escalation) and its next brief says why (`died`).
Every other unit did not return: one interruption, whatever its agent's error said. Only the reason the whole driver
run ended can be outside the run (a usage limit, the API down or refusing, an error of the API no card places:
tak/driver/programs/ends.py OUTSIDE): then the units it cut count nothing, since the runner waits or stops for a person.

"""

from __future__ import annotations

import os
from pathlib import Path

from tak.core import git, proc
from tak.core.util import (
    TakError,
    epoch,
    now,
    one_line,
    read_json,
    rmtree,
    slug,
    write_json,
)
from tak.driver import frozen
from tak.driver.programs import ends, harness
from tak.run import dispatched, env, hints, recipewrong, scratch, trust
from tak.run.ws import Workspace
from tak.testing.target import buildplace, buildwait


def driver_pid() -> int | None:
    """Pid of the nearest ancestor of this process that is a session of the driver's program (the driver session),
    if any: the one whose process has the name that program's card gives (tak/driver/programs/harness.py driver_process)."""
    name = harness.driver_process()
    pid = os.getppid()
    while name and pid > 1:
        try:
            comm = Path(f"/proc/{pid}/comm").read_text().strip()
            stat = Path(f"/proc/{pid}/stat").read_text()
        except OSError:
            return None
        if comm == name:
            return pid
        pid = int(stat.rsplit(")", 1)[1].split()[1])
    return None


def driver_id() -> str:
    """Who is driving now: the runner's run id, else the driver session's pid, else 'manual'."""
    if run := os.environ.get("TAK_DRIVER_RUN"):
        return run
    pid = driver_pid()
    return f"pid:{pid}" if pid else "manual"


def path(ws: Workspace, phase: str, label: str) -> Path:
    return dispatched.folder(ws) / phase / f"{slug(label)}.json"


def new_label(ws: Workspace, phase: str) -> str:
    base = f"{phase}_{now().replace(':', '')}"
    label, n = base, 1
    while path(ws, phase, label).exists():
        n += 1
        label = f"{base}-{n}"
    return label


def start(ws: Workspace, phase: str, label: str, units: list[str], script: Path, models: dict | None = None,
          route: str | None = None, side: bool = False) -> dict:
    """`route` "process": tak starts the agents itself, in a job (tak/driver/swarm.py), and the dispatch is that job's:
    the driver that sent it ends its turn at once, so neither its end (`interrupt` with no label), its next `tak next`
    (`recover`) nor its watchdog closes it; the job does. `side`: that job is not the workspace's one job but a
    process beside it (tak/driver/side.py), and `tak next` goes on with the phases while the dispatch is open."""
    rec = {"label": label, "phase": phase, "script": str(script), "units": units, "started": now(),
           "driver": driver_id(), "driver_pid": driver_pid(), "status": "running", "models": models or {},
           **({"route": route} if route else {}), **({"side": True} if side else {})}
    if _lock(ws, phase):
        rec["git_lock"] = True
    write_json(path(ws, phase, label), rec)
    _snapshot(ws, phase, label)
    return rec


def _lock(ws: Workspace, phase: str) -> bool:
    """Agents are about to work: the target repo's history is locked until the last open dispatch closes
    (tak/core/git.py `lock`: its `.git` read-only, so git itself refuses a commit, a reset, a stash; no command is
    judged). True when the lock has force. A lock with none (a run as root, a disk that keeps no modes) is one line
    of the warnings book for the run, and the run goes on: the refs an agent moves are still put back after
    (tak/driver/frozen.py)."""
    top = ws.top
    try:
        held = git.lock(top.target)
        if not held and git.locked(top.target):
            trust.record(top, "", "target:git_lock",
                         "the lock on the target repo's history has no force here (a run as root, or a disk that "
                         "keeps no file modes): git does not refuse an agent's commit, reset or stash in the target",
                         next="the refs an agent moves are put back after its dispatch; work another agent had not "
                              "handed in is not", kind="guard.git_lock_no_force")
        return held
    except Exception as e:  # noqa: BLE001
        trust.record(top, phase, "target:git_lock",
                     f"the target repo's history was not locked: {type(e).__name__}: {e}",
                     next="the dispatch goes out all the same", kind="guard.check_failed")
        return False


def _unlock(ws: Workspace, rec: dict) -> None:
    """A dispatch closed: the target repo's history is its owner's again when no dispatch of the run is still open
    (the top's and every module's: they share the target). A lock found open by someone other than tak's writers (an
    agent gave the write bits back, or a command of tak's was killed while it wrote) is one line of the warnings
    book: the count of agents that went round the lock, run by run."""
    top = ws.top
    try:
        if not git.locked(top.target):
            return
        if rec.get("git_lock") and git.opened(top.target):
            trust.record(ws, rec["phase"], f"{rec['label']}:git_lock",
                         "the lock on the target repo's history was opened while this dispatch was out (its "
                         "`.git` had write bits again): an agent ran `chmod` on it, or a command of tak's was "
                         "killed while it wrote",
                         next="locked again; refs that moved were put back (the guard's check after the agents)",
                         kind="guard.git_lock_open")
        if any(dispatched.open_dispatches(w) for w in ws.whole_run()):
            git.lock(top.target)
        else:
            git.unlock(top.target)
    except Exception as e:  # noqa: BLE001
        trust.record(ws, rec["phase"], f"{rec['label']}:git_lock",
                     f"the lock on the target repo's history was not given back: {type(e).__name__}: {e}",
                     next=f"`chmod -R u+w {top.target / '.git'}` opens it by hand", kind="guard.check_failed")


def _snapshot(ws: Workspace, phase: str, label: str) -> None:
    """The files no agent may change while it works, copied to be put back (tak/driver/frozen.py). A copy that fails
    is booked and the dispatch goes out all the same: that step is then not checked after its agents."""
    try:
        frozen.snapshot(ws, label)
    except Exception as e:  # noqa: BLE001
        rmtree(frozen.store(ws, label), ignore_errors=True)
        trust.record(ws, phase, f"{label}:guard", [f"the copy of the frozen files failed: {type(e).__name__}: {e}"],
                     "what agents change in them is not checked", kind="guard.check_failed")


def load(ws: Workspace, label: str) -> dict:
    hits = list(dispatched.folder(ws).glob(f"*/{slug(label)}.json")) if dispatched.folder(ws).exists() else []
    if len(hits) != 1:
        raise TakError(f"no dispatch record for '{label}' (see `tak dispatch list`)")
    return read_json(hits[0])


def save(ws: Workspace, rec: dict) -> None:
    write_json(path(ws, rec["phase"], rec["label"]), rec)


def death(agent: dict | None, ws: Workspace | None = None) -> str | None:
    """Why an agent died of its own doing (the cards' `own_fault` and `context` words: a reply over the output cap, a
    conversation that outgrew the model's window), from its last workflow_agent entry; None if not that."""
    err = (agent or {}).get("error") or ""
    return err if err and ends.kind(err, ws=ws) in ("own_fault", "context_overflow") else None


def ended(agent: dict | None) -> bool:
    """The driver's log says the agent ended by itself: its last entry is `done`, with no error."""
    return bool(agent) and agent.get("state") == "done" and not agent.get("error")


def driver_agents(log: Path | None = None) -> dict[str, dict]:
    """Read the latest workflow_agent entry per label from log or TAK_DRIVER_LOG; return {} without a log.
    Keep entries even when their agent ID is absent."""
    log = log or (Path(e) if (e := os.environ.get("TAK_DRIVER_LOG")) else None)
    return ends.runtime().agents(log) if log else {}


def _cut_short(ws: Workspace, phase: str, uid: str, count: bool = True) -> bool:
    """Count an interrupted run for a unit (not when `count` is False: the cause was outside the run). An ok receipt
    really passed and stays; a failed one was written mid-work, so it goes (the phase's settle step checks the unit
    again). Returns True if affected."""
    if ws.is_done(phase, uid):
        return False
    if count:
        ws.bump_interrupt(phase, uid)
    ws.receipt_path(phase, uid).unlink(missing_ok=True)
    return True


# What one agent may hand in (the caps workflows/swarm.js had on a workflow's result)
SUMMARY_MAX, BLOCKERS_MAX, BLOCKER_MAX, HINTS_MAX, HINT_MAX, WHY_MAX = 4000, 10, 1500, 30, 200, 1000


def _cut(text, n: int) -> str:
    t = text if isinstance(text, str) else "" if text is None else str(text)
    return t if len(t) <= n else t[:n] + " ..."


def home(ws: Workspace, phase: str, uid: str) -> Workspace | None:
    """The workspace whose dispatch holds the unit: one still running first, else any; None when none ever did."""
    for running in (True, False):
        for w in ws.both():
            if any(r["phase"] == phase and uid in r["units"] and (r["status"] == "running" or not running)
                   for r in dispatched.all_dispatches(w)):
                return w
    return None


def say(ws: Workspace, phase: str, uid: str, words: dict) -> dict:
    """`tak say <phase> <unit>`: the agent's last step, what it hands in with its work: a summary, what stopped it,
    the notes of the kit it set aside. Kept in one file per unit (the last one said wins) until the dispatch is closed.
    Taken as it comes: a part of another form is left out and named in `dropped`, so the agent can say it again; only
    a unit no workflow ever held is refused (a wrong phase or id would be lost without a word)."""
    w = home(ws, phase, uid)
    if w is None:
        raise TakError(f"no workflow sent a unit `{uid}` in phase `{phase}`: take the phase and the unit id from the "
                       f"first line of your task (`tak say <phase> <unit>`)")
    dropped = [f"key `{k}` (not one of summary, blockers, hints_ignored)" for k in words
               if k not in ("summary", "blockers", "hints_ignored")]
    summary = words.get("summary")
    if summary is not None and not isinstance(summary, str):
        dropped.append("summary (not a string)")
        summary = None
    bl = words.get("blockers") or []
    bl = [bl] if isinstance(bl, str) else bl if isinstance(bl, list) else dropped.append("blockers (not a list)") or []
    blockers = [b for b in bl if isinstance(b, str) and b.strip()]
    if len(blockers) > BLOCKERS_MAX:
        dropped.append(f"blockers past the {BLOCKERS_MAX}th")
    hs = words.get("hints_ignored") or []
    hs = hs if isinstance(hs, list) else dropped.append("hints_ignored (not a list)") or []
    hints = []
    for i, h in enumerate(hs):
        if isinstance(h, dict) and isinstance(h.get("hint"), str) and h["hint"].strip():
            hints.append({"hint": _cut(h["hint"], HINT_MAX), **({"part": _cut(h["part"], HINT_MAX)} if h.get("part") else {}),
                          "why": _cut(h.get("why"), WHY_MAX)})
        else:
            dropped.append(f"hints_ignored[{i}] (not {{\"hint\": \"<id>\", \"why\": \"...\"}})")
    if len(hints) > HINTS_MAX:
        dropped.append(f"hints_ignored past the {HINTS_MAX}th")
    rec = {"at": now(), "summary": _cut(summary, SUMMARY_MAX),
           "blockers": [_cut(b, BLOCKER_MAX) for b in blockers[:BLOCKERS_MAX]], "hints_ignored": hints[:HINTS_MAX]}
    write_json(w.said_path(phase, uid), rec)
    return {"ok": True, "kept": {"summary": len(rec["summary"]), "blockers": len(rec["blockers"]),
                                 "hints_ignored": len(rec["hints_ignored"])},
            **({"dropped": dropped} if dropped else {}),
            **({} if rec["summary"] else {"note": "no summary: say it again with one or two sentences on what was done"})}


def said(ws: Workspace, phase: str, uid: str) -> dict | None:
    """What the unit's agent handed in in its try now (None: nothing). `_dispatch` deletes the file of the try
    before when it sends the unit again, so a file here is this try's."""
    p = ws.said_path(phase, uid)
    got = read_json(p, default=None)
    return got if isinstance(got, dict) else None


def reported(ws: Workspace, uid: str) -> bool:
    """The unit has a report or an ask of its own open, which another agent answers: the frozen recipe reported
    wrong, a tool asked for. Whatever its last check said, it waits (`waiting`). Kept by the unit's id alone: no
    phase, no round."""
    return recipewrong.waits(ws, uid) or env.asks_open(ws, uid)


def waiting(ws: Workspace, phase: str, uid: str) -> bool:
    """The unit's last check failed only on errors that wait for another agent: a failed build that names no file
    of a unit, which the agent that owns the whole build is fixing (tak/testing/target/buildplace.py), or tests that
    could not be built while the build fails in files of other units (tak/testing/target/buildwait.py). Its return
    is not a try: what it did is not judged yet. So is a unit that reported the frozen recipe wrong
    (tak/run/recipewrong.py) or asked for a tool (.tak/env/wanted/) while its report or ask is open: it waits on the
    recipe-writer or the env-installer."""
    if reported(ws, uid):
        return True
    rc = ws.receipt(phase, uid)
    if not rc or rc.get("ok"):
        return False
    named, errors = rc.get("checks") or [], rc.get("errors") or []
    if not named or len(named) != len(errors):
        return False
    return all(buildplace.holds(ws, x["case"]) if x["check"] == "build.unplaced" else x["check"] == buildwait.CHECK
               for x in named)


def _this_try(agent: dict, since: float) -> bool:
    """The log's entry is of this dispatch, not of an earlier send of the same unit in the same driver run (the log
    keeps one entry per label): one that started before the dispatch did is the earlier send's."""
    t = agent.get("startedAt")
    return not isinstance(t, (int, float)) or t / 1000 >= since - 1


def close(ws: Workspace, rec: dict, reason: str | None = None, agents: dict[str, dict] | None = None,
          logs: dict[str, Path] | None = None, card=None) -> dict:
    """A dispatch ends: the workflow returned (the start of the driver's next `tak next`, `recover`), or it was cut
    (`reason`: `interrupt`). Each unit is placed by what is on the disk:
    - it **returned**, a try, when its agent handed in its words (`say`), or the driver's log says the agent ended by
      itself (`agents`: label -> the log's last workflow_agent entry; headless only), or its receipt is ok. One with
      no words is named in one line of the warnings book; a failed receipt alone says nothing (written mid-work);
    - else it **died** of its own doing (`death`, from the log, else the errors the watchdog saw): a try too;
    - else it did not return, whatever its error said: an interruption, unless the whole driver run ended on a cause
      outside the run (`reason` in ends.OUTSIDE), which counts nothing.
    A unit that handed in before its driver died returned all the same.
    First the files no agent may change are compared with the dispatch's copy (tak/driver/frozen.py; `logs`: unit ->
    its agent's log, `card` the harness that wrote it, to tell which unit changed one): what changed is put back, and
    the unit that surely did it has a failed receipt here already. Last, the lock on the target repo's history is
    given back when this was the run's last open dispatch (`_unlock`)."""
    if rec["status"] != "running":
        return rec          # already closed; never count twice
    frozen.settle(ws, rec, logs, card)
    phase = rec["phase"]
    try:
        since = epoch(rec["started"])
    except (KeyError, ValueError):
        since = 0.0
    seen = {u: {"error": e} for u, e in (rec.get("errors") or {}).items()}
    seen.update({lab.partition(":")[2]: a for lab, a in (agents or {}).items()
                 if lab.startswith(phase + ":") and _this_try(a, since)})
    count = reason not in ends.OUTSIDE
    results, affected, died, silent = {}, [], {}, []
    for uid in rec["units"]:
        a = seen.get(uid)
        w = said(ws, phase, uid)
        by = "said" if w is not None else "log" if ended(a) else "receipt" if ws.is_done(phase, uid) else None
        if by:
            waits = waiting(ws, phase, uid)            # every error left waits for another agent: not a try
            if not waits:
                ws.bump_attempt(phase, uid)
            w = w or {}
            hints.ignored(ws, phase, uid, w.get("hints_ignored"))   # the kit's notes it set aside, booked
            results[uid] = {"ok": ws.is_done(phase, uid), "by": by, **({"waits": True} if waits else {}),
                            **{k: w[k] for k in ("summary", "blockers") if w.get(k)}}
            scratch.returned(ws, phase, uid)     # its agent is back: a passed unit's scratch folder goes now
            if not w.get("summary"):
                silent.append(uid)
        elif why := death(a, ws):
            died[uid] = why
            results[uid] = {"ok": False, "died": why}
            ws.bump_attempt(phase, uid)
            ws.receipt_path(phase, uid).unlink(missing_ok=True)   # written mid-work: settle checks again
        else:
            results[uid] = {"interrupted": True}
            if _cut_short(ws, phase, uid, count=count):
                affected.append(uid)
    rec.update(status="interrupted" if reason and affected else "finished", finished=now(), results=results)
    if reason:
        rec.update(reason=reason, interrupted_at=rec["finished"])
    if not reason:
        _sweep(ws, rec)
    if affected or reason:
        rec["interrupted_units"] = affected
    if died:
        rec["died"] = died
    errs = {u: a["error"] for u, a in seen.items() if u in results and "by" not in results[u] and a.get("error")}
    if errs:
        rec["errors"] = errs
    if silent:
        trust.record(ws, phase, rec["label"],
                     [f"{len(silent)} returned units handed in no words (no `tak say`): " + ", ".join(silent[:20])],
                     "their summaries, blockers and the hints they set aside are not booked",
                     kind="dispatch.reports_missing")
    save(ws, rec)
    _unlock(ws, rec)
    _returns_no_try(ws, phase, [u for u, x in results.items() if x.get("waits")])
    return rec


def _returns_no_try(ws: Workspace, phase: str, uids: list[str]) -> None:
    """Units that just returned with no try counted (they wait for another agent: `waits` in their result). The
    record keeps the mark, so how often a unit waits can be counted in any run; and the max_interrupts-th such
    return of one unit in one phase is said once in the warnings book. Nothing is stopped and no try is counted: a
    unit may wait several times for good reasons. A fixer was once sent thirteen times in one round, each return a
    wait, and no book said so."""
    if not uids:
        return
    cap = ws.config["max_interrupts"]
    recs = [r for r in dispatched.all_dispatches(ws) if r["phase"] == phase]
    for uid in uids:
        n = sum(bool((r.get("results") or {}).get(uid, {}).get("waits")) for r in recs)
        if n == cap:
            said = (f"{uid} returned {n} times in {phase} with no try counted: each time it waited for another "
                    "agent (a report or an ask of its own still open, a judge, a build failure no unit holds)")
            trust.record(ws, phase, uid, [said],
                         next="nothing is stopped; the dispatch records of the phase mark each such return (`waits`)",
                         kind="dispatch.returns_no_try")


def others_open(ws: Workspace, label: str) -> list[dict]:
    """The dispatches of the run still open beside `label`. More than none only while agents work beside the phases
    (tak/driver/side.py)."""
    return [r for w in ws.whole_run() for r in dispatched.open_dispatches(w) if r["label"] != label]


def _sweep(ws: Workspace, rec: dict) -> None:
    """Files the dispatch's agents left outside their scratch folders that no unit's verify could pin on one unit
    (tak/run/scratch.py): moved to .scratch/strays/<label>/, a note says which. While another dispatch is open
    (agents at work beside the phases, tak/driver/side.py) nothing is moved: a file changed since this dispatch began
    may be one those agents are still writing. The record keeps the mark (`strays_later`), and the last dispatch to
    close moves what changed since the oldest of them began."""
    if others_open(ws, rec["label"]):
        rec["strays_later"] = True
        return
    try:
        since = epoch(rec["started"])
    except (KeyError, ValueError):
        return
    for w in ws.whole_run():
        for r in dispatched.all_dispatches(w):
            if r.get("strays_later") and r["label"] != rec["label"]:
                try:
                    since = min(since, epoch(r["started"]))
                except (KeyError, ValueError):
                    pass
                del r["strays_later"]
                save(w, r)
    if moved := scratch.sweep(ws, rec["label"], since):
        rec["strays"] = moved
        ws.note(f"{len(moved)} files agents left outside their scratch folders in {rec['phase']} were moved to "
                f"{scratch.DIR}/strays/{rec['label']}/: " + ", ".join(moved[:8]) + (" ..." if len(moved) > 8 else ""),
                "warn")


def interrupt(ws: Workspace, reason: str, label: str | None = None, agents: dict[str, dict] | None = None) -> list[dict]:
    """Close the running dispatches (all but a job's, or just `label`) as cut: the driver that ran them ended
    (`reason`). A unit
    whose agent had returned by then still counts its try (`close`); the others count an interruption, none when the
    reason is outside the run (ends.OUTSIDE)."""
    return [close(w, rec, reason, agents) for w in ws.both() for rec in dispatched.open_dispatches(w)
            if (rec["label"] == label if label else not by_job(rec))]


def by_job(rec: dict) -> bool:
    """The dispatch's agents are a job's, not the driver's (`start` `route`)."""
    return rec.get("route") == "process"


def is_side(rec: dict) -> bool:
    """The dispatch's agents work beside the phases (tak/driver/side.py)."""
    return bool(rec.get("side"))


def recover(ws: Workspace) -> dict | None:
    """Start of `tak next`: a dispatch still `running` has ended. It is ours (the workflow returned, and this is the
    driver's next step), or the driver that sent it is gone: closed from what is on the disk (`close`). Returns a stop
    action if another driver is still live."""
    me, my_pid = driver_id(), driver_pid()
    agents = None
    for w in ws.both():
        for rec in dispatched.open_dispatches(w):
            if by_job(rec):
                continue                    # its job closes it (tak/driver/swarm.py)
            pid = rec.get("driver_pid")
            if rec["driver"] != me and pid != my_pid and proc.alive(pid):
                return {"action": "stop", "why": f"another driver (pid {pid}) is still running workflow {rec['label']}",
                        "fix": f"wait for it, or kill it and re-run; then `tak next --ws {ws.root}` recovers the dispatch"}
            if rec["driver"] != me:
                interrupt(w, "driver_gone", rec["label"])
                continue
            agents = driver_agents() if agents is None else agents
            close(w, rec, agents=agents)
    return None


def last_words(ws: Workspace, phase: str, uid: str) -> str:
    """What the unit's agent said when it last returned in this phase (its result's summary; "" when it said
    nothing or was cut short)."""
    rec = dispatched.newest_of(ws, (phase,), uid)
    return one_line(str(((rec.get("results") or {}).get(uid) or {}).get("summary") or "")) if rec else ""


def was_interrupted(ws: Workspace, phase: str, uid: str) -> bool:
    """True if the last finished-or-interrupted dispatch of this unit in this phase cut it short."""
    rec = dispatched.newest_of(ws, (phase,), uid)
    return uid in rec.get("interrupted_units", []) if rec else False


def last_death(ws: Workspace, phases: tuple[str, ...], uid: str) -> str | None:
    """Why the newest finished dispatch of this unit in `phases` lost it to its agent's own doing (None: it did
    not)."""
    rec = dispatched.newest_of(ws, phases, uid)
    return (rec.get("died") or {}).get(uid) if rec else None


def outside_cuts(ws: Workspace, label: str, cuts: list[dict]) -> None:
    """The times a cause outside the run cut agents of a dispatch its job runs (the process route: a usage limit, the
    API down or refusing), each {at, reason, units, error, waited_s?, gave_up?}: the job waits and starts those units
    again in the same dispatch, or stops the run and leaves it open, so the record's end says nothing of it. Kept on
    the record while it is open (only its job writes it then), for `interruptions`. Nothing is counted for the units."""
    rec = load(ws, label)
    if rec["status"] == "running":
        rec["outside_cuts"] = cuts
        save(ws, rec)


def interruptions(ws: Workspace) -> list[dict]:
    """For status and REPORT.md: every dispatch that lost units to an interruption, and every time an outside cause
    cut agents a job then started again (`outside_cuts`), which the Workflow route tells as a dispatch cut short."""
    out = []
    for rec in dispatched.all_dispatches(ws):
        for c in rec.get("outside_cuts") or []:
            out.append({"phase": rec["phase"], "label": rec["label"], "at": c["at"], "reason": c["reason"],
                        "units": c.get("units") or [],
                        **({"errors": {(c.get("units") or ["?"])[0]: c["error"]}} if c.get("error") else {}),
                        **{k: c[k] for k in ("waited_s", "gave_up") if k in c}})
        units = rec.get("interrupted_units") or []
        if rec["status"] == "interrupted" or units:
            # a label only (it counts nothing): the driver run's end, else what the first agent's error was
            errs = list((rec.get("errors") or {}).values())
            reason = rec.get("reason") or next((k for e in errs if (k := ends.kind(e, ws=ws))), "agents_died")
            out.append({"phase": rec["phase"], "label": rec["label"], "at": rec.get("interrupted_at") or rec.get("finished"),
                        "reason": reason, "units": units,
                        **({"stalled": rec["stalled"]} if rec.get("stalled") else {}),
                        **({"errors": rec["errors"]} if rec.get("errors") else {})})
    return out


def deaths(ws: Workspace) -> list[dict]:
    """For status and REPORT.md: every unit whose agent died of its own doing (counted as a try)."""
    return [{"phase": rec["phase"], "label": rec["label"], "at": rec.get("finished"), "unit": u, "why": why}
            for rec in dispatched.all_dispatches(ws) for u, why in (rec.get("died") or {}).items()]
