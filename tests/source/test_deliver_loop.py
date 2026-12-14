"""Route delivery-contract failures back to code owners, reopen fixes once, format each round, and report failed deliveries."""

import json
import subprocess

import pytest
from conftest import configure, drop_materials, hand_in, profiles_at
from helpers.acceptance import plan_calc
from helpers.flow import FILES, nxt, units_of, write

from tak.cli import main
from tak.core.util import TakError, read_json, read_jsonl, write_json
from tak.phases.common import master
from tak.phases.measure.loops import TESTFIX
from tak.run import delivercontract, trust
from tak.testing import deliver
from tak.testing.target import fmt
from tak.testing.translated import testunits, writers

EVAL = FILES["Evaluator"][0]            # calc/src/eval.rs, the unit Evaluator's

CONTRACT = """[deliver]
place = "rust"
delete = ["**/*.c", "src/*.h", "Makefile", "install.sh"]

[[deliver.build]]
name = "main"
commands = ["! grep -rn BADFMT rust", "sh build.sh {prefix}", "echo nothing named here; exit 3"]
checks = ["test -x {prefix}/bin/tool"]
source = false
install = { "bin/tool" = "exec" }
"""

BUILD = 'set -e\ntest -f rust/calc/src/lib.rs\nmkdir -p "$1/bin"\nprintf "#!/bin/sh\\n" > "$1/bin/tool"\nchmod +x "$1/bin/tool"\n'


def tak(ws, *args):
    return main([*args, "--ws", str(ws.root)])


def setup(ws, text=CONTRACT):
    c = ws.root.parent / "contract.toml"
    c.write_text(text)
    delivercontract.copy_contract(ws, c)
    plan_calc(ws)
    write(ws, EVAL, "BADFMT pub fn eval() {}\n")
    return ws


def test_keep_going_runs_every_command(ws, tmp_path):
    c = {"timeout": 60, "env": {}}
    b = {"name": "x", "commands": ["exit 1", "echo two", "exit 2"], "checks": ["exit 4"]}
    runs, errs, built = deliver.install.run_cmds(c, b, tmp_path, tmp_path / "p", tmp_path / "log")
    assert [x["cmd"] for x in runs] == ["exit 1"] and not built and len(errs) == 1     # Stop after the failed command.
    runs, errs, built = deliver.install.run_cmds(c, b, tmp_path, tmp_path / "p", tmp_path / "log", keep_going=True)
    assert [(x["kind"], x["i"], x["exit"]) for x in runs] == [("command", 0, 1), ("command", 1, 0), ("command", 2, 2),
                                                              ("check", 0, 4)]
    assert len(errs) == 3 and not built and runs[1].get("after_fail")
    runs, *_ = deliver.install.run_cmds(c, b, tmp_path, tmp_path / "p", tmp_path / "log", keep_going=True, upto=("command", 1))
    assert [x["i"] for x in runs] == [0, 1]
    runs, *_ = deliver.install.run_cmds(c, b, tmp_path, tmp_path / "p", tmp_path / "log", keep_going=True, upto=("check", 0))
    assert [(x["kind"], x["i"]) for x in runs] == [("command", 0), ("command", 1), ("command", 2), ("check", 0)]


def test_a_round_runs_the_contract_and_gives_one_failure_per_failing_command(ws, monkeypatch, tmp_path):
    """The exit code is what tak measures: one failure per failing command, whatever files its output names (they are
    in the detail, for the fix loop's agent to read). What fails after a failed command of its build may only follow
    from it. A translated test the deliverer names for the command is the failure's test file."""
    setup(ws)
    write(ws, "calc/tests/eval.rs", "BADFMT #[test] fn a() {}\n")
    monkeypatch.setattr(writers, "_writer", lambda w, rel: ("t.tests_test_eval.c", []) if rel == "calc/tests/eval.rs"
                        else (None, []))
    assert deliver.rounds.round_active(ws)
    out = deliver.rounds.check_round(ws, 0)
    assert out == {"runs": 4, "failed": 4}
    d = read_json(deliver.rounds.round_path(ws, 0))
    assert "named" not in d["builds"]["main"]["runs"][0]
    assert not (delivercontract.ddir(ws) / "round").exists()            # the round's tree is gone, its log is kept
    assert "BADFMT" in (testunits.tests_dir(ws) / "round_0" / "deliver-main.log").read_text()
    key = "deliver:main:command0"
    (it,) = deliver.rounds.failures(ws, 0)
    assert it["key"] == key and it["candidates"] == [] and "files" not in it
    assert "calc/src/eval.rs" in it["detail"] and "calc/tests/eval.rs" in it["detail"]   # the output: evidence
    assert deliver.rounds.summary(ws, 0) == {"total": 4, "passed": 0}
    # the deliverer says the cause is in the translated test: the failure's test file
    write_json(deliver.rounds.bugs_path(ws), {f"{key}|calc/tests/eval.rs": {
        "build": "main", "kind": "command", "i": 0, "file": "calc/tests/eval.rs", "why": "BADFMT", "status": "open"}})
    (it,) = deliver.rounds.failures(ws, 0)
    assert it["candidates"] == [] and it["files"] == ["calc/tests/eval.rs"]
    assert (it["test_file"], it["test_unit"]) == ("calc/tests/eval.rs", "t.tests_test_eval.c")
    assert "`calc/tests/eval.rs` is a translated test (written by `t.tests_test_eval.c`)" in it["detail"]


