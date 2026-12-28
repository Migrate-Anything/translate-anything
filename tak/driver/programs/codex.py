"""Codex's words for how an agent run as a process of its own ended: the reader its card names
(profiles/harnesses/codex/harness.toml, tak/driver/programs/harness.py).

`codex exec --json` prints a line per event (tests/driver/logs/codex-*.jsonl, seen on Codex 0.170.0):
  - `thread.started` (the session's id), `turn.started`;
  - `item.started` / `item.completed`: a step of the agent (`agent_message` with its words, `command_execution` with
    the command and its exit code, `file_change` with the files its edit tool changed (tests/driver/logs/
    codex-edit.jsonl), `error` with a warning it went on after: "Model metadata ... not found"); a tool call a hook
    denied leaves no item;
  - `error` with a `message`: Codex asking the model's API again ("Reconnecting... 2/5 (...)"), or its last word
    before it gives up;
  - `turn.completed` with `usage` (input_tokens, cached_input_tokens in it, cache_write_input_tokens, output_tokens);
  - `turn.failed` with `error.message`: the turn ended on an error; its words are sorted by the providers' cards
    (profiles/providers/codex/provider.toml, tak/driver/programs/ends.py).
The log names no model, no cost, and has no times: the run log takes the model tak asked for and prices it with
config `prices`; the times are the starter's (harness.end). So the run log's "models that answered" and "time waiting
on the model" are not measured for a Codex agent; its tool calls are (`calls`).

Not covered: an agent stopped before its `turn.completed` is not measured (Codex counts tokens per turn only); a usage
limit of the account was not seen, so no reset time is read; `reasoning_output_tokens` are taken as part of
`output_tokens` (the API counts them so).
"""
from __future__ import annotations

import shlex
from pathlib import Path

from tak.core.util import jsonl_objects, read_jsonl
from tak.driver.programs.usage import add as add_tokens
from tak.driver.programs.usage import inclusive


def _end(events: list[dict], rc: int | None) -> tuple[str, str | None]:
    """(how the turn ended, the error's words): "success" with a `turn.completed` and no failed turn, "error" with
    a `turn.failed` (or, when the program ended with an error code and no turn ended, its last `error` line: the
    lines before a turn ends are Codex asking again), "no result" with neither."""
    failed = [d for d in events if d.get("type") == "turn.failed"]
    if failed:
        err = failed[-1].get("error")
        return "error", str((err or {}).get("message") if isinstance(err, dict) else err or "turn failed")
    if any(d.get("type") == "turn.completed" for d in events):
        return "success", None
    said = [d for d in events if d.get("type") == "error" and d.get("message")]
    if rc not in (None, 0) and said:
        return "error", str(said[-1]["message"])
    return "no result", None


def agent_end(log: Path, rc: int | None) -> dict:
    """How one agent ended, from its log: {end, error, status, turns}. `end` is "success" when its turn completed
    (and the program ended with 0, when it ended), "error" when it failed (`error` has Codex's words; the status, when
    the words hold one, is read from them by the providers' cards), "no result" when the log has no end (it was
    stopped), "exit N" when the program ended with an error code and said nothing."""
    events = read_jsonl(log)
    word, err = _end(events, rc)
    if word in ("success", "no result") and rc not in (None, 0):
        word = f"exit {rc}"
    return {"end": word, "error": err, "status": None,
            "turns": sum(1 for d in events if d.get("type") == "turn.completed") or None}


# The `usage` of a `turn.completed` is the session's count from its start: in a session gone on with
# (`codex exec resume`) it holds the sessions before too (harness.usage takes them out).
TOTALS = True


def session(log: Path) -> str | None:
    """The session an agent's log is of (`thread.started`), which `codex exec resume` goes on with; None when the
    log names none (the agent died first)."""
    return next((d["thread_id"] for d in read_jsonl(log)
                 if d.get("type") == "thread.started" and isinstance(d.get("thread_id"), str)), None)


