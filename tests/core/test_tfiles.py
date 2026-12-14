"""Which files of the target are the product is tak's own answer (tak/testing/target/tfiles.py), not the answer of the
target's .gitignore, a file of the code that an agent writes again as it likes."""

import json
import shutil
import subprocess

import pytest
from conftest import profiles_at
from helpers.core import commit_all
from helpers.core import target_as as _target

from tak.core import git
from tak.profiles.pairs import Target
from tak.testing import deliver
from tak.testing.target import tfiles


def _put(ws, files: dict) -> None:
    for f, text in files.items():
        (ws.target / f).parent.mkdir(parents=True, exist_ok=True)
        (ws.target / f).write_text(text)


def _tree(repo, ref: str = "HEAD") -> set[str]:
    out = subprocess.run(["git", "ls-tree", "-r", "-z", "--name-only", ref], cwd=repo, capture_output=True, text=True,
                         check=True).stdout
    return {f for f in out.split("\0") if f}


CODE = {"Cargo.toml": "[package]\n", "src/lib.rs": "pub fn f() {}\n"}


def test_the_lines_are_the_profiles_and_the_build_folder(ws, monkeypatch):
    assert tfiles.excludes(ws) == ["/target"]                    # the profile's line and its out_dir are one
    assert (ws.target / ".git" / "info" / "exclude").read_text() == "/target\n"     # from `tak init` on
    _target(monkeypatch, gitignore=["# a note", "", "*.o", "!keep.o", " /build "], out_dir="out/")
    assert tfiles.excludes(ws) == ["*.o", "/build", "/out"]
    assert tfiles.sync(ws) == ["*.o", "/build", "/out"]
    assert (ws.target / ".git" / "info" / "exclude").read_text() == "*.o\n/build\n/out\n"


@pytest.mark.parametrize("out_dir,lines", [
    ("out", ["/out"]), ("a/b/", ["/a/b"]), ("./out", ["/out"]), ("b[1]*", ["/b\\[1]\\*"]),
    # no folder inside the target: no line for it (a line that takes the whole repo would be worse than none), and
    # tak's own tool, built where the build folder would be, keeps a line of its own
    ("", ["/.tak-out/tak-symbols"]), (".", ["/tak-symbols"]), ("/abs/out", []), ("../out", []), ("a/../..", []),
    # nor a name no line of an ignore file and no argument of a git command can hold
    ("a\nb", []), ("a\0b", [])])
def test_a_build_folder_a_recipe_names_is_a_line_only_when_it_is_a_folder_of_the_target(ws, monkeypatch, out_dir, lines):
    """A target the kit has no profile for (or a run with hints off): no line of a profile, the recipe's out_dir."""
    _target(monkeypatch, _whole=Target(lang="zz", exts=[".zz"], out_dir=out_dir))
    assert tfiles.excludes(ws) == lines


def test_a_gitignore_written_again_does_not_make_the_build_folder_the_product(ws):
    """The agent's .gitignore has a line of its own and not the profile's: the build's output is in no commit, is no
    file a measure left behind, and does not change the state of the code."""
    from tak.testing.target import buildplace
    _put(ws, {**CODE, ".gitignore": "calc\n", "target/debug/x": "bin", "calc": "bin"})
    tfiles.snapshot(ws, "tak: test round 0", tag="test-round-0")
    assert _tree(ws.target) == {".gitignore", "Cargo.toml", "src/lib.rs"}
    assert _tree(ws.target, "test-round-0") == _tree(ws.target)
    snap, state = tfiles.status(ws), buildplace.code_state(ws)
    assert snap == {}
    _put(ws, {"target/debug/y": "more", "left.txt": "by a test"})          # a measure runs: it builds, and leaves a file
    d = git.dirtied(snap, tfiles.status(ws))
    assert d == {"left.txt": "??"}
    git.put_back(ws.target, d)
    assert (ws.target / "target/debug/y").exists() and not (ws.target / "left.txt").exists()
    assert buildplace.code_state(ws) == state
    from tak.driver import watch
    assert watch._build_dirs(ws) == {".git", "target"}


@pytest.mark.parametrize("ignore", ["calc\n", "!/target\n!/target/**\n"])
def test_a_build_file_git_tracks_is_tracked_no_more(ws, ignore):
    """An earlier commit took the build folder (the .gitignore had lost its line), or the .gitignore opens it again
    (`!/target`: read before tak's lines): the next commit of tak has it no more, and it stays on the disk."""
    _put(ws, {**CODE, ".gitignore": ignore, "target/debug/x": "bin"})
    git.set_excludes(ws.target, [])
    commit_all(ws.target, "as before")
    assert "target/debug/x" in _tree(ws.target)
    tfiles.snapshot(ws, "tak: test round 1")
    assert _tree(ws.target) == {".gitignore", "Cargo.toml", "src/lib.rs"}
    assert (ws.target / "target/debug/x").read_text() == "bin"
    (ws.target / "target/debug/x").write_text("built again")
    assert tfiles.status(ws) == {}
    from tak.phases.finish import matcheck
    assert matcheck.stray(ws) == []


def test_a_run_with_no_profile_keeps_the_recipes_build_folder_out(ws, monkeypatch):
    _target(monkeypatch, _whole=Target(lang="zz", exts=[".zz"], out_dir="out"))
    _put(ws, {"a.zz": "code", "out/a.bin": "bin", "target/notes.txt": "a folder of the product here"})
    (ws.target / ".gitignore").unlink()                                    # none was written: no profile, no line
    tfiles.snapshot(ws, "tak: test round 0")
    assert _tree(ws.target) == {"a.zz", "target/notes.txt"}


def test_a_target_whose_gitignore_was_not_touched_is_committed_as_before(ws, tmp_path):
    """The .gitignore still has the profile's lines (and one the agent added): the commit holds the very same files
    as a plain `git add -A` gives."""
    _put(ws, {**CODE, "target/debug/x": "bin", ".venv/lib/x.py": "x", "notes.txt": "n", "src/deep/a.rs": "//\n"})
    with (ws.target / ".gitignore").open("a") as f:
        f.write(".venv/\n")
    twin = tmp_path / "twin"
    shutil.copytree(ws.target, twin)
    git.set_excludes(twin, [])
    commit_all(twin, "plain")
    tfiles.snapshot(ws, "tak: test round 0")
    assert git.git(ws.target, "rev-parse", "HEAD^{tree}") == git.git(twin, "rev-parse", "HEAD^{tree}")
    assert _tree(ws.target) == {".gitignore", "Cargo.toml", "src/lib.rs", "src/deep/a.rs", "notes.txt"}
    (ws.target / "notes.txt").write_text("changed")
    _put(ws, {"new.txt": "n", "target/debug/y": "bin", ".venv/lib/y.py": "y"})
    assert tfiles.status(ws) == git.status(twin) | {"notes.txt": " M", "new.txt": "??"}


# ---------------------------------------------------------------- the books: a held file is not the .gitignore's
def _books(ws, monkeypatch, owned=()):
    """A unit owns `owned` (and the code); an acceptance snippet and a registered translated test are there too."""
    from tak.core.util import write_json
    from tak.testing.acceptance import base as acc
    from tak.units import plan as uplan
    own = {f: "ROOT__u" for f in ("src/lib.rs", *owned)}
    monkeypatch.setattr(uplan, "file_owners", lambda w: dict(own) if not w.module else None)
    _put(ws, {**CODE, "examples/acc_x.rs": "fn main() {}\n", "tests/t.rs": "#[test] fn t() {}\n",
              **{f: "// owned\n" for f in owned}})
    write_json(acc.cases_dir(ws) / "x.json", {"id": "x", "target_snippet": "examples/acc_x.rs"})
    write_json(ws.tak / "tests" / "registered" / "t.json", {"unit": "t", "files": ["tests/t.rs"]})


