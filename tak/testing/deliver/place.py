"""The delivered repo: the target's files placed in a copy of the source, the files only for the kit's measures left
out, the files on no book, what the deliverer did kept over a fix round."""

from __future__ import annotations

import os
import shutil
from pathlib import Path, PurePosixPath

from tak.core.paths import covers
from tak.core.util import (
    NotJson,
    file_sha,
    read_json,
    rmtree,
    write_json,
)
from tak.run import trust
from tak.run.delivercontract import (
    PHASE,
    UID,
    _deletes,
    _files,
    _kept,
    active,
    contract,
    ddir,
    delivered,
)
from tak.run.ws import Workspace
from tak.testing import mixedbook
from tak.testing.deliver.install import _copy
from tak.testing.target import tfiles
from tak.testing.translated import owntests
from tak.units import plan as uplan


# ---------------------------------------------------------------- the delivered tree
def target_files(ws: Workspace) -> list[str]:
    """The target's files as tak reads them (tak/testing/target/tfiles.py `listed`): no build output, whatever the target's
    .gitignore says, and every file on tak's books, hidden by a line of it or not."""
    return [f for f in tfiles.listed(ws, strict=True) if (ws.target / f).exists()]


def measure_path(ws: Workspace, f: str) -> str | None:
    """A path a measure names, relative to target/: no `./`, a folder ends in `/`; None for one outside it."""
    if not isinstance(f, str) or not f.strip():
        return None
    p = PurePosixPath(f.strip().removeprefix("./"))
    if p.is_absolute() or ".." in p.parts or str(p) in ("", "."):
        return None
    r = str(p)
    return r + "/" if f.strip().endswith("/") or (ws.target / r).is_dir() else r


def owned_under(owner: dict[str, str], r: str) -> list[str]:
    """The plan's files (owner: file -> unit) that the path r is, or holds (a folder: `x/`)."""
    return [o for o in owner if covers(r, o)]


def _spaces(ws: Workspace) -> list[Workspace]:
    return [ws.top, *ws.done_spaces()]


def measure_files(ws: Workspace, spaces: list | None = None) -> dict[str, str]:
    """The target's files that are there only for the kit's measures, path relative to target/
    (a folder ends in `/`) -> what measure: the files a difftest program names (`target_files` in
    .tak/difftest/config.json: its target-side driver), and each acceptance case's snippet (`target_snippet`). They
    stay in target/ (each round runs them) and are left out of the delivery. A path a plan unit owns is the product's
    (a real example a case reuses): it is no measure file. This workspace's and, in a repo split in modules, each
    done module's (`spaces`: these workspaces' instead)."""
    # not at the top: tak.testing.acceptance.base imports tak.testing.diff.difftest, which imports tak.testing.deliver,
    #     and with it this file
    from tak.testing.acceptance import base as acc
    out: dict[str, str] = {}
    owner: dict[str, str] = {}
    for w in spaces if spaces is not None else _spaces(ws):
        owner |= uplan.file_owners(w) or {}
        # read here, not through tak.testing.diff.difftest (it imports this file): each program that reads names its
        # files, also when another entry is of a wrong shape, so no file of a measure is delivered as the product's
        try:
            cfg = read_json(w.tak / "difftest" / "config.json", default={})
        except NotJson:
            cfg = {}
        progs = cfg.get("programs") if isinstance(cfg, dict) else None
        for name, prog in progs.items() if isinstance(progs, dict) else []:
            if isinstance(prog, dict) and isinstance(prog.get("target_files"), list):
                for f in prog["target_files"]:
                    if r := measure_path(ws, f):
                        out.setdefault(r, f"the difftest driver `{name}`")
        for c in acc.load_cases(w):
            if r := measure_path(ws, acc.target_snippet(w, c)):
                out.setdefault(r, f"the snippet of acceptance case `{c['id']}`")
    return {r: why for r, why in out.items() if not owned_under(owner, r)}


def measure_of(rel: str, mf: dict[str, str]) -> str | None:
    """Why the target's file rel is a measure file (it, or a folder above it, is in mf), else None."""
    if rel in mf:
        return mf[rel]
    return next((why for r, why in mf.items() if r.endswith("/") and rel.startswith(r)), None)


