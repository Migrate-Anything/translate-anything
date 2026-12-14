"""What is checked of a plan, and what the kit does with a plan it takes after its tries.

The plans' model (the sidecar, the units, their order) is tak/units/plan.py; this file is above it and reads it.
`validate_node_plan` is the check of one node's plan (`tak verify plan <node>`), `graph_problems` the part of it that
looks at all the plans together, `crate_name_problems` the check of a module's package manifest once it is written.

Every problem validate_node_plan finds is a named check (tak/core/checks.py). Protocol only where the steps after
cannot read the plan or act on it: the shape, safe paths, every file to migrate in exactly one unit and owned once,
ids that are there, no loop, a skip of a real child, no file another stage writes; the rest is advice. After its
tries a plan is taken when read_plan can read it, and `give_layer_files` gives ROOT's integration unit the layer
files no unit of the plan took.

The checks need the decisions, the grammars, the callers, the layouts, the native groups, the generators and the
delivery contract. They are here, apart from the model, so that a file that only reads the plans does not load all
of those; tak/units/decisions.py is the one of them that calls back (`verify_root` checks ROOT's plan again), and
imports this file inside that function.
"""

from __future__ import annotations

import json
import re
from pathlib import PurePosixPath

import tomllib

from tak.boundary import callers, design, exportlayer, layout, native
from tak.core import checks
from tak.core.paths import under, under_module
from tak.core.util import TakError, slug
from tak.run import delivercontract, trust
from tak.run.ws import Workspace
from tak.source import analyze, moduletree
from tak.source.deps import extra_list
from tak.source.tree import ROOT, ModuleTree
from tak.units import decisions, gen, grammar, ownbook, plan
from tak.units.plan import (
    _api,
    _build,
    _test_ok,
    base_units,
    claims,
    file_tokens,
    load_sidecar,
    node_sources,
    option_items,
    ownership,
    sidecar_files,
    sidecar_files_all,
    takeable,
)
from tak.units.plannames import int_id, item_name, package

PLAN_HEADINGS = ["Overview", "Target files", "Interfaces", "Translation notes"]


ROOT_HEADINGS = ["Architecture", "Layout", "Conventions", "Module mapping"]


def _bad_path(p: str) -> str | None:
    if not isinstance(p, str) or not p:
        return "empty path"
    pp = PurePosixPath(p)
    if pp.is_absolute() or ".." in pp.parts:
        return f"path must be relative inside target/: {p}"
    if p.startswith((".tak", "target/")):
        return f"path must be relative to the target repo root (no 'target/' prefix): {p}"
    return None


def _first_word(s: str) -> str:
    m = re.match(r"\W*(\w+)", s or "")
    return m.group(1) if m else ""


def _option_problems(ws: Workspace, tree: ModuleTree, node: str, sc: dict) -> list[str]:
    names = [o["name"] for o in option_items(ws, tree, node)]
    have = {_first_word(e["source"]) for e in _api(sc)}
    gone = sc.get("dropped") if isinstance(sc.get("dropped"), dict) else {}
    if missing := [n for n in names if n not in have and n not in gone]:
        return [(f"the tests build this code with other values of {missing} (set when the code is built; see the "
                'analysis): give each one a runtime setting with the same default and list it in "api" '
                '({"source": "<the option>", "target": "<the setting, e.g. Options::field>", "file"}), or, if the '
                'target leaves it out on purpose, say why in "dropped": {"<the option>": "<why>"}')]
    return []


def _dropped_problems(ws: Workspace, tree: ModuleTree, node: str, sc: dict) -> list[str]:
    """Each name the plan leaves out on purpose ("dropped") is a name of the source and has a reason: advice."""
    gone = sc.get("dropped", {})
    if not isinstance(gone, dict):
        return []                                        # plan.shape says so
    known = source_words(ws, tree) | {o["name"] for o in analyze.base.options(ws)}
    return _named(ws, node, "plan.dropped",
                  [f'dropped: {k!r} needs a reason' if k in known else f"dropped: {k!r} is not in the source code"
                   for k, why in gone.items() if k not in known or not str(why or "").strip()])


def _delivery_problems(ws: Workspace, sc: dict) -> list[str]:
    """Files the plan writes that the delivery contract deletes (tak/run/delivercontract.py): the delivered repo
    would lose them and its build would break, after the whole run was paid for."""
    files = [f for fs in sidecar_files(sc).values() for f in fs]
    files += [g["target"] for g in sc.get("grammars") or [] if isinstance(g, dict) and isinstance(g.get("target"), str)]
    files += [x["file"] for x in sc.get("exports") or [] if isinstance(x, dict) and isinstance(x.get("file"), str)]
    if not (hit := delivercontract.deleted(ws, sorted(set(files)))):
        return []
    return [f"{len(hit)} files of this plan match a `delete` pattern of the delivery contract "
            f"({delivercontract.contract_path(ws)}), so the delivered repo would lose them and its build would break: "
            + ", ".join(f"`{f}` ({p})" for f, p in hit[:15])
            + ". Give them another name or ending, or put that code in another file (a grammar the contract deletes "
              "is translated as code instead, with no generator)"]


