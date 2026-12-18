"""A unit whose declared tests cannot be built because another unit's file does not build waits: it is not failed,
its return is no try, it is checked again with no agent, and the unit that owns the file goes first
(tak/testing/target/buildwait.py). The fake target builds its tests whole when its folder holds `.fake_whole_build`
(tests/fake_pair/faketest.py); without it a test runs whatever the other files say, and nothing changes."""

import json

from conftest import configure, hand_in
from helpers.acceptance import plan_calc
from helpers.flow import FILES, nxt, run_job, tak, units_of, write

from tak.core.util import run, write_json
from tak.driver import dispatch
from tak.phases.build import verify
from tak.run import trust
from tak.source import moduletree
from tak.testing.target import buildwait
from tak.units.plan import build_units

ROOT_U = "int.ROOT"
EVAL, LEX = FILES["Evaluator"][0], FILES["Lexer"][0]
GOOD = "pub fn x() {}\n"


def implemented(ws, whole=True, tests=None):
    """tiny-c planned and implemented, every unit's receipt ok, the review off; the Lexer declares one test of the
    fake runner (`test_lex`), which passes. `whole`: the target builds its tests as one binary of every file."""
    from tak.phases.build.verify import verify_plan
    from tak.testing.translated.testcmd import parse_results, test_command, test_env
    plan_calc(ws)
    configure(ws, review={**ws.config["review"], "on": False})
    for n in moduletree.tree(ws).nodes:
        assert verify_plan(ws, n)["ok"], n
    for u in build_units(ws, moduletree.tree(ws)):
        ws.write_receipt("scaffold", u.id, True, {})
        ws.write_receipt("implement", u.id, True, {})
    ws.write_receipt("scaffold", "gate", True, {})
    write(ws, ".fake_tests.json", json.dumps(tests or {"test_lex": True}))
    prof = ws.profile.target
    r = run(test_command(prof, ws.profile.target_dir, ""), cwd=ws.target, shell=True, env=test_env(prof))
    got = {t["name"]: t["path"] for t in parse_results(prof, r.stdout, ws.target, r.stderr)["tests"]}
    write_json(verify.tests_path(ws, "Lexer"), [{"path": p, "name": n} for n, p in got.items()])
    if whole:
        write(ws, ".fake_whole_build", "")
    ws.set_phase("implement")
    return str(ws.root)


def checks_of(ws, uid):
    return [x["check"] for x in ws.receipt("implement", uid).get("checks") or []]


def test_a_test_that_cannot_be_built_for_another_units_file_waits(ws):
    root = implemented(ws)
    assert tak("verify", "implement", "Lexer", "--ws", root) == 0          # the build passes: the test ran
    write(ws, EVAL, "COMPILE_ERROR\n")
    assert tak("verify", "implement", "Lexer", "--ws", root) == 1
    rc = ws.receipt("implement", "Lexer")
    assert checks_of(ws, "Lexer") == [buildwait.CHECK] and rc["build"]["scope_ok"]
    assert rc["waits_for"] == ["Evaluator"] and rc["waits_files"] == [EVAL]
    (e,) = rc["errors"]
    assert "did not run: the build fails in files that are not this unit's" in e and f"{EVAL} (unit Evaluator)" in e
    assert "your try is not counted" in e and "Do not change those files and do not wait for them: hand in" in e
    assert buildwait.waits(rc) and dispatch.waiting(ws, "implement", "Lexer")
    # the unit that owns the file fails on it, as ever: its return is a try
    assert tak("verify", "implement", "Evaluator", "--ws", root) == 1
    assert checks_of(ws, "Evaluator") == ["build"] and not dispatch.waiting(ws, "implement", "Evaluator")
    assert not buildwait.waits(ws.receipt("implement", "Evaluator"))
    # an error in its own files too: that is the unit's, and nothing waits
    write(ws, LEX, "COMPILE_ERROR\n")
    assert tak("verify", "implement", "Lexer", "--ws", root) == 1
    assert checks_of(ws, "Lexer") == ["build"] and "waits_for" not in ws.receipt("implement", "Lexer")
    write(ws, LEX, GOOD)
    write(ws, EVAL, GOOD)
    assert tak("verify", "implement", "Lexer", "--ws", root) == 0


