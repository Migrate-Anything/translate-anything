"""A build failure that names no file of a unit goes to one agent that owns the whole build; diagnostics are told
from warnings and summary lines."""

import re

from conftest import configure, hand_in
from helpers.acceptance import plan_calc
from helpers.core import commit_all
from helpers.flow import FILES, nxt, tak, units_of, write

from tak.core.util import read_json
from tak.driver import dispatch
from tak.phases.table import brief
from tak.source import moduletree

ROOT_U = "int.ROOT"
EVAL = FILES["Evaluator"][0]


def implemented(ws, link_in=EVAL):
    """tiny-c planned and implemented, every unit's receipt ok but the ROOT integrator's, the review off; the
    Evaluator's file holds a call the linker cannot resolve (an error with no file)."""
    from tak.phases.build.verify import verify_plan
    from tak.units.plan import build_units
    plan_calc(ws)
    configure(ws, review={**ws.config["review"], "on": False})
    for n in moduletree.tree(ws).nodes:
        assert verify_plan(ws, n)["ok"], n
    for u in build_units(ws, moduletree.tree(ws)):
        ws.write_receipt("scaffold", u.id, True, {})
        if u.id != ROOT_U:
            ws.write_receipt("implement", u.id, True, {})
    ws.write_receipt("scaffold", "gate", True, {})
    if link_in:
        write(ws, link_in, "pub fn x() { eval_helper() } // LINK_ERROR(eval_helper)\n")
    ws.set_phase("implement")
    return str(ws.root)


def sent_in(ws, a):
    return dispatch.load(ws, a["label"])["phase"]


def finish(ws, a):
    hand_in(ws, a["label"])
    ws._state = None


def the_build_master(ws, a):
    """The action sends the build's master: phase buildfix, one unit, a process of its own."""
    from helpers.fixloop import the_master
    the_master(a)
    assert sent_in(ws, a) == "buildfix"


def placements(ws):
    return read_json(ws.tak / "build" / "placements.json")["keys"]


def test_an_error_with_no_file_waits_for_the_agent_that_owns_the_whole_build(ws):
    root = implemented(ws)
    # a unit whose files are clean still passes, and is told what the build says
    assert tak("verify", "implement", "Lexer", "--ws", root) == 0
    up = ws.receipt("implement", "Lexer")["build"]["unplaced"]
    assert up["why"] == "no_file" and up["key"].startswith("build:") and "one agent that owns the whole build" in up["note"]
    # the ROOT integrator's whole-build check holds it: not a try, the build's master first
    assert tak("verify", "implement", ROOT_U, "--ws", root) == 1
    rc = ws.receipt("implement", ROOT_U)
    assert rc["checks"] == [{"check": "build.unplaced", "case": up["key"]}] and dispatch.waiting(ws, "implement", ROOT_U)
    a = nxt(ws)
    the_build_master(ws, a)
    key = up["key"]
    e = placements(ws)[key]
    assert e["unit"] == "master" and e["by"] == "master" and e["log"]
    assert tak("show", key, "--ws", root) == 0                          # the build's whole output under the key
    b = brief(ws, "buildfix", "master")
    assert "make the new code build" in b and "eval_helper" in b and f"tak show {key}" in b
    assert "The files you own: every file under" in b and "tak verify master buildfix" in b
    assert "failure-router" not in b and "tak check" not in b
    assert dispatch.waiting(ws, "implement", ROOT_U)                      # the ROOT's check still waits
    assert tak("verify", "master", "buildfix", "--ws", root) == 1       # still there
    assert any("[build.placed]" in x for x in ws.receipt("buildfix", "master")["errors"])
    write(ws, EVAL, "pub fn x() {}\n")
    assert tak("verify", "master", "buildfix", "--ws", root) == 0
    finish(ws, a)
    a = nxt(ws)
    assert a["action"] == "job" and f"verify implement {ROOT_U}" in a["cmd"]
    assert tak("verify", "implement", ROOT_U, "--ws", root) == 0
    assert placements(ws)[key]["state"] == "fixed"
    assert ws.attempts("implement", ROOT_U) == 0
    nxt(ws)
    ws._state = None
    assert ws.state["phase"] != "implement"