def test_a_held_file_is_listed_and_committed_whatever_hides_it(ws, monkeypatch):
    """An agent hides files with lines of its own in the .gitignore and `git rm --cached` (a real run: two acceptance
    snippets, so that a check no longer read them): the files on tak's books are listed and committed all the same;
    a file nobody holds is the .gitignore's, as before."""
    _books(ws, monkeypatch, owned=("src/hid.rs",))
    _put(ws, {"pub/app.dll": "published", "notes.txt": "n"})
    tfiles.snapshot(ws, "tak: test round 0")
    all_ = {".gitignore", "Cargo.toml", "src/lib.rs", "src/hid.rs", "examples/acc_x.rs", "tests/t.rs", "pub/app.dll",
            "notes.txt"}
    assert _tree(ws.target) == all_ and set(tfiles.listed(ws)) == all_
    h = tfiles.held(ws)
    assert h.files == {"src/lib.rs", "src/hid.rs", "examples/acc_x.rs", "tests/t.rs"} and h.dirs == ()
    with (ws.target / ".gitignore").open("a") as f:
        f.write("examples/acc_*.rs\nsrc/hid.rs\ntests/\npub/\n")
    git.git(ws.target, "rm", "-r", "-q", "--cached", "examples", "src/hid.rs", "tests", "pub")
    assert set(git.files(ws.target)) == {".gitignore", "Cargo.toml", "src/lib.rs", "notes.txt"}      # git's answer
    assert set(tfiles.listed(ws)) == all_ - {"pub/app.dll"}          # tak's: `pub/` is nobody's, the line decides
    tfiles.snapshot(ws, "tak: test round 1")
    assert _tree(ws.target) == all_ - {"pub/app.dll"}
    (ws.target / "examples/acc_x.rs").write_text("fn main() { /* changed by a measure */ }\n")
    assert tfiles.status(ws) == {"examples/acc_x.rs": " M"}          # tracked again: a change of it is seen
    (ws.target / "src/hid.rs").unlink()                              # a held file that is gone is not brought back
    tfiles.snapshot(ws, "tak: test round 2")
    assert "src/hid.rs" not in _tree(ws.target) and "src/hid.rs" not in tfiles.listed(ws)


def test_the_books_win_over_taks_own_lines(ws, monkeypatch):
    """A unit owns a file under the folder the profile calls the build folder: it is a file of the product. The
    build's output beside it is not."""
    _books(ws, monkeypatch, owned=("target/gen/owned.rs",))
    _put(ws, {"target/debug/x": "bin"})
    assert "target/gen/owned.rs" in tfiles.listed(ws) and "target/debug/x" not in tfiles.listed(ws)
    tfiles.snapshot(ws, "tak: test round 0")
    assert "target/gen/owned.rs" in _tree(ws.target) and "target/debug/x" not in _tree(ws.target)
    (ws.target / "target/gen/owned.rs").write_text("// changed by a measure\n")
    (ws.target / "target/debug/x").write_text("built again")
    assert tfiles.status(ws) == {"target/gen/owned.rs": " M"}
    tfiles.snapshot(ws, "tak: test round 1")                         # and it stays tracked
    assert "target/gen/owned.rs" in _tree(ws.target)


def test_a_held_folder_keeps_its_listed_files_and_brings_in_no_ignored_one(ws, monkeypatch):
    """A measure names a folder (a difftest driver's): a file git lists under it is not tak's own by a line of the
    profile, and a file the .gitignore leaves out under it stays out."""
    from tak.core.util import write_json
    from tak.testing.diff import difftest
    _target(monkeypatch, gitignore=["/target", "*.bak"])
    _put(ws, {**CODE, ".gitignore": "*.tmp\n", "drv/main.rs": "fn main() {}\n", "drv/old.bak": "kept by the driver",
              "drv/junk.tmp": "j", "src/old.bak": "a backup"})
    write_json(difftest.dt_dir(ws) / "config.json", {"source_build": "", "target_build": "", "programs": {
        "dump": {"source": "dump", "target": "target/release/dump", "target_files": ["drv/"]}}})
    assert tfiles.held(ws).dirs == ("drv/",)
    git.set_excludes(ws.target, [])
    commit_all(ws.target, "as before")                           # the .bak files are tracked
    assert set(tfiles.listed(ws)) == {".gitignore", "Cargo.toml", "src/lib.rs", "drv/main.rs", "drv/old.bak"}
    tfiles.snapshot(ws, "tak: test round 0")
    assert _tree(ws.target) == {".gitignore", "Cargo.toml", "src/lib.rs", "drv/main.rs", "drv/old.bak"}
    assert (ws.target / "src/old.bak").exists()


def test_a_module_at_work_holds_its_files(mws, monkeypatch):
    """A repo split in modules has one target repo: the books are the top workspace's, each done module's, and the
    module's that is being built (its units own files before it is done)."""
    from tak.run.ws import ModuleWorkspace
    from tak.units import plan as uplan
    top = mws
    top.state["modules_done"] = ["core"]
    top.save()
    core, cli, other = (ModuleWorkspace(top, m) for m in ("core", "cli", "other"))
    monkeypatch.setattr(uplan, "file_owners", lambda w: {f"{w.module or 'top'}/a.rs": "u"})
    assert [w.module for w in tfiles.spaces(cli)] == [None, "core", "cli"]
    assert [w.module for w in tfiles.spaces(top)] == [None, "core"] == [w.module for w in tfiles.spaces(core)]
    assert tfiles.held(cli).files == {"top/a.rs", "core/a.rs", "cli/a.rs"}
    assert tfiles.repo(cli) == top.target == tfiles.repo(other)
    _put(top, {".gitignore": "cli/\n", "cli/a.rs": "//\n", "core/a.rs": "//\n", "other/a.rs": "//\n"})
    assert set(tfiles.listed(cli)) == {".gitignore", "cli/a.rs", "core/a.rs", "other/a.rs"}
    assert set(tfiles.listed(other)) == {".gitignore", "core/a.rs", "other/a.rs"}      # not on the books `other` reads


def test_the_books_are_not_read_for_a_status_with_nothing_of_taks_own(ws, monkeypatch):
    """`status` runs after every acceptance case: on the usual path it costs git alone."""
    _put(ws, {**CODE, "target/debug/x": "bin"})
    tfiles.snapshot(ws, "tak: test round 0")
    monkeypatch.setattr(tfiles, "held", lambda w: (_ for _ in ()).throw(AssertionError("the books were read")))
    assert tfiles.status(ws) == {}
    _put(ws, {"left.txt": "x", "target/debug/y": "bin"})
    (ws.target / "src/lib.rs").write_text("pub fn g() {}\n")
    assert tfiles.status(ws) == {"left.txt": "??", "src/lib.rs": " M"}


def test_reading_the_books_writes_nothing_and_takes_the_materials_plan_once_it_is_there(ws):
    from tak.core.util import write_json
    from tak.source import materials

    def tak_files():
        return sorted(str(p.relative_to(ws.tak)) for p in ws.tak.rglob("*") if p.is_file())
    before = tak_files()
    assert tfiles.held(ws).files == frozenset() and tak_files() == before
    (ws.source / "README.md").write_text("# calc\n")
    materials.inventory(ws)                                          # the materials step starts: its inventory
    write_json(materials.plan_path(ws), {"entries": [{"path": "README.md", "verdict": "rewrite", "reason": "r"},
                                                     {"path": "Makefile", "verdict": "drop", "reason": "r"}]})
    assert tfiles.held(ws).files == {"README.md"}


