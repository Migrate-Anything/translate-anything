"""Compose boundary layers from the source language's input face and the target's output face."""
import shutil
from pathlib import Path

import pytest
import tomllib
from conftest import profiles_at

from tak.core.util import TakError
from tak.profiles import cards, folder, pairs, profilecheck

ROOT = Path(__file__).resolve().parents[2]

FAKE = '''
[target]
lang = "zz"
exts = [".zig"]
[[target.out_faces]]
way = "c-abi"
summary = "export fn with C names in a static library"
build_types = ["static"]
artifact = "out/lib{package}.a"
build_cmd = "zig build-lib -static {package}.zig"
link_libs = "-lc"
unsafe_allowed_in = ["export/**"]
'''


@pytest.fixture
def kit(tmp_path):
    d = tmp_path / "profiles"
    shutil.copytree(ROOT / "profiles", d)
    for name, text in (("zz", FAKE), ("bare", '[target]\nlang = "bare"\nexts = [".b"]\n')):
        (d / "targets" / name).mkdir()
        (d / "targets" / name / "target.toml").write_text(text)
    profiles_at(d)
    return d


@pytest.fixture
def real():
    profiles_at(ROOT / "profiles")


def test_the_cards_hold_nothing_of_a_target(real):
    for kind in ("c-abi", "binding"):
        b = cards.load_boundary(kind)
        assert not (b.build_types or b.artifact or b.crates or b.unsafe_allowed_in
                    or b.library_fix or b.facade_dir or b.build_cmd), kind
        assert b.caller_langs and b.linkages and b.export_check


def test_rust_gets_the_values_of_its_c_abi_face(real):
    """Preserve the C-to-Rust boundary values when composing faces."""
    b = cards.load_boundary("c-abi", "rust")
    assert b.exports and b.build_types == ["rlib", "staticlib"] and b.artifact == "release/lib{package}.a"
    assert b.unsafe_allowed_in == ["src/ffi/**"] and b.crates == ["libc"] and b.link_libs == "-lpthread -ldl -lm"
    assert b.build_cmd == "cargo build --release -p {package}"
    assert "core::ffi" in b.std_only and "--gc-sections" in b.library_fix and "pthread_*" in b.library_imports_runtime
    assert b.rules.name == "export-c-rules.md" and b.rules.is_file() and b.hybrid.is_file()


def test_rusts_binding_face_has_the_values_the_card_had_and_a_build(real):
    b = cards.load_boundary("binding", "rust")
    assert cards.serves(b, "rust") and b.build_types == ["rlib", "staticlib"] and b.facade_dir == "src/ffi/include"
    assert b.artifact == "release/lib{package}.a" and b.crates == ["cxx", "cxx-build"]
    assert b.build_cmd and "-lstdc++" in b.link_libs                 # The mixed-build note includes the composed boundary values.
    assert b.rules.name == "binding-rules.md" and b.rules.is_file() and b.hybrid.name == "binding-hybrid.md"
    assert "drop_hint" and b.drop_hint                                 # read by the final wire brief (facade_dir)


def test_go_has_a_c_abi_face_so_the_card_serves_it(real):
    c = cards.load_boundary("c-abi", "go")
    assert cards.serves(c, "go") and "c-archive" in c.build_cmd and c.artifact and c.link_libs
    assert not cards.serves(cards.load_boundary("binding"), "go")    # no C++ facade face
    assert cards.serves(c, "rust")


def test_every_kit_profile_s_faces_are_valid(real):
    """Every target and language the kit has (a target with no face is served by a program of it)."""
    for tf in sorted((ROOT / "profiles" / "targets").glob("*/target.toml")):
        assert profilecheck.target_problems(pairs.target_of(folder.read_toml(tf), tf), tf) == [], tf
    for lf in sorted((ROOT / "profiles" / "langs").glob("*/lang.toml")):
        if lf.parent.name.startswith("_"):
            continue
        lang = lf.parent.name
        raw = tomllib.loads(lf.read_text())["source"]
        side = pairs.Side(**raw)
        assert side.in_faces and profilecheck.side_problems(side) == [], lang


def test_a_matching_pair_shares_a_way_word(real):
    """C -> Go: C's in face c-abi meets Go's out face c-abi. Python -> Rust: python-module. JS -> TS: node-module."""
    def ways(lang, target):
        raw = tomllib.loads((ROOT / "profiles" / "langs" / lang / "lang.toml").read_text())["source"]
        return {f["way"] for f in raw["in_faces"]} & {f["way"] for f in cards.target_faces(target)}
    assert ways("c", "go") == {"c-abi"} and ways("python", "rust") == {"python-module", "c-abi"}
    assert ways("js", "ts") == {"node-module"} and ways("js", "rust") == set()     # the process way, then


def test_another_target_with_a_face_is_served_and_has_its_own_values(kit):
    c = cards.load_boundary("c-abi", "zz")
    assert cards.serves(c, "zz") and c.artifact == "out/lib{package}.a" and c.build_types == ["static"]
    assert c.build_cmd.startswith("zig ") and c.link_libs == "-lc" and not c.crates
    assert c.rules == c.dir / "RULES.md" and c.hybrid == c.dir / "hybrid.md"     # no rules file of its own: generic
    assert cards.serves(c, "rust")


def test_a_target_without_a_face_is_not_served(kit):
    c = cards.load_boundary("c-abi")
    assert not cards.serves(c, "bare")
    assert not cards.serves(cards.load_boundary("binding"), "zz")


def test_bad_faces_are_refused(tmp_path):
    for bad, why in [('[[target.out_faces]]\nway = "a"\nsummary = "s"\nzzz = 1', "zzz is not a key"),
                     ('[[target.out_faces]]\nsummary = "s"', "way is needed"),
                     ('[[target.out_faces]]\nway = "a"\nsummary = "s"\ncrates = "libc"', "crates is a list"),
                     ('[[target.out_faces]]\nway = "a"\nsummary = "s"\nrules = "nope.md"', "no file"),
                     (('[[target.out_faces]]\nway = "a"\nsummary = "s"\n[[target.out_faces]]\nway = "a"\n'
                       'summary = "t"'), "there twice")]:
        raw = tomllib.loads('[target]\nlang = "x"\nexts = [".x"]\n' + bad)
        with pytest.raises(TakError, match=why):
            pairs.target_of(raw, tmp_path / "target.toml")
    side = pairs.Side(lang="x", in_faces=[{"way": "c-abi"}])
    assert any("in_faces[0]" in p for p in profilecheck.side_problems(side))