@pytest.mark.parametrize("keep", [[], ["*.md"]])
def test_a_check_that_a_deleted_folder_is_gone_passes_in_a_round(ws, keep):
    """A contract deletes a whole folder and checks that it is gone. The round's tree had the folder still, empty
    (tak left out its files, not the folder), so the check failed in every round, on no fault of the code. With a
    glob in `keep` tak deletes file by file, and the same holds. A folder the source has empty stays."""
    for rel in ("vendor/z/z.c", "vendor/z/LICENSE", "README.md"):
        (ws.source / rel).parent.mkdir(parents=True, exist_ok=True)
        (ws.source / rel).write_text("text\n")
    (ws.source / "spare").mkdir()
    setup(ws, CONTRACT.replace('"install.sh"]', f'"install.sh", "vendor/**"]\nkeep = {json.dumps(keep)}')
          .replace('commands = ["! grep -rn BADFMT rust", "sh build.sh {prefix}", "echo nothing named here; exit 3"]',
                   'commands = ["test ! -e vendor", "test -d spare", "test -f README.md"]')
          .replace('checks = ["test -x {prefix}/bin/tool"]', "checks = []"))
    assert deliver.rounds.check_round(ws, 0) == {"runs": 3, "failed": 0}


def test_a_run_with_no_contract_measures_nothing_more(ws):
    plan_calc(ws)
    assert not deliver.rounds.round_active(ws)
    assert deliver.rounds.failures(ws, 0) == [] and deliver.rounds.summary(ws, 0) == {}


def test_the_formatter_runs_on_every_code_file(ws, monkeypatch):
    plan_calc(ws)
    write(ws, EVAL, "BADFMT\n")
    write(ws, "calc/tests/eval.rs", "BADFMT\n")
    write(ws, "notes.txt", "BADFMT\n")
    monkeypatch.setattr(fmt, "command", lambda w: "sed -i s/BADFMT/fine/ {files}")
    r = fmt.fix(ws)
    assert r["ran"] and r["files"] >= 2
    assert (ws.target / EVAL).read_text() == "fine\n" and (ws.target / "calc/tests/eval.rs").read_text() == "fine\n"
    assert (ws.target / "notes.txt").read_text() == "BADFMT\n"            # not a code file
    monkeypatch.setattr(fmt, "command", lambda w: "no-such-formatter-xyz {files}")
    assert fmt.fix(ws)["errors"] and any("no-such-formatter-xyz" in n["msg"] for n in ws.state["notes"])
    monkeypatch.setattr(fmt, "command", lambda w: "")
    assert not fmt.fix(ws)["ran"]


def test_profiles_say_how_to_format():
    from conftest import ROOT

    from tak.profiles import pairs
    profiles_at(ROOT / "profiles")
    assert pairs.load_profile("python", "go").target.fmt_fix == "gofmt -w {files}"
    assert "{files}" in pairs.load_profile("c", "rust").target.fmt_fix


def _testfix_done(ws, rounds=1):
    """The loop ended at round rounds-1 with nothing left; the materials step done (it drops every file)."""
    hist = [{"round": r, "tests_total": 1, "tests_passed": 1, "pass_rate": 1.0, "diff_total": 0, "diff_matched": 0,
             "failures": 0, "not_sent": 0} for r in range(rounds)]
    ws.state["testfix"] = {"round": rounds - 1, "history": hist}
    configure(ws, acceptance={"kind": "off"})
    ws.set_phase("materials")
    drop_materials(ws)


def _round_results(ws, r):
    write_json(testunits.tests_dir(ws) / f"results_{r}.json", {"total": 1, "passed": 1, "pass_rate": 1.0, "tests": []})
    from tak.testing.diff import difftest
    write_json(difftest.dt_dir(ws) / f"results_{r}.json", {"total": 0, "matched": 0, "mismatches": []})
    deliver.rounds.check_round(ws, r)


def _deliverer(ws):
    """What a deliverer does: the old files out, a build script, then the check."""
    d = delivercontract.delivered(ws)
    for f in [*d.rglob("*.c"), *(d / "src").glob("*.h"), d / "Makefile"]:
        f.unlink(missing_ok=True)
    (d / "build.sh").write_text(BUILD)


