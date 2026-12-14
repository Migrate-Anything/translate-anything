"""Per-repo run log: the same fields for every run, so runs can be compared later.

.tak/runlog/runs/<driver run>.json   one per headless driver run (`tak runlog ingest`, called by the runner when a
                                     driver run ends, when the runner is stopped in the middle of one, and, for a
                                     log still unread, when the runner starts: `ingest_unread`)
.tak/runlog/*.jsonl                  the books written while the run goes (human hours, waits, jobs, CodeWiki runs,
                                     the kit's version, stops): tak/driver/journal.py
.tak/runlog.json                    everything, in one fixed shape (`build`, run by `tak report`)

Cost: a driver run's own count holds the exact cost per model for the whole session, workflow agents included
(for Claude Code, its log's `result` line; what a driver's log and transcripts tell is read by the driver's reader,
tak/driver/programs/claude_code.py `driver_run`, and this module names no key of them). Each agent's share is split from it
by its weighted tokens (from its transcript). The
weights are Claude's price ratios (tak/driver/pricing.py `WEIGHTS`), the same for every model, so no price table is
needed. Claude Code writes its `result` lines when its process ends (seen in a
real log: all eleven on its last lines, with one total), so a run killed in the middle has none and is estimated:
the cost per weighted token seen in this workspace's other runs, else config `prices`; marked `estimated`.
A model Claude Code has no price for (`costBasis: unknown`: a model behind a gateway, config `models.map`) is
priced from its tokens with config `prices` (key = the model name, or a part of it); with no price there, Claude
Code's guess is kept and the model is listed as `unpriced`. CodeWiki calls its model's API itself, so its tokens are
in no driver log: its own count (metadata.json `usage`) is kept after each of its runs and added in (`_codewiki`).

The process route (tak/driver/swarm.py) has no driver: each agent is a process of its own, and its count is its own,
read from its log by the reader of the run's agent program (tak/driver/programs/usage.py has the shape). Nothing is split
there, so Claude's ratios above are the Workflow route's alone (its driver is always Claude Code). The job writes a
row per agent into the dispatch record (`process_rows`); the run's totals add them up, over every module of a split
repo (`_process`). A program that prints no cost is priced with config `prices`; one that prints no tokens (a card
with no reader) leaves its agents `not measured`, never $0. Every cost is the price list's: an account on a plan pays
its plan.

No number is never 0. A sum none of whose parts has a cost is None (tak/driver/pricing.py `Usd`), and REPORT.md says
it in words; how the calls went (the models that answered, the tools, the compactions, the time waiting on the model)
is, on the process route, what each agent's log says by its reader's `calls`, and None when no log says it
(`_calls`); a test round that ran no test has no pass rate (`rounds.no_rate`).

Not covered: an agent's row written before a number was kept in it stays without it (the report says "not
measured"); a number the agent program itself reports wrong.
"""

from __future__ import annotations

import datetime as dt
import json
import re
import subprocess
from collections import defaultdict
from pathlib import Path

from tak import __version__
from tak.core import git
from tak.core.util import (
    PLUGIN_ROOT,
    TakError,
    now,
    read_json,
    read_jsonl,
    rmtree,
    run_proc,
    seconds_between,
    slug,
    write_json,
)
from tak.driver import agentrows, dispatch, frozen, journal, pricing, swarm
from tak.driver.modeltable import table
from tak.driver.programs import ends, harness, usage
from tak.phases.build import verify
from tak.run import dispatched
from tak.run.codefiles import scan_markers
from tak.run.models import DEFAULT_MODELS, phase_key, small_leaf, user_models
from tak.run.ws import Workspace
from tak.source import analyze, loc
from tak.source.analyze import keptbook
from tak.testing import acceptance, kept, leftout, mixedbook, rounds
from tak.testing.diff import difftest
from tak.testing.target import review
from tak.testing.translated import owntests, sourcelist, testmap, tests, testunits

SCHEMA = 1


def path(ws: Workspace) -> Path:
    return ws.top.tak / "runlog.json"


# ---------------------------------------------------------------- one driver run
def _dispatches(ws: Workspace) -> list[tuple[Workspace, dict]]:
    """Every dispatch record of the whole repo, (workspace, record), in the order they were sent: the top's and, in a
    repo split in modules, every module folder's (each keeps its own; a module's agents cost the run all the same). The
    workspace given may be a module at work (`tak driver ended` reads the log there): the run is still the top's."""
    out = [(w, rec) for w in ws.whole_run() for rec in dispatched.all_dispatches(w)]
    return sorted(out, key=lambda x: (x[1]["started"], x[1]["label"]))


def _match_dispatches(ws: Workspace, run: str, workflows: list[list[dict]]) -> dict[tuple[Workspace, str], list[dict]]:
    """(workspace, label) of the dispatch record -> its agents. Workflows and records of this run, in the whole repo
    (`_dispatches`), are matched in order, by phase and unit ids (a workflow's agent labels are `<phase>:<unit>`).
    A dispatch whose agents a job started is no workflow's: its job books its agents (tak/driver/swarm.py)."""
    recs = [(w, r) for w, r in _dispatches(ws) if r.get("driver") == run and not dispatch.by_job(r)]
    used, out = set(), {}
    for agents in workflows:
        units = {}
        for a in agents:
            ph, _, uid = a["label"].partition(":")
            units[uid] = ph
        for w, r in recs:
            key = (w.module or "", r["label"])
            if key not in used and set(units.values()) == {r["phase"]} and set(units) <= set(r["units"]):
                used.add(key)
                out[(w, r["label"])] = list(agents)
                break
    return out


def _api_words(ws: Workspace):
    """How tak/driver/programs/ends.py sorts an error of the model's API a transcript holds: text -> (HTTP status, kind)."""
    return lambda err: (ends.api_status(err, ws)[1], ends.kind(err, ws=ws, api=True))


