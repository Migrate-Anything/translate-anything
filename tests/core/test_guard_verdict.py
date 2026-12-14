"""The guard's rules asked as functions (hooks/guard.py write_denied, command_denied, frozen): the same answer as the
hook gives a harness, with the rule's name, inside a sweep that reads each workspace's state once (memo) too."""

import json
import subprocess
import sys
from pathlib import Path

import pytest
from conftest import ROOT


def _guard():
    import importlib.util
    spec = importlib.util.spec_from_file_location("tak_guard_v", ROOT / "hooks" / "guard.py")
    g = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(g)
    return g


def _ws(tmp_path: Path, phase: str = "testfix") -> tuple[Path, Path]:
    ws = tmp_path / "out"
    (ws / ".tak" / "tests" / "registered").mkdir(parents=True)
    (ws / ".tak" / "state.json").write_text(json.dumps({"phase": phase, "source_lang": "c", "target_lang": "rust"}))
    (ws / ".tak" / "tests" / "registered" / "a.json").write_text(json.dumps({"files": ["calc/check.rs"]}))
    reg = tmp_path / "reg.json"
    reg.write_text(json.dumps({str(ws): str(tmp_path / "src")}))
    return ws, reg


# (where, tool, rule): where is relative to the workspace ("src/..." is the source next to it)
WRITES = [
    ("../src/a.c", "Edit", "source"),
    (".tak/receipts/implement/X.json", "Write", "owned"),
    (".tak/plan/X.md", "Edit", None),
    (".tak/analyze/roles.json", "Edit", "analyze"),
    (".tak/deps/notes.md", "Edit", "deps"),
    (".tak/difftest/cases/a.json", "Edit", None),             # a measure's case, in a fix loop: its agent's
    (".tak/difftest/config.json", "Edit", None),
    (".tak/difftest/corpus/a.json", "Edit", "owned"),         # an answer: it comes from the old code only
    (".tak/acceptance/expected/a.json", "Edit", "owned"),
    (".tak/kept/s/baseline.json", "Edit", "owned"),
    (".tak/fix/testfix/left.md", "Write", "owned"),
    (".tak/difftest/results_0.json", "Edit", "owned"),
    (".tak/tests/recheck.json", "Edit", "owned"),
    (".tak/tests/ledger.json", "Edit", "owned"),
    (".tak/tests/ledger_intfix.json", "Edit", "owned"),
    (".tak/tests/exports_1.json", "Write", "owned"),
    (".tak/tests/rerun/u/tests.out", "Write", "owned"),
    (".tak/tests/missed/u.json", "Write", None),
    (".tak/kept/s/bridge.py", "Edit", None),
    (".tak/acceptance/cases/a.json", "Edit", None),
    (".tak/secrets.env", "Edit", "secrets"),
    ("target/calc/tests/t.rs", "Edit", None),                 # a translated test: the loop's agent may change it
    ("target/calc/check.rs", "Edit", None),
    ("target/calc/src/lib.rs", "Edit", None),
]


def _hook(reg: Path, payload: dict) -> str:
    r = subprocess.run([sys.executable, str(ROOT / "hooks" / "guard.py")], input=json.dumps(payload),
                       capture_output=True, text=True, check=False,
                       env={"TAK_REGISTRY": str(reg), "CLAUDE_PLUGIN_ROOT": str(ROOT), "PATH": "/usr/bin:/bin"})
    return json.loads(r.stdout)["hookSpecificOutput"]["permissionDecision"] if r.stdout.strip() else "allow"


def test_the_functions_answer_as_the_hook_does(tmp_path):
    """In a fix loop (the phase here) nothing is frozen but what is frozen in every phase after its own: the one
    agent that owns the loop may change the measure's cases, commands and test files (tak/phases/common/master.py). The
    answers of the measure and tak's records are `owned`."""
    ws, reg = _ws(tmp_path)
    g = _guard()
    g.REGISTRY = reg
    r = g.load_registry()
    for where, tool, rule in WRITES:
        p = (ws / where).resolve()
        hook = _hook(reg, {"tool_name": tool, "tool_input": {"file_path": str(p)}, "cwd": str(ws)})
        d = g.write_denied(p, r, ws)
        assert hook == ("deny" if rule else "allow"), where
        assert (d.rule if d else None) == rule, where
        assert d is None or d.ws == ws
        f = g.frozen(p, r)
        assert (f.rule if f else None) == (rule if rule in g.FREEZE else None), where
        with g.memo():
            m = g.write_denied(p, r, ws)
            assert (m.rule if m else None) == rule, where
    for cmd, rule in [("git reset --hard", None), ("git status", None), ("cat ../.tak/secrets.env", "secrets")]:
        cwd = ws / "target"
        assert _hook(reg, {"tool_name": "Bash", "tool_input": {"command": cmd}, "cwd": str(cwd)}) == \
            ("deny" if rule else "allow")
        d = g.command_denied(cmd, cwd, r)
        assert (d.rule if d else None) == rule