def test_a_failure_of_the_code_at_the_delivery_reopens_the_fix_loop(ws):
    setup(ws, CONTRACT.replace(', "echo nothing named here; exit 3"', ""))
    _testfix_done(ws)
    a = nxt(ws)
    assert ws.state["phase"] == "deliver" and "deliver baseline" in a["cmd"]
    assert tak(ws, "deliver", "baseline") == 0
    a = nxt(ws)
    assert [u["id"] for u in units_of(a)] == ["deliver"]
    from tak.phases.table import brief
    assert "tak deliver code-bug" in brief(ws, "deliver", "deliver")
    _deliverer(ws)
    assert tak(ws, "verify", "deliver") == 1
    errs = ws.receipt("deliver", "deliver")["errors"]
    assert any("! grep -rn BADFMT rust" in e for e in errs)
    # the deliverer may not fix it: it says whose it is, with a line of the output
    with pytest.raises(TakError, match="copy a line"):
        deliver.rounds.report_bug(ws, "rust/calc/src/eval.rs", "command0", "a line that is not in the log")
    with pytest.raises(TakError, match="no file of the target"):
        deliver.rounds.report_bug(ws, "build.sh", "command0", "rust/calc/src/eval.rs:1:BADFMT pub fn eval() {}")
    with pytest.raises(TakError, match="--command"):
        deliver.rounds.report_bug(ws, "rust/calc/src/eval.rs", "command9", "rust/calc/src/eval.rs:1:BADFMT pub fn eval() {}")
    assert tak(ws, "deliver", "code-bug", "rust/calc/src/eval.rs", "--command", "! grep -rn BADFMT rust",
               "--why", "rust/calc/src/eval.rs:1:BADFMT pub fn eval() {}") == 0
    a = nxt(ws)
    # the fix loop runs again, with what the deliverer did kept
    assert ws.state["phase"] == "testfix" and "check run 1" in a["cmd"]
    assert ws.state["testfix"]["reopen"]["after"] == 0 and ws.state["deliver"]["reopened"] == 1
    assert not delivercontract.delivered(ws).exists() and ws.attempts("deliver", "deliver") == 0
    ov = read_json(deliver.place.overlay_dir(ws) / "overlay.json")
    assert "build.sh" in ov["files"] and "src/eval.c" in ov["deleted"]
    assert any(x["kind"] == "deliver.reopened" for x in trust.lines(ws))
    _round_results(ws, 1)
    runs = read_json(deliver.rounds.round_path(ws, 1))["builds"]["main"]["runs"]
    assert [x["exit"] for x in runs] == [1, 0, 0]               # the deliverer's build glue is in the round's tree
    from helpers.fixloop import the_master

    a = nxt(ws)                                                 # the loop's agent once more, from round 1
    the_master(a)
    assert a["why"].startswith("the delivery says 1 failures of its contract are the code's: 1 cases fail in round 1")
    assert master.failing(ws, TESTFIX, 1)["failing"] == {"deliver": ["deliver:main:command0"]}
    b = brief(ws, "testfix", "master")
    assert "## Why this loop runs again" in b and "`deliver:main:command0`" in b and "Round 1 has already been run" in b
    assert "use a new number (2, 3, ...)" in b
    write(ws, EVAL, "pub fn eval() {}\n")                       # its fix, and a round of its own
    _round_results(ws, 2)
    assert tak(ws, "verify", "master", "testfix") == 0
    _finish(ws, a)
    a = nxt(ws)
    hist = ws.state["testfix"]["history"]
    assert [(h["round"], h.get("deliver_passed")) for h in hist] == [(0, None), (1, 2), (2, 3)]
    assert ws.state["phase"] == "deliver" and [u["id"] for u in units_of(a)] == ["deliver"]
    d = delivercontract.delivered(ws)
    assert (d / "build.sh").read_text() == BUILD and not (d / "src" / "eval.c").exists()   # its work is back
    assert "fix loop ran again" in brief(ws, "deliver", "deliver")
    assert tak(ws, "verify", "deliver") == 0
    nxt(ws)
    log = subprocess.run(["git", "-C", str(d), "log", "--format=%s"], capture_output=True, text=True,
                         check=False).stdout
    assert "tak: delivered" in log
    assert tak(ws, "report") == 0
    assert "did not pass its check" not in (ws.root / "REPORT.md").read_text()


