"""Share execution-state classification and retry accounting across all four comparison engines."""

import pytest
from helpers.flow import last_try, write_exe
from testing.test_corpus import setup

from tak.core.util import read_json, run_case, write_json
from tak.driver import dispatch
from tak.run import dispatched
from tak.testing import answers
from tak.testing.acceptance import run as accrun
from tak.testing.diff import corpus, difftest
from tak.testing.diff.harnesscheck import verify_harness


def out(x):
    return {"stdout": "", "stderr": "", "exit_code": x}


@pytest.mark.parametrize("o, o2, shell, want", [
    (out("timeout"), out("timeout"), False, "did_not_run"),
    (out("timeout"), out(0), False, "flaky"),               # One completed run and one incomplete run are flaky.
    (out(0), out("output_cap"), False, "flaky"),
    (out("mem_cap"), out("mem_cap"), False, "did_not_run"),     # over the memory cap on both runs
    (out(0), out("mem_cap"), False, "flaky"),
    (out(127), out(127), True, "did_not_run"),              # sh: not found
    (out(127), out(127), False, None),                      # a program run directly that exits 127: its answer
    (out(1), out(1), False, None),                          # the engine says `fails`
    (out(0), None, False, "flaky"),                         # a split command's case missing from the second run
    (out("no_cases"), out("no_cases"), True, None),
])
def test_two_runs_give_one_state_in_every_engine(o, o2, shell, want):
    assert answers.state_of(o, o2, lambda x: x["exit_code"], shell=shell) == want
    assert answers.state_of(out("no_cases"), out("no_cases"), lambda x: x, more=("no_cases",)) == "did_not_run"


def test_a_run_that_did_not_end_says_why(tmp_path):
    assert run_case(["sleep", "5"], cwd=tmp_path, timeout=0.5) == {"stdout": "", "stderr": "timeout after 0.5s",
                                                                    "exit_code": "timeout"}
    r = run_case([str(tmp_path / "missing")], cwd=tmp_path, timeout=5)
    assert r["exit_code"] == "exec_error" and "missing" in r["stderr"]
    assert run_case("no-such-tool-here", shell=True, cwd=tmp_path, timeout=5)["exit_code"] == 127


def test_a_snippet_whose_shell_cannot_find_its_interpreter_did_not_run():
    said = "sh: 1: node: not found"
    assert accrun.step1({"kind": "snippet"}, out(0), {**out(127), "stderr": said}).startswith("did not run: 127")
    assert accrun.step1({"kind": "cli"}, out(0), out(127)).startswith("exit code 127, the source exits 0")


def test_the_last_try_is_the_one_the_agent_is_on(ws):
    assert not answers.out_of_tries(ws, "tests", "u")
    ws.bump_attempt("tests", "u")                       # max_attempts is 2 here
    assert not answers.out_of_tries(ws, "tests", "u")   # One try remains after the first return.
    last_try(ws, "tests", "u")
    assert answers.out_of_tries(ws, "tests", "u")       # out on its last try
    for r in dispatched.open_dispatches(ws):
        dispatch.save(ws, {**r, "status": "done"})
    ws.bump_attempt("tests", "u")
    assert answers.out_of_tries(ws, "tests", "u")


ONCE = """#!/bin/sh
d=$(cat); k=$(printf %s "$d" | cksum | cut -d' ' -f1)
if [ -e "$MARK/$k" ]; then printf 'in:%s' "$d"; else : > "$MARK/$k"; sleep 5; fi
"""


def test_a_corpus_run_whose_first_run_alone_does_not_end_is_flaky(ws, tmp_path):
    setup(ws, corpus_cfg=[{"id": "samples", "program": "p", "inputs": {"glob": "samples/*.txt"}, "timeout": 1,
                           "env": {"MARK": str(tmp_path)}, "variants": False,
                           "variants_off_reason": "the test wants one run per input"}])
    write_exe(ws.source / "tools" / "old", ONCE)
    difftest.build(ws, ("source",))
    rec = corpus.record(ws)
    assert not rec["no_start"] and len(rec["flaky"]) == 2       # Classify each pair using both runs.


def test_a_round_reads_the_weak_verdict_of_the_source_check(ws, monkeypatch):
    setup(ws, corpus_cfg=[], corpus_none_reason="cases only here")
    write_json(difftest.dt_dir(ws) / "cases" / "c4.json", {"id": "c4", "stdin": "", "compare": ["exit_code"]})
    r = verify_harness(ws)
    asked = []
    real = difftest._standin_passes
    monkeypatch.setattr(difftest, "_standin_passes", lambda *a: asked.append(a[1]["id"]) or real(*a))
    d = difftest.run_cases(ws, 0)
    # Reuse stand-in results from the source check. On a busy machine this once failed with nothing kept: the
    # message holds what the check saw of each case (a run that did not end in time shows there) and its seconds
    seen = (read_json(difftest.check_path(ws), default={}) or {}).get("cases")
    assert asked == [] and d["weak"] == ["c4"], (asked, d, r.get("errors"), r.get("did"), seen)
    write_json(difftest.dt_dir(ws) / "cases" / "c3.json", {"id": "c3", "stdin": "changed\n"})
    difftest.run_cases(ws, 1)
    assert asked == ["c3"]                                       # a case changed since the check: tried here


# ---------------------------------------------------------------- a compared field no run has
AMONG = "compare must be among ['stdout', 'stderr', 'exit_code']"


@pytest.mark.parametrize("compare", [["output"], None, "stdout", [["stdout"]], ["file:out.txt"], {"stdout": 1}])
def test_a_case_that_compares_what_no_run_has_is_one_error_of_the_harness(ws, compare):
    """A run has stdout, stderr and exit_code (and a `file:` field per expect_files, which `compare` does not name).
    Nothing checked a case's `compare`: another name raised KeyError in the source check, in a round and in the
    recheck; null raised TypeError; a text was read letter by letter."""
    setup(ws, corpus_cfg=[], corpus_none_reason="cases only here")
    write_json(difftest.dt_dir(ws) / "cases" / "c9.json", {"id": "c9", "stdin": "x\n", "compare": compare})
    r = verify_harness(ws)
    assert not r["ok"] and r["errors"] == [f"case c9: {AMONG}"], r["errors"]


def test_a_corpus_entry_with_compare_null_is_told_the_same(ws):
    setup(ws, corpus_cfg=[{"id": "samples", "program": "p", "inputs": {"glob": "samples/*.txt"}, "compare": None}])
    r = verify_harness(ws)
    assert not r["ok"] and [e for e in r["errors"] if e.endswith(AMONG)], r["errors"]


def test_a_case_changed_after_the_check_to_compare_what_no_run_has_is_a_config_mismatch_of_the_round(ws):
    """A round runs the cases as they are now, also one changed since the harness passed: it is told as a case with
    an unknown program is (a mismatch of the config), and the recheck on the source leaves it out."""
    setup(ws, corpus_cfg=[], corpus_none_reason="cases only here")
    assert verify_harness(ws)["ok"]
    write_json(difftest.dt_dir(ws) / "cases" / "c0.json", {"id": "c0", "stdin": "line 0\n", "compare": ["output"]})
    d = difftest.run_cases(ws, 1)
    assert [m for m in d["mismatches"] if m["id"] == "c0"] == [
        {"id": "c0", "field": "config", "detail": f"case c0: {AMONG}"}], d["mismatches"]
    assert difftest.source_recheck(ws, [{"key": "diff:c0"}]) == {"diff:c0": None}
