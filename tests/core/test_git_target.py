"""git, asked by patterns that are tak's own (tak/core/git.py): what git itself does with them is pinned here, on
small repos, since tak's reading of the target's files stands on it."""

import subprocess

import pytest
from helpers.core import commit_all

from tak.core import git

# every kind of line a target profile's `gitignore` has today: (the line, a file it matches, one it does not)
LINES = [("/bin", "bin/x", "sub/bin/x"), ("bin/", "sub/bin/x", "bin.txt"), ("*.o", "src/a.o", "src/a.ob"),
         ("**/*.rs.bk", "src/deep/b.rs.bk", "src/b.rs"), ("__pycache__/", "pkg/__pycache__/c.pyc", "pkg/c.py"),
         ("/vendor/bundle", "vendor/bundle/g", "vendor/keep"), (".dart_tool/", ".dart_tool/p", "dart_tool/p"),
         ("*.egg-info", "x.egg-info/PKG", "x.egg/PKG"), ("*.tsbuildinfo", "a.tsbuildinfo", "a.ts")]


def _repo(tmp_path, files: dict, ignore: str | None = None):
    repo = tmp_path / "t"
    repo.mkdir()
    git.ensure_repo(repo)
    for f, text in files.items():
        (repo / f).parent.mkdir(parents=True, exist_ok=True)
        (repo / f).write_text(text)
    if ignore is not None:
        (repo / ".gitignore").write_text(ignore)
    return repo


def _tracked(repo) -> set[str]:
    out = subprocess.run(["git", "ls-files", "-z"], cwd=repo, capture_output=True, text=True, check=True).stdout
    return {f for f in out.split("\0") if f}


@pytest.mark.parametrize("line,hit,miss", LINES)
def test_a_pattern_finds_its_files_tracked_or_new(tmp_path, line, hit, miss):
    repo = _repo(tmp_path, {hit: "a", miss: "a"})
    assert git.matching(repo, [line]) == {hit}                       # new files
    assert git.matching(repo, [line], cached_only=True) == set()
    commit_all(repo, "base")                                     # no ignore rule: both are tracked
    assert git.matching(repo, [line], cached_only=True) == {hit}
    assert git.matching(repo, [line], paths=[hit, miss]) == {hit}
    assert git.matching(repo, [line], paths=[miss]) == set()
    assert git.files(repo, [line]) == [miss]                         # a tracked file a pattern matches is not listed
    assert git.files(repo) == sorted([hit, miss])


def test_a_pattern_of_tak_holds_against_the_repos_own_gitignore(tmp_path):
    """The .gitignore opens the build folder again (`!/bin`): git's own commands follow it, since a .gitignore is
    read before .git/info/exclude; the listing by patterns does not."""
    repo = _repo(tmp_path, {"bin/x": "a", "src/a.rs": "a"}, ignore="!/bin\n!/bin/x\n")
    git.set_excludes(repo, ["/bin"])
    assert "bin/x" in git.status(repo)                               # the hole of info/exclude
    assert git.files(repo, ["/bin"]) == [".gitignore", "src/a.rs"]
    commit_all(repo, "base")
    assert "bin/x" in _tracked(repo)
    assert git.files(repo, ["/bin"]) == [".gitignore", "src/a.rs"]   # tracked now: still not listed
    git.untrack(repo, git.matching(repo, ["/bin"], cached_only=True))
    assert "bin/x" not in _tracked(repo) and (repo / "bin" / "x").read_text() == "a"


