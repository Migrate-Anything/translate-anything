"""The run's own tools (tak/run/env.py, tak/phases/analyze/envcheck.py, tak/phases/analyze/step_tools.py): two knobs
say where an agent installs a tool the machine lacks, a book puts it on every command's PATH, an env-installer unit
installs it in a yolo run and tak checks it runs; without yolo the run stops with words that name no machine."""
import dataclasses
import json
import os
import shutil
from pathlib import Path

import pytest
from conftest import ROOT, configure
from helpers.analyze import units_of
from helpers.flow import run_job

from tak.cli import main
from tak.core.util import read_json, run, write_json
from tak.phases.analyze import step_analyze, step_tools, toolneeds
from tak.phases.table import brief
from tak.run import env, trust

TOOL = "tak-fake-tool-xyz"


@pytest.fixture(autouse=True)
def _path(monkeypatch):
    """A test that puts the book on this process's PATH gets the old PATH back."""
    monkeypatch.setenv("PATH", os.environ.get("PATH", ""))


def _yolo(w, on=True):
    w.state.setdefault("config", {})["yolo"] = on
    w.save()


def _script(folder: Path, name: str = TOOL, body: str = 'echo "fake 1.2.3"') -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    p = folder / name
    p.write_text(f"#!/bin/sh\n{body}\n")
    p.chmod(0o755)
    return p


def _needs(monkeypatch, group: str, names=(TOOL,)):
    monkeypatch.setitem(toolneeds._FINDERS, group, lambda ws: [{"tool": n, "why": "the test needs it"} for n in names])


def _answer(w, uid: str, **over):
    bin_ = env.prefix(w) / uid.split(".")[1] / "bin"
    _script(bin_)
    t = {"tool": TOOL, "commands": [f"cp fake {bin_}/{TOOL}"], "source": "the test", "path": [str(bin_)]}
    write_json(env.answer_path(w, uid), {"tools": [{**t, **over}]})


# ---------------------------------------------------------------- where, and the book
def test_the_two_knobs_default_inside_the_workspace(ws):
    assert env.prefix(ws) == ws.tak / "env" / "prefix"
    assert env.work_dir(ws) == ws.tak / "env" / "work"
    ws.state["config"]["env"] = {"prefix": "/somewhere/tools", "work_dir": ""}
    assert env.prefix(ws) == Path("/somewhere/tools") and env.work_dir(ws) == ws.tak / "env" / "work"


def test_init_takes_an_absolute_knob_and_refuses_a_relative_one_or_the_target(tmp_path):
    out = tmp_path / "out"
    assert env.knob_errors({"env": {"prefix": "/tmp/x"}}, out) == []          # /tmp is allowed if the user wants it
    assert "absolute" in env.knob_errors({"env": {"prefix": "tools"}}, out)[0]
    assert "delivered" in env.knob_errors({"env": {"work_dir": str(out / "target" / "t")}}, out)[0]
    src = tmp_path / "src"
    src.mkdir()
    (src / "a.c").write_text("int x;\n")
    assert main(["init", str(src), "--pair", "fake-rust", "--out", str(out), "--set", "env.prefix=rel"]) != 0
    assert main(["init", str(src), "--pair", "fake-rust", "--out", str(out),
                 "--set", f"env.prefix={tmp_path / 'tools'}"]) == 0
    from tak.run.ws import Workspace
    assert env.prefix(Workspace(out)) == tmp_path / "tools"


def test_a_tool_in_the_book_runs_through_tak_and_env_sh_exports_it(ws):
    bin_ = env.prefix(ws) / "x" / "bin"
    _script(bin_)
    assert shutil.which(TOOL) is None
    env.add(ws, "env.x.test", [{"tool": TOOL, "path": [str(bin_)], "vars": {"FAKE_HOME": "/f"}, "version": "1.2.3"}])
    assert shutil.which(TOOL) == str(bin_ / TOOL)
    assert run([TOOL]).stdout.strip() == "fake 1.2.3"
    assert os.environ["FAKE_HOME"] == "/f"
    sh = env.sh_path(ws).read_text()
    assert f"export PATH={bin_}:\"$PATH\"" in sh and "export FAKE_HOME=/f" in sh
    assert read_json(env.book_path(ws))["tools"][TOOL]["unit"] == "env.x.test"
    env.apply(ws)                                                # twice: the folder is on PATH once
    assert os.environ["PATH"].split(os.pathsep).count(str(bin_)) == 1
    assert "## Environment" in env.section(ws) and any(TOOL in x for x in env.section(ws))


