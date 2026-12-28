"""Return missing or incorrect frozen-recipe commands to the recipe writer with evidence."""
import json
import sys
from pathlib import Path

import pytest
from conftest import FAKE, configure
from helpers.analyze import units_of
from helpers.fake_answers import CARGO, NEXTEST

from tak.core import logs
from tak.core.util import TakError, read_json, write_json
from tak.driver import dispatch
from tak.phases.analyze import recipecheck, step_recipes
from tak.run import recipe, recipewrong, trust

PY = sys.executable
UNIT = "dep.click"


def _answer(ws, **over):
    d = recipe.files_dir(ws, "target", draft=True) / "sample"
    (d / "src").mkdir(parents=True, exist_ok=True)
    (d / "src" / "lib.rs").write_text("pub fn add() {}\n")
    write_json(d / ".fake_tests.json", {"adds": True, "fails": False})
    (d / "prog.sh").write_text("echo ok\n")
    rec = {"exts": [".rs"], "tools": ["sh"], "build": {"cmd": f"{PY} {FAKE}/fakecheck.py", "reader": {"cmd": CARGO}},
           "test": {"cmd": f"{PY} {FAKE}/faketest.py", "reader": {"cmd": NEXTEST}},
           "run_program": {"cmd": "sh {file}"},
           "sample": {"bad": {"file": "src/lib.rs", "text": "COMPILE_ERROR\n"},
                      "tests": [{"name": "adds", "status": "pass"}, {"name": "fails", "status": "fail"}],
                      "program": {"file": "prog.sh", "prints": "ok"}}, **over}
    write_json(recipe.draft_path(ws, "target"), rec)
    return rec


@pytest.fixture
def run(ws):
    """A run whose recipe-writer froze the target's recipe, and a dep-resolver out, whose spike's fetch failed."""
    configure(ws, rules={**(ws.config.get("rules") or {}), "recipe": "agent"})
    _answer(ws)
    assert recipecheck.verify(ws, "target")["ok"]
    dispatch.start(ws, "deps", "deps-1", [UNIT], Path("x.js"))
    log = logs.save(ws, "deps", "deps:spike:spike_click:build", cmd="cargo build", exit=101,
                    stderr="error: no matching package named `clap` found (offline)", unit=UNIT)
    ws.ev = f"cmd:{log['id']}"
    return ws


def _report(ws, key="fetch.cmd", ev=None, **kw):
    return recipewrong.report(ws, "target", key, "the build tool here fetches no package by itself, so the spike "
                              "needs a fetch command before its build", [ev or ws.ev] if ev != [] else [], UNIT, **kw)


def test_a_report_is_checked_for_its_protocol(run):
    with pytest.raises(TakError, match="no key of the target recipe"):
        _report(run, key="fetch_cmd")
    with pytest.raises(TakError, match="--why"):
        recipewrong.report(run, "target", "fetch", "wrong", [run.ev], UNIT)
    with pytest.raises(TakError, match="--unit"):
        recipewrong.report(run, "target", "fetch", "x" * 30, [run.ev], "dep.never")
    with pytest.raises(TakError, match="--evidence"):
        _report(run, ev=[])
    with pytest.raises(TakError, match="no log"):
        _report(run, ev="cmd:deps/-/nothing-00000000")
    with pytest.raises(TakError, match="only the target"):
        recipewrong.report(run, "source", "setup", "x" * 30, [run.ev], UNIT)
    assert recipewrong.open_reports(run) == []


def test_a_report_opens_the_recipe_again_once_and_the_reporter_waits(run):
    r = _report(run)
    assert r["ok"] and "not counted as a try" in r["next"]
    assert dispatch.reported(run, UNIT)                              # its return is not a try
    with pytest.raises(TakError, match="reported already"):
        _report(run)                                                       # the same key and log again
    a = step_recipes.reopen(run)
    (u,) = units_of(a)
    assert (u["id"], u["agent"]) == ("recipe.target.1", "recipe-writer")
    assert read_json(recipe.draft_path(run, "target")) == recipe.load(run, "target")    # the frozen one is the draft
    from tak.phases.table import brief
    b = brief(run, "analyze", "recipe.target.1")
    assert "The recipe is open again" in b and UNIT in b and "fetch.cmd" in b and run.ev in b
    assert step_recipes.reopen(run)["action"] == "workflow"                    # still out: no second unit


def test_a_change_that_passes_the_whole_sample_is_frozen_with_its_history(run):
    _report(run)
    step_recipes.reopen(run)
    old = recipe.load(run, "target")
    _answer(run, build={"cmd": "true", "reader": {"cmd": CARGO}}, fetch={"cmd": "fetch-it"})
    r = recipecheck.verify(run, "target")                                 # the whole sample again: a build that
    assert not r["ok"] and "[recipe.build_bad]" in " ".join(r["errors"])  # sees no error is caught
    assert recipe.load(run, "target") == old and run.receipt("analyze", "recipe.target.1") is not None
    _answer(run, fetch={"cmd": "fetch-it"})
    assert recipecheck.verify(run, "target")["ok"]
    assert recipe.load(run, "target")["fetch"] == {"cmd": "fetch-it"} and run.profile.target.spike_install == "fetch-it"
    assert run.receipt("analyze", "recipe.target")["ok"]                 # the first writer's receipt is its own
    assert step_recipes.reopen(run) is None
    (rep,) = read_json(recipewrong.wrong_path(run))["reports"]
    assert rep["status"] == "fixed" and not dispatch.reported(run, UNIT)
    (c,) = read_json(recipewrong.history_path(run))["changes"]
    assert c["keys"] == {"fetch.cmd": [None, "fetch-it"]} and c["reports"] == [1]
    assert any("fetch.cmd" in x and UNIT in x for x in recipe.section(run))


