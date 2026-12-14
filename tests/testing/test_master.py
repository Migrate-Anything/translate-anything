"""The master of a fix loop (tak/phases/common/master.py): what it reads of a round, its brief, what it hands in."""

import json

from conftest import configure, hand_in
from helpers.fixloop import RIGHT, calc, loop
from helpers.flow import nxt, run_job, tak, units_of, write

from tak.driver import dispatch
from tak.phases import loops
from tak.phases.common import master
from tak.phases.measure.loops import TESTFIX
from tak.phases.table import brief
from tak.run import dispatched, scratch, trust
from tak.testing import rounds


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
    (d / master.LEFT).write_text("- `diff:c4`: the old program prints the message of its error table\n")
    assert tak("verify", "master", "testfix", "--ws", root) == 0
    assert master.reasons(ws, "testfix", ["diff:c4"]) == {"diff:c4": "the old program prints the message of its "
                                                                     "error table"}
    # it fixes the code and measures round 1 itself: nothing is left, and no file is asked for
    calc(ws, RIGHT)
    assert tak("check", "run", "1", "--ws", root) == 0
    assert rounds.numbers(ws) == [0, 1] and not rounds.items(ws, 1)
    assert not d.exists()                                        # the unit passed: its scratch folder went
    master.left_path(ws, "testfix").unlink()
    capsys.readouterr()
    assert tak("verify", "master", "testfix", "--ws", root) == 0
    assert json.loads(capsys.readouterr().out)["round"] == 1


def test_a_failing_case_with_no_line_of_its_own_is_advice(ws, capsys):
    root = round0(ws)
    d = scratch.start(ws, "testfix", master.UID)
    (d / master.LEFT).write_text("one case is left, I ran out of ideas\n")
    capsys.readouterr()
    assert tak("verify", "master", "testfix", "--ws", root) == 0
    rc = json.loads(capsys.readouterr().out)
    assert rc["ok"] and [x["check"] for x in rc["lint"]] == ["master.left_keys"] and rc["explained"] == 0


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
    """The master hands in with the case still failing and says why: a [warn], a line of the warnings book, the
    report's Known failures with its reason. `testfix.on_left=stop` stops the run there; `deliver` goes on."""
    root = loop(ws)
    configure(ws, testfix={"on_left": "stop"})
    assert run_job(nxt(ws)) == 0
    a = master_action(ws)
    d = scratch.start(ws, "testfix", master.UID)
    (d / master.LEFT).write_text("diff:c4 - the old message comes from a table this run did not translate\n")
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
    assert master.known(ws, TESTFIX) == [{"key": "diff:c4", "kind": "difftest", "why": "the old message comes from a table "
                                                                              "this run did not translate"}]
    text = "\n".join(master.section(ws, TESTFIX))
    assert "### Known failures" in text and "`diff:c4` (difftest): the old message comes from a table" in text


def test_a_master_cut_short_is_sent_again_after_a_build_and_out_of_tries_the_run_goes_on(ws):
    """A session that was cut is an interruption, one that came back with cases failing and no word of them is a
    try: both send the master again, after a build of the code as it was left. Out of tries, the loop is over all the
    same: the code is taken as the last session left it, and the warnings book says so."""
    root = loop(ws, max_attempts=2)
    assert run_job(nxt(ws)) == 0
    a = master_action(ws)
    hand_in(ws, a["label"], lost=["master"])              # its session ended with nothing handed in
    assert (ws.attempts("testfix", "master"), ws.interrupts("testfix", "master")) == (0, 1)
    a = nxt(ws)
    assert a["action"] == "job" and "fix build testfix" in a["cmd"] and run_job(a) == 0
    a = master_action(ws)
    assert "sent again: try 2" in a["why"]
    assert "An agent worked on this before you" in brief(ws, "testfix", master.UID)
    for k in (1, 2):                                        # it comes back, the case still fails, no left.md
        hand_in(ws, a["label"])
        a = nxt(ws)
        assert ws.attempts("testfix", "master") == k
        assert "[master.left]" in ws.receipt("testfix", "master")["errors"][0]
        if k == 1:
            assert "fix build testfix" in a["cmd"] and run_job(a) == 0
            a = master_action(ws)
    assert ws.state["phase"] == "materials", a              # out of tries: the code is taken as it was left
    kinds = {x["kind"] for x in trust.lines(ws) if x["phase"] == "testfix"}
    assert {"fix.master_no_answer", "testfix.left_after_loop"} <= kinds
    assert root


def test_the_code_reviews_findings_are_a_section_of_the_test_loops_brief(ws, monkeypatch):
    """What the code reviewer found after implement goes to the test loop's master: each finding with its unit,
    verdict, target and reason, the case it became when it named an input, and the ask for a line of left.md. Not with
    the review off, and not in the loops after a module's own test loop."""
    import tak.run.config as mcfg
    from tak.phases.common.brief_master import _review_notes
    from tak.testing.target import review
    monkeypatch.setitem(mcfg.DEFAULT_CONFIG["review"], "on", True)
    from tak.core.util import read_json, write_json
    round0(ws)
    assert "What a code reviewer found" not in brief(ws, "testfix", master.UID)          # nothing found
    g = next((ws.source_docs / "temp" / "dependency_graphs").glob("*.json"))             # CodeWiki's kinds
    write_json(g, {c: {**v, "component_type": "function"} for c, v in read_json(g).items()})
    b = next(b for b in review.batches(ws) if b["unit"] == "Evaluator")
    fn = b["functions"][0]
    found = {"function": fn, "verdict": "hollow", "target": "calc/src/eval.rs::eval_node", "reason": "returns 0"}
    ws.write_receipt("review", b["id"], True, {"checked_with": "x", "counts": {"hollow": 1}, "findings": [found]})
    text = brief(ws, "testfix", master.UID)
    assert "## What a code reviewer found" in text and "before the measure was run" in text
    assert f"- `{fn}` (unit `Evaluator`, hollow, target `calc/src/eval.rs::eval_node`): returns 0\n" in text
    assert str(master.scratch_file(ws, "testfix", master.LEFT)) in text.split("What a code reviewer found")[1]
    ws.write_receipt("review", b["id"], True, {"checked_with": "x", "counts": {"hollow": 1},
                                               "findings": [{**found, "input": "1/0"}]})
    assert "Its case: `acc.review.Evaluator`." in brief(ws, "testfix", master.UID)
    assert _review_notes(ws, loops.loop("wirefix")) == "" and _review_notes(ws, loops.loop("intfix")) == ""
    # many findings, long reasons: the section stays small (the rest is in .tak/review/)
    from tak.phases.common.brief_master import REASON_MAX, REVIEW_MAX
    many = [{**found, "function": f"src/eval.c::f{i}", "reason": "x" * 2000} for i in range(REVIEW_MAX + 7)]
    ws.write_receipt("review", b["id"], True, {"checked_with": "x", "counts": {"hollow": len(many)}, "findings": many})
    part = _review_notes(ws, loops.loop("testfix"))
    assert part.count("\n- `src/eval.c::f") == REVIEW_MAX and "- ... 7 more in" in part
    assert len(part) < REVIEW_MAX * (REASON_MAX + 120) + 1500
    monkeypatch.setitem(mcfg.DEFAULT_CONFIG["review"], "on", False)
    assert "What a code reviewer found" not in brief(ws, "testfix", master.UID)
