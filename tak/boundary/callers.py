"""Who calls the code from outside once it is migrated, and what the export layer serves them.

The plan's lists of names the new code must have, by who writes them:
- tak's own reading of the old code, here: the callers still in the old language when the code is done (callers):
  the modules of a split repo still to migrate (tak/boundary/linksurface.py), the kept test suites (kept_callers),
  the native groups (tak/boundary/native.py), the users of the public API the run keeps (tak/boundary/publicapi.py);
- the planners' answers (tak/units/plan.py): each node's "api" (a source name -> the target item -> the file that
  defines it) and ROOT's "exports" (a name the callers use -> the file of the export layer that hands it to them).
  Keep these mappings separate: an export-layer file can differ from the file implementing its target API.

"exports" is advice (`plan.exports`): every step after reads the plan without it. The mixed build and the
failure rounds send a name nobody exports to the unit that owns the export layer (exportlayer.export_unit: the files of
"exports", else the layer files the boundary-designer named), and a name really missing shows there.
"""

from __future__ import annotations

from tak.boundary import casemap, linkage, linksurface, native, publicapi
from tak.core.util import TakError
from tak.profiles import cards
from tak.run.ws import Workspace
from tak.source import analyze, moduletree
from tak.source.analyze import keptbook
from tak.source.entrypoints import entry_points
from tak.units import testuse
from tak.units.plannames import item_name


def callers(ws: Workspace) -> list[dict]:
    """Edges into this module (of a split repo) from modules that are still in the old language when it is done,
    from the kept test suites that call the code through a boundary (kept_callers), from the native groups
    (code that stays in C or asm for good, tak/boundary/native.py), and from the users of the public API the run
    keeps (tak/boundary/publicapi.py: the kept headers, the old shared libraries). The edges are the code's and the
    old build's (linksurface.all_edges), each with the kind the kit's cards draft for it (linkage.draft_kind: the
    split reads no linker fact, so the draft is made here, where a caller's way is chosen)."""
    edges = [{**e, "kind": linkage.draft_kind(ws, e)} for e in linksurface.all_edges(ws)
             if e["to"] == ws.module and not e.get("deferred")]
    return edges + kept_callers(ws) + native.callers_of(ws, ws.module or "root") + publicapi.callers(ws)


def _kept_caller_suites(ws: Workspace) -> list[tuple[dict, set[str]]]:
    """(suite, the kinds of the kit's cards it may call the code through) for each suite the analysis keeps to run as
    it is, in a language other than the target's: every one is a caller, whatever its language (a Python suite of a
    Python -> Rust run calls the code too); the cards only draft its kind (c-abi: C, C++; none: the
    boundary-designer says how, tak/boundary/design.py). Cheap: no code tree; which of the kinds a suite needs
    depends on the names it uses (kept_callers)."""
    by_lang: dict[str, set[str]] = {}
    for k in cards.boundary_kinds():
        for lang in cards.load_boundary(k).caller_langs:
            by_lang.setdefault(lang, set()).add(k)
    mine = analyze.base.files_with(ws, "test") if ws.module else None        # a module: the suites with tests in it
    return [(st, by_lang.get(st.get("lang"), set())) for st in analyze.base.suites(ws)
            if st.get("strategy") in analyze.base.KEPT_STRATEGIES
            and st.get("lang") != ws.langs[1]                                    # (not ws.profile: it reads config)
            and (mine is None or any(analyze.base.suite_covers(st, f) for f in mine))]


def kept_caller_kinds(ws: Workspace) -> set[str]:
    """Every kind the kept suites may call the code through (cheap: the unsafe globs, whether there is a kept
    caller at all), and the public API the run keeps; the kind each one needs is kept_callers'."""
    return {k for _, ks in _kept_caller_suites(ws) for k in ks} | {e["kind"] for e in _link_callers(ws)} \
        | publicapi.kinds(ws)


def _link_callers(ws: Workspace) -> list[dict]:
    """A module of a split repo: each kept suite with cases of its own in the module calls it through the program
    the old build links, whatever the suite's language (.phpt runs through php, which links ext/curl's
    curl_module_entry by a table the build writes: no #include shows it). The surface: what the module's object
    files define that the program's other objects need (tak/boundary/linksurface.py), not the words of the test files."""
    if not ws.module:
        return []
    if not keptbook.baselined(ws) or not (ls := linksurface.surface(ws, ws.module)) or not ls.get("names"):
        return []
    own = casemap.case_map(ws)["by_module"].get(ws.module, {}).get("own", [])
    kind = linkage.edge_kind(ws, set(), {lk for n in ls["names"] if (lk := linkage.of_symbol(ws, n))})
    return [{"from": f"the kept test suite {s['path']}", "to": ws.module, "kind": kind,
             "surface": linkage.symbol_entries(ws, ls["names"]), "kept_suite": s["path"], "link_surface": True}
            for s in keptbook.baselined(ws) if any(k.startswith(keptbook.sid(s) + ":") for k in own)]