def test_a_path_of_the_books_outside_the_target_holds_nothing(ws, monkeypatch):
    from tak.units import plan as uplan
    monkeypatch.setattr(uplan, "file_owners", lambda w: {"/etc/passwd": "u", "../up.rs": "u", ".git/config": "u",
                                                      "./src/a.rs": "u", "": "u", "src/../src/b.rs": "u",
                                                      "src/c\n.rs": "u", "src/d\0.rs": "u"})
    assert tfiles.held(ws).files == {"src/a.rs", "src/b.rs"}
    tfiles.snapshot(ws, "tak: test round 0")                         # none of them is there: nothing to add


def test_the_code_to_format_and_a_done_modules_files_are_taks_reading(ws, monkeypatch):
    from tak.testing.target import fmt
    _books(ws, monkeypatch, owned=("src/hid.rs",))
    _put(ws, {".gitignore": "calc\nsrc/hid.rs\n", "target/debug/build/gen.rs": "// a build's output\n"})
    assert fmt.code_files(ws) == ["examples/acc_x.rs", "src/hid.rs", "src/lib.rs", "tests/t.rs"]


def test_a_change_of_held_code_in_an_ignored_folder_is_a_new_state_of_the_symbols_table(ws, monkeypatch):
    """The table of the code's names is made again when a code file changes; a folder git ignores is not looked into
    (a build's downloads), unless a file of the books is in it."""
    import os

    from tak.testing.target import symbols
    _books(ws, monkeypatch, owned=("gen/owned.rs",))
    _put(ws, {".gitignore": "calc\ngen/\nvendor/\n", "vendor/dep.rs": "// a download\n"})
    k0 = symbols._state_key(ws)
    (ws.target / "vendor/dep.rs").write_text("// another download, longer\n")
    assert symbols._state_key(ws) == k0
    (ws.target / "gen/owned.rs").write_text("// owned, and changed by its unit\n")
    os.utime(ws.target / "gen/owned.rs", ns=(1, 1))
    assert symbols._state_key(ws) != k0


# ---------------------------------------------------------------- the two warnings
def _kinds(ws) -> dict:
    from tak.run import trust
    return {x["kind"]: x for x in trust.lines(ws) if str(x.get("kind", "")).startswith("target.")}


def test_a_rule_over_a_held_file_and_tracked_build_output_are_lines_of_the_warnings(ws, monkeypatch):
    """Both are said once, for the people who read the report: nothing is stopped and nothing is sent back."""
    _books(ws, monkeypatch, owned=("src/hid.rs", "target/gen/owned.rs"))
    _put(ws, {"target/debug/x": "bin"})
    tfiles.snapshot(ws, "tak: test round 0")
    assert _kinds(ws) == {}                                           # a file a unit owns under tak's own line: no word
    _put(ws, {".gitignore": "calc\n# measures\nexamples/acc_*.rs\nsrc/hid.rs\n!/target\n!/target/**\n"})
    git.git(ws.target, "rm", "-q", "--cached", "examples/acc_x.rs", "src/hid.rs")
    git.git(ws.target, "add", "-A")                                   # as an agent's own `git add` would
    tfiles.snapshot(ws, "tak: test round 1")
    k = _kinds(ws)
    assert set(k) == {"target.held_ignored", "target.build_output_tracked"}
    hid = k["target.held_ignored"]["errors"][0]
    assert "hides 2 file(s)" in hid and "`examples/acc_x.rs` (.gitignore line 3: `examples/acc_*.rs`)" in hid
    assert "`src/hid.rs` (.gitignore line 4: `src/hid.rs`)" in hid
    assert "1 file(s)" in k["target.build_output_tracked"]["errors"][0] and "`target/debug/x`" in \
        k["target.build_output_tracked"]["errors"][0]
    assert {"examples/acc_x.rs", "src/hid.rs", "target/gen/owned.rs"} <= _tree(ws.target)
    assert "target/debug/x" not in _tree(ws.target)
    n = len(_kinds(ws))
    tfiles.snapshot(ws, "tak: test round 2")                          # the same again: no new line
    from tak.run import trust
    assert len([x for x in trust.lines(ws) if str(x.get("kind", "")).startswith("target.")]) == n
    assert all(x["action"] == "gone_on" for x in _kinds(ws).values())


def test_a_target_with_no_such_thing_gets_no_warning(ws, monkeypatch):
    _books(ws, monkeypatch)
    _put(ws, {"target/debug/x": "bin", ".venv/x.py": "x"})
    with (ws.target / ".gitignore").open("a") as f:
        f.write(".venv/\n")
    tfiles.snapshot(ws, "tak: test round 0")
    tfiles.snapshot(ws, "tak: test round 1")
    assert _kinds(ws) == {} and not [n for n in ws.state.get("notes", []) if "target:" in n["msg"]]


def test_a_file_on_no_book_is_named_and_asking_writes_nothing(ws, monkeypatch):
    """`unheld`: what a command an agent ran in the target left behind (a real run: `./prog 2>err.txt > out.txt`,
    seven files committed and delivered) and a real file no unit listed read the same to tak, so both are named and
    none is stopped. A held file, build output, the build tool's lock file and the root .gitignore are not named."""
    from tak.run import trust
    from tak.units import plan as uplan
    _books(ws, monkeypatch, owned=("Cargo.toml",))
    _put(ws, {"err.txt": "e", "sub/out.txt": "o", "include/api.h": "h", "target/debug/x": "bin", "Cargo.lock": "l",
              "sub/Cargo.lock": "l", ".venv/x.py": "x"})
    with (ws.target / ".gitignore").open("a") as f:
        f.write(".venv/\n")
    exclude = ws.target / ".git" / "info" / "exclude"
    exclude.write_text("# not tak's lines\n")
    _target(monkeypatch, lockfile="Cargo.lock")
    assert tfiles.unheld(ws) == ["err.txt", "include/api.h", "sub/out.txt"]           # the nearest the root first
    assert tfiles.unheld(ws, ["err.txt", "src/lib.rs", "Cargo.lock"]) == ["err.txt"]     # of these files only
    assert exclude.read_text() == "# not tak's lines\n" and trust.lines(ws) == []       # asking writes nothing
    tfiles.snapshot(ws, "tak: test round 0")                         # committed or new: the same answer
    assert {"err.txt", "sub/out.txt", "Cargo.lock"} <= _tree(ws.target)                  # and nothing is stopped
    assert tfiles.unheld(ws) == ["err.txt", "include/api.h", "sub/out.txt"] and _kinds(ws) == {}
    _target(monkeypatch, lockfile="")                                # no hint: a lock file is named with the others
    assert tfiles.unheld(ws) == ["Cargo.lock", "err.txt", "include/api.h", "sub/Cargo.lock", "sub/out.txt"]
    # "on no book" means nothing before there is a plan, or when a book cannot be read: no file is named
    from tak.testing.translated import testunits
    monkeypatch.setattr(testunits, "registered_files", lambda w: 1 / 0)
    assert tfiles.held(ws).unread == ("tests",) and tfiles.unheld(ws) == []
    monkeypatch.setattr(testunits, "registered_files", lambda w: [])
    assert tfiles.unheld(ws) != []
    monkeypatch.setattr(uplan, "file_owners", lambda w: None)
    assert not tfiles.held(ws).plan and tfiles.unheld(ws) == []
    # the plan's book is a book like the others: when it cannot be read, no file is named as nobody's
    monkeypatch.setattr(uplan, "file_owners", lambda w: 1 / 0)
    assert tfiles.held(ws).unread == ("plan", "measures") and tfiles.unheld(ws) == []    # the measures' book asks it too


