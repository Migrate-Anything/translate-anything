"""The target's test command: how tak runs it (`test_command`, `test_env`, `filter_arg` for some tests only), how it
reads its output (`parse_results`), when it says the runner broke (`runner_broke`), and the gate: the translated
tests compile (`gate`).
"""

from __future__ import annotations

import re
import shlex
from pathlib import Path

from tak.core import logs
from tak.core.util import run
from tak.run import recipe, trust
from tak.run.ws import Workspace
from tak.testing.translated.junit import (
    NEST,
    TEST_PARSERS,
    _load_error_text,
    empty_results,
)

GATE = "gate"           # the unit of the tests phase that is this gate (tak runs it, no agent)


def gate(ws: Workspace) -> dict:
    """All translated tests compile: the recipe's test build, else (the tests build when they run) its test command
    read for a build error. Neither command: the gate fails (never a pass), the run's ledger says it did not run."""
    prof = ws.profile.target
    cmd = prof.test_build or prof.test
    if not cmd.strip():
        trust.record(ws, "tests", GATE, [NO_TEST_CMD], not_run=True,
                     next="the translated tests are not known to build", kind="tests.no_test_command")
        return ws.write_receipt("tests", GATE, False, {"errors": [NO_TEST_CMD], "build_tail": ""})
    with ws.lock("build"):
        res = run(test_command(prof, ws.profile.target_dir) if not prof.test_build else cmd, cwd=ws.target,
                  shell=True, env={**test_env(prof), **FRESH}, timeout=3600)
    failed = res.returncode != 0
    if not prof.test_build:            # a run of the tests: failing tests are not a build error
        data = parse_results(prof, res.stdout, ws.target, res.stderr)
        failed = runner_broke(data, res.returncode)
    probs = ["test build failed"] if failed else []
    tail = ""
    if failed:
        rec = logs.save(ws, "tests", "tests:gate", cmd=cmd, exit=res.returncode, stdout=res.stdout,
                        stderr=res.stderr)
        tail = logs.excerpt(res.stdout + res.stderr, 6000, rec, ws)
    return ws.write_receipt("tests", GATE, not probs, {"errors": probs, "build_tail": tail})


NO_TEST_CMD = "no test command: the target's recipe has none (tak/run/recipe.py), so no test was run"


def test_env(prof) -> dict:
    """The environment of the target's test commands: the side's own, then the tests'. TAK_SLOT is empty in it: only
    a list that tak runs beside others is given a slot (tak/testing/translated/testmap.py `beside`), and a test round, a
    gate or a fixer's check must never take one over from the shell tak was started in (a build step would refuse
    to build)."""
    return {"TAK_SLOT": "", **(getattr(prof, "run_env", None) or {}), **(getattr(prof, "test_env", None) or {})}


# A test round and the gate build from nothing: the kit's test commands keep the compiled program between two of an
# agent's quick checks (profiles/targets/java/runner/tak_once.py), but the numbers a report states never come from
# such a cache, however careful its key.
FRESH = {"TAK_FRESH": "1"}


def parse_results(prof, stream: str, root: Path | None = None, stderr: str = "") -> dict:
    """The test command's output read by the recipe's test reader (`test_parser`: a reader tak has, or cmd:<the
    recipe's command> printing the common form, tak/run/recipe.py). No reader, or one that fails: `unread` says
    why, and no test is known (never "0 tests passed"). A test's path is made relative to `root` (the target, where
    the command ran) and turned into the test file the agents edit by the recipe's `test_path` ([regex,
    replacement])."""
    fn = TEST_PARSERS.get(prof.test_parser)
    why = ""
    if fn:
        data = fn(stream)
    elif prof.test_parser.startswith(recipe.CMD):
        got, why = recipe.run_reader(prof.test_parser[len(recipe.CMD):], stream, stderr, cwd=root, env=test_env(prof))
        data = recipe.from_common(got) if got is not None else None
    else:
        data, why = None, "the target's recipe has no test reader: the runner's output was not read"
    if data is None:
        data = empty_results(unread=why)
    rx = re.compile(prof.test_path[0]) if len(prof.test_path or []) == 2 else None

    def own(p: str) -> str:
        if root is not None and p.startswith("/"):
            try:
                p = Path(p).resolve().relative_to(Path(root).resolve()).as_posix()
            except ValueError:
                pass
        return rx.sub(prof.test_path[1], p) if rx and p else p

    for t in [*data["tests"], *data.get("load_errors", [])]:
        t["path"] = own(t.get("path") or "")
    if data.get("load_errors"):
        data["build_error"] = _load_error_text(data["load_errors"])
    return data


def test_command(prof, target_dir: Path, filter_arg: str = "") -> str:
    """The profile's `test` command: {target_dir} filled, {filter} (where a filter of some tests goes; Node reads
    one only before its file list) replaced by `filter_arg`, else the filter is added at the end."""
    cmd = prof.test.replace("{target_dir}", shlex.quote(str(target_dir)))
    if "{filter}" in cmd:
        return cmd.replace("{filter}", filter_arg)
    return f"{cmd} {filter_arg}" if filter_arg else cmd


def filter_arg(prof, fs: list[dict]) -> str:
    """The recipe's `run_one` (test_filter) for these tests ({path, name} each): the argument of the test command
    that runs only them; "" when the recipe has none (the whole command runs)."""
    tf = prof.test_filter or {}
    if not (tf.get("one") and tf.get("arg")):
        return ""
    expr = tf.get("join", " ").join(dict.fromkeys(
        tf["one"].format(path=f["path"], name=f["name"],
                         leaf_re=re.escape(f["name"].rsplit(NEST, 1)[-1])) for f in fs))
    return tf["arg"].format(expr=expr, qexpr=shlex.quote(expr))


def runner_broke(data: dict, returncode) -> bool:
    """Detect a build error or failed command with no tests reported by the runner.
    Use the runner's `read` count, excluding synthetic counts for unwritten or unjustified ignored tests."""
    return bool(data.get("build_error")) or (data.get("read", data["total"]) == 0 and returncode not in (0, None))
