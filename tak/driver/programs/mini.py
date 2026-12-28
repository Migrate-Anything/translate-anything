"""mini-swe-agent's words for how an agent run as a process of its own ended: the reader its card names
(profiles/harnesses/mini-swe-agent/harness.toml, tak/driver/programs/harness.py).

What the program prints is text for a person. What tak reads is the file it writes beside the agent's log, its
"trajectory" (`<log>.traj.json`, FILE), one JSON object written again as a whole after every step
(tests/driver/logs/mini-*.traj.json, seen on 3.1.0):
  - `messages`: the conversation. An answer of the model is a message with `extra.response` (the API's own answer, its
    `usage` and `model` in it) and `extra.actions` (the shell commands it asked for); what a command gave is a `tool`
    message with `extra.returncode`. When the conversation is summed up, the model's summary is in a `user` message,
    under `extra.compaction.response`: a call to the model like the others. The last message has the role `exit`;
  - `info`: `exit_status`, how the session ended (empty while it runs, and for a program that was killed),
    `mini_version`, `context.n_compactions`, `model_stats.api_calls`.

`exit_status` is "Submitted" when the agent ran the program's own closing command, "RepeatedFormatError" when it
answered three times in a row with no command, a limit's name, or the name of the Python error the program died on,
with that error's words and traceback in the last message. The words are sorted by the providers' cards
(profiles/providers/litellm/provider.toml, tak/driver/programs/ends.py). They do not always hold the HTTP status
("Resource has been exhausted"); the traceback does ("Error code: 429"), so it is given apart.

Tokens: the output of an answer is its `total_tokens` less its `prompt_tokens`. An API may leave the thinking out of
`completion_tokens` and bill it as output all the same (Google's does behind an OpenAI address: 47 against 319 of one
answer). The program's own cost is not read: it is 0 for a model litellm has no price for.

Not covered: a file cut in the middle (the program was killed while it wrote it) is not measured; the time waited on
the model (the file does not say it); the questions the program asked again (they are lines of its errors, `<log>.err`),
nor what the API billed for one that was given up.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from tak.driver.programs.usage import add as add_tokens
from tak.driver.programs.usage import inclusive

FILE = ".traj.json"                                     # after the log's name: what the card gives `-o`
# The agent ended by itself: by the closing command, or by replies with no command, which is how an agent of any other
# program ends its turn
BY_ITSELF = ("Submitted", "RepeatedFormatError")
NOT_RUN = "action was not executed"                     # what the closing command's own result says
STATUS = re.compile(r"Error code: (\d{3})\b")           # the HTTP status, as the client library writes it


def read(log: Path) -> dict:
    """The trajectory beside an agent's log; {} when it is not there or not whole."""
    try:
        d = json.loads(Path(str(log) + FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return d if isinstance(d, dict) else {}


def _dict(v) -> dict:
    return v if isinstance(v, dict) else {}


def _extras(traj: dict) -> list[dict]:
    """What the program keeps of each message beside its words, in order."""
    return [_dict(_dict(m).get("extra")) for m in traj.get("messages") or []]


def _answers(traj: dict) -> list[dict]:
    """The model's answers: each step's (also one refused for its form), and each summary's of the conversation."""
    out = []
    for e in _extras(traj):
        summary = _dict(_dict(_dict(e.get("compaction")).get("response")).get("extra"))
        out += [r for r in (e.get("response"), summary.get("response")) if isinstance(r, dict)]
    return out


def _error(extra: dict) -> tuple[str, int | None]:
    """(the words of the error the program died on, its HTTP status when the error or its traceback says one)."""
    name, said = str(extra.get("exit_status") or ""), str(extra.get("exception_str") or "")
    got = STATUS.findall(said) or STATUS.findall(str(extra.get("traceback") or ""))
    return said if name in said else f"{name}: {said}", int(got[-1]) if got else None


def agent_end(log: Path, rc: int | None) -> dict:
    """How one agent ended, from its trajectory: {end, error, status, turns}. `end` is "success" when the agent ended
    by itself (and the program with 0, when it ended), "error" when the program died on an error (`error` has its
    words), the program's word for a limit of its own ("TimeExceeded"), "no result" when the session has no end (it
    was stopped), "exit N" when the program ended with an error code and wrote no end."""
    traj = read(log)
    word = _dict(traj.get("info")).get("exit_status") or ""
    last = (_extras(traj) or [{}])[-1]
    err, status = _error(last) if last.get("exception_str") is not None else (None, None)
    end = "error" if err is not None else "success" if word in BY_ITSELF else word or "no result"
    if end in ("success", "no result") and rc not in (None, 0):
        end = f"exit {rc}"
    return {"end": end, "error": err, "status": status, "turns": len(_answers(traj)) or None}


def tokens_of(traj: dict) -> dict | None:
    """The tokens of one trajectory, every answer of the model added up (the kinds of tak/driver/programs/usage.py);
    None when none says its tokens."""
    total = None
    for r in _answers(traj):
        u = r.get("usage")
        if not isinstance(u, dict):
            continue
        read_in, said = int(u.get("prompt_tokens") or 0), int(u.get("completion_tokens") or 0)
        cached = min(int(_dict(u.get("prompt_tokens_details")).get("cached_tokens") or 0), read_in)
        out = max(int(u.get("total_tokens") or 0) - read_in, said)
        total = add_tokens(total, inclusive(read_in, cached, 0, out))
    return total


def usage(log: Path) -> dict | None:
    """The tokens of one agent (the shape of tak/driver/programs/usage.py). No model: the name the API answers with
    lacks the provider's part, and a price is given for the model tak asked for, which the run log takes (`calls` says
    which model answered). No cost. None when the model never answered or the file cannot be read."""
    traj = read(log)
    tokens, info = tokens_of(traj), _dict(traj.get("info"))
    if tokens is None:
        return None
    return {"models": {None: {"tokens": tokens, "cost_usd": None, "basis": None}}, "cost_usd": None,
            "version": info.get("mini_version"), "turns": len(_answers(traj)), "api_ms": None,
            "ended": bool(info.get("exit_status"))}


def calls(log: Path) -> dict | None:
    """How one agent's calls went (the shape of tak/driver/programs/usage.py `calls`): the models that answered, the
    shell commands it ran, how many of them failed (an exit code other than 0; one cut at its time limit has -1), the
    times the conversation was summed up. The closing command is written down as one that was not run: no failure.
    None with no file to read."""
    traj = read(log)
    if not traj:
        return None
    answered: dict[str, int] = {}
    for r in _answers(traj):
        answered[str(r.get("model") or "?")] = answered.get(str(r.get("model") or "?"), 0) + 1
    ran = [e for e in _extras(traj) if "returncode" in e]
    failed = sum(1 for e in ran if e["returncode"] not in (None, 0) and e.get("exception_info") != NOT_RUN)
    return {"answered": answered, "tools": {"bash": len(ran)} if ran else {}, "tool_errors": failed,
            "compactions": int(_dict(_dict(traj.get("info")).get("context")).get("n_compactions") or 0)}


def answered(out: str, rc: int) -> bool:
    """The model answered the one short question (harness.probe): the program ended with no error. With no answer it
    dies on the API's error, with 1."""
    return rc == 0


def actions(log: Path) -> dict:
    """What the agent did (tak/driver/frozen.py tells by it which agent changed a file no agent may change, and finds a
    command the guard's rules deny): the shell commands it ran. It has no tool that edits a file, so `writes` is empty."""
    cmds = [a["command"] for e in _extras(read(log)) for a in e.get("actions") or []
            if isinstance(a, dict) and isinstance(a.get("command"), str)]
    return {"commands": cmds, "writes": []}