def _stage_problems(ws: Workspace, node: str, sc: dict) -> list[str]:
    """Files the plan writes that another stage of the run writes first: a generator's crate (the gen phase), a native
    group's crate. Two agents would write the same file, the second over the first, and the work is paid twice."""
    files = sorted({f for fs in sidecar_files(sc).values() for f in fs})
    dirs = {}
    for mod, kind in ((gen, "the gen phase's generator"), (native, "the native group")):
        for uid in mod.units(ws):
            dirs[str(mod.crate_dir(ws, uid).relative_to(ws.top.target))] = f"{kind} `{uid}`"
    return [f"`{f}` is in the package of {owner}, which writes it before the plan: leave it out" for f in files
            if (owner := next((w for d, w in dirs.items() if under(f, d)), None))]


def read_plan(ws: Workspace, tree: ModuleTree, node: str) -> dict:
    """One node's plan as the steps after it read it (build_units, ownership, scaffold): its sidecar loads and is this
    node's, each unit has an id and a list of files, every file is a relative path inside the target, and no file of
    it is another unit's. Raises when they could not (tak/run/trust.py): a plan taken after its tries holds only
    advice, never a path scaffold must not write."""
    sc = load_sidecar(ws, node, strict=True)
    if sc is None:
        raise TakError(f"no plan sidecar {ws.plan_json(node)}")
    if sc.get("node") != node:
        raise TakError(f"the sidecar is not {node}'s (\"node\": {sc.get('node')!r})")
    for key in ("owned_files", "integration_files"):
        if not isinstance(sc.get(key, []), list):
            raise TakError(f'"{key}" is not a list')
    if not isinstance(sc.get("units", []) or [], list):
        raise TakError('"units" is not a list')
    for u in sc.get("units") or []:
        if not isinstance(u, dict) or not isinstance(u.get("id"), str) or not isinstance(u.get("owned_files"), list):
            raise TakError(f"a unit with no id or no owned_files: {str(u)[:200]}")
    if bad := _path_problems(sc):
        raise TakError("files outside the target: " + "; ".join(bad[:5]))
    mine = sidecar_files(sc)
    if not isinstance(sc.get("depends_on", []), list):
        raise TakError('"depends_on" is not a list')
    _, conflicts = ownership(ws, tree, strict=False)
    if clash := [c for c in conflicts if c[1] in mine or c[2] in mine]:
        raise TakError("files another unit owns too: " + ", ".join(f"{f} ({a} vs {b})" for f, a, b in clash[:5]))
    return sc


def _named(ws: Workspace, node: str, check: str, texts: list[str]) -> list:
    """Each text as an error of a named check: a lint check's are advice (kept for the receipt), never errors."""
    return [x for t in texts if (x := checks.fail(ws, check, node, t, unit=node)) is not None]


