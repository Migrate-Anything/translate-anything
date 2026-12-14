"""Plan sidecars, file ownership, implementation units and their DAG.

Each planned node N writes three files:
  .tak/plan/N.md               human-readable plan (required headings below)
  .tak/plan/contracts/N.md     target-language interface contract (signatures/types)
  .tak/plan/N.json             machine-readable sidecar:
      {
        "node": "N",
        "target_module": "crates/foo/src/bar",       # where this node lives in the target: its own choice
                                                      #   (ROOT.md's "Module mapping" says where each top-level
                                                      #   module goes); files outside it are advice (plan.place)
        "owned_files": ["crates/foo/src/bar/x.rs"],  # implementation files (stubbed at scaffold)
        "integration_files": ["crates/foo/src/bar/mod.rs"],  # wiring owned by this node
        "units": [{"id": "N__part", "sources": [...], "owned_files": [...], "summary": "...", "deps": [...],
                   "tests": [{"path", "name"}]}],
                                                      # optional split; "sources": the source files the unit
                                                      #   translates ([] for new code such as an export layer):
                                                      #   any code file of the node's subtree (ROOT: of the repo),
                                                      #   so a plan may take over a child's files (the child then
                                                      #   gets no plan: taken_nodes); every file to migrate is in
                                                      #   exactly one unit; "deps": the units (or nodes: all their
                                                      #   units) this one waits for; a size of 1.5x
                                                      #   leaf_token_budget is advice; a ROOT unit with "base": true
                                                      #   is what "ROOT" in a module's depends_on or deps stands
                                                      #   for (the shared code it wants written first); "tests":
                                                      #   target tests that show it works (also at node level, for
                                                      #   a node with no units)
        "depends_on": ["OtherNode"],                  # optional: nodes all of this node's units wait for. A unit
                                                      #   waits only where a plan writes it (deps, depends_on):
                                                      #   which code calls which (the source graph) is a note for
                                                      #   the planner and each unit's `uses`, never a wait
        "skip": {"Child": "reason"},                  # optional: vendored children nothing shipped uses; their
                                                      #   subtree is not planned or translated
        "api": [{"source": "c_name", "target": "Type::method", "file": "crates/foo/src/bar/x.rs"}],
                                                      # nodes with code: the public items they translate and the
                                                      #   file that defines each one (checked after implement)
        "dropped": {"c_name": "reason"},              # optional: source names the target leaves out on purpose;
                                                      #   tests that need one are not applicable (tak/testing/
                                                      #   testmap.py); shown in the REPORT
        "grammars": [{"source": "src/parse.y", "target": "crates/foo/src/parse.y", "tool": "grmtools"}],
                                                      # the grammar files this plan's units take, each one's
                                                      #   target tool and file (tak/units/grammar.py)
        "decisions_used": ["text"]                    # the ids of ROOT's program-wide decisions this node's code
      }                                               #   relies on (tak/units/decisions.py)
ROOT additionally writes ROOT.md with the global architecture and conventions, answers the program-wide questions
of the source language's profile in "decisions" (tak/units/decisions.py), and may list
"extra_packages": ["thiserror", ...]: small helper packages of the target allowed on top of .tak/deps/deps.lock.json.
A module, or code that C callers (a kept C test suite, the users of a public API the run keeps:
tak/boundary/publicapi.py) still reach, has an export layer: ROOT lists
"exports": [{"name", "file"}], every name the callers use and every type C code reads straight from memory
(tak/boundary/layout.py: such a type's file is in the crate's src/ffi/, where tak writes layout.rs to check it);
advice, not protocol: who the callers are is tak/boundary/callers.py, what the layer serves tak/boundary/exportlayer.py.
The ROOT of a module of a split repo says where its package goes ("package": {"dir", "name"}).
Any other key is ignored (an old sidecar's "children_modules", "merged_into", "used", "not_used",
"depends_dropped").

A sidecar keeps the paths its planner wrote. Once the code is written, the agent of a fix loop may move a file:
the units are then built with the path it has now (`_follow`, `ownership`; tak/run/moved.py reads the move in the
target's history), and the sidecar is not changed.

This file is the plans' model: the sidecar, the source files the plans answer for, the units and their order. What is
checked of a plan, and what is protocol and what advice, is tak/phases/build/plancheck.py (validate_node_plan, read_plan);
the files a unit owns beyond its plan are the book tak/units/ownbook.py; three names that need none of this are in
tak/units/plannames.py.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from tak.core import evidence
from tak.core.util import TakError, read_json
from tak.run import hints, moved
from tak.run.build import canon
from tak.run.ws import ModuleWorkspace, Workspace
from tak.source import analyze, moduletree
from tak.source.deps import extra_list
from tak.source.tree import ROOT, ModuleTree, component_file, scc_condense
from tak.units import gen, ownbook
from tak.units.plannames import int_id


@dataclass
class Unit:
    id: str
    kind: str                   # impl | int
    node: str
    owned_files: list[str]
    deps: list[str] = field(default_factory=list)
    summary: str = ""
    sources: list[str] | None = None    # the source files a split unit translates (None: its node's, all of them)
    tests: list[dict] = field(default_factory=list)  # the target tests the planner says show it works: [{path, name}]
    uses: list[str] = field(default_factory=list)    # the units that hold code this unit's code calls (the source
                                                     #   graph, a draft): whose contracts it codes against. Never a
                                                     #   wait: `deps` holds those, and only what the plans wrote


_SIDECARS: dict = {}


def load_sidecar(ws: Workspace, node: str, strict: bool = False) -> dict | None:
    """Cached by mtime: validation and unit building read every sidecar many times. A file that is not one JSON
    object is no plan to the steps that build on plans (None); `strict` (its check, its reader after the tries:
    tak/run/trust.py) raises instead."""
    p = ws.plan_json(node)
    try:
        key = (str(p), p.stat().st_mtime_ns)
    except FileNotFoundError:
        return None
    if key not in _SIDECARS:
        try:
            sc = read_json(p)
        except ValueError:
            if strict:
                raise
            return None
        if not isinstance(sc, dict):
            if strict:
                raise TakError(f"{p} must hold one JSON object")
            return None
        _SIDECARS[key] = sc
    return _SIDECARS[key]


def exports(ws: Workspace, module: str | None = None, strict: bool = False) -> list[dict]:
    """The export layer ROOT's plan lists (entries {name, file}), of this workspace or of the module `module` of the
    run. `strict`: a ROOT.json that is not one JSON object raises (load_sidecar)."""
    w = ModuleWorkspace(ws.top, module) if module else ws
    return [x for x in (load_sidecar(w, ROOT, strict=strict) or {}).get("exports") or [] if isinstance(x, dict)]


def _strs(v) -> list[str]:
    """The texts of a list a plan gives (files, names); none when it is no list."""
    return [x for x in v if isinstance(x, str)] if isinstance(v, list) else []


def _units_of(sc: dict) -> list[dict]:
    """A sidecar's split units as every reader takes them: the entries that are objects with a name. Another entry
    is the plan's own check's to say (plan.units_shape); a reader that met one (who owns a file, the build, `tak who`)
    must still read the units of every other node."""
    us = sc.get("units")
    return [u for u in us if isinstance(u, dict) and isinstance(u.get("id"), str) and u["id"]] \
        if isinstance(us, list) else []


def base_units(sc: dict | None) -> list[str]:
    """ROOT's units marked "base": the shared code (types, errors) a module waits for when its plan names ROOT in
    depends_on or deps."""
    return [u["id"] for u in _units_of(sc or {}) if u.get("base")]


def option_items(ws: Workspace, tree: ModuleTree, node: str) -> list[dict]:
    """The analysis's build-time options (tests.json "options") this node's own code reads: the node whose code
    holds the option's file, else the first node whose code names it (a header no module lists), else ROOT (an
    option is never dropped: inih's INI_CUSTOM_ALLOCATOR is only in #if lines, which CodeWiki's code leaves out). Each becomes a
    runtime setting of the target with the same default, so a test can pick another value."""
    opts = analyze.base.options(ws)
    if not opts:
        return []
    if ws.module:
        mine = set(analyze.base.module_entry(ws).get("paths") or [])
        opts = [o for o in opts if o.get("file") in mine]
    by_file = _file_nodes(tree)
    out = []
    for o in opts:
        n = by_file.get(o["file"])
        if n is None:
            pat = evidence.word(o["name"])
            n = next((by_file.get(component_file(c)) for c, info in sorted(tree.graph.items())
                      if pat.search(info.get("source_code") or "")), ROOT)   # no code names it (only #if lines,
        if n == node:                                                           # which CodeWiki leaves out): ROOT
            out.append(o)
    return out


def _file_nodes(tree: ModuleTree) -> dict[str, str]:
    """source file -> the node whose code holds it (ROOT for code no module covers)."""
    by_file: dict[str, str] = {}
    for c, n in tree.owner.items():
        by_file.setdefault(component_file(c), n)
    for c in tree.root_own:
        by_file.setdefault(component_file(c), ROOT)
    return by_file


# ---------------------------------------------------------------- the files the plans answer for
_CACHE: dict = {}


def _plan_sig(ws: Workspace) -> tuple:
    """What the answers below are computed from: the plan sidecars as they are now (names and times)."""
    d = ws.tak / "plan"
    try:
        return (str(ws.tak), tuple(sorted((e.name, e.stat().st_mtime_ns) for e in d.iterdir()
                                          if e.name.endswith(".json"))))
    except FileNotFoundError:
        return (str(ws.tak), ())


def _cached(ws: Workspace, name: str, make, extra=()):
    key = (name, _plan_sig(ws), extra)
    if key not in _CACHE:
        if len(_CACHE) > 64:
            _CACHE.clear()
        _CACHE[key] = make()
    return _CACHE[key]


def code_files(ws: Workspace, tree: ModuleTree) -> set[str]:
    """Every source file a unit of the plans translates: the files to migrate (the analysis; every file of the tree
    when there is none), minus the ones another step writes (an in-repo generator, its inputs and outputs: the gen
    phase). A grammar file is one of them: a unit takes it like any code file."""
    def make():
        if not tree.migrate:
            return set(tree.files(ROOT)) | set(tree.own_files(ROOT))
        other: set[str] = set()
        for g, ins in gen.generators(ws).items():
            other |= {g, *ins, *(o for outs in ins.values() for o in outs)}
        return set(tree.migrate) - other
    return _cached(ws, "code_files", make)


def outside_tree(ws: Workspace, tree: ModuleTree) -> list[str]:
    """Files to migrate that CodeWiki's code graph has nothing of (a header of macros, a language it does not read):
    ROOT's own code, so a unit translates them too (lua: 20 of its 62 files were in no unit)."""
    def blank(f: str) -> bool:                # an empty file (a package's __init__.py): nothing to translate
        try:
            return not (ws.source / f).read_bytes().strip()
        except OSError:
            return False
    seen = {component_file(c) for c in tree.graph}
    return _cached(ws, "outside_tree", lambda: sorted(f for f in code_files(ws, tree) - seen if not blank(f)))


