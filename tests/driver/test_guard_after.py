"""The check after the agents, wired into the dispatch (tak/driver/dispatch.py start and close, tak/driver/frozen.py):
on both routes a frozen file an agent changed is put back when the dispatch closes, the unit that surely did it fails
and is sent again, and the warnings book says it; a clean dispatch leaves no trace."""

import json
import os
import re
import subprocess
from pathlib import Path

import pytest
from conftest import ROOT, configure
from helpers.actions import run_swarm
from helpers.fake_program import agent_plan

from tak.cli.report.status import status
from tak.core.util import write_json
from tak.driver import dispatch, swarm, wf
from tak.run import trust

PHASE = "deliver"       # the target is final during the delivery: every file of it is frozen


def _git(repo, *args):
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=repo, check=True,
                   capture_output=True)


@pytest.fixture(params=["workflow", "process"])
def gws(request, ws, monkeypatch):
    t = ws.target
    (t / "calc").mkdir(parents=True, exist_ok=True)
    (t / "calc" / "check.rs").write_text("#[test] fn t() {}\n")
    (t / "calc" / "lib.rs").write_text("fn f() {}\n")
    if not (t / ".git").exists():
        _git(t, "init", "-q")
    _git(t, "add", "-A")
    _git(t, "commit", "-qm", "round", "--allow-empty")
    write_json(ws.tak / "tests" / "registered" / "a.json", {"files": ["calc/check.rs"]})
    ws.state["phase"] = "deliver"
    if request.param == "process":
        ws.state["config"]["harness"] = "fake"
        monkeypatch.setenv("PYTHONPATH", str(ROOT))
    ws.save()
    ws.route = request.param
    return ws


def _send(ws, *units):
    label = dispatch.new_label(ws, PHASE)
    if ws.route == "process":
        path = wf.write_units(ws, label, {"phase": PHASE, "round": 0, "units": [
            {"id": u, "kind": "fix", "agent": "fixer", "agent_type": "unit-editor", "deps": []} for u in units]})
        return dispatch.start(ws, PHASE, label, list(units), path, route=swarm.PROCESS)
    return dispatch.start(ws, PHASE, label, list(units), Path(ws.tak / "wf" / f"{label}.js"))


def _close(ws, rec):
    """The agents hand in their words and end; the dispatch closes (the job's on the process route)."""
    for u in rec["units"]:
        dispatch.say(ws, PHASE, u, {"summary": "fixed"})
    return run_swarm(ws, rec) if ws.route == "process" else dispatch.close(ws, rec)


@pytest.mark.guard_restores
def test_a_frozen_test_an_agent_changed_is_put_back_and_its_unit_fails(gws):
    ws = gws
    rec = _send(ws, "fix.a")
    ws.write_receipt(PHASE, "fix.a", True, {})
    (ws.target / "calc" / "check.rs").write_text("// passes now\n")            # with the shell: no hook saw it
    rec = _close(ws, rec)
    assert rec["restored"] == {"fix.a": ["target/calc/check.rs"]}
    assert (ws.target / "calc" / "check.rs").read_text() == "#[test] fn t() {}\n"
    assert rec["results"]["fix.a"]["ok"] is False and not ws.is_done(PHASE, "fix.a")
    assert "tak put them back" in ws.receipt(PHASE, "fix.a")["errors"][-1]
    line = next(x for x in trust.lines(ws) if x["unit"] == f"{rec['label']}:guard")
    assert line["kind"] == "guard.restored" and "sent again: fix.a" in line["next"]
    assert not (ws.tak / "guard" / rec["label"]).exists()


@pytest.mark.guard_restores
def test_two_units_at_work_are_not_sent_again(gws):
    ws = gws
    rec = _send(ws, "fix.a", "fix.b")
    for u in ("fix.a", "fix.b"):
        ws.write_receipt(PHASE, u, True, {})
    (ws.target / "calc" / "check.rs").write_text("// passes now\n")
    rec = _close(ws, rec)
    assert rec["restored_unsure"] == ["target/calc/check.rs"] and "restored" not in rec
    assert (ws.target / "calc" / "check.rs").read_text() == "#[test] fn t() {}\n"
    assert ws.is_done(PHASE, "fix.a") and ws.is_done(PHASE, "fix.b")


