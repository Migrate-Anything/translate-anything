"""The task every agent gets when it starts: who it is, the command that prints its brief, the six steps, how to hand
in, the four rules (tak/driver/task.py).

Every path that starts an agent must give it the same words: a sentence that differs between two paths makes their
agents decide differently, and nobody sees why. So the words are kept here as files (tests/golden/task*.txt), byte for
byte, for fixed values: a plain unit, and one whose values hold what a fill could trip on (a unit named like a hole,
a workspace path with `$&`, `$1`, a backslash, a backtick and a hole's name). The files were recorded from the swarm
workflow while the words still lived in it; the Python text and the workflow of now (run with `node`) must both give
them. Regenerate with TAK_GOLDEN=1 after a deliberate change of the words, measured first (the step run again 5
times, before and after the change).
"""
import json
import os
import re
from pathlib import Path

import pytest
from conftest import ROOT
from helpers.actions import args_of
from helpers.flow import units_of
from helpers.survive import to_plan_root
from helpers.swarm_js import agent_calls, needs_node, script

from tak.core.util import TakError
from tak.driver import task
from tak.driver.programs import harness

GOLDEN = ROOT / "tests" / "golden"
SWARM = ROOT / "workflows" / "swarm.js"
CASES = {
    "task": ({"phase": "plan", "pair": "fake-rust", "ws": "/runs/demo-out", "kit": "/opt/tak-kit"},
             {"id": "Lexer", "kind": "plan", "agent": "planner"}),
    "task_nasty": ({"phase": "plan", "pair": "fake-rust", "ws": "/r/a {id} $& $1 \\ ` b", "kit": "/opt/{phase}-kit"},
                   {"id": "{ws}", "kind": "{kit}", "agent": "planner"}),
}
RUN_HOLES = ("phase", "pair", "ws", "kit")


def payload(run: dict, *units: dict) -> dict:
    """The arguments `tak next` gives the workflow for these units of this run (tak/driver/wf.py)."""
    return {"ws": run["ws"], "phase": run["phase"], "round": None, "task": {"text": task.TEXT, "run": run},
            "units": [{**u, "deps": [], "agent_type": "unit-editor", "model": "haiku"} for u in units]}


def same_as_golden(name: str, got: str) -> None:
    path = GOLDEN / f"{name}.txt"
    if os.environ.get("TAK_GOLDEN"):
        path.write_text(got + "\n")
    assert got + "\n" == path.read_text()


@pytest.mark.parametrize("name", sorted(CASES))
def test_the_python_text_is_the_golden_task(name):
    same_as_golden(name, task.fill(*CASES[name]))


@needs_node
@pytest.mark.parametrize("name", sorted(CASES))
def test_the_workflow_gives_an_agent_the_golden_task(name):
    run, unit = CASES[name]
    call = agent_calls(script(payload(run, unit)))[unit["id"]]
    same_as_golden(name, call["prompt"])
    # the agent file of the workflow is the one the card of Claude Code names for that tool set: a unit gets the same
    # tools whichever way its agent is started (tests/driver/test_harness.py holds the plugin's name to one name)
    assert (call["agentType"], call["model"]) == (harness.load("claude-code").toolsets["unit-editor"], "haiku")


def test_the_text_has_the_seven_holes_and_no_other():
    assert set(task.HOLE.findall(task.TEXT)) == {*task.UNIT_HOLES, *RUN_HOLES}
    assert '{"summary": "<one or two' in task.fill(*CASES["task"])      # the JSON example's braces are no hole


def test_a_value_that_is_no_string_leaves_its_hole_as_written():
    """A unit sent without a kind reads `{kind}`, on both paths the same: not "None" on one and "undefined" on the
    other."""
    run, unit = CASES["task"]
    bare = {k: v for k, v in unit.items() if k != "kind"}
    assert task.fill(run, bare).startswith("You are work unit `Lexer` ({kind}, role `planner`) in phase `plan`")
    assert task.fill(run, {**unit, "kind": 3}) == task.fill(run, bare)


@needs_node
def test_the_workflow_leaves_the_same_holes_as_written():
    run, unit = CASES["task"]
    bare, odd = {k: v for k, v in unit.items() if k != "kind"}, {**unit, "id": "Parser", "kind": 3}
    calls = agent_calls(script(payload(run, bare, odd)))
    assert calls["Lexer"]["prompt"] == task.fill(run, bare) and calls["Parser"]["prompt"] == task.fill(run, odd)


def test_the_workflow_fills_by_the_rule_of_the_python_text():
    """Seen without `node`: the workflow's pattern is the Python one, it takes the unit's three values under the
    names UNIT_HOLES has and the run's as they come, and it holds no sentence of the task itself."""
    js = SWARM.read_text()
    body = js.split("function prompt(u) {")[1].split("\n}\n")[0]
    assert f"/{task.HOLE.pattern}/g" in body and "...A.task.run" in body
    assert tuple(re.findall(r"\b([a-z]+): u\.\1\b", body)) == task.UNIT_HOLES
    assert "typeof v[k] === 'string'" in body
    assert not [line for line in task.LINES if len(line) > 20 and line in js]
    assert "tak brief" not in js and "You are work unit" not in js


def test_tak_next_writes_the_text_once_and_the_runs_values_into_the_script(ws):
    a = to_plan_root(ws)
    txt = Path(a["script_path"]).read_text()
    args = args_of(a)
    assert args["task"] == task.for_script(ws, "plan") == {"text": task.TEXT, "run": task.run_values(ws, "plan")}
    assert args["task"]["run"] == {"phase": "plan", "pair": ws.state["pair"], "ws": str(ws.root), "kit": str(ROOT)}
    assert txt.count("You are work unit") == 1 and "pair" not in args and "plugin_root" not in args
    (u,) = units_of(a)
    assert task.text(ws, "plan", u) == task.fill(args["task"]["run"], u)
    assert task.text(ws, "plan", u).startswith("You are work unit `ROOT` (plan, role `planner`) in phase `plan`")


@needs_node
def test_the_script_of_tak_next_gives_its_agent_the_python_text(ws):
    a = to_plan_root(ws)
    (u,) = units_of(a)
    call = agent_calls(Path(a["script_path"]).read_text())["ROOT"]
    assert call["prompt"] == task.text(ws, "plan", u)
    assert call["agentType"] == harness.load("claude-code").toolsets[u["agent_type"]]
    assert call.get("model") == u.get("model")


def test_both_kinds_of_script_are_read_alike(ws, tmp_path):
    """tak/driver/wf.py `read`: what a workflow script carries and what a units file of the process route carries are
    read by one function, so a tool that reads the units of old runs finds the units of either. A unit's text
    may hold U+2028, a line break to Python's splitlines() but not to the JSON line."""
    from tak.driver import wf
    a = to_plan_root(ws)
    args = wf.read(a["script_path"])
    assert args["phase"] == "plan" and [u["id"] for u in args["units"]] == ["ROOT"]
    odd = {"ws": "/w", "phase": "plan", "round": None, "units": [{"id": "A", "why": "one two"}]}
    js = wf.materialize(ws, "swarm", "plan_odd", odd)
    assert wf.read(js)["units"] == odd["units"]
    (tmp_path / "u.json").write_text(json.dumps(odd))
    assert wf.read(tmp_path / "u.json") == odd
    (tmp_path / "x.js").write_text("// no args here\n")
    with pytest.raises(TakError, match="no `const TAK_ARGS = ` line"):
        wf.read(tmp_path / "x.js")
