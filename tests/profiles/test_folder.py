"""Every reader of the profiles sees the folder in use (tak/profiles/folder.py).

A run reads its own copy of the profiles. The folder used to be a variable of tak/profiles/pairs.py that a command
set while it ran; a file that imported the variable at its top kept the kit's folder for good, and the run then read
the kit's profiles with no error to show it. Now the folder is asked from a function. What this file holds:
- each kit function that asks for the folder is called here inside a run's command, and reads the run's copy
  (`READERS`), or is named with the reason it is not called (`NOT_CALLED`); a new reader fails the test until it is
  in one of the two;
- the kit's own cards (providers, agent programs) are still read from the kit;
- no file but folder.py touches the folder's own names, and no kit file asks for the folder while it loads.
"""
import ast
from pathlib import Path

import pytest
from conftest import ROOT

from tak.boundary import linkage
from tak.driver.programs import harness
from tak.phases.analyze import brief_analysis as source_brief
from tak.phases.analyze import drafts
from tak.profiles import cards, folder, pairs
from tak.run import runcopy
from tak.source import analyze

MOD = "tak.profiles.folder"
ASK = ("profiles_dir", "names", "lang_toml", "target_toml")     # the functions of folder.py that give the folder
                                                                # in use, or a path or a listing of it
ASK_KIT = ("kit_profiles_dir",)                                 # ... and the kit's own
BASE_AT = {"names": 2, "lang_toml": 1, "target_toml": 1}        # the place of their `base`: with one given, the
                                                                # call reads that folder, not the one in use


def mark(copy: Path) -> None:
    """Put a language, a target, a bridge and a card of each kind, all named zz, into a run's copy: nothing of
    the suite's own profiles has them."""
    def put(rel: str, text: str) -> None:
        (copy / rel).parent.mkdir(parents=True, exist_ok=True)
        (copy / rel).write_text(text)
    t = copy / "bridges" / "_template" / "RULES.md"
    t.write_text(t.read_text() + "\n## Zz heading\n")
    with folder.use(copy):
        card = "".join(f'{k} = "x"\n' for k in pairs.semantic_keys())
    put("langs/zz/lang.toml", '[source]\nlang = "zz"\nexts = [".zz"]\nmanifests = ["zz.lock"]\n'
                              'build_files = ["zz.build"]\n\n[semantics]\n' + card)
    put("langs/zzbare/lang.toml", '[source]\nlang = "zzbare"\nexts = [".zzb"]\n')
    put("targets/zz/target.toml", '[target]\nlang = "zz"\ngitignore = ["zz-out/"]\n'
                                  'out_faces = [{ way = "zz-way", summary = "s" }]\n')
    put("bridges/zz-rust/RULES.md", "# zz to rust\n")
    put("boundaries/zz-way/boundary.toml", '[boundary]\nsummary = "a zz edge"\n')
    put("builds/zz/build.toml", '[build]\ndetect = ["zz.build"]\nin_repo = ["zz.repo"]\n')
    put("grammars/zz/tool.toml", '[tool]\nkind = "lr"\n')
    put("providers/zz/provider.toml", '[provider]\ndown = ["zz is down"]\n')
    r = copy / "langs" / "rust" / "lang.toml"
    r.write_text(r.read_text() + '\n[semantics]\nzz = "ZZ CARD"\n')


def _quiet(fn):
    """A probe's answer; a card or a language that is not there (outside the run's command) is a plain no."""
    try:
        return bool(fn())
    except Exception:  # noqa: BLE001
        return False


