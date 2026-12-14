"""A recipe of commands, written by an agent and run by tak (tak/run/recipe.py,
tak/phases/analyze/recipecheck.py): the profile only drafts it, tak checks it on a sample program, a frozen recipe is what
every command of the run reads, and a measure with no command is never a pass."""
import json
import sys

import pytest
from conftest import FAKE, ROOT, profiles_at
from helpers.analyze import units_of
from helpers.fake_answers import CARGO, NEXTEST
from helpers.flow import run_job

from tak.core.util import read_json, write_json
from tak.phases.analyze import recipecheck
from tak.profiles import pairs
from tak.run import recipe, trust
from tak.run.build import NO_BUILD
from tak.testing.target.targetbuild import build
from tak.testing.translated import testcmd, tests

PY = sys.executable
TARGETS = tuple(sorted(p.parent.name for p in (ROOT / "profiles" / "targets").glob("*/target.toml")))
SOURCES = tuple(sorted(p.parent.name for p in (ROOT / "profiles" / "langs").glob("*/lang.toml")
                       if not p.parent.name.startswith("_")))


def _kit():
    return ROOT / "profiles"


def _set(v):
    """A table's keys that say something (an empty `targets` says nothing)."""
    return {k: x for k, x in v.items() if x not in ("", [], {}, None)} if isinstance(v, dict) else v


@pytest.mark.parametrize("tgt", TARGETS)
def test_the_profile_drafts_the_commands_tak_ran_before(tgt):
    """With the kit's target profile and hints on, the recipe it drafts gives back the very commands tak built from
    the profile before recipes: the old runs' measures do not change."""
    profiles_at(_kit())
    t = pairs._target_file(tgt, _kit() / "targets" / tgt / "target.toml")
    got = recipe.fields_of("target", recipe.draft_of("target", t), t)
    for f in ("check", "check_scope", "diagnostics", "diag_regex", "diag_levels", "build", "test_build", "test",
              "test_parser", "test_path", "test_env", "test_filter", "test_list", "snippet_run", "snippet_file",
              "out_dir", "out_dir_env", "run_env"):
        assert _set(got.get(f, getattr(t, f))) == _set(getattr(t, f)), (tgt, f)
    assert got["exts"] == t.exts


@pytest.mark.parametrize("tgt", TARGETS)
def test_the_profile_drafts_its_sample_in_the_recipes_shape(tgt):
    """A target profile's [sample] is the drafted recipe's `sample`: only the keys the recipe's check reads, and
    `files` (the program to write in the sample folder); what only `tak verify target` reads stays out. The draft
    passes the recipe's shape check as it is."""
    profiles_at(_kit())
    t = pairs._target_file(tgt, _kit() / "targets" / tgt / "target.toml")
    rec = recipe.draft_of("target", t)
    s = rec["sample"]
    assert set(s) == {*recipe.SAMPLE_KEYS, "files"}, tgt
    for k, keep in recipe.SAMPLE_KEYS.items():
        for row in s[k] if isinstance(s[k], list) else [s[k]]:
            assert set(row) <= set(keep), (tgt, k, row)
    assert s["program"]["file"] in s["files"] and s["bad"]["file"] in s["files"]
    assert recipecheck.shape_problems("target", rec) == []
    s["files"]["x"] = "changed"                                  # new dicts: the profile's own are not touched
    assert "x" not in t.sample["files"]


def test_a_sample_with_keys_the_check_does_not_read_keeps_its_shape():
    rec = {"exts": [".x"], "build": {"cmd": "make"}, "test": {"cmd": "make test", "reader": "junit"},
           "run_program": {"cmd": "sh {file}"},
           "sample": {"bad": {"file": "a.x", "text": "!", "sibling": "b.x"}, "files": {"a.x": "ok"},
                      "tests": [{"name": "t1", "status": "pass", "path": "p"}, {"name": "t2", "status": "fail"}],
                      "program": {"file": "p.x", "prints": "ok", "writes": ["out.txt"]}, "stub": {"fn": "{marker}"}}}
    assert recipecheck.shape_problems("target", rec) == []


@pytest.mark.parametrize("lang", SOURCES)
def test_the_source_profile_drafts_its_commands_back(lang):
    from tak.profiles.folder import read_toml
    from tak.profiles.pairs import Side
    s = Side(**read_toml(_kit() / "langs" / lang / "lang.toml")["source"])
    got = recipe.fields_of("source", recipe.draft_of("source", s), s)
    for f in ("env_setup", "env_refresh", "probe_run", "setup_error", "installed", "run_env", "test_list"):
        assert _set(got[f]) == _set(getattr(s, f)), (lang, f)


