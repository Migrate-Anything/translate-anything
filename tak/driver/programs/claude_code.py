"""Claude Code's words for how a driver run, its workflow's agents, and an agent run as a process of its own ended:
the one module that reads them.

The driver is `claude -p --output-format stream-json`; its log has a line per event. What tak reads from it to place
an agent and a driver run's end:
  - `system` + `workflow_progress`: one `workflow_agent` entry per agent (label `<phase>:<unit>`, state, error,
    startedAt/queuedAt/lastProgressAt in ms), the last one per label wins;
  - `system/api_retry`: Claude Code asking the model's API again (error_status, error, attempt, max_retries);
  - `rate_limit_event` with `rate_limit_info.status == "rejected"`: a usage limit, with `resetsAt` (unix time);
  - `result`: the end of a turn (is_error, result text, api_error_status, api_error);
  - the words "Background tasks still running": claude -p stopped while a workflow still ran (its wait ceiling);
  - the clock: `timestamp` (ISO) of the `assistant` and `user` lines, and the agents' startedAt/lastProgressAt: when
    the driver run began and when it last moved (a `result` times one turn only, and a driver run has many).
tak/driver/programs/ends.py sorts what this module reads. A session's transcripts are read here too (`transcripts`,
`transcript_usage`), and `driver_run` gives the run log all a driver run's log and transcripts tell, in the kit's own
words: tak/cli/report/runlog.py `ingest` places the agents in their dispatch records and prices them from it, and names
no key of Claude Code's. What Claude Code reads from a driver's environment is here as well (`next_warning`,
`doctor_hints`).

An agent started as a process of its own (`claude -p` by the card profiles/harnesses/claude-code/harness.toml,
tak/driver/programs/harness.py) ends with one `result` record: `agent_end` reads it, `answered` reads the one of a probe,
`usage` the tokens and cost in it (tak/driver/programs/usage.py), `actions` its commands and the files it wrote
(tak/driver/frozen.py). The first three are what every reader of an agent program has;
another program gets a module of its own next to this one with the same three functions, and a card that names no
reader gets tak/driver/programs/plain.py (the exit code alone). The functions for a driver above (its log, its transcripts,
its environment) have no such twin: a driver is always a session of Claude Code, and the rest of the kit reaches
them through tak/driver/programs/ends.py `runtime`.
"""

from __future__ import annotations

import json
import os
from collections import defaultdict
from datetime import datetime
from pathlib import Path

from tak.core.util import json_lines, read_jsonl, seconds_between
from tak.driver import pricing
from tak.driver.programs.usage import add as add_tokens
from tak.driver.programs.usage import shape as token_shape

TAIL_BYTES = 8 << 20
# The runner's note when a driver run outgrew the window. Claude Code guesses the window of a model it does not know
# (a model behind a gateway; the guess changes with its version), so it may not compact before the gateway refuses.
# CLAUDE_CODE_AUTO_COMPACT_WINDOW is the variable its documentation names for that case; config
# `models.compact_window` sets it (tak/run/models.py).
CONTEXT_NOTE = ("Claude Code does not know the window of a model behind a gateway and may not compact the conversation "
                "before the gateway refuses it: set --set models.compact_window=<tokens> (Claude Code's "
                "CLAUDE_CODE_AUTO_COMPACT_WINDOW, at least 100000) well under the gateway's limit, since the server "
                "may count more tokens than Claude Code does")


# Claude Code stops what a `claude -p` left running in the background 10 minutes after its last turn, unless this
# variable is 0 (scripts/lib.sh sets it for the drivers it starts; the card sets it for an agent). A workflow runs
# longer than that: a driver started without it loses its workflow's agents.
BG_WAIT = "CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS"


def _cuts_workflows() -> bool:
    return os.environ.get(BG_WAIT) != "0"


def next_warning() -> str | None:
    """What `tak next` adds (`warning`) to the answer that hands a workflow to the driver, when this environment
    would let Claude Code stop the workflow; None when it would not."""
    if not _cuts_workflows():
        return None
    return ("CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS is not 0: a headless `claude -p` driver stops "
            "workflows 10 minutes after its last turn")