def test_a_test_that_runs_is_judged_whatever_the_build_says_elsewhere(ws):
    """Where a test needs only its own files, an error in another unit's file changes nothing: it passes, or it
    fails as the unit's own."""
    root = implemented(ws, whole=False, tests={"test_lex": True, "test_bad": False})
    decl = verify.tests_path(ws, "Lexer")
    both = json.loads(decl.read_text())
    write(ws, EVAL, "COMPILE_ERROR\n")
    write_json(decl, [t for t in both if t["name"].endswith("test_lex")])
    assert tak("verify", "implement", "Lexer", "--ws", root) == 0
    assert ws.receipt("implement", "Lexer")["build"]["errors_elsewhere"] == 1
    write_json(decl, both)
    assert tak("verify", "implement", "Lexer", "--ws", root) == 1
    assert checks_of(ws, "Lexer") == ["implement.tests"] and not dispatch.waiting(ws, "implement", "Lexer")


def test_a_test_that_does_not_run_in_a_build_that_passes_is_the_units(ws):
    root = implemented(ws)
    write_json(verify.tests_path(ws, "Lexer"), [{"path": "calc/eval_tests", "name": "no_such_test"}])
    assert tak("verify", "implement", "Lexer", "--ws", root) == 1
    assert checks_of(ws, "Lexer") == ["implement.tests"] and not dispatch.waiting(ws, "implement", "Lexer")


def test_the_unit_that_owns_the_file_goes_first_and_the_waiting_one_is_checked_with_no_agent(ws):
    root = implemented(ws)
    write(ws, EVAL, "COMPILE_ERROR\n")                    # the Evaluator's file built at its check; it does not now
    assert tak("verify", "implement", "Lexer", "--ws", root) == 1
    a = nxt(ws)                                           # one job: the waiting unit and the done unit it names
    assert a["action"] == "job" and a["cmd"].split(" --ws ")[0] == "tak settle implement Evaluator Lexer"
    assert run_job(a) == 0
    assert checks_of(ws, "Evaluator") == ["build"] and buildwait.waits(ws.receipt("implement", "Lexer"))
    a = nxt(ws)                                           # the owner alone goes out: the Lexer has no agent
    assert [u["id"] for u in units_of(a)] == ["Evaluator"] and "1 more wait" in a["why"]
    assert buildwait.waits(ws.receipt("implement", "Lexer"))
    write(ws, EVAL, GOOD)
    assert tak("verify", "implement", "Evaluator", "--ws", root) == 0
    hand_in(ws, a["label"])
    a = nxt(ws)                                           # after the dispatch: again by the job, with the unit named
    assert a["action"] == "job" and a["cmd"].split(" --ws ")[0] == "tak settle implement Evaluator Lexer"
    assert run_job(a) == 0
    assert ws.is_done("implement", "Lexer") and "tests_not_run" not in ws.receipt("implement", "Lexer")
    assert (ws.attempts("implement", "Lexer"), ws.interrupts("implement", "Lexer")) == (0, 0)
    nxt(ws)
    ws._state = None
    assert ws.state["phase"] != "implement"
    assert not [x for x in trust.lines(ws) if x["unit"] == "Lexer"]


def test_a_waiting_unit_whose_test_then_fails_is_sent_to_its_agent(ws):
    root = implemented(ws)
    write(ws, EVAL, "COMPILE_ERROR\n")
    assert tak("verify", "implement", "Lexer", "--ws", root) == 1
    assert run_job(nxt(ws)) == 0
    a = nxt(ws)
    write(ws, EVAL, GOOD)
    write(ws, ".fake_tests.json", json.dumps({"test_lex": False}))
    assert tak("verify", "implement", "Evaluator", "--ws", root) == 0
    hand_in(ws, a["label"])
    assert run_job(nxt(ws)) == 0
    assert checks_of(ws, "Lexer") == ["implement.tests"]
    a = nxt(ws)
    assert [u["id"] for u in units_of(a)] == ["Lexer"]


