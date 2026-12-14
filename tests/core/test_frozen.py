"""The check after the agents (tak/driver/frozen.py): the files no agent may change at a step are put back when one did,
for any agent program; tak's own records, open files and production code are not its business."""

import json
import subprocess

import pytest
from conftest import configure

from tak.core.util import read_json, write_json
from tak.driver import frozen

LABEL = "deliver_x"
P = "deliver"


def _git(repo, *args):
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=repo, check=True,
                          capture_output=True, text=True).stdout.strip()


@pytest.fixture
def fw(ws):
    """The workspace in its delivery: the target is final (every file of it frozen), the dependency decisions and the
    analysis are frozen since their phases; a measure's case and tak's own record of a round: not."""
    t = ws.target
    (t / "calc" / "src").mkdir(parents=True, exist_ok=True)
    (t / "calc" / "src" / "lib.rs").write_text("fn f() {}\n")
    (t / "calc" / "check.rs").write_text("#[test] fn t() {}\n")
    if not (t / ".git").exists():
        _git(t, "init", "-q")
    _git(t, "add", "-A")
    _git(t, "commit", "-qm", "round", "--allow-empty")
    write_json(ws.tak / "tests" / "registered" / "a.json", {"files": ["calc/check.rs"]})
    write_json(ws.tak / "difftest" / "cases" / "a.json", {"args": ["1"]})
    write_json(ws.tak / "difftest" / "results_0.json", {"passed": 1})
    write_json(ws.tak / "deps" / "choice.json", {"use": "std"})
    write_json(ws.tak / "analyze" / "roles.json", {"roles": []})
    ws.state["phase"] = P
    ws.save()
    return ws


def test_a_test_hidden_from_git_is_still_copied_and_put_back(fw):
    """An agent of an earlier step put a line over the translated test in the target's .gitignore and took the file
    out of git's index: the test is on tak's books (a test unit registered it), so the next step's copy has it."""
    ws = fw
    (ws.target / ".gitignore").write_text("calc/check.rs\n")
    _git(ws.target, "rm", "-q", "--cached", "calc/check.rs")
    assert "calc/check.rs" not in _git(ws.target, "ls-files", "--cached", "--others", "--exclude-standard")
    idx = frozen.snapshot(ws, LABEL)
    assert "target/calc/check.rs" in idx["frozen"]
    ws.write_receipt(P, "u1", True, {})
    (ws.target / "calc" / "check.rs").write_text("// passes now\n")
    found = frozen.check(ws, LABEL, P, ["u1"])
    assert [(x["file"], x["how"], x["put_back"]) for x in found] == [("target/calc/check.rs", "changed", True)]
    assert (ws.target / "calc" / "check.rs").read_text() == "#[test] fn t() {}\n"


def test_a_changed_file_is_put_back_and_its_unit_fails(fw):
    ws = fw
    idx = frozen.snapshot(ws, LABEL)
    assert {"target/calc/check.rs", "target/calc/src/lib.rs", ".tak/deps/choice.json",
            ".tak/analyze/roles.json"} <= set(idx["frozen"])
    assert ".tak/difftest/results_0.json" not in idx["frozen"]           # tak's own record
    assert ".tak/difftest/cases/a.json" not in idx["frozen"]             # a measure's case: no step freezes it
    ws.write_receipt(P, "u1", True, {})
    (ws.target / "calc" / "check.rs").write_text("// passes now\n")
    found = frozen.check(ws, LABEL, P, ["u1"])
    assert [(x["file"], x["how"], x["rule"], x["unit"], x["put_back"]) for x in found] == \
        [("target/calc/check.rs", "changed", "deliver", "u1", True)]
    assert (ws.target / "calc" / "check.rs").read_text() == "#[test] fn t() {}\n"
    stray = ws.root / ".scratch" / "strays" / LABEL / "target__calc__check.rs"
    assert stray.read_text() == "// passes now\n"
    rc = ws.receipt(P, "u1")
    assert not rc["ok"] and "tak put them back" in rc["errors"][-1] and "the target is final" in rc["errors"][-1]


def test_deleted_and_added_frozen_files_are_put_back(fw):
    ws = fw
    frozen.snapshot(ws, LABEL)
    (ws.tak / "deps" / "choice.json").unlink()
    (ws.target / "calc" / "tests").mkdir()
    (ws.target / "calc" / "tests" / "new.rs").write_text("#[test] fn skip() {}\n")
    # a file a command tak runs makes under .tak/ (a cache): not the check's to judge
    (ws.tak / "deps" / "cache.bin").write_text("x")
    found = {x["file"]: x["how"] for x in frozen.check(ws, LABEL, P, ["u1"])}
    assert found == {".tak/deps/choice.json": "deleted", "target/calc/tests/new.rs": "added"}
    assert json.loads((ws.tak / "deps" / "choice.json").read_text()) == {"use": "std"}
    assert not (ws.target / "calc" / "tests" / "new.rs").exists() and (ws.tak / "deps" / "cache.bin").exists()


