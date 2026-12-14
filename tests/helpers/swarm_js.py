"""workflows/swarm.js run by `node`, with an `agent()` that only prints what it was given.

The swarm workflow is JavaScript because Claude Code's Workflow tool runs it; nothing else of the kit is. A test that
must see what an agent of the workflow really gets (its task, its agent type, its model) runs the script here, outside
Claude Code: `phase` and `log` do nothing, and `agent` prints its prompt and options as one JSON line.

Not covered: `node` with these stand-ins is not the Workflow tool itself.
"""
from __future__ import annotations

import json
import shutil
import subprocess

import pytest

from tak.core.util import PLUGIN_ROOT
from tak.driver.wf import MARKER

needs_node = pytest.mark.skipif(not shutil.which("node"), reason="node runs workflows/swarm.js")

STUB = ("(async (agent, phase, log, args) => {\n%s\n})(async (prompt, o) => { console.log(JSON.stringify({prompt, ...o})) },"
        " () => {}, () => {}, undefined)\n")


def script(payload: dict) -> str:
    """The swarm workflow with `payload` as its arguments, as `tak next` writes it (tak/driver/wf.py)."""
    text = (PLUGIN_ROOT / "workflows" / "swarm.js").read_text()
    assert MARKER in text
    return text.replace(MARKER, "const TAK_ARGS = " + json.dumps(payload, ensure_ascii=False) + ";", 1)


def agent_calls(script_text: str) -> dict[str, dict]:
    """What each agent of the script was started with, by unit id: {"prompt", "label", "agentType", "model"?, ...}."""
    body = script_text.replace("export const meta", "const meta", 1)
    r = subprocess.run(["node", "-"], input=STUB % body, capture_output=True, text=True, check=False, timeout=120)
    assert r.returncode == 0, r.stderr[-2000:]
    calls = [json.loads(line) for line in r.stdout.splitlines() if line.strip()]
    return {c["label"].partition(":")[2]: c for c in calls}
