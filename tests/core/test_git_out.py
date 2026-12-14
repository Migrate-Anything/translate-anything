"""git.out: what git prints for a question, None when it fails (no repo, no folder), as the hand-written copies it
took the place of answered."""

import subprocess

from tak.core import git


def test_out_gives_what_git_printed_and_none_when_it_fails(tmp_path):
    repo = tmp_path / "r"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    (repo / "a.txt").write_text("x\n")
    assert git.out(repo, "ls-files", "-z", "--others") == "a.txt\0"          # not cut
    assert git.out(repo, "rev-parse", "HEAD") is None                          # no commit yet
    assert git.out(tmp_path / "none", "status") is None                       # no folder
    got = git.out(repo, "check-attr", "-z", "--stdin", "linguist-generated", input="a.txt")
    assert got is not None and got.split("\0")[:3] == ["a.txt", "linguist-generated", "unspecified"]


def test_without_stash_leaves_the_stash_out():
    refs = {"head": "refs/heads/main", "sha": "1", "refs": {}, "stash": "2"}
    assert git.without_stash(refs) == {"head": "refs/heads/main", "sha": "1", "refs": {}}