def test_what_is_not_frozen_is_left_alone(fw):
    ws = fw
    frozen.snapshot(ws, LABEL)
    write_json(ws.tak / "difftest" / "results_0.json", {"passed": 9})       # tak's own: its verify writes it
    write_json(ws.tak / "difftest" / "cases" / "a.json", {"args": ["2"]})   # a measure's case: its agent's to change
    (ws.target / "calc" / "check.rs").touch()                               # touched, the same bytes
    (ws.tak / "deps" / ".choice.json.x.tmp").write_text("{}")                # a writer's temp file, half written
    assert frozen.check(ws, LABEL, P, ["u1"]) == []


def test_the_target_history_is_put_back(fw):
    ws = fw
    ws.state["phase"] = "implement"                    # the files are the agents' to change, the history never is
    ws.save()
    head = _git(ws.target, "rev-parse", "HEAD")
    frozen.snapshot(ws, LABEL)
    (ws.target / "calc" / "src" / "lib.rs").write_text("fn f() { 2; }\n")
    _git(ws.target, "commit", "-qam", "agent")
    _git(ws.target, "tag", "mine")
    found = frozen.check(ws, LABEL, "implement", ["u1"])
    assert [(x["how"], x["put_back"]) for x in found] == [("git", True)]
    assert _git(ws.target, "rev-parse", "HEAD") == head and _git(ws.target, "tag", "-l", "mine") == ""
    assert (ws.target / "calc" / "src" / "lib.rs").read_text() == "fn f() { 2; }\n"     # the work tree stays


def test_a_commit_of_tak_s_own_is_not_put_back(fw):
    """The agent that owns a fix loop measures a round itself (`tak check run <n>`), and a round commits and tags the
    code it measures: the dispatch's note of the history follows tak's own commit, so the check after does not undo it
    (and does not fail the unit for it)."""
    ws = fw
    from tak.testing.target import tfiles
    ws.state["phase"] = "testfix"
    ws.save()
    frozen.snapshot(ws, LABEL)
    ws.write_receipt("testfix", "master", True, {})
    (ws.target / "calc" / "src" / "lib.rs").write_text("fn f() { 3; }\n")
    sha = tfiles.snapshot(ws, "tak: test round 1", tag=ws.tag("test-round-1"))
    assert frozen.check(ws, LABEL, "testfix", ["master"]) == []
    assert _git(ws.target, "rev-parse", "HEAD") == sha and _git(ws.target, "tag", "-l") == "tak/test-round-1"
    assert ws.receipt("testfix", "master")["ok"]
    _git(ws.target, "commit", "-qm", "an agent's own", "--allow-empty")     # one that is not tak's is still put back
    assert [x["how"] for x in frozen.check(ws, LABEL, "testfix", ["master"])] == ["git"]
    assert _git(ws.target, "rev-parse", "HEAD") == sha


def test_two_units_at_work_is_not_sure(fw):
    ws = fw
    frozen.snapshot(ws, LABEL)
    ws.write_receipt(P, "u1", True, {})
    (ws.target / "calc" / "check.rs").write_text("// passes now\n")
    found = frozen.check(ws, LABEL, P, ["u1", "u2"])
    assert found[0]["unit"] is None and found[0]["put_back"]
    assert ws.receipt(P, "u1")["ok"]


def test_the_scratch_windows_tell_which_unit(fw):
    ws = fw
    from tak.run import scratch
    frozen.snapshot(ws, LABEL)
    scratch.start(ws, P, "u1")
    (ws.target / "calc" / "check.rs").write_text("// passes now\n")
    assert frozen.check(ws, LABEL, P, ["u1", "u2"])[0]["unit"] == "u1"


def test_warn_finds_and_puts_nothing_back(fw):
    ws = fw
    configure(ws, guard_after="warn")
    frozen.snapshot(ws, LABEL)
    ws.write_receipt(P, "u1", True, {})
    (ws.target / "calc" / "check.rs").write_text("// passes now\n")
    found = frozen.check(ws, LABEL, P, ["u1"])
    assert found[0]["unit"] == "u1" and not found[0]["put_back"]
    assert (ws.target / "calc" / "check.rs").read_text() == "// passes now\n" and ws.receipt(P, "u1")["ok"]


