"""Native groups: code that stays in its language for good and runs next to the
target code (role `boundary`: php-src's fiber context switch in Zend/asm/*.S, copied from boost.context). The
analysis groups it (modules.json "native": one group per folder, or by the entries' "group"); a group is no module:
it has no turn in the order and is always there. The mixed builds keep compiling it as before; the target builds it
as it is, in a crate of its own.

The edges come from the old build's object files (.tak/link/native.json, tak/boundary/linksurface.py):
  a group needs names a module defines (C or asm calls into the module): the module keeps its export layer for it,
    like for a module still in the old language, and the final wire never drops that layer;
  a module needs names a group defines (the module calls the native code): its crate declares them `extern "C"` in
    src/ffi/ and depends on the group's crate.
A group's code files the old build did not compile here (another CPU's or OS's asm: .tak/link/built.json) are not
built (the crate may still copy one its build runs, like a generator's source).

A copied library (role `vendored`) is a group too, marked "vendored". One the old
build compiles nothing of here (an extension off by default: php-src's ext/gd without --with-gd) is idle: no crate,
no unit, listed in the report as not built on this machine; the analysis does not open again for it, unlike a
`boundary` group (unbuilt_problems).

Unit `native.<group>` (phase gen, agent integrator) writes the crate native/<group> (package native-<group>): the
group's built files copied as they are under c/<their path in the source>, a manifest and a build script that
compiles them with the old build's flags (Rust: the crate `cc`), and its commands, .tak/commands/native.<group>.json
{"build": "<cmd, run in the target repo>", "archive": "<a glob of the libraries it makes>"} (holes {dir}, {name},
{target_dir}: tak/units/toolcrate.py; the profile's tool_build and tool_archive only draft them).
tak checks the copies are the same bytes, the build passes and its library defines every name the modules need from
it (the boundary's export_check; with none, the names are not checked and the warnings say so).
"""

from __future__ import annotations

import glob
import os
import re
import shlex
from pathlib import Path

from tak.boundary import linkage, linksurface, probe
from tak.core import checks
from tak.core.util import read_json
from tak.run import modulesjson, sandbox, trust
from tak.run.ws import Workspace
from tak.source import analyze, deps
from tak.source.analyze import oldbuild
from tak.units import toolcrate

PHASE = toolcrate.PHASE
PREFIX = toolcrate.NATIVE.prefix
gid, crate_dir, package, rel = (toolcrate.NATIVE.gid, toolcrate.NATIVE.crate_dir, toolcrate.NATIVE.package,
                                toolcrate.NATIVE.rel)


def groups(ws: Workspace) -> dict[str, dict]:
    return {g["id"]: g for g in modulesjson.modules(ws.top).get("native", [])}


def units(ws: Workspace) -> dict[str, dict]:
    # a group dropped after its tries (no crate to read: tak/run/trust.py) is no member and no plan's business
    return {PREFIX + i: g for i, g in groups(ws).items()
            if not idle(ws, g) and ws.top.receipt_state(PHASE, PREFIX + i) != "unreadable"}


def idle(ws: Workspace, g: dict) -> bool:
    """A copied library the old build compiles nothing of on this machine: it has files of an ending some object was
    built from, and none was built. A group of no such file (Python, JS: nothing is compiled) is idle only when it
    is a copied library that no code or test file outside it names (a docs theme)."""
    if not g.get("vendored"):
        return False
    if (b := oldbuild.built(ws.top)) is not None and built_split(ws, g)[1]:
        return not any(f in b for f in g["paths"])
    tables = {s["lang"]: s for s in analyze.base.source_tables(ws.drafts)}
    mine = [tables[lang] for lang in g["langs"] if lang in tables]
    if any(s.get("native_build") for s in mine):
        return False                       # a language the kit can build next to the target: the old build tells
    return not _named_outside(ws, g, {s.get("index_stem") or "" for s in mine})