def test_the_exclude_file_keeps_a_folder_out_of_add_status_and_clean(tmp_path):
    """The .gitignore has no line for the build folder (an agent wrote it again): tak's lines in .git/info/exclude
    keep it out of `add -A` and `status`, and `clean` leaves it."""
    repo = _repo(tmp_path, {"bin/x": "a", "src/a.rs": "a"}, ignore="other\n")
    git.set_excludes(repo, ["/bin"])
    assert (repo / ".git" / "info" / "exclude").read_text() == "/bin\n"
    assert "bin/x" not in git.status(repo)
    commit_all(repo, "base")
    assert _tracked(repo) == {".gitignore", "src/a.rs"}
    git.git(repo, "clean", "-fdq", "--", ".")
    assert (repo / "bin" / "x").exists()
    git.set_excludes(repo, [])                                       # the lines are tak's alone: none is none
    assert (repo / ".git" / "info" / "exclude").read_text() == "" and "bin/x" in git.status(repo)


def test_a_file_is_added_over_an_ignore_rule_by_its_name_as_written(tmp_path):
    repo = _repo(tmp_path, {"a[1].txt": "a", "*.txt": "a", "b.txt": "a", "src/a.rs": "a"}, ignore="*.txt\n")
    commit_all(repo, "base")
    assert _tracked(repo) == {".gitignore", "src/a.rs"}
    git.force_add(repo, ["a[1].txt", "*.txt", "gone.txt"])           # `*.txt` is one file's name, not every .txt
    assert _tracked(repo) == {".gitignore", "src/a.rs", "a[1].txt", "*.txt"}
    git.untrack(repo, ["a[1].txt", "not-there"])
    assert _tracked(repo) == {".gitignore", "src/a.rs", "*.txt"} and (repo / "a[1].txt").exists()


def test_the_rule_that_hides_a_file_is_named(tmp_path):
    repo = _repo(tmp_path, {"examples/s.java": "a", "src/a.rs": "a", "bin/x": "a", "open/x": "a"},
                 ignore="# a note\nexamples/s*.java\nopen/\n!open/x\n")
    commit_all(repo, "base")
    git.set_excludes(repo, ["/bin"])
    got = git.ignored_by(repo, ["examples/s.java", "src/a.rs", "bin/x", "nope"])
    assert got == {"examples/s.java": (".gitignore", "2", "examples/s*.java"), "bin/x": (".git/info/exclude", "1", "/bin")}
    assert git.ignored_by(repo, ["src/a.rs"]) == {} and git.ignored_by(repo, []) == {}


def test_no_repo_and_an_empty_repo_give_nothing(tmp_path):
    d = tmp_path / "none"
    d.mkdir()
    assert git.files(d, ["/bin"]) == [] and git.matching(d, ["/bin"]) == set() and git.ignored_by(d, ["a"]) == {}
    git.set_excludes(d, ["/bin"])
    git.untrack(d, ["a"])
    git.force_add(d, ["a"])
    assert not (d / ".git").exists()
    git.ensure_repo(d)
    assert git.files(d, ["/bin"]) == [] and git.matching(d, ["/bin"]) == set()
    git.untrack(d, ["a"])
    git.force_add(d, ["a"])
    assert git.matching(d, [], paths=["a"]) == set()


def test_the_files_of_one_name_are_found_tracked_or_new_but_not_in_an_ignored_folder(tmp_path):
    """`named`: how tak finds a tool's tag files without reading every file of the target."""
    repo = _repo(tmp_path, {"T.TAG": "0", "a/T.TAG": "1", "b/c/T.TAG": "2", "b/T.TAG.txt": "x", "b/xT.TAG": "x",
                            "ign/T.TAG": "3"}, ignore="/ign\n")
    assert git.named(repo, "T.TAG") == ["T.TAG", "a/T.TAG", "b/c/T.TAG"]
    commit_all(repo, "base")
    (repo / ".gitignore").write_text("/ign\n/a\n")
    (repo / "new").mkdir()
    (repo / "new" / "T.TAG").write_text("4")
    git.set_excludes(repo, ["/b"])
    assert git.named(repo, "T.TAG") == ["T.TAG", "a/T.TAG", "b/c/T.TAG", "new/T.TAG"]    # a tracked one: whatever a rule says
    assert git.named(tmp_path / "none", "T.TAG") == []