def test_a_folder_holds_a_file_of_the_product_or_not_and_asking_writes_nothing(ws, monkeypatch):
    """`has_product`, asked by commands that only read (`tak who`): a folder that is not there, a build folder, a
    folder with a file of the code, a file on tak's books; the repo's .git/info/exclude is not written."""
    from tak.units import plan as uplan
    exclude = ws.target / ".git" / "info" / "exclude"
    exclude.write_text("# not tak's lines\n")
    assert not tfiles.has_product(ws, "target") and not tfiles.has_product(ws, "") and not tfiles.has_product(ws, "..")
    _put(ws, {**CODE, ".gitignore": "calc\n", "target/debug/x": "bin"})        # the agent's .gitignore: no /target
    assert not tfiles.has_product(ws, "target") and tfiles.has_product(ws, "src")
    # a file on the books under the build folder is a file of the product once it is there, not before
    monkeypatch.setattr(uplan, "file_owners", lambda w: {"target/gen/a.rs": "U", "src/lib.rs": "U"})
    assert not tfiles.has_product(ws, "target")
    _put(ws, {"target/gen/a.rs": "pub fn a() {}\n"})
    assert tfiles.has_product(ws, "target") and not tfiles.has_product(ws, "target/debug")
    monkeypatch.setattr(uplan, "file_owners", lambda w: {})
    assert not tfiles.has_product(ws, "target")
    _target(monkeypatch, out_dir="out", gitignore=["/out"])                    # a target that builds elsewhere
    assert tfiles.has_product(ws, "target") and exclude.read_text() == "# not tak's lines\n"
    shutil.rmtree(ws.target / ".git")                                          # no git: a folder that is there
    assert tfiles.has_product(ws, "target") and not tfiles.has_product(ws, "nowhere")


def test_git_lists_one_folder_without_walking_the_rest(ws):
    _put(ws, {**CODE, "docs/a.md": "a\n", "target/debug/x": "bin"})
    assert git.files(ws.target, ["/target"], paths=["src"]) == ["src/lib.rs"]
    assert git.files(ws.target, ["/target"], paths=["target"]) == [] and git.files(ws.target, paths=[]) == []
    assert git.files(ws.target, paths=["target", "docs"]) == ["docs/a.md"]         # the repo's .gitignore has /target
    (ws.target / ".gitignore").write_text("")
    (ws.target / ".git" / "info" / "exclude").write_text("")
    assert git.files(ws.target, paths=["target", "docs"]) == ["docs/a.md", "target/debug/x"]
    assert git.files(ws.target, ["/target"], paths=["target", "docs"]) == ["docs/a.md"]


# ---------------------------------------------------------------- a folder its tool tagged as a cache
SIGN = "Signature: 8a477f597d28d172789f06886806bc55\n# This file is a cache directory tag created by a build tool.\n"


def _excl(ws) -> str:
    return (ws.target / ".git" / "info" / "exclude").read_text()


def test_a_folder_its_tool_tagged_as_a_cache_is_taks_own(ws, monkeypatch):
    """A package inside the target is built where it stands (real runs: 481 files under two `tools/.../target/` of a
    C to Rust run, 209 under `layer/rust/target/` of a Rust to Dart run): the profile's one line is for the build
    folder at the root, so these were committed at every test round and delivered. The build tool wrote its tag in
    the folder: that makes it tak's own, for every reader of the target."""
    _books(ws, monkeypatch, owned=("Cargo.toml", "tools/gen/Cargo.toml", "tools/gen/src/main.rs"))
    _put(ws, {"tools/gen/target/CACHEDIR.TAG": SIGN, "tools/gen/target/debug/gen": "bin",
              "tools/gen/target/debug/deps/gen.d": "/a/path/of/this/machine", "tools/gen/notes.txt": "n"})
    product = {".gitignore", "Cargo.toml", "src/lib.rs", "examples/acc_x.rs", "tests/t.rs", "tools/gen/Cargo.toml",
               "tools/gen/src/main.rs", "tools/gen/notes.txt"}
    (ws.target / ".git" / "info" / "exclude").write_text("# not tak's lines\n")
    assert tfiles.unheld(ws) == ["tools/gen/notes.txt"]
    assert not tfiles.has_product(ws, "tools/gen/target") and not tfiles.has_product(ws, "tools/gen/target/debug")
    assert tfiles.has_product(ws, "tools/gen")
    assert _excl(ws) == "# not tak's lines\n"                        # asking writes nothing
    assert set(tfiles.listed(ws)) == product
    assert _excl(ws) == f"/target\n{tfiles.H_CACHES}\n/tools/gen/target\n"
    assert tfiles.excludes(ws) == ["/target", "/tools/gen/target"]
    tfiles.snapshot(ws, "tak: test round 0")
    assert _tree(ws.target) == product and tfiles.status(ws) == {}
    _put(ws, {"tools/gen/target/debug/more": "built by a measure", "left.txt": "x"})
    assert tfiles.status(ws) == {"left.txt": "??"}
    assert tfiles.unheld(ws) == ["left.txt", "tools/gen/notes.txt"] and _kinds(ws) == {}


@pytest.mark.parametrize("files", [
    {"gen/out/CACHEDIR.TAG": "this folder is a cache, says a note\n"},       # no signature
    {"gen/out/CACHEDIR.TAG": ""},
    {"gen/out/CACHEDIR.TAG": "# " + SIGN},                                   # the signature is not what it starts with
    {"gen/out/CACHEDIR.TAG/x": SIGN},                                        # a folder of that name
    {"gen/out/cachedir.tag": SIGN},                                          # another name
    {"CACHEDIR.TAG": SIGN}])                                                 # at the root: never the whole repo
def test_only_a_signed_tag_below_the_root_makes_a_cache_folder(ws, files):
    _put(ws, {**CODE, **files, "gen/out/a.bin": "bin"})
    all_ = {".gitignore", *CODE, *files, "gen/out/a.bin"}
    assert set(tfiles.listed(ws)) == all_
    tfiles.snapshot(ws, "tak: test round 0")
    assert _tree(ws.target) == all_ and tfiles.status(ws) == {}
    assert tfiles.excludes(ws) == ["/target"] and _excl(ws) == "/target\n"


def test_a_cache_folder_whose_tag_is_gone_is_the_products_again(ws, tmp_path):
    """The line lives as long as the tool's tag: a real folder of the same name later is not hidden by an old line."""
    _put(ws, {**CODE, "gen/out/CACHEDIR.TAG": SIGN, "gen/out/a.bin": "bin"})
    tfiles.snapshot(ws, "tak: test round 0")
    assert tfiles.excludes(ws) == ["/target", "/gen/out"] and _tree(ws.target) == {".gitignore", *CODE}
    (ws.target / "gen/out/CACHEDIR.TAG").unlink()
    _put(ws, {"gen/out/real.rs": "// code\n"})
    assert tfiles.excludes(ws) == ["/target"]
    assert tfiles.status(ws) == {"gen/out/a.bin": "??", "gen/out/real.rs": "??"} and _excl(ws) == "/target\n"
    (tmp_path / "tag").write_text(SIGN)
    (ws.target / "gen/out/CACHEDIR.TAG").symlink_to(tmp_path / "tag")        # a link is no tag a tool wrote there
    tfiles.snapshot(ws, "tak: test round 1")
    assert {"gen/out/a.bin", "gen/out/real.rs", "gen/out/CACHEDIR.TAG"} <= _tree(ws.target)


def test_a_held_file_in_a_cache_folder_is_still_the_product(ws, monkeypatch):
    _books(ws, monkeypatch, owned=("gen/out/owned.rs",))
    _put(ws, {"gen/out/CACHEDIR.TAG": SIGN, "gen/out/a.bin": "bin"})
    assert "gen/out/owned.rs" in tfiles.listed(ws) and "gen/out/a.bin" not in tfiles.listed(ws)
    tfiles.snapshot(ws, "tak: test round 0")
    assert {f for f in _tree(ws.target) if f.startswith("gen/")} == {"gen/out/owned.rs"}
    (ws.target / "gen/out/owned.rs").write_text("// changed by a measure\n")
    (ws.target / "gen/out/a.bin").write_text("built again")
    assert tfiles.status(ws) == {"gen/out/owned.rs": " M"}
    tfiles.snapshot(ws, "tak: test round 1")
    assert "gen/out/owned.rs" in _tree(ws.target) and _kinds(ws) == {}       # tak's own line over it: no word