def test_a_failure_the_deliverer_named_is_read_where_its_file_moved_to(ws, monkeypatch):
    """The fix loop that runs again for a failure the deliverer named may move the file. In a C to Java run the
    twelve failures said "a public class outside the package", the loop's agent moved the files, and the
    deliverer's next brief listed its twelve failures under paths that were gone. The book keeps the path the
    deliverer gave; every reader gets the path the file has now (tak/run/moved.py), and the words around it are
    the same."""
    from helpers.fixloop import the_master

    from tak.phases.table import brief
    from tak.run import moved
    from tak.testing.target import tfiles
    new, key = "calc/src/engine/eval.rs", "deliver:main:command0"

    def why(b: str) -> str:
        return b.split("## Why this loop runs again")[1].split("\n## ")[0]
    setup(ws, CONTRACT.replace(', "echo nothing named here; exit 3"', ""))
    _testfix_done(ws)
    nxt(ws)
    assert tak(ws, "deliver", "baseline") == 0
    nxt(ws)
    _deliverer(ws)
    assert tak(ws, "verify", "deliver") == 1
    assert tak(ws, "deliver", "code-bug", "rust/calc/src/eval.rs", "--command", "command0",
               "--why", "rust/calc/src/eval.rs:1:BADFMT pub fn eval() {}") == 0
    nxt(ws)
    assert ws.state["phase"] == "testfix" and ws.state["testfix"]["reopen"]["keys"] == [f"{key}|{EVAL}"]
    tfiles.snapshot(ws, "tak: test round 1", tag=ws.tag("test-round-1"))      # as `tak check run 1` commits the code
    _round_results(ws, 1)
    a = nxt(ws)
    the_master(a)
    before = why(brief(ws, "testfix", "master"))
    assert f"`{key}` (it names `{EVAL}`)" in before
    (it,) = deliver.rounds.failures(ws, 1)
    assert it["files"] == [EVAL] and it["candidates"][0]["unit"] == "Evaluator"
    # the loop's agent takes the fault out and moves the file; its next round commits the move
    write(ws, new, "pub fn eval() {}\n")
    (ws.target / EVAL).unlink()
    tfiles.snapshot(ws, "tak: test round 2", tag=ws.tag("test-round-2"))
    _round_results(ws, 2)
    book = deliver.rounds.bugs_path(ws).read_bytes()
    assert why(brief(ws, "testfix", "master")) == before.replace(f"`{EVAL}`", f"`{new}`")   # an agent sent again
    (it,) = deliver.rounds.failures(ws, 1)                      # the round that failed, read again: the unit is found
    assert it["files"] == [new] and it["candidates"][0]["unit"] == "Evaluator"
    assert deliver.rounds.read_bugs(ws)[f"{key}|{EVAL}"]["file"] == new
    assert tak(ws, "verify", "master", "testfix") == 0
    _finish(ws, a)
    a = nxt(ws)
    assert ws.state["phase"] == "deliver" and [u["id"] for u in units_of(a)] == ["deliver"]
    b = brief(ws, "deliver", "deliver")
    with monkeypatch.context() as m:
        m.setattr(moved, "table", lambda w: {})                 # the books read as they are written
        written = brief(ws, "deliver", "deliver")
    line = "- `{}` (command 0 of build `main`): "
    assert line.format(new) in b and line.format(EVAL) in written
    assert b == written.replace(line.format(EVAL), line.format(new))        # the path, and no other word
    assert f"`rust/{new}`" not in b.split("no step of the migration lists them")[-1]     # nor is it on no book
    # nothing was written for it, and the commands that write the book keep the deliverer's path
    assert deliver.rounds.bugs_path(ws).read_bytes() == book
    assert deliver.rounds.mark_bugs(ws, "sent", "left") == [f"{key}|{EVAL}"]
    assert read_json(deliver.rounds.bugs_path(ws)) == {f"{key}|{EVAL}": {
        **read_json(deliver.rounds.bugs_path(ws))[f"{key}|{EVAL}"], "file": EVAL, "status": "left"}}
    assert deliver.rounds.mark_bugs(ws, "left", "sent") == [f"{key}|{EVAL}"]
    # the report names the move and its evidence for a person, and the file is on no list of files nobody holds
    assert deliver.place.placed(ws)["unheld"] == []
    assert tak(ws, "verify", "deliver") == 0
    nxt(ws)
    assert tak(ws, "report") == 0
    rep = (ws.root / "REPORT.md").read_text()
    assert "## Files that changed place" in rep and f"- `{EVAL}` → `{new}` (unit `Evaluator`; " in rep
    assert "target:unheld" not in rep and "missing file" not in rep


# A round's failures that the delivered repo's own check passes.
GLUE = CONTRACT.replace(', "echo nothing named here; exit 3"', "")
TWO = GLUE + """
[[deliver.build]]
name = "lint"
commands = ["! grep -rn BADLINT rust", "mkdir -p {prefix}/share && echo ok > {prefix}/share/lint"]
source = false
install = { "share/lint" = "file" }
"""


def _loop_ends_with_the_rounds_failures(ws, text, code="pub fn eval() {}\n"):
    """The fix loop measured round 0 and its agent left what fails there, with a line for each: no build file of
    the deliverer's is in the round's tree yet, so the command that calls it fails. Then the run is at the delivery,
    the delivered repo made."""
    from helpers.fixloop import master_returns, the_master
    setup(ws, text)
    write(ws, EVAL, code)
    ws.state["config"]["acceptance"] = {"kind": "off"}
    ws.state["testfix"] = {"round": 0, "history": []}
    ws.save()
    ws.set_phase("testfix")
    _round_results(ws, 0)
    a = nxt(ws)
    the_master(a)
    keys = [it["key"] for it in deliver.rounds.failures(ws, 0)]
    master_returns(ws, a, left={k: f"said of {k}" for k in keys}, measure=False)
    nxt(ws)
    ws._state = None
    assert ws.state["phase"] == "materials" and ws.state["testfix"]["closed"]
    drop_materials(ws)
    nxt(ws)
    assert tak(ws, "deliver", "baseline") == 0
    assert [u["id"] for u in units_of(nxt(ws))] == ["deliver"]
    return keys