def test_a_wait_nobody_can_end_is_done_on_the_units_files_with_a_warning(ws):
    root = implemented(ws)
    write(ws, EVAL, "COMPILE_ERROR\n")
    assert tak("verify", "implement", "Evaluator", "--ws", root) == 1
    for _ in range(ws.config["max_attempts"]):            # the owner had its tries
        ws.bump_attempt("implement", "Evaluator")
    assert tak("verify", "implement", "Lexer", "--ws", root) == 1
    a = nxt(ws)
    assert a["cmd"].split(" --ws ")[0] == "tak settle implement Lexer"       # the owner is not done: not checked again
    assert run_job(a) == 0
    nxt(ws)
    rc = ws.receipt("implement", "Lexer")
    assert rc["ok"] and rc["tests_not_run"]["waited_for"] == ["Evaluator"] and rc["build"]["scope_ok"]
    (line,) = [x for x in trust.lines(ws) if x["unit"] == "Lexer"]
    assert line["kind"] == "implement.unit_tests_not_run" and EVAL in line["errors"][0]
    assert "out of tries" in line["errors"][0]
    assert ws.attempts("implement", "Lexer") == 0


def test_a_job_that_did_not_check_a_unit_is_offered_again_then_the_unit_goes_to_an_agent(ws):
    root = implemented(ws)
    write(ws, EVAL, "COMPILE_ERROR\n")
    assert tak("verify", "implement", "Lexer", "--ws", root) == 1
    first = nxt(ws)["cmd"]
    assert ws.receipt("implement", "Lexer") is None       # taken away: the job's receipt says it was checked again
    assert nxt(ws)["cmd"] == first                        # the job did not run (it was killed): offered once more
    a = nxt(ws)                                           # and no third time: the units go out, as units with no receipt
    assert sorted(u["id"] for u in units_of(a)) == ["Evaluator", "Lexer"]


def test_no_unit_waits_and_the_step_is_the_one_it_was(ws):
    implemented(ws, whole=False)
    nxt(ws)
    ws._state = None
    assert ws.state["phase"] != "implement" and "build_waits" not in ws.state


def test_the_units_named_are_the_ones_a_reader_of_the_tool_places(ws):
    implemented(ws)
    res = {"error_index": [{"file": EVAL, "text": "boom"}, {"file": EVAL, "text": "again"},
                           {"file": LEX, "text": "mine"}, {"file": "calc/src/guess.rs", "text": "g", "by": "text"},
                           {"file": None, "text": "linker"}, {"file": "nobody/owns.rs", "text": "x"}]}
    assert buildwait.elsewhere(ws, res, [LEX]) == {"Evaluator": [EVAL]}
    assert buildwait.elsewhere(ws, {}, [LEX]) == {}


# The build check passes and the test command cannot build the tests (it does what the build does not: it links).
LINK = "pub fn x() {} // TEST_LINK_ERROR\n"


