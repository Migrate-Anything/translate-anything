"""Git helpers for the target repo (rounds are commits + tags)."""

from __future__ import annotations

import fcntl
import hashlib
import os
import stat
import threading
from contextlib import contextmanager
from pathlib import Path

from tak import __version__
from tak.core.util import PLUGIN_ROOT, TakError, run, run_proc, write_atomic

IDENT = ["-c", "user.name=translate-anything", "-c", "user.email=tak@localhost"]


def git(repo: Path, *args: str, check: bool = True) -> str:
    res = run(["git", *IDENT, *args], cwd=repo)
    if check and res.returncode != 0:
        raise TakError(f"git {' '.join(args)} failed: {res.stderr.strip()}")
    return res.stdout.strip()


def out(repo: Path, *args: str, timeout: float | None = None, input: str | None = None) -> str | None:
    """What git prints for a question (`git -C repo ...`, as it printed it), None when git fails: a folder that is no
    repo, or none at all, is a failure too."""
    res = run(["git", "-C", str(repo), *args], timeout=timeout, input=input)
    return res.stdout if res.returncode == 0 else None


def without_stash(refs: dict) -> dict:
    """refs as `refs` reads them, the stash left out (a new stash is only booked, tak/driver/frozen.py)."""
    return {k: v for k, v in refs.items() if k != "stash"}


def ensure_repo(repo: Path) -> None:
    if not (repo / ".git").exists():
        git(repo, "init", "-q")


# ---------------------------------------------------------------- a repo's history, locked
# The target repo's history is tak's: each round is a commit and a tag, and many agents work in that repo at once. One
# agent's `git reset --hard` or `git stash` there takes away what another has not handed in yet. A shell command's
# words are not judged: the command has not run yet, so a guess of which repo its git would change is wrong both
# ways (on 186,326 commands of saved runs such a guess denied 47, about 26 of them an agent building a sample repo of
# its own, written with `cd` instead of `git -C`, and it missed every git a script, a Python file or a git library
# started). Instead, while agents are at work (a dispatch is open,
# tak/driver/dispatch.py) the repo's `.git` loses its write bits, as the source's files do (tak/run/srclock.py), and
# git itself refuses. Tried on git 2.53: status, diff, log, show and the listing forms go on; add, commit, reset,
# checkout, restore, stash, tag, branch, switch, update-ref, rm, gc, config, worktree and commit-tree all fail with
# "Permission denied", HEAD, the refs, the stash and the files not committed as they were. A repo of an agent's own
# is not touched, wherever it lies and however its commands are written.
# Not held: the work files against `git clean`, `git checkout-index -f` or a plain `rm` (git writes nothing in
# `.git` for them); an agent that gives the write bits back (it runs as tak's user: `opened` tells, and the refs are
# put back after, tak/driver/frozen.py); a run as root or a disk that keeps no modes (`lock` says so); the moments one
# of tak's own commands holds the repo open; the group's and others' write bits, which do not come back.
LOCKED = "tak-locked"               # in `.git`: tak holds this history; also the file tak's own writers queue on
WRITE = stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH  # every write bit (the source's lock takes them too)
_OPEN = threading.RLock()
_DEPTH: dict[str, int] = {}         # the repos this process holds open now (`writing`, entered again inside itself)


def _gitdir(repo: Path) -> Path | None:
    """The repo's own `.git` folder; None for a worktree's or a submodule's `.git` file (its history is elsewhere)."""
    g = Path(repo) / ".git"
    return g if g.is_dir() and not g.is_symlink() else None


def _entries(g: Path):
    """What the lock closes: every folder under `.git` and every plain file outside `objects/`. Of `objects/` only
    the folder and the folders right under it: git keeps the files there read-only itself, and a big repo has
    hundreds of thousands of them. No symlink is followed."""
    top, objects = str(g), os.path.join(str(g), "objects")
    yield top
    for dp, dns, fns in os.walk(top):
        dns[:] = [d for d in dns if not os.path.islink(os.path.join(dp, d))]
        yield from (os.path.join(dp, d) for d in dns)
        if dp == objects:
            dns[:] = []
            continue
        yield from (f for f in (os.path.join(dp, n) for n in fns) if not os.path.islink(f))


def _set(g: Path, write: bool) -> bool:
    """Give the owner the write bit on every entry, or take everyone's away. True when an entry had one already."""
    had = False
    for p in _entries(g):
        try:
            mode = stat.S_IMODE(os.lstat(p).st_mode)
            had = had or bool(mode & WRITE)
            new = mode | stat.S_IWUSR if write else mode & ~WRITE
            if new != mode:
                os.chmod(p, new)
        except OSError:
            continue
    return had


