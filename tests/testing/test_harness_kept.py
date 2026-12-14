"""`tak verify harness` asks the old program only what changed, and looks at what needs no run first.

Without it, each check ran every case and the whole corpus on the old code again, even when nothing had changed, or
only keys of the target side, one `normalize` rule or one param of one corpus entry: in one run (a small Python tool
to Rust) that was most of the run's time, 14 checks, 10 of them after a change that needed little or none of it. One ran
long before it said that a file path in config.json did not exist.

What is kept: per hand-written case, what it gave (difftest.rows_path); per corpus run, what the old program
answered, raw, by what was run (corpus.raw_path). Both stand while the old side is the same (difftest.side_key).
"""

import gzip
import json
import os
import stat

import pytest
from helpers.flow import write_exe
from testing.test_corpus import SPEC, setup

from tak.core.util import read_json, write_json
from tak.testing.diff import corpus, difftest
from tak.testing.diff.harnesscheck import verify_harness

N_CASES = 5


def _old_runs(monkeypatch) -> list[str]:
    """The runs of the old program (not of a stand-in, not of the new one), as they come: a case's id, or "corpus"."""
    runs, real = [], difftest.exec_case

    def counting(prog, c, env, *a):
        if prog.name in ("old", "oldf", "old2"):
            runs.append(c.get("id", "corpus"))
        return real(prog, c, env, *a)
    monkeypatch.setattr(difftest, "exec_case", counting)
    return runs


def _cfg(ws, **change) -> dict:
    """config.json with `change` written into it."""
    p = difftest.dt_dir(ws) / "config.json"
    cfg = {**read_json(p), **change}
    write_json(p, cfg)
    return cfg


def _entry(ws, **change) -> None:
    """The first corpus entry with `change` written into it."""
    es = read_json(difftest.dt_dir(ws) / "config.json")["corpus"]
    _cfg(ws, corpus=[{**es[0], **change}, *es[1:]])


def _outs(ws, eid: str) -> dict[str, dict]:
    with gzip.open(corpus.outputs_path(ws, eid), "rt") as f:
        return {o["id"]: o["out"] for o in map(json.loads, f)}


def _said(ws) -> tuple:
    """What a check leaves behind, but for its times: the corpus record, every kept answer, the source check."""
    drop = ("at", "seconds")
    rec = {k: v for k, v in read_json(corpus.expected_path(ws)).items() if k not in drop}
    chk = {k: v for k, v in read_json(difftest.check_path(ws)).items() if k not in drop}
    return rec, {e["id"]: _outs(ws, e["id"]) for e in corpus.entries(difftest.config(ws))}, chk


# ---------------------------------------------------------------- nothing changed, or nothing the old code reads
def test_a_check_with_nothing_changed_asks_the_old_program_nothing(ws, monkeypatch):
    setup(ws, corpus_cfg=SPEC)
    runs = _old_runs(monkeypatch)
    r = verify_harness(ws)
    assert r["ok"] and r["did"]["cases"] == {"run": N_CASES, "kept": 0}
    planned = read_json(corpus.expected_path(ws))["planned"]
    assert r["did"]["corpus"] == {"run": planned, "kept": 0, "cut": 0} and len(runs) == 2 * (N_CASES + planned)
    assert set(r["did"]["seconds"]) >= {"copy", "cases", "corpus"}
    stamp = read_json(corpus.expected_path(ws))["at"]
    runs.clear()
    r = verify_harness(ws)
    assert r["ok"] and runs == []
    assert r["did"]["cases"] == {"run": 0, "kept": N_CASES} and r["did"]["corpus"]["run"] == 0
    assert read_json(corpus.expected_path(ws))["at"] == stamp               # not written again


def test_a_case_written_again_is_the_one_case_run(ws, monkeypatch):
    setup(ws, corpus_cfg=SPEC)
    assert verify_harness(ws)["ok"]
    runs = _old_runs(monkeypatch)
    write_json(difftest.dt_dir(ws) / "cases" / "c2.json", {"id": "c2", "stdin": "another line\n"})
    write_json(difftest.dt_dir(ws) / "cases" / "c9.json", {"id": "c9", "stdin": "a new case\n"})
    r = verify_harness(ws)
    assert r["ok"] and sorted(runs) == ["c2", "c2", "c9", "c9"]      # two at once: in any order
    assert r["did"]["cases"] == {"run": 2, "kept": N_CASES - 1}
    (difftest.dt_dir(ws) / "cases" / "c9.json").unlink()                    # a case taken out leaves no row behind
    assert verify_harness(ws)["ok"] and '"id": "c9"' not in difftest.rows_path(ws).read_text()


