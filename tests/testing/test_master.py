"""The master of a fix loop (tak/phases/common/master.py, fixloop.py): what it reads of a round, what it hands in, how often it
is sent. The loops that use this frame are those of a split repo (the mixed build, the final check). Here it runs on the
rounds of a repo in one piece, which need no module: the lead that owns those in a run (tak/phases/measure/step_lead.py) is
put aside."""

import json

import pytest
from conftest import configure, hand_in
from helpers.fixloop import RIGHT, calc, form, loop, without_lead
from helpers.flow import nxt, run_job, tak, units_of, write

from tak.driver import dispatch
from tak.phases.common import master
from tak.phases.measure.loops import TESTFIX
from tak.phases.table import brief
from tak.run import dispatched, scratch, trust
from tak.testing import rounds


@pytest.fixture(autouse=True)
def _frame(monkeypatch):
    without_lead(monkeypatch)


def round0(ws, **config):
    """A workspace whose round 0 is measured: 5 difftest cases, `1/0` wrong on the target, one passing test."""
    root = loop(ws, **config)
    a = nxt(ws)
    assert "check run 0" in a["cmd"] and run_job(a) == 0
    return root


def test_a_round_is_read_from_the_disk_and_its_failing_cases_are_listed(ws, capsys):
    root = round0(ws)
    assert rounds.numbers(ws) == [0]
    capsys.readouterr()
    assert tak("check", "failing", "0", "--ws", root) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["failures"] == 1 and out["failing"] == {"difftest": ["diff:c4"]}
    assert out["totals"]["difftest"] == {"passed": 4, "total": 5} and out["totals"]["tests"] == {"passed": 1, "total": 1}
    assert tak("check", "failing", "1", "--ws", root) != 0             # a round nobody measured is said, not read
    assert "round 1 was not measured" in capsys.readouterr().out


def test_the_master_measures_a_round_itself_and_hands_in_what_is_left(ws, capsys):
    root = round0(ws)
    text = brief(ws, "testfix", master.UID)
    for words in ("You are in charge of the whole job", f"tak check run <n> --ws {root}",
                  f"tak check failing <n> --ws {root}", "The answers of the measure come from the old code",
                  f"tak verify master testfix --ws {root}", "status.md"):
        assert words in text, words
    assert "Cases a judge scores" not in text                    # the run has no case a judge scores
    d = scratch.start(ws, "testfix", master.UID)
    # it stops with the case still failing and says nothing of it: the report could not say why
    assert tak("verify", "master", "testfix", "--ws", root) == 1
    assert "[master.left]" in capsys.readouterr().out
    form(ws, "testfix", {"diff:c4": "the old program prints the message of its error table"})
    assert tak("verify", "master", "testfix", "--ws", root) == 0
    assert master.reasons(ws, "testfix", ["diff:c4"]) == {"diff:c4": "[old_code] the old program prints the message "
                                                                     "of its error table"}
    # it fixes the code and measures round 1 itself: nothing is left, and no file is asked for
    calc(ws, RIGHT)
    assert tak("check", "run", "1", "--ws", root) == 0
    assert rounds.numbers(ws) == [0, 1] and not rounds.items(ws, 1)
    assert not d.exists()                                        # the unit passed: its scratch folder went
    master.left_path(ws, "testfix").unlink()
    master.form_path(ws, "testfix").unlink()
    capsys.readouterr()
    assert tak("verify", "master", "testfix", "--ws", root) == 0
    assert json.loads(capsys.readouterr().out)["round"] == 1


def _verify(root, capsys) -> dict:
    capsys.readouterr()
    tak("verify", "master", "testfix", "--ws", root)
    return json.loads(capsys.readouterr().out)


def test_a_case_left_under_a_kind_that_is_the_masters_fails_its_check(ws, capsys):
    """The form says whose each cause is. A case under `code` or `measure`, and a case in no group, is the master's
    to make pass: its check fails and counts them. Under a kind that lets a case stay, the check passes. No reason
    is read: the same words pass under one kind and fail under another."""
    root = round0(ws)
    why = "the table of messages is not written yet"
    for kind in master.OWN:
        form(ws, "testfix", {"diff:c4": why}, kind)
        rc = _verify(root, capsys)
        assert not rc["ok"] and rc["own"] == 1 and rc["kinds"] == {kind: 1}, rc
        assert [c["check"] for c in rc["checks"]] == ["master.left_own"] and f"1 {kind}: diff:c4" in rc["errors"][0]
    for kind in ("platform", "old_code"):
        form(ws, "testfix", {"diff:c4": why}, kind)
        rc = _verify(root, capsys)
        assert rc["ok"] and rc["own"] == 0 and rc["kinds"] == {kind: 1}, rc
    form(ws, "testfix", {"diff:other": why}, "platform")            # the failing case is in no group
    rc = _verify(root, capsys)
    assert not rc["ok"] and rc["own"] == 1 and rc["kinds"] == {master.NO_GROUP: 1} and rc["explained"] == 0
    form(ws, "testfix", {"diff:*": why}, "platform")                # a pattern names it
    assert _verify(root, capsys)["ok"]
    assert master.reasons(ws, "testfix", ["diff:c4"]) == {"diff:c4": f"[platform] {why}"}


