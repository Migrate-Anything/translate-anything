"""tak/run/trust.py: a unit out of tries is settled by the reader of the next step, not
stopped; every case is one line of .tak/warnings.jsonl, and REPORT.md opens with them."""
from __future__ import annotations

import ast
import json
import re

from conftest import ROOT

from tak.cli.report import reportmd
from tak.core.util import TakError
from tak.run import trust


def _out_of_tries(ws, phase="plan", uid="Lexer", errors=("Lexer: [stub] still has todo!(",)):
    ws.write_receipt(phase, uid, False, {"errors": list(errors)})
    for _ in range(ws.config["max_attempts"]):
        ws.bump_attempt(phase, uid)
    assert ws.is_failed(phase, uid) and ws.receipt_state(phase, uid) == "failed"


def _bad():
    raise TakError("cannot read it")


def test_an_answer_the_reader_reads_is_taken(ws):
    _out_of_tries(ws)
    assert trust.settle(ws, "plan", "Lexer", lambda: None, next="taken as it is") == "accepted"
    rc = ws.receipt("plan", "Lexer")
    assert rc["ok"] and rc["state"] == "warned" and rc["settled"]["how"] == "accepted" and rc["settled"]["tries"] == ws.config["max_attempts"]
    assert rc["errors"] == ["Lexer: [stub] still has todo!("]          # what the check still says, kept
    assert ws.is_done("plan", "Lexer") and not ws.is_failed("plan", "Lexer")
    [line] = trust.lines(ws)
    assert (line["phase"], line["unit"], line["action"], line["next"]) == ("plan", "Lexer", "accepted", "taken as it is")
    assert any(n["level"] == "warn" and "Lexer" in n["msg"] for n in ws.state["notes"])


def test_an_unreadable_answer_takes_the_draft_or_drops_the_unit(ws):
    _out_of_tries(ws, uid="a")
    put = []
    assert trust.settle(ws, "plan", "a", _bad, draft=lambda: put.append(1)) == "draft"
    assert put == [1] and ws.receipt_state("plan", "a") == "warned" and ws.receipt("plan", "a")["settled"]["how"] == "draft"
    _out_of_tries(ws, uid="b")
    assert trust.settle(ws, "plan", "b", _bad, dropped="no unit translates its files") is None
    rc = ws.receipt("plan", "b")
    assert not rc["ok"] and rc["state"] == "unreadable" and "cannot read it" in rc["settled"]["why"]
    assert ws.is_failed("plan", "b")
    by = {x["unit"]: x for x in trust.lines(ws)}
    assert by["a"]["action"] == "draft" and by["b"]["action"] == "dropped"
    assert by["b"]["next"] == "no unit translates its files" and "cannot read it" in by["b"]["errors"][0]
    assert trust.counts(ws) == {"draft": 1, "dropped": 1}
    assert any(n["msg"].startswith("plan b: dropped (its answer could not be read) (") for n in ws.state["notes"])


def test_a_unit_dropped_with_a_failing_check_is_not_called_unreadable(ws):
    """A delivery whose check failed three times was noted "dropped (its answer could not be read)": the answer was
    handed in and read each time. A unit no reader comes after (the delivery, a review) is dropped by `record`, and
    its note gives that reason; REPORT's count line, over both kinds of dropped, names neither."""
    trust.record(ws, "deliver", "deliver", ["[deliver.kept] LICENSE: the contract keeps it, but it is gone"],
                 next="the target stays in the target folder", action="dropped", kind="deliver.dropped")
    (note,) = [n["msg"] for n in ws.state["notes"] if n["level"] == "warn"]
    assert note == ("deliver deliver: dropped (no answer of its tries passed its check) ([deliver.kept] LICENSE: the "
                    "contract keeps it, but it is gone); the target stays in the target folder")
    (line,) = trust.lines(ws)
    assert (line["action"], line["kind"]) == ("dropped", "deliver.dropped")        # counted as before
    text = "\n".join(reportmd.trust_section(ws))
    assert "1 warning: 1 dropped (their answer was not used)" in text and "could not be read" not in text


def test_a_draft_that_fails_too_drops_the_unit(ws):
    _out_of_tries(ws)
    assert trust.settle(ws, "plan", "Lexer", _bad, draft=_bad) is None
    assert "the draft too" in ws.receipt("plan", "Lexer")["settled"]["why"]