# kit function that asks for the folder in use -> does it read the copy `c` of the run `ws`? (true only inside a
# command of that run; a private function is reached through the public one that calls it)
READERS = {
    "tak.profiles.cards:grammar_tool_names": lambda ws, c: "zz" in cards.grammar_tool_names(),
    "tak.profiles.cards:boundary_kinds": lambda ws, c: "zz-way" in cards.boundary_kinds(),
    "tak.profiles.cards:build_system_names": lambda ws, c: "zz" in cards.build_system_names(),
    "tak.profiles.pairs:lang_folders": lambda ws, c: pairs.lang_folders().get("zz") == "zz",
    "tak.profiles.pairs:bridge_headings": lambda ws, c: "Zz heading" in pairs.bridge_headings(),
    "tak.profiles.pairs:card_problems": lambda ws, c: bool(pairs.card_problems("zzbare", "zzbare")),
    "tak.profiles.pairs:composable": lambda ws, c: pairs.composable("zz", "zz"),
    "tak.profiles.pairs:_lang_file": lambda ws, c: pairs.has_profile("zz"),
    "tak.profiles.pairs:_bridge": lambda ws, c: pairs.has_bridge("zz", "rust"),
    "tak.profiles.pairs:pending_profile":
        lambda ws, c: pairs.pending_profile("zznone", "zz", ws.drafts).target_dir == c / "targets" / "zz",
    "tak.profiles.cards:target_faces": lambda ws, c: [f["way"] for f in cards.target_faces("zz")] == ["zz-way"],
    "tak.profiles.pairs:target_gitignore": lambda ws, c: pairs.target_gitignore("zz") == ["zz-out/"],
    "tak.profiles.pairs:_load_one": lambda ws, c: (
        (p := pairs.load_profile("zz", "rust")).source.exts == [".zz"] and p.target_dir == c / "targets" / "rust"
        and p.bridge_dir == c / "bridges" / "zz-rust"),
    "tak.profiles.cards:load_grammar_tool": lambda ws, c: cards.load_grammar_tool("zz").dir == c / "grammars" / "zz",
    "tak.profiles.cards:load_boundary": lambda ws, c: (
        (b := cards.load_boundary("zz-way", "zz")).dir == c / "boundaries" / "zz-way"
        and b.target_dir == c / "targets" / "zz" and b.exports),
    "tak.profiles.cards:load_build_system": lambda ws, c: cards.load_build_system("zz").dir == c / "builds" / "zz",
    "tak.boundary.linkage:boundaries": lambda ws, c: "zz-way" in [b.kind for b in linkage.boundaries()],
    "tak.source.analyze.base:source_tables":
        lambda ws, c: "zz" in [x["lang"] for x in analyze.base.source_tables()],
    "tak.source.analyze.base:build_file_globs":
        lambda ws, c: {"zz.build", "zz.repo"} <= set(analyze.base.build_file_globs()),
    "tak.phases.analyze.brief_analysis:_nearest_bridges":
        lambda ws, c: source_brief._nearest_bridges("zz", "rust")[0] == c / "bridges" / "zz-rust" / "RULES.md",
    "tak.phases.analyze.drafts:card_copy_problems":
        lambda ws, c: bool(drafts.card_copy_problems(ws, "## Zz heading\nZZ CARD\n")),
}
NOT_CALLED = {
    "tak.run.runcopy:make": "copies the folder in use into a new run, at init (tests/profiles/test_runcopy.py)",
    "tak.run.runcopy:active": "the switch itself: it names the folder it leaves as the kit's own",
    "tak.cli.targetcheck:verify_target": "the default of its `root`; then it works on a copy of that",
    "tak.cli.targetcheck:verify_pair": "the default of its `root`",
    "tak.phases.analyze.brief_analysis:_draft": "writes the folder's path into the profile-writer's brief",
    "tak.cli.report.snapshot:run_paths": "writes the folder as a word in a snapshot",
}
# kit function that asks for the kit's own folder -> does it still read the kit `k` inside a run's command?
KIT_READERS = {
    "tak.profiles.cards:providers_dir": lambda ws, k: cards.providers_dir() == k / "providers",
    "tak.profiles.cards:provider_cards": lambda ws, k: (
        bool(cards.provider_cards()) and "zz" not in cards.provider_cards()
        and "zz is down" not in cards.provider_rules()["down"]),
    "tak.driver.programs.harness:cards_dir": lambda ws, k: harness.cards_dir() == k / "harnesses",
}
KIT_NOT_CALLED = {
    "tak.phases.analyze.drafts:promote": "writes a draft into the kit's folder",
    "tak.cli.report.snapshot:run_paths": "writes the folder as a word in a snapshot",
}


