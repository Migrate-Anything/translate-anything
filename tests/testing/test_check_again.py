"""A round's failing cases run once more in a job (`tak check again <r>`), never inside `tak next`.

`tak next` runs in the driver's shell, which stops a command after 10 minutes and keeps nothing of it. Asking the old
code again about 54 cases once took 12 minutes there, and was lost and started over four times. So `tak next` only
lists what to run (tak/testing/recheck.py `pending`, tak/testing/ledger.py `noise_pending`), the job runs it, and what
the job learns is written as it comes: a job, or a `tak verify harness`, stopped midway goes on from where it stopped.
"""

import pytest
from helpers.flow import tak
from helpers.kept import SUITE, config
from testing.test_corpus import setup
from testing.test_kept_answers import to_baseline

from tak.core.util import read_json
from tak.source.analyze import keptbook
from tak.testing import kept
from tak.testing.diff import difftest
from tak.testing.diff.harnesscheck import verify_harness


def diff_items(n):
    return [{"key": f"diff:c{i}", "kind": "difftest", "src_h": f"h{i}"} for i in range(n)]


def test_a_split_command_runs_once_for_all_its_failing_cases(ws, tmp_path):
    mode, count = tmp_path / "mode", tmp_path / "count"
    mode.write_text("ok a\nok b\n")
    split = {"id": "sp", "cmd": f"echo run >> {count}; cat {mode}", "regex": r"^(?P<status>ok|FAILED) (?P<id>\S+)",
             "pass": "ok", "files": ["tests/test_eval.c"]}
    to_baseline(ws, {**config(), "split": [split]})
    assert tak("kept", "baseline", "tests", "--ws", str(ws.root)) == 0
    assert {"sp:a", "sp:b"} <= set(read_json(keptbook.baseline_path(ws, SUITE))["cases"])
    mode.write_text("FAILED a\nFAILED b\n")                 # the old code now fails both
    count.write_text("")
    seen = []
    keys = [f"kept:{keptbook.sid(SUITE)}:sp:a", f"kept:{keptbook.sid(SUITE)}:sp:b"]
    out = kept.source_recheck(ws, [{"key": k, "kind": "kept"} for k in keys], seen=lambda k, v: seen.append(k))
    assert count.read_text().count("run") == 1 and sorted(seen) == keys and all(out[k] for k in keys)


# ---------------------------------------------------------------- the source check goes on from where it stopped
def _source_runs(monkeypatch, stop_at=None):
    """The runs of the old program (not of a stand-in), by case id; the check is stopped at run `stop_at`. One case
    at a time: which runs came before the stop is then the cases' order (tests/testing/test_harness_jobs.py stops
    a check that runs several at once)."""
    monkeypatch.setenv("TAK_CORPUS_JOBS", "1")
    runs, real = [], difftest.exec_case

    def counting(prog, c, env, *a):
        if prog.name == "old":
            runs.append(c["id"])
            if stop_at and len(runs) == stop_at:
                raise SystemExit(143)
        return real(prog, c, env, *a)
    monkeypatch.setattr(difftest, "exec_case", counting)
    return runs


def test_a_source_check_stopped_midway_goes_on_from_where_it_stopped(ws, monkeypatch):
    setup(ws, corpus_cfg=[], corpus_none_reason="cases only here")
    difftest.build(ws)
    _source_runs(monkeypatch, stop_at=5)                    # c0 and c1 done (two runs each), c2 cut
    with pytest.raises(SystemExit):
        difftest.source_check(ws)
    assert difftest.rows_path(ws).exists()
    assert difftest.rows_path(ws) not in difftest.glue_files(ws)[0]       # tak's file, not the harness's
    runs = _source_runs(monkeypatch)
    assert difftest.source_check(ws)[0] == []
    assert runs == ["c2", "c2", "c3", "c3", "c4", "c4"]
    runs = _source_runs(monkeypatch)                        # a check that ended keeps its rows: the next runs no case
    verify_harness(ws)
    assert runs == [] and difftest.rows_path(ws) not in difftest.glue_files(ws)[0]


def test_a_source_side_file_changed_since_the_stop_runs_every_case_again(ws, monkeypatch):
    setup(ws, corpus_cfg=[], corpus_none_reason="cases only here")
    difftest.build(ws)
    _source_runs(monkeypatch, stop_at=5)
    with pytest.raises(SystemExit):
        difftest.source_check(ws)
    (difftest.dt_dir(ws) / "helper.sh").write_text("#!/bin/sh\n")    # the harness-builder fixed a script meanwhile
    runs = _source_runs(monkeypatch)
    difftest.source_check(ws)
    assert sorted(set(runs)) == ["c0", "c1", "c2", "c3", "c4"] and len(runs) == 10