def test_settling_again_gives_the_same_answer_and_no_new_line(ws):
    _out_of_tries(ws)
    for _ in range(3):
        assert trust.settle(ws, "plan", "Lexer", lambda: None) == "accepted"
    assert len(trust.path(ws).read_text().splitlines()) == 1
    # a check run again by hand (`tak verify`) fails the receipt again: the next settle takes it again, one line
    ws.write_receipt("plan", "Lexer", False, {"errors": ["Lexer: [stub] still has todo!("]})
    assert trust.settle(ws, "plan", "Lexer", lambda: None) == "accepted"
    assert len(trust.path(ws).read_text().splitlines()) == 1
    # a dropped unit is not read again (a person who fixes it runs its check, which writes a new receipt)
    _out_of_tries(ws, uid="b")
    assert trust.settle(ws, "plan", "b", _bad) is None
    assert trust.settle(ws, "plan", "b", lambda: None) is None


def test_record_and_the_last_word_of_a_unit(ws):
    trust.record(ws, "tests", "gate", "3 tests do not build", next="the rounds run without them", not_run=True,
                 kind="tests.gate_fails")
    trust.record(ws, "tests", "gate", ["1 test does not build"], next="the rounds run without them", not_run=True,
                 kind="tests.gate_fails")
    [line] = trust.lines(ws)                       # the newest word of (module, phase, unit)
    assert line["errors"] == ["1 test does not build"] and line["not_run"] and line["action"] == "gone_on"
    assert len(trust.path(ws).read_text().splitlines()) == 2


def test_a_line_taken_back_stays_in_the_file_and_leaves_the_ledger(ws):
    """A warning that a later measure showed to hold no more (the failures a fix loop left all pass in the
    delivered repo's own check) is taken back: the file keeps the warning and why it was taken back, the ledger and
    the report show neither, and a new warning of the same unit is a line again."""
    from tak.core.util import read_jsonl
    assert not trust.withdraw(ws, "testfix", "final", "nothing to take back")           # no such line
    assert not trust.path(ws).exists()
    trust.record(ws, "testfix", "final", ["3 failures left in round 2"], kind="testfix.left_after_loop")
    trust.record(ws, "review", "x", ["a review that failed"], kind="review.dropped")
    assert trust.withdraw(ws, "testfix", "final", "the 3 failures pass in the delivered repo's own check")
    assert [(x["phase"], x["unit"]) for x in trust.lines(ws)] == [("review", "x")] and trust.counts(ws) == {"gone_on": 1}
    raw = [x for x in read_jsonl(trust.path(ws)) if x["phase"] == "testfix"]
    assert [x["action"] for x in raw] == ["gone_on", "cleared"]
    assert raw[1]["errors"] == ["the 3 failures pass in the delivered repo's own check"]
    note = ws.state["notes"][-1]
    assert note["level"] != "warn" and note["msg"] == ("testfix final: warning taken back (the 3 failures pass in "
                                                       "the delivered repo's own check)")
    assert "testfix" not in "\n".join(reportmd.trust_section(ws)).split("| phase | unit |")[1]
    assert not trust.withdraw(ws, "testfix", "final", "again")                          # taken back once
    trust.record(ws, "testfix", "final", ["1 failures left in round 3"], kind="testfix.left_after_loop")
    assert [x["errors"] for x in trust.lines(ws) if x["phase"] == "testfix"] == [["1 failures left in round 3"]]


def test_receipt_state_of_old_and_hand_written_receipts(ws):
    p = ws.receipt_path("plan", "x")
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"ok": True}))                     # a receipt of an older tak: no state
    assert ws.receipt_state("plan", "x") == "ok"
    p.write_text(json.dumps({"ok": False, "state": "warned"}))  # ok rewritten by hand: ok decides
    assert ws.receipt_state("plan", "x") == "failed"
    assert ws.receipt_state("plan", "none") is None


def test_report_section(ws):
    assert reportmd.trust_section(ws)[:3] == ["## How far to trust this delivery", "",
                                     "No warnings: every unit's answer passed its checks, and every measure ran."]
    err = "t.a: [tests.map_extra] target test `x` translates no source case"
    _out_of_tries(ws, "tests", "t.a", errors=[err])
    ws.write_receipt("tests", "t.a", False, {"errors": [err], "checks": [{"check": "tests.map_extra", "case": "x"}]})
    trust.settle(ws, "tests", "t.a", lambda: None, next="its translated files are kept as they are")
    trust.record(ws, "tests", "gate", ["the translated tests do not build"], not_run=True, kind="tests.gate_fails")
    text = "\n".join(reportmd.trust_section(ws))
    assert "2 warnings: 1 taken with its check still failing, 1 gone on with" in text
    assert "may be made up" in text and "`t.a`" in text           # a target test the source does not have
    assert "did not build or run" in text and "`gate`" in text
    assert "| `tests.map_extra` | 1 |" in text


