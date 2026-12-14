"""every command of a recipe is run from one filled copy (recipe.resolved: `{recipe}` is
the folder of its own files), each command has the placeholders tak fills there (recipe.PLACES), and every reader tak
has is in one table (tak/testing/readers.py) that `tak parse`, the brief, the recipe's check and the profiles' check
read."""
import json
import sys

import pytest
import tomllib
from conftest import FAKE, ROOT
from helpers.fake_answers import CARGO, NEXTEST

from tak.core.util import write_json
from tak.phases.analyze import recipecheck
from tak.run import recipe
from tak.testing import readers

PY = sys.executable


def _checks(r) -> set[str]:
    return {e.split("]")[0].lstrip("[") for e in r["errors"]}


def _spy(monkeypatch) -> list[str]:
    """Every command the check runs, still run."""
    ran, real = [], recipecheck._sh

    def sh(ws, cmd, *a, **k):
        ran.append(cmd)
        return real(ws, cmd, *a, **k)
    monkeypatch.setattr(recipecheck, "_sh", sh)
    return ran


def _script(d, name, text):
    d.mkdir(parents=True, exist_ok=True)
    (d / name).write_text(text)


# ---------------------------------------------------------------- 16a: {recipe} filled in every command
def test_target_commands_that_call_the_recipes_own_scripts_run_filled(ws, monkeypatch):
    """Each command of the target, and each reader, calls a script of the recipe by {recipe}: the check runs them
    with the draft's folder, and once frozen the run reads them with the frozen folder."""
    d = recipe.files_dir(ws, "target", draft=True)
    _script(d, "build.sh", f'exec {PY} {FAKE}/fakecheck.py "$@"\n')
    _script(d, "test.sh", f'exec {PY} {FAKE}/faketest.py "$@"\n')
    _script(d, "list.sh", "echo adds; echo fails\n")
    _script(d, "lread.py", "import json, sys\nprint(json.dumps({'tests': [{'name': w, 'path': 'calc/eval_tests'} "
                           "for w in sys.stdin.read().split()]}))\n")       # the path the test reader gives
    _script(d, "run.sh", 'sh "$1"\n')
    s = d / "sample"
    _script(s / "src", "lib.rs", "pub fn add() {}\n")
    write_json(s / ".fake_tests.json", {"adds": True, "fails": False})
    _script(s, "prog.sh", "echo ok\n")
    write_json(recipe.draft_path(ws, "target"), {
        "exts": [".rs"], "build": {"cmd": "sh {recipe}/build.sh", "reader": {"cmd": CARGO}},
        "test": {"cmd": "sh {recipe}/test.sh", "reader": {"cmd": NEXTEST}},
        "list_tests": {"cmd": "sh {recipe}/list.sh {scope}", "reader": {"cmd": f"{PY} {{recipe}}/lread.py"}},
        "run_program": {"cmd": "sh {recipe}/run.sh {file}"},
        "sample": {"bad": {"file": "src/lib.rs", "text": "COMPILE_ERROR\n"},
                   "tests": [{"name": "adds", "status": "pass"}, {"name": "fails", "status": "fail"}],
                   "program": {"file": "prog.sh", "prints": "ok"}}})
    ran = _spy(monkeypatch)
    r = recipecheck.verify(ws, "target")
    assert r["ok"], r["errors"]
    assert ran and not [c for c in ran if "{recipe}" in c]
    assert all(str(d) in c for c in ran if "build.sh" in c or "test.sh" in c)
    frozen = str(recipe.files_dir(ws, "target"))
    t = ws.profile.target
    assert t.check == f"sh {frozen}/build.sh" and t.test_list["parser"] == f"cmd:{PY} {frozen}/lread.py"
    assert "{recipe}" in recipe.load(ws, "target")["build"]["cmd"]      # the file keeps the word; reading fills it


def test_the_source_test_command_and_its_reader_run_filled(ws, monkeypatch):
    """Expand the source recipe path before running its test-list command."""
    d = recipe.files_dir(ws, "source", draft=True)
    _script(d, "run.sh", "echo a=pass; echo b=fail\n")
    _script(d, "read.py", "import json, sys\nprint(json.dumps({'tests': [{'name': w.split('=')[0], 'status': "
                          "w.split('=')[1]} for w in sys.stdin.read().split()]}))\n")
    _script(d / "sample", "p.py", "print('ok')\n")
    write_json(recipe.draft_path(ws, "source"), {
        "run_program": {"cmd": f"{PY} {{file}}"},
        "test": {"cmd": "cd {src} && sh {recipe}/run.sh", "reader": {"cmd": f"{PY} {{recipe}}/read.py"}},
        "sample": {"program": {"file": "p.py", "prints": "ok"}}})
    ran = _spy(monkeypatch)
    r = recipecheck.verify(ws, "source")
    assert r["ok"], r["errors"]
    assert r["ran"]["tests"] == 2
    assert not [c for c in ran if "{" in c]


