"""The harness check measures its hand-written cases several at once, and tells an agent only what a case gives alone.

In one run (a small Python tool to Rust) the 77 cases of the harness took 501 to 873 seconds, one after another:
each run of the old program started an interpreter and loaded its libraries, while the corpus of the same harness
ran one input per CPU. A case run beside others may answer otherwise than alone (two cases on one port, one file
outside the case's folder), and a case called flaky for that alone is a false flaw sent to its writer. So a row is
taken from the runs made side by side only when it is clean (one answer, exit 0, not weak, every listed file
written); anything else is measured with the case alone.
"""

import json
import threading
import time

import pytest
from helpers.flow import write_exe
from testing.test_corpus import setup

from tak.core.util import read_json, write_json
from tak.testing.diff import difftest
from tak.testing.diff.harnesscheck import verify_harness

N_CASES = 5
EXEC = difftest.exec_case           # the real one: a test may count the runs twice
NO_CORPUS = {"corpus_cfg": [], "corpus_none_reason": "cases only here"}


def _alone() -> bool:
    return threading.current_thread() is threading.main_thread()


def _old_runs(monkeypatch, beside=None, stop=None) -> list[tuple[str, bool]]:
    """The runs of the old program (not of a stand-in), as (case id, run alone). `beside(case id, run number)`:
    what a run made beside other cases answers instead (None: what the program gives); `stop`: the case whose
    first run stops the check, once the other cases had the time to end."""
    runs, real, seen = [], EXEC, {}

    def counting(prog, c, env, *a):
        if prog.name != "old":
            return real(prog, c, env, *a)
        runs.append((c["id"], _alone()))
        if c["id"] == stop:
            time.sleep(1.5)
            raise SystemExit(143)
        out = real(prog, c, env, *a)
        if beside and not _alone():
            seen[c["id"]] = n = seen.get(c["id"], 0) + 1
            out = {**out, **(beside(c["id"], n) or {})}
        return out
    monkeypatch.setattr(difftest, "exec_case", counting)
    return runs


def _of(runs, cid) -> list[bool]:
    return [alone for i, alone in runs if i == cid]


def _rows(ws) -> dict:
    return {r["id"]: r for r in map(json.loads, difftest.rows_path(ws).read_text().splitlines()[1:])}


@pytest.fixture(autouse=True)
def four_at_once(monkeypatch):
    monkeypatch.setenv("TAK_CORPUS_JOBS", "4")


# ---------------------------------------------------------------- clean cases: the pool's runs are the answer
def test_cases_that_answer_well_are_measured_side_by_side_and_not_again(ws, monkeypatch):
    setup(ws, **NO_CORPUS)
    runs = _old_runs(monkeypatch)
    r = verify_harness(ws)
    assert r["ok"] and r["did"]["cases"] == {"run": N_CASES, "kept": 0}
    assert len(runs) == 2 * N_CASES and not any(alone for _, alone in runs)
    assert list(_rows(ws)) == [f"c{i}" for i in range(N_CASES)]            # kept in the cases' order


# ---------------------------------------------------------------- no answer beside others: measured alone
def test_a_case_flaky_only_beside_other_cases_is_measured_alone_and_has_its_answer(ws, monkeypatch):
    setup(ws, **NO_CORPUS)
    runs = _old_runs(monkeypatch, beside=lambda cid, n: {"stdout": f"busy {n}"} if cid == "c1" else None)
    r = verify_harness(ws)
    assert r["ok"] and r["did"]["cases"] == {"run": N_CASES, "kept": 0, "alone": 1}
    assert _of(runs, "c1") == [False, False, True, True]                  # its two runs alone are the ones judged
    assert "c1" not in read_json(difftest.check_path(ws))["cases"]        # no flaky record
    assert difftest.run_cases(ws, 0)["matched"] == N_CASES


def test_a_case_that_did_not_run_beside_other_cases_is_measured_alone(ws, monkeypatch):
    setup(ws, **NO_CORPUS)
    runs = _old_runs(monkeypatch, beside=lambda cid, n: {"exit_code": "timeout"} if cid == "c3" else None)
    r = verify_harness(ws)
    assert r["ok"] and r["did"]["cases"]["alone"] == 1 and _of(runs, "c3") == [False, False, True, True]