def validate_node_plan(ws: Workspace, tree: ModuleTree, node: str) -> list[str]:
    """One node's plan. Every problem is a named check (tak/core/checks.py). Protocol only where the steps after it
    cannot read the plan or act on it (read_plan, build_units, scaffold, ownership): its files and their shape, safe
    paths, every file to migrate in exactly one unit and owned once, ids that are there, no loop in the order, a
    skip of a real child, no file another stage writes, a dependency facade that writes a file of its own; and the
    user's word (std_only: no extra package). The rest (headings, sizes, places, the api map, the drafts' rules) is
    advice."""
    errs: list[str] = []
    md = ws.plan_md(node)
    headings = ROOT_HEADINGS if node == ROOT else PLAN_HEADINGS
    if not md.exists() or not md.read_text(errors="replace").strip():
        errs += _named(ws, node, "plan.md", [f"missing or empty plan: {md}"])
    else:
        text = md.read_text(errors="replace")
        errs += _named(ws, node, "plan.headings",
                       ([f"plan {md.name} is short ({md.stat().st_size} bytes)"] if md.stat().st_size < 200 else [])
                       + [f"plan {md.name} lacks heading '## {h}'" for h in headings
                          if not re.search(rf"(?mi)^#+\s*{re.escape(h)}\b", text)])
    try:
        sc = load_sidecar(ws, node, strict=True)
    except (ValueError, TakError) as e:        # a broken file is the planner's to fix, not a crash of `tak next`
        return [*errs, *_named(ws, node, "plan.shape", [f"sidecar {ws.plan_json(node)} is not one JSON object: {getattr(e, 'why', e)}"])]
    if sc is None:
        return [*errs, *_named(ws, node, "plan.shape", [f"missing sidecar {ws.plan_json(node)}"])]
    shape = _named(ws, node, "plan.shape", _shape_problems(node, sc))
    shape += _named(ws, node, "plan.units_shape", _unit_shape_problems(tree, node, sc))
    if shape:                                  # the checks below read these shapes
        return errs + shape
    errs += _named(ws, node, "plan.paths", _path_problems(sc))
    n = tree.nodes[node]
    errs += _skip_problems(ws, tree, node, sc)
    errs += _named(ws, node, "plan.api", _api_problems(ws, tree, sc))
    if node != ROOT:
        errs += _named(ws, node, "plan.place", _place_problems(ws, tree, node, sc))
    if node != ROOT and n.is_leaf and not (sc.get("owned_files") or sc.get("units")) \
            and not plan.subtree_files(ws, tree, node):            # a dependency facade: no source file of its own
        errs += _named(ws, node, "plan.leaf_files",
                       [("this leaf has no source file of its own (a dependency facade): list the files it writes "
                         "in owned_files or units. Its contract is written only by its own units: a facade whose "
                         "items another node's file should hold has no writer (that unit is never given this "
                         "contract), so give the facade a file of its own, which that code then calls")])
    errs += _named(ws, node, "plan.size", _size_problems(ws, tree, node, sc))
    errs += _named(ws, node, "plan.options", _option_problems(ws, tree, node, sc))
    errs += _dropped_problems(ws, tree, node, sc)
    errs += grammar.plan_problems(ws, tree, node, sc)
    errs += _named(ws, node, "plan.delivery", _delivery_problems(ws, sc))
    errs += _named(ws, node, "plan.stage_owned", _stage_problems(ws, node, sc))
    # program-wide decisions: ROOT answers, the others name theirs
    errs += decisions.root_problems(ws, sc) if node == ROOT else decisions.used_problems(ws, node, sc)
    if node != ROOT and ROOT in (sc.get("depends_on") or []) and ws.is_done("plan", ROOT) \
            and not base_units(load_sidecar(ws, ROOT)):           # (ROOT re-planning: its own check speaks)
        errs += _named(ws, node, "plan.root_dep",
                       [(f"depends_on names ROOT, but ROOT's plan ({ws.plan_json(ROOT)}) has no \"base\" unit, so "
                        f"it waits for nothing: write against ROOT's contract ({ws.contract_md(ROOT)})")])
    if (sc.get("owned_files") or sc.get("units")) and not ws.contract_md(node).exists():
        errs += _named(ws, node, "plan.contract", [f"missing contract {ws.contract_md(node)}"])
    if node == ROOT and not sc.get("integration_files"):
        errs += _named(ws, node, "plan.root_wiring",
                       [("ROOT owns no integration_files: the workspace-level wiring (manifests, the package "
                         "roots' module declarations) is usually ROOT's")])
    if node == ROOT and (ec := _extra_packages(sc)) and ws.top.config.get("std_only"):   # the user's word: it fails
        errs += _named(ws, node, "std_only",                                                # the plan
                       [f"this run allows no package (std_only): extra_packages should be empty, not {ec}"])
    if node == ROOT and (ws.module or (cs := callers.callers(ws))):   # a module, a kept suite calling it, a public API
        errs += _named(ws, node, "plan.exports", exportlayer.advice(ws, sc, None if ws.module else cs))
        errs += _named(ws, node, "plan.layer_owned", layer_owned_problems(ws, set(sidecar_files_all(sc))))
        errs += _named(ws, node, "layout.owned", layout.owned_problems(ws, set(sidecar_files_all(sc))))
    if node == ROOT and ws.module:
        errs += _named(ws, node, "plan.package_shape", package_problems(ws, sc))
        errs += _named(ws, node, "plan.package_dir", crate_dir_problems(ws, sc))
    if node == ROOT:
        errs += _named(ws, node, "plan.owners_book", ownbook.problems(ws))
    errs += graph_problems_of(ws, tree, node, sc)
    return errs


def _extra_packages(sc: dict) -> list:
    """ROOT's extra_packages when its shape is right, else []."""
    ec = extra_list(sc)
    ok = isinstance(ec, list) and all(isinstance(c, str) or (isinstance(c, dict) and c.get("name")) for c in ec)
    return ec if ok else []


