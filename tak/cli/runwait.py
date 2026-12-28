"""`tak run wait`: wait until a run's runner (scripts/translate.sh) stops, then say where the run stands.

A session of an agent program that has no word for "your background command ended" (Codex: its shell tool polls a
command at most every few minutes, and a model turn is spent each time) starts the runner, which goes on in a session
of its own, and waits with this command, a stretch of minutes at a time. When the runner stops, the run is at one of
the places the runner stops at: the end, config `stop_after`, a review, acceptance cases waiting for keys, or a stop
with its reason. This says which, with what the session needs to act on it: for a review, the words `tak review
--text` prints (tak/phases/common/reviews.py `text`, with how to talk it over).

The runner is going while somebody holds the lock on `<run>.lock`: scripts/translate.sh takes it before it returns and
holds it for as long as it runs (its jobs and agents inherit it). The lock is asked, not a pid: a pid is lost with
the session's context, and the lock needs nothing remembered. Nothing here runs `tak next`, which would offer a job
or close a dispatch the runner is at.

Once the runner stopped, the place is read from the disk in the order the runner reads it (scripts/translate.sh, after
each loop); a stop the disk does not show (a run that failed, a job another process runs) is said from the runner's
log: its last line with a time is `FAILED: ...` (scripts/lib.sh `die`). When it is not, nothing holds the run
(`ready`): the runner ended at a review the person has approved since, or it was stopped, and starting it again goes
on. A session on Codex 0.170.0 approved a review and waited: told "the runner ended without saying why
(killed?)", it took the run for broken and did not start the runner again.

Not covered: a run started without scripts/translate.sh (`tak run` by hand: no lock, no log; this says the run is not
going); a machine without flock(2); a process left over from a runner killed with SIGKILL that still holds the lock
(the run reads as going until it ends; `tak procs sweep` finds it).
"""
from __future__ import annotations

import errno
import fcntl
import os
import re
import time
from collections.abc import Callable
from pathlib import Path

from tak.cli.report.status import status
from tak.core import proc
from tak.core.util import TakError
from tak.driver import job
from tak.phases import machine
from tak.phases.common import reviews
from tak.run.ws import Workspace
from tak.testing import acceptance

FAILED = re.compile(r"^\[[^]]*\] FAILED: ")


def _real(root) -> Path:
    return Path(os.path.realpath(root))


def lock_path(root) -> Path:
    """The runner's lock (scripts/translate.sh: `$OUT.lock`, OUT made absolute)."""
    return Path(f"{_real(root)}.lock")


def log_path(root) -> Path:
    """The runner's log (scripts/translate.sh: `$OUT.log`)."""
    return Path(f"{_real(root)}.log")


def going(root) -> bool:
    """Whether a runner holds the run's lock. Asked with a shared lock let go at once: a runner that starts in that
    instant is told another holds it, and says so."""
    try:
        fd = os.open(lock_path(root), os.O_RDONLY)
    except FileNotFoundError:
        return False
    try:
        fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
    except OSError as e:
        if e.errno in (errno.EWOULDBLOCK, errno.EAGAIN, errno.EACCES):
            return True
        raise
    else:
        fcntl.flock(fd, fcntl.LOCK_UN)
        return False
    finally:
        os.close(fd)


def _lines(root) -> list[str]:
    try:
        return log_path(root).read_text(errors="replace").splitlines()
    except FileNotFoundError:
        return []


def failed(root) -> str | None:
    """The runner's last word when it failed: its last line with a time, `FAILED: ...`, and what follows it."""
    lines = _lines(root)
    # proc.STAMP: a line of the runner's own (scripts/lib.sh `log`)
    stamped = [i for i, line in enumerate(lines) if proc.STAMP.match(line)]
    if stamped and FAILED.match(lines[stamped[-1]]):
        return "\n".join(lines[stamped[-1]:][:30])
    return None


def why_stopped(root) -> str:
    """Why the runner stopped, from its log: its last FAILED line and what follows it, or the end of the log."""
    lines = _lines(root)
    if not lines:
        return f"the runner left no log ({log_path(root)})"
    return failed(root) or (f"the runner ended without saying why (killed?); the end of its log ({log_path(root)}):\n"
                            + "\n".join(lines[-10:]))