def _named_outside(ws: Workspace, g: dict, index: set[str]) -> bool:
    """Whether a file of role migrate or test, outside the group, holds the name of one of its files (the bare name
    of a module). Reading text is enough: a false yes only keeps the group, a false no cannot happen for an
    import. `index`: the file names that stand for their folder in the group's own languages (each profile's
    index_stem): no code names a module by one (and Rust's `mod` is a word of every Rust file)."""
    stems = {Path(f).stem for f in g["paths"]}
    root = os.path.commonpath([str(Path(f).parent) for f in g["paths"]]) if g["paths"] else ""
    stems |= {Path(f).parent.name for f in g["paths"]}                   # a package is imported by its folder's name
    stems |= {Path(f).parts[len(Path(root).parts) - 1] for f in g["paths"] if root not in ("", ".")
              and len(Path(f).parts) > len(Path(root).parts)}            # ...and so is a sub-package of the group
    stems -= {"", ".", *index}
    if not stems:
        return True
    rx = re.compile(r"\b(?:" + "|".join(map(re.escape, sorted(stems))) + r")\b")
    own = set(g["paths"])
    for f in [*analyze.base.files_with(ws, "migrate"), *analyze.base.files_with(ws, "test")]:
        if f not in own:
            try:
                if rx.search((ws.source / f).read_text(errors="replace")):
                    return True
            except OSError:
                continue
    return False


def built_split(ws: Workspace, g: dict) -> tuple[list[str], list[str], bool]:
    """(the group's files the crate takes, the code files the old build does not compile here, whether an old build
    told). Only a file of an ending some object was built from (.c, .S) is judged: headers, a DynASM .dasc the build
    turns into a header, are taken."""

    b = oldbuild.built(ws.top)
    if b is None:
        return list(g["paths"]), [], False
    exts = {Path(f).suffix for f in b}
    skipped = [f for f in g["paths"] if Path(f).suffix in exts and f not in b]
    return [f for f in g["paths"] if f not in skipped], skipped, True


def link(ws: Workspace) -> dict[str, dict]:
    return read_json(oldbuild.ldir(ws) / "native.json", default={})


def callers_of(ws: Workspace, module: str) -> list[dict]:
    """The native groups whose code calls this module, as edges into it (callers.callers): the module exports what
    they need, for good."""
    out = []
    for i, x in sorted(link(ws).items()):
        if names := x.get("needs", {}).get(module):
            out.append({"from": f"the native group {i}", "to": module, "kind": _kind(ws, i, names),
                        "surface": [{"name": n} for n in names], "native": i})
    return out


def calls_of(ws: Workspace, module: str) -> dict[str, list[str]]:
    """Group -> the names this module's code calls in it (the module's crate declares them, depends on it)."""
    return {i: names for i, x in sorted(link(ws).items()) if (names := x.get("defines", {}).get(module))}


def _kind(ws: Workspace, group: str, names: list[str]) -> str:
    """The kind a native group's code calls the module through: the narrowest that carries the linkage of the
    names it needs (tak/boundary/linkage.py; C's are seen as they are, C++'s mangled)."""
    langs = next((set(g.get("langs") or []) for g in modulesjson.modules(ws.top).get("native", []) if g["id"] == group),
                 set())
    return linkage.edge_kind(ws, langs, {lk for n in names if (lk := linkage.of_symbol(ws, n))})