def test_outside_names_a_file_the_master_may_not_change(ws, capsys):
    """`outside` lets a case stay only when its file is one the master cannot write: a record of tak's, the old
    code. A file of the target, or a case of the measure, is its own, and the case is counted as its own."""
    root = round0(ws)
    write(ws, "calc/src/lib.rs", "// code\n")
    for file, ok in ((str(ws.tak / "rules" / "DELIVER.toml"), True), (str(ws.source / "anything.c"), True),
                     ("/etc/hosts", True), (str(ws.target / "calc/src/lib.rs"), False),
                     (str(ws.tak / "difftest" / "cases" / "c4.json"), False)):
        form(ws, "testfix", {"diff:c4": "the cause is there"}, "outside", file=file)
        rc = _verify(root, capsys)
        assert rc["ok"] is ok and rc["own"] == (0 if ok else 1), (file, rc)
    form(ws, "testfix", {"diff:c4": "the cause is there"}, "outside")              # no file named
    rc = _verify(root, capsys)
    assert not rc["ok"] and {c["check"] for c in rc["checks"]} == {"master.left_form", "master.left_own"}


def test_a_form_that_cannot_be_read_says_what_is_wrong(ws, capsys):
    root = round0(ws)
    d = scratch.start(ws, "testfix", master.UID)
    (d / master.FORM).write_text("one case is left, I ran out of ideas\n")
    rc = _verify(root, capsys)
    assert not rc["ok"] and "it is not JSON" in rc["errors"][0]
    (d / master.FORM).write_text(json.dumps({"groups": [{"kind": "later", "why": "x", "keys": ["diff:c4"]},
                                                        {"kind": "code", "why": "", "keys": ["diff:c4"]},
                                                        {"kind": "code", "why": "x", "keys": []}]}))
    rc = _verify(root, capsys)
    assert [c["check"] for c in rc["checks"]] == ["master.left_form"] * 3 + ["master.left_own"]
    assert "`kind` is one of code, measure, outside, platform, old_code, not 'later'" in rc["errors"][0]
    capsys.readouterr()
    assert tak("schema", "left") == 0 and '"groups"' in capsys.readouterr().out


def test_a_master_sent_again_reads_whether_the_code_builds(ws, capsys):
    """The agent sent after one whose session was cut is told where that one's notes are, and what a build of the
    code as it was left says: tak runs it first (`tak fix build`), nothing is judged by it."""
    root = round0(ws)
    assert "An agent worked on this before you" not in brief(ws, "testfix", master.UID)
    ws.bump_interrupt("testfix", master.UID)
    assert tak("fix", "build", "testfix", "--ws", root) == 0
    assert master.built(ws, "testfix") == {"tries": 1, "ok": True, "errors": []}
    text = brief(ws, "testfix", master.UID)
    assert "An agent worked on this before you" in text and "the build passes" in text and "status.md" in text
    write(ws, "calc/src/lib.rs", "COMPILE_ERROR\n")
    ws.bump_attempt("testfix", master.UID)
    assert tak("fix", "build", "testfix", "--ws", root) == 0          # a build that fails is the job's answer
    b = master.built(ws, "testfix")
    assert b["tries"] == 2 and not b["ok"] and b["log"]
    assert f"the build FAILS (`tak show {b['log']} --ws {root}` prints it)" in brief(ws, "testfix", master.UID)


# ---------------------------------------------------------------- the loop as `tak next` runs it
def master_action(ws):
    """`tak next` sends the master: one unit, a process of its own (a job of the process route, read here as the
    workflow it replaces)."""
    a = nxt(ws)
    assert a["action"] == "workflow" and a.get("swarm_job"), a
    (u,) = units_of(a)
    assert (u["id"], u["agent"], u["agent_type"], u["kind"]) == ("master", "master-fixer", "unit-master", "master")
    return a


