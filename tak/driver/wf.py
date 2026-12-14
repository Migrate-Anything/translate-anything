"""Materialise plugin workflow templates into runnable scripts with embedded args.

Workflow scripts have no filesystem access, and hand-copying hundreds of units
into a tool call is error-prone, so `tak next` writes a ready-to-run script to
.tak/wf/<name>.js and the driver calls Workflow({scriptPath}).
Templates contain a line `// @tak-args` right after the meta block.

The script also carries the task every agent gets (tak/driver/task.py): its text once, with holes, and the run's
values. The workflow only fills the holes for each unit, so its agents read the words every other way of starting an
agent reads.
"""

from __future__ import annotations

import json
from pathlib import Path

from tak.core.util import PLUGIN_ROOT, TakError, json_lines, slug
from tak.driver import task
from tak.run.ws import Workspace

MARKER = "// @tak-args"
ARGS = "const TAK_ARGS = "     # the line `materialize` writes where the marker was


def materialize(ws: Workspace, template: str, label: str, args: dict) -> Path:
    src = PLUGIN_ROOT / "workflows" / f"{template}.js"
    text = src.read_text()
    if MARKER not in text:
        raise TakError(f"workflow template {src} lacks '{MARKER}'")
    payload = {"ws": str(ws.root), **args, "task": task.for_script(ws, args["phase"])}
    body = text.replace(MARKER, ARGS + json.dumps(payload, ensure_ascii=False) + ";", 1)
    out = ws.tak / "wf" / f"{slug(label)}.js"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(body)
    return out


def write_units(ws: Workspace, label: str, args: dict) -> Path:
    """The units of a dispatch of the process route (tak/driver/swarm.py), what a workflow script would carry but the
    task: tak itself fills each agent's task when it starts it. `.tak/wf/<label>.json`."""
    out = ws.tak / "wf" / f"{slug(label)}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"ws": str(ws.root), **args}, ensure_ascii=False))
    return out


def read(path) -> dict:
    """What a script of `tak next` carries (ws, phase, round, units, and in a workflow script the task): a workflow
    script's line `materialize` wrote, or a units file of the process route (tak/driver/swarm.py), which is that
    JSON alone. The lines are cut as every line of JSON is (`json_lines`): the JSON is one line, and a unit's text
    may hold a character Python's splitlines() also breaks on (U+2028)."""
    p = Path(path)
    text = p.read_text()
    if p.suffix == ".json":
        return json.loads(text)
    line = next((x for x in json_lines(text) if x.startswith(ARGS)), None)
    if line is None:
        raise TakError(f"{p}: no `{ARGS}` line (not a script `tak next` wrote)")
    return json.loads(line[len(ARGS):].rstrip().removesuffix(";"))
