"""Measure uncalled API entries and untested error behavior; send findings back once and report remaining gaps."""


from helpers.acceptance import plan_calc
from helpers.flow import plan, tak, verify_harness, write_exe

from tak.core.util import read_json, write_json
from tak.phases.measure import step_measure
from tak.phases.table import brief
from tak.run import trust
from tak.testing import acceptance
from tak.testing.diff import difftest, reach

OLD = "#!/bin/sh\nprintf 'in:'\ncat\n"
# the target's driver: each run says which function of the library it called (the "coverage tool")
DUMP = "#!/bin/sh\n[ -n \"$COVDIR\" ] && echo 'calc/src/eval.rs eval_bytes 1' >> \"$COVDIR/hits.$$\"\nprintf 'in:'\ncat\n"
FAILS = "#!/bin/sh\nprintf 'bad input\\n'\nexit 2\n"
REPORT = "cat {reach_dir}/hits.* 2>/dev/null; echo 'calc/src/eval.rs eval_text 0'; echo 'calc/src/eval.rs eval_bytes 0'"
READER = {"regex": r"^(?P<file>\S+) (?P<name>\w+) (?P<hits>\d+)$"}
API = [{"source": "eval", "target": "eval_text", "file": "calc/src/eval.rs"},
       {"source": "eval", "target": "eval_bytes", "file": "calc/src/eval.rs"}]


def _measured(ws) -> dict:
    """tak's own measures of the measure, as the hand-in check of the agent that builds it runs them
    (tak/phases/measure/measure.py `measured`): {a finding's name: the finding}."""
    from tak.phases.measure import measure
    fs, off = measure.measured(ws)
    assert not off, off
    return {f.id: f for f in fs}


def library(ws, api=API):
    """A library whose plan maps one source function `eval` to two target entries."""
    plan_calc(ws)
    from helpers.flow import FILES
    plan(ws, "Evaluator", {"target_module": FILES["Evaluator"][0], "owned_files": FILES["Evaluator"], "api": api})
    write_json(acceptance.base.features_path(ws), {"kind": "library", "reason": "x", "modules": ["Evaluator"],
                                                   "api_features_none_reason": "a test of the difftest"})


def harness(ws, reach_cfg=None, old_fails=False, **extra):
    write_exe(ws.source / "tools" / "old", OLD)
    write_exe(ws.source / "tools" / "fails", FAILS)
    write_exe(ws.target / "bin" / "new", OLD)
    write_exe(ws.target / "bin" / "dump", DUMP)
    (ws.source / "inputs").mkdir(exist_ok=True)
    (ws.source / "inputs" / "a.txt").write_text("1+2\n")
    progs = {"p": {"source": "tools/old", "target": "bin/new"},
             "dump": {"source": "tools/fails" if old_fails else "tools/old", "target": "bin/dump", "api_dump": True,
                      "target_files": [], "driver": {"source": ["target/bin/dump"], "target": ["target/bin/dump"]}}}
    entries = [{"id": "dump", "program": "dump", "inputs": {"glob": "inputs/*.txt"}, "variants": False,
                "variants_off_reason": "test"}]
    cfg = {"source_build": "", "target_build": "", "programs": progs, "corpus": entries, **extra}
    if reach_cfg is not None:
        cfg["reach"] = reach_cfg
    write_json(difftest.dt_dir(ws) / "config.json", cfg)
    for i in range(5):
        write_json(difftest.dt_dir(ws) / "cases" / f"c{i}.json", {"id": f"c{i}", "program": "p", "stdin": f"x{i}\n"})
    write_json(difftest.dt_dir(ws) / "cases" / "bad.json", {"id": "bad", "program": "p", "args": [], "stdin": "",
                                                            "compare": ["stdout", "exit_code"]})


REACH = {"build": "true", "env": {"COVDIR": "{reach_dir}"}, "report": REPORT, "reader": READER}


def test_a_library_says_how_its_runs_are_measured(ws):
    library(ws)
    harness(ws)
    errs = verify_harness(ws)["errors"]
    assert any('"reach"' in e and "reach_none_reason" in e for e in errs), errs
    harness(ws, {"build": "true", "report": "", "reader": {"regex": "(?P<file>x)"}})
    errs = verify_harness(ws)["errors"]
    assert any("reach.report: a command" in e for e in errs) and any("named groups file, hits" in e for e in errs)
    harness(ws, REACH, not_called={"nope": "why"})
    assert any("not_called `nope` is not the target name" in e for e in verify_harness(ws)["errors"])
    harness(ws, REACH)
    r = verify_harness(ws)
    assert r["ok"], r["errors"]
    b = brief(ws, "tests", "difftest.source")          # the source side's builder adds the call first
    assert "`eval` -> `eval_text`, `eval_bytes`" in b and "prints its KIND" in b
    assert "`eval` -> `eval_text`, `eval_bytes`" in brief(ws, "tests", "difftest.harness")   # then the target side's