def test_the_loop_is_round_0_then_one_master_and_ends_when_it_hands_in(ws, capsys):
    """The run's own route is the Workflow tool's; the master's dispatch is a job all the same. It fixes, measures
    round 1 itself and hands in: the loop is over, the history is the rounds it measured, and the run goes on."""
    root = loop(ws)
    a = nxt(ws)
    assert "check run 0" in a["cmd"] and run_job(a) == 0
    a = master_action(ws)
    rec = dispatch.load(ws, a["label"])
    assert rec["route"] == "process" and rec["phase"] == "testfix" and "1 cases fail in round 0" in a["why"]
    calc(ws, RIGHT)
    assert tak("check", "run", "1", "--ws", root) == 0
    assert tak("verify", "master", "testfix", "--ws", root) == 0
    hand_in(ws, a["label"], words={"master": {"summary": "the program printed a shorter message than the old one"}})
    nxt(ws)
    st = ws.state["testfix"]
    assert ws.state["phase"] == "materials" and st["round"] == 1 and st["closed"]
    assert [(h["round"], h["failures"], h["diff_matched"]) for h in st["history"]] == [(0, 1, 4), (1, 0, 5)]
    assert any("the fix loop ended at round 1: nothing fails" in n["msg"] for n in ws.state["notes"])
    assert not [x for x in trust.lines(ws) if x["phase"] == "testfix"]
    assert ws.attempts("testfix", "master") == 1
    text = "\n".join(master.section(ws, TESTFIX))
    assert "the program printed a shorter message than the old one" in text and "| difftest | 4 / 5 | 5 / 5 |" in text
    assert "Known failures" not in text


def test_nothing_fails_in_round_0_so_no_master_is_sent(ws):
    root = loop(ws)
    calc(ws, RIGHT)
    a = nxt(ws)
    assert "check run 0" in a["cmd"] and run_job(a) == 0
    nxt(ws)
    assert ws.state["phase"] == "materials" and not [r for r in dispatched.all_dispatches(ws) if r["phase"] == "testfix"]
    assert any("no agent was needed" in n["msg"] for n in ws.state["notes"]) and master.section(ws, TESTFIX) == []
    assert root


def test_failures_the_master_leaves_are_warned_and_on_left_decides(ws):
    """The master hands in with the case still failing, under a kind that lets it stay, and says why: a [warn], a
    line of the warnings book, the report's Known failures with its kind and reason. `testfix.on_left=stop` stops
    the run there; `deliver` goes on."""
    root = loop(ws)
    configure(ws, testfix={"on_left": "stop"})
    assert run_job(nxt(ws)) == 0
    a = master_action(ws)
    form(ws, "testfix", {"diff:c4": "the old message changes with the machine's language"})
    assert tak("verify", "master", "testfix", "--ws", root) == 0
    hand_in(ws, a["label"])
    a = nxt(ws)
    assert a["action"] == "stop" and "1 failures left in round 0" in a["why"] and "on_left=deliver" in a["fix"]
    kinds = {x["kind"] for x in trust.lines(ws) if x["phase"] == "testfix"}
    assert kinds == {"testfix.left_after_loop", "fix.not_measured_after"}      # it measured no round of its own
    assert nxt(ws)["action"] == "stop"                                             # asked again: the same, booked once
    assert len([n for n in ws.state["notes"] if n["msg"].startswith("the fix loop ended")]) == 1
    configure(ws, testfix={"on_left": "deliver"})
    nxt(ws)
    assert ws.state["phase"] == "materials"
    assert master.known(ws, TESTFIX) == [{"key": "diff:c4", "kind": "difftest", "why": "[old_code] the old message "
                                          "changes with the machine's language"}]
    text = "\n".join(master.section(ws, TESTFIX))
    assert "### Known failures" in text and "`diff:c4` (difftest): [old_code] the old message changes" in text


def test_a_master_cut_short_is_sent_again_after_a_build_and_out_of_tries_the_run_goes_on(ws):
    """A session that was cut is an interruption, one that came back with cases failing and no word of them is a
    try: both send the master again, after a build of the code as it was left. Out of sessions (config
    `fix_sessions`), the loop is over all the same: the code is taken as the last session left it, and the warnings
    book says so."""
    root = loop(ws, fix_sessions=2)
    assert run_job(nxt(ws)) == 0
    a = master_action(ws)
    hand_in(ws, a["label"], lost=["master"])              # its session ended with nothing handed in
    assert (ws.attempts("testfix", "master"), ws.interrupts("testfix", "master")) == (0, 1)
    a = nxt(ws)
    assert a["action"] == "job" and "fix build testfix" in a["cmd"] and run_job(a) == 0
    a = master_action(ws)
    assert "sent again: try 2" in a["why"] and "resume" not in units_of(a)[0]      # a cut session is not gone on with
    assert "An agent worked on this before you" in brief(ws, "testfix", master.UID)
    for k in (1, 2):                                        # it comes back, the case still fails, no form
        hand_in(ws, a["label"])
        a = nxt(ws)
        assert ws.attempts("testfix", "master") == k
        assert "[master.left]" in ws.receipt("testfix", "master")["errors"][0]
        if k == 1:
            assert "fix build testfix" in a["cmd"] and run_job(a) == 0
            a = master_action(ws)
    assert ws.state["phase"] == "materials", a              # out of sessions: the code is taken as it was left
    kinds = {x["kind"] for x in trust.lines(ws) if x["phase"] == "testfix"}
    assert {"fix.master_no_answer", "testfix.left_after_loop"} <= kinds
    assert root


