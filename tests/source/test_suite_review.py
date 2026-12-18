"""a kept suite (the old repo's tests run as they are on the new code) is the strongest measure
of a run, in every pair of languages. The analyst may lower a suite (`translate`, `drop`) for a wrong reason ("the
target has no C ABI"): a test-judge reads each lowered suite once a run; the ones it says a layer can carry go back
to the analyst once, who has the last word; a suite still lowered against its word is a named warning, and REPORT
lists every suite not kept. The target's rules on clean code are no reason not to keep one (every brief says so)."""

import json

import pytest
from conftest import configure, hand_in
from helpers.analyze import ROLES, SUITES, answer, fresh, nxt, units_of

from tak.cli import main
from tak.cli.report import reportmd
from tak.core.util import write_json
from tak.phases.common.briefing import layer_rule
from tak.phases.table import brief
from tak.run import trust
from tak.source import analyze
from tak.source.analyze import suitereview

LOWERED = {"suites": [{**SUITES["suites"][0], "reason": "the target has no C ABI, so the tests are translated"}]}
KEPT = {"suites": [{**SUITES["suites"][0], "strategy": "keep", "runner": ["cc"],
                    "reason": "the tests call the parser through its header"}]}


@pytest.fixture
def aws(ws):
    return fresh(ws)


def _analysed(aws, suites=LOWERED):
    main(["analyze", "facts", "--ws", str(aws.root)])
    a = nxt(aws, place=False)
    assert [u["id"] for u in units_of(a)] == ["analyze"]
    assert answer(aws, ROLES, suites) == 0
    hand_in(aws, a["label"])
    return nxt(aws, place=False)


def _judge(aws, a, verdict, **extra):
    write_json(suitereview.answer_path(aws), {"suites": [
        {"path": "tests/", "verdict": verdict, "reason": "it calls eval through eval.h", **extra}]})
    rc = main(["verify", "analyze", suitereview.UID, "--ws", str(aws.root)])
    hand_in(aws, a["label"])
    return rc


def _warnings(aws):
    return [x for x in trust.lines(aws) if x.get("kind") == "analyze.suite_not_kept"]


def test_a_lowered_suite_the_judge_says_can_be_kept_goes_back_to_the_analyst_once(aws):
    a = _analysed(aws)
    assert [(u["id"], u["agent"]) for u in units_of(a)] == [(suitereview.UID, "test-judge")]
    b = brief(aws, "analyze", suitereview.UID)
    assert "`tests/`" in b and "the target has no C ABI" in b and "is never a reason" in b
    assert "replaced by a test double" in b and "some such tests in a suite that mostly calls" in b
    assert _judge(aws, a, "keepable", interface="the functions of eval.h") == 0
    a = nxt(aws, place=False)
    assert [u["id"] for u in units_of(a)] == ["analyze"]                  # opened again
    b = brief(aws, "analyze", "analyze")
    assert "## What the suite reviewer says" in b and "the functions of eval.h" in b
    assert answer(aws, ROLES, KEPT) == 0                                   # the analyst agrees: kept
    hand_in(aws, a["label"])
    a = nxt(aws, place=False)
    assert a["action"] == "review"                                         # no second review, no warning
    assert not _warnings(aws) and not suitereview.report_lines(aws)


def test_a_suite_the_analyst_keeps_lowered_against_the_judge_is_a_named_warning_and_in_the_report(aws):
    a = _analysed(aws)
    _judge(aws, a, "keepable", interface="the functions of eval.h")
    a = nxt(aws, place=False)
    assert answer(aws, ROLES, LOWERED) == 0                                # the analyst has the last word
    hand_in(aws, a["label"])
    assert nxt(aws, place=False)["action"] == "review"
    (w,) = _warnings(aws)
    assert "`tests/`" in w["errors"][0]
    nxt(aws, place=False)
    assert len(_warnings(aws)) == 1                                        # once
    sec = "\n".join(reportmd.trust_section(aws))
    assert "Test suites of the old repo not run as they are" in sec and "the functions of eval.h" in sec


def test_a_judge_that_agrees_sends_nothing_back(aws):
    a = _analysed(aws)
    assert _judge(aws, a, "agree") == 0
    assert nxt(aws, place=False)["action"] == "review"
    assert not _warnings(aws)
    (line,) = suitereview.report_lines(aws)
    assert "`tests/`" in line and "translate" in line and "agreed" in line


def test_a_keepable_verdict_names_the_interface_and_every_suite_has_one(aws):
    a = _analysed(aws)
    assert _judge(aws, a, "keepable") == 1
    errs = " ".join(aws.receipt("analyze", suitereview.UID)["errors"])
    assert "[analyze.suite_review_shape]" in errs and "interface" in errs
    write_json(suitereview.answer_path(aws), {"suites": []})
    assert main(["verify", "analyze", suitereview.UID, "--ws", str(aws.root)]) == 1
    assert "missing" in " ".join(aws.receipt("analyze", suitereview.UID)["errors"])