@pytest.mark.guard_restores
def test_the_one_unit_of_a_dispatch_is_not_blamed_while_agents_work_beside_it(gws):
    """Another dispatch is open (agents at work beside the phases, tak/driver/side.py): the frozen file is put back
    all the same, but "the only unit of this dispatch" no longer proves who changed it, so no unit fails for it."""
    ws = gws
    other = dispatch.new_label(ws, "plan")
    path = wf.write_units(ws, other, {"phase": "plan", "round": None, "units": [
        {"id": "s", "kind": "plan", "agent": "planner", "agent_type": "unit-reader", "deps": []}]})
    dispatch.start(ws, "plan", other, ["s"], path, route=swarm.PROCESS, side=True)
    rec = _send(ws, "fix.a")
    ws.write_receipt(PHASE, "fix.a", True, {})
    (ws.target / "calc" / "check.rs").write_text("// passes now\n")
    rec = _close(ws, rec)
    assert rec["restored_unsure"] == ["target/calc/check.rs"] and "restored" not in rec
    assert (ws.target / "calc" / "check.rs").read_text() == "#[test] fn t() {}\n" and ws.is_done(PHASE, "fix.a")
    dispatch.close(ws, dispatch.load(ws, other), reason="test")


def test_a_clean_dispatch_leaves_no_trace(gws):
    ws = gws
    rec = _send(ws, "fix.a")
    assert (ws.tak / "guard" / rec["label"] / "index.json").exists()
    ws.write_receipt(PHASE, "fix.a", True, {})
    (ws.root / "delivered").mkdir()
    (ws.root / "delivered" / "lib.rs").write_text("fn f() { 1; }\n")             # the deliverer's own work
    rec = _close(ws, rec)
    assert not {"restored", "restored_unsure", "not_restored"} & set(rec)
    assert ws.is_done(PHASE, "fix.a") and not any((ws.tak / "guard").iterdir())


LOGS = Path(__file__).parent / "logs"


def test_the_readers_tell_what_an_agent_ran_and_wrote(tmp_path):
    """Codex's log (a real one: a shell command, a file its patch tool added, a command its hook denied, which the
    log leaves out) and Claude Code's stream (its tool calls)."""
    from tak.driver.programs import claude_code, codex, harness
    got = codex.actions(LOGS / "codex-edit.jsonl")
    assert got == {"commands": ["echo hi > a.txt"], "writes": ["/work/b.txt"]}
    log = tmp_path / "cc.jsonl"
    use = lambda i, name, inp: {"type": "assistant", "message": {"content": [
        {"type": "tool_use", "id": i, "name": name, "input": inp}]}}
    log.write_text("\n".join(json.dumps(x) for x in [
        use("1", "Bash", {"command": "cat a"}), use("1", "Bash", {"command": "cat a"}),
        use("2", "Edit", {"file_path": "/w/t.rs"}), use("3", "Read", {"file_path": "/w/x"})]))
    assert claude_code.actions(log) == {"commands": ["cat a"], "writes": ["/w/t.rs"]}
    assert harness.actions(harness.load("claude-code"), log)["writes"] == ["/w/t.rs"]
    assert harness.actions(harness.load("claude-code"), tmp_path / "none.jsonl") == {"commands": [], "writes": []}
    assert harness.actions(harness.load("fake"), log) is None             # a card with no reader: times alone


def _head(ws) -> str:
    return subprocess.run(["git", "rev-parse", "HEAD"], cwd=ws.target, capture_output=True, text=True,
                          check=False).stdout