def test_a_contract_failure_the_delivered_repo_passes_is_no_known_failure(ws):
    """A round runs the contract on tak's own copy of what the delivery will be, before the deliverer wrote the
    repo's build for the new code: the command that needs it fails in every round, and the loop ends with it left.
    The deliverer's check then runs the same command on the delivered repo. Two real runs were reported "delivered
    with 3 known failures" for three such commands, though the delivered repo passed its check."""
    keys = _loop_ends_with_the_rounds_failures(ws, GLUE)
    assert keys == ["deliver:main:command1"]
    (line,) = [x for x in trust.lines(ws) if (x["phase"], x["unit"]) == ("testfix", "final")]
    assert "1 failures left in round 0" in line["errors"][0]
    assert [x["key"] for x in master.known(ws, TESTFIX)] == keys and master.passed_later(ws, TESTFIX) == []
    assert deliver.rounds.passed_delivered(ws, 0) == set()                      # no check of the delivered repo yet
    _deliverer(ws)
    assert tak(ws, "verify", "deliver") == 0
    # the check of the delivered repo keeps each run: the same place and command as the round's
    runs = ws.receipt("deliver", "deliver")["builds"]["main"]["runs"]
    assert [(x["kind"], x["i"], x["exit"]) for x in runs] == [("command", 0, 0), ("command", 1, 0), ("check", 0, 0)]
    assert runs[1]["cmd"] == "sh build.sh {prefix}" and "out" not in runs[1]
    assert deliver.rounds.passed_delivered(ws, 0) == {"deliver:main:command1", "deliver:main:check0"}
    nxt(ws)
    ws._state = None
    assert ws.state["phase"] in ("report", "done")
    assert master.known(ws, TESTFIX) == []
    assert master.passed_later(ws, TESTFIX) == [{"key": keys[0], "kind": "deliver", "why": f"said of {keys[0]}"}]
    assert not [x for x in trust.lines(ws) if (x["phase"], x["unit"]) == ("testfix", "final")]     # taken back
    raw = [x for x in read_jsonl(trust.path(ws)) if (x["phase"], x["unit"]) == ("testfix", "final")]
    assert [x["action"] for x in raw] == ["gone_on", "cleared"]                 # the file keeps both
    assert "pass in the delivered repo's own check: deliver:main:command1" in raw[1]["errors"][0]
    assert any("testfix final: warning taken back" in n["msg"] and n["level"] != "warn" for n in ws.state["notes"])
    assert tak(ws, "report") == 0
    rep = (ws.root / "REPORT.md").read_text()
    assert "known failures" not in rep and "### Known failures" not in rep
    assert "- 1 failures of test round 0 pass in the delivered repo's own check: not failures of the delivery" in rep
    block = rep.split("### Failed in the round, pass in the delivered repo")[1].split("\n## ")[0]
    assert "1 cases failed in round 0 and pass in the delivered repo." in block
    assert f"- `{keys[0]}` (deliver): said of {keys[0]}" in block


def test_a_case_that_still_fails_stays_known_beside_one_the_delivery_passed(ws):
    """Each run is judged by itself: the delivered repo fails its check on one build, and still settles the command
    of the other build that passes in it. What still fails stays a known failure, and the line of the warnings
    names both."""
    keys = _loop_ends_with_the_rounds_failures(ws, TWO, code="BADLINT pub fn eval() {}\n")
    assert keys == ["deliver:main:command1", "deliver:lint:command0"]
    _deliverer(ws)
    ws.state["deliver"]["reopened"] = 1                         # no fix round left
    ws.save()
    for _ in range(ws.config["max_attempts"]):
        assert tak(ws, "verify", "deliver") == 1
        nxt(ws)
    ws._state = None
    assert ws.state["phase"] in ("report", "done")
    assert [x["key"] for x in master.known(ws, TESTFIX)] == ["deliver:lint:command0"]
    assert [x["key"] for x in master.passed_later(ws, TESTFIX)] == ["deliver:main:command1"]
    (line,) = [x for x in trust.lines(ws) if (x["phase"], x["unit"]) == ("testfix", "final")]
    assert line["errors"] == [("1 failures left in round 0 (the last one measured): deliver:lint:command0; 1 more "
                               "failed there and pass in the delivered repo's own check: deliver:main:command1")]
    assert line["kind"] == "testfix.left_after_loop"
    assert tak(ws, "report") == 0
    rep = (ws.root / "REPORT.md").read_text()
    assert "- Delivered with 1 known failures" in rep
    known = rep.split("### Known failures")[1].split("###")[0]
    assert "1 cases still fail in round 0" in known and "`deliver:lint:command0`" in known
    assert "`deliver:main:command1`" not in known
    assert "`deliver:main:command1`" in rep.split("### Failed in the round, pass in the delivered repo")[1]


def test_nothing_is_settled_by_a_check_that_ran_no_build_or_by_an_older_receipt(ws):
    """Only what was measured counts: the same build, place and command, exit 0, in the receipt of the deliverer's
    check. A check that stopped before its builds, a receipt of a kit that kept no runs, and another command at
    the same place settle nothing."""
    setup(ws, GLUE)
    write(ws, EVAL, "pub fn eval() {}\n")
    deliver.rounds.check_round(ws, 0)
    failed = {"deliver:main:command1", "deliver:main:check0"}
    ok = [{"kind": "command", "i": 0, "cmd": "! grep -rn BADFMT rust", "exit": 0},
          {"kind": "command", "i": 1, "cmd": "sh build.sh {prefix}", "exit": 0},
          {"kind": "check", "i": 0, "cmd": "test -x {prefix}/bin/tool", "exit": 0}]

    def settled(builds):
        ws.write_receipt("deliver", "deliver", True, {"builds": builds})
        return deliver.rounds.passed_delivered(ws, 0)
    assert deliver.rounds.passed_delivered(ws, 0) == set()                              # no receipt
    assert settled({}) == set()                                                         # stopped before the builds
    assert settled({"main": {"ok": True, "installed": 1}}) == set()                     # a kit that kept no runs
    assert settled({"other": {"ok": True, "runs": ok}}) == set()                        # another build
    assert settled({"main": {"ok": True, "runs": ok}}) == failed
    assert settled({"main": {"ok": False, "runs": [ok[0], {**ok[1], "exit": 2}, ok[2]]}}) == {"deliver:main:check0"}
    assert settled({"main": {"ok": True, "runs": [ok[0], {**ok[1], "cmd": "sh other.sh {prefix}"}, ok[2]]}}) \
        == {"deliver:main:check0"}                                                      # another command there
    assert deliver.rounds.passed_delivered(ws, 5) == set()                              # a round never measured