def test_tak_commands_see_the_book(ws, capsys):
    bin_ = env.prefix(ws) / "x" / "bin"
    _script(bin_)
    write_json(env.book_path(ws), {"path": [str(bin_)], "vars": {}, "tools": {}})
    assert main(["env", "sh", "--ws", str(ws.root)]) == 0         # opening the workspace applies the book
    assert capsys.readouterr().out.strip() == str(env.sh_path(ws))
    assert shutil.which(TOOL) == str(bin_ / TOOL)


# ---------------------------------------------------------------- what is missing
def test_missing_tools_reads_the_groups_and_the_agents_asks(ws, monkeypatch):
    _needs(monkeypatch, "source")
    write_json(env.wanted_dir(ws) / "implement" / "u1.json", {"tools": [{"tool": "tak-other-xyz", "why": "protoc"}]})
    got = {m["tool"]: m["group"] for m in toolneeds.missing_tools(ws)}
    assert got[TOOL] == "source" and got["tak-other-xyz"] == "wanted"
    assert "sh" not in got                                      # found on PATH: not missing


def _agent_recipes(ws, monkeypatch, source=("tak-tool-s",), target=("tak-tool-t",), check="tak-tool-b build"):
    """A run whose recipe-writer writes the commands (rules.recipe=agent), with profiles of these tools."""
    real = ws.profile
    prof = dataclasses.replace(real, source=dataclasses.replace(real.source, tools=list(source)),
                               target=dataclasses.replace(real.target, tools=list(target), check=check))
    monkeypatch.setattr(type(ws), "profile", property(lambda self: prof))
    configure(ws, rules={**(ws.config.get("rules") or {}), "recipe": "agent"})
    return prof


def _groups(ws, w=None) -> dict:
    out: dict = {}
    for m in toolneeds.missing_tools(w or ws):
        out.setdefault(m["group"], []).append(m["tool"])
    return out


def test_a_profiles_tools_are_a_hint_until_the_recipe_names_its_own(ws, monkeypatch):
    """Use declared tool requirements instead of inferring executable names from shell commands."""
    from tak.run import recipe
    prof = _agent_recipes(ws, monkeypatch)
    g = _groups(ws)
    assert g.get("hint") == ["tak-tool-s", "tak-tool-t"] and "source" not in g and "target" not in g
    assert "tak-tool-b" not in str(g)                                # the build command's first word: never a tool
    recipe.path(ws, "target").parent.mkdir(parents=True, exist_ok=True)
    recipe.path(ws, "target").write_text(json.dumps({"tools": ["tak-tool-r"]}))
    g = _groups(ws)
    assert g["target"] == ["tak-tool-r"] and g["hint"] == ["tak-tool-s"]
    ws.write_receipt("analyze", "recipe.source", True, {"settled": {"how": "draft"}})
    g = _groups(ws)
    assert g["source"] == ["tak-tool-s"] and "hint" not in g
    assert [m["group"] for m in toolneeds.needed(env.Bare(prof))
            if m["tool"].startswith("tak-tool")] == ["hint", "hint"]          # `tak doctor --pair`: no run, a hint
    ws.state["config"]["rules"]["recipe"] = "profile"
    ws.save()
    assert _groups(ws)["target"] == ["tak-tool-t"]                    # the profile's commands are the run's


def test_without_yolo_a_hinted_tool_is_a_line_not_a_stop(ws, monkeypatch):
    _agent_recipes(ws, monkeypatch, source=(TOOL,))
    ws.state["phase"] = "analyze"
    ws.state["analyze"] = {}
    ws.save()
    a = step_analyze._analyze(ws)
    assert not (a and a.get("action") == "stop")
    (w,) = [x for x in trust.lines(ws) if x["kind"] == "env.hint_not_found"]
    assert TOOL in w["errors"][0] and "recipe-writer" in w["next"]


def test_a_hinted_tool_out_of_tries_is_a_line_and_a_recipes_tool_stops(ws, monkeypatch):
    """The recipe-writer may build another way than the profile says (Kotlin with Gradle, not kotlinc): a hint
    that cannot be installed is a line. The tools its frozen recipe names stop the run."""
    from tak.run import recipe
    _yolo(ws)
    _agent_recipes(ws, monkeypatch, source=(), target=(TOOL,))
    (u,) = units_of(step_tools.install(ws, ("hint",)))
    for _ in range(ws.config["max_attempts"]):
        ws.bump_attempt(env.PHASE, u["id"])
    assert run_job(step_tools.install(ws, ("hint",))) == 0       # returned without its verify step: a job runs the tools
    assert step_tools.install(ws, ("hint",)) is None
    assert any(x["unit"] == u["id"] and x["kind"] == "env.tools_not_installed" for x in trust.lines(ws))
    recipe.path(ws, "target").parent.mkdir(parents=True, exist_ok=True)
    recipe.path(ws, "target").write_text(json.dumps({"tools": ["tak-other-xyz"]}))
    (u,) = units_of(step_tools.install(ws, ("target",)))
    for _ in range(ws.config["max_attempts"]):
        ws.bump_attempt(env.PHASE, u["id"])
    assert run_job(step_tools.install(ws, ("target",))) == 0
    a = step_tools.install(ws, ("target",))
    assert a["action"] == "stop" and "tak-other-xyz" in a["why"]