def _end(end: dict, ws: Workspace | None = None) -> dict:
    """How one turn of a driver run ended, in its program's own words (the driver's reader's `driver_run`: a run has
    a turn for the first prompt, then one per workflow's completion notice). `kind`, `error`: when it ended on an
    error, how the model's API's words sort (None: no failed call) and what it said."""
    out = dict(end["said"])
    if end["error"]:
        text, status = end["error"]
        out |= {"kind": ends.kind(text, status, ws), "error": text[:300]}
    return out


def _write_events(p: Path, events: list[dict]) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("".join(json.dumps(e, ensure_ascii=False) + "\n" for e in events))


def _sums(us: list[dict]) -> dict:
    """The driver's and its agents' transcripts together: messages per model that answered and per model asked,
    context compactions (and in how many transcripts), tools called and failed."""
    out = {"answered": defaultdict(int), "requested": defaultdict(int), "tools": defaultdict(int)}
    for u in us:
        for k, tot in out.items():
            for m, n in u[k].items():
                tot[m] += n
    return {**{k: dict(v) for k, v in out.items()}, "compactions": sum(u["compactions"] for u in us),
            "compacted_transcripts": sum(1 for u in us if u["compactions"]),
            "tool_errors": sum(u["tool_errors"] for u in us)}


def ingest(ws: Workspace, log: Path, why: str = "") -> dict:
    """Read one driver run's log and transcripts: write runs/<run>.json, and each agent's model, tokens,
    time and cost into the dispatch record that sent it out, the top's or a module's (`_dispatches`). What the log
    and the transcripts tell is read by the driver's reader (tak/driver/programs/ends.py `runtime`, its `driver_run`): the
    shape of a program's files is that reader's alone. Here its agents are placed and priced."""
    run = log.stem
    said = ends.runtime().driver_run(log, _api_words(ws))
    end = said["total"]         # the run's own count of its cost and time: None for a run cut before it wrote one

    agents = []          # ((workspace, dispatch label) or None, workflow agent entry, usage)
    by_label = _match_dispatches(ws, run, said["workflows"])
    seen = set()
    for key, ags in by_label.items():
        for a in ags:
            seen.add(a["id"])
            agents.append((key, a, a["usage"]))
    for wf in said["workflows"]:
        for a in wf:
            if a["id"] not in seen:
                agents.append((None, a, a["usage"]))
    driver = said["driver"]

    # weight per model: agents + driver (the driver's from its transcript, else what the run's count per model leaves)
    mu = said["models"]
    rates = {} if end is not None else pricing.rates(ws, run)
    known = list(mu) or list(rates)
    agents = [(label, a, u and {**u, "model": pricing.same_model(u["model"] or a["model"], known)})
              for label, a, u in agents]
    weight = defaultdict(float)
    for _, _a, u in agents:
        if u:
            weight[u["model"]] += u["weight"]
    models = {}
    for m, v in mu.items():
        # the cache writes by how long they are kept, when the run's count says so (a driver's own are the 1-hour
        # kind, its workflows' agents' the 5-minute kind; all of them once went under `cw5m`)
        t = v["tokens"]
        models[m] = {"cost_usd": v["cost_usd"], "tokens": t,
                     "weight": sum(pricing.WEIGHTS[k] * n for k, n in t.items()),
                     "context_window": v["context_window"], "max_output_tokens": v["max_output_tokens"]}
        if v["unknown_price"]:
            p = pricing.price(ws, m)
            models[m] |= {"cost_usd": pricing.priced(p, t), "priced_by": "config"} if p else {"unpriced": True}
    repriced = any(v.get("priced_by") for v in models.values())
    drv_model = pricing.same_model((driver or {}).get("model") or said["model"], known)
    if driver:
        weight[drv_model] += driver["weight"]
    else:
        for m, v in models.items():
            weight[m] = max(weight[m], v["weight"])
    estimated = end is None
    if estimated:
        for m in list(weight):
            r = rates.get(m) or pricing.price_rate(ws, m)
            models[m] = {"cost_usd": weight[m] * r, "weight": weight[m], "estimated": True}
    rate = {m: (models[m]["cost_usd"] / weight[m]) if m in models and weight[m] else 0.0 for m in weight}
    for m in weight:
        if m in models:
            models[m]["weight"] = weight[m]     # what the split used, so later estimates use the same scale

    traj = journal.folder(ws) / "trajectories" / run     # the steps of the driver and each agent (ingest again: anew)
    if traj.exists():
        rmtree(traj)
    if driver:
        _write_events(traj / "driver.jsonl", driver["events"])

    per_dispatch = defaultdict(dict)
    agent_cost = 0.0
    for label, a, u in agents:
        m = (u or {}).get("model") or pricing.same_model(a["model"], known)
        cost = (u["weight"] * rate.get(m, 0.0)) if u else None
        agent_cost += cost or 0.0
        row = {"model": m, "effort": (u or {}).get("effort"), "tokens": (u or {}).get("tokens") or a["tokens"],
               "duration_ms": a["duration_ms"], "state": a["state"],
               "cost_usd": round(cost, 6) if cost is not None else None,
               **({"error": a["error"], **agentrows.api_error(a["error"], ws)} if a["error"] else {})}
        if u:
            f = traj / f"{slug(a['label'])}-{a['id']}.jsonl"
            _write_events(f, u["events"])
            row |= {"version": u["version"], "answered": u["answered"], "compactions": u["compactions"],
                    "api_ms": u["api_ms"], "tools": u["tools"], "tool_errors": u["tool_errors"],
                    "prompt_chars": len(u["prompt"] or ""), "prompt": (u["prompt"] or "")[:1000],
                    "trajectory": str(f.relative_to(ws.top.tak))}
        if label:
            per_dispatch[label][a["label"].partition(":")[2]] = row
    for (w, label), rows in per_dispatch.items():
        rec = dispatch.load(w, label)
        rec["agents"] = {**(rec.get("agents") or {}), **rows}
        rec["run"] = run
        write_json(dispatch.path(w, rec["phase"], label), rec)

    total = end["cost_usd"] if end is not None and not repriced else sum(v["cost_usd"] for v in models.values())
    end = end or {}
    out = {"run": run, "log": str(log), "why": why, "session": said["session"], "driver_model": drv_model,
           "estimated": estimated, "cost_usd": total, "driver_cost_usd": round(max(0.0, total - agent_cost), 6),
           "duration_ms": end.get("duration_ms"), "num_turns": end.get("num_turns"),
           # The run's own time, from its log's clock: `duration_ms` times the last turn only, and a driver that waits
           # on a workflow ends a turn each time it is woken (dozens of turns over hours, the last one of seconds).
           "started_at": _iso(said["first_at"]), "ended_at": _iso(said["last_at"]),
           "wall_ms": round((said["last_at"] - said["first_at"]) * 1000) if said["first_at"] is not None else None,
           # Sum model-wait time across the driver and concurrent agents; this may exceed elapsed wall time.
           "duration_api_ms": end.get("duration_api_ms"),
           "claude_code_version": said["version"],
           "driver_effort": (driver or {}).get("effort"),
           "prompt": said["prompt"],                                # what tak asked the driver this time
           "ends": [_end(x, ws) for x in said["ends"]], "models": models,
           **_sums([u for _, _, u in agents if u] + ([driver] if driver else [])),
           "trajectories": str(traj.relative_to(ws.top.tak)) if traj.exists() else None,
           "agents": len(agents), "agents_without_transcript": sum(1 for _, _, u in agents if not u),
           # a module's label after its id: two folders' labels may be the same (`<phase>_<time>`)
           "dispatches": sorted(f"{w.module}/{lb}" if w.module else lb for w, lb in per_dispatch), "at": now()}
    write_json(journal.folder(ws) / "runs" / f"{run}.json", out)
    return out