def test_python_facts_live_in_its_profile_not_in_the_kit():
    """site-packages and the hash seed were written in tak's code; they are the Python profile's now."""
    from tak.profiles.folder import read_toml
    from tak.profiles.pairs import Side
    s = Side(**read_toml(_kit() / "langs" / "python" / "lang.toml")["source"])
    assert s.run_env == {"PYTHONHASHSEED": "0"} and any("site-packages" in g for g in s.installed)


# ---------------------------------------------------------------- a frozen recipe is what the run reads
def _freeze(ws, side, rec):
    recipe.path(ws, side).parent.mkdir(parents=True, exist_ok=True)
    recipe.path(ws, side).write_text(json.dumps(rec))


def test_a_frozen_recipe_is_every_command_of_the_run(ws):
    assert ws.profile.target.test_build == "true"            # the fake profile's (no recipe: it stands)
    _freeze(ws, "target", {"exts": [".rs"], "build": {"cmd": "mybuild", "reader": {"cmd": "python3 {recipe}/r.py"}},
                           "test": {"cmd": "mytest", "reader": "junit"}, "run_program": {"cmd": "run {file}"}})
    t = ws.profile.target
    assert (t.check, t.test, t.test_parser, t.snippet_run) == ("mybuild", "mytest", "junit", "run {file}")
    assert t.diagnostics == f"cmd:python3 {recipe.files_dir(ws, 'target')}/r.py"
    assert t.test_build == "" and t.test_filter == {} and t.test_list == {}   # the recipe is the whole answer
    assert ws.profile_hints.target.test_build == "true"      # the hint is still there for the brief


# ---------------------------------------------------------------- never a silent pass
def test_no_build_command_is_never_a_pass(ws):
    _freeze(ws, "target", {"exts": [".rs"]})
    r = build(ws)
    assert not r["ok"] and r["fatal"] == NO_BUILD
    assert any(x.get("not_run") and x["phase"] == "build" for x in trust.lines(ws))


def test_no_test_command_reads_no_round_and_books_it(ws):
    _freeze(ws, "target", {"exts": [".rs"], "build": {"cmd": "true"}})
    (ws.tak / "tests" / "registered").mkdir(parents=True, exist_ok=True)
    write_json(ws.tak / "tests" / "registered" / "t.json", {"files": ["calc/tests/x.rs"]})
    d = tests.run_tests(ws, 0)
    assert d["unread"] == testcmd.NO_TEST_CMD and d["total"] == 0
    assert any(x.get("not_run") and x["unit"] == "round_0" for x in trust.lines(ws))
    assert not testcmd.gate(ws)["ok"]


def test_a_round_and_the_gate_ask_the_test_command_for_a_fresh_build(ws):
    _freeze(ws, "target", {"exts": [".rs"], "build": {"cmd": "true"},
                           "test": {"cmd": "echo \"$TAK_FRESH\" >> fresh.txt", "reader": "junit"}})
    (ws.tak / "tests" / "registered").mkdir(parents=True, exist_ok=True)
    write_json(ws.tak / "tests" / "registered" / "t.json", {"files": ["calc/tests/x.rs"]})
    tests.run_tests(ws, 0)
    testcmd.gate(ws)
    assert (ws.target / "fresh.txt").read_text().split() == ["1", "1"]


def test_a_round_with_no_reader_is_unread_not_zero_tests(ws, tmp_path):
    _freeze(ws, "target", {"exts": [".rs"], "build": {"cmd": "true"}, "test": {"cmd": f"{PY} {FAKE}/faketest.py"}})
    write_json(ws.target / ".fake_tests.json", {"a": True})
    (ws.tak / "tests" / "registered").mkdir(parents=True, exist_ok=True)
    write_json(ws.tak / "tests" / "registered" / "t.json", {"files": ["calc/tests/x.rs"]})
    d = tests.run_tests(ws, 0)
    assert d["unread"] and d["total"] == 0 and "ignored_unexplained" not in d


