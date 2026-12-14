"""Which names of the public API the API cases call through the export layer.

Exported names need calls through the compatibility layer to exercise pointer, string, and error handling.
Tests that call the target library directly do not cover that layer.

Each acc.api unit makes sure the names it owns are called by some case linked to the layer (target_flags), or by
a kept test suite in a language that calls through it, or says why not in its notes (the name as key). What a case
calls is read from the case's own object file, as the old build's link surface is: the boundary's snippet_compile
(the source file built with the case's `flags`, not linked; they may add more source files of the old code) and
link_undefined on its snippet_object. A name in a comment or a
string does not count; a macro that expands to a call does.

A name belongs to the unit aiming at the module of the file that defines it (CodeWiki's graph): a library often
declares its whole API in one header (cmark.h), so the header would give one unit every name. Else the module of
the header that declares it, else the first unit.

Not covered: a call through a function pointer looked up at run time (dlsym: not in the object), a kept suite in
another language that calls through an FFI (Python's ctypes), a repo split into modules (no export layer here), a
boundary with no snippet_compile; and one call does not show the function right in every case."""

from __future__ import annotations

import shlex
import tempfile
from pathlib import Path

from tak.boundary import probe, publicapi
from tak.boundary.callers import kept_callers
from tak.boundary.exportlayer import shown
from tak.boundary.linksurface import listed_names
from tak.core import logs
from tak.core.util import read_json, run_proc, write_json
from tak.profiles import cards
from tak.run.modulesjson import split_top
from tak.run.ws import Workspace
from tak.source import moduletree
from tak.source.tree import component_file
from tak.testing.acceptance.base import (
    acc_dir,
    api_boundary,
    api_units,
    case_hash,
    load_cases,
    source_copy,
)
from tak.testing.acceptance.checks import skip_reason, skips
from tak.testing.diff import difftest


def active(ws: Workspace) -> bool:
    """The check runs: a plan with an export layer (api_boundary) that can count calls, and a public API to call."""
    b = api_boundary(ws)
    return b is not None and bool(b.snippet_compile and b.snippet_object and b.link_undefined) \
        and bool(publicapi.names(ws))


def cache_path(ws: Workspace) -> Path:
    return acc_dir(ws) / "calls.json"


def _src(ws: Workspace) -> Path:
    return (source_copy(ws) if split_top(ws) else None) or difftest.source_copy(ws)


def case_calls(ws: Workspace, c: dict, cache: dict | None = None) -> dict:
    """{"names": the names a linked case's object needs} or {"error": why it was not read}. Kept in calls.json by
    the case's hash, so a case is compiled again only when it changes."""
    cache = read_json(cache_path(ws), default={}) if cache is None else cache
    h = case_hash(ws, c)
    if (got := cache.get(c["id"])) and got.get("hash") == h:
        return got
    b = api_boundary(ws)
    f = acc_dir(ws) / str(c.get("source_snippet") or "")
    if not f.is_file():
        out = {"hash": h, "error": f"no source snippet {f}"}
    else:
        flags = (c.get("flags") or "").replace("{src}", str(_src(ws)))
        # it compiles with the old code's copy's files: the copy's lock, shared (difftest.LOCK)
        with tempfile.TemporaryDirectory(prefix="tak-calls-") as tmp, ws.lock(difftest.LOCK, shared=True):
            r = run_proc(b.snippet_compile.format(file=shlex.quote(str(f)), flags=flags, tmp=tmp), shell=True,
                         cwd=tmp, timeout=300)
            obj = Path(b.snippet_object.format(tmp=tmp, stem=f.stem))
            if r.returncode != 0 or not obj.is_file():
                out = {"hash": h, "error": f"`{b.snippet_compile}` failed (exit {r.returncode}): "
                                          f"{logs.keep(ws, 'acceptance', 'acc:' + c['id'] + ':calls',
                                                       (r.stderr + r.stdout).strip(), 400)}"}
            else:
                out = {"hash": h, "names": sorted(listed_names(b.link_undefined.format(obj=shlex.quote(str(obj))),
                                                         probe.prefix(ws)))}
    cache[c["id"]] = out
    write_json(cache_path(ws), cache)
    return out


def linked_cases(ws: Workspace) -> list[dict]:
    s = skips(ws)
    return [c for c in load_cases(ws) if isinstance(c.get("target_flags"), str) and not c.get("_bad_json")
            and not skip_reason(ws, c, s)]


def kept_calls(ws: Workspace) -> dict[str, list[str]]:
    """name -> the kept test suites that call it through a boundary a snippet links against (tak/boundary/callers.py
    kept_callers: they run on the target's library as they are)."""
    kinds = set(cards.boundary_kinds())
    out: dict[str, list[str]] = {}
    for e in kept_callers(ws):
        if e.get("kept_suite") and e.get("kind") in kinds and cards.load_boundary(e["kind"]).snippet_build:
            for x in e["surface"]:
                out.setdefault(shown(x), []).append(f"kept suite {e['kept_suite']}")
    return out


def called(ws: Workspace) -> dict:
    """{"names": {name: [who calls it: case ids, kept suites]} over the public API, "errors": {case id: why its
    calls were not read}}; {} when the check does not run."""
    if not active(ws):
        return {}
    want = publicapi.names(ws)
    names: dict[str, list[str]] = {n: [] for n in sorted(want)}
    errors: dict[str, str] = {}
    cache = read_json(cache_path(ws), default={})
    for c in linked_cases(ws):
        got = case_calls(ws, c, cache)
        if "error" in got:
            errors[c["id"]] = got["error"]
        for n in set(got.get("names") or []) & want:
            names[n].append(c["id"])
    for n, who in kept_calls(ws).items():
        if n in names:
            names[n] += who
    return {"names": names, "errors": errors}


def owners(ws: Workspace) -> dict[str, str]:
    """name of the public API -> the acc.api unit that owns it: the unit aiming at the module of the file defining
    it, else of the header declaring it, else the first unit (see the module docstring)."""
    units = api_units(ws)
    if not units:
        return {}
    tree = moduletree.tree(ws)
    unit_of: dict[str, str] = {}                     # a module (and each node of its subtree) -> its unit
    for uid, mods in units.items():
        for m in mods:
            for n in tree.subtree(m) if m in tree.nodes else [m]:
                unit_of.setdefault(n, uid)

    def unit_for(node: str | None) -> str | None:
        while node:
            if node in unit_of:
                return unit_of[node]
            node = getattr(tree.nodes.get(node), "parent", None)
        return None
    side = ws.profile.source
    ifx = tuple(side.import_exts or ())
    defined: dict[str, list[str]] = {}               # name -> its components, the definitions first
    for comp in tree.graph:
        if rest := comp.partition("::")[2]:
            defined.setdefault(rest.rsplit(".", 1)[-1], []).append(comp)
    for comps in defined.values():
        comps.sort(key=lambda x: bool(ifx) and component_file(x).endswith(ifx))
    by_file: dict[str, str] = {}                     # a file -> the node of its first listed component
    for comp, node in tree.full_owner.items():
        by_file.setdefault(component_file(comp), node)
    first = min(units)
    out = {}
    for x in publicapi.entries(ws):
        n = x["name"]
        uid = next((u for comp in defined.get(n, []) if (u := unit_for(tree.full_owner.get(comp)))), None)
        if uid is None and x.get("file"):
            uid = unit_for(by_file.get(x["file"]))
        out[shown(x)] = uid or first
    return out