def test_a_master_out_of_tries_leaves_it_with_the_root_integrator_whose_brief_holds_the_error(ws):
    root = implemented(ws)
    assert tak("verify", "implement", ROOT_U, "--ws", root) == 1
    key = ws.receipt("implement", ROOT_U)["placement"]["key"]
    for _ in range(2):                                                   # max_attempts=2: it tries and fails twice
        a = nxt(ws)
        the_build_master(ws, a)
        assert tak("verify", "master", "buildfix", "--ws", root) == 1
        finish(ws, a)
    a = nxt(ws)
    assert a["action"] == "job" and f"verify implement {ROOT_U}" in a["cmd"]       # the check again
    ws._state = None
    assert any("the agent that owned the whole build did not fix the build failure" in n["msg"]
               for n in ws.state["notes"])
    assert placements(ws)[key]["tried"] == ["master"]
    assert tak("verify", "implement", ROOT_U, "--ws", root) == 1        # the same failure: it waits once more
    a = nxt(ws)                                                         # no second master for it: the old rule
    assert a["action"] == "job" and f"verify implement {ROOT_U}" in a["cmd"]
    ws._state = None
    assert any("it stays with the ROOT integrator" in n["msg"] for n in ws.state["notes"])
    assert placements(ws)[key]["unit"] == ROOT_U and placements(ws)[key]["by"] == "rule"
    assert tak("verify", "implement", ROOT_U, "--ws", root) == 1
    rc = ws.receipt("implement", ROOT_U)
    assert rc["checks"][0]["check"] == "build.placed" and "eval_helper" in rc["errors"][0]
    a = nxt(ws)
    assert [(u["id"], u["agent"]) for u in units_of(a)] == [(ROOT_U, "integrator")] and sent_in(ws, a) == "implement"
    b = brief(ws, "implement", ROOT_U)
    assert "Build failures placed on you" in b and "eval_helper" in b and "failure-router" not in b


def test_errors_in_a_units_file_go_first_and_no_master_is_sent(ws):
    """cargo's summary (`aborting due to ...`) names no file and comes with every failed build: an error in a
    unit's file is that unit's, as before, and nothing is unplaced."""
    root = implemented(ws, link_in=None)
    write(ws, EVAL, "COMPILE_ERROR // LINK_ERROR(eval_helper)\n")
    assert tak("verify", "implement", "Evaluator", "--ws", root) == 1
    b = ws.receipt("implement", "Evaluator")["build"]
    assert "unplaced" not in b and not b["scope_ok"]
    assert tak("verify", "implement", "Lexer", "--ws", root) == 0
    assert tak("verify", "implement", ROOT_U, "--ws", root) == 1
    assert ws.receipt("implement", ROOT_U)["checks"][0]["check"] == "build"
    assert not (ws.tak / "build" / "placements.json").exists()


def test_a_failure_only_the_text_reader_sees_is_unplaced(ws):
    root = implemented(ws, link_in=None)
    write(ws, EVAL, "pub fn x() {} // TEXT_ERROR\n")
    assert tak("verify", "implement", "Evaluator", "--ws", root) == 0
    assert ws.receipt("implement", "Evaluator")["build"]["unplaced"]["why"] == "text_reader"


def test_levels_are_the_profiles_and_the_text_reader_reads_nothing_in_a_passing_build(ws):
    from tak.run.build import level_of, parse_diagnostics, parse_regex
    ts = r'^(?P<file>[^\s(][^(\n]*\.[cm]?tsx?)\((?P<line>\d+),\d+\): (?P<level>error|warning|message) (?P<text>.*)$'
    out = ("src/a.ts(4,41): error TS2304: Cannot find name 'foo'.\n"
           "src/b.ts(1,1): message TS6194: Found 1 error.\n"
           "src/c.ts(2,2): warning TS1: careful\n")
    got = [(d["file"], d["level"]) for d in parse_regex(ws, ts, out)]
    assert got == [("src/a.ts", "error"), ("src/b.ts", "note"), ("src/c.ts", "warning")]   # Informational diagnostic.
    assert level_of(None) == "error" and level_of("Warn", {"warning": ["warn"]}) == "warning"
    assert level_of("hint") == "note"                                   # Diagnostic severity overrides message wording.

    class Text:
        diagnostics = "text"
    passing = "warning: unused Result that must be used: this `Result` may be an error\n --> src/x.rs:3:5\n"
    assert parse_diagnostics(ws, Text, passing, "", 0) == []            # A warning mentioning an error is still a warning.
    failed = parse_diagnostics(ws, Text, "error: boom\n --> src/x.rs:1:1\n", "", 1)
    assert failed[0]["by"] == "text" and failed[0]["file"] == "src/x.rs"


def test_a_profile_with_bad_diag_levels_is_refused(tmp_path):
    import pytest

    from tak.core.util import TakError
    from tak.profiles.pairs import target_of
    raw = {"target": {"lang": "x", "exts": [".x"], "diagnostics": "regex",
                      "diag_regex": r"^(?P<file>\S+):(?P<line>\d+): (?P<text>.*)$", "diag_levels": {"fatal": ["f"]}}}
    with pytest.raises(TakError, match="diag_levels"):
        target_of(raw, tmp_path / "target.toml")
    raw["target"]["diag_levels"] = {"error": ["error", "fatal"]}
    assert target_of(raw, tmp_path / "target.toml").diag_levels == {"error": ["error", "fatal"]}