def doctor_hints() -> list[str]:
    """What `tak doctor` says of this environment for a driver run, each a hint of its own: the variable to set so
    that a workflow keeps running, and a note when Claude Code was told not to let an agent start agents."""
    out = []
    if _cuts_workflows():
        out.append("export CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS=0 before a headless `claude -p` driver run: "
                   "otherwise it stops running workflows 10 minutes after its last turn")
    if os.environ.get("CLAUDE_CODE_MAX_SUBAGENT_SPAWN_DEPTH") == "1":
        out.append("note: nested subagents disabled; tak does not need them")
    return out


def _epoch(iso) -> float | None:
    try:
        return datetime.fromisoformat(str(iso).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def parse_log(log: Path, unstarted: bool = False) -> dict:
    """What a driver's stream-json log tells: session, model, result, and each workflow's agents (`unstarted`: those
    with no agent id too, which the run log leaves out as never started; how a unit ended is read from them all the
    same, `agents`). `first_at`, `last_at`: the first time the log names and the latest (unix seconds; None with no
    time in it). The latest takes the agents' progress too: a driver killed while it waits on its workflow wrote no
    line of its own for hours, its agents did."""
    out = {"session": None, "model": None, "result": None, "results": [], "version": None, "workflows": {},
           "first_at": None, "last_at": None}

    for d in read_jsonl(log):
        if d.get("timestamp") and (t := _epoch(d["timestamp"])) is not None:
            out["first_at"] = t if out["first_at"] is None else out["first_at"]
            out["last_at"] = t if out["last_at"] is None else max(out["last_at"], t)
        if d.get("type") == "system" and d.get("subtype") == "init":
            out["session"], out["model"] = d.get("session_id"), d.get("model")
            out["version"] = d.get("claude_code_version") or out["version"]
        elif d.get("type") == "system" and d.get("workflow_progress"):
            wf = out["workflows"].setdefault(d.get("task_id") or d.get("run_id"), {})
            for a in d["workflow_progress"]:
                if a.get("type") == "workflow_agent" and a.get("label"):
                    wf[a["label"]] = a          # labels are unique in a workflow; the last event wins
                    moved = [a[k] / 1000 for k in ("startedAt", "lastProgressAt") if isinstance(a.get(k), (int, float))]
                    if moved and out["first_at"] is not None:
                        out["last_at"] = max(out["last_at"], *moved)
        elif d.get("type") == "result":
            out["result"] = d
            out["results"].append(d)
            out["session"] = out["session"] or d.get("session_id")
    for wf in out["workflows"].values() if not unstarted else ():     # queued agents that never started have no id
        for label in [k for k, a in wf.items() if not a.get("agentId")]:
            del wf[label]
    return out


def agents(log: Path) -> dict[str, dict]:
    """Return the last workflow_agent entry per label, or {} without a log.
    Entries contain state, error, and optional startedAt; done without error means the agent returned. An agent
    that waits to start has no start time yet, only `queuedAt`, the time it waits from: that is given as its
    `startedAt`, the one time the kit reads to tell which send of a unit an entry is of.
    Keep entries without agent IDs so their usage and completion still count."""
    if not (log and log.is_file()):
        return {}
    out = {}
    for wf in parse_log(log, unstarted=True)["workflows"].values():
        out.update({lab: a if a.get("startedAt") or not a.get("queuedAt") else {**a, "startedAt": a["queuedAt"]}
                    for lab, a in wf.items()})
    return out


def live_agents(log: Path) -> dict[str, dict]:
    """label -> workflow_agent entry, from the last progress line of the log's tail only (the watchdog, every poll:
    a whole log is read once per driver run, a tail per look; merging lines would copy an earlier try's error into
    the dispatch of the new one)."""
    if not log.is_file():
        return {}
    with open(log, "rb") as fh:
        fh.seek(max(0, log.stat().st_size - TAIL_BYTES))
        lines = json_lines(fh.read().decode(errors="replace"))
    for line in reversed(lines):
        if '"workflow_progress"' not in line:
            continue
        try:
            d = json.loads(line)
        except ValueError:
            continue
        return {a["label"]: a for a in d.get("workflow_progress") or []
                if a.get("type") == "workflow_agent" and a.get("label")}
    return {}


def result_error(res: dict | None) -> tuple[str, int | None] | None:
    """(the error's text, its HTTP status) when a turn ended on an error; None otherwise. Claude Code names a usage or
    rate limit in `api_error` (usage_limit_reached, rate_limit): a 429, whatever its status says."""
    if not (res and res.get("is_error")):
        return None
    status = res.get("api_error_status")
    if res.get("api_error") in ("usage_limit_reached", "rate_limit"):
        status = 429
    return str(res.get("result") or ""), status


def _rejected(d: dict) -> int:
    """The reset time (seconds since the epoch) of a usage limit Claude Code says was hit, from a line of a log of
    events (`--output-format stream-json`); 0 for any other line."""
    if not isinstance(d, dict) or d.get("type") != "rate_limit_event":
        return 0
    info = d.get("rate_limit_info") or {}
    return int(info.get("resetsAt") or 0) if info.get("status") == "rejected" else 0


def run_end(log: Path) -> dict:
    """The facts of a driver run's end, unsorted (tak/driver/programs/ends.py run_end sorts them): `error` and `status` of the
    last turn when it ended on one, or of the API call Claude Code was still asking again when the log ends
    (`retrying`: the run was cut); `reset_at`, the latest reset time of a rejected usage limit (0: none said);
    `bg_ceiling`; `said`, the end of the last turn's text."""
    last, result, reset, bg = None, None, 0, False
    for d in read_jsonl(log):
        last = d
        if d.get("type") == "result":
            result = d
        else:
            reset = max(reset, _rejected(d))
    if log.is_file() and "Background tasks still running" in log.read_text(errors="replace"):
        bg = True
    out = {"error": None, "status": None, "retrying": False, "reset_at": reset, "bg_ceiling": bg,
           "said": str((result or {}).get("result") or "")[-800:]}
    if last and last.get("type") == "system" and last.get("subtype") == "api_retry":
        st = last.get("error_status")
        return out | {"retrying": True, "status": st,
                      "error": f"{last.get('error') or 'no answer'} ({st or 'no status'}), retry "
                               f"{last.get('attempt')} of {last.get('max_retries')}"}
    if err := result_error(result):
        out |= {"error": err[0], "status": err[1]}
    return out


# ---------------------------------------------------------------- the messages of a log or a transcript
def _lines(events):
    """The one walk over Claude Code's lines (an agent's log, a session's transcript), for every reader below: each
    line that is a JSON object as (its place, the line, its type, its message: None when it holds none)."""
    for n, d in enumerate(events):
        if isinstance(d, dict):
            m = d.get("message")
            yield n, d, d.get("type"), m if isinstance(m, dict) else None


def _blocks(m: dict | None) -> list:
    """A message's content blocks: [] for a text alone, or no message."""
    c = m.get("content") if m is not None else None
    return c if isinstance(c, list) else []


def _count(by: dict) -> dict:
    """How many times each value is in `by`, in the order each is first seen."""
    out: dict = {}
    for v in by.values():
        out[v] = out.get(v, 0) + 1
    return out


# ---------------------------------------------------------------- a session's transcripts (the run log)
CAP = 4000             # a tool call's argument kept in a trajectory: each string cut here, its length kept


def _cap(v):
    """A tool call's arguments for a trajectory: each string over CAP characters cut, its length as `<key>_len`."""
    if isinstance(v, dict):
        out = {}
        for k, x in v.items():
            out[k] = _cap(x)
            if isinstance(x, str) and len(x) > CAP:
                out[f"{k}_len"] = len(x)
        return out
    if isinstance(v, list):
        return [_cap(x) for x in v]
    return v[:CAP] if isinstance(v, str) else v


def _text(c) -> str:
    """The text of a message's content: a string, or blocks with `text` (a tool result's content is either)."""
    if isinstance(c, str):
        return c
    return "".join(b.get("text") or "" for b in c if isinstance(b, dict)) if isinstance(c, list) else ""


def _usage_weight(u: dict) -> tuple[dict, float]:
    t = api_tokens(u)
    return t, pricing.weight(t)


def transcript_usage(p: Path, sort_error) -> dict:
    """What one transcript (the driver's or an agent's) tells, in one pass. Tokens (streamed messages repeat, so the
    last per message id), model, effort; and for the run log: the messages per model that answered and per model
    asked (a gateway may answer with another one), the Claude Code version, the context compactions, the time spent
    waiting on the model (each request to the end of its answer), the first prompt, the tools called and how many
    failed, and `events`: the trajectory, one entry per step, thinking by its length only. `sort_error(text)` gives
    an error message of the model's API its (HTTP status, kind): tak/driver/programs/ends.py's, which imports this module."""
    msgs, model, effort, version = {}, None, None, None
    answered, requested = {}, {}
    req_at, req_end = {}, {}
    events, compact, tools, tool_errors, prompt = [], [], defaultdict(int), 0, None
    # every block counts here, a tool call or a failure seen twice too; `calls` counts each id once. The two give
    # the same numbers on what Claude Code writes: 325,985 tool calls in 16,744 transcripts, and no id written twice
    for _, d, t, m in _lines(read_jsonl(p)):
        at = d.get("timestamp")
        version = d.get("version") or version
        if t == "api-request" and d.get("id"):
            req_at[d["id"]] = (d.get("timestamp") or "").replace("Z", "+00:00")
            continue
        if t == "system" and d.get("subtype") == "compact_boundary":
            cm = d.get("compactMetadata") or {}
            compact.append({"at": at, "trigger": cm.get("trigger"), "pre": cm.get("preTokens"),
                            "post": cm.get("postTokens")})
            events.append({"at": at, "kind": "compact", **{k: compact[-1][k] for k in ("trigger", "pre", "post")}})
            continue
        if m is None:
            continue
        if t == "user":
            c = m.get("content")            # a text alone too: the prompt
            if isinstance(c, str) or (isinstance(c, list) and not any(
                    isinstance(b, dict) and b.get("type") == "tool_result" for b in c)):
                text = _text(c)
                if prompt is None and not d.get("isMeta") and not d.get("isCompactSummary"):
                    prompt = text
                events.append({"at": at, "kind": "user", "chars": len(text)})
                continue
            for b in _blocks(m):            # no blocks when the content is neither a text nor a list
                if isinstance(b, dict) and b.get("type") == "tool_result":
                    tool_errors += bool(b.get("is_error"))
                    events.append({"at": at, "kind": "tool_result", "id": b.get("tool_use_id"),
                                   "is_error": bool(b.get("is_error")), "chars": len(_text(b.get("content")))})
            continue
        if t != "assistant":
            continue
        mid = m.get("id") or d.get("uuid")
        if m.get("usage"):
            msgs[mid] = m["usage"]          # Claude Code's own error message (`<synthetic>`) too
        if d.get("requestRef") and at:
            req_end[d["requestRef"]] = max(req_end.get(d["requestRef"], ""), at.replace("Z", "+00:00"))
        if m.get("model") != "<synthetic>":         # Claude Code's own error message, not the model's reply
            model = m.get("model") or model
            if m.get("model"):
                answered[mid] = m["model"]
            if d.get("requestedModel"):
                requested[mid] = d["requestedModel"]
        effort = d.get("effort") or effort
        for b in _blocks(m):
            if not isinstance(b, dict):
                continue
            if d.get("isApiErrorMessage") and b.get("type") == "text":
                err = b.get("text") or ""
                status, api_kind = sort_error(err)
                events.append({"at": at, "kind": "api_error", "status": status, "api_kind": api_kind,
                               "error": err[:300]})
            elif b.get("type") == "text":
                events.append({"at": at, "kind": "assistant", "chars": len(b.get("text") or ""),
                               "model": m.get("model"), "stop_reason": m.get("stop_reason")})
            elif b.get("type") in ("thinking", "redacted_thinking"):
                events.append({"at": at, "kind": "thinking", "chars": len(b.get("thinking") or b.get("data") or "")})
            elif b.get("type") == "tool_use":
                tools[b.get("name") or "?"] += 1
                events.append({"at": at, "kind": "tool", "name": b.get("name"), "id": b.get("id"),
                               "args": _cap(b.get("input") or {})})
    tok, w = {k: 0 for k in pricing.WEIGHTS}, 0.0
    for u in msgs.values():
        t, wu = _usage_weight(u)
        w += wu
        for k, v in t.items():
            tok[k] += v
    api_ms = sum(max(0.0, seconds_between(req_at[r], e) * 1000) for r, e in req_end.items() if req_at.get(r))
    return {"tokens": tok, "weight": w, "model": model, "effort": effort, "version": version,
            "answered": _count(answered), "requested": _count(requested), "compactions": len(compact),
            "compact": compact, "api_ms": round(api_ms) if req_end and req_at else None,
            "prompt": prompt, "tools": dict(tools), "tool_errors": tool_errors, "events": events}


def transcripts(session: str | None) -> tuple[Path | None, dict[str, Path]]:
    """The driver session's own transcript (`transcript`) and its workflow agents' transcripts (agentId -> path)."""
    if not session:
        return None, {}
    agents = {p.stem.removeprefix("agent-"): p
              for p in (claude_dir() / "projects").glob(f"*/{session}/subagents/**/agent-*.jsonl")}
    return transcript(session), agents


# ---------------------------------------------------------------- a driver run, for the run log
# how a turn of a driver run ended, in Claude Code's own words: the fields of its `result` line the run log keeps
TURN_END = ("subtype", "stop_reason", "terminal_reason", "is_error", "api_error_status", "num_turns", "duration_ms")


def session(log: Path) -> str | None:
    """The session a log is of (a driver's, or one agent's started as a process of its own: `--resume` goes on with
    it); None when Claude Code started none (it died first)."""
    return parse_log(log)["session"]


def driver_run(log: Path, sort_error) -> dict:
    """All that a driver run's log and its session's transcripts tell, for the run log (tak/cli/report/runlog.py
    `ingest`), under the kit's own names. Every value is as Claude Code wrote it: nothing is rounded, and a number it
    did not write is not filled in.
      session; model: the driver's, as its log names it; version: Claude Code's, from the log, else the session's
        transcript; first_at, last_at: the log's clock (`parse_log`);
      prompt: what the driver was asked first, cut at CAP;
      total: {cost_usd, duration_ms, num_turns, duration_api_ms} of the log's last `result` line, None when it has
        none. Claude Code writes its result lines when its process ends, so a run killed in the middle has no cost
        of its own, and the run log estimates one;
      models: model -> {tokens, cost_usd, unknown_price, context_window, max_output_tokens}, that result's count per
        model, the driver's and its agents' together. `unknown_price`: Claude Code has no price for the model (one
        behind a gateway), and the cost it gives is a guess;
      ends: one per turn (a `result` line each: the first prompt, then each workflow's completion notice), {said,
        error}. `said`: the turn's end in Claude Code's words (TURN_END); `error`: (the turn's last text, the HTTP
        status as the line gives it) when it ended on an error, else None;
      workflows: per workflow, its agents that started (one with no id never did), each {label, id, model, tokens,
        duration_ms, state, error, usage}. `usage`: what its transcript tells (`transcript_usage`), None when
        Claude Code kept none; `tokens`: the count of its progress line, the one number left then;
      driver: what the session's own transcript tells, None with no transcript.
    `sort_error`: as `transcript_usage` takes it."""
    info = parse_log(log)
    main, tr = transcripts(info["session"])
    flows = [[{"label": a["label"], "id": a.get("agentId"), "model": a.get("model"), "tokens": a.get("tokens"),
               "duration_ms": a.get("durationMs"), "state": a.get("state"), "error": a.get("error"),
               "usage": transcript_usage(tr[a["agentId"]], sort_error) if a.get("agentId") in tr else None}
              for a in wf.values()] for wf in info["workflows"].values()]
    driver = transcript_usage(main, sort_error) if main else None
    res = info["result"]
    models = {m: {"tokens": model_usage(v), "cost_usd": v.get("costUSD", 0.0),
                  "unknown_price": v.get("costBasis") == "unknown", "context_window": v.get("contextWindow"),
                  "max_output_tokens": v.get("maxOutputTokens")}
              for m, v in ((res or {}).get("modelUsage") or {}).items()}
    return {"session": info["session"], "model": info["model"],
            "version": info["version"] or (driver or {}).get("version"),
            "first_at": info["first_at"], "last_at": info["last_at"],
            "prompt": ((driver or {}).get("prompt") or "")[:CAP],
            "total": {"cost_usd": res.get("total_cost_usd"), "duration_ms": res.get("duration_ms"),
                      "num_turns": res.get("num_turns"), "duration_api_ms": res.get("duration_api_ms")} if res else None,
            "models": models,
            "ends": [{"said": {k: x.get(k) for k in TURN_END},
                      "error": (str(x.get("result") or ""), x.get("api_error_status")) if x.get("is_error") else None}
                     for x in info["results"]],
            "workflows": flows, "driver": driver}


# ---------------------------------------------------------------- one agent run as a process of its own
def _result(log: Path) -> dict:
    """The result record `claude -p` ends with: the last `result` line of a log of events (`--output-format
    stream-json`), else the whole output as one record or one list of events (`--output-format json`); {} when it
    printed none (it was stopped, or never started)."""
    last = None
    for d in read_jsonl(log):
        if isinstance(d, dict) and d.get("type") == "result":
            last = d
    if last is not None:
        return last
    try:
        d = json.loads(log.read_text(errors="replace"))
    except (OSError, ValueError):
        return {}
    if isinstance(d, list):
        d = next((x for x in reversed(d) if isinstance(x, dict) and x.get("type") == "result"), {})
    return d if isinstance(d, dict) else {}


def last_text(log: Path) -> str:
    """The last words the agent wrote."""
    return str(_result(log).get("result") or "")


def agent_end(log: Path, rc: int | None) -> dict:
    """How one agent, run as a process of its own, ended, from what it printed to `log`: {end, error, status, cost,
    turns, ms}. `end` is "success" when it ended by itself with no error; else Claude Code's own word for the end
    (`error_max_budget_usd`, `error_max_turns`, ...), "error" for a turn that ended on an error of the model's API
    (`error` has its words, `status` its HTTP status: tak/driver/programs/ends.py sorts them), "no result" when it printed
    none. `reset_at`: when a usage limit it hit lifts (0: none said; only a log of events says it). `rc`, its exit
    code, adds nothing the result does not say."""
    res = _result(log)
    err = result_error(res)
    word = res.get("subtype") or "no result"
    return {"end": "error" if err and word == "success" else word, "error": err[0] if err else None,
            "status": err[1] if err else None, "cost": res.get("total_cost_usd"), "turns": res.get("num_turns"),
            "ms": res.get("duration_ms"), "reset_at": max((_rejected(d) for d in read_jsonl(log)), default=0)}


def claude_dir() -> Path:
    """Where Claude Code keeps its sessions' transcripts (`projects/<folder>/<session>.jsonl`)."""
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")


def transcript(session: str | None) -> Path | None:
    """The transcript Claude Code wrote of a session, None when it kept none (or the session is not known)."""
    if not session:
        return None
    return next(iter((claude_dir() / "projects").glob(f"*/{session}.jsonl")), None)


def api_tokens(u: dict) -> dict:
    """A message's `usage` as the model's API gives it, in the run log's shape (tak/driver/programs/usage.py): the cache
    writes split by how long they are kept, when it says so."""
    cc = u.get("cache_creation") or {}
    c1h = cc.get("ephemeral_1h_input_tokens", 0)
    c5m = cc.get("ephemeral_5m_input_tokens", (u.get("cache_creation_input_tokens") or 0) - c1h)
    return token_shape(**{"in": u.get("input_tokens"), "cw5m": c5m, "cw1h": c1h,
                           "cr": u.get("cache_read_input_tokens"), "out": u.get("output_tokens")})


def _per_message(events) -> dict:
    """model -> tokens, over the messages of a log or a transcript. A message is written again as it streams, so the
    last line of each counts. A stream's lines carry the output counted when the line was written, not the message's
    final count (a real agent's log: 30 output tokens over its messages, 2,291 in its result); a transcript's last
    line has the final one."""
    last = {}
    for _, d, t, m in _lines(events):
        if t == "assistant" and m is not None and m.get("usage") and m.get("model") != "<synthetic>":
            last[m.get("id") or d.get("uuid")] = (m.get("model"), m["usage"])
    out = {}
    for model, u in last.values():
        out[model] = add_tokens(out.get(model), api_tokens(u))
    return out


def model_usage(v: dict) -> dict:
    """One model's entry of a result's `modelUsage` in the run log's shape."""
    c5m, c1h = v.get("cacheCreationEphemeral5mInputTokens"), v.get("cacheCreationEphemeral1hInputTokens")
    if c5m is None and c1h is None:
        c5m, c1h = v.get("cacheCreationInputTokens"), 0
    return token_shape(**{"in": v.get("inputTokens"), "cw5m": c5m, "cw1h": c1h, "cr": v.get("cacheReadInputTokens"),
                           "out": v.get("outputTokens")})


def usage(log: Path) -> dict | None:
    """The tokens and cost of one agent run as a process of its own (the shape of tak/driver/programs/usage.py). From its
    `result` record: the cost and tokens per model Claude Code counted (`modelUsage`, its subagents' in it). With no
    result (the agent was stopped): the tokens of its messages from its session's transcript, else from its log (the
    output then short), no cost."""
    events = read_jsonl(log)
    init = next((d for d in events if d.get("type") == "system" and d.get("subtype") == "init"), {})
    res = _result(log)
    common = {"version": init.get("claude_code_version"), "turns": res.get("num_turns"),
              "api_ms": res.get("duration_api_ms")}
    if mu := res.get("modelUsage"):
        models = {m: {"tokens": model_usage(v), "cost_usd": v.get("costUSD"), "basis": v.get("costBasis")}
                  for m, v in mu.items() if isinstance(v, dict)}
        return {"models": models, "cost_usd": res.get("total_cost_usd"), **common, "ended": True}
    if res.get("usage"):
        return {"models": {init.get("model"): {"tokens": api_tokens(res["usage"]), "cost_usd": res.get("total_cost_usd"),
                                               "basis": None}},
                "cost_usd": res.get("total_cost_usd"), **common, "ended": True}
    session = init.get("session_id") or next((d.get("session_id") for d in events if d.get("session_id")), None)
    t = transcript(session)
    per = _per_message(read_jsonl(t)) if t else {}
    per = per or _per_message(events)
    cost = res.get("total_cost_usd")            # a result with no counts in it: it ended all the same
    return {"models": {m: {"tokens": n, "cost_usd": cost if len(per) == 1 else None, "basis": None}
                       for m, n in per.items()},
            "cost_usd": cost, **common, "ended": bool(res)}


def calls(log: Path) -> dict | None:
    """How one agent's calls to the model went, from its log (the shape of tak/driver/programs/usage.py `calls`): the messages
    per model that answered (a message is written again as it streams, so once per id; `<synthetic>` is Claude Code's
    own error message, not a model's), the tools it called by name (once per call id) and how many of the calls
    failed (a `tool_result` with `is_error`), and the context compactions (a `system` line of subtype
    `compact_boundary`: the shape Claude Code's Agent SDK documents; none was in the 153 real agent logs this was
    checked against). A log cut short (the agent was stopped) counts what it has; None with no line to read."""
    msgs, tools, failed, compactions, any_ = {}, {}, set(), 0, False
    for n, d, t, m in _lines(read_jsonl(log)):
        any_ = True
        if t == "system" and d.get("subtype") == "compact_boundary":
            compactions += 1
        content = _blocks(m)
        if t == "assistant" and m is not None:
            if m.get("model") and m["model"] != "<synthetic>":
                msgs[m.get("id") or d.get("uuid")] = m["model"]
            for i, c in enumerate(content):         # a call with no id (a log cut down by hand) is one of its own
                if isinstance(c, dict) and c.get("type") == "tool_use":
                    tools[c.get("id") or (n, i)] = c.get("name") or "?"
        elif t == "user":
            failed |= {c.get("tool_use_id") or (n, i) for i, c in enumerate(content)
                       if isinstance(c, dict) and c.get("type") == "tool_result" and c.get("is_error")}
    if not any_:
        return None
    return {"answered": _count(msgs), "tools": _count(tools), "tool_errors": len(failed), "compactions": compactions}


WRITE_TOOLS = ("Edit", "Write", "MultiEdit", "NotebookEdit")


def actions(log: Path) -> dict:
    """What the agent did, from its log (tak/driver/frozen.py reads it to tell which agent changed a file no agent may
    change): {"commands": its Bash commands, "writes": the files of its edit tools}. A call the guard denied is in it
    too (the log has the call, then the denial)."""
    seen, cmds, writes = set(), [], []
    for _, _, t, m in _lines(read_jsonl(log)):
        for c in _blocks(m) if t == "assistant" else []:
            # once per id: a second call with no id is taken for the first one
            if not isinstance(c, dict) or c.get("type") != "tool_use" or c.get("id") in seen:
                continue
            seen.add(c.get("id"))
            ti = c.get("input") if isinstance(c.get("input"), dict) else {}
            if c.get("name") == "Bash" and isinstance(ti.get("command"), str):
                cmds.append(ti["command"])
            elif c.get("name") in WRITE_TOOLS and isinstance(f := ti.get("file_path") or ti.get("notebook_path"), str):
                writes.append(f)
    return {"commands": cmds, "writes": writes}


def answered(out: str, rc: int) -> bool:
    """The model answered the one short question (harness.probe, `--output-format json`): a result with no error."""
    try:
        return json.loads(out).get("is_error") is False
    except (ValueError, AttributeError):
        return False