def driver_logs(ws: Workspace, beside: Path | None = None) -> list[Path]:
    """The logs of the run's driver runs: `<OUT>.run<MMDD-HHMMSS>-<n>.log` next to the workspace, the name
    scripts/translate.sh gives each one. Looked for next to the top's folder and next to `beside`, the workspace's path
    as the caller wrote it (the runner names its logs after `$OUT` as typed, which may be a link to the folder)."""
    out: dict[Path, Path] = {}
    for top in {ws.top.root, *([Path(beside)] if beside else [])}:
        name = re.compile(rf"^{re.escape(top.name)}\.run\d{{4}}-\d{{6}}-\d+\.log$")
        d = top.parent
        for p in sorted(d.iterdir()) if d.is_dir() else ():
            if name.match(p.name) and p.is_file():
                out.setdefault(p.resolve(), p)
    return sorted(out.values(), key=lambda p: p.name)


def ingest_unread(ws: Workspace, beside: Path | None = None, why: str = "stopped") -> list[dict]:
    """Read into the run log each driver run whose log has no record yet (`driver_logs`): the runner reads one when
    its driver run ends (`tak driver ended`) or when the runner is stopped in the middle of it (its trap), but a runner
    killed outright, or a machine turned off, left the log unread, and with it the cost of the run and its agents.
    The runner calls this when it starts. A log is read when a record has its name or its session: a workspace renamed
    with its logs (`out` to `out.r1`) keeps its records under the old names, and reading them again would count their
    cost twice. A log with no session (the driver died before Claude Code started it) has nothing to read."""
    ws = ws.top
    d = journal.folder(ws) / "runs"
    recs = [read_json(p) for p in d.glob("*.json")] if d.exists() else []
    runs_, sessions = {r.get("run") for r in recs}, {r.get("session") for r in recs} - {None}
    out = []
    for log in driver_logs(ws, beside):
        if log.stem in runs_:
            continue
        session = ends.runtime().session(log)
        if not session:
            out.append({"run": log.stem, "skipped": "no session"})
            continue
        if session in sessions:
            continue
        try:
            r = ingest(ws, log, why)
        except Exception as e:      # the cost of one run must not stop the run  # noqa: BLE001
            out.append({"run": log.stem, "error": f"{type(e).__name__}: {e}"[:300]})
            continue
        sessions.add(session)
        out.append({"run": r["run"], "cost_usd": r["cost_usd"], "estimated": r["estimated"]})
    return out


def _iso(t: float | None) -> str | None:
    return dt.datetime.fromtimestamp(t, dt.timezone.utc).isoformat(timespec="seconds") if t is not None else None


def _driver_ms(r: dict) -> float:
    """One driver run's time: its log's first to its last time; a run read before that was kept, or a log with no
    time in it, has only its turns' own times (each `result`), which leave out the waits between them."""
    if r.get("wall_ms") is not None:
        return r["wall_ms"]
    return sum(e.get("duration_ms") or 0 for e in r.get("ends") or []) or r.get("duration_ms") or 0


# ---------------------------------------------------------------- CodeWiki
def _codewiki_runs(ws: Workspace) -> list[dict]:
    """The CodeWiki runs of this workspace. With no codewiki.jsonl (the docs were written before `tak init`, or
    copied in): what each metadata.json says of its last run, the source's and each
    module's (none for a clone: the original run's)."""
    if (journal.folder(ws) / "codewiki.jsonl").exists():
        return journal.own_lines(ws, "codewiki.jsonl")
    if journal.cloned_at(ws):
        return []
    top = ws.top
    outs = [w.source_docs for w in top.whole_run()]
    return [{"from": "metadata", "out": str(d), "usage": read_json(d / "metadata.json").get("usage")}
            for d in outs if (d / "metadata.json").is_file()]


