"""Represent a stopped split command as one failure; do not create failures for each unrun case.
A shell-script runner emits case results and can stop partway through."""

import stat

from helpers.kept import SPLIT_CFG, no_results, split_answers

from tak.testing import kepttarget

N = 50


def runner(path, die_after=None, fail=()):
    """A runner of N cases: `ok cI` (or `FAIL cI`) per case; with `die_after`, it panics after that many cases."""
    lines = []
    for i in range(1, N + 1):
        if die_after is not None and i > die_after:
            lines.append("echo 'thread main panicked at src/whitespace.rs:42:9: index out of bounds' >&2; exit 101")
            break
        lines.append(f"echo '{'FAIL' if i in fail else 'ok'} c{i}'")
    path.write_text("#!/bin/sh\n" + "\n".join(lines) + "\n")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)


def test_a_runner_that_dies_part_way_is_one_failure_and_its_unrun_cases_are_none(ws, tmp_path):
    runner(tmp_path / "run.sh", die_after=3)
    data = no_results()
    kepttarget.run_on(ws, tmp_path, SPLIT_CFG, split_answers(N), data, "tests")
    assert (data["total"], data["passed"], data["failures"]) == (N, 3, [])     # the counts keep their meaning
    [s] = data["stopped"]
    assert (s["case"], s["ran"], s["of"], s["exit_code"], len(s["not_run"])) == ("all", 3, N, 101, N - 3)
    assert "panicked at src/whitespace.rs:42:9" in s["tail"]
    items = kepttarget.fail_items(ws, data, "kept")
    assert [(it["key"], it["kind"], it["not_run"]) for it in items] == [("kept:tests:all", "kept_stopped", N - 3)]
    assert items[0]["examples"] == ["all:c4", "all:c5", "all:c6", "all:c7", "all:c8"]    # the first it did not reach
    unrun = kepttarget.unrun(data, "kept")
    assert len(unrun) == N - 3 and "kept:tests:all:c4" in unrun and "kept:tests:all:c3" not in unrun
    data["stopped"].append({**s, "group": "callers", "not_run": ["all:c50"]})     # the same command, another group
    assert [(it["key"], it["not_run"]) for it in kepttarget.fail_items(ws, data, "kept")] == [("kept:tests:all", N - 2)]


def test_a_runner_that_runs_to_its_end_gives_its_failures_as_before(ws, tmp_path):
    """Nothing changes for a runner that runs every case: its failing cases are failures, no `stopped`."""
    runner(tmp_path / "run.sh", fail=(5,))
    data = no_results()
    kepttarget.run_on(ws, tmp_path, SPLIT_CFG, split_answers(N), data, "tests")
    assert (data["passed"], [f["id"] for f in data["failures"]], data.get("stopped")) == (N - 1, ["all:c5"], None)
    [it] = kepttarget.fail_items(ws, data, "kept")
    assert it["kind"] == "kept"
