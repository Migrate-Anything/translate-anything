"""Each unit's scratch folder, and the files agents leave where they do not belong.

Agents use per-unit scratch folders for probes, temporary source copies, and builds.
This keeps temporary files out of the target, tak state, and shared temporary storage.

<ws>/.scratch/<key>/          the unit's own (key: [<module>.]<phase>.<unit>): `tak brief` makes it and names it in
                              the brief; it is deleted once the unit passed and its agent is back (`returned`)
<ws>/.scratch/.units/<key>.json  tak: {"phase", "unit", "module", "at", "ended"?}: when the unit's agent first read
                              its brief in this try, and when the try ended (times in seconds since the epoch)
<ws>/.scratch/tmp/            TMPDIR of a headless run (scripts/translate.sh): what tools put in the temp dir
<ws>/.scratch/strays/<label>/ tak: strays moved there at the end of each dispatch (kept, never deleted)
The headless driver runs in <ws>/.scratch, so a file written to a relative path after a failed `cd` lands there.

A stray: an entry at the workspace root or in .tak/ that tak does not write (ROOT_NAMES, tak/core/owned.py), or a loose
entry of .scratch/ itself. `tak verify` of a unit fails while a stray changed after the unit started and no other
unit was at work then (units run side by side: a stray two of them could have made is pinned on neither). The rest
are moved to .scratch/strays/ when the dispatch ends, with a note in REPORT.md.

Not covered: files outside the workspace (in /tmp, or next to it when the driver runs elsewhere, e.g. an
interactive /translate session): the brief forbids them, nothing checks them; strays inside the folders tak owns
(.tak/tests/, target/): those are the unit's owned files or the guard's (hooks/guard.py) to judge, and a file of
the target on no book is named at the delivery and in REPORT.md, not pinned on a unit (tak/testing/target/tfiles.py `unheld`:
in 13 such files of old runs, none was made while one unit alone was at work); the files its
freeze rules hold are checked after the agents by tak/driver/frozen.py, which reads the units' windows here (`at_work`).
"""

from __future__ import annotations

import os
import shutil
import time
from pathlib import Path

from tak.core import owned
from tak.core.util import read_json, rmtree, slug, write_json
from tak.run import dispatched
from tak.run.ws import Workspace

DIR = ".scratch"
ROOT_NAMES = frozenset({".tak", "target", "delivered", "REPORT.md", ".gitignore", DIR})
TAK_NAMES = owned.NAMES                            # every name that may sit right under .tak/
OWN = frozenset({".units", "tmp", "strays"})      # tak's own entries of .scratch/ (the rest: unit folders or strays)
CACHE_TAG = "CACHEDIR.TAG"
WALK_MAX = 2000                                    # entries read to date a stray folder


def root(ws: Workspace) -> Path:
    return ws.top.root / DIR


def stray_path(ws: Workspace, label: str, rel: Path | str) -> Path:
    """Where a stray file of the dispatch `label` goes (rel: its path from the top workspace's root, each folder
    joined by `__`)."""
    return root(ws) / "strays" / slug(label) / str(rel).replace(os.sep, "__")


def module_key(ws: Workspace, *parts: str) -> str:
    """parts joined by `.`, behind the module's name in a repo split in modules (so no module's key is another's)."""
    return ".".join([*([ws.module] if ws.module else []), *parts])


def key(ws: Workspace, phase: str, uid: str) -> str:
    return module_key(ws, phase, slug(uid))


def folder(ws: Workspace, phase: str, uid: str) -> Path:
    return root(ws) / key(ws, phase, uid)


def _rec_path(ws: Workspace, k: str) -> Path:
    return root(ws) / ".units" / f"{k}.json"


def start(ws: Workspace, phase: str, uid: str) -> Path:
    """`tak brief`: the unit's folder, made now, and when this try began (kept while the try goes on: an agent reads
    its brief again; a new try, after the unit passed, begins anew)."""
    d = folder(ws, phase, uid)
    d.mkdir(parents=True, exist_ok=True)
    k = d.name
    rec = read_json(_rec_path(ws, k), default={}) or {}
    if not rec or rec.get("ended"):
        write_json(_rec_path(ws, k), {"phase": phase, "unit": uid, "module": ws.module, "at": time.time()})
    return d


def brief_section(ws: Workspace, phase: str, uid: str) -> str:
    d = folder(ws, phase, uid)
    return (f"\n\n## Scratch folder\n\n"
            f"Put every file you make only to try something (a program that calls the old code to compare, a copy, a "
            f"build, notes, command output) in `{d}`. It is yours while you work; tak deletes it after you return "
            f"with your unit passed. `tak verify` fails while a file you made is at the workspace root, in .tak/ or "
            f"next to the workspace. Start a shell command that writes files with `cd {d} || exit 1` (when a `cd` "
            f"fails, the files land wherever the shell is). The files you own go where the brief says, not here.\n")


def _newest(p: Path) -> float:
    """When the entry last changed: a folder's newest file (at most WALK_MAX entries read)."""
    try:
        t = p.lstat().st_mtime
    except OSError:
        return 0.0
    if p.is_dir() and not p.is_symlink():
        n = 0
        for dp, dns, fns in os.walk(p):
            for x in (*dns, *fns):
                n += 1
                try:
                    t = max(t, os.lstat(os.path.join(dp, x)).st_mtime)
                except OSError:
                    pass
                if n >= WALK_MAX:
                    return t
    return t