def _codewiki(ws: Workspace, known=()) -> dict:
    """CodeWiki's tokens and cost per model, in the run log's shape. CodeWiki counts input tokens with the cache
    reads and writes in them (OpenAI's way); the run log, Claude Code's way, without. A model CodeWiki has no price
    for is priced with config `prices`, else listed as `unpriced`: CodeWiki's own sum leaves those calls out, so a
    model whose calls all had no price has no cost at all (None), never $0. A run with no usage is counted, never as
    $0. `known`: the driver runs' model names, so a model answering without its gateway's provider part is one model."""
    by_model = defaultdict(lambda: {"calls": 0, "cost_usd": None, "tokens": {k: 0 for k in pricing.WEIGHTS}})
    unpriced, runs_, not_measured = set(), 0, 0
    for r in _codewiki_runs(ws):
        u = r.get("usage")
        if not u:
            not_measured += 1
            continue
        runs_ += 1
        for m, v in (u.get("by_model") or {}).items():
            t = usage.inclusive(v.get("input_tokens"), v.get("cache_read_tokens"), v.get("cache_write_tokens"),
                                 v.get("output_tokens"))
            g = by_model[pricing.same_model(m, known)]
            g["calls"] += v.get("calls", 0)
            for k, n in t.items():
                g["tokens"][k] += n
            if not v.get("unpriced_calls"):
                cost = v.get("cost_usd", 0.0)
            elif p := pricing.price(ws, m):
                cost = pricing.priced(p, t)
                g["priced_by"] = "config"
            else:
                unpriced.add(pricing.same_model(m, known))
                cost = v.get("cost_usd", 0.0) if v["unpriced_calls"] < v.get("calls", 0) else None
            if cost is not None:
                g["cost_usd"] = (g["cost_usd"] or 0.0) + cost
    tokens = {k: sum(g["tokens"][k] for g in by_model.values()) for k in pricing.WEIGHTS}
    total = pricing.Usd()
    for g in by_model.values():
        total.add(g["cost_usd"], "unpriced")
    return {"runs": runs_, "not_measured": not_measured, "calls": sum(g["calls"] for g in by_model.values()),
            "cost_usd": total.rounded(6), "tokens": tokens,
            "by_model": {m: {**g, "cost_usd": None if g["cost_usd"] is None else round(g["cost_usd"], 6)}
                         for m, g in by_model.items()},
            "unpriced": sorted(unpriced)}


def codewiki_usd(ws: Workspace) -> float | None:
    """What CodeWiki's runs cost, None when it ran and no call of it has a price."""
    return _codewiki(ws)["cost_usd"]


# ---------------------------------------------------------------- the whole run
def _git_sha(d: Path) -> str | None:
    """The commit a repo is at; None in a folder that is no repo, and in a repo with no commit yet (there git prints
    the word `HEAD` and fails)."""
    return (git.out(d, "rev-parse", "HEAD") or "").strip() or None


def _overlap(a: str, b: str, spans: list[tuple[str, str]]) -> float:
    return sum(max(0.0, seconds_between(max(a, s), min(b, e))) for s, e in spans if s < b and e > a)


def _wall(ws: Workspace, end: str) -> dict:
    """Return total and per-phase wall hours, excluding periods when the run was stopped."""
    hist = ws.state.get("history", [])
    since = max(journal.cloned_at(ws), ws.state["created"])
    stopped = journal.stopped_spans(ws, since, end)
    per = defaultdict(float)
    for h, nxt in zip(hist, [*hist[1:], {"at": end}]):
        if nxt["at"] > since:                                   # a clone: only the time since it was made
            a = max(h["at"], since)
            per[h["phase"]] += seconds_between(a, nxt["at"]) - _overlap(a, nxt["at"], stopped)
    waits = journal.own_lines(ws, "waits.jsonl")
    wait_by = defaultdict(float)
    for w in waits:
        wait_by[w["reason"]] += w["seconds"]
    lock_wait, lock_held = defaultdict(float), defaultdict(float)   # Workspace.lock's records, per lock
    for x in journal.own_lines(ws, "locks.jsonl"):
        lock_wait[x["lock"]] += x["wait"]
        lock_held[x["lock"]] += x["held"]
    rs = journal.runs(ws)
    review = ws.state.get("deps", {})
    # agents at work beside the phases (tak/driver/side.py): their hours run while a phase's do, so they are told
    # apart, by the phase of their dispatch (a dispatch still open: until `end`)
    side = defaultdict(float)
    for _, rec in _dispatches(ws):
        if dispatch.is_side(rec) and (rec.get("finished") or end) > since:
            side[rec["phase"]] += seconds_between(max(rec["started"], since), rec.get("finished") or end)
    return {"total_hours": round(seconds_between(since, end) / 3600, 3),
            **({"side_hours": {k: round(v / 3600, 3) for k, v in side.items()}} if side else {}),
            "stopped_hours": round(sum(seconds_between(a, b) for a, b in stopped) / 3600, 3),
            "per_phase_hours": {k: round(v / 3600, 3) for k, v in per.items() if k != "done"},
            "driver_hours": round(sum(_driver_ms(r) for r in rs) / 3.6e6, 3),
            "driver_runs": len(rs),
            "jobs_hours": round(sum(j["seconds"] for j in journal.own_lines(ws, "jobs.jsonl")) / 3600, 3),
            "jobs": len(journal.own_lines(ws, "jobs.jsonl")),
            "waits_hours": {k: round(v / 3600, 3) for k, v in wait_by.items()},
            "lock_wait_hours": {k: round(v / 3600, 3) for k, v in lock_wait.items()},
            "lock_held_hours": {k: round(v / 3600, 3) for k, v in lock_held.items()},
            "deps_review_hours": round(seconds_between(review["review_at"], review["approved"]) / 3600, 3)
            if review.get("review_at") and isinstance(review.get("approved"), str) else None,
            "acceptance_review_hours": round(seconds_between(acc["review_at"], acc["resolved_at"]) / 3600, 3)
            if (acc := ws.state.get("acceptance", {})).get("review_at") and acc.get("resolved_at") else None,
            # the top's and every module's (a module's own key only there: a run in one piece reads as before)
            "interruptions": [{k: i[k] for k in ("phase", "at", "reason")} | {"units": len(i["units"])}
                              | ({"module": w.module} if w.module else {})
                              for w in ws.whole_run() for i in dispatch.interruptions(w)]}