def _shape_problems(node: str, sc: dict) -> list[str]:
    """The shape the steps after read: the node's name, a string place, lists where lists are read, maps where maps
    are read."""
    errs = []
    if sc.get("node") != node:
        errs.append(f"sidecar 'node' must be '{node}'")
    if not isinstance(sc.get("target_module", ""), str):
        errs.append("target_module must be a string")
    errs += [f"{k} must be a list" for k in ("owned_files", "integration_files", "depends_on", "api")
             if k in sc and not isinstance(sc[k], list)]
    errs += [f"{k} must map a name to a reason" for k in ("skip", "dropped")
             if k in sc and not isinstance(sc[k], dict)]
    if node == ROOT and sc.get("extra_packages") and not _extra_packages(sc):
        errs.append('extra_packages must be a list of package names (or {"name", "version"})')
    return errs


def _path_problems(sc: dict) -> list[str]:
    """Every file of the plan is a relative path inside the target: scaffold writes there."""
    return [f"{uid}: {e}" for uid, files in sidecar_files(sc).items() for f in files if (e := _bad_path(f))]


def _unit_shape_problems(tree: ModuleTree, node: str, sc: dict) -> list[str]:
    errs = []
    units = sc.get("units", []) or []
    if not isinstance(units, list):
        return ['"units" must be a list']
    for u in units:
        if not isinstance(u, dict):
            errs.append(f"a unit must be an object: {str(u)[:100]}")
            continue
        uid = u.get("id")
        if not isinstance(uid, str) or not uid.startswith(f"{node}__"):
            errs.append(f"split unit id must start with '{node}__': {uid}")
        elif uid in tree.nodes:
            errs.append(f"split unit id {uid} is the name of a node (a node in deps means all its units): rename it")
        if not u.get("owned_files") or not isinstance(u.get("owned_files"), list):
            errs.append(f"split unit {uid} owns no files")
        for key in ("sources", "deps", "owned_files"):
            if key in u and not (isinstance(u[key], list) and all(isinstance(x, str) for x in u[key])):
                errs.append(f"split unit {uid}: {key!r} must be a list of strings")
        if u.get("base") and node != ROOT:
            errs.append(f'split unit {uid}: only ROOT\'s units may be "base" (a module\'s units are ordered '
                        'by "deps")')
        errs += _tests_shape(u, f"split unit {uid}")
    errs += _tests_shape(sc, "the node")
    ids = [u.get("id") for u in units if isinstance(u, dict)]
    if twice := sorted({i for i in ids if ids.count(i) > 1 and isinstance(i, str)}):
        errs.append(f"unit ids used twice: {twice}")
    # When a node declares units, require files on those units rather than on the node.
    if units and isinstance(sc.get("owned_files"), list):
        in_units = {f for u in units if isinstance(u, dict) for f in u.get("owned_files") or [] if isinstance(f, str)}
        if lone := [f for f in sc["owned_files"] if isinstance(f, str) and f not in in_units]:
            errs.append(f"the node has \"units\", so its own \"owned_files\" is not read and no unit writes "
                        f"{lone[:10]}: put each file in a unit's \"owned_files\" (a unit of its own when it calls "
                        "the others' code), or in \"integration_files\"")
    return errs


def _tests_shape(d: dict, who: str) -> list[str]:
    """`tests`: the target tests that show the unit works, [{"path": <file of the target>, "name": <test name as the
    recipe's test reader gives it>}] (tak runs them with the recipe's run_one: tak/phases/build/verify.py)."""
    if "tests" not in d:
        return []
    t = d["tests"]
    if not isinstance(t, list) or not all(_test_ok(x) for x in t):
        return [(f'{who}: "tests" must be a list of {{"path", "name"}} (a target test file and a test name as the '
                 "recipe's test reader gives it)")]
    return []


def graph_problems_of(ws: Workspace, tree: ModuleTree, node: str, sc: dict) -> list:
    """The plan's part of the whole order and file split, on the plans that are there now: its sources (every file
    to migrate in exactly one unit), its ids in deps and depends_on, the loops through its units."""
    errs = _named(ws, node, "plan.sources", _sources_problems(ws, tree, node, sc))
    errs += _named(ws, node, "plan.owned_once", _owned_twice(ws, tree, node, sc))
    units, loops, _ = _build(ws, tree)
    ids = {u.id for u in units}
    bad = [d for d in sc.get("depends_on") or [] if isinstance(d, str) and d not in tree.nodes and d not in ids]
    for u in sc.get("units") or []:
        bad += [f"{u.get('id')} -> {d}" for d in u.get("deps") or []
                if isinstance(d, str) and d not in tree.nodes and d not in ids]
    if bad:
        errs += _named(ws, node, "plan.deps", [f"deps that are no node and no unit of a plan: {bad[:10]}"])
    mine = {u.id for u in units if u.node == node}
    by = {u.id: u for u in units}
    for part in loops:
        if mine & set(part):
            errs += _named(ws, node, "plan.cycle", [
                f"these units wait for each other in a loop: {', '.join(part[:12])}"
                f"{' …' if len(part) > 12 else ''} (their plans: "
                + ", ".join(sorted({f".tak/plan/{slug(by[x].node)}.json" for x in part}))
                + "; the order is what the plans write: depends_on and each unit's deps): "
                  "drop a wait (deps or depends_on)"])
    return errs


