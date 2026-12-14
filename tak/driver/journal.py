"""The run log's books: lines added one at a time while the run goes, and the readers of them. Only tak.core here, so
any module may write a line (tak/driver/programs/ends.py, job.py, tak/driver/docs.py) without loading the run log's builder
(tak/cli/report/runlog.py), which reads them all into runlog.json.

.tak/runlog/human.jsonl     `tak log human <minutes> "<what>"`
.tak/runlog/waits.jsonl     each wait on the model's API, written when it starts: the runner's sleeps (`tak wait`,
                            e.g. session limits), a job's before it runs CodeWiki or an agent again, and CodeWiki's own
                            sleeps, read from its log (tak/driver/docs.py)
.tak/runlog/jobs.jsonl      each job's run (tak/driver/job.py)
.tak/runlog/codewiki.jsonl  one per CodeWiki run: the tokens and cost it wrote in its metadata.json
.tak/runlog/kit.jsonl       the kit's version at the run's start and at each resume
.tak/runlog/stopped.jsonl   each time a job that held the run was run again: since when the run stood still
.tak/runlog/runs/<driver run>.json   one per headless driver run, written by tak/cli/report/runlog.py `ingest`
"""

from __future__ import annotations

import os
import time
from pathlib import Path

from tak.core.git import kit_mark, same_kit
from tak.core.util import append_jsonl, now, read_json, read_jsonl
from tak.run.ws import Workspace


def folder(ws: Workspace) -> Path:
    return ws.top.tak / "runlog"


def append(p: Path, rec: dict) -> dict:
    append_jsonl(p, rec, ensure_ascii=False)
    return rec


def log_human(ws: Workspace, minutes: float, what: str) -> dict:
    return append(folder(ws) / "human.jsonl", {"at": now(), "minutes": minutes, "what": what})


def log_wait(ws: Workspace, seconds: float, reason: str) -> dict:
    return append(folder(ws) / "waits.jsonl", {"at": now(), "seconds": seconds, "reason": reason,
                                               "phase": ws.state["phase"]})


def log_job(ws: Workspace, seconds: float, args: str, exit_code: int) -> dict:
    return append(folder(ws) / "jobs.jsonl", {"at": now(), "seconds": round(seconds, 1), "job": args,
                                              "exit": exit_code, "phase": ws.state["phase"]})


def log_codewiki(ws: Workspace, out: Path, side: str, t0: float, ok: bool) -> dict:
    """Keep one CodeWiki run's tokens and cost as soon as it ends (docs.generate). Its metadata.json counts its last
    run only ("modules resumed from disk cost nothing"), so a run cut and resumed, or an `--update`, writes over the
    one before. A metadata.json older than the run (`t0`, its start) is the run before's: this one was cut short."""
    meta = out / "metadata.json"
    fresh = meta.is_file() and meta.stat().st_mtime >= t0
    u = read_json(meta, default={}).get("usage") if fresh else None
    rec = {"at": now(), "side": side, "module": getattr(ws, "module", None), "ok": ok, "out": str(out),
           "seconds": round(time.time() - t0, 1), "usage": u or None}
    if not u:
        rec["why"] = "no usage in metadata.json (an older CodeWiki)" if fresh else \
            "CodeWiki ended before writing metadata.json"
    return append(folder(ws) / "codewiki.jsonl", rec)


# ---------------------------------------------------------------- the kit's version
def log_kit(ws: Workspace, kind: str, idle_from: str | None = None) -> dict:
    """`tak init` (a new run: start; the same command again: resume) keeps the kit's version: runs compare only when
    the kit did not change during them. Every headless driver run calls
    `tak init` too: its line names the driver run (TAK_DRIVER_RUN). A resume with none is a runner, or a session, that
    starts again: `idle_from` is when anything of the run last moved before it (watch.last_trace), and the time from
    then to now is time the run was stopped (runlog `_wall`)."""
    extra = {"driver": d} if (d := os.environ.get("TAK_DRIVER_RUN")) else {}
    if idle_from and not extra:
        extra["idle_from"] = idle_from
    return append(folder(ws) / "kit.jsonl", {"at": now(), "kind": kind, **extra, **kit_mark()})


def kit_summary(ws: Workspace) -> dict:
    """{start, marks (each different version seen, first time), changed}: changed when the kit at a resume, or now,
    differs from the kit at the start."""
    seen = read_jsonl(folder(ws) / "kit.jsonl")
    if not seen:
        return {}
    marks: list[dict] = []
    for m in seen:
        if not any(same_kit(m, x) for x in marks):
            marks.append(m)
    return {"start": seen[0], "marks": marks, "changed": len(marks) > 1}


# ---------------------------------------------------------------- when the run stood still
def log_stopped(ws: Workspace, since: str, why: str) -> dict:
    """The run stood still from `since` to now, and goes on now: a job that held the run is run again
    (tak/driver/job.py `run`). A record of its own, not a line of kit.jsonl: that one is the kit's version at each
    start, and a start by hand in between (the job run by hand, then the runner) moves the run's files, so the
    runner's own `idle_from` only sees the seconds since."""
    return append(folder(ws) / "stopped.jsonl", {"at": now(), "from": since, "why": why})


def stopped_spans(ws: Workspace, since: str, end: str) -> list[tuple[str, str]]:
    """When the run was stopped, within [since, end]: from the last move before a runner (or a session) started again
    to that start (log_kit `idle_from`), and from the end of a job that held the run to its next run (`log_stopped`).
    Two records may tell the same hours (the runner starts again, then runs the job again by itself): spans that
    overlap are one, so no hour is taken off the phases twice."""
    raw = [(k["idle_from"], k["at"]) for k in read_jsonl(folder(ws) / "kit.jsonl") if k.get("idle_from")]
    raw += [(k["from"], k["at"]) for k in read_jsonl(folder(ws) / "stopped.jsonl") if k.get("from")]
    out: list[tuple[str, str]] = []
    for a, b in sorted((max(a, since), min(b, end)) for a, b in raw):
        if a >= b:
            continue
        if out and a <= out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], b))
        else:
            out.append((a, b))
    return out


# ---------------------------------------------------------------- reading the books of this run
def cloned_at(ws: Workspace) -> str:
    """When this workspace was cloned ('' for an original run): a clone counts from then, the original run's
    records came with the copy (tak clone). The top's: a module of a split repo is cloned with it, and only the top's
    state says so."""
    return (ws.top.state.get("cloned") or {}).get("at", "")


def runs(ws: Workspace, inherited: bool = False) -> list[dict]:
    """The driver runs of this workspace (inherited: the original run's, made before it was cloned)."""
    d = folder(ws) / "runs"
    rs = sorted((read_json(p) for p in d.glob("*.json")), key=lambda r: r["at"]) if d.exists() else []
    since = cloned_at(ws)
    return [r for r in rs if (r["at"] < since) == inherited]


def own_lines(ws: Workspace, name: str) -> list[dict]:
    """The lines of book `name` written since this workspace was cloned (all of them for an original run)."""
    since = cloned_at(ws)
    return [x for x in read_jsonl(folder(ws) / name) if x.get("at", "") >= since]