def test_verify_recipe_refuses_a_tool_not_on_this_machine(ws):
    from tak.phases.analyze import recipecheck
    probs: list = []
    recipecheck._tools(ws, "target", {"tools": ["sh", TOOL]}, probs)
    assert len(probs) == 1 and "[recipe.tools]" in str(probs[0]) and TOOL in str(probs[0]) and "sh," not in str(probs[0])
    assert recipecheck.shape_problems("target", {"tools": "cargo"}) and \
        any("`tools`" in p for p in recipecheck.shape_problems("target", {"tools": "cargo"}))


def test_a_tool_the_run_installed_is_on_this_machine_for_every_step_that_asks(ws, tmp_path):
    """A tool an installer put in the run's book may have no command on PATH (a library, a package: it passed its
    own check). The recipe's check knew it as there; the check of a drafted profile and of a kept suite's config
    asked PATH alone and called it missing, in the same run."""
    from tak.phases.analyze import drafts
    from tak.testing import kept
    lang = tmp_path / "lang.toml"
    lang.write_text(f'[source]\nlang = "{ws.langs[0]}"\ntools = ["sh", "{TOOL}"]\n')

    def said():
        return [p for p in [*drafts.lang_problems(ws, lang, ws.langs[0])[0],
                            *kept.schema(ws, {"path": "tests"}, {"suite": "tests", "needs": ["sh", TOOL]})] if TOOL in p]
    assert env.absent(ws, ["sh", TOOL]) == [TOOL] and env.absent(None, ["sh", TOOL]) == [TOOL]
    assert len(said()) == 2
    write_json(env.book_path(ws), {"tools": {TOOL: {"how": "installed", "check": "", "unit": "env.source.1"}}})
    assert env.absent(ws, ["sh", TOOL]) == [] and env.absent(None, [TOOL]) == [TOOL] and env.absent(ws, None) == []
    assert said() == []


def test_hints_off_profiles_ask_for_no_tool(ws, monkeypatch):
    """With hints off a profile has no tools: only the run's own word (analysis, recipes, asks) says what is needed."""
    real = ws.profile
    prof = dataclasses.replace(real, source=dataclasses.replace(real.source, tools=[]),
                               target=dataclasses.replace(real.target, tools=[], check="", test=""))
    monkeypatch.setattr(type(ws), "profile", property(lambda self: prof))
    assert [m for m in toolneeds.missing_tools(ws) if m["group"] in ("source", "target")] == []


# ---------------------------------------------------------------- the unit
def test_yolo_sends_an_env_installer_and_a_passing_answer_goes_into_the_book(ws, monkeypatch):
    _yolo(ws)
    _needs(monkeypatch, "source")
    a = step_tools.install(ws, ("source",))
    assert a["action"] == "workflow"
    (u,) = units_of(a)
    assert u["agent"] == "env-installer" and u["id"].startswith("env.source.")
    assert env.unit(ws, u["id"])["tools"][0]["tool"] == TOOL
    assert main(["brief", "env", u["id"], "--ws", str(ws.root)]) == 0
    _answer(ws, u["id"])
    assert main(["verify", "env", u["id"].split(".", 1)[1], "--ws", str(ws.root)]) == 0
    assert ws.is_done(env.PHASE, u["id"])
    assert shutil.which(TOOL) and TOOL in env.book(ws)["tools"]
    assert env.book(ws)["tools"][TOOL]["version"] == "fake 1.2.3"     # read from its check when not given
    assert step_tools.install(ws, ("source",)) is None                      # nothing missing any more


