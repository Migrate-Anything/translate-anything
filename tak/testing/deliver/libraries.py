"""The shared libraries a build installs: the names they export and take, the libraries they need, whether they load;
the delivered ones against the source's."""

from __future__ import annotations

import shlex
from fnmatch import fnmatch, fnmatchcase
from pathlib import Path, PurePosixPath

from tak.boundary import objsyms, probe
from tak.boundary.linkage import _rules
from tak.core import checks
from tak.core.util import (
    one_line,
    run_proc,
)
from tak.profiles import cards
from tak.run.delivercontract import TREE_SHOWN, UID, contract, ddir
from tak.run.ws import Workspace
from tak.testing.deliver.commands import notes_path, reasons

BASE = "the system library"     # what a card that names no base_library has every program link


def base_library(ws: Workspace) -> str:
    """What the boundary card calls the library every program links (c-abi: the C library)."""
    return next((b.base_library for b in _library_boundaries(ws, "base_library")), BASE)


def _library_boundaries(ws: Workspace, key: str = "library_exports") -> list:
    """The boundary kinds code in the source language calls through that can read `key` of a shared library."""
    lang = _rules(ws)["lang"]
    return [b for b in (cards.load_boundary(k, ws.langs[1]) for k in cards.boundary_kinds())
            if lang in b.caller_langs and b.library_globs and getattr(b, key)]


def _libraries(ws: Workspace, tree: dict[str, str], key: str):
    """(boundary, install path) of each shared library an install made (the boundary's library_globs, symlinks left
    out), for the boundaries that set `key`."""
    for b in _library_boundaries(ws, key):
        for f, kind in sorted(tree.items()):
            if not kind.startswith("link:") and any(PurePosixPath(f).match(g) for g in b.library_globs):
                yield b, f


def library_exports(ws: Workspace, prefix: Path, tree: dict[str, str]) -> dict[str, list[str]]:
    """Each shared library an install made -> the names it exports (library_exports, nm -P's lines read by
    tak/boundary/objsyms.py, a symbol version after `@` left out): the old library's public API, which the delivered
    one keeps exactly (tak/boundary/publicapi.py)."""
    return _library_names(ws, prefix, tree, "library_exports")


def _library_names(ws: Workspace, prefix: Path, tree: dict[str, str], key: str) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    pre = probe.prefix(ws)
    for b, f in _libraries(ws, tree, key):
        r = objsyms.read(getattr(b, key).format(artifact=shlex.quote(str(prefix / f))), pre)
        if r["ok"]:
            out[f] = sorted(set(out.get(f, [])) | r["names"])
    return out


def library_needs(ws: Workspace, prefix: Path, tree: dict[str, str]) -> dict[str, list[str]]:
    """Each shared library an install made -> the libraries it needs at run time (library_needs): a program that
    loads the delivered one must find no library the old one did not need."""
    out: dict[str, list[str]] = {}
    for b, f in _libraries(ws, tree, "library_needs"):
        r = run_proc(b.library_needs.format(artifact=shlex.quote(str(prefix / f))), shell=True)
        if r.returncode == 0:
            out[f] = sorted(set(out.get(f, [])) | {x.strip() for x in r.stdout.splitlines() if x.strip()})
    return out


def library_imports(ws: Workspace, prefix: Path, tree: dict[str, str]) -> dict[str, list[str]]:
    """Each shared library an install made -> the names it takes from other libraries (library_imports, read as
    library_exports): the delivered one takes no more than the old one, the target's runtime aside."""
    return _library_names(ws, prefix, tree, "library_imports")


def library_loads(ws: Workspace, prefix: Path, tree: dict[str, str]) -> dict[str, str]:
    """Each shared library an install made -> "" when a program that links only the C library loads it with every
    name resolved (library_load), else the loader's error. A C program linked to it at build time may still run
    while this fails (its compiler added what the library forgot), but every program that loads it later (a
    language's FFI, a plugin host) stops."""
    out: dict[str, str] = {}
    tmp = ddir(ws) / "probe"
    tmp.mkdir(parents=True, exist_ok=True)
    for b, f in _libraries(ws, tree, "library_load"):
        r = run_proc(b.library_load.format(artifact=shlex.quote(str(prefix / f)), tmp=shlex.quote(str(tmp)),
                                           dir=shlex.quote(str(b.dir))), shell=True)
        out[f] = "" if r.returncode == 0 else \
            (one_line(r.stdout + r.stderr)[-1000:] or f"exit {r.returncode}")
    return out


def export_problems(want: dict[str, list[str]], have: dict[str, list[str]], hide: str = "") -> list[str]:
    """A library the source's build installs exports the same names once delivered: none missing (users link them),
    none more (they could clash with the names of the programs that link it)."""
    probs = []
    for f, names in sorted(want.items()):
        if f not in have:
            continue                       # not installed, or not a library any more: tree_problems says so
        if miss := sorted(set(names) - set(have[f])):
            probs.append(f"{f} does not export {len(miss)} names the source's library exports (its public API, "
                         f"which users link): {miss[:TREE_SHOWN]}")
        if more := sorted(set(have[f]) - set(names)):
            probs.append(f"{f} exports {len(more)} names the source's library does not: {more[:TREE_SHOWN]}; a "
                         "library that replaces the old one exports exactly its names"
                         + (f" (hide the others: {hide})" if hide else ""))
    return probs