def file_tokens(ws: Workspace, tree: ModuleTree, files) -> dict[str, int]:
    """source file -> its size in tokens: its code in CodeWiki's graph, else its bytes / 4."""
    files = list(dict.fromkeys(files))
    want = set(files)
    comps = [c for c in tree.graph if component_file(c) in want] if want else []
    out = tree.tokens_by_file(comps)
    for f in files:
        if not out.get(f):
            try:
                out[f] = (ws.source / f).stat().st_size // 4
            except OSError:
                out[f] = 0
    return {f: out[f] for f in files}


def subtree_files(ws: Workspace, tree: ModuleTree, node: str) -> set[str]:
    """The code files of this node's subtree (ROOT: every one)."""
    code = code_files(ws, tree)
    if node == ROOT:
        return set(code)
    fs = set(tree.files(node)) | {component_file(c) for c in tree.own_components(node)}
    return fs & code if tree.migrate else fs


def takeable(ws: Workspace, tree: ModuleTree, node: str) -> set[str]:
    """The code files a unit of this node's plan may name in `sources`: its subtree's, and the files CodeWiki's graph
    has nothing of (they belong to no subtree: any unit may translate one, e.g. with the code that uses it)."""
    return subtree_files(ws, tree, node) | set(outside_tree(ws, tree))