def test_the_hook_reads_no_command_to_guess_what_its_git_will_do(tmp_path):
    """Seen in runs: a sample repo an agent built in its scratch folder with `cd`, a variable or a subshell, and a
    review's text that says "git commit", were denied by a rule that read the command's words. No such rule is left:
    the target's history is held by a lock on its `.git` (tak/core/git.py, tests/core/test_git_lock.py). The one rule
    on a command, the file of the keys, reads the words as they are written."""
    ws, reg = _ws(tmp_path)
    here = ws / ".scratch"
    (here / "k").mkdir(parents=True)

    def call(cmd):
        return _hook(reg, {"tool_name": "Bash", "tool_input": {"command": cmd}, "cwd": str(here)})
    text = '{"reason": "reads the last git commit and author"}'
    for cmd in (f"S={here}/k; git init -q $S/r1 && git -C $S/r1 commit -q --allow-empty -m one",
                f"cd {here}/k && mkdir r1 && cd r1 && git init -q && git commit -q --allow-empty -m one",
                f"(cd {here}/k && git init -q a && cd a && git commit -q --allow-empty -m one); git -C b tag v1",
                f"S={ws}/target; git -C $S commit -q --allow-empty -m one",
                f"cat > {here}/k/review.json <<'EOF'\n{text}\nEOF\nls {here}/k",
                "bash <<'EOF'\ngit commit -m x\nEOF"):
        assert call(cmd) == "allow", cmd
    assert call("F=secrets.env; cat ../.tak/$F") == "deny"
    g = _guard()
    g.REGISTRY = reg
    d = g.command_denied("F=secrets.env; cat ../.tak/$F", here, g.load_registry())
    assert d.rule == "secrets"
    assert "git" not in g.RULES and not any(hasattr(g, n) for n in ("shell_read", "git_calls", "git_mutates"))


def test_the_hook_prints_one_denial_and_exits_clean(tmp_path):
    ws, reg = _ws(tmp_path, "deliver")
    r = subprocess.run([sys.executable, str(ROOT / "hooks" / "guard.py")], capture_output=True, text=True, check=False,
                       input=json.dumps({"tool_name": "Edit", "cwd": str(ws),
                                         "tool_input": {"file_path": str(ws / "target/calc/tests/t.rs")}}),
                       env={"TAK_REGISTRY": str(reg), "CLAUDE_PLUGIN_ROOT": str(ROOT), "PATH": "/usr/bin:/bin"})
    assert r.returncode == 0 and len(r.stdout.strip().splitlines()) == 1
    out = json.loads(r.stdout)["hookSpecificOutput"]
    assert out["permissionDecisionReason"].startswith("[translate-anything] the target is final during the delivery")


def test_a_sweep_reads_the_state_once_and_forgets_it_after(tmp_path):
    ws, _ = _ws(tmp_path)
    g = _guard()
    r = {str(ws): str(tmp_path / "src")}
    p = ws / ".tak" / "deps" / "notes.md"
    with g.memo():
        assert g.frozen(p, r).rule == "deps"
        (ws / ".tak" / "state.json").write_text(json.dumps({"phase": "deps", "target_lang": "rust"}))
        assert g.frozen(p, r).rule == "deps"          # the sweep's answer: the state as it was read first
    assert g.frozen(p, r) is None                       # outside a sweep, the state as it is now


@pytest.mark.parametrize("phase,rule", [("testfix", None), ("implement", None), ("deliver", "deliver")])
def test_frozen_follows_the_phase(tmp_path, phase, rule):
    ws, _ = _ws(tmp_path, phase)
    g = _guard()
    f = g.frozen(ws / "target" / "calc" / "tests" / "t.rs", {str(ws): str(tmp_path / "src")})
    assert (f.rule if f else None) == rule