def test_a_cache_folder_an_earlier_commit_took_is_tracked_no_more(ws):
    """A run an older kit started: its commits hold the cache folder, tag and all. git lists a tracked file whatever
    a line says, so the tag is found in git's index and the folder goes the way of every build output git tracked."""
    _put(ws, {**CODE, "tools/gen/target/CACHEDIR.TAG": SIGN, "tools/gen/target/debug/gen": "bin"})
    git.set_excludes(ws.target, [])
    commit_all(ws.target, "as before")
    assert "tools/gen/target/debug/gen" in _tree(ws.target)
    assert set(tfiles.listed(ws)) == {".gitignore", *CODE}
    tfiles.snapshot(ws, "tak: test round 1")
    assert _tree(ws.target) == {".gitignore", *CODE}
    assert (ws.target / "tools/gen/target/debug/gen").read_text() == "bin"
    said = _kinds(ws)
    assert set(said) == {"target.build_output_tracked"} and "2 file(s)" in said["target.build_output_tracked"]["errors"][0]
    (ws.target / "tools/gen/target/debug/gen").write_text("built again")
    assert tfiles.status(ws) == {}


def test_a_cache_folder_is_a_line_before_git_reads_its_files(ws, monkeypatch):
    """`git add -A` reads every file no line leaves out: the tag is asked for first, by name, so a cache folder
    of thousands of files is not read once before it is known."""
    _put(ws, {**CODE, "tools/gen/target/CACHEDIR.TAG": SIGN, "tools/gen/target/debug/gen": "bin"})
    seen, real = [], git.git

    def spy(repo, *args, **kw):
        if args[:2] == ("add", "-A"):
            seen.append(_excl(ws))
        return real(repo, *args, **kw)
    monkeypatch.setattr(git, "git", spy)
    tfiles.snapshot(ws, "tak: test round 0")
    assert seen == [f"/target\n{tfiles.H_CACHES}\n/tools/gen/target\n"]


def test_a_cache_folder_in_a_held_folder_is_not_the_measures_code(ws, monkeypatch):
    """A measure names its driver's folder, and the driver is a package with a build folder of its own: the files
    git lists under a held folder are the measure's, but not the ones its build tool tagged as a cache. A held
    folder inside a cache folder keeps its files, as it does inside the profile's build folder."""
    from tak.core.util import write_json
    from tak.testing.diff import difftest
    _put(ws, {**CODE, "drv/Cargo.toml": "[package]\n", "drv/src/main.rs": "fn main() {}\n",
              "drv/target/CACHEDIR.TAG": SIGN, "drv/target/debug/drv": "bin",
              "tools/c/CACHEDIR.TAG": SIGN, "tools/c/x.bin": "bin", "tools/c/keep/main.rs": "fn main() {}\n"})
    write_json(difftest.dt_dir(ws) / "config.json", {"source_build": "", "target_build": "", "programs": {
        "dump": {"source": "dump", "target": "target/release/dump", "target_files": ["drv/", "tools/c/keep/"]}}})
    assert tfiles.held(ws).dirs == ("drv/", "tools/c/keep/")
    git.set_excludes(ws.target, [])
    commit_all(ws.target, "as before")                           # every file is tracked
    want = {".gitignore", *CODE, "drv/Cargo.toml", "drv/src/main.rs", "tools/c/keep/main.rs"}
    assert set(tfiles.listed(ws)) == want
    tfiles.snapshot(ws, "tak: test round 0")
    assert _tree(ws.target) == want
    (ws.target / "tools/c/keep/main.rs").write_text("fn main() { /* changed */ }\n")
    (ws.target / "drv/target/debug/drv").write_text("built again")
    assert tfiles.status(ws) == {"tools/c/keep/main.rs": " M"}


def test_a_cache_folder_needs_no_profile(ws, monkeypatch):
    """The tag is a fact on the disk, not a hint: a target the kit has no profile for (or a run with hints off)."""
    _target(monkeypatch, _whole=Target(lang="zz", exts=[".zz"], out_dir="out"))
    _put(ws, {"a.zz": "code", "sub/cache/CACHEDIR.TAG": SIGN, "sub/cache/x": "bin"})
    (ws.target / ".gitignore").unlink()
    tfiles.snapshot(ws, "tak: test round 0")
    assert _tree(ws.target) == {"a.zz"} and tfiles.excludes(ws) == ["/out", "/sub/cache"]


def test_a_target_with_no_tag_is_read_as_before(ws, monkeypatch):
    """No file of that name in the target: no look at the disk for one, the same two git commands for a `status`
    (it runs after every acceptance case), and the repo's .git/info/exclude as it always was."""
    _put(ws, {**CODE, "target/debug/x": "bin", "docs/CACHEDIR.TAG.md": "about tags\n", "left.txt": "x"})
    monkeypatch.setattr(tfiles, "_tagged", lambda r, f: (_ for _ in ()).throw(AssertionError("looked for a tag")))
    cmds, real = [], git.run
    monkeypatch.setattr(git, "run", lambda cmd, **kw: (cmds.append(cmd), real(cmd, **kw))[1])
    st = tfiles.status(ws)
    assert st["left.txt"] == "??" and "target/debug/x" not in st
    assert [[a for a in c if a in ("status", "ls-files")] for c in cmds] == [["status"], ["ls-files"]]
    assert "target/debug/x" not in tfiles.listed(ws) and "left.txt" in tfiles.listed(ws)
    tfiles.snapshot(ws, "tak: test round 0")
    assert tfiles.unheld(ws) == [] and _excl(ws) == "/target\n"


def test_a_cache_folder_one_module_learned_is_every_modules(mws):
    """One target repo, one set of lines: whatever workspace of a split repo lists it."""
    from tak.run.ws import ModuleWorkspace
    core, cli = ModuleWorkspace(mws, "core"), ModuleWorkspace(mws, "cli")
    _put(mws, {"core/gen/target/CACHEDIR.TAG": SIGN, "core/gen/target/x": "bin", "core/a.rs": "//\n"})
    st = tfiles.status(core)
    assert "core/a.rs" in st and not [p for p in st if p.startswith("core/gen/")]
    assert "/core/gen/target" in tfiles.excludes(cli) and "/core/gen/target" in tfiles.excludes(mws)
    assert "core/gen/target/x" not in tfiles.listed(cli)


def test_a_cache_folder_with_an_odd_name_is_one_line_and_is_learned_again(ws):
    """The folder's name is written as git reads it letter by letter; a name a line cannot say safely (a blank at
    its end) gets no line. The lines are kept in the repo's .git/info/exclude and nowhere else: when that file is
    lost, or another command wrote it at the same time, the next listing shows the tag and the line is back."""
    odd = "a[1]*/c d"
    _put(ws, {**CODE, f"{odd}/CACHEDIR.TAG": SIGN, f"{odd}/x": "bin", "a[1]*/keep.txt": "k", "a1/c d/x": "not it",
              "sp /CACHEDIR.TAG": SIGN, "sp /x": "y"})
    st = tfiles.status(ws)
    assert {"a[1]*/keep.txt", "a1/c d/x", "sp /x", "sp /CACHEDIR.TAG"} <= set(st) and f"{odd}/x" not in st
    assert tfiles.excludes(ws) == ["/target", "/a\\[1]\\*/c d"]
    git.set_excludes(ws.target, [])
    assert tfiles.excludes(ws) == ["/target"]
    assert f"{odd}/x" not in tfiles.status(ws) and tfiles.excludes(ws) == ["/target", "/a\\[1]\\*/c d"]
    for folder in (odd, "tools/gen/target", "a\\b", "x?"):
        assert tfiles._unline(tfiles._line(folder)) == folder
    assert [tfiles._unline(ln) for ln in ("*.o", "/a*", "/a/../b", "bin/", "/", "/a/")] == [""] * 6