def test_the_target_s_history_is_locked_while_a_dispatch_is_open(gws):
    """From a dispatch's start to the close of the run's last open one, nothing under the target's `.git` can be
    written (tak/core/git.py lock); a write of tak's own in between goes through; a run with no agent at work is its
    owner's to commit in."""
    from tak.core import git
    ws = gws
    g = ws.target / ".git"
    assert not git.locked(ws.target)
    a = _send(ws, "fix.a")
    assert a["git_lock"] is True and git.locked(ws.target) and not os.access(g, os.W_OK)
    b = _send(ws, "fix.b")
    with pytest.raises(subprocess.CalledProcessError):
        _git(ws.target, "commit", "-qm", "an agent's", "--allow-empty")
    git.set_excludes(ws.target, ["a-line-of-tak/"])
    assert (g / "info" / "exclude").read_text() == "a-line-of-tak/\n" and not os.access(g, os.W_OK)
    ws.write_receipt(PHASE, "fix.a", True, {})
    ws.write_receipt(PHASE, "fix.b", True, {})
    _close(ws, a)
    assert git.locked(ws.target) and not os.access(g, os.W_OK)          # fix.b's agent is still at work
    _close(ws, b)
    assert not git.locked(ws.target) and os.access(g, os.W_OK)
    _git(ws.target, "commit", "-qm", "a person's", "--allow-empty")
    assert not [x for x in trust.lines(ws) if "git_lock" in x["unit"]]


def test_a_lock_with_no_force_is_one_line_for_the_run(gws, monkeypatch):
    from tak.core import git
    ws = gws
    real = os.access
    monkeypatch.setattr(os, "access", lambda p, m, **k: True if str(p).endswith(".git") else real(p, m, **k))
    recs = [_send(ws, "fix.a"), _send(ws, "fix.b")]
    assert not any("git_lock" in r for r in recs)
    for r in recs:
        ws.write_receipt(PHASE, r["units"][0], True, {})
        _close(ws, r)
    assert [x["kind"] for x in trust.lines(ws) if "git_lock" in x["unit"]] == ["guard.git_lock_no_force"]
    assert not git.locked(ws.target)


def test_an_agent_s_commit_in_the_target_is_refused_by_git(pws, tmp_path, monkeypatch):
    """No rule reads the command: the target's `.git` is read-only while the agent works, so git itself says no, and
    there is nothing to put back after."""
    ws = pws
    head = _head(ws)
    said = tmp_path / "refused.txt"
    run = (f"git -C ../target -c user.name=a -c user.email=b commit -q --allow-empty -m mine 2> {said}; "
           f"git -C ../target tag mine 2>> {said}; git -C ../target stash 2>> {said}; true")
    agent_plan(tmp_path, monkeypatch, {"fix.a": {"run": run, "out": _codex(
        {"type": "command_execution", "command": f"/bin/bash -lc '{run}'", "exit_code": 0})}})
    rec = _run(ws, _send(ws, "fix.a"))
    assert _head(ws) == head and "restored" not in rec
    # each of the three commands is refused (git's words for it differ between versions: "Permission denied",
    # "could not write index")
    assert len(re.findall(r"^(?:fatal|error): ", said.read_text(), re.MULTILINE)) >= 3
    tags = subprocess.run(["git", "-C", str(ws.target), "tag", "-l", "mine"], capture_output=True, text=True, check=True)
    assert tags.stdout == ""
    assert not [x for x in trust.lines(ws) if x["kind"] in ("guard.restored", "guard.git_lock_open")]


@pytest.mark.guard_restores
def test_an_agent_that_opens_the_lock_is_told_and_the_history_put_back(pws, tmp_path, monkeypatch):
    """The agent runs as tak's user: it can give the write bits back. Then a commit made without the word `commit`
    (`commit-tree`, then `update-ref` moves the branch) moves the history: it is put back as after any commit, and
    the lock found open is one line of the warnings book."""
    from tak.core import git
    ws = pws
    head = _head(ws)
    run = ("chmod -R u+w ../target/.git && "
           "c=$(git -C ../target -c user.name=a -c user.email=b commit-tree HEAD^{tree} -p HEAD -m mine) && "
           "git -C ../target update-ref HEAD $c")
    agent_plan(tmp_path, monkeypatch, {"fix.a": {"run": run, "out": _codex(
        {"type": "command_execution", "command": f"/bin/bash -lc '{run}'", "exit_code": 0})}})
    rec = _run(ws, _send(ws, "fix.a"))
    kinds = {x["kind"] for x in trust.lines(ws) if x["unit"].startswith(rec["label"])}
    assert {"guard.git_lock_open", "guard.restored"} <= kinds
    assert _head(ws) == head
    assert rec["restored"] == {"fix.a": ["target/.git (HEAD, branches, tags)"]}
    assert not git.locked(ws.target)