def test_the_agent_of_the_loop_that_ran_again_changes_the_deliverers_file_with_its_code(ws):
    """The fix loop runs again for a failure the deliverer said is the code's, and its agent moves a file of the
    code to fix it. The build file the deliverer wrote names the old path; tak keeps that file and puts it back on
    every round's tree, so the round after the move fails the contract's build on it. In a C to Java run the agent
    moved eighteen files, round 7 passed 4 of 12 runs of the contract (round 6: 10), and the agent, who could not
    write the kept file, proved its fix in a scratch copy and left the round failing. The kept files are its to
    change now: the next round runs on what it wrote, and so does the next delivery."""
    from helpers.acceptance import guard_says
    from helpers.fixloop import the_master

    from tak.testing.target import tfiles
    new, glue = "calc/src/engine/eval.rs", BUILD.replace("calc/src/lib.rs", "calc/src/eval.rs")
    setup(ws, GLUE)
    _testfix_done(ws)
    nxt(ws)
    assert tak(ws, "deliver", "baseline") == 0
    nxt(ws)
    _deliverer(ws)
    d = delivercontract.delivered(ws)
    (d / "build.sh").write_text(glue)                           # the deliverer's build file names a code file
    assert tak(ws, "verify", "deliver") == 1
    assert tak(ws, "deliver", "code-bug", "rust/calc/src/eval.rs", "--command", "command0",
               "--why", "rust/calc/src/eval.rs:1:BADFMT pub fn eval() {}") == 0
    nxt(ws)
    assert ws.state["phase"] == "testfix"
    kept = deliver.place.overlay_dir(ws) / "files" / "build.sh"
    assert kept.read_text() == glue
    tfiles.snapshot(ws, "tak: test round 1", tag=ws.tag("test-round-1"))
    _round_results(ws, 1)
    a = nxt(ws)
    the_master(a)
    # its brief says where the deliverer's files are kept and that they are its to change; no word of it when the
    # deliverer kept no file (it only deleted some)
    from tak.phases.table import brief
    why = brief(ws, "testfix", "master").split("## Why this loop runs again")[1].split("\n## ")[0]
    assert (f"put back from `{kept.parent}/` (`build.sh`), on a tree where the new code sits under `rust/`: they "
            "are yours to change in that folder in this loop") in why
    kept.rename(ws.root / "aside")
    assert "yours to change in that folder" not in brief(ws, "testfix", "master")
    (ws.root / "aside").rename(kept)
    # the loop's agent takes the fault out and moves the file: the round after it fails on the kept build file
    write(ws, new, "pub fn eval() {}\n")
    (ws.target / EVAL).unlink()
    tfiles.snapshot(ws, "tak: test round 2", tag=ws.tag("test-round-2"))
    _round_results(ws, 2)
    runs = read_json(deliver.rounds.round_path(ws, 2))["builds"]["main"]["runs"]
    assert [x["exit"] for x in runs] == [0, 1, 1] and deliver.rounds.summary(ws, 2) == {"total": 3, "passed": 1}
    assert [it["key"] for it in deliver.rounds.failures(ws, 2)] == ["deliver:main:command1"]
    # the kept file is the agent's to write (the list beside it is not); the next round runs on its change
    assert guard_says(ws, kept) == "allow" and guard_says(ws, kept.parent.parent / "overlay.json") == "deny"
    kept.write_text(glue.replace("calc/src/eval.rs", new))
    _round_results(ws, 3)
    assert deliver.rounds.summary(ws, 3) == {"total": 3, "passed": 3} and deliver.rounds.failures(ws, 3) == []
    assert tak(ws, "verify", "master", "testfix") == 0
    _finish(ws, a)
    a = nxt(ws)
    assert ws.state["phase"] == "deliver" and [u["id"] for u in units_of(a)] == ["deliver"]
    assert (d / "build.sh").read_text() == glue.replace("calc/src/eval.rs", new)     # the deliverer works on from it
    assert tak(ws, "verify", "deliver") == 0
    nxt(ws)
    assert not [x for x in trust.lines(ws) if (x["phase"], x["unit"]) == ("testfix", "final")]
    assert tak(ws, "report") == 0
    rep = (ws.root / "REPORT.md").read_text()
    assert "known failures" not in rep and "pass in the delivered repo" not in rep
    said = rep.split("## Delivery")[1].split("\n## ")[0]
    assert "its agent changed 1 of the files the deliverer had written besides the code" in said
    assert "worked on from them: `build.sh`." in said


def test_a_delivery_that_fails_is_marked(ws, capsys, tmp_path):
    setup(ws)
    _testfix_done(ws)
    nxt(ws)
    assert tak(ws, "deliver", "baseline") == 0
    nxt(ws)
    _deliverer(ws)
    ws.state["deliver"]["reopened"] = 1                         # no fix round left
    ws.save()
    for _ in range(ws.config["max_attempts"]):
        assert tak(ws, "verify", "deliver") == 1
        assert tak(ws, "deliver", "code-bug", "rust/calc/src/eval.rs", "--command", "command0",
                   "--why", "rust/calc/src/eval.rs:1:BADFMT pub fn eval() {}") == 0
        nxt(ws)                                                 # the driver says the try is over (a try counted)
    assert ws.state["phase"] == "report"
    d = delivercontract.delivered(ws)
    log = subprocess.run(["git", "-C", str(d), "log", "--format=%s"], capture_output=True, text=True,
                         check=False).stdout
    assert log.startswith("tak: delivery failed its check")
    assert not subprocess.run(["git", "-C", str(d), "status", "--porcelain"], capture_output=True, text=True,
                              check=False).stdout.strip()
    assert read_json(deliver.rounds.bugs_path(ws))["deliver:main:command0|calc/src/eval.rs"]["status"] == "left"
    assert tak(ws, "report") == 0
    rep = (ws.root / "REPORT.md").read_text()
    head = rep.split("## ", 1)[0]
    assert "The delivery did not pass its check" in head and "`calc/src/eval.rs`" in head
    # its answer was read at every try: the note gives the check as the reason, not an answer nobody could read
    assert "deliver deliver: dropped (no answer of its tries passed its check)" in rep and "could not be read" not in rep
    capsys.readouterr()
    dest = tmp_path / "dest"
    assert tak(ws, "deliver", "export", str(dest)) == 0
    assert "warning: the delivery did not pass its check" in capsys.readouterr().err