@pytest.mark.parametrize("over, check", [
    ({"commands": ["sudo apt-get install fake"]}, "env.no_sudo"),
    ({"path": ["/usr/local/bin"]}, "env.paths"),
    ({"check": "false"}, "env.tool_runs"),
])
def test_an_answer_is_refused_for_sudo_a_folder_elsewhere_or_a_tool_that_does_not_run(ws, monkeypatch, over, check):
    _yolo(ws)
    _needs(monkeypatch, "gen")
    (u,) = units_of(step_tools.install(ws, ("gen",)))
    _answer(ws, u["id"], **over)
    from tak.phases.analyze import envcheck
    r = envcheck.verify(ws, u["id"])
    assert not r["ok"] and any(f"[{check}]" in str(e) for e in r["errors"])
    assert TOOL not in env.book(ws)["tools"]


def test_out_of_tries_the_run_stops_and_names_the_tool(ws, monkeypatch):
    _yolo(ws)
    _needs(monkeypatch, "gen")
    (u,) = units_of(step_tools.install(ws, ("gen",)))
    for _ in range(ws.config["max_attempts"]):
        ws.bump_attempt(env.PHASE, u["id"])
    assert run_job(step_tools.install(ws, ("gen",))) == 0
    a = step_tools.install(ws, ("gen",))
    assert a["action"] == "stop" and TOOL in a["why"]


def test_a_kept_suites_runner_out_of_tries_is_a_line_not_a_stop(ws, monkeypatch):
    _yolo(ws)
    _needs(monkeypatch, "kept")
    (u,) = units_of(step_tools.install(ws, ("kept",)))
    for _ in range(ws.config["max_attempts"]):
        ws.bump_attempt(env.PHASE, u["id"])
    assert run_job(step_tools.install(ws, ("kept",))) == 0
    assert step_tools.install(ws, ("kept",)) is None
    assert any(x["unit"] == u["id"] and x.get("not_run") for x in trust.lines(ws))


LIB = "npm package fakelib (^1.0)"


def test_a_library_is_checked_by_its_own_check_and_found_in_the_book(ws):
    """Accept an installed package when its explicit check passes, even if it provides no executable on PATH."""
    _yolo(ws)
    write_json(env.wanted_dir(ws) / "kept.bench.json", {"tools": [{"tool": LIB, "why": "the bench requires it"}]})
    (u,) = units_of(step_tools.wanted(ws))
    lib = env.prefix(ws) / "wanted" / "node_modules" / "fakelib"
    lib.mkdir(parents=True)
    write_json(env.answer_path(ws, u["id"]), {"tools": [{"tool": LIB, "commands": ["npm install fakelib"],
                                                         "source": "the test", "check": f"test -d {lib}"}]})
    from tak.phases.analyze import envcheck
    assert envcheck.verify(ws, u["id"])["ok"]
    assert LIB in env.book(ws)["tools"] and all(m["tool"] != LIB for m in toolneeds.missing_tools(ws))
    assert step_tools.wanted(ws) is None                                  # no new unit for it


def test_a_library_with_no_check_is_told_to_give_one(ws):
    _yolo(ws)
    write_json(env.wanted_dir(ws) / "u1.json", {"tools": [{"tool": LIB, "why": "x"}]})
    (u,) = units_of(step_tools.wanted(ws))
    write_json(env.answer_path(ws, u["id"]), {"tools": [{"tool": LIB, "commands": ["npm install fakelib"],
                                                         "source": "the test"}]})
    from tak.phases.analyze import envcheck
    r = envcheck.verify(ws, u["id"])
    assert not r["ok"] and "needs a `check`" in " ".join(r["errors"])


def test_an_agents_ask_out_of_tries_is_a_line_not_a_stop(ws):
    """The unit that asked goes on without the tool (and fails its own tries if it truly needs it); a kept suite
    that asked does not run. No step stops the whole run for it."""
    _yolo(ws)
    write_json(env.wanted_dir(ws) / "kept.bench.json", {"tools": [{"tool": LIB, "why": "x"}]})
    (u,) = units_of(step_tools.wanted(ws))
    for _ in range(ws.config["max_attempts"]):
        ws.bump_attempt(env.PHASE, u["id"])
    assert run_job(step_tools.wanted(ws)) == 0
    assert step_tools.wanted(ws) is None
    (w,) = [x for x in trust.lines(ws) if x["unit"] == u["id"]]
    assert w["kind"] == "env.tools_not_installed" and w.get("not_run") and "asked" in w["next"]
    assert "goes on without it" in brief(ws, env.PHASE, u["id"])


def test_an_agents_ask_is_installed_before_the_next_step(ws):
    _yolo(ws)
    from tak.phases.machine import next_action
    write_json(env.wanted_dir(ws) / "u1.json", {"tools": [{"tool": TOOL, "why": "it builds the target"}]})
    a = next_action(ws)
    assert a["action"] == "workflow" and [u["agent"] for u in units_of(a)] == ["env-installer"]
    assert units_of(a)[0]["id"].startswith("env.wanted.")


