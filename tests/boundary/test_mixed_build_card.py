"""the mixed build is a pair. The build system's card (profiles/builds/<name>/RULES.md, mixed.md) says how to run
an outside command and link a ready-made static library, with placeholders; the target's c-abi out face fills them."""
import shutil
from pathlib import Path
from types import SimpleNamespace

import pytest
from conftest import profiles_at

from tak.boundary import exportlayer
from tak.core.util import TakError
from tak.profiles import cards

ROOT = Path(__file__).resolve().parents[2]
ZIG = {"build_cmd": "zig build-lib -static zmod", "artifact": "$TAK_TARGET_DIR/out/libzmod.a", "link_flags": "-lc"}


@pytest.fixture
def kit(tmp_path):
    d = tmp_path / "profiles"
    shutil.copytree(ROOT / "profiles", d)
    profiles_at(d)
    return d


@pytest.mark.parametrize("name", ["make", "cmake", "meson", "autotools"])
def test_a_card_has_no_tool_of_one_target_and_the_target_fills_it(name):
    s = cards.load_build_system(name)
    assert s.mixed and s.in_repo
    raw = s.rules.read_text() + (s.dir / s.mixed).read_text()
    assert "cargo" not in raw.lower() and "rust" not in raw.lower()
    out = s.notes(ZIG, mixed=True)
    assert "zig build-lib -static zmod" in out or name in ("autotools", "meson")      # the command sits in a rule
    assert "$TAK_TARGET_DIR/out/libzmod.a" in out and "-lc" in out
    assert "cargo" not in out and not [h for h in cards._HOLE.findall(out)]           # no hole left


def test_the_deliverer_gets_the_rules_only(kit):
    s = cards.load_build_system("make")
    assert "touch $@" in s.notes(ZIG) and "Linking a ready-made" not in s.notes(ZIG)


def test_a_bad_card_is_refused(kit):
    f = kit / "builds" / "make"
    (f / "mixed.md").write_text("link {nonsense} here")
    with pytest.raises(TakError, match="placeholder"):
        cards.load_build_system("make")
    (f / "mixed.md").unlink()
    with pytest.raises(TakError, match="no file"):
        cards.load_build_system("make")


def test_the_package_name_folds_as_the_target_says(tmp_path):
    def ws(fold):
        from tak.profiles.pairs import Target
        t = SimpleNamespace(manifest_name_fold=fold)
        t.fold = lambda n: Target.fold(t, n)
        w = SimpleNamespace(module="a-b.c", tak=tmp_path, profile=SimpleNamespace(target=t))
        w.top = w
        return w
    assert exportlayer.package_name(ws("-")) == "a_b.c" and exportlayer.package_name(ws("-.")) == "a_b_c"
    assert exportlayer.package_name(ws("")) == "a-b.c"
    # the name is ROOT's plan's when it says one: the module's id is only the draft
    import json
    p = tmp_path / "modules" / "a-b.c" / "plan" / "ROOT.json"
    p.parent.mkdir(parents=True)
    p.write_text(json.dumps({"node": "ROOT", "package": {"dir": "crates/ab", "name": "ab-core"}}))
    assert exportlayer.package_name(ws("-")) == "ab_core"
