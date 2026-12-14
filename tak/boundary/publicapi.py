"""The public API a run promises to keep: what users outside the repo call, not only what the repo's own code calls.

A library migrated to replace the old one in place (a drop-in) is called by programs that are not in the repo: they
call every function its public headers declare and link every name its shared library exports. The callers tak
finds in the repo (modules still in the old language, kept test suites, native groups: tak/boundary/callers.py callers)
use only some of them.

So the run's promise is one more caller, of the same shape as the others (an edge into the module, its surface the
names), from two places:
  - the interface files the run keeps: the delivery contract's `keep` (tak/run/delivercontract.py) and the config
    `public_api` (globs of the source repo's files, for a run with no delivery), read by the parser of their
    language's profile (functions and variables; macros, static inline functions and types are not exported);
  - the shared libraries the old build installs (the delivery's baseline: the boundary's `library_globs` and
    `library_exports`, e.g. `nm -D -P --defined-only`), the names they really export.
A contract with `abi = false` keeps no binary interface (the target cannot be called the old way, C -> Java):
its kept files are documents and its libraries' names are not asked; only the config `public_api` still counts.
When the old libraries are known, they decide: a name a kept header declares that the old library does not export
(a function under #ifdef of another platform) is not required, since the delivered library must export the same
names as the old one, no fewer and no more (deliver.verify). With no library (a static-only build, no delivery),
the headers decide.

Not covered: the layout of open structs in the headers (their fields), the behaviour of the functions (tests,
difftest and acceptance check it), a language with no parser (every word would count), and, in a
repo split into modules, a name only the old library exports (no header says which module owns it: the delivery
check finds it)."""

from __future__ import annotations

import json

from tak.boundary import linkage
from tak.boundary.linkage import _rules
from tak.core.paths import glob_part
from tak.core.util import read_json
from tak.profiles import cards
from tak.run import delivercontract
from tak.run.ws import Workspace
from tak.source import analyze
from tak.source.analyze import keptbook
from tak.source.analyze.names import name_rules, rule_of

KEY = "public_api"
SHOWN = 40              # names a brief or an error lists


def globs(ws: Workspace) -> list[str]:
    """The config `public_api`, read from the state (not ws.config: ws.config asks this module for its unsafe
    globs, through tak.boundary.callers.kept_caller_kinds)."""
    g = (ws.top.state.get("config") or {}).get(KEY) or []
    return [g] if isinstance(g, str) else [str(x) for x in g]


def _contract(ws: Workspace) -> dict | None:
    return delivercontract.contract(ws.top) if delivercontract.active(ws.top) else None


_FCACHE: dict[tuple, list[str]] = {}


def _matched(ws: Workspace) -> list[str]:
    """Files of the source repo the contract keeps or the config names (the source is locked: walked once)."""
    c = _contract(ws)
    kc = c if c and c.get("abi", True) and c["keep"] else None     # what the contract keeps, by its own rule
    pats = globs(ws)
    if not kc and not pats:
        return []
    key = (str(ws.source), tuple(kc["keep"]) if kc else (), tuple(kc["delete"]) if kc else (), tuple(pats),
           tuple(c["ignore"]) if c else ())
    if key not in _FCACHE:
        _FCACHE[key] = [f for f in delivercontract._files(ws.source, list(key[4]))
                        if (kc and delivercontract._kept(kc, f) or any(glob_part(f, p) for p in pats))
                        and (ws.source / f).is_file()]
    return _FCACHE[key]


def headers(ws: Workspace) -> list[str]:
    """The kept files that are interface files of a language whose parser reads declarations (tak/core/syntax.py)."""
    fs = _matched(ws)
    if not fs:
        return []
    nr = analyze.names.name_rules(ws)
    return [f for f in fs if f.endswith((r := analyze.names.rule_of(nr, f))["ifx"]) and not r.get("raw")]


