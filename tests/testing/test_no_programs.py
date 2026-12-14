"""A difftest config that names no program (`"programs": null`, or none at all) is read as one with no program by
every step that reads it (difftest.programs), and a case with no program to run is an unknown program, not a crash."""

import pytest
from helpers.flow import write

from tak.core.util import write_json
from tak.phases import table
from tak.phases.finish import matcheck
from tak.testing import acceptance, deliver
from tak.testing.diff import difftest

NULL = {"source_build": "", "target_build": "", "programs": None}


def harness(ws, cfg: dict) -> None:
    write_json(difftest.config_path(ws), cfg)
    write_json(difftest.dt_dir(ws) / "cases" / "x.json", {"id": "x", "args": []})


def test_a_config_with_programs_null_builds_and_runs_as_one_with_no_program(ws):
    harness(ws, NULL)
    built = difftest.build(ws, ("source",))
    assert built["ok"] and built["missing"] == [], built
    assert difftest.source_check(ws) == ([], [])                       # no case has a program: none is asked
    assert difftest.source_recheck(ws, [{"key": "diff:x"}]) == {"diff:x": None}
    r = difftest.run_cases(ws, 0)
    assert r["mismatches"] == [{"id": "x", "field": "config", "detail": "unknown program None"}], r
    assert matcheck.programs(ws) == {} and acceptance.base.read_programs(ws) == {}


def test_a_cli_case_with_no_program_to_run_ends_as_one_that_could_not_start(ws):
    """An acceptance case with no "program" runs the config's first; with no program at all it is a run that could
    not start, as a case that names a program the config does not have."""
    write(ws, "bin/x", "#!/bin/sh\n")
    for cfg in ({"programs": {}}, NULL):
        write_json(difftest.config_path(ws), cfg)
        out = acceptance.run.execute(ws, {"id": "a", "kind": "cli", "args": []}, "target", {})
        assert out["exit_code"] == "exec_error", out
    write_json(difftest.config_path(ws), {"programs": {"p": {"source": "x", "target": "bin/x"}}})
    named = acceptance.run.execute(ws, {"id": "a", "kind": "cli", "args": [], "program": "q"}, "target", {})
    assert named["exit_code"] == "exec_error"


@pytest.mark.parametrize("which", ["config", "case"])
@pytest.mark.parametrize("text, said", [("{cut", "is not JSON: "), ("[1]", "must hold one JSON object")])
def test_a_harness_file_that_does_not_read_as_an_object_fails_the_harness_receipt(ws, which, text, said):
    """config.json and each case file are objects to every reader. A list raised in the first `.get` of the shape
    check; a file cut short raised in the reader: `tak verify harness` ended with no receipt either way."""
    harness(ws, {"source_build": "", "target_build": "", "programs": {}})
    p = difftest.config_path(ws) if which == "config" else difftest.dt_dir(ws) / "cases" / "x.json"
    p.write_text(text)
    r = table.verify_cli(ws, "harness", "source", [])
    assert not r["ok"] and r["errors"][0].startswith(f"{p} {said}") and len(r["errors"]) == 1, r
    assert ws.receipt("tests", "difftest.source")["errors"] == r["errors"]


FORM = '{"source": "<a path relative to the copy>", "target": "<a path relative to the target>"}'
WRONG = {
    "a list": ([{"name": "calc"}], f'"programs" must be an object of programs by name: {{"<name>": {FORM}}}'),
    "a path for a program": ({"calc": "bin/calc", "dump": {"source": "bin/dump"}},
                             f"program `calc` must be an object ({FORM})"),
    "a list for a path": ({"p": {"source": ["x"]}}, 'program `p`: "source" must be a path (a text)'),
}


@pytest.mark.parametrize("how", sorted(WRONG))
def test_programs_of_another_shape_is_one_error_of_the_harness_and_no_reader_stops_on_it(ws, how):
    """A kept suite's `programs` is a list, so a builder writes one here too; or it gives a program its path alone.
    Every reader called `.items()` or `.get` on what it found: the harness's check ended with no receipt, and so did
    the build, `tak own`, the materials inventory and the delivery. Now the check says it, first and alone, and
    every reader takes the config as one with no program until it is mended. No program at all, not the ones that
    read: with one entry left out, a case that names no program would run the next one, and compare the wrong program."""
    progs, said = WRONG[how]
    harness(ws, {"source_build": "", "target_build": "", "programs": progs})
    cfg = difftest.config(ws)
    assert difftest.programs_problems(cfg) == [said] and difftest.programs(cfg) == {}
    r = table.verify_cli(ws, "harness", "source", [])
    assert not r["ok"] and r["errors"] == [said], r
    built = difftest.build(ws, ("source",))
    assert built["ok"] and built["missing"] == [], built
    assert difftest.measure_owner(ws, "bin/x") is None and difftest.glue_files(ws) is not None
    assert matcheck.programs(ws) == {} and acceptance.base.read_programs(ws) == {}
    assert deliver.place.measure_files(ws) == {}
    assert difftest.run_cases(ws, 0)["mismatches"] == [{"id": "x", "field": "config", "detail": "unknown program None"}]


def test_a_config_with_no_program_or_an_empty_table_has_no_shape_problem():
    for progs in (None, {}, []):
        assert difftest.programs_problems({"programs": progs}) == [] and difftest.programs({"programs": progs}) == {}
    assert difftest.programs_problems({}) == [] == difftest.programs_problems([1])
    good = {"p": {"source": "bin/p", "target": "bin/q", "driver": {"source": "d.c"}}, "q": {"source": "bin/q"}}
    assert difftest.programs_problems({"programs": good}) == [] and difftest.programs({"programs": good}) == good