def claims(ws: Workspace, tree: ModuleTree) -> dict[str, list[tuple[str, str]]]:
    """source file -> [(node, unit)] of the units whose `sources` name it."""
    def make():
        out: dict[str, list[tuple[str, str]]] = {}
        for node in tree.nodes:
            for u in (load_sidecar(ws, node) or {}).get("units") or []:
                if isinstance(u, dict) and isinstance(u.get("sources"), list):
                    for f in dict.fromkeys(x for x in u["sources"] if isinstance(x, str)):
                        out.setdefault(f, []).append((node, str(u.get("id"))))
        return out
    return _cached(ws, "claims", make)


def _taken_from(ws: Workspace, tree: ModuleTree, node: str) -> set[str]:
    """Files the units of other plans name in their `sources`: this node's plan no longer answers for them."""
    return {f for f, cs in claims(ws, tree).items() if any(n != node for n, _ in cs)}


def taken_nodes(ws: Workspace, tree: ModuleTree) -> set[str]:
    """Nodes whose every code file the units of an ancestor's plan (done) took over: an upper plan cut its subtree
    another way, so they get no plan and no units."""
    def make():
        cl = claims(ws, tree)
        out: set[str] = set()
        for n in tree.nodes:
            if n == ROOT or n in out:
                continue
            fs = subtree_files(ws, tree, n)
            anc = set()
            p = tree.nodes[n].parent
            while p:
                anc.add(p)
                p = tree.nodes[p].parent
            done = {a for a in anc if ws.is_done("plan", a)}
            if fs and all(any(o in done for o, _ in cl.get(f, ())) for f in fs):
                out |= set(tree.subtree(n))
        return out
    rd = ws.receipt_path("plan", ROOT).parent
    done = tuple(sorted((e.name, e.stat().st_mtime_ns) for e in rd.iterdir())) if rd.is_dir() else ()
    return _cached(ws, "taken_nodes", make, done)


