"""Mechanical receipts. A unit is done only when `tak verify` says so."""

from __future__ import annotations

import os
import re
from fnmatch import fnmatch
from pathlib import PurePosixPath

from tak.boundary import design, native
from tak.core import checks, lexical
from tak.core.util import TakError
from tak.phases.build.plancheck import (
    validate_node_plan,
)
from tak.profiles import cards
from tak.run import targetpkgs
from tak.run.codefiles import tagged_stubs
from tak.run.ws import Workspace
from tak.source import deps, moduletree
from tak.source.tree import ROOT, ModuleTree
from tak.units import gen
from tak.units import plan as uplan
from tak.units.plan import Unit, build_units, find_unit
from tak.units.plannames import int_id


def _unit(ws: Workspace, tree: ModuleTree, uid: str) -> Unit:
    if (u := find_unit(ws, tree, uid)) is None:
        raise TakError(f"unknown unit '{uid}'")
    return u


def file_problems(ws: Workspace, files: list[str], allow_stubs: bool) -> list[str]:
    prof = ws.profile.target
    probs = []
    left: dict[str, int] = {}
    for f in files:
        p = ws.target / f
        if not p.exists():
            probs.append(checks.fail(ws, "files", f, f"missing file {f}"))
            continue
        if p.is_dir():                  # an owned data folder (e.g. fuzz seeds): it must hold something
            if not any(x.is_file() for x in p.rglob("*")):
                probs.append(checks.fail(ws, "files", f, f"empty directory {f}"))
            continue
        text = p.read_text(errors="replace")
        if not text.strip():
            probs.append(checks.fail(ws, "files", f, f"empty file {f}"))
            continue
        if not any(f.endswith(e) for e in prof.exts):
            continue
        code = lexical.strip(text, prof)
        if not allow_stubs:
            for m in prof.stub_markers:
                if m in code:
                    checks.fail(ws, "stub", f, f"{f} still contains stub marker '{m}' ({code.count(m)}x)")
            if n := tagged_stubs(text, prof.stub_markers):
                left[f] = n
        for rx in [] if design.forbidden_ok(ws, f) else prof.forbidden:
            n = len(re.findall(rx, code))
            if n:
                checks.fail(ws, "forbidden", f, f"{f} contains forbidden pattern {rx!r} ({n}x)")
        for rx in [] if design.forbidden_ok(ws, f) else prof.forbidden_raw:
            n = len(re.findall(rx, text))
            if n:
                checks.fail(ws, "forbidden", f, f"{f} contains forbidden pattern {rx!r} ({n}x, comments included)")
    if left:
        probs.append(stubs_problem(ws, left))
    return probs


STUB_FILES = 8          # files named in the words of the check `stub.left`


def stubs_left(ws: Workspace, files: list[str]) -> dict[str, int]:
    """The stub bodies the scaffold wrote that are still in these files (tak/run/codefiles.py tagged_stubs):
    file -> how many. Files that are not code of the target, or not there, hold none."""
    prof = ws.profile.target
    out = {}
    for f in files:
        p = ws.target / f
        if p.is_file() and any(f.endswith(e) for e in prof.exts) \
                and (n := tagged_stubs(p.read_text(errors="replace"), prof.stub_markers)):
            out[f] = n
    return out


def stub_numbers(ws: Workspace) -> dict:
    """The scaffold's stub bodies in the target now, for the report (a fresh scan of every unit's files):
    {"left": how many are still there, "units": {unit: how many, the ones with some}, "wrote": how many the
    scaffold's checks counted (None when no scaffold receipt says)}."""
    units, wrote = {}, None
    for u in build_units(ws, moduletree.tree(ws)):
        if n := sum(stubs_left(ws, u.owned_files).values()):
            units[u.id] = n
        if (w := (ws.receipt("scaffold", u.id) or {}).get("stubs")) is not None:
            wrote = (wrote or 0) + w
    return {"left": sum(units.values()), "units": units, "wrote": wrote}


def stubs_problem(ws: Workspace, left: dict[str, int]):
    # The words an agent reads when it hands in files that still hold the scaffold's stub bodies. Agents
    # handed in a part of a unit and said so in their result; the check passed (a stub marker was advice, and the
    # unit declared no test that reached the stubs), and the code was delivered with bodies that only raise.
    top = sorted(left.items(), key=lambda kv: (-kv[1], kv[0]))
    more = f", and {len(top) - STUB_FILES} more files" if len(top) > STUB_FILES else ""
    return checks.fail(ws, "stub.left", "stubs",
                       f"{sum(left.values())} stub bodies the scaffold wrote are still in the unit's files "
                       f"({', '.join(f'{f} {n}' for f, n in top[:STUB_FILES])}{more}): each line that ends with "
                       "the scaffold's tag is a body nobody wrote. Write each one as the source does it. Where the "
                       "source's own function only raises or is abstract, write that the target's way, without "
                       "the tag")


def with_advice(find, *args, **kw) -> list:
    """What a check function finds, its lint advice too (as named errors): for a reader of what is left to do
    (`unfinished`, the kit's check of a target profile), never for a receipt's errors."""
    with checks.capture() as got:
        probs = find(*args, **kw)
    return [*probs, *(checks.advice(x["check"], x["case"], x["text"].split("] ", 1)[-1]) for x in got)]


def code_advice(ws: Workspace) -> dict[str, list[str]]:
    """What tak's rules see in each unit's code right now (a fresh scan, no build: receipts can be stale): stub
    markers, forbidden patterns, a broken std_only, and the protocol problems of its files. Advice for REPORT.md; it decides
    nothing."""
    out = {}
    for u in build_units(ws, moduletree.tree(ws)):
        probs = with_advice(lambda u=u: file_problems(ws, u.owned_files, allow_stubs=False) + dep_problems(ws, u))
        if probs:
            out[u.id] = probs
    return out