def _place(sc: dict | None) -> str:
    return str((sc or {}).get("target_module") or "").rstrip("/")


def _place_problems(ws: Workspace, tree: ModuleTree, node: str, sc: dict) -> list[str]:
    """Advice: a node's files are under its target_module, and that is under its parent's (when the parent is no
    ROOT and names one). The node picks its own place (ROOT.md's "Module mapping" says where each top-level module
    goes); two plans that take one file meet in _owned_twice."""
    mod_dir = ws.profile.target.module_dir
    tm, out = _place(sc), []
    parent = tree.nodes[node].parent
    if tm and parent and parent != ROOT and (ptm := _place(load_sidecar(ws, parent))) \
            and not under_module(tm, ptm, mod_dir):
        out.append(f"target_module {tm} is not under the parent {parent}'s target_module {ptm}")
    if tm:
        out += [f"{uid}: {f} is outside target_module {tm}" for uid, files in sidecar_files(sc).items()
                for f in files if not under_module(f, tm, mod_dir)]
    return out


def _owned_twice(ws: Workspace, tree: ModuleTree, node: str, sc: dict) -> list[str]:
    """A file two units own, charged to one plan: the one that wrote it outside its own target_module while the other
    has it inside; when both are inside (or both outside), the plan other than ROOT's (ROOT is planned first), else the
    node whose name sorts last, so two sibling plans written at once never both move. A node below with no source file
    of its own (a dependency facade) is never the one charged against a unit of a node above it other than that
    node's wiring (integration_files): no upper plan can take it by `sources` (taken_nodes) and it must write its own
    files (plan.leaf_files), so only the upper plan can give the file up. Checked on every plan when all are in
    (tak/phases/build/step_build.py _plan_graph), so a plan that passed first is sent back too."""
    mod_dir = ws.profile.target.module_dir
    mine = set(sidecar_files(sc))
    tm = _place(sc)
    unit_node: dict[str, tuple[str, str]] = {}
    for other in tree.nodes:
        osc = load_sidecar(ws, other)
        if osc and osc.get("node"):
            for uid in sidecar_files(osc):
                unit_node[uid] = (other, _place(osc))

    def no_code_below(low: str, high: str, high_unit: str) -> bool:
        """`low` is a node under `high` with no source file of its own, and `high_unit` is no wiring of `high`."""
        return (low in tree.nodes and high in tree.nodes and low != high and low in tree.subtree(high)
                and high_unit != int_id(high) and not plan.subtree_files(ws, tree, low))
    _, conflicts = ownership(ws, tree, strict=False)
    out = []
    for f, a, b in conflicts:
        if a not in mine and b not in mine:
            continue
        muid, ouid = (a, b) if a in mine else (b, a)
        onode, otm = unit_node.get(ouid, ("", ""))
        # The planner of the dependency facades' parent may write one unit per facade file. Each facade's plan then
        # fails owned_once on all its tries (its name sorts after its parent's) while plan.leaf_files tells it to
        # keep a file of its own, and every facade is dropped. The upper plan gives the file up.
        if no_code_below(onode, node, muid):
            out.append(f"file ownership conflict: {f} claimed by {a} and {b}")
            continue
        if no_code_below(node, onode, ouid):
            continue
        mine_ok = node == ROOT or not tm or under_module(f, tm, mod_dir)
        other_ok = onode == ROOT or not otm or under_module(f, otm, mod_dir)
        if onode == node or (other_ok and not mine_ok) or (
                mine_ok == other_ok and (onode == ROOT or node != ROOT and node > onode)):
            out.append(f"file ownership conflict: {f} claimed by {a} and {b}")
    return out


def graph_problems(ws: Workspace, tree: ModuleTree, nodes) -> dict[str, list]:
    """node -> its graph_problems_of, for each of these nodes that has a plan and problems."""
    out = {}
    for n in nodes:
        sc = load_sidecar(ws, n)
        if sc and (e := graph_problems_of(ws, tree, n, sc)):
            out[n] = e
    return out