def _note(m: Path) -> None:
    """Keep in the marker that the repo was found open by someone other than `writing`."""
    try:
        mode = stat.S_IMODE(os.lstat(m).st_mode)
        os.chmod(m, mode | stat.S_IWUSR)
        m.write_text("opened\n")
        os.chmod(m, mode)
    except OSError:
        pass


@contextmanager
def _turn(m: Path):
    """This process's turn among tak's writers of the repo (a lock on the marker file, held inside). Gives the open
    marker, or None when the repo was unlocked before the turn came."""
    try:
        fd = os.open(m, os.O_RDONLY)
    except OSError:
        yield None
        return
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield fd if os.fstat(fd).st_nlink else None
    finally:
        os.close(fd)


@contextmanager
def writing(repo: Path):
    """One of tak's own commands writes the repo's history: a locked repo is open inside, and locked again after. The
    writers of other processes wait in turn; this process may enter again inside itself. A repo tak does not hold
    locked (no marker): nothing is done."""
    g = _gitdir(repo)
    m = g / LOCKED if g else None
    if m is None or not m.exists():
        yield
        return
    key = os.path.realpath(g)
    with _OPEN:
        if _DEPTH.get(key):
            _DEPTH[key] += 1
            try:
                yield
            finally:
                _DEPTH[key] -= 1
            return
        with _turn(m) as fd:
            if fd is None:
                yield
                return
            if _set(g, True):                        # no writer of tak's leaves it open: someone else opened it
                _note(m)
            _DEPTH[key] = 1
            try:
                yield
            finally:
                _DEPTH.pop(key, None)
                if m.exists():
                    _set(g, False)


def lock(repo: Path) -> bool:
    """tak holds the repo's history from now on: nothing under its `.git` can be made, changed or removed, but inside
    `writing`. True when the lock has force (False: no `.git` folder, a run as root, a disk that keeps no modes).
    A repo locked already stays so; write bits found on it then are noted (`opened`)."""
    g = _gitdir(repo)
    if g is None:
        return False
    m = g / LOCKED
    with _OPEN:
        was = m.exists()
        if not was:
            try:
                m.touch()
            except OSError:                          # closed, its marker gone
                _set(g, True)
                try:
                    m.touch()
                except OSError:
                    return False
        if not _DEPTH.get(os.path.realpath(g)):
            with _turn(m) as fd:
                if fd is not None and _set(g, False) and was:
                    _note(m)
    return not os.access(g, os.W_OK)


def unlock(repo: Path) -> None:
    """The repo is its owner's again (the write bit back on every entry), after the writers at work."""
    g = _gitdir(repo)
    if g is None or not (g / LOCKED).exists():
        return
    with writing(repo):
        try:
            (g / LOCKED).unlink()
        except OSError:
            pass


def locked(repo: Path) -> bool:
    g = _gitdir(repo)
    return g is not None and (g / LOCKED).exists()


def opened(repo: Path) -> bool:
    """A locked repo was opened by someone other than `writing`: an entry has a write bit now, or tak found one when
    it came to write or to lock again (the marker keeps it). An agent gave the bits back, or a command of tak's was
    killed while it wrote. Asked after the writers at work."""
    g = _gitdir(repo)
    m = g / LOCKED if g else None
    if m is None or not m.exists():
        return False
    with _OPEN:
        if _DEPTH.get(os.path.realpath(g)):
            return False
        with _turn(m) as fd:
            if fd is None:
                return False
            if os.read(fd, 16).strip():
                return True
            for p in _entries(g):
                try:
                    if stat.S_IMODE(os.lstat(p).st_mode) & WRITE:
                        return True
                except OSError:
                    continue
            return False


def commit_staged(repo: Path, message: str, tag: str | None = None) -> str:
    """What is staged, committed (an empty commit when nothing is), and tagged."""
    with writing(repo):
        git(repo, "commit", "-q", "--allow-empty", "-m", message)
        if tag:
            git(repo, "tag", "-f", tag)
    return git(repo, "rev-parse", "HEAD")


# ---------------------------------------------------------------- what a measure left in the target
# A measure (a test round's translated tests, difftest, corpus, kept suites, acceptance cases) runs the target's code;
# it must leave the target as it found it. The target is committed right before a round, so `git status` is a cheap
# snapshot that knows no language and no file name: the build folders are left out by git's ignore rules (for the
# target repo tak's own lines are among them, and what they miss is dropped: tak/testing/target/tfiles.py `status`).
def status(repo: Path) -> dict[str, str]:
    """path -> its two-letter git status for every file not as committed (new, changed, deleted); files git's ignore
    rules leave out are not listed. {} when the folder is not a git repo or git fails."""
    if not (repo / ".git").exists():
        return {}
    res = out(repo, "status", "--porcelain", "-z", "--untracked-files=all", "--no-renames")
    if res is None:
        return {}
    return {e[3:]: e[:2] for e in res.split("\0") if len(e) > 3}