def dep_problems(ws: Workspace, u: Unit) -> list[str]:
    """Dependency rules from the frozen lock (off when there is no lock and the run is not std_only): the packages the
    recipe's `packages` command lists (tak/run/targetpkgs.py list_packages) are allowed ones; facade-only packages are
    used only inside their facade. A unit is checked when it owns a file that names packages (`packages.files`):
    the packages named in its files. ROOT's integration unit also has the ones listed with no file, and, in a std_only
    run (no package from outside the workspace at all), the ones in a file no unit holds; a generator's or native
    group's crate is its own unit's (tak/units/gen.py, tak/boundary/native.py). Each unit answers only for what it can
    change, so a breach fails one unit, not every unit after it. std_only is the user's word: it fails the unit like
    deps.lock does in a run that allows packages. No `packages` command: these are not measured (a `not_measured`
    line, tak/testing/unmeasured.py)."""

    lock = deps.load_lock(ws)
    std_only = deps.std_only(ws)
    if not lock and not std_only:
        return []
    prof = ws.profile.target
    if std_only:
        allowed: set[str] = set()
        banned = sorted({c for k in cards.boundary_kinds() for c in cards.load_boundary(k, ws.langs[1]).crates})   # libc: core::ffi does it
    else:
        # the packages the layer needs: the boundary-designer's, and the packages of the way's card (cxx)
        layer = [*design.needs(ws), *(c for b in design.cards(ws) for c in b.crates)]
        allowed = {targetpkgs.norm_name(c) for c in [*lock["target_packages"], *uplan.extra_packages(ws), *layer]}
        banned = []
    is_root = u.id == int_id(ROOT)
    cmd = targetpkgs.package_cmd(ws)
    globs = [g for g in cmd.get("files") or [] if isinstance(g, str) and g]
    mine = {f for f in u.owned_files if (ws.target / f).is_file()
            and any(fnmatch(PurePosixPath(f).name, g) or fnmatch(f, g) for g in globs)}
    probs = []
    if cmd and (mine or is_root):
        listed, _ = targetpkgs.list_packages(ws, ws.target, cmd)
        nobody = _held_by_nobody(ws, [e.get("file") or "" for e in listed or []]) if std_only and is_root else set()
        for e in listed or []:
            f = e.get("file") or ""
            if not e.get("direct", True) or not (f in mine or (is_root and (not f or f in nobody))):
                continue
            if targetpkgs.norm_name(e["name"]) in allowed:
                continue
            where = f or "the target"
            if std_only:            # the user's word (tak init --set std_only=true)
                probs.append(checks.fail(ws, "std_only", where,
                                         f"{where} depends on `{e['name']}`, a package from outside the workspace; "
                                         "this run allows none (std_only): use the standard library, or write the "
                                         "code in the workspace"))
            else:
                probs.append(checks.fail(ws, "deps.lock", where,
                                         f"{where} depends on `{e['name']}`, a package outside deps.lock.json / ROOT "
                                         "extra_packages / the export layer's kind (see .tak/deps/DEPS.md; add "
                                         "helpers to ROOT extra_packages)"))
    if prof.crate_use_regex:
        for f in u.owned_files:
            p = ws.target / f
            if f in mine or not p.is_file() or not any(f.endswith(e) for e in prof.exts):
                continue
            code = lexical.strip(p.read_text(errors="replace"), prof)
            for crate in banned:
                if re.search(prof.crate_use_regex.format(crate=re.escape(prof.fold(crate))), code):
                    probs.append(checks.fail(ws, "std_only", f,
                                             f"{f} uses {prof.pkg_word} '{crate}'; this run allows none (std_only): "
                                             "see the brief for what the export layer uses instead"))
            for crate, nodes in (lock or {}).get("facade_packages", {}).items():
                if u.node in nodes:
                    continue
                lib = lock["target_packages"][crate].get("lib") or prof.fold(crate)
                if re.search(prof.crate_use_regex.format(crate=re.escape(lib)), code):
                    probs.append(checks.fail(ws, "deps.lock", f, f"{f} uses {prof.pkg_word} '{crate}' directly; it "
                                             f"is facade-only: call {', '.join(nodes)} instead"))
    return probs


def _held_by_nobody(ws: Workspace, files: list[str]) -> set[str]:
    """The files of `files` no unit owns and no generator's or native group's crate holds: ROOT answers for them."""
    held = {f for u in build_units(ws, moduletree.tree(ws)) for f in u.owned_files}
    crates = [os.path.relpath(m.crate_dir(ws, uid), ws.target) + "/" for m in (gen, native) for uid in m.units(ws)]
    return {f for f in files if f and f not in held and not any(f.startswith(c) for c in crates)}


def verify_plan(ws: Workspace, node: str) -> dict:
    tree = moduletree.tree(ws)
    tree.get(node)
    errs = validate_node_plan(ws, tree, node)
    return ws.write_receipt("plan", node, not errs, {"errors": errs})

def verify_scaffold(ws: Workspace, uid: str) -> dict:
    tree = moduletree.tree(ws)
    u = _unit(ws, tree, uid)
    probs = file_problems(ws, u.owned_files, allow_stubs=True)
    return ws.write_receipt("scaffold", uid, not probs, {"errors": probs,
                                                         "stubs": sum(stubs_left(ws, u.owned_files).values())})