def _process(ws: Workspace, live: bool = True) -> list[tuple[Workspace, dict, str, dict]]:
    """The agents of the process route, (workspace, dispatch record, unit, row), in the whole repo: the top and, in a
    repo split in modules, every module (their records are their own; a module's agent costs the run all the same).
    A record the job closed has its rows (`process_rows`); one still open, or closed by someone else before the job
    could write them, has them made now from the job's book (an agent still at work: what its log says so far; not
    with `live` False, which reads no agent's log: `tak status`, asked again and again while a run goes)."""
    out = []
    for w, rec in _dispatches(ws):
        if not dispatch.by_job(rec):
            continue
        rows = dict(rec.get("agents") or {})
        if rec["status"] == "running" or any(u not in rows for u in rec["units"]):
            book = read_json(swarm.log_dir(w, rec["label"]) / swarm.BOOK, default={}) or {}
            try:
                card = harness.of(w) if live and rec["status"] == "running" else None
            except TakError:
                card = None
            rows = {**agentrows.process_rows(w, rec, book, card, book.get("version")), **rows}
        out += [(w, rec, uid, row) for uid, row in rows.items()]
    return out


def process_split(ws: Workspace, live: bool = True) -> tuple[list, list]:
    """The process route's agents of this run, and those of the run it was cloned from (started before the clone: a
    dispatch may be at work when the clone is made, so each agent is placed by its own start)."""
    since, mine, before = journal.cloned_at(ws), [], []
    for x in _process(ws, live):
        (mine if (x[3].get("started") or x[1]["started"]) >= since else before).append(x)
    return mine, before


def _cost(ws: Workspace) -> dict:
    """The run's cost and tokens: the driver runs', the process route's agents' and CodeWiki's, in total, per model,
    per phase and per phase, agent and model. Every amount is added by `pricing.Usd`: one with parts and no number
    among them is None, never 0 (`unpriced`, `per_phase_missing` and each row's `unpriced` / `not_measured` say why)."""
    rs = journal.runs(ws)
    mine, before = process_split(ws)
    total, per_model, tokens = pricing.Usd(), defaultdict(pricing.Usd), defaultdict(lambda: defaultdict(int))
    lacking = {"unpriced": 0, "not_measured": 0}         # the process route's agents with no cost, by why
    for r in rs:
        total.add(r["cost_usd"] or 0)
        for m, v in r.get("models", {}).items():
            per_model[m].add(v["cost_usd"])
            for k, n in (v.get("tokens") or {}).items():
                tokens[m][k] += n
    for _, _, _, a in mine:                      # an agent of its own: its count is its own, not a share of a driver's
        cost, why = pricing.agent_cost(a)
        total.add(cost, why)
        if cost is None:
            lacking[why] += 1
        for m, g in (a.get("models") or {}).items():
            per_model[m].add(g.get("cost_usd"), "unpriced")
            for k, n in (g.get("tokens") or {}).items():
                tokens[m][k] += n
    groups = defaultdict(lambda: {"units": set(), "agents": 0, "cost": pricing.Usd(), "agent_hours": 0.0,
                                  "tokens": defaultdict(int), "effort": set()})
    per_phase = defaultdict(pricing.Usd)
    spaces_: dict[str, Workspace] = {}

    def add(w: Workspace, rec: dict, uid: str, a: dict) -> None:
        p = phase_key(rec["phase"])
        agent = (rec.get("models") or {}).get(uid, {}).get("agent", "?")
        g = groups[(p, agent, a.get("model") or "?")]
        g["units"].add((w.module or "", rec["phase"], uid))
        spaces_[w.module or ""] = w
        g["agents"] += 1
        g["cost"].add(*pricing.agent_cost(a))
        g["agent_hours"] += (a.get("duration_ms") or 0) / 3.6e6
        g["effort"].add(a.get("effort") or "?")
        for k, n in (a.get("tokens") or {}).items() if isinstance(a.get("tokens"), dict) else []:
            g["tokens"][k] += n
        per_phase[p].add(*pricing.agent_cost(a))
    for w, rec in _dispatches(ws):              # the driver's workflows' agents, the top's and every module's
        if rec["started"] < journal.cloned_at(ws) or dispatch.by_job(rec):
            continue                                # the original run's agents; the process route's are below
        for uid, a in (rec.get("agents") or {}).items():
            add(w, rec, uid, a)
    for w, rec, uid, a in mine:
        add(w, rec, uid, a)
    rows = []
    for (p, agent, m), g in sorted(groups.items(), key=lambda x: x[0]):
        ok = sum(spaces_[m].is_done(ph, uid) for m, ph, uid in g["units"])
        rows.append({"phase": p, "agent": agent, "model": m, "effort": sorted(g["effort"]),
                     "units": len(g["units"]), "units_ok": ok,
                     "pass_rate": round(ok / len(g["units"]), 4) if g["units"] else None,
                     "agent_runs": g["agents"],
                     # agents with no cost are not free: no cost when none of them has one
                     "cost_usd": g["cost"].rounded(), **g["cost"].missing,
                     "agent_hours": round(g["agent_hours"], 3), "tokens": dict(g["tokens"])})
    if rs:                                       # no driver run was read: no driver cost, not $0
        per_phase["driver"].add(sum(r.get("driver_cost_usd") or 0 for r in rs))
    cw = _codewiki(ws, {m for r in rs for m in r.get("models", {})} | {m for x in mine for m in x[3].get("models") or {}})
    if cw["runs"] or cw["not_measured"]:
        if cw["runs"]:
            total.add(cw["cost_usd"], "unpriced")
        per_phase["codewiki"].add(cw["cost_usd"] if cw["runs"] else None, "unpriced" if cw["runs"] else "")
        for m, g in cw["by_model"].items():
            per_model[m].add(g["cost_usd"], "unpriced")
            for k, n in g["tokens"].items():
                tokens[m][k] += n
    unpriced = sorted({m for r in rs for m, v in r.get("models", {}).items() if v.get("unpriced")} | set(cw["unpriced"])
                      | {m for x in mine for m, g in (x[3].get("models") or {}).items() if g.get("unpriced")})
    share = {m: round(t.get("cr", 0) / d, 4) for m, t in tokens.items()
             if (d := sum(t.get(k, 0) for k in ("in", "cw5m", "cw1h", "cr")))}
    old = pricing.Usd()
    for r in journal.runs(ws, inherited=True):
        old.add(r["cost_usd"] or 0)
    for x in before:
        old.add(*pricing.agent_cost(x[3]))
    return {"total_usd": total.rounded(),
            "estimated": any(r.get("estimated") for r in rs) or any(x[3].get("estimated") for x in mine),
            "unpriced": unpriced,
            "cache_read_share": share,          # of each model's input tokens, read from the cache
            "per_model_usd": {m: v.rounded() for m, v in per_model.items()},
            "per_phase_usd": {k: v.rounded() for k, v in per_phase.items()},
            # the agents (CodeWiki's runs) with no cost in a phase, by why; only the phases that have some
            "per_phase_missing": {k: v.missing for k, v in per_phase.items() if v.missing},
            "tokens_per_model": {m: dict(v) for m, v in tokens.items()},
            "per_phase_agent_model": rows, "codewiki": cw,
            **({"process_agents": len(mine), "not_measured_agents": lacking["not_measured"],
                "unpriced_agents": lacking["unpriced"]} if mine else {}),
            **({"inherited": {"from": ws.state["cloned"].get("from"), "at": journal.cloned_at(ws),
                              "total_usd": old.rounded()}}
               if journal.cloned_at(ws) else {})}