def test_an_entry_no_run_calls_is_said_once_to_the_measures_builder_then_a_warning(ws, capsys):
    from tak.run import scratch
    library(ws)
    harness(ws, REACH)
    assert verify_harness(ws)["ok"]                                  # the old code's answers recorded
    fs = _measured(ws)                                               # a library: its runs are measured with coverage
    rec = read_json(reach.path(ws))
    assert rec["reach"]["reached"] == ["eval_bytes"] and [u["target"] for u in rec["reach"]["unreached"]] == ["eval_text"]
    assert fs["not reached: eval_text"].kind == "tests.entry_unreached" and "eval_text" in fs["not reached: eval_text"].text
    # the agent that builds the measure hands in: said once, by its check, while it is in its session
    d = scratch.start(ws, "tests", "master")
    (d / "left.md").write_text("- every part I left: the test file is not translated yet\n")
    capsys.readouterr()
    assert tak("verify", "master", "tests", "--ws", str(ws.root)) == 1
    out = capsys.readouterr().out
    assert "[measure.found]" in out and "not reached: eval_text" in out and "This is the one time" in out
    with open(d / "left.md", "a") as fh:
        fh.write("- not reached: eval_text: only the bytes form takes the corpus\n")
    assert tak("verify", "master", "tests", "--ws", str(ws.root)) == 0       # found again: advice, never a failure
    assert "not reached: eval_text" in [f["id"] for f in ws.receipt("tests", "master")["found"]]
    step_measure._end(ws)                                              # still so: a warning line with its words
    w = [x for x in trust.lines(ws) if x.get("kind") == "tests.entry_unreached"]
    assert w and "eval_text" in w[0]["errors"][0]
    assert "said once to the agent that builds the measure" in w[0]["next"] and "only the bytes form" in w[0]["next"]
    assert "never reached: `eval_text`" in "\n".join(reach.section(ws))


def test_an_answer_or_a_call_clears_it_and_a_report_that_sees_nothing_is_broken(ws):
    library(ws)
    harness(ws, REACH, not_called={"eval_text": "only the bytes form takes the corpus"})
    assert verify_harness(ws)["ok"]
    reach.measure(ws)
    r = read_json(reach.path(ws))["reach"]
    assert r["unreached"] == [] and r["answered"] == {"eval_text": "only the bytes form takes the corpus"}
    assert reach.REACH not in reach.findings(ws)
    harness(ws, {**REACH, "env": {}})                               # the runs write no hits: nothing is seen
    reach.measure(ws)
    r = read_json(reach.path(ws))["reach"]
    assert "none of them run" in r["broken"] and "unreached" not in r
    assert "the coverage command" in reach.findings(ws)[reach.REACH]   # never read as "all reached"
    harness(ws, REACH, target_build="false")                        # the target does not build: not the harness's
    reach.measure(ws)
    assert "does not build" in read_json(reach.path(ws))["reach"]["not_run"] and reach.REACH not in reach.findings(ws)


def test_a_program_the_old_code_never_fails_on(ws):
    """The error side: counted when the harness is verified; a program with no failing run goes back."""
    library(ws)
    harness(ws, reach_none_reason="a test of the error side")
    assert verify_harness(ws)["ok"]
    reach.measure(ws)
    es = read_json(reach.path(ws))["errors"]
    assert es["dump"] == {"runs": 1, "fails": 0} and es["p"]["fails"] == 0 and es["p"]["runs"] == 6
    f = reach.findings(ws)
    assert {"dump", "p"} <= set(f) and "never compared" in f["dump"]["the old code never fails"]
    harness(ws, reach_none_reason="x", old_fails=True)               # the old driver fails on every input
    assert verify_harness(ws)["ok"]
    reach.measure(ws)
    assert read_json(reach.path(ws))["errors"]["dump"]["fails"] == 1 and "dump" not in reach.findings(ws)
    progs = difftest.config(ws)["programs"]
    progs["p"]["no_errors_reason"] = "it echoes any input"
    write_json(difftest.dt_dir(ws) / "config.json", {**difftest.config(ws), "programs": progs})
    reach.measure(ws)
    assert set(reach.findings(ws)) <= {reach.DIRECT}
    assert "| `p` | 6 | 0 (none can: it echoes any input) |" in reach.section(ws)


