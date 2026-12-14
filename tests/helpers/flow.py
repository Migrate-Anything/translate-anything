"""Helpers of test_flow.py that other test files use too."""

import os
import stat
from pathlib import Path

from conftest import (  # noqa: F401  (ws_of: other test files take it from here)
    report_open,
    rows_known,
    ws_of,
)

from helpers.actions import phase_of, units_of  # noqa: F401  (phase_of: the same)
from tak.cli import main
from tak.core.util import write_json
from tak.phases.machine import next_action

TRACE = None          # test_full_flow: every step, checked against tests/golden/full_flow_trace.json


def nxt(ws, place=True, *, report=True, rows=True, answers=()):
    """`tak next`. A dispatch of the dep-lister is answered by an agent that agrees with the draft (`place`), and the
    next action is returned: a test about something else does not see it. `report`: every workflow still out returns
    first (report_open). `rows`: the units sent have a row in the table of checks (rows_known; a job of the process
    route is read as its workflow). `answers`: more agents that answer (fn(ws, action) -> True), tried in turn with
    `place`."""
    while True:
        ws._state = None
        if report:
            report_open(ws)
        a = next_action(ws)
        if rows:
            a = rows_known(a)
        if TRACE is not None:
            step = {"phase": ws.state["phase"], "action": a["action"]}
            if a.get("cmd") and not a.get("swarm_job"):       # the process route's job: the workflow it replaces
                step["cmd"] = a["cmd"].replace(f" --ws {ws.root}", "")
            if a["action"] == "workflow":
                step["units"] = sorted(u["id"] for u in units_of(a))
            TRACE.append(step)
        from helpers.deps import list_by_draft, lister_dispatch
        if place and lister_dispatch(a):
            list_by_draft(a)
            continue
        if place and any(f(ws, a) for f in answers):
            continue
        return a


def tak(*args):
    return main([*args])


def run_job(a) -> int:
    """Run the command of a job action, as `tak job run` does (its `--ws` is in it)."""
    import shlex
    assert a["action"] == "job", a
    return main(shlex.split(a["cmd"])[1:])


PLAN_MD = "# Plan\n\n## Overview\n{t}\n\n## Target files\nsee sidecar\n\n## Interfaces\nsee contract\n\n## Translation notes\n" + "x" * 200


ROOT_MD = "# Root\n\n## Architecture\nOne crate `calc`.\n\n## Layout\n...\n\n## Conventions\nnone\n\n## Module mapping\n" + "y" * 200


def plan(ws, node, sidecar, contract=True):
    (ws.plan_md(node)).parent.mkdir(parents=True, exist_ok=True)
    ws.plan_md(node).write_text(ROOT_MD if node == "ROOT" else PLAN_MD.format(t=node))
    has_code = sidecar.get("owned_files") or sidecar.get("units")
    write_json(ws.plan_json(node), {"node": node, **({"api": []} if has_code else {}), **sidecar})
    if contract:
        ws.contract_md(node).parent.mkdir(parents=True, exist_ok=True)
        ws.contract_md(node).write_text(f"pub fn {node.lower()}() {{}}\n")


def write(ws, rel, text):
    p = ws.target / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)


def put(ws, files: dict) -> None:
    """write, for each {path: text}."""
    for rel, text in files.items():
        write(ws, rel, text)


def write_exe(path, text):
    """A program at `path` that only its owner may read, write and run."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    os.chmod(path, stat.S_IRWXU)


FILES = {
    "Lexer": ["calc/src/frontend/lexer.rs"],
    "Parser": ["calc/src/frontend/parser.rs"],
    "Evaluator": ["calc/src/eval.rs"],
    "CLI": ["calc/src/main.rs"],
}


INT = {"ROOT": ["Cargo.toml", "calc/Cargo.toml", "calc/src/lib.rs"],
       "Expression_Frontend": ["calc/src/frontend/mod.rs"]}


def do_plans(ws):
    a = nxt(ws)
    assert a["action"] == "workflow" and [u["id"] for u in units_of(a)] == ["ROOT"]
    plan(ws, "ROOT", {"target_module": "", "integration_files": INT["ROOT"]})
    a = nxt(ws)   # agent "forgot" to verify: next settles ROOT itself, then dispatches level 1
    assert ws.is_done("plan", "ROOT")
    assert sorted(u["id"] for u in units_of(a)) == ["CLI", "Evaluator", "Expression_Frontend"]
    plan(ws, "Expression_Frontend", {"target_module": "calc/src/frontend",
                                     "integration_files": INT["Expression_Frontend"]}, contract=False)
    plan(ws, "Evaluator", {"target_module": "calc/src/eval.rs", "owned_files": FILES["Evaluator"]})
    # CLI plan violates ownership (claims Evaluator's file) -> must fail verification
    plan(ws, "CLI", {"target_module": "calc/src/main.rs", "owned_files": ["calc/src/main.rs", "calc/src/eval.rs"]})
    assert tak("verify", "plan", "CLI", "--ws", str(ws.root)) == 1
    assert any("outside target_module" in e or "conflict" in e for e in ws.receipt("plan", "CLI")["errors"])
    a = nxt(ws)
    assert not ws.is_done("plan", "CLI")
    assert [u["id"] for u in units_of(a)] == ["CLI"]          # retried alone (level 1 not finished)
    assert ws.receipt("plan", "CLI") is None                  # the old failed receipt is gone before the resend
    plan(ws, "CLI", {"target_module": "calc/src/main.rs", "owned_files": FILES["CLI"]})
    assert tak("verify", "plan", "CLI", "--ws", str(ws.root)) == 0
    a = nxt(ws)
    assert sorted(u["id"] for u in units_of(a)) == ["Lexer", "Parser"]
    plan(ws, "Lexer", {"target_module": "calc/src/frontend/lexer.rs", "owned_files": FILES["Lexer"]})
    plan(ws, "Parser", {"target_module": "calc/src/frontend/parser.rs", "owned_files": FILES["Parser"],
                        "depends_on": ["Lexer"]})             # the one wait of the run: a plan wrote it
    return nxt(ws)


def verify_harness(ws):
    """The two checks of the difftest harness, as the tests phase runs them: its source side
    (`tak verify harness source`; tak holds it once it passes), then the whole harness (`tak verify harness`). The
    receipt of the one that failed, else the whole harness's."""
    from tak.testing.diff.harnesscheck import verify_harness as check
    r = check(ws, "source")
    return check(ws) if r["ok"] else r


def last_try(ws, phase, uid):
    """The unit's agent is out on its last try: its other tries are spent and its dispatch is open (the check it runs
    now is its last: tak/testing/answers.py out_of_tries)."""
    from tak.driver import dispatch
    for _ in range(ws.config["max_attempts"] - 1 - ws.attempts(phase, uid)):
        ws.bump_attempt(phase, uid)
    dispatch.start(ws, phase, f"{phase}-last-{uid}", [uid], Path("swarm.js"))
