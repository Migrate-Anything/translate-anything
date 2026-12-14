"""Compare directory contents and complete stdout, constrain file reads to the case, and respect tests.jobs."""

import stat

from tak.testing.acceptance import run as accrun
from tak.testing.diff import corpus


def prog(tmp_path, name, body):
    p = tmp_path / name
    p.write_text("#!/bin/sh\n" + body)
    p.chmod(p.stat().st_mode | stat.S_IXUSR)
    return p


def case(**judge):
    return {"id": "k", "kind": "cli", "args": [], "judge": {"mode": "exact", **judge}}


def test_a_folder_the_case_writes_is_compared_by_its_files(ws, tmp_path):
    c = case(compare=["stdout", "exit_code", "files"], expect_files=["out/"])
    a = accrun.execute(ws, c, "source", {}, exe=prog(tmp_path, "a", "mkdir out; echo one > out/x\n"))
    b = accrun.execute(ws, c, "source", {}, exe=prog(tmp_path, "b", "mkdir out; echo two > out/x\n"))
    assert a["files"]["out/"] == "=== x ===\none\n\n" and accrun.grade(c, a, b)["status"] == "fail"


def test_a_path_out_of_the_case_folder_is_refused_and_never_read(ws, tmp_path):
    c = case(expect_files=["/etc/hostname", "../x"])
    from tak.testing.acceptance import checks
    assert any("relative paths in the case's folder" in p for p in checks.validate_case(ws, {**c, "task": "t"}))
    out = accrun.execute(ws, c, "source", {}, exe=prog(tmp_path, "a", "echo hi\n"))
    assert out["files"] == {"/etc/hostname": None, "../x": None}


def test_an_exact_case_compares_the_whole_stdout(ws, tmp_path):
    c = case(compare=["stdout", "exit_code"])
    tail = "x" * (accrun.MAX_OUT + 10)
    a = accrun.execute(ws, c, "source", {}, exe=prog(tmp_path, "a", f"echo head-a; printf '{tail}'\n"))
    b = accrun.execute(ws, c, "source", {}, exe=prog(tmp_path, "b", f"echo head-b; printf '{tail}'\n"))
    assert a["stdout"] == b["stdout"]                                  # the kept tails are the same
    g = accrun.grade(c, a, b)
    assert g["status"] == "fail" and "before its last" in g["reason"]   # A difference outside the stored tail still fails.
    assert accrun.grade(c, a, a)["status"] == "pass"
    old = {k: v for k, v in a.items() if k != "stdout_h"}               # a record of an older tak: its tail
    assert accrun.grade(c, old, b)["status"] == "pass"


def test_the_corpus_runs_as_many_jobs_as_the_config_says(ws, monkeypatch):
    monkeypatch.delenv("TAK_CORPUS_JOBS", raising=False)
    ws.config.setdefault("tests", {})["jobs"] = 3
    assert corpus.jobs(ws) == 3
    monkeypatch.setenv("TAK_CORPUS_JOBS", "2")
    assert corpus.jobs(ws) == 2 and corpus.jobs() == 2