def prepared(ws: Workspace) -> bool:
    return bool(ws.state.get("deliver", {}).get("prepared")) and delivered(ws).is_dir()


def _put(src: Path, dst: Path) -> None:
    """src copied to dst (a link as a link), in the place of what is there: a file, a link, or a folder with all it
    holds (copy2 alone would put the copy inside a folder). A caller that must keep what a folder holds looks before
    it calls (_put_overlay)."""
    if dst.is_dir() and not dst.is_symlink():
        rmtree(dst)
    elif dst.exists() or dst.is_symlink():
        dst.unlink()
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst, follow_symlinks=False)


def _keep_inside(rel: str, keep: list[str]) -> bool:
    """A `keep` pattern may name a path under the folder `rel` (a glob may: it is not ruled out)."""
    return any(any(ch in k for ch in "*?[") or k.rstrip("/").startswith(rel + "/") for k in keep)


def _keeps_under(d: Path, folder: Path, c: dict) -> bool:
    """The folder of the tree d holds a file the contract keeps."""
    return any(_kept(c, q.relative_to(d).as_posix()) for q in folder.rglob("*") if q.is_symlink() or not q.is_dir())


def _folder_of(rel: str) -> str:
    """The folder a path of the tree is in (`.`: the tree's root)."""
    return str(PurePosixPath(rel).parent)


def _holds_file(folder: Path) -> bool:
    """The folder holds a file or a link, at any depth (folders alone are none)."""
    return any(q.is_symlink() or not q.is_dir() for q in folder.rglob("*"))


def _prune(d: Path, folders: set[str]) -> None:
    """The folders of the tree d that a delete of tak's took a file or a folder from (paths from d): one that holds
    no file or link any more, at any depth, is removed with the empty folders in it, then the folder above it by the
    same rule, up to d (d itself stays). A folder the contract deletes whole is then gone, as after the deliverer's
    `rm -rf` and as git holds the repo: a check "the folder must not exist" failed in every test round on the empty
    folders tak's own copy kept. A folder no delete touched stays, empty or not: the source has it so, and so has
    the delivered repo. Only folders are removed (rmdir): no file can go here."""
    for rel in sorted(folders, key=lambda r: -len(PurePosixPath(r).parts)):
        p = d / rel
        while d in p.parents and p.is_dir() and not p.is_symlink() and not _holds_file(p):
            for q in sorted(p.rglob("*"), key=lambda x: -len(x.parts)):
                q.rmdir()
            p.rmdir()
            p = p.parent


def _assemble(ws: Workspace, c: dict, dest: Path, start: Path, delete: bool = False) -> dict:
    """`start` copied to dest, then the target's files at `place` (a `keep` file is never replaced, nor a folder
    that holds one; any other file the target also has is, and listed, and so is a file of the repo that stands
    where the target has a folder), then what the deliverer did before the fix loop ran again (overlay). `delete`
    (a test round's tree, tak's own copy): the files the contract deletes are left out too, as the deliverer would
    delete them; the delivered repo itself keeps them for the deliverer. A folder that a delete made here leaves
    with no file goes too (_prune): the contract's, the deliverer's done again, a measure file's. Returns
    placed.json's record."""
    lost: set[str] = set()      # the folders a delete took a file or a folder from (_prune)

    def gone(r: str) -> bool:
        if delete and _deletes(c, r) is not None and not _keep_inside(r, c["keep"]):
            lost.add(_folder_of(r))
            return True
        return False
    d = _copy(ws, start, dest, c["ignore"], gone)
    placed_, replaced, skipped, measure = {}, [], [], {}
    mf = measure_files(ws)
    files = target_files(ws)
    nobodys = set(tfiles.unheld(ws, files))
    for f in files:
        rel = str(PurePosixPath(c["place"]) / f)
        if why := measure_of(f, mf):            # only for the kit's measures: not the product
            measure[rel] = why
            q = d / rel                         # a split repo's mixed tree may hold it; the source's own file stays
            if (q.is_file() or q.is_symlink()) and not (ws.source / rel).exists():
                q.unlink()
                lost.add(_folder_of(rel))
            continue
        if _kept(c, rel):
            skipped.append(rel)
            continue
        dst = d / rel
        if dst.is_dir() and not dst.is_symlink() and _keeps_under(d, dst, c):
            skipped.append(rel)             # a folder of the repo with a kept file in it: keep wins, the folder stays
            continue
        for up in reversed(dst.parents):    # a file of the repo where the target has a folder gives way: no `keep`
            if d in up.parents and (up.is_symlink() or up.exists()) and not up.is_dir():    # names it (one that did
                up.unlink()                                                                 # matched rel above)
                replaced.append(up.relative_to(d).as_posix())
        if dst.exists() or dst.is_symlink():
            replaced.append(rel)
        _put(ws.target / f, dst)
        placed_[rel] = f
    if delete and c["delete"]:       # a file under a kept folder, or one the target brings that the contract deletes
        for f in _files(d, c["ignore"]):
            q = d / f
            if _deletes(c, f) and (q.is_symlink() or q.exists()):   # a link to a file deleted just before, too
                q.unlink()
                lost.add(_folder_of(f))
    lost |= _put_overlay(ws, d, c["ignore"])
    _prune(d, lost)
    # the files of tests units wrote for their own code (owntests; where the profile says where tests live, the
    # files there): placed as every file is (one may hold code of the product too, and the build must not break
    # here), named for the deliverer, who deletes the ones that hold nothing else. They are on a book of their own,
    # so they are not said twice as files on no book.
    ot = owntests.test_files(ws)
    own = {rel: ot[f] for rel, f in placed_.items() if f in ot}
    return {"start": "", "place": c["place"], "files": placed_, "replaced": replaced, "skipped": skipped,
            "measure": measure, "unheld": sorted(rel for rel, f in placed_.items() if f in nobodys and f not in ot),
            **({"own_tests": dict(sorted(own.items()))} if own else {})}