def test_a_split_repo_runs_the_contract_in_its_final_check(mws):
    """A module's own rounds hold a part of the target only; the final check (loop `wire`) has all of it: the
    contract runs there, on the mixed tree with the target in it; a failing command is one failure, drafted on the
    module whose folder its output names (a hint for the loop's agent). A failure of the code the deliverer reports
    sends the run back to that loop."""
    import json

    from helpers.flow import write as fwrite

    from tak.phases.finish import step_finish
    from tak.phases.modules import wire
    ws = mws
    c = ws.root.parent / "contract.toml"
    c.write_text(CONTRACT.replace(', "echo nothing named here; exit 3"', ""))
    delivercontract.copy_contract(ws, c)
    ws.state.update({"modules_done": ["core", "cli"], "phase": "wire", "module": None})
    ws.save()
    fwrite(ws, ".fake_tests.json", json.dumps({}))
    fwrite(ws, "Cargo.toml", "[workspace]\n")
    fwrite(ws, "core/src/eval.rs", "BADFMT pub fn eval() {}\n")
    assert deliver.rounds.wire_active(ws) and not deliver.rounds.round_active(ws)
    f = wire.final_check(ws, 0)
    assert f["delivery_contract"]["failed"] == 3     # the grep; the build glue no one wrote yet, and its check
    (it,) = [i for i in f["failures"] if i["key"].startswith("deliver:")]
    assert it["key"] == "deliver:main:command0" and it["module"] == "core"
    assert (it["placed_by"], it["unsure"]) == ("draft", "text")
    # the delivery: the deliverer reports it; the final check runs again from the next round
    ws.state["wire"] = {"round": 0, "history": [{"round": 0, "failures": 1}]}
    ws.save()
    ws.set_phase("deliver")
    delivercontract.delivered(ws).mkdir()
    write_json(deliver.rounds.bugs_path(ws), {f"{it['key']}|core/src/eval.rs": {"build": "main", "kind": "command", "i": 0, "file": "core/src/eval.rs",
                                                   "why": "core/src/eval.rs:1:BADFMT", "status": "open"}})
    assert step_finish.reopen_fix(ws)
    bug = f"{it['key']}|core/src/eval.rs"
    assert ws.state["phase"] == "wire" and ws.state["wire"]["reopen"] == {"after": 0, "base": 1, "keys": [bug]}
    for i in [wire.uid(e) for e in wire.edges(ws)] + wire.kept_units(ws) + wire.acc_units(ws):
        ws.write_receipt("wire", i, True, {})
    a = nxt(ws)
    assert "wire check --round 1" in a["cmd"]
    assert tak(ws, "wire", "check", "--round", "1") == 0
    # the final check's master is sent from that round, its brief naming what the deliverer said
    from helpers.fixloop import the_master

    from tak.phases.table import brief
    a = nxt(ws)
    the_master(a)
    b = brief(ws, "wirefix", "master")
    assert "## Why this loop runs again" in b and "`deliver:main:command0` (it names `core/src/eval.rs`)" in b
    assert "Round 1 has already been run" in b and "use a new number (2, 3, ...)" in b
    # the final check's loop reads its own rounds: what the delivered repo's check passes of round 1's failures
    from tak.phases.modules.loops import WIREFIX
    assert WIREFIX.passed_later(ws, 1) == set()
    failed = [x for x in read_json(deliver.rounds.wire_path(ws, 1))["builds"]["main"]["runs"] if x["exit"] != 0]
    assert failed and all(x["kind"] == "check" or x["i"] > 0 for x in failed[1:])
    ws.write_receipt("deliver", "deliver", False, {"builds": {"main": {"runs": [{**x, "exit": 0} for x in failed[1:]]}}})
    assert WIREFIX.passed_later(ws, 1) == {deliver.rounds.key_of("main", x["kind"], x["i"]) for x in failed[1:]}


# Delivery failures: whole-command routing, cross-unit fixes, and reopened-round limits.
LEX = FILES["Lexer"][0]
API_LINE = "the API has more than the contract: eval and lexer are public"
API_CONTRACT = CONTRACT.replace('"! grep -rn BADFMT rust", ', "").replace(
    ', "echo nothing named here; exit 3"', "").replace(
    'checks = ["test -x {prefix}/bin/tool"]',
    f'checks = ["test -x {{prefix}}/bin/tool", "! grep -rqs BADAPI rust || {{ echo \'{API_LINE}\'; exit 1; }}"]')
KW = "deliver:main:check1"              # the failing check: its output names no path