def _back(ws, a, root, kind="code", fix=None, n=None):
    """The master of dispatch `a` comes back: its change, a round `n` of its own, every case still failing in a
    group of `kind`, its check (failing while a case of its own is left), its words."""
    if fix:
        fix()
    if n is not None:
        assert tak("check", "run", str(n), "--ws", root) == 0
    last = rounds.numbers(ws)[-1]
    form(ws, "testfix", {it["key"]: "not written yet" for it in rounds.items(ws, last)} or {"none": "x"}, kind)
    tak("verify", "master", "testfix", "--ws", root)
    hand_in(ws, a["label"])


def two_wrong(ws):
    """The loop with two cases failing on the target: `1/0` and `14/2`."""
    root = loop(ws)
    write(ws, "bin/tinycalc", "#!/bin/sh\ncase \"$1\" in *'/0'*) echo 'error: div by zero'; exit 1;; "
                              "*'14/2'*) echo 8; exit 0;; esac\necho 7\n")
    assert run_job(nxt(ws)) == 0
    assert len(rounds.items(ws, 0)) == 2
    return root


def half_right(ws):
    write(ws, "bin/tinycalc", "#!/bin/sh\ncase \"$1\" in *'/0'*) echo 'error: div by zero'; exit 1;; esac\necho 7\n")


def test_a_master_back_with_its_own_cases_left_is_sent_again_while_its_sessions_make_cases_pass(ws):
    """The master comes back and its form says the cases left are the code's: its check fails, and it is sent again,
    in the session it had (the unit names that session's log). The brief of the session sent says the job goes on
    and what the check said. A session that made no case pass ends the loop: the warnings book says the cases left
    are its own and why it was not sent again."""
    root = two_wrong(ws)
    configure(ws, fix_sessions=5)                                   # the stop here is the one of no progress
    a = master_action(ws)
    _back(ws, a, root, fix=lambda: half_right(ws), n=1)             # one of the two passes now
    rc = ws.receipt("testfix", "master")
    assert not rc["ok"] and rc["own"] == 1 and rc["failures"] == 1
    b = nxt(ws)
    assert "fix build testfix" in b["cmd"] and run_job(b) == 0
    b = master_action(ws)
    assert "sent again: try 2" in b["why"]
    (u,) = units_of(b)
    assert u["resume"].endswith(f"/{a['label']}/master.jsonl")     # the log of the session that came back
    text = brief(ws, "testfix", master.UID)
    assert "## The job goes on" in text and "are yours to make pass" in text
    assert "An agent worked on this before you" not in text and "status.md" in text
    assert [(x["tries"], x["failures"], x["back"]) for x in ws.state["testfix"]["sends"]] == [(0, 2, False), (1, 1, True)]
    _back(ws, b, root, n=2)                                         # nothing more passes in its second session
    nxt(ws)
    assert ws.state["phase"] == "materials" and ws.attempts("testfix", "master") == 2
    left = [x for x in trust.lines(ws) if x["kind"] == "fix.left_own"]
    assert len(left) == 1 and "left 1 cases it says are its own to fix (1 code)" in left[0]["errors"][0]
    assert "its last session made no case pass (1 failed when it began, 1 when it came back)" in left[0]["errors"][0]
    assert not [x for x in trust.lines(ws) if x["kind"] == "fix.master_no_answer"]
    assert "`diff:c4` (difftest): [code] not written yet" in "\n".join(master.section(ws, TESTFIX))


def test_a_master_that_makes_cases_pass_every_session_stops_at_fix_sessions(ws):
    root = two_wrong(ws)
    configure(ws, fix_sessions=2)
    a = master_action(ws)
    _back(ws, a, root, fix=lambda: half_right(ws), n=1)
    b = nxt(ws)
    assert run_job(b) == 0
    b = master_action(ws)
    _back(ws, b, root, kind="measure", n=2)
    ws.state["testfix"]["sends"][-1]["failures"] = 5                # as if this session too had made cases pass
    ws.save()
    nxt(ws)
    assert ws.state["phase"] == "materials"
    (left,) = [x for x in trust.lines(ws) if x["kind"] == "fix.left_own"]
    assert "it came back 2 times, all the sessions it has (config fix_sessions)" in left["errors"][0]


def test_a_master_whose_cases_left_may_stay_is_not_sent_again(ws):
    root = two_wrong(ws)
    a = master_action(ws)
    _back(ws, a, root, kind="platform")
    nxt(ws)
    assert ws.state["phase"] == "materials" and ws.attempts("testfix", "master") == 1
    assert not [x for x in trust.lines(ws) if x["kind"] in ("fix.left_own", "fix.master_no_answer")]
    assert root