def test_a_reader_script_of_the_recipe_reads_the_common_form(ws):
    """A runner tak has no reader for: the recipe's own script prints the common form."""
    d = recipe.files_dir(ws, "target")
    d.mkdir(parents=True, exist_ok=True)
    (d / "read.py").write_text(
        "import json, sys\nlines = sys.stdin.read().split()\n"
        "print(json.dumps({'tests': [{'name': w.split('=')[0], 'status': w.split('=')[1], 'file': 't.x'} "
        "for w in lines]}))\n")
    _freeze(ws, "target", {"exts": [".rs"], "build": {"cmd": "true"},
                           "test": {"cmd": "echo a=pass b=fail c=skip", "reader": {"cmd": f"{PY} {{recipe}}/read.py"}}})
    (ws.tak / "tests" / "registered").mkdir(parents=True, exist_ok=True)
    write_json(ws.tak / "tests" / "registered" / "t.json", {"files": ["calc/tests/x.rs"]})
    r = tests.run_tests(ws, 0)
    assert [(t["name"], t["path"], t["status"]) for t in r["tests"]] == [("a", "t.x", "pass"), ("b", "t.x", "fail")]
    assert r["ignored_names"] == ["c"] and r["ignored_unexplained"] == ["c"] and r["total"] == 3


def _reader_recipe(ws, cmd):
    """A target whose test command is `cmd`, read by a recipe script that prints the common form."""
    d = recipe.files_dir(ws, "target")
    d.mkdir(parents=True, exist_ok=True)
    (d / "read.py").write_text(
        "import json, sys\nlines = sys.stdin.read().split()\n"
        "print(json.dumps({'tests': [{'name': w.split('=')[0], 'status': w.split('=')[1], 'file': 't.x'} "
        "for w in lines if '=' in w]}))\n")
    _freeze(ws, "target", {"exts": [".rs"], "build": {"cmd": "true"},
                           "test": {"cmd": cmd, "reader": {"cmd": f"{PY} {{recipe}}/read.py"}}})
    (ws.tak / "tests" / "registered").mkdir(parents=True, exist_ok=True)
    write_json(ws.tak / "tests" / "registered" / "t.json", {"files": ["calc/tests/x.rs"]})
    # a source case its map leaves out as not applicable, which the test-judge refused
    case = {"source": "tests/test_eval.c:8", "name": "refused", "target": [], "none": "na", "why": "x"}
    write_json(ws.tak / "tests" / "maps" / "t.json", {"unit": "t", "cases": [case]})
    write_json(tests.na_path(ws), {"tests/test_eval.c::refused": {"verdict": "disagree", "reason": "x", "unit": "t",
                                                                   "case": case["source"]}})


def test_tests_that_do_not_build_are_a_build_error_even_with_a_refused_test(ws):
    """Classify a failed test build from runner output without counting unwritten tests as executed."""
    _reader_recipe(ws, "echo 'error[E0599]: no variant named new' >&2; exit 101")
    d = tests.run_tests(ws, 0)
    assert d["build_error"] and "E0599" in d["build_error"]
    assert d["total"] == 0 and not d.get("not_written")
    assert [f["key"] for f in tests.failures(ws, 0)] == ["tests:build"]
    assert testcmd.runner_broke(d, 101)


def test_a_refused_test_never_written_still_counts_when_the_tests_ran(ws):
    _reader_recipe(ws, "echo a=pass b=fail")
    d = tests.run_tests(ws, 0)
    assert not d.get("build_error") and d["read"] == 2
    assert d["not_written"] == ["tests/test_eval.c::refused"] and d["total"] == 3
    assert not testcmd.runner_broke({"total": 3, "read": 0}, 0) and testcmd.runner_broke({"total": 3, "read": 0}, 1)


# ---------------------------------------------------------------- the check on a sample
def _target_answer(ws, **over):
    d = recipe.files_dir(ws, "target", draft=True) / "sample"
    (d / "src").mkdir(parents=True, exist_ok=True)
    (d / "src" / "lib.rs").write_text("pub fn add() {}\n")
    write_json(d / ".fake_tests.json", {"adds": True, "fails": False})
    (d / "prog.sh").write_text("echo ok\n")
    rec = {"exts": [".rs"], "build": {"cmd": f"{PY} {FAKE}/fakecheck.py", "reader": {"cmd": CARGO}},
           "test": {"cmd": f"{PY} {FAKE}/faketest.py", "reader": {"cmd": NEXTEST}},
           "run_program": {"cmd": "sh {file}"},
           "sample": {"bad": {"file": "src/lib.rs", "text": "COMPILE_ERROR\n"},
                      "tests": [{"name": "adds", "status": "pass"}, {"name": "fails", "status": "fail"}],
                      "program": {"file": "prog.sh", "prints": "ok"}}}
    for k, v in over.items():
        rec[k] = v
    write_json(recipe.draft_path(ws, "target"), rec)
    return rec