def test_the_delivery_builds_of_the_recipe_are_read_filled(ws):
    from tak.testing import deliver
    recipe.path(ws, "source").parent.mkdir(parents=True, exist_ok=True)
    recipe.path(ws, "source").write_text(json.dumps({"deliver": {"lib": ["sh {recipe}/install.sh {prefix}"]}}))
    assert deliver.commands.recipe_commands(ws) == {"lib": [f"sh {recipe.files_dir(ws, 'source')}/install.sh {{prefix}}"]}


def test_a_folder_left_unfilled_is_the_kits_bug_not_the_writers(ws):
    r = recipecheck._sh(ws, "node {recipe}/run.js", ws.root, None)
    assert r["exit"] == "kit" and "kit bug" in r["stderr"] and "{recipe}" in r["stderr"]
    from tak.run import trust
    assert any(x.get("kind") == "analyze.recipe_unfilled" for x in trust.lines(ws))


# ---------------------------------------------------------------- placeholders a command gets
def test_a_placeholder_tak_does_not_fill_there_goes_back_with_the_names_it_fills(ws):
    d = recipe.files_dir(ws, "source", draft=True) / "sample"
    _script(d, "p.py", "print('ok')\n")
    write_json(recipe.draft_path(ws, "source"), {"run_program": {"cmd": f"{PY} {{file}} {{target}}"},
                                                 "sample": {"program": {"file": "p.py", "prints": "ok"}}})
    r = recipecheck.verify(ws, "source")
    assert "recipe.placeholder" in _checks(r)
    why = next(e for e in r["errors"] if "recipe.placeholder" in e)
    assert "{target}" in why and "{env}" in why and "{flags}" in why


def test_a_shell_variable_or_a_brace_meant_as_text_is_no_placeholder():
    rec = {"build": {"cmd": "awk '{print}' x; echo ${HOME}"},
           "list_tests": {"cmd": "go test -list . {scope}", "targets": "go list -f '{{.Dir}}' ./..."},
           "run_program": {"cmd": "sh {file} '{{x}}'"}}
    assert recipe.unknown_places("target", rec) == []
    assert recipe.unknown_places("target", {"build": {"cmd": "make {scope}"}})     # a name tak fills elsewhere


TARGETS = sorted(p.parent.name for p in (ROOT / "profiles" / "targets").glob("*/target.toml"))


def _loaded(tgt: str):
    from tak.profiles import pairs
    d = ROOT / "profiles" / "targets" / tgt
    return pairs.Profile(source=pairs.Side(lang="x", exts=[]), target=pairs._target_file(tgt, d / "target.toml"),
                         target_dir=d, bridge_dir=d)       # as a run loads it: a script's path filled


@pytest.mark.parametrize("tgt", TARGETS)
def test_every_target_profile_drafts_a_recipe_with_only_the_placeholders_tak_fills(tgt):
    assert recipe.unknown_places("target", recipe.draft_of("target", _loaded(tgt).target)) == []


@pytest.mark.parametrize("tgt", TARGETS)
def test_a_target_profiles_draft_has_no_name_the_writer_must_guess(tgt):
    """The draft's commands and files hold only the names tak fills when it runs them: the profile's own folder
    ({target_dir}) and the kit's ({kit}) are filled in, and no word like <crate> in a file's path stands for a value
    tak never fills (a command may hold such a word as its text: a C# project's <TargetFramework>; a build reader's
    regex and the sample program are not commands)."""
    import re
    d = recipe.draft_of("target", _loaded(tgt).target)
    for keys, v in recipe._strings(d):
        if recipe.place_of("target", keys) is None:
            continue
        assert "{target_dir}" not in v and "{kit}" not in v, (keys, v)
        if keys[-1] == "file":
            assert not re.search(r"<[A-Za-z_][\w-]*>", v), (keys, v)


@pytest.mark.parametrize("tgt", TARGETS)
def test_the_test_and_list_commands_tak_runs_are_the_same_once_filled_at_load(tgt):
    """The profile's folder filled when it is loaded gives the very command tak filled when it ran it."""
    import shlex

    from tak.testing.translated.testcmd import test_command
    d = ROOT / "profiles" / "targets" / tgt
    raw = tomllib.loads((d / "target.toml").read_text())["target"]
    t = _loaded(tgt).target
    q = shlex.quote(str(d))
    if raw.get("test"):
        assert test_command(t, d, "F") == test_command(
            type(t)(lang=t.lang, test=raw["test"]), d, "F") and "{target_dir}" not in t.test
    for k in ("cmd", "targets"):
        if (raw.get("test_list") or {}).get(k):
            assert t.test_list[k] == raw["test_list"][k].replace("{target_dir}", q)


@pytest.mark.parametrize("lang", sorted(p.parent.name for p in (ROOT / "profiles" / "langs").glob("*/lang.toml")
                                         if not p.parent.name.startswith("_")))
