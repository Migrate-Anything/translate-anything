"""Which packages the target's code uses is what the recipe's `packages` command lists: the
same for every package system, the kit's four readers (cargo, gomod, npm, jpms) only drafts of it. A target the kit
has no reader for is checked through the agent's command; a recipe without one leaves the packages not measured,
and says so."""
import sys

from helpers.deps import finish_list
from helpers.flow import plan, write

from tak.cli import main
from tak.core.util import read_json, write_json
from tak.phases.build.verify import dep_problems, with_advice
from tak.phases.deps import depsmd, depsreport
from tak.run import recipe, targetpkgs
from tak.units.plan import Unit

PY = sys.executable
# a package system the kit knows nothing of: each `deps.txt` names one package a line
LIST = """import json, pathlib
out = []
for f in sorted(pathlib.Path('.').rglob('deps.txt')):
    out += [{"name": n.strip(), "file": f.as_posix()} for n in f.read_text().splitlines() if n.strip()]
print(json.dumps({"packages": out}))
"""


def _recipe(ws, packages=None):
    """A frozen target recipe with this `packages` command (None: none), its list script in the recipe's folder."""
    d = recipe.files_dir(ws, "target")
    d.mkdir(parents=True, exist_ok=True)
    (d / "list.py").write_text(LIST)
    write_json(recipe.path(ws, "target"), {"exts": [".rs"], **({"packages": packages} if packages else {})})


def _std_only(ws, on=True):
    st = read_json(ws.state_path)
    st["config"]["std_only"] = on
    write_json(ws.state_path, st)
    ws._state = None


def _locked(ws):
    assert main(["deps", "scan", "--ws", str(ws.root)]) == 0
    finish_list(ws)
    depsmd.freeze(ws)
    plan(ws, "ROOT", {"target_module": "", "integration_files": ["deps.txt"], "extra_packages": ["okpkg"]})
    plan(ws, "Config", {"target_module": "src/config.rs", "owned_files": ["src/config.rs", "sub/deps.txt"]})
    write(ws, "src/config.rs", "pub fn load() {}\n")
    return (Unit("int.ROOT", "int", "ROOT", ["deps.txt"]),
            Unit("Config", "impl", "Config", ["src/config.rs", "sub/deps.txt"]))


def test_a_package_system_with_no_kit_reader_is_checked_through_the_recipe(pyws):
    ws = pyws
    root, cfg = _locked(ws)
    _recipe(ws, {"cmd": f"{PY} {{recipe}}/list.py", "reader": "json", "files": ["deps.txt"]})
    write(ws, "deps.txt", "okpkg\nbadpkg\n")
    write(ws, "sub/deps.txt", "otherbad\n")
    got, why = targetpkgs.list_packages(ws, ws.target)
    assert why == "" and {(e["name"], e["file"]) for e in got} == {("okpkg", "deps.txt"), ("badpkg", "deps.txt"),
                                                                   ("otherbad", "sub/deps.txt")}
    probs = dep_problems(ws, root)          # each unit is told of the packages its own files name
    assert len(probs) == 1 and "deps.txt depends on `badpkg`" in probs[0] and "okpkg" not in probs[0]
    probs = dep_problems(ws, cfg)
    assert len(probs) == 1 and "sub/deps.txt depends on `otherbad`" in probs[0]
    # std_only (the user's word): each unit fails for every package its own files name, allowed ones too
    _std_only(ws)
    assert sorted(p.check for p in dep_problems(ws, root)) == ["std_only", "std_only"]
    assert [p.check for p in dep_problems(ws, cfg)] == ["std_only"]
    assert "Still there now (3)" in "\n".join(depsreport.section(ws))


def test_a_recipe_without_a_packages_command_leaves_them_not_measured(pyws):
    ws = pyws
    root, _ = _locked(ws)
    _recipe(ws, None)
    write(ws, "deps.txt", "badpkg\n")
    got, why = targetpkgs.list_packages(ws, ws.target)
    assert got is None and "no `packages` command" in why
    assert dep_problems(ws, root) == []
    _std_only(ws)
    assert with_advice(dep_problems, ws, root) == []
    sec = "\n".join(depsreport.section(ws))
    assert "Not measured: the target's recipe has no `packages` command" in sec and "None" not in sec


def test_the_profile_drafts_the_command_and_its_reader_is_the_kits_script(pyws):
    """Before the recipe is frozen (and as the recipe-writer's hint), the profile's [target.packages] is the draft:
    the kit's cargo reader beside the profile (packages/cargo.py), reading the folder it runs in."""
    ws = pyws
    t = ws.profile_hints.target
    d = recipe.package_draft(t)
    assert d["reader"] == "json" and d["files"] == ["Cargo.toml", "Cargo.lock"] and "packages/cargo.py" in d["cmd"]
    assert recipe.draft(ws, "target")["packages"] == d
    write(ws, "Cargo.toml", '[package]\nname = "t"\n[dependencies]\nserde = "1"\nlocal = { path = "local" }\n')
    got, _ = targetpkgs.list_packages(ws, ws.target)
    assert [(e["name"], e["file"], e["direct"]) for e in got] == [("serde", "Cargo.toml", True)]