def dirtied(before: dict[str, str], after: dict[str, str]) -> dict[str, str]:
    """The files whose state changed between two snapshots: path -> its status after."""
    return {p: c for p, c in sorted(after.items()) if before.get(p) != c}


def put_back(repo: Path, changed: dict[str, str]) -> None:
    """Undo what a command did to these files only (dirtied's result): a new file goes, a changed or deleted one gets
    its committed text back. The rest of the repo is not touched."""
    tracked = [p for p, c in changed.items() if c != "??"]
    if tracked:
        with writing(repo):
            git(repo, "restore", "--source=HEAD", "--staged", "--worktree", "--", *tracked, check=False)
    root = repo.resolve()
    for p, c in changed.items():
        if c != "??":
            continue
        f = repo / p
        if f.is_file() or f.is_symlink():
            f.unlink()
        d = f.parent
        while d.resolve() != root and d.is_dir() and not any(d.iterdir()):
            d.rmdir()
            d = d.parent


# ---------------------------------------------------------------- the files of the repo, by patterns that are tak's own
# The repo's .gitignore is a file of the code: an agent writes it, drops a line, adds one. What tak must know for
# sure (its build folders are no code) is given here as patterns of its own (gitignore lines, matched by git): kept
# in .git/info/exclude, which `add -A`, `status` and `clean` obey, and given on the command line (`-x`) where the
# answer must hold against a `!line` of the .gitignore too (a .gitignore is read before info/exclude; `-x` before
# both). tak/testing/target/tfiles.py is the target repo's use of these.
BATCH = 200       # paths given to one git command line


def _x(patterns) -> list[str]:
    return [a for p in patterns for a in ("-x", p)]


def set_excludes(repo: Path, patterns) -> None:
    """The repo's .git/info/exclude holds these lines, and only them (written when it differs; a temp file renamed,
    so two commands at once leave a whole file)."""
    if not (repo / ".git").is_dir():
        return
    f = repo / ".git" / "info" / "exclude"
    text = "".join(p + "\n" for p in patterns)
    try:
        if f.is_file() and f.read_text() == text:
            return
        with writing(repo):
            write_atomic(f, text)
    except OSError:
        pass


def matching(repo: Path, patterns, paths=None, cached_only: bool = False) -> set[str]:
    """The repo's files one of the patterns matches, whatever its .gitignore says: the tracked ones, and (not
    `cached_only`) the new ones too. `paths`: only among these."""
    patterns = list(patterns)
    if not patterns or not (repo / ".git").exists() or (paths is not None and not paths):
        return set()
    cmd = ["--literal-pathspecs", "ls-files", "-z", "--cached", *([] if cached_only else ["--others"]), "-i",
           *_x(patterns)]
    ps = sorted(paths) if paths is not None else None
    got: set[str] = set()
    for i in range(0, len(ps) if ps is not None else 1, BATCH):
        res = out(repo, *cmd, *(["--", *ps[i:i + BATCH]] if ps is not None else []))
        if res is not None:
            got.update(f for f in res.split("\0") if f)
    return got


def files(repo: Path, exclude=(), strict: bool = False, paths=None) -> list[str]:
    """Every file of the repo as git lists it, tracked or new, not the ones its ignore rules leave out, nor one a
    pattern of `exclude` matches (tracked or not); [] when the folder is not a git repo (`strict`: TakError when git
    fails). `paths`: only these files and what is under these folders (git does not walk the rest of the repo, nor a
    folder its rules leave out)."""
    if not (repo / ".git").exists() or (paths is not None and not paths):
        return []
    exclude = list(exclude)
    ps = sorted(paths) if paths is not None else None
    res = run(["git", "--literal-pathspecs", "ls-files", "-z", "--cached", "--others", "--exclude-standard",
               *_x(exclude), *(["--", *ps] if ps is not None else [])], cwd=repo)
    if res.returncode != 0:
        if strict:
            raise TakError(f"git ls-files failed in {repo}: {res.stderr[-500:]}")
        return []
    return sorted({f for f in res.stdout.split("\0") if f} - matching(repo, exclude, paths=ps, cached_only=True))


def named(repo: Path, name: str) -> list[str]:
    """The repo's files that have this plain name, in any folder: the tracked ones, and the new ones its ignore
    rules do not leave out (git walks no folder they leave out, and reads no file). [] when the folder is not a git
    repo or git fails."""
    if not (repo / ".git").exists():
        return []
    res = out(repo, "ls-files", "-z", "--cached", "--others", "--exclude-standard", "--", f":(glob)**/{name}")
    return sorted({f for f in res.split("\0") if f}) if res is not None else []