def _sources_problems(ws: Workspace, tree: ModuleTree, node: str, sc: dict) -> list[str]:
    """Every file to migrate is in exactly one unit: a unit's `sources` are code files of this node's subtree (ROOT:
    of the repo), named by no other unit; each file of this node that no other plan took (node_sources) is in one of
    its units (a node with no split: its owned_files take them all)."""
    units = [u for u in sc.get("units") or [] if isinstance(u, dict)]
    own = node_sources(ws, tree, node)
    what = "ROOT's own code" if node == ROOT else "this node's code"
    if not units:
        if own and not sc.get("owned_files"):
            return [(f"{what} has {len(own)} source files no unit translates ({sorted(own)[:8]}"
                    f"{' …' if len(own) > 8 else ''}): give the node owned_files or units (each with its 'sources')")]
        return []
    allowed = takeable(ws, tree, node)
    cl = claims(ws, tree)
    errs, takers = [], {}
    for u in units:
        uid, us = u.get("id"), u.get("sources")
        if not isinstance(us, list):
            if own or node != ROOT and not tree.nodes[node].is_leaf:
                errs.append(f"split unit {uid} has no 'sources': list the source files it translates ([] when it "
                            "translates none, such as an export layer)")
            continue
        if bad := [f for f in us if f not in allowed]:
            errs.append(f"split unit {uid}: 'sources' that are not code files to migrate of "
                        f"{'the repo' if node == ROOT else 'this node, the modules below it or no module'}: {bad[:5]}"
                        f"{' ...' if len(bad) > 5 else ''}")
        for f in dict.fromkeys(us):
            takers.setdefault(f, []).append(uid)
    if twice := {f: us for f, us in takers.items() if len(us) > 1}:
        errs.append("source files in more than one unit's 'sources' (each file goes to one unit): " +
                    "; ".join(f"{f} ({', '.join(us)})" for f, us in list(twice.items())[:10]))
    elsewhere = {f: [u for n, u in cl.get(f, ()) if n != node] for f in takers}
    if other := {f: us for f, us in elsewhere.items() if us}:
        errs.append("source files another plan's unit translates too (each file goes to one unit): " +
                    "; ".join(f"{f} ({', '.join(us)})" for f, us in list(other.items())[:10]))
    if left := [f for f in own if f not in takers]:
        errs.append(f"source files no unit translates ({len(left)}): {left[:10]}{' ...' if len(left) > 10 else ''}"
                    ": put each in the 'sources' of one unit")
    return errs


def _size_problems(ws: Workspace, tree: ModuleTree, node: str, sc: dict) -> list[str]:
    """Advice: a unit is at most 1.5x leaf_token_budget of source, measured from the files it says it translates
    (`sources`). A unit of one file may be bigger (a file cannot be split by files; REPORT.md lists it)."""
    budget = ws.config["leaf_token_budget"]
    cap = budget * 1.5
    units = [u for u in sc.get("units") or [] if isinstance(u, dict)]
    srcs = node_sources(ws, tree, node)
    what = "ROOT's own code" if node == ROOT else "leaf"
    if not units:
        if not srcs:                                 # no code of its own: a dependency facade's estimate
            est = tree.token_estimate(node) if node != ROOT and tree.nodes[node].is_leaf else 0
            return [f"leaf is ~{est} tokens of source (> 1.5x budget {budget}); split it via 'units'"] \
                if est > cap else []
        est = sum(srcs.values())
        if est > cap and len(srcs) > 1:
            return [(f"{what} is ~{est} tokens of source in {len(srcs)} files (> 1.5x budget {budget}): split it "
                     "via 'units', each with the 'sources' it translates (the brief lists the files and their size)")]
        return []
    errs = []
    for u in units:
        us = [f for f in dict.fromkeys(u.get("sources") or []) if isinstance(f, str)]
        size = file_tokens(ws, tree, us)
        est = sum(size.values())
        if est > cap and len(us) > 1:
            errs.append(f"split unit {u.get('id')} is ~{est} tokens of source in {len(us)} files (> 1.5x budget "
                        f"{budget}): give some of its files to other units")
    return errs


def _skip_problems(ws: Workspace, tree: ModuleTree, node: str, sc: dict) -> list[str]:
    """`skip` may only drop vendored children (the analysis's answer) that no kept code of the project uses."""
    sk = sc.get("skip")
    if sk is None:
        return []
    if not isinstance(sk, dict):
        return []                                        # plan.shape says so
    vend = analyze.base.vendored_nodes(ws, tree)
    kids = tree.nodes[node].children
    if bad := _named(ws, node, "plan.skip", [f"skip: {c} is not a child of {node}" for c in sk if c not in kids]):
        return bad                                       # it would drop a subtree this plan does not hold
    form = [f"skip: {c} needs a reason" for c, why in sk.items() if not str(why or "").strip()]
    form += [f"skip: {c} is not vendored code (no `vendored` role in analyze/roles.json); plan it (its files are "
             "booked as no unit's)" for c in sk if c not in vend]
    if form:
        return _named(ws, node, "plan.skip_form", form)
    errs: list[str] = []
    gone = {x for c in sk for x in tree.subtree(c)}
    vend_all = {x for v in vend for x in tree.subtree(v)}
    uses = tree.module_edges()
    for a, b in tree.code_edges():
        uses.setdefault(a, set()).add(b)
    for a, bs in sorted(uses.items()):
        if a in gone or a in vend_all or not (used := sorted(gone & bs)):
            continue
        files = tree.files(a)
        if files and all(analyze.base.is_test(ws, f) for f in files):
            continue                     # a test module may use a bundled test framework
        errs.append(f"skip: {a} uses {', '.join(used)}; translate it, or name the copy in analyze/libraries.json "
                    "with \"vendored\" (its path) so a package of the target replaces it")
    return _named(ws, node, "plan.skip_used", errs)