def test_inside_a_runs_command_every_reader_reads_the_runs_copy(ws):
    copy, kit = runcopy.copy_dir(ws), folder.profiles_dir()
    mark(copy)

    def seen() -> dict:
        return {k: _quiet(lambda fn=fn: fn(ws, copy)) for k, fn in READERS.items()}
    assert not any(seen().values()), "a mark of the copy is in the suite's own profiles"
    with runcopy.active(str(ws.root)):
        inside = seen()
        assert folder.profiles_dir() == copy and folder.kit_profiles_dir() == kit and folder.reads_copy()
        kits = {k: fn(ws, kit) for k, fn in KIT_READERS.items()}
    assert all(inside.values()), f"read the kit's folder, not the run's copy: {[k for k, v in inside.items() if not v]}"
    assert all(kits.values()), f"read the run's copy, not the kit's own folder: {[k for k, v in kits.items() if not v]}"
    assert not any(seen().values()), "the folder is not the kit's again after the command"
    assert folder.profiles_dir() == kit == folder.kit_profiles_dir() and not folder.reads_copy()


def test_use_gives_the_folder_back_and_leaves_the_kits_own_alone(tmp_path):
    was = folder.profiles_dir()
    a, b = tmp_path / "a", tmp_path / "b"
    with folder.use(a):
        assert folder.profiles_dir() == a and folder.kit_profiles_dir() == a and not folder.reads_copy()
        with folder.use(b, kit=a):
            assert folder.profiles_dir() == b and folder.kit_profiles_dir() == a and folder.reads_copy()
            with folder.use(tmp_path):                  # a check's own folder inside a run: the kit's stays
                assert folder.profiles_dir() == tmp_path and folder.kit_profiles_dir() == a
        assert folder.profiles_dir() == a and not folder.reads_copy()
    with pytest.raises(RuntimeError), folder.use(b, kit=b):
        raise RuntimeError
    assert folder.profiles_dir() == was == folder.kit_profiles_dir() and not folder.reads_copy()


# ------------------------------------------------------------------ what the files say (read with ast, not run)
def _files(*tops: str):
    for top in tops:
        for f in sorted((ROOT / top).rglob("*.py")):
            if "fixtures" not in f.parts:
                yield f, ast.parse(f.read_text())


def _names_of_the_module(tree: ast.AST) -> tuple[set[str], dict[str, str]]:
    """How a file names folder.py: (the names it gives the module, {a name it imports from it: the function})."""
    mods, funcs = set(), {}
    for n in ast.walk(tree):
        if isinstance(n, ast.ImportFrom) and n.module == "tak.profiles":
            mods |= {a.asname or a.name for a in n.names if a.name == "folder"}
        elif isinstance(n, ast.ImportFrom) and n.module == MOD:
            funcs |= {a.asname or a.name: a.name for a in n.names}
        elif isinstance(n, ast.Import):
            mods |= {a.asname or a.name for a in n.names if a.name == MOD}
    return mods, funcs


def _asked(node: ast.AST, mods: set[str], funcs: dict[str, str]) -> str:
    """The function of folder.py a call asks, else ''; also '' for a call that names another folder (`base`)."""
    if not isinstance(node, ast.Call):
        return ""
    f = node.func
    name = f.attr if isinstance(f, ast.Attribute) and ast.unparse(f.value) in mods else \
        funcs.get(f.id, "") if isinstance(f, ast.Name) else ""
    based = name in BASE_AT and (len(node.args) > BASE_AT[name] or any(k.arg == "base" for k in node.keywords))
    return "" if based else name