def test_a_change_of_the_target_side_alone_runs_nothing_on_the_old_code(ws, monkeypatch):
    """The target side's builder corrected the path of its own driver and the corpus was recorded again."""
    setup(ws, corpus_cfg=SPEC)
    src, t1, t2 = difftest.dt_dir(ws) / "driver" / "dump.sh", ws.target / "drv" / "one.sh", ws.target / "drv" / "two.sh"
    for f in (src, t1, t2, ws.target / "bin" / "new2"):
        write_exe(f, "#!/bin/sh\nprintf 'in:'\ncat\n")
    progs = {"p": {"source": "tools/old", "target": "bin/new", "driver": {"source": [str(src)], "target": [str(t1)]}}}
    _cfg(ws, programs=progs)
    assert verify_harness(ws)["ok"]
    runs = _old_runs(monkeypatch)
    progs["p"] |= {"target": "bin/new2", "driver": {"source": [str(src)], "target": [str(t2)]},
                   "no_errors_reason": "it reads any text"}
    cfg = _cfg(ws, programs=progs, target_build="true")
    r = verify_harness(ws)
    assert r["ok"] and runs == [] and corpus.recorded(ws, cfg)
    t2.write_text("#!/bin/sh\nprintf 'in:'\ncat -\n")                        # the target driver's code: no old answer
    assert verify_harness(ws)["ok"] and runs == []


# ---------------------------------------------------------------- the corpus: judged again, run only what is new
def test_a_rule_or_a_compared_field_changed_is_judged_again_from_the_kept_answers(ws, monkeypatch):
    setup(ws, corpus_cfg=SPEC, stub_server={"env": {"SERVICE_URL": "http://127.0.0.1:{port}/v1"}})
    (difftest.dt_dir(ws) / "stubs").mkdir()
    assert verify_harness(ws)["ok"]
    before = _outs(ws, "samples")
    assert any("hello" in o["stdout"] for o in before.values())
    runs = _old_runs(monkeypatch)
    _entry(ws, normalize=[["hello", "HELLO", "a greeting that changes from run to run"]])
    r = verify_harness(ws)
    assert r["ok"] and runs == [] and r["did"]["corpus"] == {"run": 0, "kept": len(before), "cut": 0}
    after = _outs(ws, "samples")
    assert set(after) == set(before) and not any("hello" in o["stdout"] for o in after.values())
    assert any("HELLO" in o["stdout"] for o in after.values())
    _entry(ws, compare=["stdout", "stderr", "exit_code"])
    assert verify_harness(ws)["ok"] and runs == []
    assert all(set(o) == {"stdout", "stderr", "exit_code"} for o in _outs(ws, "samples").values())


