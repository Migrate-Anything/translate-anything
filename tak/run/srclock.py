"""The source repo is read-only during a migration, enforced by the file system instead of guessed from commands.

lock:    the files git tracks (and new files it does not ignore) lose their write bits (old modes saved in
         .tak/source_lock.json). Directories stay writable, so tools that drop caches next to the code
         (__pycache__, .venv, build/) still work.
check:   `tak next` compares the source's `git status` and HEAD with the snapshot taken at lock time and stops
         if they differ (a change made despite the lock, e.g. by chmod).
tidy:    new files alone are no such change: directories stay writable, so a script that runs in the source drops its
         output there. They are moved to .tak/source_strays/ (kept, not deleted), and the source is as it was.
unlock:  the saved modes come back (at the end of the migration, or `tak source unlock`).
Files that were already read-only are not saved: when two workspaces share a source, the first lock owns them.
"""

from __future__ import annotations

import os
import shutil
import stat
from pathlib import Path

from tak.core import git
from tak.core.git import WRITE
from tak.core.util import now, read_json, write_json
from tak.run.ws import Workspace


def path(ws: Workspace) -> Path:
    return ws.top.tak / "source_lock.json"


def _files(src: Path) -> list[str]:
    out = git.out(src, "ls-files", "-z", "--cached", "--others", "--exclude-standard")   # tracked + new, not ignored
    if out is not None:
        return [f for f in out.split("\0") if f]
    return [str(p.relative_to(src)) for p in src.rglob("*") if p.is_file() and ".git" not in p.relative_to(src).parts]


def snapshot(src: Path) -> dict | None:
    """What git says about the source now (None if it is not a git repo)."""
    head = git.out(src, "rev-parse", "HEAD")
    st = git.out(src, "status", "--porcelain", "-z")
    if head is None or st is None:
        return None
    return {"head": head.strip(), "status": sorted(x for x in st.split("\0") if x)}


def lock(ws: Workspace) -> dict:
    src = ws.source
    rec = read_json(path(ws), default={})
    modes = rec.get("modes", {}) if rec.get("locked") else {}
    for f in _files(src):
        p = src / f
        try:
            m = os.lstat(p).st_mode
        except OSError:
            continue
        if stat.S_ISREG(m) and m & WRITE:
            modes.setdefault(f, stat.S_IMODE(m))
            os.chmod(p, stat.S_IMODE(m) & ~WRITE)
    rec = {"locked": True, "at": now(), "modes": modes, "snapshot": snapshot(src)}
    write_json(path(ws), rec)
    return {"locked": len(modes), "git": rec["snapshot"] is not None}


def unlock(ws: Workspace) -> dict:
    rec = read_json(path(ws), default={})
    if not rec.get("locked"):
        return {"unlocked": 0}
    n = 0
    for f, m in rec.get("modes", {}).items():
        try:
            os.chmod(ws.source / f, m)
            n += 1
        except OSError:
            pass                       # the file is gone
    rec.update(locked=False, unlocked_at=now(), modes={})
    write_json(path(ws), rec)
    return {"unlocked": n}


def ensure(ws: Workspace) -> None:
    """Lock once per workspace (also for workspaces made before the lock existed); never after the end."""
    if not path(ws).exists() and ws.state["phase"] != "done":
        lock(ws)


def changed(ws: Workspace) -> list[str]:
    """What differs from the snapshot: changed or new files, or a moved HEAD ([] if not a git repo)."""
    rec = read_json(path(ws), default={})
    old = rec.get("snapshot")
    if not rec.get("locked") or not old:
        return []
    cur = snapshot(ws.source)
    if cur is None:
        return []
    out = sorted(set(cur["status"]) - set(old["status"]))
    if cur["head"] != old["head"]:
        out.insert(0, f"HEAD moved: {old['head'][:12]} -> {cur['head'][:12]}")
    return out


def tidy(ws: Workspace, new: list[str]) -> list[str]:
    """Move the files that are new in the source since the lock out of it (`new`: what `changed` told); the paths moved
    (relative to the source).

    All or nothing: when anything else changed too (a file git tracks, the index, HEAD), or a new entry lies outside
    the source folder (a source that is one folder of a bigger repo), nothing moves and `changed` still tells. A new
    file may then be the other half of that change (a tracked file renamed), which a person has to see whole.
    A file that was there at the lock never moves, nor one git ignores."""
    if not all(x.startswith("?? ") for x in new):
        return []
    src = ws.source
    prefix = git.out(src, "rev-parse", "--show-prefix")          # `status` counts paths from the repo's top
    others = git.out(src, "ls-files", "-z", "--others", "--exclude-standard")
    if prefix is None or others is None:
        return []
    prefix = prefix.rstrip("\n")
    had = read_json(path(ws), default={}).get("modes", {})
    files = [f for f in others.split("\0") if f and f not in had]
    found: dict[str, list[str]] = {}
    for x in new:                                                # `?? a.txt`, or `?? dir/` for all that is in it
        e = x[3:]
        found[e] = [f for f in files if prefix + f == e or (e.endswith("/") and (prefix + f).startswith(e))]
    if not all(found.values()):
        return []
    dest = ws.top.tak / "source_strays" / now().replace(":", "")
    moved = []
    for f in sorted({f for fs in found.values() for f in fs}):
        to = dest / f.rstrip("/")                                # `clone/`: a git repo of its own, moved whole
        to.parent.mkdir(parents=True, exist_ok=True)
        try:
            shutil.move(src / f.rstrip("/"), to)
        except OSError:
            continue                                             # still there (`changed` tells), or gone by itself
        moved.append(f)
        for d in (src / f.rstrip("/")).parents:                  # the folders made for it
            if d == src:
                break
            try:
                d.rmdir()
            except OSError:
                break                                            # not empty
    if moved:
        ws.top.note(f"{len(moved)} new files in the source repo moved to {dest}: {moved[:10]} (the source stays as the "
                    f"run found it; to add one on purpose, put it back and run `tak source accept --ws {ws.top.root}`)")
    return moved


def accept(ws: Workspace) -> dict:
    """The change was on purpose: lock any new files and take a new snapshot."""
    return lock(ws)


def status(ws: Workspace) -> dict:
    rec = read_json(path(ws), default={})
    return {"locked": bool(rec.get("locked")), "files": len(rec.get("modes", {})), "at": rec.get("at"),
            "changed": changed(ws)}