_SOURCE_WORDS: dict = {}


def source_words(ws: Workspace, tree: ModuleTree) -> set[str]:
    """Every word in the source's migrated files: an api entry or a library gap must name something the source has."""
    key = str(ws.tak)                          # one per module of a split repo: each has its own code
    if key not in _SOURCE_WORDS:
        words: set[str] = set()
        for f in sorted(set(tree.files(ROOT)) | set(tree.own_files(ROOT))):   # ROOT's own code too (no CodeWiki module)
            p = ws.source / f
            if p.is_file():
                words |= set(re.findall(r"\w+", p.read_text(errors="replace")))
        _SOURCE_WORDS[key] = words
    return _SOURCE_WORDS[key]


def _api_problems(ws: Workspace, tree: ModuleTree, sc: dict) -> list[str]:
    """A node with code lists its public items in `api`, each defined in one of its own implementation files."""
    impl = {f for uid, fs in sidecar_files(sc).items() if uid != int_id(sc.get("node", "")) for f in fs}
    if "api" not in sc:
        return ['"api" missing: list the public items this node translates (it may be empty)'] if impl else []
    api = sc["api"]
    if not isinstance(api, list):
        return []                                        # plan.shape says so
    errs = []
    for i, e in enumerate(api):
        if not isinstance(e, dict) or not all(isinstance(e.get(k), str) and e[k] for k in ("source", "target", "file")):
            errs.append(f'api[{i}] needs "source", "target" and "file"')
            continue
        if e["file"] not in impl:
            errs.append(f"api[{i}] ({e['target']}): {e['file']} is not one of this node's implementation files")
        if not item_name(e["target"]):
            errs.append(f"api[{i}]: target {e['target']!r} names no item")
        elif re.search(r"[\s()\[\]]", e["target"]):
            errs.append(f"api[{i}]: target {e['target']!r} is not an item path (Type, Type::method, a function or a "
                        "constant: tak checks the file defines its last name); a source method that becomes a trait "
                        "implementation or a derive (equals, toString, hashCode, __eq__, operator==) maps to its "
                        "type")
        if (w := item_name(e["source"])) and w not in source_words(ws, tree):
            errs.append(f"api[{i}]: {e['source']!r} is not in the source code")
    return errs


def package_problems(ws: Workspace, sc: dict) -> list[str]:
    """ROOT's `package` of a module (protocol: the mixed build reads it): a folder of the target repo and a name, in
    no folder of a module done before."""
    if "package" not in sc:
        return []
    p = sc["package"]
    d = p.get("dir") if isinstance(p, dict) else None
    if not isinstance(p, dict) or not isinstance(d, str) or not d.strip("/ ") or not isinstance(p.get("name"), str) \
            or not p["name"].strip():
        return ['"package" must be {"dir": "<folder of the target repo>", "name": "<the package\'s name>"}']
    d = d.strip().strip("/")
    if d.startswith(("/", "..", ".tak")) or "/../" in f"/{d}/":
        return [f'"package" dir {d!r} must be a folder inside the target repo']
    taken = {package(ws, o)["dir"]: o for o in ws.modules_done if o != ws.module}
    if clash := [o for t, o in taken.items() if under(t, d) or under(d, t)]:
        return [f'"package" dir {d!r} is the folder of module {clash[0]}, done before: pick a folder of its own']
    return []


def crate_dir_problems(ws: Workspace, sc: dict) -> list[str]:
    """Advice: a module's package manifest is one of ROOT's integration files, in the package's folder (the target
    profile's manifest name is a hint: a package with another manifest is fine)."""
    man = ws.profile.target.manifest
    p = sc.get("package") if isinstance(sc.get("package"), dict) and not package_problems(ws, sc) else None
    d = (p["dir"].strip().strip("/") if p else ws.module)
    want = f"{d}/{man}"
    if man and want not in (sc.get("integration_files") or []):
        return [(f"this module's {ws.profile.target.pkg_word or 'package'} is in the folder `{d}/` of the target repo "
                 f"(tak builds, checks and links it there): list its manifest (`{want}` by the profile's hint) in "
                 "ROOT's integration_files")]
    return []