def _by_stdin(repo: Path, args: list[str], paths) -> None:
    ps = sorted(set(paths))
    if ps and (repo / ".git").exists():
        with writing(repo):
            run_proc(["git", *IDENT, "--literal-pathspecs", *args, "--pathspec-from-file=-", "--pathspec-file-nul"],
                     cwd=repo, input="\0".join(ps) + "\0")


def untrack(repo: Path, paths) -> None:
    """git no longer tracks these files; they stay on the disk."""
    _by_stdin(repo, ["rm", "--cached", "-q", "--ignore-unmatch"], paths)


def force_add(repo: Path, paths) -> None:
    """These files are staged, an ignore rule over them or not (each name read as it is written)."""
    _by_stdin(repo, ["add", "-f"], [p for p in paths if (repo / p).is_file() or (repo / p).is_symlink()])


def ignored_by(repo: Path, paths) -> dict[str, tuple[str, str, str]]:
    """path -> (the file of the rule, its line, the pattern) for each of `paths` an ignore rule of the repo hides
    (tracked or not: the rules are asked, not the index)."""
    ps = sorted(set(paths))
    if not ps or not (repo / ".git").exists():
        return {}
    out: dict[str, tuple[str, str, str]] = {}
    for i in range(0, len(ps), BATCH):
        res = run_proc(["git", "check-ignore", "-z", "-v", "--no-index", "--stdin"], cwd=repo,
                       input="\0".join(ps[i:i + BATCH]) + "\0")
        if res.returncode != 0:              # 1: none of them; more: git failed
            continue
        rec = res.stdout.split("\0")
        for j in range(0, len(rec) - 3, 4):
            src, line, pat, path = rec[j:j + 4]
            if not pat.startswith("!"):      # a `!line` is the last word on the file: it is not hidden
                out[path] = (src, line, pat)
    return out


def refs(repo: Path) -> dict:
    """The repo's history as tak left it: HEAD (the branch it names, else its commit), every branch and tag, and
    the stash apart (tak/driver/frozen.py). {} when the folder is not a git repo."""
    if not (repo / ".git").exists():
        return {}
    head = git(repo, "symbolic-ref", "-q", "HEAD", check=False)
    sha = git(repo, "rev-parse", "-q", "--verify", "HEAD", check=False)
    res = out(repo, "for-each-ref", "--format=%(refname) %(objectname)")
    rs = dict(line.split(" ", 1) for line in res.splitlines() if " " in line) if res is not None else {}
    stash = rs.pop("refs/stash", "")
    return {"head": head, "sha": sha, "refs": rs, "stash": stash}


def put_refs(repo: Path, old: dict) -> bool:
    """Put HEAD, the branches and the tags back as `refs` saw them (the stash stays); the index and the work tree are
    not touched. True when they are as they were."""
    cur = refs(repo)
    if not cur:
        return False
    with writing(repo):
        for name, sha in (old.get("refs") or {}).items():
            if cur["refs"].get(name) != sha:
                git(repo, "update-ref", name, sha, check=False)
        for name in cur["refs"]:
            if name not in (old.get("refs") or {}):
                git(repo, "update-ref", "-d", name, check=False)
        if old.get("head"):
            if cur["head"] != old["head"]:
                git(repo, "symbolic-ref", "HEAD", old["head"], check=False)
        elif old.get("sha"):
            git(repo, "update-ref", "--no-deref", "HEAD", old["sha"], check=False)
    now = refs(repo)
    return without_stash(now) == without_stash(old)


def kit_mark(root: Path | None = None) -> dict:
    """The kit's version as it runs now: {version, sha, dirty, diff}. `dirty`: tracked files changed and not committed
    (a change in progress); `diff`: a short hash of those changes, so two different changes in progress differ. A kit
    that is not a git checkout (an installed plugin) has only its version."""

    root = Path(root or os.environ.get("TAK_PLUGIN_ROOT") or PLUGIN_ROOT)
    mark = {"version": __version__, "sha": None, "dirty": False, "diff": None}
    head = (out(root, "rev-parse", "HEAD") or "").strip()
    if not head:
        return mark
    mark["sha"] = head
    if (out(root, "status", "--porcelain", "--untracked-files=no") or "").strip():
        mark["dirty"] = True
        mark["diff"] = hashlib.sha256((out(root, "diff", "HEAD") or "").encode()).hexdigest()[:12]
    return mark


def same_kit(a: dict, b: dict) -> bool:
    return (a.get("version"), a.get("sha"), a.get("diff")) == (b.get("version"), b.get("sha"), b.get("diff"))