def prepare(ws: Workspace) -> dict:
    """The delivered repo to start from: a split repo's mixed tree with every module wired in (the old build already
    links the new code), else a copy of the source; then the target's files at `place`. A `keep` file is never
    replaced; any other file the target also has is (listed, so the agent can merge them). After the fix loop ran
    again (reopen), what the deliverer had done besides the code is put back too (overlay)."""
    c = contract(ws)
    split = bool(ws.state.get("modules_done"))
    if split:
        start = mixedbook.final_tree(ws)
    else:
        start = ws.source
    rec = _assemble(ws, c, delivered(ws), start)
    rec["start"] = "the mixed tree of every module" if split else "a copy of the source"
    write_json(ddir(ws) / "placed.json", rec)
    d = delivered(ws)
    mixedbook.git_in(d, "init", "-q")
    (d / ".git" / "info").mkdir(parents=True, exist_ok=True)
    (d / ".git" / "info" / "exclude").write_text("".join(f"{p}\n" for p in c["ignore"]))
    _commit(d, "tak: start of the delivery")
    ws.state.setdefault("deliver", {})["prepared"] = True
    ws.save()
    return rec


def placed(ws: Workspace) -> dict:
    return read_json(ddir(ws) / "placed.json", default={})


def unheld(ws: Workspace) -> dict:
    """The files on no book of tak's in what the run hands over (tak/testing/target/tfiles.py `unheld`): {where, files,
    deleted}. With a delivered repo (`where` "delivered"): the ones tak placed there that are still there, and the
    ones the deliverer deleted, as paths of the delivered repo (a placed.json of an older kit names none). Else
    (`where` "target": no contract, or no delivered repo was made) the target's own, and nobody deletes any."""
    if active(ws) and prepared(ws):
        d, un = delivered(ws), placed(ws).get("unheld") or []
        here = [r for r in un if (d / r).exists() or (d / r).is_symlink()]
        return {"where": "delivered", "files": here, "deleted": [r for r in un if r not in here]}
    ot = owntests.test_files(ws)      # on a book of their own (own_tests): not said twice
    return {"where": "target", "files": [f for f in tfiles.unheld(ws) if f not in ot] if ws.target.is_dir() else [],
            "deleted": []}


def own_tests(ws: Workspace) -> dict:
    """The files of tests units wrote for their own code in what the run hands over (owntests): {where, files,
    deleted}, as `unheld` gives the files on no book. With a delivered repo: the ones tak placed there that are still
    there, and the ones the deliverer deleted, as paths of the delivered repo. Else the target's own, and nobody
    deletes any."""
    if active(ws) and prepared(ws):
        d, own = delivered(ws), sorted(placed(ws).get("own_tests") or {})
        here = [r for r in own if (d / r).exists() or (d / r).is_symlink()]
        return {"where": "delivered", "files": here, "deleted": [r for r in own if r not in here]}
    return {"where": "target", "files": sorted(owntests.test_files(ws)) if ws.target.is_dir() else [], "deleted": []}