def test_a_cli_repo_has_no_coverage_job(ws):
    """No library: no "reach" asked, no coverage run; the error side is read from files."""
    plan_calc(ws)
    harness(ws, old_fails=True)
    progs = difftest.config(ws)["programs"]
    progs["dump"]["api_dump"] = False
    progs["p"]["no_errors_reason"] = "test"
    write_json(difftest.dt_dir(ws) / "config.json", {**difftest.config(ws), "programs": progs})
    assert reach.config_problems(ws, difftest.config(ws)) == [] and not reach.wanted(ws)
    assert verify_harness(ws)["ok"]
    assert _measured(ws) == {} and read_json(reach.path(ws))["errors"]["dump"]["fails"] == 1
    assert "reach" not in read_json(reach.path(ws))


def test_lines_are_put_on_functions_by_the_symbols_table(ws, monkeypatch):
    """A report of lines (Go's covdata textfmt, lcov): a row is reached when a line inside its function ran; a file
    the report does not list, or a row that is no function, is not measured."""
    from tak.testing.target import symbols

    class Defs:
        def __init__(self, ws):
            pass

        def items(self, f, target, kind=None):
            return {"eval_text": [{"line": 10, "end_line": 20}], "eval_bytes": [{"line": 30, "end_line": 40}],
                    "Value": []}[target]
    monkeypatch.setattr(symbols, "Defs", Defs)
    rows = [*API, {"source": "V", "target": "Value", "file": "calc/src/eval.rs"},
            {"source": "x", "target": "lex", "file": "calc/src/lexer.rs"}]
    rep, _ = reach.read_report({"regex": r"^(?P<file>\S+):(?P<line>\d+)\.\d+,(?P<end_line>\d+)\.\d+ \d+ (?P<hits>\d+)$"},
                               "mode: set\nexample.com/m/calc/src/eval.rs:12.2,14.3 2 0\n"
                               "example.com/m/calc/src/eval.rs:31.2,33.3 1 4\n", ws.target)
    got = reach.place(ws, rows, rep)
    assert [r["target"] for r in got["reached"]] == ["eval_bytes"]
    assert [r["target"] for r in got["unreached"]] == ["eval_text"]
    assert {u["target"] for u in got["not_measured"]} == {"Value", "lex"}


def test_an_entry_reached_only_through_another_is_not_called(ws):
    """Require direct driver use of each target entry, grouping source names independently of planner notes."""
    library(ws, api=[{"source": "eval", "target": "eval_text", "file": "calc/src/eval.rs"},
                     {"source": "eval (bytes input, decoded first)", "target": "eval_bytes", "file": "calc/src/eval.rs"}])
    harness(ws, REACH)
    (ws.target / "bin" / "dump").write_text(DUMP + "# calls lib::eval_bytes(input)\n")
    f = ws.target / "calc/src/eval.rs"           # the two entries are functions (the parser reads the file)
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text("pub fn eval_text(s: &str) -> f64 {\n    eval_bytes(s.as_bytes())\n}\n\n"
                 "pub fn eval_bytes(b: &[u8]) -> f64 {\n    b.len() as f64\n}\n")
    assert reach.entry_groups(ws) == {"eval": ["eval_text", "eval_bytes"]}
    assert verify_harness(ws)["ok"]
    reach.measure(ws)
    d = read_json(reach.path(ws))["direct"]
    assert d["groups"] == 1 and [u["target"] for u in d["not_called"]] == ["eval_text"]
    assert "no driver calls: eval_text" in reach.findings(ws)[reach.DIRECT]
    assert "`eval_text` (source `eval`)" in reach.harness_note(ws)
    assert _measured(ws)["no driver calls: eval_text"].kind == "tests.entry_unreached"
    harness(ws, REACH, not_called={"eval_text": "a caller passes it text only; the bytes form decodes"})
    reach.measure(ws)
    assert "direct" not in read_json(reach.path(ws)) or not read_json(reach.path(ws))["direct"]["not_called"]


def test_a_file_the_old_code_writes_that_nothing_compares_goes_back_then_a_warning(ws):
    """a result written to a file is behaviour; the files the old code wrote in a case's folder
    that nothing compares are counted from the harness's own runs and said to the agent that builds the measure."""
    plan_calc(ws)
    harness(ws, old_fails=True)
    writes = "#!/bin/sh\necho x > log.txt\nprintf 'in:'\ncat\n"
    write_exe(ws.source / "tools" / "old", writes)
    write_exe(ws.target / "bin" / "new", writes)
    progs = difftest.config(ws)["programs"]
    progs["dump"]["api_dump"] = False
    progs["p"]["no_errors_reason"] = "test"
    write_json(difftest.dt_dir(ws) / "config.json", {**difftest.config(ws), "programs": progs})
    assert verify_harness(ws)["ok"]
    assert _measured(ws)["p: not compared: log.txt"].kind == "tests.files_unread"
    f = reach.findings(ws)
    assert "not compared: log.txt" in f[reach.FILES + "p"] and "dump" not in str(f.get(reach.FILES + "dump"))
    assert read_json(reach.path(ws))["files"]["p"]["unread"] == {"log.txt": 6}
    assert "- [warn] `p` wrote `log.txt` (6 runs)" in reach.section(ws)
    progs["p"]["files_not_compared"] = {"*.log": "x"}
    write_json(difftest.dt_dir(ws) / "config.json", {**difftest.config(ws), "programs": progs})
    reach.measure(ws)
    assert reach.FILES + "p" in reach.findings(ws)                   # the glob does not match: still found
    progs["p"]["files_not_compared"] = {"log.*": "a log the program keeps, not its result"}
    write_json(difftest.dt_dir(ws) / "config.json", {**difftest.config(ws), "programs": progs})
    reach.measure(ws)
    assert reach.FILES + "p" not in reach.findings(ws)
    assert any("not behaviour, by the harness-builder: `p` `log.*`" in x for x in reach.section(ws))
    progs["p"]["files_not_compared"] = ["log.txt"]
    write_json(difftest.dt_dir(ws) / "config.json", {**difftest.config(ws), "programs": progs})
    assert any("files_not_compared" in e for e in reach.config_problems(ws, difftest.config(ws)))