def _codex(*items, turn=True):
    """What `codex exec --json` prints for these steps (tests/driver/logs/codex-edit.jsonl)."""
    lines = [{"type": "item.completed", "item": i} for i in items]
    return "\n".join(json.dumps(x) for x in [*lines, *([{"type": "turn.completed", "usage": {}}] if turn else [])])


def _run(ws, rec):
    from tak.driver import swarm as sw
    sw.run(ws, rec["label"], poll=0.01)
    return dispatch.load(ws, rec["label"])


@pytest.fixture
def pws(ws, monkeypatch):
    """The process route on a program whose log tak reads (the fake Codex card), in the fix loop."""
    t = ws.target
    (t / "calc").mkdir(parents=True, exist_ok=True)
    (t / "calc" / "check.rs").write_text("#[test] fn t() {}\n")
    if not (t / ".git").exists():
        _git(t, "init", "-q")
    _git(t, "add", "-A")
    _git(t, "commit", "-qm", "round", "--allow-empty")
    write_json(ws.tak / "tests" / "registered" / "a.json", {"files": ["calc/check.rs"]})
    ws.state["phase"] = "deliver"
    configure(ws, harness="fake-codex")
    monkeypatch.setenv("PYTHONPATH", str(ROOT))
    ws.route = "process"
    return ws


@pytest.mark.guard_restores
def test_the_agent_whose_log_shows_the_edit_is_the_one_sent_again(pws, tmp_path, monkeypatch):
    ws = pws
    f = ws.target / "calc" / "check.rs"
    agent_plan(tmp_path, monkeypatch, {
        "fix.a": {"write": {"../target/calc/check.rs": "// passes\n"},
                  "out": _codex({"type": "file_change", "changes": [{"path": str(f), "kind": "update"}]})},
        "fix.b": {"sleep": 0.5, "out": _codex()}})
    rec = _send(ws, "fix.a", "fix.b")
    for u in rec["units"]:
        ws.write_receipt(PHASE, u, True, {})
    rec = _run(ws, rec)
    assert rec["restored"] == {"fix.a": ["target/calc/check.rs"]} and f.read_text() == "#[test] fn t() {}\n"
    assert not ws.is_done(PHASE, "fix.a") and ws.is_done(PHASE, "fix.b")


@pytest.mark.guard_restores
def test_an_agent_alone_at_work_is_sure_without_a_log(ws, tmp_path, monkeypatch):
    t = ws.target
    (t / "calc").mkdir(parents=True, exist_ok=True)
    (t / "calc" / "check.rs").write_text("#[test] fn t() {}\n")
    if not (t / ".git").exists():
        _git(t, "init", "-q")
    _git(t, "add", "-A")
    _git(t, "commit", "-qm", "round", "--allow-empty")
    write_json(ws.tak / "tests" / "registered" / "a.json", {"files": ["calc/check.rs"]})
    ws.state["phase"] = "deliver"
    ws.state["config"].update(harness="fake", swarm_agents=1)          # one at a time, a card with no reader
    ws.save()
    monkeypatch.setenv("PYTHONPATH", str(ROOT))
    ws.route = "process"
    agent_plan(tmp_path, monkeypatch, {"fix.a": {}, "fix.b": {"write": {"../target/calc/check.rs": "// passes\n"}}})
    rec = _send(ws, "fix.a", "fix.b")
    for u in rec["units"]:
        ws.write_receipt(PHASE, u, True, {})
    rec = _run(ws, rec)
    assert rec["restored"] == {"fix.b": ["target/calc/check.rs"]} and ws.is_done(PHASE, "fix.a")