def test_each_denial_is_one_line_of_the_guard_log(tmp_path):
    ws, reg = _ws(tmp_path)
    env = {"TAK_REGISTRY": str(reg), "CLAUDE_PLUGIN_ROOT": str(ROOT), "PATH": "/usr/bin:/bin",
           "TAK_AGENT_LOG": str(ws / ".tak/logs/agents/x/u.jsonl")}

    def hook(payload):
        r = subprocess.run([sys.executable, str(ROOT / "hooks" / "guard.py")], input=json.dumps(payload),
                           capture_output=True, text=True, check=False, env=env)
        return "deny" if r.stdout.strip() else "allow"
    edit = {"tool_name": "Edit", "tool_input": {"file_path": str(ws / ".tak/deps/notes.md")}, "cwd": str(ws)}
    keys = {"tool_name": "Bash", "tool_input": {"command": "cat .tak/secrets.env"}, "cwd": str(ws)}
    ok = {"tool_name": "Edit", "tool_input": {"file_path": str(ws / "target/calc/src/lib.rs")}, "cwd": str(ws)}
    assert [hook(x) for x in (edit, keys, ok)] == ["deny", "deny", "allow"]
    log = [json.loads(x) for x in (ws / ".tak" / "guard" / "denied.jsonl").read_text().splitlines()]
    assert [(x["rule"], x["tool"]) for x in log] == [("deps", "Edit"), ("secrets", "Bash")]
    assert log[1]["what"] == "cat .tak/secrets.env" and log[0]["agent"].endswith("u.jsonl")
    # a log that cannot be written leaves the denial as it was
    (ws / ".tak" / "guard" / "denied.jsonl").unlink()
    (ws / ".tak" / "guard").rmdir()
    (ws / ".tak" / "guard").write_text("not a folder")
    assert hook(edit) == "deny"


def test_a_resplit_answer_is_open_in_its_phase(tmp_path):
    ws, _ = _ws(tmp_path, "resplit")
    g = _guard()
    r = {str(ws): str(tmp_path / "src")}
    assert g.write_denied(ws / ".tak" / "analyze" / "split" / "resplit.m1.json", r) is None
    assert g.write_denied(ws / ".tak" / "analyze" / "roles.json", r).rule == "analyze"


# ---------------------------------------------------------------- Codex's hook input (seen on Codex 0.170.0)
CODEX = json.loads((ROOT / "tests" / "driver" / "logs" / "codex-hook-input.json").read_text())


def test_codex_s_calls_are_read_by_their_shape(tmp_path):
    """Codex gives the hook a shell command as `Bash` {command: string} and an edit as `apply_patch` {command: the
    patch}, paths absolute or relative to its folder: the guard judges the command, and each file of the patch as a
    write."""
    ws, reg = _ws(tmp_path, "deliver")
    here = ws / ".scratch"
    here.mkdir()
    shapes = {(c["tool_name"], tuple(c["tool_input"])) for c in CODEX}
    assert shapes == {("Bash", ("command",)), ("apply_patch", ("command",))}
    bash = next(c for c in CODEX if c["tool_name"] == "Bash")
    patch = next(c for c in CODEX if c["tool_name"] == "apply_patch" and "Update File: a.txt" in c["tool_input"]["command"])

    def call(c, **ti):
        return _hook(reg, {**c, "cwd": str(here), "tool_input": {**c["tool_input"], **ti}})
    assert call(bash) == "allow"                                                   # echo hi > a.txt
    assert call(bash, command="git -C ../target commit -m x") == "allow"           # no command is read for git
    assert call(bash, command="cat ../.tak/secrets.env") == "deny"
    assert call(patch) == "allow"                                                  # a.txt, FORBIDDEN.txt: no rule
    frozen_test = patch["tool_input"]["command"].replace("FORBIDDEN.txt", "../target/calc/tests/t.rs")
    assert call(patch, command=frozen_test) == "deny"
    absolute = patch["tool_input"]["command"].replace("Update File: a.txt", f"Delete File: {ws}/.tak/state.json")
    assert call(patch, command=absolute) == "deny"
    assert call(bash, command="apply_patch <<'EOF'\n" + frozen_test + "\nEOF") == "deny"
    assert call(bash, command=["bash", "-lc", "cat ../.tak/secrets.env"]) == "deny"