def test_a_test_the_test_command_cannot_build_for_another_units_file_waits_while_the_build_passes(ws):
    root = implemented(ws)
    write(ws, EVAL, LINK)
    assert tak("verify", "implement", "Lexer", "--ws", root) == 1
    rc = ws.receipt("implement", "Lexer")
    assert rc["build"]["ok"] and checks_of(ws, "Lexer") == [buildwait.CHECK]
    assert rc["waits_for"] == ["Evaluator"] and rc["waits_files"] == [EVAL] and rc["waits_on"] == "tests"
    assert "undefined reference" in rc["waits_errors"][EVAL]
    assert f"{EVAL} (unit Evaluator)" in rc["errors"][0] and "your try is not counted" in rc["errors"][0]
    assert buildwait.waits(rc) and dispatch.waiting(ws, "implement", "Lexer")
    # the error is in the unit's own file too: the unit's, as ever
    write(ws, LEX, LINK)
    assert tak("verify", "implement", "Lexer", "--ws", root) == 1
    assert checks_of(ws, "Lexer") == ["implement.tests"] and "waits_for" not in ws.receipt("implement", "Lexer")
    write(ws, EVAL, GOOD)                                 # and in its own file only
    assert tak("verify", "implement", "Lexer", "--ws", root) == 1
    assert checks_of(ws, "Lexer") == ["implement.tests"] and not dispatch.waiting(ws, "implement", "Lexer")
    write(ws, LEX, GOOD)
    assert tak("verify", "implement", "Lexer", "--ws", root) == 0


def test_a_test_that_cannot_be_built_with_words_that_name_no_file_is_the_units(ws):
    root = implemented(ws)
    write(ws, EVAL, "pub fn x() {} // TEST_LOAD_NOFILE\n")
    assert tak("verify", "implement", "Lexer", "--ws", root) == 1
    assert checks_of(ws, "Lexer") == ["implement.tests"] and not dispatch.waiting(ws, "implement", "Lexer")


def test_the_owner_with_no_test_fails_when_the_waiting_units_are_checked_again_and_goes_first(ws):
    root = implemented(ws)
    write(ws, EVAL, LINK)
    assert tak("verify", "implement", "Evaluator", "--ws", root) == 0      # it declares no test: nothing links one
    assert tak("verify", "implement", "Lexer", "--ws", root) == 1
    a = nxt(ws)
    assert a["action"] == "job" and a["cmd"].split(" --ws ")[0] == "tak settle implement Evaluator Lexer"
    assert run_job(a) == 0
    rc = ws.receipt("implement", "Evaluator")
    assert checks_of(ws, "Evaluator") == [buildwait.LOAD_CHECK] and rc["build"]["ok"] and rc["load_tests"]
    (e,) = rc["errors"]
    assert EVAL in e and "undefined reference" in e and "units Lexer" in e
    assert buildwait.waits(ws.receipt("implement", "Lexer"))
    a = nxt(ws)                                           # the owner alone goes out
    assert [u["id"] for u in units_of(a)] == ["Evaluator"] and "1 more wait" in a["why"]
    # its own check now runs the tests that showed it: not fixed, it fails; fixed, it passes
    assert tak("verify", "implement", "Evaluator", "--ws", root) == 1
    assert checks_of(ws, "Evaluator") == [buildwait.LOAD_CHECK]
    write(ws, EVAL, GOOD)
    assert tak("verify", "implement", "Evaluator", "--ws", root) == 0
    assert "load_tests" not in ws.receipt("implement", "Evaluator")
    hand_in(ws, a["label"])
    assert run_job(nxt(ws)) == 0
    assert ws.is_done("implement", "Lexer") and "tests_not_run" not in ws.receipt("implement", "Lexer")
    assert (ws.attempts("implement", "Lexer"), ws.interrupts("implement", "Lexer")) == (0, 0)


def test_the_errors_of_a_test_command_are_placed_as_the_builds_are(ws):
    implemented(ws)

    def msg(f):
        return json.dumps({"reason": "compiler-message", "message": {
            "level": "error", "message": "m", "rendered": f"error: m\n --> {f}:1:1",
            "spans": [{"file_name": f, "is_primary": True, "line_start": 1}]}})
    out = "\n".join([msg(EVAL), msg(LEX), msg("nobody/owns.rs"), "error: could not link"])
    mine, others, texts = buildwait.load_errors(ws, out, "", [LEX])
    assert list(mine) == [LEX] and others == {"Evaluator": [EVAL]} and list(texts) == [EVAL]
    assert buildwait.load_errors(ws, "plain words: error in calc/src/x.rs:3", "", [LEX]) == ({}, {}, {})