def test_every_source_profile_drafts_a_recipe_with_only_the_placeholders_tak_fills(lang):
    from tak.profiles.folder import read_toml
    from tak.profiles.pairs import Profile, Side, Target
    p = Profile(source=Side(**read_toml(ROOT / "profiles" / "langs" / lang / "lang.toml")["source"]),
                target=Target(lang="x"), target_dir=ROOT, bridge_dir=ROOT)      # a reader script's path filled
    assert recipe.unknown_places("source", recipe.draft_of("source", p.source)) == []


def test_the_brief_lists_the_readers_and_placeholders_from_the_tables(ws):
    from tak.phases.analyze.brief_recipe import brief
    b = brief(ws, "recipe.target")
    assert "node_list_junit" in b and "junit_list" in b and "`test.cmd`: {recipe} {filter}" in b
    assert "{target_dir}" not in b.split("## The placeholders")[1].split("##")[0]
    assert "node_list_junit" in brief(ws, "recipe.source")


# ---------------------------------------------------------------- 16b: one table of readers
def _walk(v, side, f, out):
    if isinstance(v, dict):
        for k, x in v.items():
            if k == "test_parser" and x:
                out.append((side, "test", x, f))
            elif k == "diagnostics" and x:
                out.append((side, "build", x, f))
            elif k == "test_list" and isinstance(x, dict) and x.get("parser"):
                out.append((side, "list", x["parser"], f))
            else:
                _walk(x, side, f, out)


def _profile_readers():
    """(side, kind, name, file) of every reader the kit's profiles name."""
    out = []
    for side, glob in (("source", "langs/*/lang.toml"), ("target", "targets/*/target.toml")):
        for f in sorted((ROOT / "profiles").glob(glob)):
            if not f.parent.name.startswith("_"):
                _walk(tomllib.loads(f.read_text()), side, f, out)
    return out


def test_every_reader_a_profile_names_is_in_the_table():
    seen = _profile_readers()
    assert {k for _, k, _, _ in seen} >= {"test", "list", "build"}
    for side, kind, name, f in seen:
        if not name.startswith("cmd:"):
            assert name in readers.names(kind, side), (f, kind, name)


def test_a_reader_name_is_one_kind():
    rows = readers.table()
    assert len({r["name"] for r in rows}) == len(rows)


def test_a_reader_tak_does_not_have_goes_back_with_the_names_it_has():
    why = readers.unknown("target", {"list_tests": {"cmd": "x", "reader": "go_list_json"},
                                     "test": {"reader": {"cmd": "r"}}})
    assert len(why) == 1 and "junit_list" in why[0]
    assert readers.unknown("target", {"list_tests": {"reader": "junit_list"}}) == []


def test_tak_parse_knows_every_reader_and_reads_a_list(ws, capsys, tmp_path):
    """Expose list readers through tak parse so recipe writers can discover valid list_tests readers."""
    from tak.cli import main
    assert main(["parse", "--list"]) == 0
    rows = json.loads(capsys.readouterr().out)
    node = next(r for r in rows if r["name"] == "node_list_junit" and r["kind"] == "list")
    assert node["sides"] == ["target", "source"]
    assert set(node["needs"]) == {"target"} and "targets" in node["needs"]["target"]   # the source's runs without
    out = tmp_path / "list.out"
    out.write_text('<testsuites><testsuite name="calc_test.go"><testcase name="TestAdd" file="calc_test.go"/>'
                   '<testcase name="TestSub" file="calc_test.go"/></testsuite></testsuites>\n')
    assert main(["parse", "junit_list", str(out), "--ws", str(ws.root)]) == 0
    assert [t["name"] for t in json.loads(capsys.readouterr().out)["tests"]] == ["TestAdd", "TestSub"]
    assert main(["parse", "nope"]) != 0


def test_the_target_brief_hints_the_draft_with_its_sample_program(ws):
    """The kit's [sample] of the target reaches the recipe-writer inside the draft (`recipe.draft`, its `files` the
    program to write); there is no hint of its own any more (`recipe.probe`)."""
    import json

    from tak.phases.table import brief
    from tak.run import hints, runcopy
    t = runcopy.copy_dir(ws) / "targets" / "rust" / "target.toml"
    t.write_text(t.read_text() + '\n[sample]\nbad = { file = "src/lib.rs", text = "!", sibling = "src/u.rs" }\n'
                 'tests = [{ name = "a", status = "pass", path = "p" }, { name = "b", status = "fail" }]\n'
                 'stub = { fn = "{marker}" }\n[sample.files]\n"src/lib.rs" = "pub fn a() {}\\n"\n')
    with runcopy.active(str(ws.root)):
        ws._profile_hints = None
        b = brief(ws, "analyze", "recipe.target")
        got = json.loads(hints.path(ws, "analyze", "recipe.target").read_text())
    assert "### `recipe.draft` (from" in b and "sample folder" in b and "recipe.probe" not in b
    draft = got["recipe.draft"]["data"]
    assert draft["sample"] == {"bad": {"file": "src/lib.rs", "text": "!"}, "files": {"src/lib.rs": "pub fn a() {}\n"},
                               "tests": [{"name": "a", "status": "pass"}, {"name": "b", "status": "fail"}]}