def test_the_same_code_that_prints_another_subset_of_its_errors_is_the_same_failure(ws, monkeypatch):
    """Treat changing diagnostic subsets from unchanged code as the same build failure."""
    import itertools

    from tak.run import build
    root = implemented(ws)
    commit_all(ws.target, "round")                   # the target is a git repo (tak commits each round)
    write(ws, EVAL, "pub fn x() { eval_helper() } // LINK_ERROR(eval_helper)\n// changed\n")
    n = itertools.count()
    monkeypatch.setattr(build, "_key", lambda _ws, _parts: f"build:{next(n):012x}")   # a new subset each build
    assert tak("verify", "implement", ROOT_U, "--ws", root) == 1
    key = ws.receipt("implement", ROOT_U)["placement"]["key"]
    for _ in range(2):                                    # the build's master does not fix it
        a = nxt(ws)
        the_build_master(ws, a)
        assert tak("verify", "master", "buildfix", "--ws", root) == 1   # another key, the same code: still there
        finish(ws, a)
    assert f"verify implement {ROOT_U}" in nxt(ws)["cmd"]
    assert tak("verify", "implement", ROOT_U, "--ws", root) == 1        # another key, the same code
    assert ws.receipt("implement", ROOT_U)["placement"]["key"] == key
    assert f"verify implement {ROOT_U}" in nxt(ws)["cmd"]               # left with the ROOT integrator: the check
    assert tak("verify", "implement", ROOT_U, "--ws", root) == 1
    rc = ws.receipt("implement", ROOT_U)
    assert rc["placement"]["key"] == key and rc["checks"][0]["check"] == "build.placed"
    assert list(placements(ws)) == [key] and "state" not in placements(ws)[key]
    a = nxt(ws)                                           # the integrator's turn, not the master's again
    assert [(u["id"], u["agent"]) for u in units_of(a)] == [(ROOT_U, "integrator")] and sent_in(ws, a) == "implement"
    # the integrator changes the code: what the build says now is a new failure, the old one is gone
    write(ws, EVAL, "pub fn x() { eval_helper() } // LINK_ERROR(eval_helper)\n// changed again\n")
    assert tak("verify", "implement", ROOT_U, "--ws", root) == 1
    new = ws.receipt("implement", ROOT_U)["placement"]["key"]
    assert new != key and placements(ws)[key]["state"] == "fixed"


def test_a_target_in_no_git_repo_has_no_code_state(ws, tmp_path, monkeypatch):
    from tak.testing.target import buildplace
    (tmp_path / "plain").mkdir()
    monkeypatch.setattr(ws, "target", tmp_path / "plain")
    assert buildplace.code_state(ws) is None
    up = {"key": "build:1", "why": "no_file"}
    assert buildplace.same_failure(ws, up, None) is up


def test_the_key_is_the_same_for_the_same_failure(ws):
    from tak.run.build import _key
    root = str(ws.target.resolve())
    assert _key(ws, [f"error at {root}/x 12 ms"]) == _key(ws, [f"error at {root}/x 15 ms"])
    assert _key(ws, ["undefined reference to `a'"]) != _key(ws, ["undefined reference to `b'"])
    assert re.match(r"^build:[0-9a-f]{12}$", _key(ws, ["x"]))


def test_a_check_sends_its_failures_back_max_attempts_times_whatever_their_words(ws):
    """A holding check sends its failures to the build's master `max_attempts` times in the run; after that a new
    failure is the ROOT integrator's, with a warning."""
    from tak.run import budget, trust
    root = implemented(ws)
    t = "build:implement:int.ROOT"
    for i in range(2):                                                   # max_attempts=2
        assert tak("verify", "implement", ROOT_U, "--ws", root) == 1
        a = nxt(ws)
        the_build_master(ws, a)
        write(ws, EVAL, ["// TEXT_ERROR\n", "pub fn x() { y() } // LINK_ERROR(y) TEXT_ERROR\n"][i])   # another failure
        assert tak("verify", "master", "buildfix", "--ws", root) == 0   # the one it was sent for is gone
        finish(ws, a)
        a = nxt(ws)
        assert a["action"] == "job" and f"verify implement {ROOT_U}" in a["cmd"]
    assert budget.out(ws, t) and [s["to"] for s in budget.sends(ws, t)] == ["master", "master"]
    # out of sends: the third failure is the ROOT integrator's, its try counts; no master for it
    assert tak("verify", "implement", ROOT_U, "--ws", root) == 1
    rc = ws.receipt("implement", ROOT_U)
    assert rc["checks"][0]["check"] == "build.placed" and not dispatch.waiting(ws, "implement", ROOT_U)
    assert placements(ws)[rc["placement"]["key"]]["by"] == "rule"
    [line] = [x for x in trust.lines(ws) if x.get("kind") == "build.sent_back"]
    assert line["unit"] == t and "sent back 2 times (master, master)" in line["errors"][-1]
    a = nxt(ws)
    assert [(u["id"], u["agent"]) for u in units_of(a)] == [(ROOT_U, "integrator")] and sent_in(ws, a) == "implement"
    # the check passes: its sends are cleared, a later failure starts with every send
    write(ws, EVAL, "pub fn x() {}\n")
    assert tak("verify", "implement", ROOT_U, "--ws", root) == 0
    assert budget.sends(ws, t) == []