def unit_files(ws: Workspace, tree: ModuleTree, u: Unit) -> list[str]:
    """The source files a unit translates: its `sources`, else its node's (the files no other plan's unit took)."""
    if u.kind != "impl":
        return []
    if u.sources is not None:
        return list(u.sources)
    return list(node_sources(ws, tree, u.node))


def dropped(ws: Workspace, tree: ModuleTree) -> dict[str, dict]:
    """Every plan's "dropped" names -> {"node", "reason"}."""
    out = {}
    for node in tree.nodes:
        d = (load_sidecar(ws, node) or {}).get("dropped")
        for name, why in (d.items() if isinstance(d, dict) else []):
            out[name] = {"node": node, "reason": str(why)}
    return out


def sidecar_files(sc: dict) -> dict[str, list[str]]:
    """unit id -> files, for one sidecar."""
    out: dict[str, list[str]] = {}
    node = sc.get("node")
    if sc.get("units"):
        for u in _units_of(sc):
            out[u["id"]] = _list(u.get("owned_files"))
    elif sc.get("owned_files") and isinstance(node, str):
        out[node] = _list(sc["owned_files"])
    if sc.get("integration_files") and isinstance(node, str):
        out[int_id(node)] = _list(sc["integration_files"])
    return out


def _list(v) -> list:
    """A list a plan gives, as it is (its check says an entry that is no path); none when it is no list."""
    return list(v) if isinstance(v, list) else []


def ownership(ws: Workspace, tree: ModuleTree, strict: bool = True, follow: bool = True):
    """file -> unit id. strict: raise on conflicts; else return (owners, [(file, unit_a, unit_b)]). A file that
    was moved after a plan or the owners book named it (tak/run/moved.py) is its unit's under the path it has now
    too: added to what the books write, after the conflicts are found, and never in the place of a path a book
    writes (so a move makes no conflict). `follow=False`: only what the books write (`tak own` gives a path by
    it: a unit may take a file that moved there from another unit)."""
    owners: dict[str, str] = {}
    conflicts: list = []
    for node in tree.nodes:
        sc = load_sidecar(ws, node)
        if not sc:
            continue
        for uid, files in sidecar_files(sc).items():
            for f in files:
                if f in owners and owners[f] != uid:
                    conflicts.append((f, owners[f], uid))
                owners[f] = uid
    for rec in ownbook.records(ws):
        for f in rec["files"]:
            if f in owners and owners[f] != rec["unit"]:
                conflicts.append((f, owners[f], rec["unit"]))
            owners[f] = rec["unit"]
    if follow and moved.on(ws) and moved.table(ws):
        for f, uid in list(owners.items()):
            for t in moved.now(ws, f):
                owners.setdefault(t, uid)
    if not strict:
        return owners, conflicts
    if conflicts:
        raise TakError("file ownership conflicts:\n  " + "\n  ".join(f"{f}: {a} vs {b}" for f, a, b in conflicts))
    return owners


def uncovered(ws: Workspace, tree: ModuleTree) -> list[str]:
    """Files to migrate that no unit translates once every plan is in (a plan dropped after its tries, a node
    nobody planned): the plan step books them."""
    done: set[str] = set(claims(ws, tree))
    for u in build_units(ws, tree):
        if u.kind == "impl" and u.sources is None:
            done |= set(node_sources(ws, tree, u.node))
    vend = {x for v in analyze.base.vendored_nodes(ws, tree) for x in tree.subtree(v)}
    gone = (skipped_nodes(ws, tree) & vend) | context_nodes(ws, tree)    # a skip of other code (advice) is booked
    done |= {f for n in gone for f in tree.files(n)}
    return sorted(code_files(ws, tree) - done)