def say_own_tests(ws: Workspace) -> None:
    """One line of the run's warnings, at the report: the files of units' own tests that are handed over (the
    deliverer left them in: they hold code too, or it did not act; or the run has no delivered repo). Nothing is
    stopped: whether such a file is only tests is read in the file, by an agent or by the user."""
    u = own_tests(ws)
    fs = u["files"]
    if not fs:
        return
    what, where = (("the delivered repo", "Delivery") if u["where"] == "delivered"
                   else ("the target", "Tests the units wrote"))
    trust.record(ws.top, "report", "target:own_tests",
                 f"{len(fs)} file(s) of {what} hold tests that units of the migration wrote to check their own code "
                 f"(the source has no such tests): {', '.join(f'`{f}`' for f in fs[:5])}{' ...' if len(fs) > 5 else ''}",
                 next=f"they ship as they are; REPORT.md ({where}) lists them", kind="target.own_tests")


def say_unheld(ws: Workspace) -> None:
    """One line of the run's warnings, at the report: the files on no book that are handed over. Nothing is stopped
    and nothing is sent back: no rule tells a real file nobody listed from what a tried command left behind, and no
    unit can be named for one (tak/testing/target/tfiles.py). Said once here, not at each commit of the target: a line per
    phase would say the same files again."""
    u = unheld(ws)
    fs = u["files"]
    if not fs:
        return
    what, where = ("the delivered repo", "Delivery") if u["where"] == "delivered" else ("the target", "Files on no book")
    trust.record(ws.top, "report", "target:unheld",
                 f"{len(fs)} file(s) of {what} are on no book of tak's (no unit owns them; no measure, test or docs "
                 f"step lists them): {', '.join(f'`{f}`' for f in fs[:5])}{' ...' if len(fs) > 5 else ''}",
                 next=f"they ship as they are; REPORT.md ({where}) lists them", kind="target.unheld_files")


def _commit(d: Path, msg: str) -> None:
    """Everything in the repo d committed, as it is (an empty commit when nothing changed)."""
    mixedbook.git_in(d, "add", "-A")
    mixedbook.git_in(d, "commit", "-qm", msg, "--allow-empty")


def commit(ws: Workspace) -> None:
    _commit(delivered(ws), "tak: delivered")


def commit_failed(ws: Workspace) -> None:
    """The delivery did not pass its check and has no tries left: what the deliverer left is committed with a message
    that says so, never left as uncommitted changes on top of the start (a grader, or a person, would take it for a
    delivery)."""
    d = delivered(ws)
    if not (d / ".git").is_dir():
        return
    _commit(d, "tak: delivery failed its check (REPORT.md, Delivery)")


# ---------------------------------------------------------------- what the deliverer did, kept over a fix round
def overlay_dir(ws: Workspace) -> Path:
    return ddir(ws) / "overlay"


def overlay_files(ws: Workspace, ignore: list[str]) -> dict[str, str]:
    """The files the overlay holds now (overlay/files/, but what the contract's `ignore` drops: build output), as
    paths of the delivered repo -> what tells a change of one: the hash of its content, `link:<target>` for a
    link."""
    top = overlay_dir(ws) / "files"
    if not top.is_dir():
        return {}
    return {f: f"link:{os.readlink(top / f)}" if (top / f).is_symlink() else file_sha(top / f)
            for f in _files(top, ignore)}