def test_off_takes_no_copy(fw):
    ws = fw
    configure(ws, guard_after="off")
    assert frozen.snapshot(ws, LABEL) is None and not (ws.tak / "guard").exists()


def test_over_the_copy_cap_is_found_not_put_back(fw, monkeypatch):
    ws = fw
    monkeypatch.setattr(frozen, "COPY_MAX", 0)
    frozen.snapshot(ws, LABEL)
    (ws.target / "calc" / "check.rs").write_text("// passes now\n")
    found = frozen.check(ws, LABEL, P, ["u1"])
    assert found[0]["how"] == "changed" and not found[0]["put_back"]


def test_settle_books_it_and_leaves_no_copy(fw):
    ws = fw
    from tak.run import trust
    rec = {"label": LABEL, "phase": P, "units": ["u1"]}
    frozen.snapshot(ws, LABEL)
    write_json(ws.tak / "deps" / "choice.json", {"use": "a crate"})
    frozen.settle(ws, rec)
    assert rec["restored"] == {"u1": [".tak/deps/choice.json"]} and "restored_unsure" not in rec
    assert not frozen.store(ws, LABEL).exists()
    line = next(x for x in trust.lines(ws) if x["unit"] == f"{LABEL}:guard")
    assert line["kind"] == "guard.restored" and "by u1" in line["errors"][0]
    assert frozen.counts(ws) == {}                 # counted from the dispatch records, none saved here
    rec2 = {"label": "deliver_y", "phase": P, "units": ["u1", "u2"]}
    frozen.snapshot(ws, "deliver_y")
    frozen.settle(ws, rec2)
    assert "restored" not in rec2 and not frozen.store(ws, "deliver_y").exists()


def test_a_module_s_records_are_frozen_by_its_own_phase(fw):
    """A repo split into modules: the rules read the phase of the module at work, and a module's records follow the
    same rules as the top's."""
    ws = fw
    from tak.run.ws import ModuleWorkspace
    m = ws.tak / "modules" / "m1"
    write_json(m / "state.json", {"phase": "implement"})
    write_json(m / "deps" / "choice.json", {"use": "std"})
    ws.state.update(phase="modules", module="m1")
    ws.save()
    mw = ModuleWorkspace(ws, "m1")
    idx = frozen.snapshot(mw, LABEL)
    assert "target/calc/src/lib.rs" not in idx["frozen"]                 # the module is being written: not final
    write_json(m / "deps" / "choice.json", {"use": "a crate"})
    found = frozen.check(mw, LABEL, "implement", ["u1"])
    assert [x["file"] for x in found] == [".tak/modules/m1/deps/choice.json"]
    assert read_json(m / "deps" / "choice.json") == {"use": "std"}
    assert frozen.store(mw, LABEL).name == "m1." + LABEL


def test_a_file_open_at_its_step_is_not_put_back(fw):
    """A module that failed is split again by an agent whose answer is an analysis file: open for it while the module
    is in phase resplit, the rest of the analysis frozen as ever."""
    ws = fw
    from tak.run.ws import ModuleWorkspace
    m = ws.tak / "modules" / "m1"
    write_json(m / "state.json", {"phase": "resplit"})
    write_json(ws.tak / "analyze" / "split" / "m1.json", {"parts": []})
    ws.state.update(phase="modules", module="m1")
    ws.save()
    mw = ModuleWorkspace(ws, "m1")
    idx = frozen.snapshot(mw, LABEL)
    assert ".tak/analyze/split/m1.json" in idx["open"] and ".tak/analyze/roles.json" in idx["frozen"]
    write_json(ws.tak / "analyze" / "split" / "m1.json", {"parts": ["a", "b"]})
    write_json(ws.tak / "analyze" / "roles.json", {"roles": ["x"]})
    found = frozen.check(mw, LABEL, "resplit", ["resplit.m1"])
    assert [(x["file"], x["rule"]) for x in found] == [(".tak/analyze/roles.json", "analyze")]
    assert read_json(ws.tak / "analyze" / "split" / "m1.json") == {"parts": ["a", "b"]}


def test_a_phase_that_moved_on_does_not_judge_new_files(fw):
    ws = fw
    ws.state["phase"] = "implement"
    ws.save()
    frozen.snapshot(ws, LABEL)
    (ws.target / "calc" / "tests").mkdir()
    (ws.target / "calc" / "tests" / "new.rs").write_text("#[test] fn t2() {}\n")    # an implementer's, in its phase
    ws.state["phase"] = P
    ws.save()
    assert frozen.check(ws, LABEL, "implement", ["u1"]) == []
