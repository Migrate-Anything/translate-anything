"""The tests' side of the fake agent program (helpers/agent_cli.py, which reads no test helper): what its agents do
($AGENT_PLAN), what they noted ($AGENT_TRACE, set by the fixture of each test file), and a wait for what they leave."""

from __future__ import annotations

import json
import time


def agent_plan(tmp_path, monkeypatch, todo: dict) -> None:
    """What each agent of a unit does (helpers/agent_cli.py $AGENT_PLAN)."""
    (tmp_path / "plan.json").write_text(json.dumps(todo))
    monkeypatch.setenv("AGENT_PLAN", str(tmp_path / "plan.json"))


def agent_trace(tmp_path) -> list[dict]:
    """The starts and ends the agents noted in tmp_path/trace.jsonl ($AGENT_TRACE)."""
    f = tmp_path / "trace.jsonl"
    return [json.loads(x) for x in f.read_text().splitlines() if x.strip()] if f.exists() else []


def until(cond, seconds=60) -> bool:
    """Whether `cond()` came true within `seconds`."""
    end = time.time() + seconds
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.05)
    return False