def save_overlay(ws: Workspace) -> dict:
    """Before the delivered repo is made again (the fix loop runs again: reopen), what the deliverer changed there
    that is not the target's code: its build glue and manifests (files), and what it deleted. A test round's tree
    and the next delivered repo put it back (_put_overlay), so the contract is checked on the tree the delivery will
    be, and the deliverer does not do its work twice. `sha`: each kept file as the deliverer left it
    (overlay_files), so the report can say which ones the loop's agent then changed (overlay_changed)."""
    d = delivered(ws)
    od = overlay_dir(ws)
    if od.exists():
        rmtree(od)
    if not (d / ".git").is_dir():
        return {"files": [], "deleted": []}
    root = mixedbook.git_in(d, "rev-list", "--max-parents=0", "HEAD").split()[0]
    mixedbook.git_in(d, "add", "-A")
    code = set(ws.profile.target.exts)
    placed_ = placed(ws).get("files", {})
    files, gone = [], []
    for line in mixedbook.git_in(d, "diff", "--cached", "--name-status", "--no-renames", root).splitlines():
        st, _, rel = line.partition("\t")
        if not rel:
            continue
        if st.startswith("D"):
            gone.append(rel)
        elif not (rel in placed_ and rel.endswith(tuple(code))):     # the target's code is the fixers' now
            _put(d / rel, od / "files" / rel)
            files.append(rel)
    rec = {"files": sorted(files), "deleted": sorted(gone), "sha": overlay_files(ws, contract(ws)["ignore"])}
    write_json(od / "overlay.json", rec)
    return rec


def overlay_changed(ws: Workspace, ignore: list[str]) -> list[str]:
    """The kept files of the deliverer that are not as it left them: changed, `<path> (new)`, `<path> (gone)`.
    The agent of the fix loop that ran again may change them (tak/core/owned.py); no rule judges what it did, so
    the report names them. [] with no overlay, or one a kit saved that kept no hashes."""
    od = overlay_dir(ws)
    rec = read_json(od / "overlay.json", default={}) if (od / "overlay.json").is_file() else {}
    old = rec.get("sha") if isinstance(rec, dict) else None
    if not isinstance(old, dict):
        return []
    new = overlay_files(ws, ignore)
    return sorted([f for f in new if f in old and new[f] != old[f]] + [f"{f} (new)" for f in new if f not in old]
                  + [f"{f} (gone)" for f in old if f not in new])


def _taken(d: Path, rel: str) -> bool:
    """The tree d has files where the file rel would go: rel is a folder there that holds a file, or a folder rel
    lies under is a file there."""
    q = d / rel
    if q.is_dir() and not q.is_symlink():
        return _holds_file(q)
    return any((up.is_symlink() or up.exists()) and not up.is_dir() for up in q.parents if d in up.parents)


def _put_overlay(ws: Workspace, d: Path, ignore: list[str]) -> set[str]:
    """What the deliverer did (save_overlay) done again in the tree d: its deleted files deleted, its files put
    back. The files are the ones overlay/files/ holds now (overlay_files), not the list written when they were
    saved: the agent of the fix loop that runs again may change one, add one or take one away with its change of
    the code (a build file that lists a file it moved), and a round then builds what it wrote. A file of the
    deliverer's goes in the place of a folder its own deletes emptied (it had written a file where the repo
    had a folder). Where the tree has files of its own in the way (a folder that still holds one, or a file where
    the folder of the deliverer's file would be), they are not the deliverer's to replace: they came after its work,
    with the target's code, which is the fixers' (a code file deleted here would be read as the deliverer's fault).
    Such a file of the deliverer's is left out, and one line of the warnings names them. Returns the folders its
    deletes took a file from: `_assemble` removes the ones left with no file, as the deliverer's `rm -rf` did."""
    od = overlay_dir(ws)
    rec = read_json(od / "overlay.json") if (od / "overlay.json").is_file() else None
    lost: set[str] = set()
    if not rec:
        return lost
    for rel in rec.get("deleted") or []:
        q = d / rel
        if q.is_symlink() or q.is_file():
            q.unlink()
            lost.add(_folder_of(rel))
    left = []
    for rel in sorted(overlay_files(ws, ignore)):
        src, q = od / "files" / rel, d / rel
        if _taken(d, rel):
            left.append(rel)
        else:
            _put(src, q)
    if left:
        trust.record(ws, PHASE, f"{UID}:overlay",
                     f"{len(left)} file(s) the deliverer wrote before the fix loop ran again are not put back: the "
                     f"tree now has other files where each would go: {', '.join(f'`{f}`' for f in left[:5])}"
                     f"{' ...' if len(left) > 5 else ''}",
                     next="the files that are there stay; the deliverer works on the repo without its own",
                     kind="deliver.overlay_skipped")
    return lost