def node_components(ws: Workspace, tree: ModuleTree, node: str) -> list[str]:
    """The components a node's plan translates: a leaf's migrated ones, ROOT's own code. [] for a node with no code
    of its own (an internal node, a dependency facade, ROOT when modules cover all the code)."""
    n = tree.nodes[node]
    if node == ROOT:
        comps = tree.own_components(ROOT)
    elif n.is_leaf:
        comps = tree.own_components(node)
    else:
        return []
    gone = _taken_from(ws, tree, node)
    return [c for c in dict.fromkeys(comps) if component_file(c) not in gone]


def node_sources(ws: Workspace, tree: ModuleTree, node: str) -> dict[str, int]:
    """source file -> tokens of the code in it that a node's plan translates (node_components; ROOT: also the files
    CodeWiki's graph has nothing of), minus the files another plan's units took. {} for a node with no code of its
    own."""
    out = tree.tokens_by_file(node_components(ws, tree, node))
    if node == ROOT and (extra := [f for f in outside_tree(ws, tree) if f not in _taken_from(ws, tree, ROOT)]):
        out.update(file_tokens(ws, tree, extra))
    return out


def oversized_units(ws: Workspace, tree: ModuleTree) -> list[tuple[str, str, int]]:
    """(unit, file, tokens): units of one source file over 1.5x leaf_token_budget (the size check lets them be)."""
    cap = ws.config["leaf_token_budget"] * 1.5
    out = []
    for u in build_units(ws, tree):
        if u.kind != "impl":
            continue
        srcs = node_sources(ws, tree, u.node)
        files = [f for f in (u.sources if u.sources is not None else srcs) if f in srcs]
        if len(files) == 1 and srcs[files[0]] > cap:
            out.append((u.id, files[0], srcs[files[0]]))
    return out


def _api(sc: dict | None) -> list[dict]:
    """A sidecar's api entries that the steps after can read: a string source, target and file each (the advice
    `plan.api` names the others)."""
    api = (sc or {}).get("api")
    return [e for e in api if isinstance(e, dict) and all(isinstance(e.get(k), str) and e[k]
                                                          for k in ("source", "target", "file"))] \
        if isinstance(api, list) else []


def api_entries(ws: Workspace, tree: ModuleTree) -> list[dict]:
    """Every node's api entries."""
    return [e for node in tree.nodes for e in _api(load_sidecar(ws, node))]


def context_nodes(ws: Workspace, tree: ModuleTree) -> set[str]:
    """Modules with no code to translate (ModuleTree.has_code: only tests, docs, copied or kept code): never planned,
    no units. The tests stage translates their tests, the gen phase their generators, a native group builds their
    copied code; their doc page is still there to read."""
    return {n for n in tree.nodes if not tree.has_code(n)}


def unplanned_nodes(ws: Workspace, tree: ModuleTree) -> set[str]:
    """Nodes that get no plan: vendored code a parent plan skips, modules with no code to translate, and modules
    whose code an upper plan's units took over."""
    return skipped_nodes(ws, tree) | context_nodes(ws, tree) | taken_nodes(ws, tree)


def skipped_nodes(ws: Workspace, tree: ModuleTree) -> set[str]:
    """Nodes under a `skip` of a parent whose plan is done: never planned, no units."""
    out: set[str] = set()
    for node in tree.nodes:
        sc = load_sidecar(ws, node)
        if sc and isinstance(sc.get("skip"), dict) and ws.is_done("plan", node):
            kids = tree.nodes[node].children           # a plan taken after its tries may name any node
            out |= {x for c in sc["skip"] if c in kids for x in tree.subtree(c)}
    return out