# ---------------------------------------------------------------- the source language's lines, under its code
PYLINES = ["__pycache__/", "*.pyc", "/build", "/dist", "*.egg-info", "/.tak-test"]      # the kit's python target's


def _its_lines(monkeypatch, lines=PYLINES, lang="python"):
    """The target profile of the source language gives these lines (the test profiles have no such target)."""
    from tak.profiles import pairs
    real = pairs.target_gitignore
    monkeypatch.setattr(pairs, "target_gitignore", lambda x: list(lines) if x == lang else real(x))


def _source_as(monkeypatch, **fields):
    import dataclasses

    from tak.run import recipe
    real = recipe.overlay

    def overlay(ws, prof):
        prof = real(ws, prof)
        prof.source = dataclasses.replace(prof.source, **fields)
        return prof
    monkeypatch.setattr(recipe, "overlay", overlay)


def _owned(ws, monkeypatch, *files):
    """A unit owns the target's code and these files (each is written)."""
    from tak.units import plan as uplan
    own = {f: "ROOT__u" for f in ("Cargo.toml", "src/lib.rs", *files)}
    monkeypatch.setattr(uplan, "file_owners", lambda w: dict(own) if not w.module else None)
    _put(ws, {**CODE, **{f: "# owned\n" for f in files}})


@pytest.mark.parametrize("line,want,hit,miss", [
    ("/build", "/shim/pkg/build", ["shim/pkg/build/x"], ["shim/pkg/sub/build/x", "build/x", "shim/pkgx/build/x"]),
    ("__pycache__/", "/shim/pkg/**/__pycache__/",
     ["shim/pkg/__pycache__/a.pyc", "shim/pkg/sub/deep/__pycache__/b.pyc"],
     ["__pycache__/c.pyc", "other/__pycache__/c.pyc", "shim/pkgx/__pycache__/c.pyc", "shim/pkg/__pycache__x/c"]),
    ("*.pyc", "/shim/pkg/**/*.pyc", ["shim/pkg/a.pyc", "shim/pkg/s/b.pyc"], ["a.pyc", "shim/a.pyc", "shim/pkg/a.py"]),
    ("**/*.rs.bk", "/shim/pkg/**/*.rs.bk", ["shim/pkg/a.rs.bk", "shim/pkg/s/b.rs.bk"], ["a.rs.bk"]),
    ("vendor/bundle", "/shim/pkg/vendor/bundle", ["shim/pkg/vendor/bundle/g"],
     ["shim/pkg/s/vendor/bundle/g", "vendor/bundle/g", "shim/pkg/vendor/keep"]),
    ("bin/", "/shim/pkg/**/bin/", ["shim/pkg/bin/x", "shim/pkg/s/bin/x"], ["bin/x", "src/bin/x.rs", "shim/pkg/bin.txt"]),
    (" /dist ", "/shim/pkg/dist", ["shim/pkg/dist/x"], ["dist/x", "shim/pkg/s/dist/x"])])
def test_a_line_for_a_projects_root_is_said_for_a_folder_of_the_target(tmp_path, line, want, hit, miss):
    """Every kind of line a target profile has, moved under a folder: what git matches by it, new or tracked."""
    assert tfiles._anchor(line, "shim/pkg") == want
    repo = tmp_path / "t"
    for f in (*hit, *miss):
        (repo / f).parent.mkdir(parents=True, exist_ok=True)
        (repo / f).write_text("x")
    git.ensure_repo(repo)
    assert git.matching(repo, [want]) == set(hit)
    commit_all(repo, "base")
    assert git.matching(repo, [want], cached_only=True) == set(hit)
    assert git.matching(repo, [want], paths=[*hit, *miss]) == set(hit)


def test_what_is_no_line_or_would_take_the_whole_folder_gives_no_line():
    assert [tfiles._anchor(x, "a") for x in ("", "  ", "# a note", "!keep.o", "*", "**", "/", "/*", "**/")] == [""] * 9
    assert tfiles._anchor("*.o", "a[1]/b") == "/a\\[1]/b/**/*.o"


def test_what_the_source_languages_tools_leave_beside_its_code_is_taks_own(pyws, monkeypatch):
    """The target holds code of the source language (a mixed build's shim in Python inside a Rust target; real
    runs: 14 `shim/wikimini/**/__pycache__/*.pyc`, 15 files of a C# bridge's `obj/` in a JS target, committed at
    every round and delivered). The target profile knows nothing of that language's tools. Its own profile does,
    and the books say where its code is: its lines hold under those folders, and nowhere else."""
    ws = pyws
    _its_lines(monkeypatch)
    _owned(ws, monkeypatch, "shim/wikimini/__init__.py", "shim/wikimini/analysis/scan.py")
    _put(ws, {"shim/wikimini/__pycache__/__init__.cpython-312.pyc": "b", "shim/wikimini/notes.txt": "n",
              "shim/wikimini/analysis/__pycache__/scan.cpython-312.pyc": "b", "shim/wikimini/build/lib/x.py": "built",
              "tools/gen.py": "# on no book\n", "tools/__pycache__/gen.cpython-312.pyc": "b", "build/keep.txt": "k"})
    product = {".gitignore", *CODE, "shim/wikimini/__init__.py", "shim/wikimini/analysis/scan.py",
               "shim/wikimini/notes.txt", "tools/gen.py", "tools/__pycache__/gen.cpython-312.pyc", "build/keep.txt"}
    (ws.target / ".git" / "info" / "exclude").write_text("# not tak's lines\n")
    assert tfiles.unheld(ws) == ["build/keep.txt", "tools/gen.py", "shim/wikimini/notes.txt",
                                 "tools/__pycache__/gen.cpython-312.pyc"]
    assert tfiles.has_product(ws, "shim/wikimini") and not tfiles.has_product(ws, "shim/wikimini/__pycache__")
    assert not tfiles.has_product(ws, "shim/wikimini/build") and tfiles.has_product(ws, "build")
    assert _excl(ws) == "# not tak's lines\n"                        # asking writes nothing
    assert set(tfiles.listed(ws)) == product
    at = "/shim/wikimini"
    assert _excl(ws) == "".join(x + "\n" for x in (
        "/target", tfiles.H_SOURCE, f"{at}/**/__pycache__/", f"{at}/**/*.pyc", f"{at}/build", f"{at}/dist",
        f"{at}/**/*.egg-info", f"{at}/.tak-test"))
    tfiles.snapshot(ws, "tak: test round 0")
    assert _tree(ws.target) == product
    _put(ws, {"shim/wikimini/__pycache__/new.cpython-312.pyc": "a measure ran the shim", "left.txt": "x"})
    assert tfiles.status(ws) == {"left.txt": "??"} and _kinds(ws) == {}


def test_a_source_line_does_not_reach_a_folder_of_that_name_elsewhere(pyws, monkeypatch):
    """One language's build folder is another's code (`bin/`, `/vendor`): a line of the source language holds only
    under the folder where the books have its code, so the target's own `src/bin/` and a `bin/` at the root stay."""
    ws = pyws
    _its_lines(monkeypatch, ["bin/", "obj/", "/vendor"])
    _owned(ws, monkeypatch, "bridge/host/bridge.py")
    stay = {"src/bin/x.rs": "fn main() {}\n", "bin/tool": "a script", "vendor/dep.rs": "//\n", "bridge/obj/keep": "k"}
    _put(ws, {**stay, "bridge/host/obj/a.o": "o", "bridge/host/sub/bin/Debug/b.dll": "b", "bridge/host/vendor/v": "v"})
    tfiles.snapshot(ws, "tak: test round 0")
    assert _tree(ws.target) == {".gitignore", *CODE, "bridge/host/bridge.py", *stay} == set(tfiles.listed(ws))