def test_a_new_entry_input_or_option_runs_its_own_runs(ws, monkeypatch):
    setup(ws, corpus_cfg=[{**SPEC[0], "inputs": {"glob": "samples/a.txt"}}])
    assert verify_harness(ws)["ok"]
    n = read_json(corpus.expected_path(ws))["planned"]
    runs = _old_runs(monkeypatch)

    def check() -> dict:
        runs.clear()
        r = verify_harness(ws)
        assert r["ok"] and set(runs) <= {"corpus"} and len(runs) == 2 * r["did"]["corpus"]["run"]
        return r["did"]["corpus"]
    _entry(ws, inputs={"glob": "samples/*.txt"})                          # one more input file
    got = check()
    both = read_json(corpus.expected_path(ws))["planned"]
    assert both > n and got == {"run": both - n, "kept": n, "cut": 0}
    es = read_json(difftest.dt_dir(ws) / "config.json")["corpus"]
    _cfg(ws, corpus=[*es, {**es[0], "id": "again"}])                      # the same runs under another entry
    assert check() == {"run": 0, "kept": 2 * both, "cut": 0}
    _cfg(ws, corpus=[*es, {**es[0], "id": "again", "args": [["-x"]]}])    # an option set nobody ran
    assert check() == {"run": both // 2, "kept": both, "cut": 0}
    _cfg(ws, corpus=[{**es[0], "params": {"mode": [[], ["-m"]]}}])        # a param: the rows without it are kept
    got = check()
    assert got == {"run": both, "kept": both, "cut": 0}
    _cfg(ws, corpus=[{**es[0], "params": {"mode": [[], ["-m"], ["-n"]]}}])
    assert check() == {"run": both, "kept": 2 * both, "cut": 0}


# ---------------------------------------------------------------- the old side changed: everything again
def _two_programs(ws) -> None:
    write_exe(ws.source / "tools" / "old2", "#!/bin/sh\nprintf 'two:'\ncat\n")
    _cfg(ws, programs={"p": {"source": "tools/old", "target": "bin/new"},
                       "q": {"source": "tools/old2", "target": "bin/new"}})


def _swap_programs(ws) -> None:
    ps = read_json(difftest.dt_dir(ws) / "config.json")["programs"]
    _cfg(ws, programs=dict(reversed(list(ps.items()))))


def _edit_far_driver(ws) -> None:
    (ws.root / "far" / "drv.sh").write_text("#!/bin/sh\necho == options\necho one\n")


@pytest.mark.parametrize("change", [
    lambda ws: (difftest.dt_dir(ws) / "driver" / "dump.sh").write_text("#!/bin/sh\necho == options\necho one\n"),
    _edit_far_driver,                                   # a driver's source file outside .tak/difftest/
    lambda ws: _cfg(ws, source_build="true"),
    lambda ws: os.chmod(difftest.dt_dir(ws) / "twins" / "t" / "run.sh", stat.S_IRUSR | stat.S_IWUSR),
    _swap_programs,                                     # a case that names no program runs the first one
    lambda ws: (ws.source / "tools" / "old").write_text("#!/bin/sh\nprintf 'now:'\ncat\n"),
], ids=["driver", "driver elsewhere", "source_build", "exec bit", "program order", "old code"])
def test_a_change_of_the_old_side_runs_everything_again(ws, monkeypatch, change):
    setup(ws, corpus_cfg=[{**SPEC[0], "program": "p"}])
    _two_programs(ws)
    for f in (difftest.dt_dir(ws) / "driver" / "dump.sh", ws.root / "far" / "drv.sh",
              difftest.dt_dir(ws) / "twins" / "t" / "run.sh", ws.target / "drv.sh"):
        write_exe(f, "#!/bin/sh\necho one\n")
    ps = read_json(difftest.dt_dir(ws) / "config.json")["programs"]
    ps["q"]["driver"] = {"source": [str(ws.root / "far" / "drv.sh")], "target": [str(ws.target / "drv.sh")]}
    cfg = _cfg(ws, programs=ps)
    assert verify_harness(ws)["ok"] and corpus.recorded(ws, cfg)
    planned = read_json(corpus.expected_path(ws))["planned"]
    runs = _old_runs(monkeypatch)
    assert verify_harness(ws)["ok"] and runs == []
    change(ws)
    assert corpus.recorded(ws, difftest.config(ws)) is None
    r = verify_harness(ws)
    assert r["did"]["cases"] == {"run": N_CASES, "kept": 0} and r["did"]["corpus"] == {"run": planned, "kept": 0, "cut": 0}
    assert len(runs) == 2 * (N_CASES + planned)


# ---------------------------------------------------------------- kept or run anew: the same answers
def test_what_is_kept_gives_what_a_fresh_check_gives(ws):
    """The guard of the whole: after a chain of changes, a check that keeps what it can and one that runs everything
    leave the same record, the same answers and the same source check."""
    setup(ws, corpus_cfg=SPEC)
    assert verify_harness(ws)["ok"]
    write_json(difftest.dt_dir(ws) / "cases" / "c1.json", {"id": "c1", "stdin": "changed\n"})
    _entry(ws, normalize=[["wor", "WOR", "a word that changes from run to run"]], args=[[], ["-v"], ["-q"]])
    assert verify_harness(ws)["ok"]
    _entry(ws, compare=["stdout", "stderr", "exit_code"], expect_files=["out.txt"], args=[["-q"], []])
    verify_harness(ws)
    kept = _said(ws)
    difftest.forget_kept(ws)
    corpus.expected_path(ws).unlink()
    difftest.check_path(ws).unlink()
    r = verify_harness(ws)
    assert r["did"]["cases"]["kept"] == 0 and r["did"]["corpus"]["kept"] == 0
    assert _said(ws) == kept


# ---------------------------------------------------------------- the time cap
def test_a_run_cut_by_the_time_cap_stays_cut_until_the_cap_is_raised(ws, monkeypatch):
    setup(ws, corpus_cfg=SPEC)
    real = corpus._pool

    def short(fn, items, seconds, sink=None, ws=None):       # the cap falls after three runs
        out, _ = real(fn, items[:3], seconds, sink=sink, ws=ws)
        return out, len(items) - 3
    monkeypatch.setattr(corpus, "_pool", short)
    verify_harness(ws)
    rec = read_json(corpus.expected_path(ws))
    assert rec["cut_by_time"] == rec["planned"] - 3 == len(rec["cut"]) and rec["cut_by_time"] > 0
    monkeypatch.setattr(corpus, "_pool", real)
    runs = _old_runs(monkeypatch)
    _entry(ws, normalize=[["hello", "HELLO", "a greeting that changes from run to run"]])
    r = verify_harness(ws)                                   # recorded again (the rule), the cut runs not tried
    assert runs == [] and r["did"]["corpus"] == {"run": 0, "kept": 3, "cut": rec["cut_by_time"]}
    assert read_json(corpus.expected_path(ws))["cut"] == rec["cut"]
    _cfg(ws, corpus_budget={"seconds": 600})                 # what the check's error asks for: they run
    r = verify_harness(ws)
    assert r["did"]["corpus"] == {"run": rec["cut_by_time"], "kept": 3, "cut": 0}


# ---------------------------------------------------------------- a recording stopped midway
def test_a_recording_stopped_midway_goes_on_from_the_runs_it_made(ws, monkeypatch):
    """An agent's `timeout 600 tak verify harness` was stopped in the corpus: nothing of 10 minutes was kept."""
    monkeypatch.setenv("TAK_CORPUS_JOBS", "1")              # batches of 8, one run after the other
    setup(ws, corpus_cfg=SPEC)
    real, n = difftest.exec_case, []

    def stopping(prog, c, env, *a):
        if prog.name == "old" and "id" not in c:
            n.append(1)
            if len(n) == 2 * 8 + 3:                          # in the second batch
                raise SystemExit(143)
        return real(prog, c, env, *a)
    monkeypatch.setattr(difftest, "exec_case", stopping)
    with pytest.raises(SystemExit):
        verify_harness(ws)
    assert not corpus.expected_path(ws).exists() and not list(corpus.corpus_dir(ws).rglob("*.tmp"))
    with open(corpus.raw_path(ws), "a") as f:
        f.write('{"k": "0123456789abcdef01234567", "z": "eJyLjg')         # the line being written at the stop
    monkeypatch.setattr(difftest, "exec_case", real)
    r = verify_harness(ws)
    planned = read_json(corpus.expected_path(ws))["planned"]
    assert r["ok"] and r["did"]["corpus"] == {"run": planned - 8, "kept": 8, "cut": 0}
    went_on = _said(ws)
    difftest.forget_kept(ws)
    corpus.expected_path(ws).unlink()
    assert verify_harness(ws)["ok"] and _said(ws) == went_on
    runs = _old_runs(monkeypatch)                            # the store goes on taking lines after the broken one
    _entry(ws, args=[[], ["-v"], ["-z"]])
    r = verify_harness(ws)
    assert r["ok"] and r["did"]["corpus"]["kept"] == planned and len(runs) == 2 * r["did"]["corpus"]["run"] > 0
    runs.clear()
    _entry(ws, args=[["-z"]])
    assert verify_harness(ws)["ok"] and runs == []


# ---------------------------------------------------------------- what needs no run is looked at first
def test_a_path_that_is_not_there_fails_the_check_before_anything_is_built_or_run(ws, monkeypatch):
    """Without it, the check built both sides and ran every case and corpus run before it named a path of
    config.json that was not there."""
    setup(ws, corpus_cfg=SPEC)
    src = difftest.dt_dir(ws) / "driver" / "dump.sh"
    write_exe(src, "#!/bin/sh\necho one\n")
    progs = {"p": {"source": "tools/old", "target": "bin/new",
                   "driver": {"source": [str(src)], "target": ["src/bin/difftest_api.rs"]}}}
    _cfg(ws, programs=progs)
    runs = _old_runs(monkeypatch)
    built = []
    monkeypatch.setattr(difftest, "build", lambda *a, **k: built.append(1))
    r = verify_harness(ws)
    assert r["ok"] is False and r["not_run"] is True and runs == [] and built == []
    why = f"program `p`: driver target file `src/bin/difftest_api.rs` is not there (absolute, or relative to {ws.root})"
    assert r["errors"] == [why]
    monkeypatch.undo()
    write_exe(ws.target / "src" / "bin" / "difftest_api.rs", "fn main() {}\n")
    progs["p"]["driver"]["target"] = [str(ws.target / "src" / "bin" / "difftest_api.rs")]
    _cfg(ws, programs=progs)
    r = verify_harness(ws)
    assert r["ok"] and "not_run" not in r


def test_a_driver_named_inside_the_copy_of_the_old_code_waits_for_the_build(ws):
    """Before the first build tak's copy is not there: a path into it is not called missing before the check ran."""
    setup(ws, corpus_cfg=SPEC)
    write_exe(ws.source / "tools" / "drv.sh", "#!/bin/sh\necho one\n")
    write_exe(ws.target / "drv.sh", "#!/bin/sh\necho one\n")
    _cfg(ws, programs={"p": {"source": "tools/old", "target": "bin/new", "driver": {
        "source": [str(difftest.dt_dir(ws) / "source_copy" / "tools" / "drv.sh")], "target": [str(ws.target / "drv.sh")]}}})
    r = verify_harness(ws)
    assert r["ok"] and "not_run" not in r
