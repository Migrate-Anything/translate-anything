"""A kept suite's target build that leaves out the test files it cannot build.

A test file that uses what the old code hides from its users (members marked internal, reached through a friend
opening) cannot build against the layer; in a test project built as a whole, one such file stops every test. So the
target build leaves it out, and its cases print nothing on the target side.
"""

import stat

from conftest import analysis
from helpers.kept import ROLES, SPLIT_CFG, SUITE, no_results, split_answers

from tak.core.util import write_json
from tak.source.analyze import keptbook
from tak.testing import kepttarget

N, BUILT = 50, 40          # cases c1..c40 are in built files; c41..c50 are in the file the target build left out


def runner(path, printed=BUILT, fail=()):
    """A runner that prints a line for the cases of the files that were built only, and ends with exit 0."""
    lines = [f"echo '{'FAIL' if i in fail else 'ok'} c{i}'" for i in range(1, printed + 1)]
    path.write_text("#!/bin/sh\n" + "\n".join(lines) + "\n")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)


def test_without_a_place_to_say_so_the_left_out_cases_are_a_stopped_command(ws, tmp_path):
    """Before `not_built`: the cases of the file the build left out are read as a command that stopped part way, and
    go to a fixer as "Make it run to its end", every round."""
    runner(tmp_path / "run.sh")
    data = no_results()
    kepttarget.run_on(ws, tmp_path, SPLIT_CFG, split_answers(N), data, "tests")
    [s] = data["stopped"]
    assert (s["ran"], s["of"], s["exit_code"]) == (BUILT, N, 0)
    [it] = kepttarget.fail_items(ws, data, "kept")
    assert it["kind"] == "kept_stopped" and "Make it run to its end" in it["reason"]


WHY = "these tests read the internal members of the old library, which the layer does not give"
NB = {**SPLIT_CFG, "not_built": [{"match": "all:c(4[1-9]|50)", "files": ["tests/HiddenTests.cs"], "why": WHY}]}
LEFT = [f"all:c{i}" for i in range(BUILT + 1, N + 1)]


def test_named_cases_that_did_not_run_are_counted_not_passed_and_sent_to_no_one(ws, tmp_path):
    runner(tmp_path / "run.sh")
    data = no_results()
    kepttarget.run_on(ws, tmp_path, NB, split_answers(N), data, "tests")
    assert (data["total"], data["passed"], data["failures"], data.get("stopped")) == (N, BUILT, [], None)
    [x] = data["not_built"]
    assert (x["suite"], x["entry"], x["ids"], x["files"]) == ("tests", 0, LEFT, ["tests/HiddenTests.cs"])
    assert kepttarget.fail_items(ws, data, "kept") == []
    un = kepttarget.unrun(data, "kept")
    assert set(un) == {f"kept:tests:{i}" for i in LEFT} and "leaves its test file out" in un["kept:tests:all:c41"]


def test_a_command_that_also_stops_part_way_is_still_stopped_for_the_other_cases(ws, tmp_path):
    runner(tmp_path / "run.sh", printed=30)
    data = no_results()
    kepttarget.run_on(ws, tmp_path, NB, split_answers(N), data, "tests")
    [s] = data["stopped"]
    assert s["not_run"] == [f"all:c{i}" for i in range(31, BUILT + 1)] and (s["ran"], s["of"]) == (30, BUILT)
    assert data["not_built"][0]["ids"] == LEFT


def test_a_named_case_that_runs_is_read_as_any_case(ws, tmp_path):
    """The list cannot hide a case that fails for real: one that ran and failed is a failure, one that passed a
    pass."""
    runner(tmp_path / "run.sh", printed=N, fail=(45,))
    data = no_results()
    kepttarget.run_on(ws, tmp_path, NB, split_answers(N), data, "tests")
    assert (data["passed"], [f["id"] for f in data["failures"]], data.get("not_built")) == (N - 1, ["all:c45"], None)


def test_an_expand_case_whose_program_is_not_there_is_not_built(ws, tmp_path):
    (tmp_path / "a.sh").write_text("#!/bin/sh\necho ok\n")
    (tmp_path / "a.sh").chmod(0o755)
    b = {i: {"check": "exit", "cmd": f"./{i}.sh", "files": [f"tests/{i}.cs"], "stdout": "ok\n", "exit_code": 0}
         for i in ("a", "b", "c")}
    (tmp_path / "c.sh").write_text("#!/bin/sh\necho no; exit 1\n")
    (tmp_path / "c.sh").chmod(0o755)
    cfg = {"cases": [{"id": i, "cmd": f"./{i}.sh", "check": "exit", "files": [f"tests/{i}.cs"]} for i in "abc"],
           "not_built": [{"cases": ["b", "c"], "why": WHY}]}
    data = no_results()
    kepttarget.run_on(ws, tmp_path, cfg, b, data, "tests")
    assert data["passed"] == 1 and data["not_built"][0]["ids"] == ["b"]      # b.sh is not there: exit 127
    assert [f["id"] for f in data["failures"]] == ["c"]                       # c ran and failed: a failure


def test_the_shape_of_not_built(ws):
    base_ = split_answers(N)
    ok = [{"cases": ["all:c41"], "why": WHY}]
    assert kepttarget.not_built_problems(ok, base_) == []
    assert kepttarget.not_built_problems(None, base_) == []
    assert "must be a list" in kepttarget.not_built_problems({"cases": []}, base_)[0]
    assert "one of them" in kepttarget.not_built_problems([{"why": WHY}], base_)[0]
    assert "one of them" in kepttarget.not_built_problems([{"cases": ["all:c1"], "match": "x", "why": WHY}], base_)[0]
    assert '"why"' in kepttarget.not_built_problems([{"cases": ["all:c41"], "why": "hidden"}], base_)[0]
    assert "names no case" in kepttarget.not_built_problems([{"match": "c41", "why": WHY}], base_)[0]   # a fullmatch
    assert kepttarget.not_built_problems([{"match": "c41", "why": WHY}], None) == []      # no baseline yet: shape only
    assert kepttarget.not_built_ids({"not_built": [{"cases": ["gone"], "why": WHY}, "bad"]}, base_) == {}   # harmless


def test_the_target_half_takes_not_built_and_nothing_else_new(ws):
    analysis(ws, ROLES, [SUITE])
    write_json(keptbook.baseline_path(ws, SUITE), {"cases": split_answers(N)})
    write_json(keptbook.target_path(ws, SUITE), {"target_build": "true", "not_built": NB["not_built"]})
    assert kepttarget.target_problems(ws, SUITE) == []
    write_json(keptbook.target_path(ws, SUITE), {"target_build": "true", "skip": []})
    assert "does not belong here" in kepttarget.target_problems(ws, SUITE)[0]


def test_cases_whose_test_files_were_not_built_are_a_warning_at_the_loops_end(ws):
    from tak.phases.measure import step_testfix as nt
    from tak.run import trust
    nt.kept_not_built_warning(ws, 1, N, N)
    [x] = [x for x in trust.lines(ws) if x.get("kind") == "kept.not_built"]
    assert "50 of 50 kept-suite cases (every case of the kept suites)" in x["errors"][0]