def _guard(ws: Workspace) -> dict:
    return frozen.counts(ws)


CALLS = ("api_hours", "answered", "tools", "compactions")       # what a run says of its calls, each measured or not


def _calls(ws: Workspace) -> dict:
    """How the calls to the model went, over the driver runs and their agents and the agents of the process route:
    time waiting on the model, the models that answered and the ones asked, context compactions, tools, the API
    errors by kind, and the agent programs with their versions (`harnesses`: the driver's, and each card's of the
    process route; the driver's agents run inside it). A driver run has every one of them (its transcripts); an agent
    of the process route has what its program's log says (`process_rows`). One that nothing of the run says is None,
    never 0, and `not_measured` counts, for each, the agents of the process route whose log did not say it."""
    rs = journal.runs(ws)
    mine, _ = process_split(ws)
    agg = {"answered": defaultdict(int), "requested": defaultdict(int), "tools": defaultdict(int)}
    errors = defaultdict(int)
    have, lack = {k: bool(rs) for k in CALLS}, {k: 0 for k in CALLS}
    api_ms = sum(r.get("duration_api_ms") or 0 for r in rs)
    compactions = sum(r.get("compactions") or 0 for r in rs)
    compacted = sum(r.get("compacted_transcripts") or 0 for r in rs)
    tool_errors = sum(r.get("tool_errors") or 0 for r in rs)
    for r in rs:
        for k, tot in agg.items():
            for m, n in (r.get(k) or {}).items():
                tot[m] += n
        for e in r.get("ends") or []:
            if e.get("kind"):
                errors[f"driver {e['kind']}"] += 1
    for _, rec in _dispatches(ws):
        if rec["started"] >= journal.cloned_at(ws) and not dispatch.by_job(rec):
            for a in (rec.get("agents") or {}).values():
                if a.get("api_error_kind"):
                    errors[f"agent {a['api_error_kind']}"] += 1
    progs = defaultdict(lambda: {"versions": set(), "driver": False, "agents": 0})
    for r in rs:
        progs[harness.DRIVER]["driver"] = True
        if r.get("claude_code_version"):
            progs[harness.DRIVER]["versions"].add(r["claude_code_version"])
    for _, _, _, a in mine:
        # each try that ended on the API; a row written before rows had `api_errors` says its last try's alone
        for kind, n in (a.get("api_errors") or ({a["api_error_kind"]: 1} if a.get("api_error_kind") else {})).items():
            errors[f"agent {kind}"] += n
        g = progs[a.get("harness") or "?"]
        g["agents"] += 1
        if a.get("version"):
            g["versions"].add(a["version"])
        got = {"api_hours": a.get("api_ms"), "answered": a.get("answered"), "tools": a.get("tools"),
               "compactions": a.get("compactions")}
        for k, v in got.items():
            have[k] = have[k] or v is not None
            lack[k] += v is None
        api_ms += a.get("api_ms") or 0
        for k in ("answered", "tools"):
            for m, n in (got[k] or {}).items():
                agg[k][m] += n
        tool_errors += a.get("tool_errors") or 0
        compactions += a.get("compactions") or 0
        compacted += bool(a.get("compactions"))
    return {"api_hours": round(api_ms / 3.6e6, 3) if have["api_hours"] else None,
            "answered": dict(agg["answered"]) if have["answered"] else None, "requested": dict(agg["requested"]),
            "tools": dict(agg["tools"]) if have["tools"] else None,
            "compactions": compactions if have["compactions"] else None,
            "compacted_transcripts": compacted if have["compactions"] else None,
            "tool_errors": tool_errors if have["tools"] else None, "api_errors": dict(errors),
            **({"not_measured": nm} if (nm := {k: n for k, n in lack.items() if n}) else {}),
            "claude_code_versions": sorted({r["claude_code_version"] for r in rs if r.get("claude_code_version")}),
            "harnesses": {n: {**g, "versions": sorted(g["versions"])} for n, g in sorted(progs.items())}}