def test_a_review_answer_that_is_not_there_is_asked_for_by_its_shape(aws):
    """The judge ended without its answer file: the check's error is the shape of the file, not "missing file"."""
    a = _analysed(aws)
    assert [u["id"] for u in units_of(a)] == [suitereview.UID]
    assert main(["verify", "analyze", suitereview.UID, "--ws", str(aws.root)]) == 1
    errs = aws.receipt("analyze", suitereview.UID)["errors"]
    assert len(errs) == 1 and f'{suitereview.answer_path(aws)} needs {{"suites": [' in errs[0]


def test_a_review_answer_cut_short_is_a_shape_error_of_the_review_and_stops_no_reader(aws):
    """The four readers of the answer take a TakError as "this round's answer cannot be read"; the reader's own error
    for a file cut short was none, so the check, the step that sends the review and the report all raised on it."""
    _analysed(aws)
    p = suitereview.answer_path(aws)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("{cut")
    [err] = suitereview.problems(aws)
    assert err.startswith(f"[analyze.suite_review_shape] {p} is not JSON: ")
    rc = suitereview.verify(aws)
    assert not rc["ok"] and rc["errors"] == [err]


def test_no_review_when_every_suite_is_kept(aws):
    a = _analysed(aws, KEPT)
    assert a["action"] == "review"
    assert analyze.base.state(aws)[suitereview.KEY] == {"paths": []}


@pytest.mark.parametrize("hints", ["on", "off"])
def test_a_kept_suite_passes_at_once_and_every_brief_leaves_room_for_the_layer(aws, hints):
    """18a: no check of the analysis asks whether a card serves the target; the cards are a hint (on only). 18c: the
    room for the boundary layer is the kit's word, in every brief, hints on or off."""
    configure(aws, hints=hints)
    main(["analyze", "facts", "--ws", str(aws.root)])
    assert answer(aws, ROLES, KEPT) == 0
    assert aws.receipt("analyze", "analyze")["ok"]
    b = brief(aws, "analyze", "analyze")
    assert layer_rule(aws).strip() in b and analyze.base.KEEP_PRINCIPLE in b
    # Tests of private state do not alone justify translating an otherwise keepable suite.
    assert "even when some of its tests read private state" in analyze.base.KEEP_PRINCIPLE
    assert "a compiled test project), the suite's target build leaves those files out" in analyze.base.KEEP_PRINCIPLE
    # Public class types and stubs are part of the suite's interface.
    assert "replaces one of their methods with a test double" in analyze.base.KEEP_PRINCIPLE
    hint = aws.tak / "hints" / "analyze" / "analyze.json"
    got = json.loads(hint.read_text()) if hint.exists() else {}
    assert ("analyze.boundary_cards" in json.dumps(got)) == (hints == "on")


def test_a_suite_lowered_after_the_first_answer_is_read_in_a_round_of_its_own(aws):
    """Review a suite newly downgraded after analysis reopens, even if it was initially kept."""
    a = _analysed(aws, KEPT)
    assert a["action"] == "review" and suitereview.record(aws) == {"paths": []}
    st = analyze.base.state(aws)
    st.update({"approved": False})                     # opened again (here by hand, as reopen_analysis does)
    aws.save()
    assert answer(aws, ROLES, LOWERED) == 0            # the analyst lowers the suite this time
    a = nxt(aws, place=False)
    assert [(u["id"], u["agent"]) for u in units_of(a)] == [(suitereview.UID, "test-judge")]
    assert suitereview.to_review(aws) == ["tests/"] and suitereview.shown_key(aws) == "suite_review.2"
    assert "`tests/`" in brief(aws, "analyze", suitereview.UID)
    assert _judge(aws, a, "keepable", interface="the functions of eval.h") == 0
    a = nxt(aws, place=False)
    assert [u["id"] for u in units_of(a)] == ["analyze"]                  # this round's verdict goes back, once
    assert "the functions of eval.h" in brief(aws, "analyze", "analyze")
    assert answer(aws, ROLES, LOWERED) == 0
    hand_in(aws, a["label"])
    assert nxt(aws, place=False)["action"] == "review"
    (w,) = _warnings(aws)
    assert "`tests/`" in w["errors"][0]
    assert "No reviewer read it" not in "\n".join(suitereview.report_lines(aws))


def test_a_later_round_reads_only_the_new_suites_and_keeps_the_earlier_verdicts(aws):
    a = _analysed(aws)
    assert _judge(aws, a, "agree") == 0
    two = {"suites": [*LOWERED["suites"], {**LOWERED["suites"][0], "path": "bench/", "strategy": "drop"}]}
    write_json(analyze.base.tests_path(aws), two)
    assert suitereview.start(aws) == ["bench/"]
    assert not aws.receipt("analyze", suitereview.UID) and aws.attempts("analyze", suitereview.UID) == 0
    assert not suitereview.answer_path(aws).exists()
    write_json(suitereview.answer_path(aws), {"suites": [{"path": "bench/", "verdict": "agree", "reason": "timing"}]})
    assert main(["verify", "analyze", suitereview.UID, "--ws", str(aws.root)]) == 0
    assert set(suitereview.read(aws)) == {"tests/", "bench/"}
    assert suitereview.start(aws) == ["bench/"]                            # nothing new: the same round
    assert all("agreed" in x for x in suitereview.report_lines(aws))
