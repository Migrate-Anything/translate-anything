"""A test round asks the old program only what the harness check did not already settle, and says what it ran.

In one run (a small Python tool to Rust, 77 hand-written cases) each round held the old code's copy for about 400
seconds: every case ran twice on the old code again, though nothing of the old side had changed since the harness
check, and the round's one number (its `difftest` seconds) could not say what share the old code took.
"""

import json

from helpers.flow import write_exe
from testing.test_corpus import LOSSY, setup

from tak.core.util import read_json, write_json
from tak.testing.diff import difftest
from tak.testing.diff.harnesscheck import verify_harness

N_CASES = 5
NO_CORPUS = {"corpus_cfg": [], "corpus_none_reason": "cases only here"}


def _old_runs(monkeypatch) -> list[str]:
    """The runs of the old program (not of a stand-in, not of the new one), as they come: a case's id."""
    runs, real = [], difftest.exec_case

    def counting(prog, c, env, *a):
        if prog.name == "old":
            runs.append(c.get("id", "corpus"))
        return real(prog, c, env, *a)
    monkeypatch.setattr(difftest, "exec_case", counting)
    return runs


# ---------------------------------------------------------------- what a round ran
def test_a_round_says_what_it_ran_and_how_long_each_part_took(ws, monkeypatch):
    setup(ws, **NO_CORPUS)
    runs = _old_runs(monkeypatch)
    d = difftest.run_cases(ws, 0)                         # no harness check before it: nothing is kept
    assert d["matched"] == N_CASES and len(runs) == 2 * N_CASES
    assert d["did"]["cases"] == {"run": N_CASES, "kept": 0, "differed": 0}
    assert set(d["did"]["seconds"]) >= {"copy", "cases"}
    assert read_json(difftest.dt_dir(ws) / "results_0.json")["did"] == d["did"]


def test_a_round_whose_build_failed_still_says_the_seconds_of_the_build(ws):
    setup(ws, **NO_CORPUS)
    cfg = read_json(difftest.dt_dir(ws) / "config.json")
    write_json(difftest.dt_dir(ws) / "config.json", {**cfg, "source_build": "exit 3"})
    d = difftest.run_cases(ws, 0)
    assert d["build_error"] and "source_build" in d["did"]["seconds"]


# ---------------------------------------------------------------- a kept answer says "matches", and nothing else
def _rows(ws) -> dict:
    return {r["id"]: r for r in map(json.loads, difftest.rows_path(ws).read_text().splitlines()[1:])}


def _moody(ws, mood: str) -> None:
    """An old program whose answer depends on a file nothing of the old side's key holds (as a date, an
    environment variable or a stub's port would): `mood` is what it says now."""
    f = ws.root / "mood.txt"
    f.write_text(mood)
    write_exe(ws.source / "tools" / "old", f"#!/bin/sh\nprintf '%s:' \"$(cat {f})\"\ncat\n")


def test_a_round_with_nothing_changed_asks_the_old_program_nothing(ws, monkeypatch):
    setup(ws, **NO_CORPUS)
    assert verify_harness(ws)["ok"]
    runs = _old_runs(monkeypatch)
    d = difftest.run_cases(ws, 0)
    assert d["matched"] == d["total"] == N_CASES and runs == []
    assert d["did"]["cases"] == {"run": 0, "kept": N_CASES, "differed": 0}
    assert difftest.run_cases(ws, 1)["matched"] == N_CASES and runs == []          # nor the round after


def test_a_case_that_differs_from_its_kept_answer_is_judged_against_the_old_program_asked_now(ws, monkeypatch):
    setup(ws, new="#!/bin/sh\nd=$(cat)\n[ \"$d\" = 'line 1' ] && d=other\nprintf 'in:%s\\n' \"$d\"\n", **NO_CORPUS)
    assert verify_harness(ws)["ok"]
    runs = _old_runs(monkeypatch)
    d = difftest.run_cases(ws, 0)
    assert runs == ["c1", "c1"] and d["did"]["cases"] == {"run": 0, "kept": N_CASES - 1, "differed": 1}
    (m,) = d["mismatches"]
    assert m["id"] == "c1" and m["expected"] == {"stdout": "in:line 1\n"} and m["actual"] == {"stdout": "in:other\n"}
    c1 = read_json(difftest.dt_dir(ws) / "cases" / "c1.json")
    assert m["src_h"] == difftest._src_hash({"stdout": "in:line 1\n", "exit_code": 0}, c1)
    assert d["matched"] == N_CASES - 1 and d["total"] == N_CASES