def test_the_roots_lines_are_the_target_profiles_and_a_manifest_makes_a_folder_too(pyws, monkeypatch):
    """A file of the source language at the root (a manifest that builds the new code as a module of the old
    language) brings no source line to the root, and does not switch off the folders below. A folder that holds
    only a manifest of the source language is one; a manifest both languages use makes none. When no unit holds
    such a file any more, the lines go."""
    from tak.profiles import pairs
    from tak.units import plan as uplan
    ws = pyws
    _its_lines(monkeypatch)
    _source_as(monkeypatch, manifests=["pyproject.toml", "requirements/*.txt", "package.json"])
    monkeypatch.setattr(pairs, "lang_facts", lambda lang, drafts=None: ([".rs"], ["Cargo.toml", "package.json"]))
    _owned(ws, monkeypatch, "pyproject.toml", "python/pkg/__init__.py", "svc/requirements/base.txt", "web/package.json")
    junk = {"python/pkg/__pycache__/i.pyc": "b", "svc/build/y": "b", "svc/deep/__pycache__/z.pyc": "b"}
    stay = {"__pycache__/r.pyc": "at the root", "build/x": "at the root", "web/build/w": "not a folder of the source",
            "svc/requirements/build/q": "the manifest's own folder is not the project"}
    _put(ws, {**junk, **stay})
    got = set(tfiles.listed(ws))
    assert set(stay) <= got and not set(junk) & got
    assert [x for x in tfiles.excludes(ws) if x.endswith("/build")] == ["/python/pkg/build", "/svc/build"]
    monkeypatch.setattr(uplan, "file_owners", lambda w: {"src/lib.rs": "ROOT__u"})      # the units dropped those files
    assert set(junk) <= set(tfiles.listed(ws)) and _excl(ws) == "/target\n"


def test_a_held_file_under_a_source_line_is_still_the_product(pyws, monkeypatch):
    ws = pyws
    _its_lines(monkeypatch)
    _owned(ws, monkeypatch, "shim/pkg/__init__.py", "shim/pkg/build/gen.py")
    _put(ws, {"shim/pkg/build/out.bin": "built"})
    tfiles.snapshot(ws, "tak: test round 0")
    assert {f for f in _tree(ws.target) if f.startswith("shim/")} == {"shim/pkg/__init__.py", "shim/pkg/build/gen.py"}
    assert tfiles.excludes(ws)[1:] == [tfiles._anchor(x, "shim/pkg") for x in PYLINES]      # the top-most folder only
    assert _kinds(ws) == {}                                           # tak's own line over a held file: no word


@pytest.mark.parametrize("case", ["no lines", "same language"])
def test_a_run_with_no_line_of_the_source_language_reads_as_before(pyws, monkeypatch, case):
    """The lines are a hint of the profiles: a run with hints off, or a source language the kit has no target
    profile for, has none; nor has a run from a language to itself (the root's lines are that language's already).
    A folder a tool tagged is still tak's own there."""
    ws = pyws
    if case == "same language":
        _its_lines(monkeypatch)
        _target(monkeypatch, _whole=Target(lang="python", exts=[".rs"], out_dir="target", gitignore=["/target"]))
    _owned(ws, monkeypatch, "shim/pkg/__init__.py")
    _put(ws, {"shim/pkg/__pycache__/i.pyc": "b", "shim/pkg/.cache/CACHEDIR.TAG": SIGN, "shim/pkg/.cache/x": "c"})
    tfiles.snapshot(ws, "tak: test round 0")
    assert "shim/pkg/__pycache__/i.pyc" in _tree(ws.target) and "shim/pkg/.cache/x" not in _tree(ws.target)
    assert _excl(ws) == f"/target\n{tfiles.H_CACHES}\n/shim/pkg/.cache\n"


def test_a_language_the_analysis_found_in_a_module_has_its_lines_too(ws, monkeypatch):
    """A repo split in modules: the top workspace's profile has the run's main language, a module's has its own
    besides. The lines are one set for the one target repo, so they go by every language the analysis found."""
    from tak.core.util import write_json
    from tak.profiles import pairs
    from tak.run import modulesjson
    write_json(modulesjson.modules_path(ws), {"modules": [{"id": "a", "langs": ["c"]}, {"id": "b", "langs": ["c", "ruby", 7]},
                                                   "not a module"], "edges": [], "order": ["a", "b"]})
    _its_lines(monkeypatch, ["/pkg", "*.gem"], lang="ruby")
    monkeypatch.setattr(pairs, "lang_facts", lambda lang, drafts=None: ([".rb"], ["Gemfile"]) if lang == "ruby" else ([], []))
    assert [s.lang for s in ws.profile.sides] == ["c"]
    _owned(ws, monkeypatch, "ext/rb/shim.rb", "gems/one/Gemfile")
    _put(ws, {"ext/rb/pkg/a.gem": "g", "gems/one/x.gem": "g", "pkg/keep": "k"})
    assert tfiles.excludes(ws) == ["/target"]                         # not known before the books are read
    got = set(tfiles.listed(ws))
    assert "pkg/keep" in got and not {"ext/rb/pkg/a.gem", "gems/one/x.gem"} & got
    assert tfiles.excludes(ws) == ["/target", "/ext/rb/pkg", "/ext/rb/**/*.gem", "/gems/one/pkg", "/gems/one/**/*.gem"]


def test_a_status_takes_the_source_lines_as_the_last_listing_left_them(pyws, monkeypatch):
    """`status` runs after every acceptance case and the watchdog asks for the lines every minute: neither reads
    the books to find the folders again. And a book that cannot be read takes no line away."""
    from tak.driver import watch
    from tak.units import plan as uplan
    ws = pyws
    _its_lines(monkeypatch)
    _owned(ws, monkeypatch, "shim/pkg/__init__.py")
    tfiles.snapshot(ws, "tak: test round 0")
    kept = _excl(ws)
    assert tfiles.H_SOURCE in kept
    with monkeypatch.context() as m:
        m.setattr(tfiles, "_source_lines", lambda w, h: (_ for _ in ()).throw(AssertionError("the folders were sought")))
        _put(ws, {"shim/pkg/__pycache__/i.pyc": "b"})
        assert tfiles.status(ws) == {} and "/shim/pkg/build" in tfiles.excludes(ws)
        assert watch._build_dirs(ws) >= {".git", "target"}
    monkeypatch.setattr(uplan, "file_owners", lambda w: {"src/lib.rs": "ROOT__u"})
    from tak.testing.translated import testunits
    monkeypatch.setattr(testunits, "registered_files", lambda w: 1 / 0)
    assert tfiles.held(ws).unread == ("tests",)
    assert "shim/pkg/__pycache__/i.pyc" not in tfiles.listed(ws) and _excl(ws) == kept


def test_the_lines_of_a_language_are_read_from_the_profiles_in_use(tmp_path):
    """`target_gitignore`, `lang_facts`: the kit's own profiles; a run with hints off keeps no line."""
    from tak.profiles import pairs
    from tak.run import runcopy
    kit = pairs.PLUGIN_ROOT / "profiles"
    profiles_at(kit)
    assert {"__pycache__/", "*.pyc"} <= set(pairs.target_gitignore("python"))
    assert pairs.target_gitignore("asm") == [] == pairs.target_gitignore("") == pairs.target_gitignore("no-such")
    exts, mans = pairs.lang_facts("rust")
    assert ".rs" in exts and "Cargo.toml" in mans and pairs.lang_facts("no-such") == ([], [])
    off = tmp_path / "profiles"
    for d in ("targets/python", "langs/python"):
        shutil.copytree(kit / d, off / d)
    runcopy.strip_hints(off)
    profiles_at(off)
    assert pairs.target_gitignore("python") == [] and pairs.lang_facts("python") == ([".py"], [])


