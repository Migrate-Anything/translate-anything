"""The reader of an agent program whose output tak does not read: the exit code is all it knows.

A card of profiles/harnesses/ that names no `reader` gets this one (tak/driver/programs/harness.py), so a card with one command
line is enough to run an agent: what the agent did is on the disk anyway (its words by `tak say`, its receipt), and
this says whether the process ended by itself. A reader of a real program (tak/driver/programs/claude_code.py) has the same
functions and says more: the error's words and its HTTP status, the cost, and (a function `calls`, which this
reader does not have) how the agent's calls to the model went. Without them the run log says "not measured".

Not covered: why an agent failed (a usage limit, the API down): with this reader no error is ever sorted, so nothing
waits on one.
"""
from __future__ import annotations

from pathlib import Path


def agent_end(log: Path, rc: int | None) -> dict:
    """How one agent, run as a process of its own, ended: {end, error, status}. `end` is "success" when it ended by
    itself with no error, else a word for why not. `log` (what it printed) is not read here. `rc`: its exit code,
    None while it runs or when nobody waited for it."""
    return {"end": "success" if rc == 0 else "no exit code" if rc is None else f"exit {rc}", "error": None,
            "status": None}


def usage(log: Path) -> dict | None:
    """The tokens and cost of the agent (tak/driver/programs/usage.py): not known, the run log says so."""
    return None


def answered(out: str, rc: int) -> bool:
    """The model answered the one short question (harness.probe): the program ended with no error."""
    return rc == 0