def test_a_kept_answer_the_old_program_no_longer_gives_makes_no_mismatch(ws, monkeypatch):
    """The answer was kept at the harness check; the round runs later, maybe on another day, under another
    environment or stub port. The new program follows the old one as it answers now: judged against the kept
    answer alone, every case would be a mismatch that is the old program's own change."""
    setup(ws, new="#!/bin/sh\nprintf 'now:'\ncat\n", **NO_CORPUS)
    _moody(ws, "then")
    assert verify_harness(ws)["ok"]
    (ws.root / "mood.txt").write_text("now")
    runs = _old_runs(monkeypatch)
    d = difftest.run_cases(ws, 0)
    assert d["matched"] == N_CASES and d["mismatches"] == [] and len(runs) == 2 * N_CASES
    assert d["did"]["cases"] == {"run": 0, "kept": 0, "differed": N_CASES}


def test_a_case_that_matches_a_kept_answer_stays_a_match_though_the_old_program_changed(ws, monkeypatch):
    """What this does not cover, said in a test: the round before asked the old program and would have seen it."""
    setup(ws, new="#!/bin/sh\nprintf 'then:'\ncat\n", **NO_CORPUS)
    _moody(ws, "then")
    assert verify_harness(ws)["ok"]
    (ws.root / "mood.txt").write_text("now")
    runs = _old_runs(monkeypatch)
    assert difftest.run_cases(ws, 0)["matched"] == N_CASES and runs == []


def test_a_change_of_the_old_side_since_the_check_asks_the_old_program_every_case(ws, monkeypatch):
    setup(ws, new="#!/bin/sh\nprintf 'now:'\ncat\n", **NO_CORPUS)
    assert verify_harness(ws)["ok"]
    write_exe(ws.source / "tools" / "old", "#!/bin/sh\nprintf 'now:'\ncat\n")           # another old side: no row is read
    runs = _old_runs(monkeypatch)
    d = difftest.run_cases(ws, 0)
    assert d["matched"] == N_CASES and len(runs) == 2 * N_CASES
    assert d["did"]["cases"] == {"run": N_CASES, "kept": 0, "differed": 0}
    assert '"id": "c0"' in difftest.rows_path(ws).read_text()                      # a round writes no row, drops none


def test_an_answer_too_big_to_keep_is_asked_in_each_round_and_not_measured_again(ws, monkeypatch):
    setup(ws, **NO_CORPUS)
    monkeypatch.setattr(difftest, "ANSWER_KEPT_MAX", 45)
    write_json(difftest.dt_dir(ws) / "cases" / "c2.json", {"id": "c2", "stdin": "a long line " * 5 + "\n"})
    assert verify_harness(ws)["ok"]
    rows = _rows(ws)
    assert rows["c2"]["ans"] is None and all(rows[f"c{i}"]["ans"] for i in (0, 1, 3, 4))
    runs = _old_runs(monkeypatch)
    assert verify_harness(ws)["did"]["cases"] == {"run": 0, "kept": N_CASES} and runs == []
    d = difftest.run_cases(ws, 0)
    assert runs == ["c2", "c2"] and d["matched"] == N_CASES
    assert d["did"]["cases"] == {"run": 1, "kept": N_CASES - 1, "differed": 0}


def test_a_row_written_before_rows_kept_answers_is_measured_once_more(ws, monkeypatch):
    setup(ws, **NO_CORPUS)
    assert verify_harness(ws)["ok"]
    p = difftest.rows_path(ws)
    head, *lines = p.read_text().splitlines()
    old = [{k: v for k, v in json.loads(line).items() if k != "ans"} for line in lines]
    p.write_text("\n".join([head, *map(json.dumps, old)]) + "\n")
    runs = _old_runs(monkeypatch)
    assert difftest.run_cases(ws, 0)["did"]["cases"]["run"] == N_CASES            # a round reads no answer there
    runs.clear()
    assert verify_harness(ws)["did"]["cases"] == {"run": N_CASES, "kept": 0} and len(runs) == 2 * N_CASES
    runs.clear()
    assert verify_harness(ws)["did"]["cases"] == {"run": 0, "kept": N_CASES} and runs == []
    assert difftest.run_cases(ws, 1)["did"]["cases"]["kept"] == N_CASES and runs == []


def test_bytes_that_are_not_utf8_are_kept_and_compared_byte_for_byte(ws, monkeypatch):
    setup(ws, **NO_CORPUS)
    write_json(difftest.dt_dir(ws) / "cases" / "bad.json", {"id": "bad", "stdin": {"hex": "61ff80"}})
    assert verify_harness(ws)["ok"]
    runs = _old_runs(monkeypatch)
    assert difftest.run_cases(ws, 0)["matched"] == N_CASES + 1 and runs == []     # the bytes came back as they were
    write_exe(ws.target / "bin" / "new", LOSSY)
    d = difftest.run_cases(ws, 1)
    assert runs == ["bad", "bad"] and [m["id"] for m in d["mismatches"]] == ["bad"]
    assert d["mismatches"][0]["expected"]["stdout"] == "in:a\\xff\\x80"