def test_a_unit_that_asked_for_a_tool_waits_and_its_return_is_not_a_try(ws):
    """Its return waits on the env-installer (dispatch.waiting), until the tool is there or the installer gave up:
    then its returns count again (a unit never waits for ever)."""
    from tak.driver import dispatch
    _yolo(ws)
    write_json(env.wanted_dir(ws) / "u1.json", {"tools": [{"tool": TOOL, "why": "it builds the target"}]})
    assert env.asks_open(ws, "u1") and dispatch.waiting(ws, "implement", "u1")
    assert not env.asks_open(ws, "u2")
    (u,) = units_of(step_tools.wanted(ws))
    for _ in range(ws.config["max_attempts"]):
        ws.bump_attempt(env.PHASE, u["id"])
    assert not env.asks_open(ws, "u1")                               # the installer gave up
    _yolo(ws, False)
    assert not env.asks_open(ws, "u1")


def test_without_yolo_an_ask_is_not_read(ws):
    write_json(env.wanted_dir(ws) / "u1.json", {"tools": [{"tool": TOOL, "why": "x"}]})
    assert step_tools.wanted(ws) is None


def test_the_brief_says_how_to_ask_only_in_yolo(ws):
    from tak.phases.common.briefing import _common
    assert "wanted" not in _common(ws)
    _yolo(ws)
    assert str(env.wanted_dir(ws)) in _common(ws)


# ---------------------------------------------------------------- the stops
def _source_tools(ws, monkeypatch, names):
    real = ws.profile
    prof = dataclasses.replace(real, source=dataclasses.replace(real.source, tools=list(names)))
    monkeypatch.setattr(type(ws), "profile", property(lambda self: prof))
    ws.state["phase"] = "analyze"
    ws.state["analyze"] = {}
    ws.save()


def test_without_yolo_a_missing_source_tool_stops_with_words_of_no_machine(ws, monkeypatch):
    _source_tools(ws, monkeypatch, [TOOL])
    a = step_analyze._analyze(ws)
    assert a["action"] == "stop" and TOOL in a["why"]
    assert ".local/opt" not in a["fix"] and "micromamba" not in a["fix"] and "--yolo" in a["fix"]


def test_with_yolo_a_missing_source_tool_goes_to_an_installer(ws, monkeypatch):
    _yolo(ws)
    _source_tools(ws, monkeypatch, [TOOL])
    a = step_analyze._analyze(ws)
    assert a["action"] == "workflow" and units_of(a)[0]["agent"] == "env-installer"


def test_codewiki_that_reads_none_of_the_files_is_no_stop(ws, monkeypatch):
    from tak.driver import docs
    shutil.rmtree(ws.source_docs)
    ws.state["phase"] = "docs"
    ws.save()
    monkeypatch.setattr(docs, "codewiki_bin", lambda w: "/x/codewiki")
    monkeypatch.setattr(docs, "cannot_read", lambda b, exts: "the installed CodeWiki reads none of ['.zz']")
    assert step_analyze._docs(ws) is None
    assert docs.finished(ws.source_docs) and json.loads((ws.source_docs / "module_tree.json").read_text()) == {}
    assert ws.state["phase"] == "deps"
    assert any(x["unit"] == "codewiki" and "reads none" in x["errors"][0] for x in trust.lines(ws))


def test_no_codewiki_without_yolo_is_a_stop_not_a_crash(ws, monkeypatch):
    from tak.core.util import TakError
    from tak.driver import docs
    shutil.rmtree(ws.source_docs)

    def gone(w):
        raise TakError("codewiki not found")
    monkeypatch.setattr(docs, "codewiki_bin", gone)
    a = step_analyze._docs(ws)
    assert a["action"] == "stop" and "codewiki" in a["fix"]


# ---------------------------------------------------------------- no machine in the kit
def test_kit_code_names_no_path_of_one_machine():
    hits = []
    for d in ("tak", "profiles", "scripts", "skills", "agents", "hooks", "workflows", "bin", "tests/fixtures"):
        for p in (ROOT / d).rglob("*"):
            if p.is_file() and p.suffix in (".py", ".sh", ".md", ".toml", ".js", ".layout", "") \
                    and "__pycache__" not in p.parts:
                t = p.read_text(errors="replace")
                hits += [f"{p.relative_to(ROOT)}: {w}" for w in ("/mnt/ssd1", ".local/opt") if w in t]
    assert hits == []