def usage(log: Path) -> dict | None:
    """The tokens of one agent (the shape of tak/driver/programs/usage.py): the `usage` of each `turn.completed` added up, its
    cache reads taken out of its input (`usage.inclusive`). No model (the log names none: the run log takes the one
    tak asked for), no cost. None when no turn completed (the agent was stopped, or its turn failed): Codex prints no
    count then, and the run log says the agent was not measured rather than count it as nothing."""
    events = read_jsonl(log)
    turns = [d["usage"] for d in events if d.get("type") == "turn.completed" and isinstance(d.get("usage"), dict)]
    if not turns:
        return None
    tokens = None
    for u in turns:
        tokens = add_tokens(tokens, inclusive(u.get("input_tokens"), u.get("cached_input_tokens"),
                                              u.get("cache_write_input_tokens"), u.get("output_tokens")))
    return {"models": {None: {"tokens": tokens, "cost_usd": None, "basis": None}}, "cost_usd": None, "version": None,
            "turns": len(turns), "api_ms": None, "ended": True}


WORDS = ("agent_message", "reasoning", "error", "todo_list")    # items that are the agent's words, not a tool it used


def calls(log: Path) -> dict | None:
    """How one agent's calls went, from its log (the shape of tak/driver/programs/usage.py `calls`): the tools it used, by the
    type of each completed item that is not its own words (`command_execution`, `file_change`, `web_search`, and any
    type Codex adds), and how many failed (`status` "failed", or a command's exit code other than 0). The log names
    no model and says nothing of a conversation cut to fit the window: those two are None (not measured). A command
    still running when the agent was stopped has no completed item and is not counted. None with no line to read."""
    events = read_jsonl(log)
    if not events:
        return None
    tools, failed = {}, 0
    for d in events:
        it = d.get("item") if d.get("type") == "item.completed" else None
        if not isinstance(it, dict) or not isinstance(it.get("type"), str) or it["type"] in WORDS:
            continue
        tools[it["type"]] = tools.get(it["type"], 0) + 1
        failed += it.get("status") == "failed" or it.get("exit_code") not in (None, 0)
    return {"answered": None, "tools": tools, "tool_errors": failed, "compactions": None}


def last_text(log: Path) -> str:
    """The last words the agent wrote."""
    said = [d["item"].get("text") for d in read_jsonl(log) if d.get("type") == "item.completed"
            and isinstance(d.get("item"), dict) and d["item"].get("type") == "agent_message"]
    return str(said[-1] or "") if said else ""


def answered(out: str, rc: int) -> bool:
    """The model answered the one short question (harness.probe): the program ended with 0 and its turn completed."""
    return rc == 0 and _end(jsonl_objects(out or ""), rc)[0] == "success"


def _unwrap(cmd: str) -> str:
    """The command as the agent wrote it: Codex runs each in a shell, `/bin/bash -lc '<command>'`."""
    try:
        w = shlex.split(cmd)
    except ValueError:
        return cmd
    if len(w) == 3 and w[0].rsplit("/", 1)[-1] in ("bash", "sh", "zsh") and w[1] in ("-c", "-lc"):
        return w[2]
    return cmd


def actions(log: Path) -> dict:
    """What the agent did, from its log (tak/driver/frozen.py reads it to tell which agent changed a file no agent may
    change): {"commands": the shell commands it ran, "writes": the files its edit tool changed, as Codex names them}."""
    cmds, writes = [], []
    for d in read_jsonl(log):
        it = d.get("item") if d.get("type") == "item.completed" else None
        if not isinstance(it, dict):
            continue
        if it.get("type") == "command_execution" and isinstance(it.get("command"), str):
            cmds.append(_unwrap(it["command"]))
        elif it.get("type") == "file_change":
            writes += [c["path"] for c in it.get("changes") or [] if isinstance(c, dict) and isinstance(c.get("path"), str)]
    return {"commands": cmds, "writes": writes}