def _api_round(ws, r=0, bad=(EVAL,)):
    """A fix round whose contract builds and whose second check fails with an output that names no path."""
    setup(ws, API_CONTRACT)
    for f in bad:
        write(ws, f, "BADAPI pub fn x() {}\n")
    ws.state["config"]["acceptance"] = {"kind": "off"}
    ws.state["testfix"] = {"round": r, "history": []}
    ws.save()
    ws.set_phase("testfix")
    (ws.source / "build.sh").write_text(BUILD)
    _round_results(ws, r)


def _said(ws, files, kind="check", i=1, at="2026-01-01T00:00:00", why=API_LINE):
    write_json(deliver.rounds.bugs_path(ws), {f"{deliver.rounds.key_of('main', kind, i)}|{f}": {
        "build": "main", "kind": kind, "i": i, "file": f, "why": why, "at": at, "status": "sent"} for f in files})


def _finish(ws, a):
    hand_in(ws, a["label"])
    ws._state = None


def test_a_key_is_one_command():
    assert deliver.rounds.key_of("main", "check", 1) == KW


def test_a_failing_command_that_names_no_file_is_one_failure_of_the_fix_loop(ws, tmp_path):
    """A command of the contract that fails with no path named is one failing case of the round, for the loop's
    agent as any other; it passes only when the command passes."""
    from helpers.fixloop import the_master

    _api_round(ws)
    assert deliver.rounds.summary(ws, 0) == {"total": 3, "passed": 2}
    items = deliver.rounds.failures(ws, 0)
    assert [it["key"] for it in items] == [KW] and items[0]["candidates"] == []
    assert "it passes when the command passes" in items[0]["detail"] and API_LINE in items[0]["detail"]
    f = master.failing(ws, TESTFIX, 0)
    assert f["failing"] == {"deliver": [KW]} and f["totals"]["delivery contract"] == {"passed": 2, "total": 3}
    the_master(nxt(ws))


def test_a_failure_after_a_failed_command_of_its_build_is_not_a_failure_of_its_own(ws):
    """The first command that fails and names no file is one failure; what fails after a failed command may only
    follow from it. A check with every command passing is a root too (the round above)."""
    setup(ws, CONTRACT.replace('"! grep -rn BADFMT rust", ', '"echo no path here; exit 5", '))
    out = deliver.rounds.check_round(ws, 0)
    assert out["failed"] == 4
    assert [it["key"] for it in deliver.rounds.failures(ws, 0)] == ["deliver:main:command0"]


def test_the_deliverers_word_on_files_of_several_units_is_one_failure(ws, tmp_path):
    """Files of two units for one command whose output names none of them: one failure for the whole command, with
    the files the deliverer named as a draft of where its cause is (`said`). It passes when the command passes: a
    fix in one of the two files is not a pass."""
    setup(ws, API_CONTRACT)
    write(ws, EVAL, "BADAPI pub fn eval() {}\n")
    write(ws, LEX, "BADAPI pub fn lex() {}\n")
    _testfix_done(ws)
    nxt(ws)
    assert tak(ws, "deliver", "baseline") == 0
    nxt(ws)
    _deliverer(ws)
    assert tak(ws, "verify", "deliver") == 1
    for f in (EVAL, LEX):
        assert tak(ws, "deliver", "code-bug", f"rust/{f}", "--command", "check1", "--why", API_LINE) == 0
    a = nxt(ws)
    assert ws.state["phase"] == "testfix" and "check run 1" in a["cmd"]
    _round_results(ws, 1)
    items = deliver.rounds.failures(ws, 1)
    assert [it["key"] for it in items] == [KW] and items[0]["files"] == sorted([EVAL, LEX])
    assert [(c["unit"], c["by"]) for c in items[0]["candidates"]] == [("Evaluator", "said"), ("Lexer", "said")]
    assert "changes them together" in items[0]["detail"] and LEX in items[0]["detail"]



def test_the_deliverers_word_on_files_the_output_names(ws, monkeypatch, tmp_path):
    """The output naming files makes no key of its own: one failure for the command. The deliverer's word is the
    first candidate when its files for the command are one unit's, and a candidate each when they are of two."""
    setup(ws)
    write(ws, LEX, "BADFMT pub fn lex() {}\n")
    deliver.rounds.check_round(ws, 0)
    key = "deliver:main:command0"
    (it,) = deliver.rounds.failures(ws, 0)
    assert it["key"] == key and it["candidates"] == []
    _said(ws, [EVAL], "command", 0)
    (it,) = deliver.rounds.failures(ws, 0)
    assert it["candidates"][0]["by"] == "deliverer" and it["files"] == [EVAL]
    _said(ws, [EVAL, LEX], "command", 0)
    (it,) = deliver.rounds.failures(ws, 0)
    assert {c["by"] for c in it["candidates"]} == {"said"} and it["files"] == sorted([EVAL, LEX])
    # a translated test the deliverer names for a command: the failure's test file
    monkeypatch.setattr(writers, "_writer", lambda w, rel: ("t.tests_test_eval.c", []) if rel == "calc/tests/eval.rs"
                        else (None, []))
    _said(ws, ["calc/tests/eval.rs"], "command", 2)
    it = next(x for x in deliver.rounds.failures(ws, 0) if x["key"] == "deliver:main:command2")
    assert it["test_unit"] == "t.tests_test_eval.c" and it["candidates"] == []
