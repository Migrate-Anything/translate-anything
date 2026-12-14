"""Small questions about a path relative to a repo root, written once: is a file under a folder, does an entry cover
a file, does a path stay inside the repo, does a glob match it. Paths here are strings with `/` between names, as
git and the agents' answers write them; only glob_disk reads the disk. Only the standard library: any module of the
kit may use it.

The globs have five meanings, kept apart on purpose: each reads the patterns of its own file (a profile's manifest
globs, its test globs, a delivery contract, a build-file list, a list of folders to leave out). On
`a.py x/a.py a/b a/c/d`:

| function | `*.py` | `a/*` |
|---|---|---|
| rooted_glob (from the root, as Path.glob) | `a.py` | `a/b` |
| glob_path (the whole path, on Python 3.12; 3.13 keeps `*` within one name) | `a.py x/a.py` | `a/b a/c/d` |
| glob_part (a name at any depth, or a folder above) | `a.py x/a.py` | `a/b a/c/d` |
| glob_name (the file's name; a glob with `/`: glob_path) | `a.py x/a.py` | `a/b a/c/d` |
| glob_disk (the files on disk, as Path.glob; `**` at the end: every file) | `a.py` | `a/b` |
"""
from __future__ import annotations

import fnmatch
import posixpath
import re
from pathlib import Path, PurePosixPath


def under(f: str, d: str, sep: str = "/") -> bool:
    """f is d or a name under it: `a/b` is under `a`, `ab` is not. `sep` is what joins the parts (`.` for a dotted
    name: `yaml.safe_load` is under `yaml`). d is taken as it is: a trailing `/` is not cut (see under_any)."""
    return f == d or f.startswith(d + sep)


def under_any(f: str, dirs) -> bool:
    """f is one of the folders or under one; a folder may end with `/` (`a/` and `a` are the same folder). An empty
    folder (or `/`) holds no relative path."""
    return any(under(f, d.rstrip("/")) for d in dirs)


def under_module(path: str, base: str, module_dir: bool = False) -> bool:
    """`path` is `base` or inside it. module_dir (the target profile's key): a module file keeps its submodules in
    the folder of its name, so `a/b/x.rs` is under `a/b.rs` (C#'s planner split bounds.rs into
    bounds/left_bound.rs). Without it a file holds only itself."""
    path, base = path.rstrip("/"), base.rstrip("/")
    stem = base[:-len(suf)] if module_dir and (suf := PurePosixPath(base).suffix) else ""
    return path == base or path.startswith(base + "/") or bool(stem and path.startswith(stem + "/"))


def covers(entry: str, f: str) -> bool:
    """An entry of an answer covers file f: an entry that ends with `/` is a folder and covers what is under it,
    any other entry covers only the file of that name."""
    return f.startswith(entry) if entry.endswith("/") else f == entry


def lookup(entries: list[dict]):
    """f -> its most specific entry (by "path", as covers: the file's own, else its deepest folder; the first of two
    entries with one path), found by walking up f's folders in a dict: fast on a huge repo (matching every entry
    took 46 s on Firefox)."""
    by: dict[str, dict] = {}
    for e in entries:
        by.setdefault(str(e.get("path", "")), e)

    def find(f: str) -> dict | None:
        if f in by:
            return by[f]
        i = len(f)
        while (i := f.rfind("/", 0, i)) > 0:
            if (e := by.get(f[:i + 1])) is not None:
                return e
        return None
    return find


def inside(p: str) -> bool:
    """p is a relative path that does not climb out of its root: not empty, not absolute, no `..` part. The checks
    that call it add their own rules (the root itself, `.git`)."""
    return bool(p) and not p.startswith("/") and ".." not in PurePosixPath(p).parts


def parent(f: str) -> str:
    """The folder of f, `.` for a file at the root."""
    return posixpath.dirname(f) or "."


# ---------------------------------------------------------------- globs (the module docstring)
def _rooted_rx(glob: str) -> re.Pattern:
    """A glob as Path.glob reads it: `*`, `?` and `[...]` within one folder name, `**` any folders (none too)."""
    out = []
    for part in glob.strip("/").split("/"):
        if part == "**":
            out.append("(?:[^/]+/)*")
            continue
        i, seg = 0, ""
        while i < len(part):
            c = part[i]
            if c == "*":
                seg += "[^/]*"
            elif c == "?":
                seg += "[^/]"
            elif c == "[" and (j := part.find("]", i + 2)) > 0:
                body = part[i + 1:j]
                seg += "[" + ("^" + body[1:] if body.startswith("!") else body) + "]"
                i = j
            else:
                seg += re.escape(c)
            i += 1
        out.append(seg + "/")
    rx = "".join(out)
    return re.compile((rx[:-1] if rx.endswith("/") else rx + ".+") + r"\Z")


def rooted_glob(files: list[str], glob: str) -> list[str]:
    """The files of `files` a glob of the profile matches as Path.glob would from the repo's root (`**/Makefile`,
    `requirements*.txt`: at the root only)."""
    rx = _rooted_rx(glob)
    return [f for f in files if rx.match(f)]


def glob_path(rel: str, pattern: str) -> bool:
    """The whole path matches the glob: PurePosixPath.full_match where Python has it (3.13), else fnmatch, where `*`
    also crosses `/`, on the glob with its `**/` folders taken out too."""
    p = PurePosixPath(rel)
    if hasattr(p, "full_match"):
        return p.full_match(pattern)
    variants = {pattern, pattern.replace("**/", ""), pattern.replace("/**/", "/")}
    return any(fnmatch.fnmatch(rel, v) for v in variants)


def glob_part(rel: str, pat: str) -> bool:
    """A delivery contract's pattern: with no `/` it matches a file or folder name at any depth (as in .gitignore),
    else `rel` or a folder above it matches it as glob_path does. A trailing `/` is cut."""
    pat = pat.rstrip("/")
    parts = PurePosixPath(rel).parts
    if "/" not in pat:
        return any(PurePosixPath(p).match(pat) for p in parts)
    return any(glob_path("/".join(parts[:i]), pat) for i in range(1, len(parts) + 1))


def glob_name(f: str, globs: list[str]) -> bool:
    """One of the globs matches the file's name (case counts), or, for a glob with a `/`, its path as glob_path."""
    name = Path(f).name
    return any(fnmatch.fnmatchcase(name, g) if "/" not in g else glob_path(f, g) for g in globs)


def glob_disk(root: Path, patterns: list[str]) -> list[Path]:
    """The files under `root` the globs match, outside .git. A glob that ends in `**` means every file under that
    folder, at any depth: Python before 3.13 matches only folders there (so `**/third_party/**` left no file out of
    the line count), and glob_path reads such a glob as files too."""
    seen: dict[Path, None] = {}
    for pat in patterns:
        if pat == "**" or pat.endswith("/**"):
            pat += "/*"
        for p in sorted(root.glob(pat)):
            if p.is_file() and ".git" not in p.parts:
                seen[p] = None
    return list(seen)