def test_rows_of_the_boundary_layer_are_no_entries_of_the_new_library(ws, monkeypatch):
    """Exclude compatibility-layer entries from native API reach checks and preserve distinct operator names. The
    folder named after a layer file is the layer's only where the target keeps a module's parts there (the
    profile's module_dir): in any other target it is a package of the library."""
    import dataclasses

    from tak.boundary import design
    library(ws, api=[*API,
                     {"source": "eval", "target": "Eval", "file": "layer/old/Calc.cs"},
                     {"source": "eval", "target": "calc_eval", "file": "calc/src/ffi.rs"},
                     {"source": "eval", "target": "dispatch_eval", "file": "calc/src/ffi/dispatch.rs"},
                     {"source": "Value.operator==", "target": "Value::eq", "file": "calc/src/eval.rs"},
                     {"source": "Value.operator!=", "target": "Value::ne", "file": "calc/src/eval.rs"}])
    write_json(design.answer_path(ws), {"groups": [{"callers": ["the kept test suite tests/"], "way": "c-abi",
                                                    "layer_files": ["calc/src/ffi.rs"]}]})
    assert not ws.profile.target.module_dir
    assert {r["file"] for r in reach.api_rows(ws)} == {"calc/src/eval.rs", "calc/src/ffi/dispatch.rs"}
    prof = ws.profile
    folders = dataclasses.replace(prof, target=dataclasses.replace(prof.target, module_dir=True))
    monkeypatch.setattr(type(ws), "profile", property(lambda self: folders))
    assert {r["file"] for r in reach.api_rows(ws)} == {"calc/src/eval.rs"}
    assert reach.entry_groups(ws) == {"eval": ["eval_text", "eval_bytes"]}
    assert reach.source_name("eval (bytes input, decoded first)") == "eval"
    assert reach.source_name("operator Value.==") == "operator Value.=="


def test_the_runs_are_reported_in_chunks_and_their_files_removed(ws, monkeypatch):
    """Aggregate coverage in bounded chunks and remove run-generated files while preserving build artifacts."""
    monkeypatch.setattr(reach, "CHUNK", 1)
    library(ws)
    counted = "echo x >> {reach_dir}/../reports.log; "
    harness(ws, {**REACH, "build": "touch {reach_dir}/from_build", "report": counted + REPORT})
    assert verify_harness(ws)["ok"]
    assert tak("verify", "tests", "difftest.reach", "--ws", str(ws.root)) == 0
    rec = read_json(reach.path(ws))
    assert rec["reach"]["reached"] == ["eval_bytes"] and [u["target"] for u in rec["reach"]["unreached"]] == ["eval_text"]
    d = reach.data_dir(ws)
    assert not list(d.glob("hits.*")) and (d / "from_build").exists()
    assert len((d.parent / "reports.log").read_text().split()) >= 2


def test_runs_the_budget_left_out_are_said(ws, monkeypatch):
    """The corpus's time budget ran out before every recorded run started: how many is kept, and REPORT says that
    a function only they call is counted as never reached."""
    from tak.testing.diff import corpus
    library(ws)
    harness(ws, REACH)
    assert verify_harness(ws)["ok"]
    pool = corpus._pool
    monkeypatch.setattr(corpus, "_pool", lambda fn, items, seconds, **kw: pool(fn, items, -1, **kw))
    assert tak("verify", "tests", "difftest.reach", "--ws", str(ws.root)) in (0, 1)
    assert read_json(reach.path(ws))["reach"]["runs_not_started"] >= 1
    write_json(reach.path(ws), {"reach": {"rows": 2, "runs": 5, "reached": [], "unreached": [],
                                          "runs_not_started": 4}})
    assert any("4 recorded corpus runs were not started" in x for x in reach.section(ws))