def test_a_case_flaky_alone_too_is_flaky_from_its_runs_alone(ws, monkeypatch):
    setup(ws, **NO_CORPUS)
    write_exe(ws.source / "tools" / "old", "#!/bin/sh\nd=$(cat)\n[ \"$d\" = 'line 2' ] && date +%N\nprintf 'in:%s' \"$d\"\n")
    runs = _old_runs(monkeypatch)
    r = verify_harness(ws)
    assert not r["ok"] and _of(runs, "c2") == [False, False, True, True]
    rec = read_json(difftest.check_path(ws))["cases"]["c2"]
    assert rec["state"] == "flaky" and list(read_json(difftest.check_path(ws))["cases"]) == ["c2"]


# ---------------------------------------------------------------- what an agent is told: asked once more alone
FAILS = "#!/bin/sh\nd=$(cat)\nprintf 'in:%s' \"$d\"\n[ \"$d\" = 'line 1' ] && exit 3\nexit 0\n"


def test_a_case_the_old_program_fails_on_is_asked_once_more_alone_and_stands(ws, monkeypatch):
    setup(ws, new=FAILS, **NO_CORPUS)
    write_exe(ws.source / "tools" / "old", FAILS)
    runs = _old_runs(monkeypatch)
    r = verify_harness(ws)
    assert r["ok"] and r["did"]["cases"] == {"run": N_CASES, "kept": 0, "alone": 1}
    assert _of(runs, "c1") == [False, False, True] and _rows(ws)["c1"]["failed"] is True
    assert read_json(difftest.check_path(ws))["fails"] == {"p": 1}


def test_a_failure_seen_only_beside_other_cases_is_not_kept(ws, monkeypatch):
    """Two cases on one port: both runs of one fail the same way while the other holds it."""
    setup(ws, **NO_CORPUS)
    runs = _old_runs(monkeypatch, beside=lambda cid, n: {"stdout": "", "exit_code": 1} if cid == "c4" else None)
    r = verify_harness(ws)
    assert r["ok"] and r["did"]["cases"]["alone"] == 1
    assert _of(runs, "c4") == [False, False, True, True, True]            # one more run alone, then measured alone
    assert _rows(ws)["c4"]["failed"] is False and "weak" not in _rows(ws)["c4"]
    assert read_json(difftest.check_path(ws))["fails"] == {"p": 0}


def test_a_weak_case_is_called_weak_from_a_run_alone(ws, monkeypatch):
    setup(ws, **NO_CORPUS)
    write_json(difftest.dt_dir(ws) / "cases" / "c0.json", {"id": "c0", "stdin": "line 0\n", "compare": ["exit_code"]})
    runs = _old_runs(monkeypatch)
    r = verify_harness(ws)
    assert not r["ok"] and any("case c0: weak" in e for e in r["errors"])
    assert _of(runs, "c0") == [False, False, True] and r["did"]["cases"]["alone"] == 1


# ---------------------------------------------------------------- the same as one at a time
def test_what_a_check_of_several_at_once_keeps_is_what_one_at_a_time_keeps(ws, monkeypatch):
    setup(ws, new=FAILS, **NO_CORPUS)
    write_exe(ws.source / "tools" / "old", FAILS)
    write_json(difftest.dt_dir(ws) / "cases" / "c0.json", {"id": "c0", "stdin": "line 0\n", "compare": ["exit_code"]})

    def said():
        chk = {k: v for k, v in read_json(difftest.check_path(ws)).items() if k != "at"}
        return chk, difftest.rows_path(ws).read_text()
    r = verify_harness(ws)
    many, errors = said(), r["errors"]
    difftest.forget_kept(ws)
    difftest.check_path(ws).unlink()
    monkeypatch.setenv("TAK_CORPUS_JOBS", "1")
    r = verify_harness(ws)
    assert "alone" not in r["did"]["cases"] and r["errors"] == errors
    assert said() == many


# ---------------------------------------------------------------- stopped midway
def test_a_check_of_several_at_once_stopped_midway_keeps_the_cases_that_ended(ws, monkeypatch):
    setup(ws, **NO_CORPUS)
    difftest.build(ws)
    _old_runs(monkeypatch, stop="c3")
    with pytest.raises(SystemExit):
        difftest.source_check(ws)
    runs = _old_runs(monkeypatch)
    assert difftest.source_check(ws)[0] == []
    assert "c3" in {i for i, _ in runs} and len({i for i, _ in runs}) < N_CASES     # the others were kept