def _checks(r) -> set[str]:
    return {e.split("]")[0].lstrip("[") for e in r["errors"]}


def test_a_right_recipe_passes_and_is_frozen(ws):
    _target_answer(ws)
    r = recipecheck.verify(ws, "target")
    assert r["ok"], r["errors"]
    assert read_json(recipe.path(ws, "target"))["build"]["reader"] == {"cmd": CARGO}
    assert ws.profile.target.test == f"{PY} {FAKE}/faketest.py"
    assert not recipecheck.check_dir(ws, "target").exists()


def test_the_broken_sample_file_is_put_right_when_the_build_command_raises(ws, monkeypatch):
    """The check writes the sample's build error into the program, builds, and puts the file back. A build that
    raises in between (the check stopped by a signal) leaves the good file, as every other check that breaks a file
    for one command does."""
    _target_answer(ws)
    f = recipecheck.check_dir(ws, "target") / "sample" / "src" / "lib.rs"
    real = recipecheck._sh

    def sh(w, cmd, *a, **k):
        if f.is_file() and f.read_text() == "COMPILE_ERROR\n":
            raise KeyboardInterrupt
        return real(w, cmd, *a, **k)
    monkeypatch.setattr(recipecheck, "_sh", sh)
    with pytest.raises(KeyboardInterrupt):
        recipecheck.verify(ws, "target")
    assert f.read_text() == "pub fn add() {}\n"


def test_a_test_command_that_runs_nothing_is_caught_by_the_failing_sample_test(ws):
    """The stand-in of the test command: one that always exits 0 and prints nothing would make every round green."""
    _target_answer(ws, test={"cmd": "true", "reader": {"cmd": NEXTEST}})
    r = recipecheck.verify(ws, "target")
    assert not r["ok"] and "recipe.tests_read" in _checks(r)
    assert not recipe.path(ws, "target").exists()           # not frozen


def test_a_list_reader_without_the_command_it_also_reads_goes_back(ws):
    """Reject recipes whose selected reader requires a missing command field, naming the field and its expected output."""
    from tak.testing.translated import testmap
    for reader, need in testmap.NEEDS.items():
        _target_answer(ws, list_tests={"cmd": "true {scope}", "reader": reader})
        r = recipecheck.verify(ws, "target")
        assert not r["ok"] and "recipe.reader" in _checks(r), reader
        assert all(f"list_tests.{k}" in " ".join(r["errors"]) for k in need), reader
        assert not recipe.path(ws, "target").exists()


def _listing(ws, *tests):
    """The answer with a list command whose reader gives `tests` ((path, name) each); the fake test command's reader
    names every test `calc/eval_tests`."""
    d = recipe.files_dir(ws, "target", draft=True)
    d.mkdir(parents=True, exist_ok=True)
    out = {"tests": [{"name": n, "path": p, "file": "src/lib.rs"} for p, n in tests]}
    (d / "lst.py").write_text(f"import json\nprint(json.dumps({out!r}))\n")
    _target_answer(ws, list_tests={"cmd": "true {scope}", "reader": {"cmd": f"{PY} {{recipe}}/lst.py"}})


def test_a_list_that_names_a_test_as_the_test_command_does_passes(ws):
    _listing(ws, ("calc/eval_tests", "adds"), ("calc/eval_tests", "fails"))
    r = recipecheck.verify(ws, "target")
    assert r["ok"], r["errors"]


def test_a_list_that_names_a_test_by_another_path_goes_back(ws):
    """A unit's own test is found by the (path, name) the list gives, in the results: a list reader that names the
    test binary one way and the test reader another (the Rust reader once gave a lib's tests `calc` and `calc/calc`)
    would tell every unit that names it that it did not run."""
    _listing(ws, ("calc", "adds"), ("calc/eval_tests", "fails"))
    r = recipecheck.verify(ws, "target")
    assert not r["ok"] and _checks(r) == {"recipe.list_names"}, r["errors"]
    assert "`adds`: the list gives path `calc`" in r["errors"][0] and "`calc/eval_tests`" in r["errors"][0]
    assert not recipe.path(ws, "target").exists()


