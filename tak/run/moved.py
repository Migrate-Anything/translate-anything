"""Where a file of the target is today, when it was moved after a book of tak's named it.

tak's books name the target's files by path: the plans (a unit's `owned_files`), `.tak/owners`, the translated test
files a test unit registered, the failures the deliverer said are the code's. Once the code is written, one agent
owns a whole fix loop and every file of the target (tak/phases/common/master.py), and it may move a file. Without
this, no book follows the move: when the agent of the test-fix loop moves code and test files (e.g. out of a package
the delivery's contract does not allow), the report calls the moved files "on no book of tak's" (real code, listed
with what a try-out command leaves behind) and says "missing file" for each path the plans still name; the
deliverer's brief lists the failures it reported under paths that are gone; and a translated test file that moves
reads as a test a unit wrote for its own code, which the deliverer is told to delete.

The target's history is tak's own (each round of a measure is a commit: tak/testing/target/tfiles.py `snapshot`), so
the moves are read there, and nowhere else: `table` walks the commits once and pairs, in each commit,
- what git itself calls a rename (at least half of the text is the same), and
- a file that went and a file that came with the same file name, when the commit has one of each with that name: a
  file moved and written again in the same round (e.g. one with only a quarter of its text left).
A file moved twice ends at today's path. Nothing is written: no book is changed and no record is kept. Each reader
of a book asks `follow` for the paths as the files are called now (tak/units/plan.py, tak/testing/translated/
testunits.py, tak/testing/target/tfiles.py, tak/testing/deliver/rounds.py), and the answer is made again from the
history whenever it has a new commit.

A path is followed only to a file that is there: a move whose new file went too changes nothing. When a file is
there under the old path as well (the name was used again for a new file), the book's entry names both: nothing
says which of the two it meant, and neither is then left on no book. And a path is followed only once the
workspace's code is written (`on`: its phase is the test-fix loop or a later one): in a repo split in modules a
later module may plan a new file where an earlier one left a path, and until that file is written its path is no
moved file.

Why it holds for any repo: the evidence is git's own comparison of the text and a file name; no language, tool or
folder is named, and no hint is read (it is the same with hints off). Measured on 41 saved runs: 36 have no path of a
book missing from the target and follow nothing; 3 (the same C library, to Java) have 30, 17 and 18, and all 65 are
followed, 64 by git's pairing and 1 by its name; the walk takes under 0.02 s on the largest target (3,545 files).

Not covered: a file split in two or two files made one (git names no pair); a move that is in no commit of tak's
yet (the next round, or the loop's end, commits it); a move before the target's first commit (the units are still
at work, and their own check says "missing file"); a file moved, written again and given another name; a commit
with more than LIMIT files gone and come (git then pairs only files that did not change); a folder a book names
(`x/`); a path two modules of a split repo use in turn (the later module's entry, once its code is written, names
the earlier module's moved file too); the paths a plan gives for its public names, its export layer and its
grammar files; what an agent wrote that names a file (the deliverer's own build files, a plan's text, a review's
words).
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import PurePosixPath

from tak.core.util import run_proc
from tak.run.ws import PHASES, Workspace

FROM = "testfix"        # the first phase in which a book's path may name a file that moved (module docstring)
LIMIT = 1000            # files gone and come in one commit that git still compares pair by pair (git's own default)
TIMEOUT = 30            # seconds for the walk of the history; past it nothing is followed
# The walk: tak's own commits, oldest first (a merge is read against its first parent), with every option that
# decides the answer written out, so no setting of the user's git changes it.
LOG = ("log", "--first-parent", "-m", "--reverse", "-M50%", f"-l{LIMIT}", "--no-color", "--no-ext-diff",
       "--no-textconv", "--name-status", "-z", "--format=%x01%H")
_COMMIT = re.compile(r"^\n?\x01([0-9a-f]{40,64})$")
_PAIR = re.compile(r"^[RC](\d*)$")


@dataclass(frozen=True)
class Move:
    """What a path became. `by`: "git" (git paired the two files by their text; `score`: the share of it that is
    the same, the lowest of the moves on the way) or "name" (one file gone and one come with that file name in one
    commit, somewhere on the way; no score). `commit`: the last commit that moved it."""
    to: str
    by: str
    score: int | None
    commit: str


def on(ws: Workspace) -> bool:
    """This workspace's books may name a file that moved: its code is written (the test-fix loop or later). A
    state that cannot be read: no."""
    try:
        return PHASES.index(ws.state.get("phase")) >= PHASES.index(FROM)
    except Exception:  # noqa: BLE001
        return False


def _key(path) -> str | None:
    """A book's path as git names the file, or None for what is never followed: a folder (`x/`), an absolute path,
    one that climbs out, an empty one."""
    if not isinstance(path, str) or not path.strip() or path.strip().endswith("/"):
        return None
    p = PurePosixPath(os.path.normpath(path.strip()))
    return None if p.is_absolute() or ".." in p.parts or str(p) in ("", ".") else str(p)


def _sig(repo) -> tuple | None:
    """What tells that the repo's history has a new commit, without asking git: the size and time of its HEAD's
    log (every commit adds a line), else of HEAD, the ref it names and the packed refs. None: no repo to read (no
    `.git` folder)."""
    g = repo / ".git"
    if not g.is_dir():
        return None

    def st(p) -> tuple:
        try:
            s = os.stat(p)
            return (s.st_ino, s.st_size, s.st_mtime_ns)
        except OSError:
            return ()
    if log := st(g / "logs" / "HEAD"):
        return ("log", *log)
    try:
        head = (g / "HEAD").read_text().strip()
    except (OSError, ValueError):
        return None
    ref = st(g / head[5:].strip()) if head.startswith("ref: ") else ()
    return ("head", head, *ref, *st(g / "packed-refs"))


def _commits(text: str):
    """git's answer to LOG, one commit at a time: (the commit, the pairs git names [(old, new, score)], the files
    that came, the files that went). Read by position: a status, then its one path, or two for a pair, so no path
    is taken for anything else whatever it holds."""
    toks = text.split("\0")
    sha, pairs, came, went = None, [], [], []
    i = 0
    while i < len(toks):
        tok = toks[i]
        if m := _COMMIT.match(tok):
            if sha is not None:
                yield sha, pairs, came, went
            sha, pairs, came, went = m.group(1), [], [], []
            i += 1
            continue
        status = tok.lstrip("\n")
        if sha is None or not status:
            i += 1
            continue
        if m := _PAIR.match(status):
            if i + 2 >= len(toks):
                break
            old, new = toks[i + 1], toks[i + 2]
            if status[0] == "R":
                pairs.append((old, new, int(m.group(1)) if m.group(1) else None))
            else:                           # a copy: the old file stays, a new one came
                came.append(new)
            i += 3
            continue
        if i + 1 >= len(toks):
            break
        (came if status[0] == "A" else went if status[0] == "D" else []).append(toks[i + 1])
        i += 2
    if sha is not None:
        yield sha, pairs, came, went


def _named(came: list[str], went: list[str]) -> list[tuple[str, str]]:
    """The files of one commit that git paired with nothing and that have the same file name, one gone and one come
    with it: (old, new)."""
    by: dict[str, tuple[list, list]] = {}
    for f in went:
        by.setdefault(PurePosixPath(f).name, ([], []))[0].append(f)
    for f in came:
        by.setdefault(PurePosixPath(f).name, ([], []))[1].append(f)
    return [(w[0], c[0]) for w, c in by.values() if len(w) == 1 and len(c) == 1]


def _walk(text: str) -> dict[str, tuple[Move, ...]]:
    """Every path that was moved -> what it is called at the end of the history (`table`)."""
    became: dict[str, dict[str, Move]] = {}
    for sha, pairs, came, went in _commits(text):
        step = {old: (new, "git", score) for old, new, score in pairs}
        named = _named(came, went)
        step |= {old: (new, "name", None) for old, new in named}
        gone = set(went) - {old for old, _ in named}
        if not step and not gone:
            continue
        for old, now_ in became.items():        # the paths moved before, by what this commit did to them
            nxt: dict[str, Move] = {}
            for p, mv in now_.items():
                if p in step:
                    to, by, score = step[p]
                    name = by == "name" or mv.by == "name"
                    scores = [s for s in (mv.score, score) if s is not None]
                    nxt[to] = Move(to, "name" if name else "git", None if name or not scores else min(scores), sha)
                elif p not in gone:
                    nxt[p] = mv
            became[old] = nxt
        for old, (to, by, score) in step.items():
            became.setdefault(old, {})[to] = Move(to, by, score, sha)
    return {old: tuple(mv for to, mv in sorted(now_.items()) if to != old)
            for old, now_ in became.items() if any(to != old for to in now_)}


_TABLES: dict[str, tuple[tuple, dict]] = {}     # a target repo -> (its history's signature, its table)


def table(ws: Workspace) -> dict[str, tuple[Move, ...]]:
    """Every path of the target that was moved in a commit -> what it is called now (more than one when the name
    was used again and that file moved too). Made by one walk of the target's history and kept for the process
    until the history has a new commit (`_sig`). {} when there is no history to read or git fails: nothing is then
    followed, as before."""
    repo = ws.top.target
    sig = _sig(repo)
    if sig is None:
        return {}
    key = str(repo)
    had = _TABLES.get(key)
    if had is not None and had[0] == sig:
        return had[1]
    try:
        res = run_proc(["git", "-C", str(repo), *LOG], timeout=TIMEOUT, errors="surrogateescape")
        got = _walk(res.stdout) if res.returncode == 0 else {}
    except Exception:  # noqa: BLE001
        got = {}
    _TABLES[key] = (sig, got)
    return got


def _there(p) -> bool:
    return p.is_file() or p.is_symlink()


def _now(ws: Workspace, path) -> list[Move]:
    if not on(ws):
        return []
    t = table(ws)
    key = _key(path) if t else None
    if key is None or key not in t:
        return []
    repo = ws.top.target
    return [mv for mv in t[key] if _there(repo / mv.to)]


def now(ws: Workspace, path) -> list[str]:
    """What the file a book of this workspace names by `path` was moved to: the paths it became that are there
    (module docstring); [] when it never moved, one path, or more when the name was used for more than one file."""
    return [mv.to for mv in _now(ws, path)]


def follow(ws: Workspace, paths, taken=()) -> list:
    """These paths of a book, as its files are called now: in the same order, each as it is written unless its
    file moved (`now`); then the path it became stands in its place, or after it when a file is there under the
    written path too. `taken`: paths that are another's as written; a moved file never takes one of them, nor a
    path the list itself writes (the entry then stays as it is)."""
    paths = list(paths)
    if not paths or not on(ws) or not table(ws):
        return paths
    repo = ws.top.target
    held = {_key(p) or p for p in [*taken, *paths]}     # a path written in the list itself is taken too
    out: list = []
    for p in paths:
        to = [t for t in now(ws, p) if t not in held]
        held.update(to)                     # a file two entries became is said once
        out += [*([] if to and not _there(repo / _key(p)) else [p]), *to]
    return out


def followed(ws: Workspace, paths) -> list[dict]:
    """The moves `follow` makes for these paths, for a report: [{from, to, by, score, commit}], by the old path."""
    return [{"from": p, "to": mv.to, "by": mv.by, "score": mv.score, "commit": mv.commit}
            for p in sorted({p for p in paths if isinstance(p, str)}) for mv in _now(ws, p)]