def libraries(ws: Workspace) -> dict[str, list[str]]:
    """Each shared library the old build installs (its install path) -> the names it exports, over every build of
    the delivery's baseline (tak/testing/deliver/install.py run_build)."""
    c = _contract(ws)
    out: dict[str, set[str]] = {}
    for b in c["build"] if c and c.get("abi", True) else []:
        for path, names in (read_json(delivercontract.baseline_path(ws.top, b["name"]), default={}).get("exports") or {}).items():
            out.setdefault(path, set()).update(names)
    return {p: sorted(ns) for p, ns in sorted(out.items())}


def kinds(ws: Workspace) -> set[str]:
    """The boundary kinds callers in the source language reach the code by, when the run keeps a public API (cheap:
    the unsafe globs and the crate types follow it; tak/boundary/callers.py kept_caller_kinds)."""
    if not (_matched(ws) or libraries(ws)):
        return set()
    lang = _rules(ws)["lang"]                    # the profile's language (a pair's folder may be named otherwise)
    return {k for k in cards.boundary_kinds() if lang in cards.load_boundary(k).caller_langs}


_ECACHE: dict[tuple, dict] = {}


def required(ws: Workspace) -> dict:
    """{"entries": the required names (surface entries), "not_exported": names the kept headers declare that the old
    library does not export, "headers", "libraries"}."""
    hs = headers(ws)
    libs = libraries(ws)
    key = (str(ws.top.root), json.dumps([hs, globs(ws), libs]),
           tuple((f, (ws.source / f).stat().st_mtime_ns) for f in hs))
    if key in _ECACHE:
        return _ECACHE[key]
    decl = linkage.declared(ws, hs) if hs else {}
    declared = {n: f for n, (f, k) in (analyze.names._decls(ws, hs) if hs else {}).items()
                if k == "symbol" and n not in rule_of(name_rules(ws), f).get("kw", ())}   # a reserved word: a slip
    entries: dict[str, dict] = {}
    if libs:
        syms = sorted({s for ns in libs.values() for s in ns})
        for x in linkage.symbol_entries(ws, syms):
            if "linkage" not in x:
                lk = linkage.of_symbol(ws, x["name"])
                x = {**x, **({"linkage": [lk]} if lk else {})}
            if x["name"] in declared:
                x = {**x, "file": declared[x["name"]]}
            entries.setdefault((x.get("qualified") or [x["name"]])[0], x)
        exported = {x["name"] for x in entries.values()}
        dropped = sorted(n for n in declared if n not in exported)
    else:
        for n, f in sorted(declared.items()):
            lk = sorted((decl.get(n) or {linkage.own(ws, f)}) - {""})
            entries[n] = {"name": n, "file": f, **({"linkage": lk} if lk else {})}
        dropped = []
    _ECACHE.clear()
    _ECACHE[key] = {"entries": [entries[k] for k in sorted(entries)], "not_exported": dropped, "headers": hs,
                    "libraries": sorted(libs)}
    return _ECACHE[key]


def entries(ws: Workspace) -> list[dict]:
    """The names this workspace's code must export for the public API: all of them in a repo of one module; in a
    module of a split repo, those declared in its own files (the top of a split repo: none, its modules carry them)."""
    es = required(ws)["entries"]
    if not ws.module:
        return [] if keptbook.split_repo(ws) else es
    mine = set(analyze.base.module_entry(ws).get("paths") or [])
    return [x for x in es if x.get("file") in mine]


def callers(ws: Workspace) -> list[dict]:
    """The public API as a caller of the code (one edge, like a module still in the old language): see the module
    docstring. [] when the run keeps no public API."""
    es = entries(ws)
    if not es:
        return []
    a = required(ws)
    where = a["headers"][:3] + [p.rsplit("/", 1)[-1] for p in a["libraries"][:2]]
    lks = {lk for x in es for lk in x.get("linkage") or []}
    return [{"from": f"the users of the public API this run keeps ({', '.join(where)})", "to": ws.module or "root",
             "kind": linkage.edge_kind(ws, set(), lks), "surface": es, "public_api": True,
             "headers": a["headers"], "libraries": a["libraries"]}]


def names(ws: Workspace) -> set[str]:
    """The required names as a linker and the export check see them (`Class::name` for a member)."""
    # not at the top: tak.boundary.exportlayer imports this file
    from tak.boundary.exportlayer import shown
    return {shown(x) for x in entries(ws)}