def test_every_pair_the_list_gives_a_test_must_be_in_the_results(ws):
    """The same name in two binaries: a unit's test must pass in both, so both pairs must be read when run."""
    _listing(ws, ("calc/eval_tests", "adds"), ("calc/bin/x", "adds"), ("calc/eval_tests", "fails"))
    r = recipecheck.verify(ws, "target")
    assert _checks(r) == {"recipe.list_names"} and "`calc/bin/x`" in r["errors"][0]


def test_a_list_reader_with_its_second_command_or_a_command_reader_needs_nothing_more():
    from tak.testing import readers
    from tak.testing.translated import testmap
    for reader, need in testmap.NEEDS.items():
        assert not readers.missing("target", {"list_tests": {"cmd": "x", "reader": reader,
                                                             **{k: "y" for k in need}}})
        assert readers.missing("target", {"list_tests": {"cmd": "x", "reader": reader, "targets": " "}})
    assert not readers.missing("target", {"list_tests": {"cmd": "x", "reader": {"cmd": "python3 r.py"}}})
    assert not readers.missing("target", {"list_tests": {"cmd": "x", "reader": "junit_list"}})
    assert not readers.missing("target", {})


def test_the_brief_and_the_reader_table_name_the_second_command():
    """The writer learns it from the protocol part of its brief (the readers' list), not only from a profile's
    draft, which hints=off empties."""
    from tak.phases.analyze.brief_recipe import TARGET
    from tak.testing import readers
    from tak.testing.translated import testmap
    text = readers.help_text("target")
    for reader, need in testmap.NEEDS.items():
        assert all(f"`{reader}` (with `list_tests.{k}`" in text for k in need), reader
        assert readers.find(reader)["needs"]["target"] == need
    assert '"targets"' in TARGET


@pytest.mark.parametrize("tgt", TARGETS)
def test_every_target_profile_gives_what_its_list_reader_reads(tgt):
    """A profile's draft is a recipe too: one that names a reader of NEEDS gives its command (else hints on would
    freeze the same hole)."""
    from tak.testing import readers
    profiles_at(_kit())
    t = pairs._target_file(tgt, _kit() / "targets" / tgt / "target.toml")
    assert not readers.missing("target", recipe.draft_of("target", t)), tgt


def test_a_frozen_recipe_without_the_second_command_is_named_not_a_key_error(ws):
    from tak.core.util import TakError
    from tak.testing.translated import testmap
    with pytest.raises(TakError, match="list_tests.*targets"):
        testmap._part({"cmd": "x", "parser": "node_list_junit"}, "targets")
    assert testmap._part({"targets": "find test"}, "targets") == "find test"


def test_a_build_that_sees_no_error_is_caught(ws):
    _target_answer(ws, build={"cmd": "true", "reader": "text"})
    r = recipecheck.verify(ws, "target")
    assert not r["ok"] and "recipe.build_bad" in _checks(r)


def test_a_reader_that_names_no_file_passes(ws):
    """A build reader that places no error in a file is not checked (in 76 runs no recipe's reader missed the
    sample's error); a failed build it cannot place goes to the failure-router."""
    _target_answer(ws, build={"cmd": "if grep -q COMPILE_ERROR src/lib.rs; then echo boom; exit 1; fi",
                              "reader": "text"})
    r = recipecheck.verify(ws, "target")
    assert r["ok"] and not r.get("lint")


def test_a_recipe_with_no_sample_failure_is_not_read(ws):
    _target_answer(ws, sample={"bad": {"file": "src/lib.rs", "text": "x"}, "tests": [{"name": "adds", "status": "pass"}],
                               "program": {"file": "prog.sh", "prints": "ok"}})
    r = recipecheck.verify(ws, "target")
    assert not r["ok"] and _checks(r) == {"recipe.shape"}


LIST = ("import json, pathlib\nf = pathlib.Path('deps.txt')\nnames = f.read_text().split() if f.is_file() else []\n"
        "print(json.dumps({'packages': [{'name': n, 'file': 'deps.txt'} for n in names]}))\n")


def _with_packages(ws, cmd):
    """The answer with a `packages` command, tried on a sample whose `deps.txt` names no package."""
    rec = _target_answer(ws)
    d = recipe.files_dir(ws, "target", draft=True)
    (d / "sample" / "deps.txt").write_text("")
    (d / "list.py").write_text(LIST)
    rec["packages"] = {"cmd": cmd, "reader": "json", "files": ["deps.txt"]}
    rec["sample"]["package"] = {"file": "deps.txt", "text": "serde\n", "name": "serde"}
    write_json(recipe.draft_path(ws, "target"), rec)
    return rec