def _workspace(root) -> Workspace | None:
    try:
        return Workspace.locate(str(_real(root))).current()
    except TakError:
        return None


def running(root) -> dict:
    """Where a run stands while its runner goes on."""
    ws = _workspace(root)
    out = {"state": "running", "ws": str(_real(root)), "log": str(log_path(root)), "last": _lines(root)[-5:]}
    if ws is None:
        return out | {"phase": None, "job": "the run is being made (no workspace yet)"}
    return out | {"phase": ws.state["phase"], "job": job.text(ws).splitlines()[0]}


def where(root) -> dict:
    """Where a run stands once its runner stopped, in the order scripts/translate.sh reads it."""
    ws = _workspace(root)
    base = {"ws": str(_real(root)), "log": str(log_path(root))}
    if ws is None:
        return base | {"state": "stopped", "why": why_stopped(root)}
    s = status(ws)
    if s["phase"] == "done":
        return base | {"state": "done", "report": str(ws.top.root / "REPORT.md"),
                       "not_finished": s.get("not_finished") or "",
                       "known_failures": s.get("known_failures") or 0,
                       "warnings": (s.get("warnings") or {}).get("total", 0)}
    if s.get("stopped_after"):
        return base | {"state": "stop_after", "phase": s["phase"],
                       "why": f"the run stopped after the {s['stopped_after']} phase (config stop_after)",
                       "go_on": "start the runner again with --stop-after '' (or a later phase)"}
    if kind := s.get("review"):
        r = machine.review(ws, kind)
        return base | {"state": "review", "kind": kind, "text": reviews.text(r, ws.root)}
    needs = ws.tak / "acceptance" / "NEEDS.md"
    if (ws.state["phase"] == "tests" and not ws.config.get("yolo") and needs.exists()
            and acceptance.checks.waiting_for_human(ws)):
        return base | {"state": "needs", "file": str(needs),
                       "why": "acceptance cases need keys, logins or services this machine lacks",
                       "fix": f"the person fills {ws.tak / 'secrets.env'} (or logs in), or skips them: tak "
                              f"acceptance skip unmet --reason '...' --ws {ws.root}; then start the runner again"}
    if why := failed(root):
        return base | {"state": "stopped", "phase": ws.state["phase"], "why": why, "job": job.text(ws)}
    return base | {"state": "ready", "phase": ws.state["phase"],
                   "why": "nothing holds the run, and its runner is not going: it ended at a review that is approved "
                          "now, or it was stopped",
                   "go_on": "start the runner again (the same command resumes the run)"}


def wait(root, minutes: float, *, poll: float = 5.0, sleep: Callable[[float], None] = time.sleep,
         now: Callable[[], float] = time.monotonic) -> dict:
    """Wait at most `minutes` for the runner of the run at `root` to stop: where the run stands then (`where`), or
    `running` when the time is up first."""
    end = now() + minutes * 60
    while going(root):
        left = end - now()
        if left <= 0:
            return running(root)
        sleep(min(poll, left))
    return where(root)


def text(d: dict) -> str:
    """The answer for a session to read: its first line is `state: <state>`."""
    st = d["state"]
    head = f"state: {st}"
    if st == "running":
        body = [f"phase: {d['phase'] or '-'}", d["job"], f"log: {d['log']}", *d["last"]]
    elif st == "done":
        body = [f"report: {d['report']}"]
        if d.get("not_finished"):
            body.append("the new code is NOT FINISHED (REPORT.md, Not finished)")
        if d["known_failures"]:
            body.append(f"delivered with {d['known_failures']} known failures (REPORT.md, Known failures)")
        if d["warnings"]:
            body.append(f"{d['warnings']} warnings (REPORT.md, How far to trust this delivery)")
    elif st in ("stop_after", "ready"):
        body = [d["why"], d["go_on"]]
    elif st == "review":
        body = [d["text"]]
    elif st == "needs":
        body = [f"{d['why']}: read {d['file']}", d["fix"]]
    else:
        body = [d["why"], *([d["job"]] if d.get("job") else []), f"log: {d['log']}"]
    return "\n".join([head, *body])
