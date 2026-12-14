"""Helpers of test_acceptance.py that other test files use too."""

import json
import os
import subprocess
import sys

from conftest import ROOT

from helpers.flow import FILES, INT, plan, write


def plan_calc(ws):
    plan(ws, "ROOT", {"target_module": "", "integration_files": INT["ROOT"]})
    plan(ws, "Expression_Frontend", {"target_module": "calc/src/frontend", "integration_files": INT["Expression_Frontend"]}, contract=False)
    for n in ("Lexer", "Parser", "Evaluator", "CLI"):
        plan(ws, n, {"target_module": FILES[n][0], "owned_files": FILES[n]})
    for fs in [*FILES.values(), *INT.values()]:
        for f in fs:
            write(ws, f, "pub fn x() {}\n")


def guard_says(ws, path) -> str:
    """hooks/guard.py's answer to a Write of `path` in this workspace."""
    r = subprocess.run([sys.executable, str(ROOT / "hooks" / "guard.py")],
                       input=json.dumps({"tool_name": "Write", "tool_input": {"file_path": str(path)},
                                         "cwd": str(ws.root)}),
                       capture_output=True, text=True,
                       env={"TAK_REGISTRY": os.environ["TAK_REGISTRY"], "CLAUDE_PLUGIN_ROOT": str(ROOT),
                            "PATH": "/usr/bin:/bin"}, check=False)
    return json.loads(r.stdout)["hookSpecificOutput"]["permissionDecision"] if r.stdout.strip() else "allow"


def back_cases(ws) -> dict[str, list[str]]:
    """unit -> its cases to fix or answer, as the page of the unit shows them: the weak ones, and the ones that gave
    no answer on the source and are not answered yet (a unit whose tries are used up has none: left out)."""
    from tak.testing import acceptance
    run = acceptance.run
    out = {u: list(ids) for u, ids in run.weak_cases(ws).items()}
    uns, _ = run.settle(ws)
    for i, e in uns.items():
        if e["state"] in run.ANSWERABLE and "left_out" not in e and i not in out.get(e["unit"], []):
            out.setdefault(e["unit"], []).append(i)
    return out