def test_every_warning_has_a_kind(ws):
    """every trust.record names the kind of thing it writes, a name written in the code (the same in
    every repo and run), so REPORT counts warnings by it and never puts them in one `(no named check)` group."""
    bad = []
    for p in sorted((ROOT / "tak").rglob("*.py")):
        for n in ast.walk(ast.parse(p.read_text())):
            if not (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "record"
                    and isinstance(n.func.value, ast.Name) and n.func.value.id == "trust"):
                continue
            k = next((x.value for x in n.keywords if x.arg == "kind"), None)
            names = ([k.body, k.orelse] if isinstance(k, ast.IfExp) else [k])
            if not all(isinstance(v, ast.Constant) and re.fullmatch(r"[a-z]+\.[a-z_]+", str(v.value))
                       for v in names):
                bad.append(f"{p.relative_to(ROOT)}:{n.lineno}")
    assert not bad, bad
    trust.record(ws, "testfix", "round_3", ["no reader"], not_run=True, kind="testfix.round_not_read")
    _out_of_tries(ws, "analyze", "analyze", errors=["the analysis keeps a suite it cannot run"])
    trust.settle(ws, "analyze", "analyze", lambda: None)
    text = "\n".join(reportmd.trust_section(ws))
    assert "(no named check)" not in text
    assert "| `testfix.round_not_read` | 1 |" in text and "| `analyze.accepted` | 1 |" in text


def _hist(ws, last=2):
    rounds = [{"round": 0, "tests_total": 208, "tests_passed": 208, "pass_rate": 1.0, "diff_total": 68,
               "diff_matched": 59, "failures": 13},
              {"round": 1, "tests_total": 0, "tests_passed": 0, "pass_rate": 0.0, "diff_total": 0,
               "diff_matched": 0, "failures": 2, "blind": True, "builds_failed": ["tests:build", "diff:build"]},
              {"round": 2, "tests_total": 0, "tests_passed": 0, "pass_rate": 0.0, "diff_total": 68,
               "diff_matched": 67, "failures": 2, "blind": True, "builds_failed": ["tests:build"]}]
    ws.state["testfix"] = {"round": last, "history": rounds[:last + 1]}
    ws.state["phase"] = "report"
    ws.save()


def test_the_measures_speak_of_the_delivered_round(ws):
    """The delivered code is the code of the last round the fix loop's agent measured: no earlier round is put back
    (the agent decides when it is done), so the measures said are that round's."""
    from tak.testing import rounds
    assert rounds.delivered(ws) is None
    _hist(ws, last=0)
    assert rounds.delivered(ws) == 0 and rounds.delivered(ws.state) == 0
    m = reportmd._measures(ws)
    assert m[0].startswith("- Delivered code (test round 0, the last one the fix loop's agent measured): translated "
                           "tests 208/208 pass; difftest 59/68")
    _hist(ws)
    assert rounds.delivered(ws) == 2
    m = reportmd._measures(ws)
    assert m[0].startswith("- Delivered code (test round 2, the last one the fix loop's agent measured): translated "
                           "tests did not build")
    assert len(m) == 1


def test_a_round_with_no_translated_test_says_so_not_0_percent(ws):
    """Report why no translated tests ran; retain share-based reporting for legacy rounds without counts."""
    why = "no translated tests: the source has no test to translate (analysis) and no test file is registered"
    ws.state["testfix"] = {"round": 0, "history": [
        {"round": 0, "tests_total": 0, "tests_passed": 0, "pass_rate": 0.0, "tests_none": why, "diff_total": 65,
         "diff_matched": 64, "kept_total": 17, "kept_passed": 17, "failures": 1}]}
    m = reportmd._measures(ws)
    assert m[0].startswith("- Delivered code (test round 0, the last one the fix loop's agent measured): no "
                           "translated tests (the source has no test to translate (analysis) and no test file is "
                           "registered); difftest 64/65"), m
    assert "0% pass" not in m[0] and "kept suites 17/17" in m[0]
    assert reportmd._round_parts({"round": 0, "pass_rate": 0.5})[0] == "translated tests 50% pass"
