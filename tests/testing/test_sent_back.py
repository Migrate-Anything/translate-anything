"""Two measures of the fix rounds a case sent back leans on: whether a round ran the kept suites
(tak/testing/kepttarget.py in_round), and the fingerprint of an acceptance answer that the old code's re-check
compares (tak/testing/acceptance/run.py answer_hash)."""

from helpers.kept import SUITE

from tak.core.util import write_json
from tak.source.analyze import keptbook
from tak.testing import kepttarget


def test_a_round_counts_the_kept_suites_it_ran(ws, tmp_path):
    """`kepttarget.in_round`: by the round's results file once it ran, by the suites ready before that; never for a module
    (the file is the top's, and a module has no suite of its own), nor in a repo with no kept suite."""
    from conftest import analysis
    from helpers.kept import ROLES

    from tak.run.ws import ModuleWorkspace
    write_json(kepttarget.results_path(ws, 0), {"total": 1, "passed": 1})
    assert not kepttarget.in_round(ws, 0)                             # no kept suite in the analysis
    analysis(ws, ROLES, [SUITE])
    assert keptbook.suites(ws) and not kepttarget.ready(ws)
    assert kepttarget.in_round(ws, 0) and not kepttarget.in_round(ws, 1)    # round 0 ran them; round 1 has no suite to run
    assert not kepttarget.in_round(ModuleWorkspace(ws, "m1"), 0)
    for uid in (keptbook.baseline_uid(SUITE), keptbook.target_uid(SUITE)):
        ws.write_receipt("tests", uid, True, {})
    assert kepttarget.ready(ws) and kepttarget.in_round(ws, 1)              # a round to run: the ready suites


def test_an_acceptance_answer_is_known_by_what_it_answers_not_by_the_marks_on_it():
    """`answer_hash`, an acceptance item's fingerprint for the old code's re-check: the marks `send_back` and a new
    recording write (flaky, its state and log, the time) leave it; another output or another case change it."""
    from tak.testing.acceptance.run import answer_hash
    exp = {"case": "two", "case_hash": "h1", "at": "t1", "stdout": "4\n", "stderr": "", "exit_code": 0, "files": {},
           "stdout_h": "s"}
    h = answer_hash(exp)
    assert answer_hash({**exp, "flaky": ["stdout"], "state": "flaky", "log": "x", "at": "t2"}) == h
    assert answer_hash({**exp, "stdout": "5\n"}) != h and answer_hash({**exp, "case_hash": "h2"}) != h
    assert answer_hash({**exp, "exit_code": 1}) != h and answer_hash({**exp, "stdout_h": "t"}) != h