def command_flags(ws: Workspace) -> dict:
    """Red flags that are commands (pair `target.red_flag_cmds`), e.g. `go test -race ./...`.
    `count` (a regex) counts its matches in the output; without it the flag is 1 when the command fails.
    `{target}` is the target root, the command runs there. A command that cannot run gives None
    (its output goes to .tak/logs/red_flag_<name>.log)."""
    out = {}
    for name, spec in ws.profile.target.red_flag_cmds.items():
        spec = {"cmd": spec} if isinstance(spec, str) else spec
        log = ws.tak / "logs" / f"red_flag_{name}.log"
        log.parent.mkdir(parents=True, exist_ok=True)
        cmd = spec["cmd"].format(target=ws.target)
        try:
            r = run_proc(cmd, shell=True, cwd=ws.target, timeout=int(spec.get("timeout", 1800)))
        except (OSError, subprocess.SubprocessError) as e:
            log.write_text(f"$ {cmd}\n{e}\n")
            out[name] = None
            continue
        text = r.stdout + r.stderr
        log.write_text(f"$ {cmd}\n# exit {r.returncode}\n{text}")
        if spec.get("count"):
            out[name] = len(re.findall(spec["count"], text, re.MULTILINE))
        else:
            out[name] = int(r.returncode != 0)
    return out


def first_try(ws: Workspace) -> list[dict]:
    """Implementer units by model and size (small = within `models.small_leaf.max_tokens`): how many passed
    on their first try. A unit passed on its first try when it is done and was never sent out for a second."""
    limit = int((small_leaf(user_models(ws), DEFAULT_MODELS) or DEFAULT_MODELS["small_leaf"]).get("max_tokens") or 0)
    first, retried, where = {}, set(), {}         # a unit is (module, id): two modules may hold the same id
    for w, rec in _dispatches(ws):
        if rec["phase"] != "implement":
            continue
        for uid, m in (rec.get("models") or {}).items():
            if m.get("agent") != "implementer" or "size" not in m:
                continue
            key = (w.module or "", uid)
            where[key] = w
            if m.get("try", 1) > 1:
                retried.add(key)
            else:
                first.setdefault(key, m)
    groups = defaultdict(lambda: [0, 0])
    for key, m in first.items():
        g = groups[(m.get("model") or "?", "small" if m["size"] <= limit else "larger")]
        g[0] += 1
        g[1] += key not in retried and where[key].is_done("implement", key[1])
    return [{"model": m, "size": f"{b} (<= {limit} tokens)" if b == "small" else f"{b} (> {limit} tokens)",
             "units": n, "first_try_ok": ok, "rate": round(ok / n, 4)}
            for (m, b), (n, ok) in sorted(groups.items())]


def _checked_by(ws: Workspace) -> dict:
    """How the translated test units were checked: each against the translator's map of source cases
    (tak/testing/translated/testmap.py), by the target's runner's list, else by name (a recipe that lists no tests).
    {units, by_name: units checked by name, tests: target tests of the maps the check found, none: source cases
    left out for the test-judge}."""
    inv = testunits.tests_dir(ws) / "inventory.json"
    if not inv.exists():
        return {}
    out = {"units": 0, "by_name": 0, "tests": 0, "none": 0}
    d = read_json(inv)
    if d.get("by") == "list":          # the list of what each source test file is (`tak tests rule`)
        us = [u for u in d.get("units") or [] if not u.get("package")]
        out["files"] = {"tests": sum(len(testunits.unit_test_files(u)) for u in us if "support" not in u),
                        "helpers": sum(len(u.get("helpers") or []) for u in us) + sum("support" in u for u in us),
                        "skipped": len(d.get("skipped") or [])}
    for u in d.get("units") or []:
        r = ws.receipt("tests", u["id"])
        if not r or u.get("package"):
            continue
        out["units"] += 1
        out["by_name"] += r.get("listed") == testmap.NAMES
        out["tests"] += r.get("cases") or 0
        out["none"] += r.get("none") or 0
    if out["units"]:
        d = sourcelist.counts(ws)
        if d.get("runner"):
            out["draft"] = d
    return out if out["units"] or out.get("files") else {}


def _tests(ws: Workspace) -> tuple[dict, dict]:
    st = ws.state["testfix"]
    hist = st.get("history", [])
    if not hist:
        return {}, {}
    r = rounds.delivered(ws)
    h = next(x for x in hist if x["round"] == r)
    dr = read_json(difftest.results_path(ws, r), default={})
    # a round that ran no test has no pass rate (0 of 0 is no measure): `not_run` says why
    t = {"round": r, "rounds": len(hist), "total": h["tests_total"], "passed": h["tests_passed"],
         "pass_rate": h["pass_rate"] if h["tests_total"] else None, "none": h.get("tests_none"),
         **({"not_run": w} if (w := rounds.no_rate(h)) else {}), "ignored": h.get("tests_ignored", 0),
         "not_written": h.get("tests_not_written", 0), **({"checked_by": by} if (by := _checked_by(ws)) else {})}
    if (own := owntests.load(ws).get("own") or [0, 0])[1]:      # of these, the tests units wrote for their own code
        t["own"] = {"passed": own[0], "total": own[1]}
    if not tests.results_path(ws, r).exists():
        t["note"] = "results file missing"
    d = {"total": dr.get("total", h["diff_total"]), "matched": dr.get("matched", h["diff_matched"]),
         "flaky": len(dr.get("flaky") or []), "skipped": dr.get("skipped") or False,
         "source_did_not_run": len(dr.get("source_did_not_run") or []), "weak": len(dr.get("weak") or []),
         "left_out": len(dr.get("left_out") or {})}
    d["match_rate"] = round(d["matched"] / d["total"], 4) if d["total"] else None
    budget = difftest.config_or_empty(ws).get("budget")
    if why := (budget if isinstance(budget, dict) else {}).get("min_cases"):
        d["fewer_cases"] = str(why)
    return t, d