def kept_callers(ws: Workspace) -> list[dict]:
    """A kept test suite that calls the code's functions through a boundary is a caller, like a module still in the
    old language: the target exports what it calls. The surface: the functions of the code
    to migrate (CodeWiki's graph) the code of the suite's files names (comments and strings left out, a reserved word
    never: tak/units/testuse.py), and the classes and their methods (a C++ suite: inih's examples/ use INIReader and
    INIReader::Get), each with its linkage; the suite's kind is the narrowest that
    carries them (tak/boundary/linkage.py: c-abi cannot carry a C++ method)."""
    linked = _link_callers(ws)
    suites = [(st, k) for st, k in _kept_caller_suites(ws) if st["path"] not in {e["kept_suite"] for e in linked}]
    if not suites:
        return linked

    def bare(st) -> dict:                                # a suite whose names no draft reads: still a caller (the
        return {"from": f"the kept test suite {st['path']}", "to": ws.module or "root",   # boundary-designer reads it)
                "kind": linkage.edge_kind(ws, {st["lang"]}, set()) if st.get("lang") else linkage.UNKNOWN,
                "surface": [], "kept_suite": st["path"]}
    try:
        tree = moduletree.tree(ws)
    except TakError:                                     # no docs yet: nothing to name
        return linked + [bare(st) for st, _ in suites]
    code = set(analyze.base.files_with(ws, "migrate"))
    entries = {e.rsplit("::", 1)[-1] for e in entry_points(ws) if "::" in e}     # a program's main: never called
    decl = linkage.declared(ws, sorted(code))
    funcs: dict[str, dict] = {}                          # name -> its surface entry
    members: list[tuple[str, str, dict]] = []            # (class, name, entry)
    where = {c.partition("::")[2]: c.partition("::")[0] for c, info in tree.graph.items()
             if info.get("component_type") == "class"}   # a class -> the file that declares it (its header)
    nr = analyze.names.name_rules(ws)
    for c, info in tree.graph.items():
        f, _, rest = c.partition("::")
        kind = info.get("component_type")
        if f not in code or not rest:
            continue
        lk = {"linkage": ls} if (ls := sorted((decl.get(item_name(rest)) or {linkage.own(ws, f)}) - {""})) else {}
        if testuse.keyword(ws, f, rest, nr):             # a reserved word (a parse slip): no name
            continue
        if kind == "function" and (n := item_name(rest)) not in entries:
            funcs.setdefault(n, {"name": n, **lk})
        elif kind in ("method", "constructor") and "." in rest:
            cls, _, m = rest.rpartition(".")
            lk = {"linkage": [x]} if (x := linkage.own(ws, f)) else {}      # a member: the language's own linkage
            members.append((cls.rsplit(".", 1)[-1], m, {"name": m, "qualified": [cls.replace(".", "::") + "::" + m],
                                                       **lk, **({"file": where[cls]} if cls in where else {})}))
        elif kind == "class":
            funcs.setdefault(rest.rsplit(".", 1)[-1], {"name": rest.rsplit(".", 1)[-1], "kind": "type", "file": f})
    tests = analyze.base.files_with(ws, "test")
    occ = testuse.occurrences(ws)                       # the tests' code: comments and strings left out
    out = []
    for st, _ in suites:
        mine = {f for f in tests if analyze.base.suite_covers(st, f)}
        words = {w for w, o in occ.items() if not mine.isdisjoint(o["files"])}
        used = [funcs[n] for n in sorted(funcs.keys() & words) if n]
        used += [x for cls, m, x in sorted(members, key=lambda y: y[2]["qualified"])
                 if m in words and cls in words]       # a method: its class named too
        out.append({"from": f"the kept test suite {st['path']}", "to": ws.module or "root",
                    "kind": linkage.edge_kind(ws, {st["lang"]}, linkage.of_names(ws, used)),
                    "surface": used, "kept_suite": st["path"]} if used else bare(st))
    return linked + out
