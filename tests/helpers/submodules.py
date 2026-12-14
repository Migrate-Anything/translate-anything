"""A git repo with submodules, made with no network: a repo inside a folder, added to the outer one, is a line of
mode 160000 in the outer index, as `git submodule add` makes."""

import subprocess
from pathlib import Path


def git(root, *args) -> str:
    return subprocess.run(["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@t", *args], check=True,
                          capture_output=True, text=True).stdout


def commit(root, *paths) -> None:
    git(root, "add", *(paths or ["-A"]))
    git(root, "commit", "-qm", "x")


def with_submodules(repo: Path, files: dict[str, str], subs: dict[str, dict[str, str]], gone=()) -> Path:
    """Make `repo` a git repo holding `files` (written first) and whatever is there already, with one checked-out
    submodule per path of `subs` (its files). `gone`: submodules that are not checked out (an empty folder)."""
    for path, inner in subs.items():
        for f, text in inner.items():
            (repo / path / f).parent.mkdir(parents=True, exist_ok=True)
            (repo / path / f).write_text(text)
        git(repo / path, "init", "-q")
        commit(repo / path)
    for f, text in files.items():
        (repo / f).parent.mkdir(parents=True, exist_ok=True)
        (repo / f).write_text(text)
    git(repo, "init", "-q")
    git(repo, "add", "-A")                                   # git warns of an embedded repo: that is the point
    for path in gone:
        (repo / path).mkdir(parents=True)
        sha = git(repo / next(iter(subs)), "rev-parse", "HEAD").strip()
        git(repo, "update-index", "--add", "--cacheinfo", f"160000,{sha},{path}")
    return repo
