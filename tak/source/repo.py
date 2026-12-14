"""The files of a repo, as every step that reads the source sees them: the ones git tracks; in a
folder git does not track, every file outside dot folders and the language's `skip_dirs` (dependency and build
folders: no list of tracked files tells which of them is the repo's own).

A git submodule (another repo checked out in a folder of this one) is no file of the repo: git lists the whole
folder as one line, and its files are a dependency's, there on the disk like an installed package (`submodules`,
`submodule_files`; the deps scan names what the code uses of it)."""

from __future__ import annotations

import os
from pathlib import Path

from tak.core import git
from tak.core.paths import under
from tak.run.ws import Workspace

GITLINK = "160000"      # the mode of a submodule's line in git's index: one line for the whole folder
SYMLINK = "120000"      # the mode of a symbolic link: one line too, whatever it leads to


def _index(src: Path) -> list[tuple[str, str]]:
    """Git's index at `src`: (path, mode) of each line, sorted by path, one per path (a file in a merge conflict
    has up to three lines); [] when git tracks nothing there, or `src` is no git repo."""
    rows: dict[str, str] = {}
    for line in (git.out(src, "ls-files", "-s", "-z") or "").split("\0"):
        head, tab, path = line.partition("\t")              # "<mode> <object> <stage>\t<path>"
        if tab and path:
            rows[path] = head.split(" ", 1)[0]
    return sorted(rows.items())


def listed(src: Path, skip=()) -> list[str]:
    """The files of the repo at `src`, sorted: the ones git tracks when it tracks any there (a deleted file it still
    tracks is listed: callers read what is on the disk); else a walk of the folder that leaves out dot folders and
    the folders named in `skip` (a source untracked inside another repo's work tree, or no git at all). Never a line
    of git that is no file: a submodule (its files are a dependency's, see `submodules`), a symbolic link to a folder
    or to nothing (a link to a file is listed: it reads as that file)."""
    if rows := _index(src):
        return [f for f, mode in rows if mode != GITLINK and (mode != SYMLINK or (src / f).is_file())]
    skip = set(skip)
    found = []
    for here, dirs, names in os.walk(src):
        dirs[:] = sorted(d for d in dirs if not d.startswith(".") and d not in skip)
        rel = os.path.relpath(here, src)
        found += [n if rel == "." else f"{rel}/{n}".replace(os.sep, "/") for n in names
                  if n != ".git" and os.path.isfile(os.path.join(here, n))]     # .git: a nested checkout's own file
    return sorted(found)


def submodules(src: Path) -> list[dict]:
    """The git submodules of the repo at `src`, by path: [{"path", "name", "url", "checked_out"}]. Each is a line of
    mode 160000 in git's index (one added with no line in .gitmodules counts too: the mode is the fact). `name`: the
    last part of the path (third_party/zlib -> zlib), the whole path with `-` when two end the same; `url`:
    .gitmodules's, "" when it has none; `checked_out`: its folder holds a repo (a `.git`), so its files are on the
    disk. [] in a folder git does not track."""
    paths = [f for f, mode in _index(src) if mode == GITLINK]
    if not paths:
        return []
    by_name: dict[str, dict[str, str]] = {}
    cfg = git.out(src, "config", "-z", "-f", ".gitmodules", "--get-regexp", r"^submodule\..*\.(path|url)$") \
        if (src / ".gitmodules").is_file() else None
    for item in (cfg or "").split("\0"):
        key, nl, val = item.partition("\n")                   # "submodule.<name>.<path|url>\n<value>"
        if nl and key.startswith("submodule."):
            name, _, what = key[len("submodule."):].rpartition(".")
            by_name.setdefault(name, {})[what] = val
    urls = {d["path"].rstrip("/"): d.get("url", "") for d in by_name.values() if d.get("path")}
    last = [p.rsplit("/", 1)[-1] for p in paths]
    return [{"path": p, "name": n if last.count(n) == 1 else p.replace("/", "-"), "url": urls.get(p, ""),
             "checked_out": os.path.lexists(src / p / ".git")} for p, n in zip(paths, last)]


def submodule_files(src: Path, skip=()) -> dict[str, list[str]]:
    """The files inside each checked-out submodule of the repo at `src`: its path -> its files (`listed` there, and
    those of its own submodules: one dependency), as paths from `src`. Not the repo's files: what an include or an
    import of the repo's code may name (tak/source/depscan.py)."""
    out: dict[str, list[str]] = {}
    for s in submodules(src):
        if s["checked_out"]:
            at = src / s["path"]
            inner = [f for fs in submodule_files(at, skip).values() for f in fs]
            out[s["path"]] = sorted(f"{s['path']}/{f}" for f in [*listed(at, skip), *inner])
    return out


def under_submodule(f: str, subs: list[dict]) -> bool:
    """`f` is a submodule's path or a path inside one."""
    return any(under(f, s["path"]) for s in subs)


def outside(f: str, skip=()) -> bool:
    """f is in no dot folder and no folder named in `skip`: the rule of the walk (listed), for what git lists too
    where no analysis says what a file is (a manifest, a profile drafted before the roles)."""
    return not any(d.startswith(".") or d in skip for d in f.split("/")[:-1])


def skip_dirs(ws: Workspace) -> tuple[str, ...]:
    """The source languages' `skip_dirs` (a mixed repo: every side's)."""
    return tuple(sorted({d for s in ws.top.profile.sides for d in s.skip_dirs}))


def repo_files(ws: Workspace) -> list[str]:
    """The source repo's files (listed): the one list the analysis, the links and the dependency scan read."""
    return listed(ws.source, skip_dirs(ws))


def binary(p: Path) -> bool:
    """The file holds a NUL byte in its first 8 KB (a file that cannot be read: no)."""
    try:
        with open(p, "rb") as fh:
            return b"\0" in fh.read(8192)
    except OSError:
        return False