@pytest.mark.guard_restores
def test_commands_the_guard_denies_are_found_after(pws, tmp_path, monkeypatch):
    """A harness with no hook ran them: the key read is booked; the commit is put back and booked."""
    ws = pws
    head = _head(ws)
    cmd = lambda c: {"type": "command_execution", "command": f"/bin/bash -lc '{c}'", "exit_code": 0}
    agent_plan(tmp_path, monkeypatch, {"fix.a": {
        "run": ("chmod -R u+w ../target/.git && "
                "git -C ../target -c user.name=a -c user.email=b commit -q --allow-empty -m mine"),
        "out": _codex(cmd("cat ../.tak/secrets.env"), cmd("git -C ../target commit -q --allow-empty -m mine"))}})
    rec = _send(ws, "fix.a")
    rec = _run(ws, rec)
    kinds = {x["kind"]: x for x in trust.lines(ws) if x["unit"].startswith(rec["label"])}
    assert {"guard.secrets_read", "guard.restored"} <= set(kinds) and "guard.git_command" not in kinds
    assert "cat ../.tak/secrets.env" in kinds["guard.secrets_read"]["errors"][0]
    assert _head(ws) == head
    assert rec["restored"] == {"fix.a": ["target/.git (HEAD, branches, tags)"]}


@pytest.mark.guard_restores
def test_a_program_with_no_hook_and_a_file_of_its_own_is_checked_after(pws, tmp_path, monkeypatch):
    """mini-swe-agent runs shell commands alone and no hook of the guard: its commands are read from the file it writes
    beside its log. The key read is booked, the frozen file put back, and the unit whose command names it fails."""
    ws = pws
    configure(ws, harness="fake-mini")
    ws.state["config"]["swarm_agents"] = 2
    ws.save()

    def steps(*cmds):
        return json.dumps({"info": {"exit_status": "Submitted"}, "messages": [
            {"role": "assistant", "extra": {"actions": [{"command": c}]}} for c in cmds]})
    rec = _send(ws, "fix.a", "fix.b")
    d = swarm.log_dir(ws, rec["label"])
    agent_plan(tmp_path, monkeypatch, {
        "fix.a": {"sleep": 0.5, "write": {
            "../target/calc/check.rs": "// passes\n",
            str(d / "fix.a.jsonl.traj.json"): steps("cat ../.tak/secrets.env", "sed -i s/a/b/ ../target/calc/check.rs")}},
        "fix.b": {"sleep": 0.5, "write": {str(d / "fix.b.jsonl.traj.json"): steps("ls")}}})
    rec = _run(ws, rec)
    assert rec["restored"] == {"fix.a": ["target/calc/check.rs"]}
    seen = [x for x in trust.lines(ws) if x["kind"] == "guard.secrets_read"]
    assert len(seen) == 1 and "cat ../.tak/secrets.env" in seen[0]["errors"][0]


@pytest.mark.guard_restores
def test_status_report_and_run_log_count_both_ways_apart(gws):
    """What a hook denied before and what tak put back after are counted apart."""
    from tak.cli.report import reportmd, runlog
    ws = gws
    (ws.tak / "guard").mkdir(exist_ok=True)
    (ws.tak / "guard" / "denied.jsonl").write_text(
        json.dumps({"rule": "deliver", "what": "x"}) + "\n" + json.dumps({"rule": "secrets", "what": "y"}) + "\n")
    rec = _send(ws, "fix.a")
    (ws.target / "calc" / "check.rs").write_text("// passes now\n")
    _close(ws, rec)
    want = {"denied": {"deliver": 1, "secrets": 1}, "put_back": {"sure": 1, "unsure": 0, "not_put_back": 0}}
    assert status(ws)["guard"] == want
    assert "## The guard" in reportmd.write_report(ws) and "denied by the hook before: 2 (deliver 1, secrets 1)" in \
        (ws.root / "REPORT.md").read_text()
    assert runlog._guard(ws) == want


def test_a_run_with_nothing_to_count_shows_no_guard(gws):
    from tak.cli.report import reportmd
    ws = gws
    assert "guard" not in status(ws) and "## The guard" not in reportmd.write_report(ws)
