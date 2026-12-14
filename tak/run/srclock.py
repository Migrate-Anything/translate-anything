"""The source repo is read-only during a migration, enforced by the file system instead of guessed from commands.

lock:    the files git tracks (and new files it does not ignore) lose their write bits (old modes saved in
         .tak/source_lock.json). Directories stay writable, so tools that drop caches next to the code
         (__pycache__, .venv, build/) still work.
check:   `tak next` compares the source's `git status` and HEAD with the snapshot taken at lock time and stops
         if they differ (a change made despite the lock, e.g. by chmod or a new file).
unlock:  the saved modes come back (at the end of the migration, or `tak source unlock`).
Files that were already read-only are not saved: when two workspaces share a source, the first lock owns them.
"""

from __future__ import annotations

import os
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


def accept(ws: Workspace) -> dict:
    """The change was on purpose: lock any new files and take a new snapshot."""
    return lock(ws)


def status(ws: Workspace) -> dict:
    rec = read_json(path(ws), default={})
    return {"locked": bool(rec.get("locked")), "files": len(rec.get("modes", {})), "at": rec.get("at"),
            "changed": changed(ws)}
