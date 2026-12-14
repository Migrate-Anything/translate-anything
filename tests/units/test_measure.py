"""The master of the measure (tak/phases/measure/measure.py): the parts of a run's measure, its brief for the two sends, what
it hands in."""

import json

from conftest import configure
from helpers.fixloop import loop
from helpers.flow import tak, verify_harness

from tak.core.util import write_json
from tak.phases import table
from tak.phases.common import master
from tak.phases.measure import measure
from tak.phases.table import brief
from tak.run import scratch
from tak.testing import acceptance

E, L = measure.EARLY, measure.LATE


def at_tests(ws, **config):
    """A run whose new code is written: a difftest harness of 5 cases on disk, not checked yet, and one source test
    file to translate (helpers/fixloop.py `loop`), the state at the tests phase."""
    root = loop(ws, **config)
    ws.set_phase("tests")
    from tak.phases.measure import step_measure
    assert step_measure._inventory(ws) is None       # the phase's first step: tak writes the list of the tests to translate
    return root


def keys(ws, phase):
    return [p.key for p in measure.parts(ws, phase)]


def test_the_early_send_has_the_parts_the_old_code_gives_and_the_late_one_all(ws):
    at_tests(ws)
    assert keys(ws, E) == ["difftest.source"] and all(p.old for p in measure.parts(ws, E))
    late = measure.parts(ws, L)
    assert [p.key for p in late] == ["difftest.source", "difftest.harness", "t.tests_test_eval.c", "gate"]
    assert [p.old for p in late] == [True, False, False, False] and not any(p.done for p in late)
    gate = late[-1]
    assert not gate.page and gate.check == "verify tests gate"
    assert verify_harness(ws)["ok"]                       # the harness's own check ran: both sides are in place
    assert [p.key for p in measure.todo(ws, L)] == ["t.tests_test_eval.c", "gate"] and measure.todo(ws, E) == []


def test_the_acceptance_parts_follow_the_features_the_master_wrote(ws):
    at_tests(ws, acceptance={"kind": "app"})
    assert keys(ws, E) == ["difftest.source", "acc.features"]             # no group has a name yet
    write_json(acceptance.base.features_path(ws), {"kind": "app", "features": [
        {"id": "sum", "group": "math"}, {"id": "div", "group": "math"}, {"id": "usage", "group": "help"}]})
    ws.write_receipt("tests", "acc.features", True, {})
    assert keys(ws, E) == ["difftest.source", "acc.features", "acc.math", "acc.help", measure.RECORD]
    rec = measure.parts(ws, E)[-1]
    assert not rec.done and not rec.page and rec.check == "acceptance record"     # no case, so nothing recorded
    configure(ws, acceptance={"kind": "off"})
    assert keys(ws, E) == ["difftest.source"]


def test_what_the_master_hands_in_is_read_from_its_own_folder(ws, capsys):
    root = at_tests(ws)
    for ph in (measure.EARLY, measure.LATE):
        assert table.check_of(ph, measure.UID).check.verb == "master"
    d = scratch.start(ws, L, measure.UID)
    # parts are not in place and it says nothing of them: the next step could not tell why
    assert tak("verify", "master", L, "--ws", root) == 1
    out = capsys.readouterr().out
    assert "[measure.left]" in out and str(d / measure.LEFT) in out and "difftest.harness" in out
    # a file in the other send's folder is not this send's (a late master can write it there)
    other = scratch.start(ws, E, measure.UID)
    (other / measure.LEFT).write_text("- `difftest.harness`: not mine\n")
    assert tak("verify", "master", L, "--ws", root) == 1
    capsys.readouterr()
    (d / measure.LEFT).write_text("- `difftest.harness`: the new program has no entry to drive\n"
                                  "- gate: the test file needs `Parser::peek`, which the code lacks\n")
    assert tak("verify", "master", L, "--ws", root) == 0
    r = json.loads(capsys.readouterr().out)
    assert r["left"] == ["difftest.source", "difftest.harness", "t.tests_test_eval.c", "gate"] and r["explained"] == 2
    assert "measure.left_keys" in json.dumps(r)                        # two parts have no line: advice, not a failure
    assert measure.left_path(ws, L).read_text().startswith("- `difftest.harness`")
    assert measure.reasons(ws, L, ["gate"]) == {"gate": "the test file needs `Parser::peek`, which the code lacks"}
    # the early send asks for less: only the part the old code gives; its notes are kept for the late one
    (other / measure.STATUS).write_text("the source side: two programs, cases written, not checked\n")
    assert tak("verify", "master", E, "--ws", root) == 0
    assert json.loads(capsys.readouterr().out)["left"] == ["difftest.source"]
    assert measure.notes(ws, E) == [measure.home(ws, E) / measure.STATUS, measure.home(ws, E) / measure.LEFT]