def _askers(names: tuple[str, ...]) -> tuple[set[str], list[str]]:
    """(the kit's functions that ask folder.py one of `names`: "module:function", the outermost one; the places
    that ask while the file loads: at the top, in a class body, a default value or a decorator)."""
    inside, at_load = set(), []
    for f, tree in _files("tak"):
        if f == ROOT / "tak" / "profiles" / "folder.py":
            continue
        mods, funcs = _names_of_the_module(tree)
        module = ".".join(f.relative_to(ROOT).with_suffix("").parts)

        def walk(node, fn, module=module, mods=mods, funcs=funcs, f=f):
            if _asked(node, mods, funcs) in names:
                if fn:
                    inside.add(f"{module}:{fn}")
                else:
                    at_load.append(f"{f.relative_to(ROOT)}:{node.lineno}")
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                for x in [*node.decorator_list, *node.args.defaults, *node.args.kw_defaults]:
                    if x is not None:
                        walk(x, fn)
                for x in node.body:
                    walk(x, fn or node.name)
            elif isinstance(node, ast.Lambda):
                for x in [*node.args.defaults, *node.args.kw_defaults]:
                    if x is not None:
                        walk(x, fn)
                walk(node.body, fn or "<lambda>")
            else:
                for x in ast.iter_child_nodes(node):
                    walk(x, fn)
        walk(tree, "")
    return inside, at_load


def test_every_function_that_asks_for_the_folder_is_called_above():
    inside, _ = _askers(ASK)
    assert not set(READERS) & set(NOT_CALLED)
    assert inside == set(READERS) | set(NOT_CALLED), (
        "the kit's functions that ask for the profiles folder in use are not the ones this file knows. Give a new "
        "one a probe in READERS (it must read a run's copy inside the run's command), or name it in NOT_CALLED with "
        f"the reason; new: {sorted(inside - set(READERS) - set(NOT_CALLED))}, "
        f"gone: {sorted((set(READERS) | set(NOT_CALLED)) - inside)}")
    kit, _ = _askers(ASK_KIT)
    assert kit == set(KIT_READERS) | set(KIT_NOT_CALLED), (
        f"the same for the kit's own folder (KIT_READERS, KIT_NOT_CALLED); new: "
        f"{sorted(kit - set(KIT_READERS) - set(KIT_NOT_CALLED))}, "
        f"gone: {sorted((set(KIT_READERS) | set(KIT_NOT_CALLED)) - kit)}")


def test_no_kit_file_asks_for_the_folder_while_it_loads():
    _, at_load = _askers((*ASK, *ASK_KIT))
    assert not at_load, ("these ask for the profiles folder when the file loads, so they keep the kit's folder for "
                         "the whole command and never see a run's copy; ask inside the function that reads:\n  "
                         + "\n  ".join(at_load))


def test_only_folder_py_touches_its_own_names():
    bad = []
    for f, tree in _files("tak", "tests", "scripts"):
        if f == ROOT / "tak" / "profiles" / "folder.py":
            continue
        mods, funcs = _names_of_the_module(tree)
        where = f.relative_to(ROOT)
        bad += [f"{where}: imports {v}" for v in funcs.values() if v.startswith("_")]
        for n in ast.walk(tree):
            if isinstance(n, ast.Attribute) and n.attr.startswith("_") and ast.unparse(n.value) in mods:
                bad.append(f"{where}:{n.lineno}: {ast.unparse(n)}")
            elif isinstance(n, ast.Constant) and isinstance(n.value, str) and f"{MOD}._" in n.value:
                bad.append(f"{where}:{n.lineno}: {n.value!r}")
    assert not bad, ("the folder in use is set with folder.use(...) and read with folder.profiles_dir(); a name "
                     "of folder.py that starts with `_` is its own:\n  " + "\n  ".join(bad))