def _acceptance(ws: Workspace) -> dict:
    hist = [h for h in ws.state["testfix"].get("history", []) if "acc_total" in h]
    if not hist:
        return {}
    r = rounds.delivered(ws)
    if not any(h["round"] == r for h in hist):
        r = hist[-1]["round"]
    sm = acceptance.judge.summary(ws, r)
    return {"round": r, "cases": len(acceptance.base.load_cases(ws)), "total": sm["total"], "passed": sm["passed"],
            "pass_rate": sm["pass_rate"], "skipped": sm["skipped"], "not_checked": sm["not_checked"]}


def _kept(ws: Workspace) -> dict:
    """The kept source test suites at the delivered round ({} when the run kept none)."""
    hist = [h for h in ws.state["testfix"].get("history", []) if "kept_total" in h]
    if not hist:
        return {}
    r = rounds.delivered(ws)
    h = next((x for x in hist if x["round"] == r), hist[-1])
    top, unchecked = ws.top, []
    for s in keptbook.baselined(top):
        if read_json(keptbook.config_path(top, s), default={}).get("programs") == []:
            unchecked.append(keptbook.sid(s))
    rows = leftout.rows(top, owners=[kept, mixedbook])     # the kept suites' and each module's mixed-build cases
    weak = sum(r["kind"] == "weak" for r in rows)
    left: dict[str, int] = {}
    for r in rows:
        if r["kind"] not in ("weak", "not_in_mixed_build"):
            left[r["kind"]] = left.get(r["kind"], 0) + 1
    of = sum(len(d.get("cases") or {}) + len(d.get("excluded") or [])
             for d in [read_json(keptbook.baseline_path(top, s), default={}) or {} for s in keptbook.baselined(top)]
             + [read_json(mixedbook.idir(sp) / "baseline.json", default={}) or {}
                for sp in top.module_spaces()])
    return {"round": h["round"], "total": h["kept_total"], "passed": h["kept_passed"], "weak": weak,
            **({"not_built": h["kept_not_built"]} if h.get("kept_not_built") else {}),
            "not_checked_with_standin": unchecked,
            **({"cannot_run": {"cases": sum(left.values()), "of": of, "kinds": left}} if left else {})}


def build(ws: Workspace) -> dict:
    prof = ws.profile
    end = now()
    st = ws.state
    src_loc = st.get("loc", {}).get("source") or loc.loc(ws, "source")
    # the count of `tak init` came before the analysis: once it is verified, its roles say which files are the
    # project's code to move (a copied folder no profile glob names is out)
    if analyze.base.resolved(ws) and (again := loc.loc(ws, "source")) and "code" in again:
        src_loc = st.setdefault("loc", {})["source"] = again
    tgt_loc = loc.loc(ws, "target")
    st.setdefault("loc", {})["target"] = tgt_loc
    ws.save()
    cost = _cost(ws)
    human = read_jsonl(journal.folder(ws) / "human.jsonl")
    t, d = _tests(ws)
    try:
        left = verify.code_advice(ws)
    except Exception as e:          # plan incomplete: no units to scan  # noqa: BLE001
        left = {"?": [str(e)[:200]]}
    out = {
        "schema": SCHEMA,
        "meta": {"workspace": str(ws.root), "pair": st["pair"], "source": st["source"],
                 "source_repo": Path(st["source"]).name, "source_sha": _git_sha(ws.source),
                 "kit_version": __version__, "kit_sha": _git_sha(PLUGIN_ROOT), "phase": st["phase"],
                 **({"kit": {"start": k["start"], "changed": k["changed"], "marks": k["marks"]}}
                    if (k := journal.kit_summary(ws)) else {}),
                 "started": st["created"], "ended": end,
                 "driver_models": sorted({r["driver_model"] for r in journal.runs(ws) if r.get("driver_model")}),
                 "codewiki": st.get("codewiki", {}), "models": table(ws), "models_config": user_models(ws),
                 # the agent program the run's config names, and how its agents are started (tak/driver/swarm.py)
                 "harness": ws.config.get("harness") or harness.DEFAULT, "swarm": swarm.route(ws)},
        "loc": {"source": src_loc, "target": tgt_loc,
                # a total that leaves agents out (no price, not measured) would give a rate too low: none then
                "usd_per_1k_source_lines": round(cost["total_usd"] / (src_loc["code"] / 1000), 4)
                if src_loc and src_loc.get("code") and cost["total_usd"] is not None
                and not cost.get("unpriced_agents") and not cost.get("not_measured_agents") else None},
        "cost": cost,
        "wall": _wall(ws, end),
        "calls": _calls(ws),
        # what a hook of the agent program denied before and what tak put back after (tak/driver/frozen.py)
        **({"guard": g} if (g := _guard(ws)) else {}),
        "human": {"total_hours": round(sum(h["minutes"] for h in human) / 60, 3), "entries": human},
        "tests": t,
        "difftest": d,
        "acceptance": _acceptance(ws),
        **({"kept": k} if (k := _kept(ws)) else {}),
        "first_try": first_try(ws),
        "red_flags": {**scan_markers(ws, regexes=prof.target.red_flags), **command_flags(ws)},
        "stubs": {"markers": scan_markers(ws, prof.target.stub_markers), "advice_units": len(left)},
        **({"review": rv} if (rv := review.totals(ws)) else {}),
    }
    write_json(path(ws), out)
    return out