def test_nothing_is_asked_of_a_master_whose_parts_are_all_in_place(ws, capsys):
    root = at_tests(ws)
    assert verify_harness(ws)["ok"]
    scratch.start(ws, E, measure.UID)
    assert tak("verify", "master", E, "--ws", root) == 0
    assert json.loads(capsys.readouterr().out)["left"] == [] and not measure.left_path(ws, E).exists()


def test_the_brief_of_each_send_says_its_half_the_parts_the_rule_and_the_hand_in(ws):
    root = at_tests(ws)
    early, late = brief(ws, E, measure.UID), brief(ws, L, measure.UID)
    for text, ph in ((early, E), (late, L)):
        for words in ("You are in charge of the whole job", "An answer comes from the old code, never from you",
                      f"tak brief tests difftest.source --ws {root}", f"tak verify harness source --ws {root}",
                      f"tak verify master {ph} --ws {root}", str(master.scratch_file(ws, ph, measure.STATUS)),
                      str(master.scratch_file(ws, ph, measure.LEFT)), "tak has a page for each part"):
            assert words in text, (ph, words)
    assert "Do not read and do not write anything under" in early and "difftest.harness" not in early
    assert "tak check run" not in early and "You do not fix the new code" not in early
    for words in ("You do not fix the new code", f"tak brief tests difftest.harness --ws {root}",
                  f"tak brief tests t.tests_test_eval.c --ws {root}", f"`tak verify tests gate --ws {root}`",
                  f"tak check run <n> --ws {root}", f"tak check failing <n> --ws {root}", "never the program's code"):
        assert words in late, words
    assert "An agent built the first half before you" not in late and "worked on this before you" not in late
    assert "acceptance record" not in late                 # this run has no acceptance cases: not among the answers
    # a part that passed reads so the next time the brief is printed
    assert "`difftest.source`:" in late and "To build: page `tak brief tests difftest.source" in late
    assert verify_harness(ws)["ok"]
    assert "In place: page `tak brief tests difftest.source" in brief(ws, L, measure.UID)


def test_a_master_sent_after_another_is_told_where_the_notes_are(ws):
    at_tests(ws)
    ws.bump_attempt(E, measure.UID)                        # the early send came back
    late = brief(ws, L, measure.UID)
    assert "An agent built the first half before you" in late
    assert "It left no notes." in late and "An agent worked on this before you" not in late
    d = scratch.start(ws, E, measure.UID)
    (d / measure.STATUS).write_text("the source side passed\n")
    assert str(d / measure.STATUS) in brief(ws, L, measure.UID)      # its folder is still there: read from it
    ws.bump_interrupt(L, measure.UID)                      # the late send was cut once
    again = brief(ws, L, measure.UID)
    assert "An agent worked on this before you" in again and str(master.scratch_file(ws, L, measure.STATUS)) in again
    assert "An agent worked on this before you" in brief(ws, E, measure.UID)
    assert "An agent built the first half before you" not in brief(ws, E, measure.UID)


def test_the_brief_is_the_same_with_hints_off_but_for_the_kits_notes(ws):
    at_tests(ws)
    on = brief(ws, E, measure.UID)
    configure(ws, hints="off")
    assert brief(ws, E, measure.UID) == on                 # the early half writes no target code: no note at all
    assert "## Hints" not in brief(ws, L, measure.UID)
