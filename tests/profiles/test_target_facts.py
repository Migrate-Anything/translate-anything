"""facts of the target language live in the profile, and a wrong field is refused when the profile loads."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from conftest import ROOT

from tak.boundary import layout
from tak.core import lexical
from tak.core.util import TakError
from tak.phases.build import plancheck
from tak.profiles import folder, pairs
from tak.source import materials
from tak.source.analyze import imports


def target(**over):
    raw = folder.read_toml(ROOT / "profiles/targets/rust/target.toml")
    raw["target"].update(over)
    return pairs.target_of(raw, ROOT / "profiles/targets/rust/target.toml")


def fake_ws(layout_table=None, **t):
    tg = SimpleNamespace(layout=layout_table or {}, manifest="", manifest_names=[], manifest_name_fold="", exts=[".x"],
                         out_dir="bin", skip_dirs=["vendor"], lang="x", pkg_word="", **t)
    from tak.profiles.pairs import Target
    tg.fold = lambda n: Target.fold(tg, n)
    ws = SimpleNamespace(profile=SimpleNamespace(target=tg), module="my-mod", target=None, tak=Path("/nonexistent"))
    ws.top = ws
    return ws


@pytest.mark.parametrize("field,value", [("forbidden", ["ok", "(bad"]), ("red_flags", {"a": "[z-a]"}),
                                         ("crate_use_regex", "{crate")])
def test_a_regex_that_does_not_compile_is_refused_at_load(field, value):
    with pytest.raises(TakError) as e:
        target(**{field: value})
    assert field in str(e.value)


def test_a_wrong_layout_table_or_lexical_table_is_refused():
    lay = dict(folder.read_toml(ROOT / "profiles/targets/rust/target.toml")["target"]["layout"])
    for bad, word in (({**lay, "field": "assert {nope}"}, "placeholder"), ({**lay, "mod_regex": "(x"}, "mod_regex"),
                      ({**lay, "bogus": 1}, "not a key"), ({k: v for k, v in lay.items() if k != "file"}, "missing")):
        with pytest.raises(TakError, match=word):
            target(layout=bad)
    with pytest.raises(TakError, match="not a key"):
        target(lexical={"line_comment": ["//"]})                    # a typo is not read as C
    with pytest.raises(TakError, match="open and a close"):
        target(lexical={"strings": [{"open": '"'}]})


def test_a_target_with_no_layout_table_writes_no_layout_checks():
    ws = fake_ws()
    assert layout.layout_name(ws) == "" and layout.layout_path(ws) is None and layout.package_of("a/src/ffi/x.rs", "") is None
    assert layout.unusable(ws) == frozenset()


def test_a_target_names_its_own_export_layer_and_layout_file():
    ws = fake_ws({"export_dir": "native/export", "file": "layout.go"})
    assert layout.layout_name(ws) == "native/export/layout.go"
    assert layout.package_of("m/native/export/t.go", "native/export") == "m/"
    assert layout.package_of("m/src/ffi/t.go", "native/export") is None


def test_the_manifest_keys_that_name_the_package_come_from_the_profile(tmp_path):
    ws = fake_ws()
    t = ws.profile.target
    t.manifest, t.manifest_names, t.manifest_name_fold = "package.json", ["name"], "-"
    ws.target = tmp_path
    (tmp_path / "my-mod").mkdir()
    (tmp_path / "my-mod/package.json").write_text(json.dumps({"name": "my_mod"}))
    assert plancheck.crate_name_problems(ws) == []
    (tmp_path / "my-mod/package.json").write_text(json.dumps({"name": "other"}))
    assert "names the package ['other']: ROOT's plan says `my-mod`" in plancheck.crate_name_problems(ws)[0]
    t.manifest_names = []                                          # a target with no keys is not checked
    assert plancheck.crate_name_problems(ws) == []


def test_non_code_files_leave_out_the_targets_own_build_folders(monkeypatch):
    ws = fake_ws()
    from tak.source import repo
    monkeypatch.setattr(repo, "listed", lambda _t: ["a.x", "bin/app", "vendor/y.md", "p/vendor/z.md",
                                                    "target/keep.md", "docs/r.md"])
    assert materials.target_noncode(ws) == ["target/keep.md", "docs/r.md"]


def test_the_file_that_stands_for_its_folder_is_each_languages_own():
    files = ["a/__init__.py", "b/index.ts", "b/other.ts"]
    assert imports.Resolver(files, None, ("__init__",))._at("a") == "a/__init__.py"
    assert imports.Resolver(files, None, ())._at("a") is None          # no profile says so: a folder is not a file
    assert imports.Resolver(files, None, ("index",))._at("b") == "b/index.ts"


def test_the_lexical_table_reads_each_languages_comments_and_strings():
    rust = target().lexical
    assert lexical.strip('x /* a /* b */ c */ y r##"a "# b"## z', rust) == 'x  y r##""## z'
    go = pairs.target_of(folder.read_toml(ROOT / "profiles/targets/go/target.toml"), ROOT / "profiles/targets/go/target.toml").lexical
    assert lexical.strip("a `x // y\nz` b // c", go) == "a `\n` b "
    assert lexical.strip("a /* x */ b -- c", {"line_comments": ["--"], "block_comments": [["/*", "*/"]]}) == "a  b "
    assert lexical.noise("a // c\n'x' \"s\"", {"line_comments": ["--"]}) == "a // c\n'x' \"s\""   # no `//` here