def strays(ws: Workspace) -> list[tuple[Path, float]]:
    """Entries at the workspace root, in .tak/ and loose in .scratch/ that tak does not write, with when each last
    changed."""
    top = ws.top
    out = []
    for d, known in ((top.root, ROOT_NAMES), (top.tak, TAK_NAMES)):
        if d.is_dir():
            out += [p for p in d.iterdir() if p.name not in known]
    s = root(ws)
    if s.is_dir():
        units = {p.stem for p in (s / ".units").glob("*.json")}
        out += [p for p in s.iterdir() if p.name not in OWN and p.name not in units]
    return sorted(((p, _newest(p)) for p in out), key=lambda x: str(x[0]))


def _units(ws: Workspace) -> dict[str, dict]:
    return {p.stem: r for p in (root(ws) / ".units").glob("*.json") if (r := read_json(p, default=None))}


def _mine(ws: Workspace, uid: str, phase: str | None = None) -> tuple[str, dict] | None:
    """The try of unit `uid` at work in this workspace: the one of `phase` when it is known and has one (a unit of
    one name may be at work in two phases: the agent that builds the measure, early and late), else the newest."""
    hits = [(k, r) for k, r in _units(ws).items()
            if r.get("unit") == uid and r.get("module") == ws.module and not r.get("ended")]
    hits = [kr for kr in hits if kr[1].get("phase") == phase] or hits
    return max(hits, key=lambda kr: kr[1].get("at", 0)) if hits else None


def pinned(ws: Workspace, k: str, rec: dict) -> list[str]:
    """The strays only this unit can have made: changed after it began, while no other unit was at work."""
    others = [r for kk, r in _units(ws).items() if kk != k]
    out = []
    for p, t in strays(ws):
        if t < rec["at"] - 1:
            continue
        if any(r.get("at", 0) - 1 <= t and (not r.get("ended") or r["ended"] + 1 >= t) for r in others):
            continue
        out.append(str(p.relative_to(ws.top.root)))
    return out


def at_work(ws: Workspace, phase: str, uids: list[str], t: float) -> list[str]:
    """Which of these units of the phase were at work at time `t` (their try's window, as `pinned` reads it)."""
    out = []
    for r in _units(ws).values():
        if r.get("phase") == phase and r.get("unit") in uids and r.get("module") == ws.module \
                and r.get("at", 0) - 1 <= t and (not r.get("ended") or r["ended"] + 1 >= t):
            out.append(r["unit"])
    return sorted(set(out))


def drop_caches(ws: Workspace, phase: str, uid: str) -> int:
    """The build caches of a unit's scratch folder are deleted, its notes and probes stay; how many there were. For an
    agent of a team (tak/driver/team.py): its folder is kept, since its lead may send it on in its session, and with a
    build of its own in each, the folders of one team filled the disk. A cache is a folder that says so itself, by the
    file build tools and backup programs agreed on (CACHE_TAG). Not covered: a tool that marks none."""
    n, top = 0, root(ws) / key(ws, phase, uid)
    for d, ds, fs in os.walk(top):
        if CACHE_TAG in fs and Path(d) != top:
            ds[:] = []
            rmtree(d, ignore_errors=True)
            n += 1
    return n


def _end(ws: Workspace, k: str, rec: dict) -> None:
    rmtree(root(ws) / k, ignore_errors=True)
    write_json(_rec_path(ws, k), {**rec, "ended": time.time()})


def _at_work(ws: Workspace, phase: str, uid: str) -> bool:
    """The unit is in a dispatch still running (here, or on the top workspace of a split repo): its agent may still
    be at work, and its scratch folder still in use."""
    return any(dispatched.is_out(w, phase, uid) for w in ws.both())


def returned(ws: Workspace, phase: str, uid: str) -> None:
    """The end of a dispatch (dispatch.close), for a unit whose agent came back: when it passed, its try is over and
    its scratch folder goes."""
    k = key(ws, phase, uid)
    rec = read_json(_rec_path(ws, k), default={})      # none: its agent read no brief through tak
    if rec and not rec.get("ended") and ws.is_done(phase, uid):
        _end(ws, k, rec)


def after_verify(ws: Workspace, uid: str, r: dict) -> dict:
    """`tak verify` of a unit (any kind): fail it while it left strays (its receipt too); when it passes and no agent
    is at work on it any more (a settle, a check by hand after the dispatch), its scratch folder goes. While the agent
    is at work the folder stays: it goes when the agent is back (`returned`). A unit with no brief read through `tak brief` (a check by hand) is not judged."""
    got = _mine(ws, uid, r.get("phase") if isinstance(r, dict) else None)
    if got is None or not isinstance(r, dict):
        return r
    k, rec = got
    if left := pinned(ws, k, rec):
        msg = (f"files outside your scratch folder ({folder(ws, rec['phase'], uid)}), made while you worked: "
               + ", ".join(left[:10]) + (" ..." if len(left) > 10 else "")
               + ". Move them into the scratch folder or delete them; a file you own goes where the brief says.")
        r = {**r, "ok": False, "errors": [*(r.get("errors") or []), msg]}
        if (rc := ws.receipt(rec["phase"], uid)) and rc.get("ok"):
            ws.fail_receipt(rec["phase"], uid, msg)
        return r
    if r.get("ok") and not _at_work(ws, rec["phase"], uid):
        _end(ws, k, rec)
    return r


def sweep(ws: Workspace, label: str, since: float) -> list[str]:
    """The end of a dispatch: strays that changed since it began go to .scratch/strays/<label>/ (older ones were
    there before: an old run's, or the user's)."""
    moved = []
    for p, t in strays(ws):
        if t < since - 1:
            continue
        rel = p.relative_to(ws.top.root)
        dest = stray_path(ws, label, rel)
        dest.parent.mkdir(parents=True, exist_ok=True)
        try:
            shutil.move(str(p), str(dest))
        except OSError:
            continue
        moved.append(str(rel))
    return moved