def _dotted(data: dict, key: str):
    for k in key.split("."):
        if not isinstance(data, dict):
            return None
        data = data.get(k)
    return data


def crate_name_problems(ws: Workspace) -> list[str]:
    """Advice: the module's manifest names its package (and library) as ROOT's `package` says, the name tak links
    (the target profile's manifest_names: the keys of the manifest, .toml or .json, that hold the name)."""
    t = ws.profile.target
    man = t.manifest
    if not man or not ws.module or not t.manifest_names or not man.endswith((".toml", ".json")):
        return []
    pk = package(ws)
    p = ws.target / pk["dir"] / man
    if not p.exists():
        return [(f"no {p}: this module's {t.pkg_word or 'package'} is `{pk['name']}`, in the folder `{pk['dir']}/` "
                 "of the target repo (ROOT's plan: \"package\")")]
    try:
        if man.endswith(".toml"):
            data = tomllib.loads(p.read_text())
        else:
            data = json.loads(p.read_text())
    except Exception as e:  # noqa: BLE001 - tomllib and json each have their own error
        return [f"{p} does not parse: {e}"]

    crate = t.fold(pk["name"])
    names = [n for k in t.manifest_names if isinstance(n := _dotted(data, k), str) and n]
    if bad := [n for n in names if t.fold(n) != crate]:
        return [(f"{p} names the {t.pkg_word or 'package'} {bad}: ROOT's plan says `{pk['name']}` (tak links the "
                 f"library as `{crate}`); change one of them")]
    return []


def give_layer_files(ws: Workspace) -> list[str]:
    """ROOT's plan taken after its tries with layer files no unit owns: the kit gives them to ROOT's integration unit
    (it waits for every unit of the tree, so the code the layer calls is there), in `.tak/owners`, and says so in
    the warnings book. Returns the files given."""
    sc = load_sidecar(ws, ROOT) or {}
    miss = unowned_layer_files(ws, set(sidecar_files_all(sc)))
    if not miss:
        return []
    uid = ownbook.give_files(ws, miss)
    trust.record(ws, "plan", ROOT, [f"no unit of ROOT's plan owns {len(miss)} layer files: {miss[:10]}"],
                 next=f"the kit gives them to {uid}, which runs after every unit", kind="plan.layer_owned")
    return miss


def unowned_layer_files(ws: Workspace, owned: set[str]) -> list[str]:
    """The layer files the boundary-designer named that no unit owns (the plan's files, then `.tak/owners`)."""
    extra = ownbook.by_file(ws)
    return [f for f in design.layer_files(ws) if f not in owned and f not in extra]


def layer_owned_problems(ws: Workspace, owned: set[str]) -> list[str]:
    """Protocol of ROOT's plan (`plan.layer_owned`): each layer file the boundary-designer named
    is a unit's, so someone writes it; else the kept suites that call through it never run."""
    if miss := unowned_layer_files(ws, owned):
        return [(f"no unit owns {len(miss)} layer files the boundary-designer named ({design.answer_path(ws)}): "
                 f"{miss[:10]}; give them to a unit (ROOT's own code, usually: its owned_files, integration_files, "
                 "or a unit of its own that runs after the code they call)")]
    return []


# ---------------------------------------------------------------- the check of ROOT's answer to the decisions sent back
def verify_root(ws: Workspace) -> dict:
    """ROOT planned again on the decisions the reviewer sent back: its plan passes, and each decision sent back is
    changed or says why it stands."""
    st = ws.state.get("decide") or {}
    errs = validate_node_plan(ws, moduletree.tree(ws), ROOT)
    now_ = decisions.by_id(ws)
    for i, why in (st.get("open") or {}).items():
        old, new = (st.get("before") or {}).get(i) or {}, now_.get(i)
        if new is None:
            errs.append(f"decisions[{i}]: gone; answer it again")
        elif (new.get("answer") or "").strip() == (old.get("answer") or "").strip() and \
                not ((new.get("kept_because") or "").strip() and new.get("kept_because") != old.get("kept_because")):
            errs.append(f"decisions[{i}] was sent back ({why[0][:200]}): change the answer, or say why it stands in "
                        '"kept_because" (new words for this report)')
    return ws.write_receipt(decisions.PHASE, ROOT, not errs, {"errors": errs})


def verify_decide(ws: Workspace, uid: str) -> dict:
    """ROOT's unit, else a failed receipt: no such unit (the review's unit, REVIEW, is verify_review, a row of its
    own in tak/phases/table.py)."""
    if uid == ROOT:
        return verify_root(ws)
    return ws.write_receipt(decisions.PHASE, uid, False,
                            {"errors": [f"no unit {uid} in the phase decide ({decisions.REVIEW}, {ROOT})"]})
