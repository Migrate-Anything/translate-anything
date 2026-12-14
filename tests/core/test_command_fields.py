"""Require every command executed from a profile to have a corresponding recipe field."""
import ast
import dataclasses
from pathlib import Path

from conftest import ROOT

from tak.profiles.pairs import Side, Target
from tak.run import recipe

FIELDS = {f.name for f in dataclasses.fields(Target)} | {f.name for f in dataclasses.fields(Side)}
# what runs a command in tak's code: the process helpers, and tak's own wrappers of them
RUNNERS = {"run", "run_proc", "Popen", "check_output", "check_call", "call", "_sh", "_run", "_exec", "_spike_run",
           "sh", "exec_case", "run_entry"}


def _name(call: ast.Call) -> str:
    f = call.func
    return f.attr if isinstance(f, ast.Attribute) else f.id if isinstance(f, ast.Name) else ""


def _value(node, alias: dict, getters: dict) -> set[str]:
    """The fields a value IS (not every field it touches): `t.check`, `t.check.format(...)`, `getattr(t, "check")`,
    a name assigned from one, a getter's call, and the parts of a string or a list built from them. `b.object_info`
    of a boundary `b` loaded with `t.lang`, or `d / (name + t.exts[0])`, is no field's command."""
    if isinstance(node, ast.Attribute):
        return {node.attr} if node.attr in FIELDS else set()
    if isinstance(node, ast.Name):
        return set(alias.get(node.id, ()))
    if isinstance(node, ast.Call):
        if isinstance(node.func, ast.Attribute):              # a method of a value: t.check.format(...), cmd.strip()
            return _value(node.func.value, alias, getters)
        if _name(node) == "getattr" and len(node.args) > 1 and isinstance(node.args[1], ast.Constant):
            return {node.args[1].value} & FIELDS
        return set(getters.get(_name(node), ()))
    parts = (node.values if isinstance(node, ast.JoinedStr) else [node.value] if isinstance(node, ast.FormattedValue)
             else [node.left, node.right] if isinstance(node, ast.BinOp) else node.elts
             if isinstance(node, (ast.List, ast.Tuple)) else [node.body, node.orelse] if isinstance(node, ast.IfExp)
             else node.values if isinstance(node, ast.BoolOp) else [])
    return set().union(*(_value(p, alias, getters) for p in parts))


def run_fields(text: str) -> dict[str, list[str]]:
    """The profile fields a module passes to a command runner: field -> the functions that do. A name assigned from
    a field, or a call of a function of the module that returns one (fmt.command), counts as the field."""
    tree = ast.parse(text)
    fns = [fn for fn in ast.walk(tree) if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef))]
    getters = {fn.name: set().union(*(_value(r.value, {}, {}) for r in ast.walk(fn)
                                      if isinstance(r, ast.Return) and r.value)) for fn in fns}
    out: dict[str, list[str]] = {}
    for fn in fns:
        def fields_of(node, alias) -> set[str]:
            return _value(node, alias, getters)
        alias: dict[str, set[str]] = {}
        for n in ast.walk(fn):
            if isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name) \
                    and (got := fields_of(n.value, alias)):
                alias.setdefault(n.targets[0].id, set()).update(got)
        for n in ast.walk(fn):
            if isinstance(n, ast.Call) and _name(n) in RUNNERS:       # the command is a positional argument
                for f in set().union(*(fields_of(a, alias) for a in n.args)):     # (an env given by keyword)
                    out.setdefault(f, []).append(fn.name)
    return out


def _keyed() -> set[str]:
    return {*recipe.TARGET_FIELDS.values(), *recipe.SOURCE_FIELDS.values(),
            *(f for fs in recipe.READER_FIELDS.values() for f in fs)}


def test_the_finder_sees_a_field_run_as_a_command():
    code = '''
def a(ws):
    run(ws.profile.target.fmt_fix, shell=True)
def b(ws):
    cmd = ws.profile.target.example_run.format(dir=1)
    _sh(ws, cmd, ".", {})
def command(ws):
    return getattr(ws.profile.target, "symbols", "")
def c(ws):
    run(["sh", "-c", command(ws)])
def d(ws):
    run(cmd, env=ws.profile.target.run_env)        # an env, not a command
'''
    assert set(run_fields(code)) == {"fmt_fix", "example_run", "symbols"}


def test_every_field_tak_runs_has_a_key_of_the_recipe_or_a_reason():
    found: dict[str, list[str]] = {}
    for p in sorted((ROOT / "tak").rglob("*.py")):
        for f, fns in run_fields(p.read_text()).items():
            found.setdefault(f, []).extend(f"{p.relative_to(ROOT)}:{fn}" for fn in fns)
    keyed = _keyed()
    loose = {f: w for f, w in found.items() if f not in keyed and f not in recipe.NO_RECIPE_KEY}
    assert not loose, ("profile fields tak runs as a command with no key of the recipe (give it one in "
                       f"tak/run/recipe.py, or say why it needs none in NO_RECIPE_KEY): {loose}")
    assert {"check", "fmt_fix", "spike_install"} <= set(found) | keyed
    for f, why in recipe.NO_RECIPE_KEY.items():
        assert f in FIELDS and f not in keyed and len(why) >= 40, f


def test_the_profile_drafts_the_new_keys_back():
    """A profile's fetch and format commands draft the recipe's `fetch` and `format` (hints on: the runs of before
    run the same commands until a recipe is frozen)."""
    t = Target(lang="x", spike_install="npm install", spike_env={"A": "{deps}"}, fmt_fix="fmt -w {files}",
               tools=["fmt"])
    d = recipe.draft_of("target", t)
    assert d["fetch"] == {"cmd": "npm install", "env": {"A": "{deps}"}} and d["format"] == {"cmd": "fmt -w {files}"}
    assert d["tools"] == ["fmt"] and recipe.unknown_places("target", d) == []
    assert Path(ROOT / "tak" / "testing" / "target" / "fmt.py").read_text().count("shlex.split") == 0   # no tool read from words
