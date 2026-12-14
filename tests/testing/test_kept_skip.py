"""Kept suites: a line that looks like a skipped test, printed by many cases that passed on the source, is asked
about (tak/testing/keptskip.py `skip_problems`): the agent adds a `skipped` regex or answers `not_a_skip`."""

from conftest import configure
from helpers.flow import tak
from helpers.kept import SUITE, config, write_config
from testing.test_kept_answers import to_baseline

from tak.core.util import read_json
from tak.source.analyze import keptbook
from tak.testing import keptskip


def skipping(n, word="SKIP"):
    return [{"id": f"t{i}", "cmd": f"echo '{word} tests/t{i}.phpt reason: no ext {i}'; exit 0", "check": "exit",
             "files": ["tests/test_eval.c"]} for i in range(n)]


def test_form_is_the_same_for_every_case():
    a = keptskip.skip_form("t1", "SKIP tests/t1.phpt reason: no ext 12")
    assert a == keptskip.skip_form("t2", "SKIP tests/t2.phpt reason: no ext 7") == "SKIP P reason: no ext N"


def test_many_cases_printing_a_skip_line_are_asked_about(ws):
    root = str(ws.root)
    to_baseline(ws, config(skipping(keptskip.SKIP_CASES)))
    assert tak("kept", "baseline", "tests", "--ws", root) == 0      # a guess of the skip word: advice (lint)
    rc = ws.receipt("tests", "kept.tests.baseline")
    [x] = rc["lint"]
    assert (x["check"], x["case"]) == ("kept.skip", "tests")
    assert "`SKIP P reason: no ext N` (5 cases" in x["text"] and "not_a_skip" in x["text"]
    # an answer that cites nothing real is sent back
    cfg = config(skipping(keptskip.SKIP_CASES))
    cfg["not_a_skip"] = [{"line": "SKIP P reason: no ext N", "evidence": ["nowhere.c:1"], "why": "the word is part of the test name here"}]
    write_config(ws, cfg)
    assert tak("kept", "baseline", "tests", "--ws", root) == 1
    assert "[kept.not_a_skip]" in ws.receipt("tests", "kept.tests.baseline")["errors"][0]
    assert "nowhere.c:1" in ws.receipt("tests", "kept.tests.baseline")["errors"][0]
    # a real citation answers it
    cfg["not_a_skip"][0]["evidence"] = ["src/main.c:1"]
    write_config(ws, cfg)
    assert tak("kept", "baseline", "tests", "--ws", root) == 0
    assert "lint" not in ws.receipt("tests", "kept.tests.baseline")


def test_a_skipped_regex_takes_the_question_away(ws):
    """The regex matches the cases, so they are no passes: the question is gone, the cases are unsettled instead."""
    root = str(ws.root)
    cfg = config(skipping(keptskip.SKIP_CASES))
    to_baseline(ws, cfg)
    cfg["skipped"] = "^SKIP "
    write_config(ws, cfg)
    assert tak("kept", "baseline", "tests", "--ws", root) == 1
    rc = ws.receipt("tests", "kept.tests.baseline")
    assert {"check": "kept.skip", "case": "tests"} not in rc["checks"]
    assert {"check": "kept.unanswered", "case": "tests"} in rc["checks"]


def test_a_few_cases_or_no_skip_word_ask_nothing(ws):
    root = str(ws.root)
    to_baseline(ws, config(skipping(keptskip.SKIP_CASES - 1)))
    assert tak("kept", "baseline", "tests", "--ws", root) == 0
    to_baseline_ok = read_json(keptbook.baseline_path(ws, SUITE))
    assert len(to_baseline_ok["cases"]) == 9 + keptskip.SKIP_CASES - 1


def test_with_hints_off_no_skip_word_asks_anything(ws):
    """the skip words are a hint; with hints off tak asks nothing (the builder's own
    `"skipped"` regex is what decides)."""
    root = str(ws.root)
    configure(ws, hints="off")
    to_baseline(ws, config(skipping(keptskip.SKIP_CASES)))
    assert keptskip.skip_regex(ws) is None
    assert tak("kept", "baseline", "tests", "--ws", root) == 0
    assert "lint" not in ws.receipt("tests", "kept.tests.baseline")
