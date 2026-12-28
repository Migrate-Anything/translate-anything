"""The one shape of the tokens an agent spent, whatever program ran it: what the run log (tak/cli/report/runlog.py) adds up
and prices, and what the reader of each agent program (tak/driver/programs/claude_code.py, ...) gives back from its log.

Five kinds, the run log's since its start: `in` (input not read from a cache), `cw5m` and `cw1h` (input written to a
cache kept 5 minutes or an hour), `cr` (input read from a cache), `out` (output, thinking in it). Programs count input
two ways: Claude Code gives the cache reads and writes apart from `input_tokens`; OpenAI's API, Codex and CodeWiki
count them inside it. `inclusive` turns the second way into the first, so every count adds up with every other.

A reader's `usage(log)` gives, for one agent:
  {"models": {model or None: {"tokens": {...}, "cost_usd": float or None, "basis": "list", "unknown" or None}},
   "cost_usd": the whole agent's cost as the program printed it, or None,
   "version", "turns", "api_ms": what the log says, else None,
   "ended": False when the log has no end (the agent was stopped): its counts are what was written until then}
or None when it cannot tell (tak/driver/programs/plain.py). A model of None: the log does not name it, the run log then takes
the model tak asked for. `basis` "unknown": the program printed a cost it says it has no price for (a model behind a
gateway).

A reader may have a fourth function, `calls(log)`: how the agent's calls to the model went, for the run log's rows
that a driver's transcripts gave before there was a process route:
  {"answered": {model: its messages} or None, "tools": {tool: its calls} or None, "tool_errors": how many of those
   calls failed, or None, "compactions": how many times the program cut the conversation to fit the model's window,
   or None}
A key is None when the program's log does not say it (Codex's names no model); the whole is None when the log
cannot be read. A reader without the function, or a key of None, is "not measured" in the report, never 0.

Not covered: kinds a program counts that are not here (Codex's reasoning tokens are in its output already; a web
search's price).
"""
from __future__ import annotations

KEYS = ("in", "cw5m", "cw1h", "cr", "out")


def shape(**n) -> dict:
    """A count with all five kinds (those not given are 0)."""
    bad = set(n) - set(KEYS)
    if bad:
        raise ValueError(f"unknown kinds of tokens {sorted(bad)} (known: {', '.join(KEYS)})")
    return {k: int(n.get(k) or 0) for k in KEYS}


def inclusive(input_tokens, cached=0, written=0, out=0) -> dict:
    """A count of a program whose input holds its cache reads (`cached`) and writes (`written`), in the run log's
    shape: the input without them. Writes are taken as the 5-minute kind (such programs name no other)."""
    cached, written = int(cached or 0), int(written or 0)
    return shape(**{"in": max(0, int(input_tokens or 0) - cached - written), "cw5m": written, "cr": cached,
                    "out": out})


def minus(a: dict | None, b: dict | None) -> dict:
    """What `a` counts beyond `b` (no part below 0): a session's count less the count it started from."""
    return {k: max(0, (a or {}).get(k, 0) - (b or {}).get(k, 0)) for k in KEYS}


def add(a: dict | None, b: dict | None) -> dict:
    """Two counts together (None counts nothing)."""
    return {k: (a or {}).get(k, 0) + (b or {}).get(k, 0) for k in KEYS}