def needs_problems(want: dict[str, list[str]], have: dict[str, list[str]], always: list[str],
                   fix: str = "") -> list[str]:
    """A library the source's build installs needs no more libraries at run time once delivered: a machine that ran
    programs with the old one may not have the others. The loader (`always`) is in every process."""
    probs = []
    for f, libs in sorted(want.items()):
        if f not in have:
            continue                       # not installed, or not a library any more: tree_problems says so
        if more := sorted(x for x in set(have[f]) - set(libs) if not any(fnmatch(x, p) for p in always)):
            probs.append(f"{f} needs {more} at run time, which the source's library does not (it needs only "
                         f"{libs or 'nothing'}): a program that ran with the old library may not find them"
                         + (f"; {fix}" if fix else ""))
    return probs


def _hit(name: str, globs) -> bool:
    return any(fnmatchcase(name, g) for g in globs)


def new_imports(want: list[str], have: list[str], runtime: list[str]) -> list[str]:
    """The names a delivered library takes that the old one does not, nor the target's runtime."""
    return sorted(x for x in set(have) - set(want) if not _hit(x, runtime))


def imports_problems(want: dict[str, list[str]], have: dict[str, list[str]], runtime: list[str],
                     groups: dict[str, list[str]], why: dict[str, str], fix: str = "", where: str = "",
                     advice: list[str] | None = None, base: str = BASE) -> list[str]:
    """A library the source's build installs takes no more names from other libraries once delivered: each one more
    is something the old library did not do, and a machine with an older C library may lack it. The target's
    runtime needs some (`runtime`); a name the translated code needs passes with a reason (`why`). A name of a group
    (`groups`: running other programs, looking up functions at run time) the old library takes no name of passes
    with a reason too, but goes to `advice` with it (deliver.imports_group: the boundary card's groups are a rule
    of the kit, and such a library may be doing its work somewhere else: REPORT.md shows it)."""
    probs = []
    for f, old in sorted(want.items()):
        if f not in have:
            continue                       # not installed, or not a library any more: tree_problems says so
        new = new_imports(old, have[f], runtime)
        shut = {g: xs for g, pats in sorted(groups.items()) if not any(_hit(y, pats) for y in old)
                and (xs := [x for x in new if _hit(x, pats)])}
        for g, xs in shut.items():
            if given := [x for x in xs if x in why]:
                (advice if advice is not None else []).append(
                    f"{f} {g}: it takes {given[:TREE_SHOWN]} from {base}, which the source's library does not "
                    "(such a library could be doing its work somewhere else); the deliverer's reason: "
                    + "; ".join(f"{x}: {why[x]}" for x in given[:5]) + (f"; {fix}" if fix else ""))
        if left := [x for x in new if x not in why]:
            grouped = "".join(f"; of these, {[x for x in xs if x in left]} {g}, which the source's library never does "
                              "(such a library could be doing its work somewhere else)"
                              for g, xs in shut.items() if any(x in left for x in xs))
            probs.append(f"{f} takes {len(left)} names from other libraries that neither the source's library nor "
                         f"the target's runtime takes: {left[:TREE_SHOWN]}{grouped}. Each is something the old "
                         f"library did not do, and a machine with an older {base.removeprefix('the ')} may lack "
                         "it. Drop them"
                         + (f" ({fix})" if fix else "")
                         + (f", or, for a name the translated code really needs, give the reason in {where} as "
                            '{"<name>": "<why>"}' if where else ""))
    return probs


def load_problems(want: dict[str, str], have: dict[str, str], fix: str = "", base: str = BASE) -> list[str]:
    """A library the source's build installs, which a program loads on this machine, loads once delivered too.
    One the old library does not load either is not judged."""
    return [f"{f} does not load in a program that links only {base} (the source's library does): "
            f"{have[f]}" + (f"; {fix}" if fix else "")
            for f, err in sorted(want.items()) if not err and have.get(f)]


def library_problems(ws: Workspace, base: dict, r: dict, name: str = "") -> list[str]:
    """The delivered build's shared libraries against the source's: the names they export, the libraries they need,
    the names they take from them, whether they load."""
    bs = (_library_boundaries(ws, "library_needs") + _library_boundaries(ws, "library_load")
          + _library_boundaries(ws, "library_imports"))
    always = sorted({p for b in bs for p in b.library_always})
    fix = "; ".join(dict.fromkeys(b.library_fix for b in bs if b.library_fix))
    hide = "; ".join(dict.fromkeys(b.library_hide for b in _library_boundaries(ws, "library_hide")))
    base_lib = base_library(ws)
    runtime, groups = imports_rules(ws)
    advice: list[str] = []
    out = [checks.fail(ws, "deliver.exports", f"{name}:exports", x)
           for x in (export_problems(base.get("exports") or {}, r["exports"], hide) if contract(ws).get("abi", True) else [])]
    out += [checks.fail(ws, "deliver.needs", f"{name}:needs", x)
            for x in needs_problems(base.get("needs") or {}, r["needs"], always, fix)]
    out += [checks.fail(ws, "deliver.imports", f"{name}:imports", x)
            for x in imports_problems(base.get("imports") or {}, r.get("imports") or {}, runtime, groups, reasons(ws),
                                      fix, str(notes_path(ws)), advice, base_lib)]
    for x in advice:
        checks.fail(ws, "deliver.imports_group", f"{name}:imports", x, unit=UID)
    out += [checks.fail(ws, "deliver.load", f"{name}:load", x)
            for x in load_problems(base.get("loads") or {}, r["loads"], fix, base_lib)]
    return out


def imports_rules(ws: Workspace) -> tuple[list[str], dict[str, list[str]]]:
    """The target runtime's names and the groups no reason lets in, of the boundaries that read imports."""
    bs = _library_boundaries(ws, "library_imports")
    groups: dict[str, list[str]] = {}
    for b in bs:
        for g, pats in b.library_imports_groups.items():
            groups[g] = sorted(set(groups.get(g, [])) | set(pats))
    return sorted({p for b in bs for p in b.library_imports_runtime}), groups