# ---------------------------------------------------------------- a file that moved after a book named it
def _text(what: str) -> str:
    return "".join(f"pub fn {what}_{i}() {{ /* a line of {what} that git can compare */ }}\n" for i in range(30))


def _moved_story(ws):
    """Plans of two shapes (a node's own files, a node's units), a registered translated test, the code written and
    committed as round 0; then the agent of the fix loop moves four files, three of them with a changed line and
    one written again from nothing. -> {old path: new path}."""
    from helpers.acceptance import plan_calc
    from helpers.flow import FILES

    from tak.core.util import read_json, write_json
    plan_calc(ws)
    sc = read_json(ws.plan_json("Lexer"))
    write_json(ws.plan_json("Lexer"), {k: v for k, v in sc.items() if k != "owned_files"} | {"units": [
        {"id": "Lexer__scan", "owned_files": [*FILES["Lexer"], "calc/src/frontend/tokens.rs"]}]})
    _put(ws, {"calc/src/frontend/lexer.rs": _text("lexer"), "calc/src/frontend/tokens.rs": _text("tokens"),
              "calc/src/eval.rs": _text("eval"), "tests/t_lexer.rs": _text("test")})
    write_json(ws.tak / "tests" / "registered" / "t.json", {"unit": "t", "files": ["tests/t_lexer.rs"]})
    ws.set_phase("testfix")
    tfiles.snapshot(ws, "tak: test round 0", tag=ws.tag("test-round-0"))
    moves = {"calc/src/frontend/lexer.rs": "calc/src/lex/lexer.rs", "calc/src/frontend/tokens.rs": "calc/src/lex/tokens.rs",
             "calc/src/eval.rs": "calc/src/engine/evaluate.rs", "tests/t_lexer.rs": "tests/lex/t_lexer.rs"}
    for old, new in moves.items():
        (ws.target / new).parent.mkdir(parents=True, exist_ok=True)
        (ws.target / old).rename(ws.target / new)
        text = (ws.target / new).read_text()
        (ws.target / new).write_text("// written again, nothing of the old text\n" * 25 if new.endswith("tokens.rs")
                                     else text.replace("_3()", "_three()"))
    return moves


@pytest.mark.parametrize("hints", ["on", "off"])
def test_a_file_the_agent_of_a_fix_loop_moved_stays_on_its_book(ws, hints):
    """The agent that owns a fix loop owns every file of the target and may move one. The books name files by path
    and none followed: in a C to Java run the agent of the test-fix loop moved 15 code files and 3 test files to
    another package, the report called the 18 "on no book of tak's" and said "missing file" for each path the plans
    still named. The move is in the target's own history (tak/run/moved.py), and every reader of a book gives the
    file under the path it has now. No hint is read for it."""
    from conftest import configure
    from helpers.flow import FILES

    from tak.phases.build.verify import code_advice
    from tak.testing.translated import testunits
    from tak.units import plan as uplan
    configure(ws, hints=hints)

    def under_tak():
        return sorted(p.name for p in ws.tak.iterdir())
    moves = _moved_story(ws)
    had = under_tak()
    new = sorted(moves.values())
    # the move is in no commit yet: the books still read as they are written (the next round's commit holds it)
    assert tfiles.unheld(ws) == sorted(new, key=lambda f: (f.count("/"), f))
    assert sum("missing file" in p for ps in code_advice(ws).values() for p in ps) == 3
    tfiles.snapshot(ws, "tak: test round 1", tag=ws.tag("test-round-1"))
    assert tfiles.unheld(ws) == []
    owners = uplan.file_owners(ws)
    assert {f: owners.get(f) for f in new} == {
        "calc/src/lex/lexer.rs": "Lexer__scan", "calc/src/lex/tokens.rs": "Lexer__scan",
        "calc/src/engine/evaluate.rs": "Evaluator", "tests/lex/t_lexer.rs": None}
    assert not set(moves) & set(owners) and owners[FILES["Parser"][0]] == "Parser"       # the others as they were
    assert not [p for ps in code_advice(ws).values() for p in ps if "missing file" in p]
    assert "tests/lex/t_lexer.rs" in testunits.registered_files(ws)
    assert testunits.registered_unit_files(ws, "t") == ["tests/lex/t_lexer.rs"]
    h = tfiles.held(ws)
    assert set(new) <= h.files and not h.unread
    assert set(new) <= set(tfiles.listed(ws)) and not set(moves) & set(tfiles.listed(ws))
    # for a person, the report names each pair and its evidence; the one paired by its name alone is said apart
    rows = {r["from"]: r for r in tfiles.moved_files(ws)}
    assert {f: (r["to"], r["by"], r["what"]) for f, r in rows.items()} == {
        "calc/src/frontend/lexer.rs": ("calc/src/lex/lexer.rs", "git", "unit `Lexer__scan`"),
        "calc/src/frontend/tokens.rs": ("calc/src/lex/tokens.rs", "name", "unit `Lexer__scan`"),
        "calc/src/eval.rs": ("calc/src/engine/evaluate.rs", "git", "unit `Evaluator`"),
        "tests/t_lexer.rs": ("tests/lex/t_lexer.rs", "git", "a translated test of `t`")}
    sec = deliver.report.moved_section(ws)
    assert sec[0] == "## Files that changed place" and sec[2].startswith(f"4 files of `{ws.target}` were moved")
    assert "1 were written again in the same round and are paired by their file name alone" in sec[2]
    assert "- `calc/src/frontend/tokens.rs` → `calc/src/lex/tokens.rs` (unit `Lexer__scan`; same file name, " \
        "written again)" in sec
    assert any(x.startswith("- `calc/src/eval.rs` → `calc/src/engine/evaluate.rs` (unit `Evaluator`; ")
               and x.endswith("% of the text is the same)") for x in sec)
    # nothing is written for it: no book is changed, no record is kept
    assert under_tak() == had
    assert json.loads(ws.plan_json("Evaluator").read_text())["owned_files"] == FILES["Evaluator"]
    assert json.loads((ws.tak / "tests" / "registered" / "t.json").read_text())["files"] == ["tests/t_lexer.rs"]
    # a test unit that registers again keeps the moved file, under today's path
    assert testunits.register(ws, "t", [])["files"] == ["tests/lex/t_lexer.rs"]


def test_a_run_with_no_move_reads_its_books_as_before(ws, monkeypatch):
    """A target whose files stayed where the books name them: the history is read and nothing changes; and before
    the code is written the history is not read at all (a later module of a split repo may plan a new file where an
    earlier one left a path)."""
    from helpers.acceptance import plan_calc

    from tak.run import moved
    from tak.units import plan as uplan
    plan_calc(ws)
    _put(ws, {"err.txt": "left by a command\n"})
    asked = []
    real = moved.table
    monkeypatch.setattr(moved, "table", lambda w: asked.append(1) or real(w))
    before = (tfiles.held(ws), uplan.file_owners(ws), tfiles.unheld(ws))
    tfiles.snapshot(ws, "tak: test round 0")
    assert asked == []                                              # the phase is before the fix loop: not read
    ws.set_phase("testfix")
    (ws.target / "calc/src/eval.rs").write_text("pub fn changed() {}\n")
    tfiles.snapshot(ws, "tak: test round 1")
    assert (tfiles.held(ws), uplan.file_owners(ws), tfiles.unheld(ws)) == before and before[2] == ["err.txt"]
    assert asked and real(ws) == {}
    assert tfiles.moved_files(ws) == [] and deliver.report.moved_section(ws) == []      # and the report says nothing
