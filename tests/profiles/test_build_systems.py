"""The kit's build system profiles (profiles/builds/): each loads; cmake's `parallel` check reads the order between
targets and the rules of each target from a build folder (hand-written files: no cmake needed); make's `recipes`
check reads make's database of a makefile."""

import shutil
import subprocess
import sys

import pytest
from conftest import ROOT, profiles_at

from tak.profiles import cards, pairs

PARALLEL = ROOT / "profiles" / "builds" / "cmake" / "parallel.py"
RECIPES = ROOT / "profiles" / "builds" / "make" / "recipes.py"
NAMES = sorted(p.parent.name for p in (ROOT / "profiles" / "builds").glob("*/build.toml"))


@pytest.mark.parametrize("name", NAMES)
def test_build_system_loads(name):
    profiles_at(ROOT / "profiles")
    b = cards.load_build_system(name)
    assert b.detect and b.rules.is_file()
    for c in b.checks:
        assert "{folder}" in c.command and c.what and c.fix


def test_a_bad_build_system_profile_is_refused(tmp_path):
    (tmp_path / "builds" / "x").mkdir(parents=True)
    (tmp_path / "builds" / "x" / "build.toml").write_text('[build]\ndetect = ["a/../b"]\n')
    profiles_at(tmp_path)
    with pytest.raises(pairs.TakError, match="detect"):
        cards.load_build_system("x")
    with pytest.raises(pairs.TakError, match="unknown build system"):
        cards.load_build_system("y")


def target(folder, d, rules):
    f = folder / d / "build.make"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(".SUFFIXES:\n% : %,v\n\ncmake_force:\n.PHONY : cmake_force\n\n" + rules)


def run(folder, script=PARALLEL):
    r = subprocess.run([sys.executable, "-I", str(script), str(folder)], capture_output=True, text=True, check=False)
    assert r.returncode == 0, r.stderr
    return r.stdout.splitlines()


GEN = ("gen/out.a: /src/a.rs\ngen/out.a: /src/b.rs\n\t@echo build\n\tcargo build\n\n"
       "gen/out.bin: gen/out.a\n\t@$(CMAKE_COMMAND) -E touch_nocreate gen/out.bin\n\n")


def test_parallel_reads_order_and_rules(tmp_path):
    b = tmp_path / "b"
    (b / "CMakeFiles").mkdir(parents=True)
    target(b, "src/CMakeFiles/lib_cargo.dir", "src/CMakeFiles/lib_cargo: gen/out.a\n\n" + GEN)
    # the shared library's target: the rule of out.a copied in, and its own rule (a dependency line with no recipe
    # of its own is no rule)
    target(b, "src/CMakeFiles/lib_shared.dir", "src/libx.so: gen/out.a\n\t$(CC) -shared\n\n" + GEN
           + "gen/only-a-dep: gen/out.a\n\nlater: x\n")
    target(b, "src/CMakeFiles/other.dir", "src/other.txt: x\n\t# a comment\n\ttouch other\n")
    mk2 = b / "CMakeFiles" / "Makefile2"

    mk2.write_text("src/all: src/CMakeFiles/lib_cargo.dir/all\nsrc/all: src/CMakeFiles/lib_shared.dir/all\n"
                   "src/CMakeFiles/lib_cargo.dir/all:\n\t$(MAKE) x\n")
    assert run(b) == ["gen/out.a (built by src/CMakeFiles/lib_cargo.dir and src/CMakeFiles/lib_shared.dir)",
                      "gen/out.bin (built by src/CMakeFiles/lib_cargo.dir and src/CMakeFiles/lib_shared.dir)"]
    # add_dependencies(lib_shared lib_cargo): ordered
    mk2.write_text("src/CMakeFiles/lib_shared.dir/all: src/CMakeFiles/lib_cargo.dir/all\n")
    assert run(b) == []
    # ordered through a third target
    mk2.write_text("src/CMakeFiles/lib_shared.dir/all: src/CMakeFiles/other.dir/all\n"
                   "src/CMakeFiles/other.dir/all: src/CMakeFiles/lib_cargo.dir/all\n")
    assert run(b) == []
    # no Makefile2 (Ninja, another generator): nothing to say
    mk2.unlink()
    assert run(b) == []


MAKEFILE = """all: libx.a cli use gen.a gen.b x.o y.o
libx.a cli: src.rs
\tcargo build --release
use: libx.a
\ttouch use
gen.a gen.b &: src.rs
\tgenerate both
x.o y.o: common.h
\tcc -c $*.c -o $@
old.c old.h: old.intermediate ;
first second: src.rs
\tdo-it
second: first
.PHONY: clean distclean
clean distclean:
\trm -f *.o
"""


@pytest.mark.skipif(not shutil.which("make"), reason="needs GNU make")
def test_recipes_reads_make_database(tmp_path):
    """`a b: deps` with a recipe that does not name its target runs it once per file under `make -j` (make names the
    recipe's line); grouped
    targets, a recipe naming $@ or $*, an empty recipe, a target waiting for the other and .PHONY ones are fine."""
    (tmp_path / "Makefile").write_text(MAKEFILE)
    (tmp_path / "src.rs").write_text("")
    assert run(tmp_path, RECIPES) == ["libx.a and cli (one recipe, Makefile:3)"]
    assert sorted(p.name for p in tmp_path.iterdir()) == ["Makefile", "src.rs"]      # nothing built
    (tmp_path / "Makefile").write_text("include missing.mk\n")
    r = subprocess.run([sys.executable, "-I", str(RECIPES), str(tmp_path)], capture_output=True, text=True, check=False)
    assert r.returncode == 0 and r.stdout == ""                                       # make prints its database still


def test_build_folders_by_detect(tmp_path):
    """A folder is a build folder of every profile it holds a `detect` file of, a path below it too."""
    from tak.testing import deliver
    profiles_at(ROOT / "profiles")
    for f in ("Makefile", "config.status", "sub/CMakeCache.txt", "sub/Makefile", "m/meson-private/coredata.dat",
              ".git/Makefile"):
        (tmp_path / f).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / f).write_text("")
    got = sorted((s.name, p.relative_to(tmp_path).as_posix()) for s, p in deliver.install.build_folders(tmp_path))
    assert got == [("autotools", "."), ("cmake", "sub"), ("make", "."), ("make", "sub"), ("meson", "m")]