def test_a_new_report_opens_a_new_batch_and_out_of_tries_the_old_recipe_stands(run):
    _report(run)
    step_recipes.reopen(run)
    other = logs.save(run, "deps", "deps:spike:spike_click:build", cmd="cargo build", exit=101, stderr="again",
                      unit=UNIT)
    _report(run, key="fetch.env", ev=f"cmd:{other['id']}")               # taken while batch 1 is out: it waits
    _answer(run, fetch={"cmd": "fetch-it"})
    assert recipecheck.verify(run, "target")["ok"]
    a = step_recipes.reopen(run)                                               # batch 1 answered; batch 2 goes out
    assert [u["id"] for u in units_of(a)] == ["recipe.target.2"]
    frozen = recipe.load(run, "target")
    for _ in range(run.config["max_attempts"]):
        run.bump_attempt("analyze", "recipe.target.2")
    run.write_receipt("analyze", "recipe.target.2", False, {"errors": ["[recipe.build_bad] the build passed"]})
    assert step_recipes.reopen(run) is None
    assert recipe.load(run, "target") == frozen
    (w,) = [x for x in trust.lines(run) if x["kind"] == "recipe.report_out_of_tries"]
    assert "fetch.env" in w["errors"][0] and "old target recipe stands" in w["next"]
    assert [r["status"] for r in read_json(recipewrong.wrong_path(run))["reports"]] == ["fixed", "unanswered"]
    assert not dispatch.reported(run, UNIT)                          # its next return counts again
    assert any("not answered" in x for x in recipe.section(run))


def test_a_writer_that_keeps_the_recipe_answers_kept_not_fixed(run):
    """The report may be wrong (the command is right, the unit used it wrong): the writer passes the check with the
    recipe as it was, and REPORT says the report was kept, not that the recipe changed."""
    _report(run)
    step_recipes.reopen(run)
    assert recipecheck.verify(run, "target")["ok"]
    assert step_recipes.reopen(run) is None
    assert [r["status"] for r in read_json(recipewrong.wrong_path(run))["reports"]] == ["kept"]
    assert any("kept the recipe as it was" in x for x in recipe.section(run))


def test_run_evidence_is_a_log_tak_keeps(run):
    r = _report(run, ev=[], run_cmd="echo the build tool fetched nothing; exit 3")
    (e,) = r["reported"]["evidence"]
    (hit,) = logs.find(run, e[len("cmd:"):])
    assert hit["exit"] == 3 and "fetched nothing" in logs.text_of(hit)


def test_no_report_where_no_recipe_writer_writes_the_recipe(run):
    run.state["config"]["rules"]["recipe"] = "profile"
    run.save()
    with pytest.raises(TakError, match="no recipe-writer"):
        _report(run)


def test_the_brief_of_a_target_unit_says_how_to_report(run):
    from tak.phases.common.briefing import _common
    assert "tak recipe wrong target" in _common(run)
    json.dumps(_common(run))


def test_the_lead_changes_the_recipe_itself_and_a_try_that_fails_leaves_the_one_in_use(run):
    """The agent that owns the writing of the code waits for no recipe-writer: nobody sends it again."""
    from tak.phases.table import brief
    dispatch.start(run, "testfix", "testfix-1", ["master"], Path("x.js"), lead=True)
    old = recipe.load(run, "target")
    _answer(run, build={"cmd": "true", "reader": {"cmd": CARGO}})
    assert not recipecheck.verify(run, "target")["ok"]
    assert recipe.load(run, "target") == old and run.receipt("analyze", "recipe.target")["ok"]
    _answer(run, fetch={"cmd": "fetch-it"})
    (recipe.files_dir(run, "target", draft=True) / "runner.sh").write_text("echo new\n")
    assert recipecheck.verify(run, "target")["ok"]
    assert recipe.load(run, "target")["fetch"] == {"cmd": "fetch-it"}
    assert (recipe.files_dir(run, "target") / "runner.sh").read_text() == "echo new\n"
    assert not [p for p in recipe.recipes_dir(run).iterdir() if p.name.startswith(".")]      # nothing left beside it
    (c,) = read_json(recipewrong.history_path(run))["changes"]
    assert c["keys"] == {"fetch.cmd": [None, "fetch-it"]} and c["reports"] == []
    assert any("the agent that writes the code" in x and "fetch.cmd" in x for x in recipe.section(run))
    assert step_recipes.reopen(run) is None
    for uid in ("master", "team.one"):
        b = brief(run, "testfix", uid)
        assert str(recipe.path(run, "target")) in b and "tak recipe wrong" not in b and "end your turn" not in b
        assert ("tak verify recipe target" in b) == (uid == "master")