def unit_sizes(ws: Workspace, tree: ModuleTree) -> dict[str, int]:
    """Source tokens per implementation unit (the plan's estimate): the files it translates (`sources`); a node
    whose units do not say: its code plus the code of leaves merged into it, shared evenly among its units. A unit
    that translates no source file (new code) has no size."""
    units = [u for u in build_units(ws, tree) if u.kind == "impl"]
    per_node: dict[str, list[str]] = {}
    by_files: dict[str, int] = {}
    for u in units:
        if u.sources is not None and all(x.sources is not None for x in units if x.node == u.node):
            srcs = node_sources(ws, tree, u.node)
            if mine := [f for f in set(u.sources) if f in srcs]:
                by_files[u.id] = sum(srcs[f] for f in mine)
            continue
        per_node.setdefault(u.node, []).append(u.id)
    # ROOT: its own code when it has some (code no module covers), else the old whole-tree estimate
    tokens = {n: tree.own_tokens(n) if n == ROOT and tree.root_own else tree.token_estimate(n) for n in per_node}
    return {uid: tokens[n] // len(ids) for n, ids in per_node.items() for uid in ids} | by_files


def build_units(ws: Workspace, tree: ModuleTree) -> list[Unit]:
    """All implementation + integration units with a DAG of deps (acyclic: a loop left after the plan's tries is cut
    by file order, cycle_cuts)."""
    return _build(ws, tree)[0]


def file_owners(ws: Workspace) -> dict[str, str] | None:
    """file -> unit of the plan, or None before there is one (then a file of the target counts as placed): no
    docs of the source yet, so no tree, or no unit that owns a file. Any error is an error: this once answered None
    for all of them, and a plan nobody could read was "no plan" to the build and to the books of the target's files."""
    if not (ws.source_docs / "module_tree.json").exists():
        return None
    owner: dict[str, str] = {}
    for u in build_units(ws, moduletree.tree(ws)):
        for f in u.owned_files:
            owner.setdefault(canon(f), u.id)
    return owner or None


def find_unit(ws: Workspace, tree: ModuleTree, uid: str) -> Unit | None:
    """The unit `uid` of the plan, or None."""
    return next((u for u in build_units(ws, tree) if u.id == uid), None)


def cycle_cuts(ws: Workspace, tree: ModuleTree) -> tuple[list[list[str]], list[tuple[str, str]]]:
    """(the loops of the plans' order, as unit ids; the edges tak dropped to cut them)."""
    _, loops, cuts = _build(ws, tree)
    return loops, cuts


def draft_edges(ws: Workspace, tree: ModuleTree) -> dict[str, dict[str, int]]:
    """Which code calls which, between nodes: node -> {a node its code uses: how many uses}, from the source graph
    (CodeWiki's depends_on of the listed code; the code the tree does not list, where it closes no loop) and ROOT's
    own code the modules use. A note for the planner (the hint plan.order) and each unit's `uses` (_build); never a
    wait: a caller needs the signatures, and scaffold wrote them. Empty with hints off."""
    if hints.off(ws):
        return {}
    counts = tree.code_edges()
    edges: dict[str, set[str]] = {n: set(s) for n, s in tree.module_edges().items()}
    for n in tree.root_users:
        edges.setdefault(n, set()).add(ROOT)
    for (a, b), _n in sorted(counts.items(), key=lambda e: (-e[1], e[0])):
        if b not in edges.get(a, ()) and not _reaches(edges, b, a):
            edges.setdefault(a, set()).add(b)
    return {a: {b: counts.get((a, b), len(tree.root_users.get(a, ())) if b == ROOT else 0) for b in sorted(bs)}
            for a, bs in edges.items() if bs}


def sidecar_files_all(sc: dict) -> list[str]:
    """Every target file a sidecar gives a unit, read as the units are built (`sidecar_files`, `_build`): with
    `units`, the node's own `owned_files` is not read."""
    return [f for fs in sidecar_files(sc).values() for f in fs if isinstance(f, str)]


def _tests_of(d: dict) -> list[dict]:
    """A unit's declared tests ({path, name} each), as plan.units_shape lets them through."""
    t = d.get("tests")
    return [{"path": x["path"], "name": x["name"]} for x in t if _test_ok(x)] if isinstance(t, list) else []


def _test_ok(x) -> bool:
    return isinstance(x, dict) and all(isinstance(x.get(k), str) and x[k].strip() for k in ("path", "name"))


def _build(ws: Workspace, tree: ModuleTree):
    units: dict[str, Unit] = {}
    node_units: dict[str, list[str]] = {}
    unit_deps: dict[str, list[str]] = {}
    for node in tree.nodes:
        sc = load_sidecar(ws, node)
        if not sc:
            continue
        if sc.get("units"):
            for u in _units_of(sc):
                srcs = u.get("sources")
                units[u["id"]] = Unit(u["id"], "impl", node, _strs(u.get("owned_files")),
                                      summary=u.get("summary", ""),
                                      sources=list(srcs) if isinstance(srcs, list) else None,
                                      tests=_tests_of(u))
                node_units.setdefault(node, []).append(u["id"])
                if isinstance(u.get("deps"), list):
                    unit_deps[u["id"]] = [d for d in u["deps"] if isinstance(d, str)]
        elif sc.get("owned_files"):
            units[node] = Unit(node, "impl", node, _strs(sc["owned_files"]), tests=_tests_of(sc))
            node_units.setdefault(node, []).append(node)
        if sc.get("integration_files") or node == ROOT:
            iid = int_id(node)
            units[iid] = Unit(iid, "int", node, _strs(sc.get("integration_files")))
    # a unit that took files of another node (an upper plan cut the subtree its own way) stands for that node: a
    # plan that names the node (depends_on, deps) waits for it, and the node's calls in the source graph are its own
    by_file = _file_nodes(tree)
    for f, cs in claims(ws, tree).items():
        n = by_file.get(f)
        for _node, uid in cs:
            if n and n in tree.nodes and uid in units and uid not in node_units.get(n, []):
                node_units.setdefault(n, []).append(uid)
    for rec in ownbook.records(ws):
        if rec["unit"] in units:
            units[rec["unit"]].owned_files = sorted(set(units[rec["unit"]].owned_files) | set(rec["files"]))
    _follow(ws, units)

    # The order between nodes is what the plans write, nothing else: each plan's depends_on (a module that names
    # ROOT waits for ROOT's "base" units only). A call edge of the source graph is no wait: on a C++ repo with a dense
    # call graph, waits on call edges chained 18 of 22 units (1.4 agents at work at once), though each caller only
    # needed signatures the scaffold had already written.
    base = base_units(load_sidecar(ws, ROOT))
    edges: dict[str, set[str]] = {}
    for node in tree.nodes:
        sc = load_sidecar(ws, node)
        if sc:
            edges.setdefault(node, set()).update(d for d in _strs(sc.get("depends_on")) if d in tree.nodes)
    mod_nodes = [n for n in tree.nodes if n != ROOT]
    cid, _ = scc_condense(mod_nodes, edges)
    for node, uids in node_units.items():
        dep_units: set[str] = set()
        for dn in edges.get(node, ()):
            if dn == ROOT:
                dep_units.update(u for u in base if u not in uids)
                continue
            if dn in cid and node in cid and cid[dn] == cid[node]:
                continue   # same SCC: implement concurrently against contracts
            if dn in cid and node in cid and cid[dn] > cid[node]:
                continue   # defensive: never point "forward" in the condensed order
            dep_units.update(u for u in node_units.get(dn, []) if u not in uids)
        for uid in uids:
            if uid in units:
                units[uid].deps = sorted(set(units[uid].deps) | dep_units)
    # Which code calls which (the source graph, draft_edges) is each unit's `uses`: the contracts its implementer
    # codes against. ROOT's own code (a C-ABI or binding layer, a CLI entry point) calls into every module; its
    # "base" units are what the modules call.
    calls = draft_edges(ws, tree)
    for node, uids in node_units.items():
        used: set[str] = set()
        for dn in calls.get(node, ()):
            used.update(base if dn == ROOT else node_units.get(dn, []))
        for uid in uids:
            if uid in units:
                units[uid].uses = sorted((set(units[uid].uses) | used) - set(uids))
    if not hints.off(ws):
        below = {u.id for u in units.values() if u.node != ROOT}
        took = {uid for n, uids in node_units.items() if n != ROOT for uid in uids}   # ROOT units with modules' code
        for uid in node_units.get(ROOT, []):
            if uid not in base and uid not in took:
                units[uid].uses = sorted((set(units[uid].uses) | below | set(base)) - {uid})
    # each unit's own deps: a unit, or a node (all its units; ROOT: its "base" units)
    for uid, ds in unit_deps.items():
        add: set[str] = set()
        for d in ds:
            if d in units:
                add.add(d)
            elif d == ROOT:
                add.update(base)
            elif d in node_units:
                add.update(node_units[d])
        units[uid].deps = sorted((set(units[uid].deps) | add) - {uid})
    # integration units wait for every unit in their subtree (+ child integrators)
    for node in tree.nodes:
        iid = int_id(node)
        if iid not in units:
            continue
        deps: set[str] = set()
        for n in tree.subtree(node):
            if n == node:
                deps.update(node_units.get(n, []))
                continue
            deps.update(node_units.get(n, []))
            if int_id(n) in units:
                deps.add(int_id(n))
        units[iid].deps = sorted(deps - {iid})
    loops, cuts = _cut_cycles(ws, tree, units)
    return list(units.values()), loops, cuts


def _follow(ws: Workspace, units: dict[str, Unit]) -> None:
    """Each unit's files as they are called now. The agent that owns a fix loop owns every file of the target and
    may move one; the plans and the owners book keep the path they were written with. In a C to Java run the agent
    of the test-fix loop moved 18 files of 6 units to another package: the report said "missing file" for each of
    the 18 paths and called the files at their new paths "on no book of tak's", and no unit could be named for an
    error in one of them. A moved file (tak/run/moved.py: read from the target's own history, once this
    workspace's code is written) stands in its unit's list under today's path, in the place of the old one. A path
    some unit holds as written is never taken, nor one already given to a unit before."""
    if not moved.on(ws) or not moved.table(ws):
        return
    taken = {f for u in units.values() for f in u.owned_files}
    for u in units.values():
        u.owned_files = moved.follow(ws, u.owned_files, taken=taken)
        taken.update(u.owned_files)


def _loops(units: dict[str, Unit]) -> list[list[str]]:
    """The strongly connected parts of more than one unit (or a unit waiting for itself), each by name, in the order
    the search of tak/source/tree.py leaves them (scc_condense: no recursion, a large tree has thousands of units)."""
    _, parts = scc_condense(sorted(units), {uid: set(u.deps) for uid, u in units.items()})
    return [p for p in parts if len(p) > 1 or p[0] in units[p[0]].deps]


def _cut_cycles(ws: Workspace, tree: ModuleTree, units: dict[str, Unit]):
    """A loop the plans' order still has after their tries (a unit cannot wait for itself): its units are put in
    file order (the first source file each one translates, then its id) and only the edges from a later unit to an
    earlier one are kept. Returns (the loops, the edges dropped); the plan step books them (tak/phases/build/step_build.py)."""
    loops = _loops(units)
    cuts: list[tuple[str, str]] = []
    for part in loops:
        def key(uid):
            u = units[uid]
            fs = u.sources if u.sources is not None else (list(node_sources(ws, tree, u.node))
                                                           if u.kind == "impl" else [])
            return (min(fs or u.owned_files or ["~"]), uid)
        rank = {uid: i for i, uid in enumerate(sorted(part, key=key))}
        for uid in part:
            keep = [d for d in units[uid].deps if d not in rank or rank[d] < rank[uid]]
            cuts += [(uid, d) for d in units[uid].deps if d not in keep]
            units[uid].deps = keep
    return loops, cuts


def _reaches(edges: dict[str, set[str]], a: str, b: str) -> bool:
    """Whether a path of edges leads from a to b."""
    seen, todo = set(), [a]
    while todo:
        x = todo.pop()
        if x == b:
            return True
        if x not in seen:
            seen.add(x)
            todo.extend(edges.get(x, ()))
    return False


def topo(units: list[Unit]) -> list[Unit]:
    """Deterministic topological order (deps first); iterative, so deep chains are fine."""
    by = {u.id: u for u in units}
    out: list[Unit] = []
    state: dict[str, int] = {}          # 1 = in progress, 2 = done
    for root in sorted(units, key=lambda x: x.id):
        if state.get(root.id) == 2:
            continue
        stack = [(root, iter(sorted(d for d in root.deps if d in by)))]
        state[root.id] = 1
        while stack:
            u, it = stack[-1]
            nxt = next(it, None)
            if nxt is None:
                stack.pop()
                state[u.id] = 2
                out.append(u)
            elif state.get(nxt) == 1:
                path = [x.id for x, _ in stack]
                loop = path[path.index(nxt):] + [nxt]
                nodes = sorted({by[x].node for x in loop})
                raise TakError(f"dependency cycle: {' -> '.join(loop)} (each waits for the next; the plan files: "
                               f"{', '.join(f'.tak/plan/{n}.json' for n in nodes)}: their depends_on, or ROOT's "
                               '"base" units)')
            elif state.get(nxt) != 2:
                state[nxt] = 1
                stack.append((by[nxt], iter(sorted(d for d in by[nxt].deps if d in by))))
    return out


def extra_packages(ws: Workspace) -> set[str]:
    """The names of ROOT's helper packages (`extra_packages` of its plan)."""
    sc = load_sidecar(ws, ROOT) or {}
    return {(c if isinstance(c, str) else c.get("name", "")) for c in extra_list(sc)}