def test_a_packages_command_is_tried_on_the_sample(ws):
    """The stand-in of the packages command: it must list the sample's package once the sample names one."""
    _with_packages(ws, f"{PY} {{recipe}}/list.py")
    r = recipecheck.verify(ws, "target")
    assert r["ok"], r["errors"]
    assert ws.profile.target.packages["files"] == ["deps.txt"]
    assert (recipe.files_dir(ws, "target", draft=True) / "sample" / "deps.txt").read_text() == ""   # a copy changed


def test_a_packages_command_that_lists_nothing_is_caught(ws):
    _with_packages(ws, "echo '{\"packages\": []}'")
    r = recipecheck.verify(ws, "target")
    assert not r["ok"] and _checks(r) == {"recipe.packages"} and "does not list `serde`" in r["errors"][0]


def test_a_packages_command_needs_its_sample_package(ws):
    rec = _with_packages(ws, f"{PY} {{recipe}}/list.py")
    del rec["sample"]["package"]
    write_json(recipe.draft_path(ws, "target"), rec)
    r = recipecheck.verify(ws, "target")
    assert not r["ok"] and _checks(r) == {"recipe.shape"} and "`sample.package`" in r["errors"][0]


def test_the_kit_reader_of_a_package_system_passes_the_same_check(ws):
    """The profile's draft (the kit's cargo reader, no command) on a sample with a Cargo.toml."""
    rec = _target_answer(ws)
    man = '[package]\nname = "s"\n'
    (recipe.files_dir(ws, "target", draft=True) / "sample" / "Cargo.toml").write_text(man)
    rec["packages"] = recipe.draft(ws, "target")["packages"]
    rec["sample"]["package"] = {"file": "Cargo.toml", "text": man + '[dependencies]\nserde = "1"\n', "name": "serde"}
    write_json(recipe.draft_path(ws, "target"), rec)
    r = recipecheck.verify(ws, "target")
    assert r["ok"], r["errors"]


def test_the_source_program_must_print_the_same_twice(ws):
    d = recipe.files_dir(ws, "source", draft=True) / "sample"
    d.mkdir(parents=True, exist_ok=True)
    (d / "p.py").write_text("import random\nprint(random.random())\n")
    write_json(recipe.draft_path(ws, "source"), {"run_program": {"cmd": f"{PY} {{file}}"},
                                                 "sample": {"program": {"file": "p.py", "prints": "ok"}}})
    assert "recipe.program" in _checks(recipecheck.verify(ws, "source"))
    (d / "p.py").write_text("print('ok')\n")
    assert recipecheck.verify(ws, "source")["ok"]
    assert ws.profile.source.probe_run == f"{PY} {{file}}"


# ---------------------------------------------------------------- the units
def test_both_recipe_units_go_out_at_once_and_settle_without_stopping(ws, monkeypatch):
    import tak.run.config as mcfg
    from tak.phases.analyze import step_analyze
    monkeypatch.setitem(mcfg.DEFAULT_CONFIG["rules"], "recipe", "agent")
    a = step_analyze._recipes(ws)
    assert a["action"] == "workflow"
    assert sorted((u["id"], u["agent"]) for u in units_of(a)) == [("recipe.source", "recipe-writer"),
                                                                   ("recipe.target", "recipe-writer")]
    for side in recipe.SIDES:                                # out of tries, nothing written
        for _ in range(ws.config["max_attempts"]):
            ws.bump_attempt("analyze", recipecheck.uid(side))
    a = step_analyze._recipes(ws)                                  # returned without their verify step: one job runs both
    assert a["cmd"].startswith("tak settle analyze recipe.source recipe.target ") and run_job(a) == 0
    assert step_analyze._recipes(ws) is None                       # never a stop
    for side in recipe.SIDES:
        st = ws.receipt_state("analyze", recipecheck.uid(side))
        assert st in ("warned", "unreadable")
    hows = {x["unit"]: x["action"] for x in trust.lines(ws) if x["unit"].startswith("recipe.")}
    # the fake target profile has a build and a test command: it stands; the fake C profile runs no program: none
    assert hows == {"recipe.source": "dropped", "recipe.target": "draft"}
    assert recipe.load(ws, "target") is None and ws.profile.target.test.endswith("faketest.py")
