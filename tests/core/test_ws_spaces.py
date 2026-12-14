"""The questions every step asks about the workspaces of a run (Workspace.module_spaces, whole_run, both,
modules_done, done_spaces) and the small writes on one (note, reload, tries)."""

from tak.core.util import read_json, write_json
from tak.run.ws import ModuleWorkspace


def _modules(ws, *names, state=()):
    for m in names:
        (ws.tak / "modules" / m).mkdir(parents=True, exist_ok=True)
    for m in state:
        ModuleWorkspace(ws, m).create()


def test_the_module_workspaces_are_the_folders_with_a_state_by_name(ws):
    """A module of the run is a folder under .tak/modules/ that has its state.json: a file there is none, and
    neither is a folder with no state (made by hand, or the instant before its state is written)."""
    assert ws.module_spaces() == [] and ws.whole_run() == [ws]
    _modules(ws, "b", "c", state=("b", "a"))
    write_json(ws.tak / "modules" / "gate.json", {})              # the gate of the modules' review lives there
    assert [w.module for w in ws.module_spaces()] == ["a", "b"]    # c: a folder, no state.json
    b = ModuleWorkspace(ws, "b")
    assert [w.module for w in b.module_spaces()] == ["a", "b"]     # asked from a module: the same
    assert [w.module for w in b.whole_run()] == [None, "a", "b"]
    assert b.whole_run()[0] is ws


def test_a_folder_with_no_state_stops_no_step_that_walks_the_modules(ws):
    """Every step that walks the run's modules passes over a folder that is no module yet. The report's fix-loop
    part once took every folder and stopped `tak report` with "missing file: .../state.json" on such a one."""
    from tak.cli.report import reportmd, runlog
    from tak.testing import leftout
    from tak.testing.target import review
    _modules(ws, "zz", state=("a",))
    assert reportmd._fix_loops(ws) == reportmd._fix_loops(ModuleWorkspace(ws, "a"))
    assert [m for m, _ in review.workspaces(ws)] == ["", "a"]
    assert [w.module for w in leftout.spaces(ws)] == [None, "a"]
    assert runlog._dispatches(ws) == []


def test_both_is_this_workspace_then_the_top(ws):
    b = ModuleWorkspace(ws, "b")
    assert ws.both() == [ws]
    assert b.both() == [b, ws]


def test_the_done_modules_are_the_tops_in_their_order(ws):
    assert ws.modules_done == [] and ws.done_spaces() == []
    ws.state["modules_done"] = ["z", "a"]
    b = ModuleWorkspace(ws, "b")
    assert b.modules_done is ws.state["modules_done"]
    assert [w.module for w in b.done_spaces()] == ["z", "a"]
    assert all(w.top is ws for w in b.done_spaces())


def test_a_note_is_written_once_when_asked_and_saved_unless_told(ws):
    ws.note("one")
    ws.note("one", "warn", once=True)
    ws.note("two", "warn", once=True)
    ws.note("one", "warn")
    ws.note("three", save=False)
    on_disk = read_json(ws.state_path)["notes"]
    assert [(n["level"], n["msg"]) for n in on_disk] == [("info", "one"), ("warn", "two"), ("warn", "one")]
    assert ws.state["notes"][-1]["msg"] == "three" and set(ws.state["notes"][-1]) == {"at", "level", "msg"}


def test_reload_reads_the_state_again(ws):
    before = ws.state["phase"]
    s = read_json(ws.state_path)
    s["phase"] = "elsewhere"
    write_json(ws.state_path, s)
    assert ws.state["phase"] == before != "elsewhere"
    ws.reload()
    assert ws.state["phase"] == "elsewhere"


def test_the_tries_are_the_attempts_and_the_interrupts(ws):
    assert ws.tries("tests", "master") == 0
    ws.bump_attempt("tests", "master")
    ws.bump_interrupt("tests", "master")
    ws.bump_interrupt("tests", "master")
    assert ws.tries("tests", "master") == 3