def verify_unit(ws: Workspace, uid: str) -> dict:
    top = ws.top
    g = groups(top).get(gid(uid))
    if g is None:
        return top.write_receipt(PHASE, uid, False, {"errors": [f"no native group {gid(uid)} in modules.json"]})
    d = crate_dir(top, uid)
    built, skipped, told = built_split(top, g)
    c = toolcrate.load_commands(top, uid)
    if err := toolcrate.commands_error(top, uid, c):
        return top.write_receipt(PHASE, uid, False, {"errors": [err]})
    probs = []
    if not d.is_dir():
        probs.append(f"no package at {d}")
    else:
        toolcrate.manifest(top, uid, d)
    # `c/`: the kit's own name of the folder of copied files, whatever their language (the brief names the same)
    changed = [f for f in built if not (d / "c" / f).is_file() or (d / "c" / f).read_bytes()
               != (top.source / f).read_bytes()]
    if changed:
        probs.append(f"{len(changed)} files of the group are not copied as they are under {d / 'c'}: {changed[:10]}")
    if deps.std_only(top) and d.is_dir():
        probs += toolcrate.foreign(top, uid, d, "; build the files as the brief says")
    if probs:
        return top.write_receipt(PHASE, uid, False, {"errors": probs})
    if failed := toolcrate.build(top, uid, c, toolcrate.values(top, uid), sandbox.env(top, "target")):
        return failed
    want = sorted({n for names in link(top).get(gid(uid), {}).get("defines", {}).values() for n in names})
    found: set[str] = set()
    archive = toolcrate.fill(c["archive"], toolcrate.values(top, uid, quote=False))
    libs = sorted(glob.glob(archive))
    b = linksurface.boundary(top)
    for lib in libs if b and b.export_check else []:
        found |= linksurface.listed_names(b.export_check.format(artifact=shlex.quote(lib)), probe.prefix(top))
    if want and not libs:
        probs.append(f"no library at {archive} after the build (the `archive` of {toolcrate.commands_path(top, uid)})")
    elif want and not (b and b.export_check):
        trust.record(top, PHASE, f"{uid}:names", [(f"the {len(want)} names the modules call in the group's library are not "
                                        "checked: no boundary card reads a library's names (export_check)")],
                     next="the modules' builds link it", not_run=True, kind="gen.native_names_unchecked")
    elif missing := [n for n in want if n not in found]:
        probs.append(checks.fail(top, "native.names", uid, f"the group's library does not define {len(missing)} names "
                                 f"the modules call: {missing[:20]}"))
    return top.write_receipt(PHASE, uid, not probs, {"errors": probs, "built": len(built), "skipped": len(skipped),
                                                     "old_build": told, "names": len(want),
                                                     "libraries": libs[:5]})


def section(ws: Workspace) -> list[str]:
    """REPORT.md: the code that stays in its language, built next to the target; the copied libraries not built on
    this machine."""
    gs = units(ws)
    off = [g for g in groups(ws).values() if idle(ws, g)]
    if not gs and not off:
        return []
    rows = ["## Native code (stays in its language)", "",
            "| group | kind | package | files built | not built here | names the modules call | state |",
            "|---|---|---|---|---|---|---|"]
    for uid, g in sorted(gs.items()):
        built, skipped, told = built_split(ws, g)
        r, state = toolcrate.state(ws, uid)
        rows.append(f"| `{gid(uid)}` | {kind(g)} | `{rel(uid)}` | {len(built)} | "
                    f"{len(skipped) if told else 'not known (no old build)'} | {r.get('names', '?')} | {state} |")
    rows.append("")
    for uid, g in sorted(gs.items()):
        if skipped := built_split(ws, g)[1]:
            rows.append(f"- `{gid(uid)}`: not built on this machine: " + ", ".join(f"`{f}`" for f in skipped[:12])
                        + (" ..." if len(skipped) > 12 else ""))
    if off:
        rows += ["", ("Copied libraries the old build compiles nothing of on this machine (a feature off by default): "
                 "not built, not migrated:"), ""]
        rows += [f"- `{g['id']}`: {len(g['paths'])} files, {g['loc']} lines ({', '.join(f'`{f}`' for f in g['paths'][:3])}"
                 f"{' ...' if len(g['paths']) > 3 else ''})" for g in sorted(off, key=lambda g: g["id"])]
    return rows + [""]


def kind(g: dict) -> str:
    return "copied library" if g.get("vendored") else "kept code"
