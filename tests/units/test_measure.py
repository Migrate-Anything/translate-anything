"""The master of the measure (tak/phases/measure/measure.py): the parts of a run's measure, its brief, what it hands in."""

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
    file to translate (helpers/fixloop.py `loop`), the lead's phase."""
    root = loop(ws, **config)
    ws.set_phase("testfix")
    from tak.phases.measure import step_measure
    assert step_measure._inventory(ws) is None       # tak's own step before the lead: the list of the tests to translate
    return root


def keys(ws, phase):
    return [p.key for p in measure.parts(ws, phase)]


def test_the_masters_parts_are_the_ones_the_old_code_gives_and_the_leads_are_all(ws):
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
    root = at_tests(ws, acceptance={"kind": "app"})
    assert table.check_of(E, measure.UID).check.verb == "master"
    d = scratch.start(ws, E, measure.UID)
    # parts are not in place and it says nothing of them: the agent after it could not tell why
    assert tak("verify", "master", E, "--ws", root) == 1
    out = capsys.readouterr().out
    assert "[measure.left]" in out and str(d / measure.LEFT) in out and "difftest.source" in out
    (d / measure.LEFT).write_text("- `difftest.source`: the program has no entry to drive\n")
    (d / measure.STATUS).write_text("two programs, cases written, not checked\n")
    assert tak("verify", "master", E, "--ws", root) == 0
    r = json.loads(capsys.readouterr().out)
    assert r["left"] == ["difftest.source", "acc.features"] and r["explained"] == 1
    assert "measure.left_keys" in json.dumps(r)                        # one part has no line: advice, not a failure
    assert measure.left_path(ws, E).read_text().startswith("- `difftest.source`")
    assert measure.reasons(ws, E, ["difftest.source"]) == {"difftest.source": "the program has no entry to drive"}
    assert measure.notes(ws, E) == [measure.home(ws, E) / measure.STATUS, measure.home(ws, E) / measure.LEFT]


def test_nothing_is_asked_of_a_master_whose_parts_are_all_in_place(ws, capsys):
    root = at_tests(ws)
    assert verify_harness(ws)["ok"]
    scratch.start(ws, E, measure.UID)
    assert tak("verify", "master", E, "--ws", root) == 0
    assert json.loads(capsys.readouterr().out)["left"] == [] and not measure.left_path(ws, E).exists()


def test_the_brief_says_its_half_the_parts_the_rule_and_the_hand_in(ws):
    root = at_tests(ws)
    text = brief(ws, E, measure.UID)
    for words in ("You are in charge of the whole job", "An answer comes from the old code, never from you",
                  f"tak brief tests difftest.source --ws {root}", f"tak verify harness source --ws {root}",
                  f"tak verify master {E} --ws {root}", str(master.scratch_file(ws, E, measure.STATUS)),
                  str(master.scratch_file(ws, E, measure.LEFT)), "tak has a page for each part"):
        assert words in text, words
    assert "Do not read and do not write anything under" in text and "difftest.harness" not in text
    assert "tak check run" not in text and "worked on this before you" not in text
    # a part that passed reads so the next time the brief is printed
    assert "To build: page `tak brief tests difftest.source" in text
    assert verify_harness(ws)["ok"]
    assert "In place: page `tak brief tests difftest.source" in brief(ws, E, measure.UID)


def test_a_master_sent_again_is_told_where_the_notes_are(ws):
    at_tests(ws)
    ws.bump_interrupt(E, measure.UID)
    text = brief(ws, E, measure.UID)
    assert "An agent worked on this before you" in text and str(master.scratch_file(ws, E, measure.STATUS)) in text


def test_the_brief_is_the_same_with_hints_off(ws):
    at_tests(ws)
    on = brief(ws, E, measure.UID)
    configure(ws, hints="off")
    assert brief(ws, E, measure.UID) == on                 # it writes no target code: no note of the kit at all
