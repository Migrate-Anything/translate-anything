"""The planner's brief for one node of the tree, with the notes only the plan uses (exports, facade, layout,
generators, native code)."""

from __future__ import annotations

import json

from tak.boundary import callers, design, layout, native
from tak.boundary.exportlayer import facade_headers, shown
from tak.boundary.publicapi import SHOWN
from tak.core.util import TakError
from tak.phases.common.briefing import (
    CONTRACT_RULE,
    _common,
    _facade,
    _idiom,
    _module_options,
    _pair_prompt,
    _paths,
)
from tak.run import hints
from tak.run import hints as H
from tak.run.ws import Workspace
from tak.source import analyze, deps
from tak.source.tree import ROOT
from tak.units import decisions, gen, grammar, plan
from tak.units.plan import (
    context_nodes,
    draft_edges,
    load_sidecar,
    node_sources,
    option_items,
    outside_tree,
    taken_nodes,
)


def _via(ws: Workspace, e: dict) -> str:
    """How a caller reaches the code, as the briefs say it: the boundary-designer's way, and the kit's card when the
    way is one (tak/boundary/design.py)."""
    w = design.way_of(ws, e)
    b = design.card_of(ws, e)
    return f"`{w or 'no way said'}`" + (f" ({b.summary}; the card's rules, a hint: `{b.rules}`)" if b else "")


def _root_layer(ws: Workspace) -> str:
    """ROOT's plan gives the layer files to a unit: it reads the boundary-designer's notes, once. _exports_note
    prints them in its own text when the code has callers; with none, the head does."""
    return "own" if callers.callers(ws) else "full"


def _exports_note(ws: Workspace) -> str:
    if not (cs := callers.callers(ws)):
        return ""
    kept = "".join(f"   The kept test suite `{e['kept_suite']}` runs as it is against the target and calls the code "
                   f"through {_via(ws, e)}: "
                   f"{len(e['surface'])} names: {', '.join(shown(x) for x in e['surface'][:40])}"
                   f"{' ...' if len(e['surface']) > 40 else ''}.\n" for e in cs
                   if e.get("kept_suite") and design.layered(ws, e))
    kept += "".join(_public_note(ws, e) for e in cs if e.get("public_api"))
    if txt := design.notes_text(ws):
        kept += "   " + txt.replace("\n", "\n   ").rstrip() + "\n"
        if fs := design.layer_files(ws):
            hints.offer(ws, "plan.layer", "Logic belongs in the core, not in a boundary layer, even when it works "
                        "on types the callers in the old language read: the layer only hands values across.",
                        "tak/phases/build/brief_plan.py (the kit's own advice; the layer's review reads the same way)",
                        "Where to put code that could sit on either side of the layer.")
            kept += (f"   Give the layer files ({', '.join(f'`{f}`' for f in fs[:10])}) to a unit (ROOT's own code, "
                     "usually)" + (f", and list the packages the layer needs ({', '.join(design.needs(ws))}) in "
                                   "extra_packages" if design.needs(ws) else "") + ".\n")
    return kept + ("   \"exports\": [{\"name\": \"<the name the callers use>\", \"file\": \"<a file of ROOT's own code>\"}]: every\n"
            "   name the callers still in the old language use (listed above), each exported by an export layer in\n"
            "   ROOT's own owned_files or units (implemented after every module of the tree); the way above says how.\n"
            "   \"api\" says where the code of a name is; \"exports\" says which file of the export layer hands it to\n"
            "   the callers (often another file, wrapping the code). The mixed build sends a name it cannot link to\n"
            "   the unit owning that file.\n"
            + (f"   The callers' tests build the old code with build-time settings "
               f"({', '.join(o['name'] for o in opts[:8])}{' ...' if len(opts) > 8 else ''}): the callers may need\n"
               "   a way to set them at run time through the export layer; how (if at all) is your choice.\n"
               if (opts := _module_options(ws)) else "")
            + _facade_note(ws) + _layout_note(ws))


def _public_note(ws, e: dict) -> str:
    """The public API the run keeps (tak/boundary/publicapi.py): users outside the repo call all of it."""
    src = " and ".join(x for x in (
        f"keeps the interface files {', '.join(f'`{h}`' for h in e['headers'][:6])} as they are (the delivery "
        "contract's `keep`, or the config `public_api`)" if e["headers"] else "",
        f"replaces the old build's shared libraries {', '.join(f'`{x}`' for x in e['libraries'][:4])}, which export "
        "exactly these names" if e["libraries"] else "") if x)
    return (f"   This run {src}: programs outside the repo call this library through {_via(ws, e)}, so the target exports every name of that public API, also the ones no test of the repo "
            f"calls: {len(e['surface'])} names: {', '.join(shown(x) for x in e['surface'][:SHOWN])}"
            f"{' ...' if len(e['surface']) > SHOWN else ''}.\n")


def _facade_note(ws: Workspace) -> str:
    """The module's headers the callers include that a facade replaces (a binding edge: tak/phases/modules/hybrid.py)."""
    if not (fs := facade_headers(ws)):
        return ""
    return ("   Facade headers: the callers use C++ names of these headers, so the export layer rewrites each one\n"
            "   (the same classes and signatures; the edge kind's rules), and tak copies it over the old header in\n"
            "   every build of the callers. Each is a file of ROOT's own code and the \"file\" of the exports of\n"
            "   the classes it declares:\n" + "".join(f"   - `{h}` -> `{f}`\n" for h, f in fs.items()))


def _layout_note(ws: Workspace) -> str:
    """The types C code outside the module reads straight from memory, with the layout C sees (tak/boundary/layout.py)."""
    v = layout.view(ws) if layout.index(ws) else {}
    if v.get("not_checked"):
        return f"   Struct layouts: not checked ({v['not_checked']}).\n"
    if not (ts := v.get("types")):
        return ""
    if not (lay := layout.cfg(ws)):
        return (f"   C code outside the module reads {len(ts)} of its types straight from memory, but the "
                f"{ws.profile.target.lang} target has no export layer for it yet (tak writes no layout checks): say in "
                "the plan how the types keep the C layout.\n")
    rows = "".join(f"   | {n} | {t['kind']} | {t['header']} | {t['size']} | "
                   f"{len(t.get('fields') or t.get('enumerators') or [])} |\n" for n, t in sorted(ts.items())[:60])
    return (f"   C code outside the module reads {len(ts)} of its types straight from memory (fields through ->,\n"
            "   macros, inline functions of the headers), at the byte offsets the old build's debug info shows:\n"
            "   | type | kind | header | bytes | fields or values |\n   |---|---|---|---|---|\n" + rows
            + (f"   ... and {len(ts) - 60} more (`.tak/analyze/layouts.json`)\n" if len(ts) > 60 else "")
            + "".join("   " + ln + "\n" for ln in lay["brief"].format(
                dir=lay["export_dir"].strip("/"), file=lay["file"]).splitlines()))


def _gen_note(ws, tree, node) -> str:
    """The planner: the source repo's generators were rewritten in the target (phase gen); a node whose folder
    holds their inputs gets their tables from them, and ROOT's workspace lists their packages."""
    us = gen.units(ws)
    if not us:
        return ""
    mine = {uid: sorted(f for f in gen.generators(ws)[g] if grammar.node_of(tree, f) == node) for uid, g in us.items()}
    mine = {uid: fs for uid, fs in mine.items() if fs}
    out = ""
    if node == ROOT:
        out += ("\n### Code generators already in the target (phase gen)\n"
                + "".join(f"- `{g}` -> {ws.profile.target.pkg_word} `{gen.rel(uid)}` (package `{gen.package(uid)}`)\n"
                          for uid, g in sorted(us.items()))
                + f"The workspace manifest (ROOT's integration files) lists each of these {ws.profile.target.pkg_word}s as a member; they are "
                  "written and checked, not planned again.\n")
    if mine:
        out += ("\n### Generated code this node gets from a generator (do not translate it)\n"
                + "".join(f"- `{gen.package(uid)}` from {len(fs)} inputs here: {', '.join(f'`{f}`' for f in fs[:8])}"
                          f"{' ...' if len(fs) > 8 else ''}" + (f"; for each it writes `{pat}`" if (pat := gen.out_pattern(
                              ws, uid)) else "") + "\n" for uid, fs in sorted(mine.items()))
                + "The files the generator made from them are `generated`: the target makes them again. This node's "
                  f"{ws.profile.target.pkg_word} {gen.hook(ws)}."
                  + (f" List `{hf}` in this node's files." if (hf := gen.hook_file(ws)) else "") + "\n")
    return out


def _native_note(ws, node) -> str:
    """ROOT's planner: the code of this module that calls code staying native declares it in the export layer."""
    calls = native.calls_of(ws, ws.module or "root") if node == ROOT else {}
    if not calls:
        return ""
    pk = ws.profile.target.pkg_word
    return ("\n### Code that stays native and that this code calls\n"
            + "".join(f"- group `{g}` ({pk} `{native.rel(native.PREFIX + g)}`, package `{native.package(native.PREFIX + g)}`): "
                      f"{', '.join(f'`{n}`' for n in names[:20])}{' ...' if len(names) > 20 else ''}\n"
                      for g, names in calls.items())
            + "The old build links these native functions; the target links the same code, built as it is in its "
              f"{pk}. Declare each one in the export layer (the boundary's rules say how) and make "
              f"the {pk} that calls it depend on the group's {pk}.\n")


# ---------------------------------------------------------------- plan
def _sources_note(ws, srcs: dict[str, int], budget: int) -> str:
    """The files a node's plan translates and their size; the budget is a hint, not a rule."""
    total, cap = sum(srcs.values()), int(budget * 1.5)
    rows = "".join(f"- `{f}` ~{t}\n" for f, t in list(srcs.items())[:400]) + ("- …\n" if len(srcs) > 400 else "")
    hints.offer(ws, "plan.size", f"A unit of more than ~{cap} tokens of source (1.5x the budget of {budget}) is often "
                "more than one agent translates well in one go; a single file bigger than that is one unit on its "
                "own. Keep files that work together in one unit.", "config leaf_token_budget",
                "How big a unit may be: a guess of the kit (tak lint says when a unit is over it).")
    return (f"\n### Source files and their size ({len(srcs)} files, ~{total} tokens of code to translate)\n{rows}"
            "A unit is what one agent translates in one go. To split the code, write `units`, each with `\"sources\"`: "
            "the source files it translates (\"[]\" for a unit of new code that translates none, such as an export "
            "layer). Every file to migrate goes to exactly one unit (none left out, none twice): tak checks that, "
            "and nothing else about the split.\n")


def _order_note(ws, tree, node) -> str:
    """The unit graph is the planner's answer: a unit waits only where a plan writes it. Which code calls which (the
    source graph) is a note (hint plan.order)."""
    calls = draft_edges(ws, tree)
    mine = {a: bs for a, bs in calls.items() if a in tree.subtree(node)}
    if mine:
        hints.offer(ws, "plan.order", [f"`{a}` calls " + ", ".join(f"`{b}` ({k} uses)" for b, k in bs.items())
                                       for a, bs in sorted(mine.items())][:300], "tak/units/plan.py draft_edges",
                    "Which code calls which, from the source graph. A note: no unit waits for another because of "
                    "it.")
    # The words about waits (from "Units are written at the same time" to "the unit waited for"): only the plan's
    # waits count, so the words say what a wait is for and what it costs. When every call edge of the source graph
    # was a wait, the planner of a C++ repo with a dense call graph left most units in the chain the call graph
    # made, and the units, which could run side by side, ran one after another. measured: wrong 0 of 5 on that
    # repo's ROOT, 0 of 5 on two of its modules, 0 of 5 on ROOT of a JavaScript and of a small Python repo (wrong =
    # the plan's waits cover the call graph: ROOT's longest chain of waits as long as the call graph's, 3 units or
    # more; a module waits for every module it calls, 2 or more). No count without them: the words they replace
    # described a rule under which the planner's own waits did not decide the order.
    return ("\n### The units and their order are your answer\n"
            "Which units there are, which files each one translates, and which unit waits for which are yours to "
            "decide. The module tree is a draft. Units are written at the same time: a unit waits for another only "
            "where a plan writes it, with `\"deps\"` on a unit (unit ids, or node names: all the node's units; also "
            "between two units of this node) or `depends_on` for every unit of the node. Code that calls other code "
            "needs no wait: every signature is in the target before any unit is written. Write a wait only when a "
            "unit must read the other's finished code or run its own tests on it; each wait makes this step longer "
            "by the time of the unit waited for. "
            "A unit's `sources` may take any code file of this node or of the modules below it"
            + (" (ROOT: of the whole repo)" if node == ROOT else "")
            + ": a module below whose every file your units take gets no plan of its own (two small modules below "
              "that belong in one unit are taken here, by one unit's `sources`). tak checks only that "
              "every file to migrate is in exactly one unit, that each id is there, and that no unit waits for "
              "itself through a loop.\n")


def _plan(ws, tree, node, _r, finish: str = "") -> str:
    n = tree.get(node)
    parent = n.parent
    psc = load_sidecar(ws, parent) if parent else None
    above = str((psc or {}).get("target_module") or "").rstrip("/") if parent and parent != ROOT else ""
    budget = ws.config["leaf_token_budget"]
    skim = tree.skim(node, depth=1)
    anc = [a for a in tree.ancestors(node)]
    s = [f"# Plan unit `{node}` (level {n.level}, {'leaf' if n.is_leaf else 'internal'})\n",
         _common(ws, rules=True, layer=_root_layer(ws) if node == ROOT else "pointer")]
    s.append(_paths("Read first", [tree.doc_path(node),
                                   ws.plan_md(ROOT) if node != ROOT else "",
                                   *(ws.plan_md(a) for a in anc if a != ROOT),
                                   *(ws.contract_md(a) for a in anc if ws.contract_md(a).exists()),
                                   *ws.profile.spec_files]))
    s.append("### Module skeleton (this node + direct children)\n```json\n" +
             json.dumps(skim, indent=1)[:12000] + "\n```\n")
    taken = taken_nodes(ws, tree)
    files = sorted(plan.subtree_files(ws, tree, node) - set(outside_tree(ws, tree))) if tree.migrate else tree.files(node)
    s.append(f"### Source files covered ({len(files)}) — read selectively\n" +
             "\n".join(f"- {ws.source / f}" for f in files[:200]) +
             ("\n- …" if len(files) > 200 else "") + "\n")
    _idiom(ws)
    s.append(CONTRACT_RULE)
    hints.offer(ws, "plan.files", "Prefer fewer, cohesive target files over many tiny ones.",
                "tak/phases/build/brief_plan.py (the kit's own advice)", "How to cut the target's files: a taste, no check reads it.")
    if gone := [c for c in tree.subtree(node) if c in taken and c != node]:
        s.append(f"Modules below whose files an upper plan's units took (they get no plan): {', '.join(gone[:20])}\n")
    if node == ROOT and (out := outside_tree(ws, tree)):
        s.append(f"### Files to migrate that CodeWiki's code graph has nothing of ({len(out)})\n" +
                 "\n".join(f"- {ws.source / f}" for f in out[:200]) + ("\n- …" if len(out) > 200 else "") +
                 "\nNo module of the tree holds them (a header of macros and types, a language CodeWiki does not "
                 "read), so they are ROOT's unless a unit of a module below takes one (any unit may name it in "
                 "`sources`, e.g. the one that translates the code that uses it); each goes to exactly one unit.\n")
    if ctx_files := [f for f in tree.files(node) if tree.migrate and f not in tree.migrate]:
        s.append(f"### Other files of this module ({len(ctx_files)}): read them to see how the code is used, do not "
                 "translate them here (tests are translated in the tests stage, one unit per test file)\n" +
                 "\n".join(f"- {ws.source / f}" for f in ctx_files[:100]) +
                 ("\n- …" if len(ctx_files) > 100 else "") + "\n")
    s.append(f"Source size estimate: ~{tree.token_estimate(node)} tokens; leaf budget {budget}.\n")
    srcs = node_sources(ws, tree, node)
    if node == ROOT and tree.root_own:
        s.append(f"### Code no module covers: ROOT's own ({len(srcs)} files, ~{sum(srcs.values())} tokens)\n" +
                 ("CodeWiki made no module tree for this repo: all its code is here, and the plan splits it by "
                  "files itself.\n" if not n.children else "") +
                 "No module of the tree holds this code, so ROOT translates it: plan its target files in ROOT's own\n"
                 "`owned_files`, or in `units` (ids `ROOT__<part>`, one part of the code each), with the signatures in "
                 "ROOT's contract.\n")
    if srcs:
        s.append(_sources_note(ws, srcs, budget))
        if users := tree.root_users:
            hints.offer(ws, "plan.base", "; ".join(f"`{m}` uses " + ", ".join(sorted({c.split('::', 1)[-1]
                                                                                       for c in cs})[:8])
                                                   for m, cs in list(users.items())[:12]),
                        "tak/source/tree.py root_users (the source graph)",
                        "Modules below use some of ROOT's own code (shared types, errors). A module waits for it "
                        "only if its plan names `ROOT` in `depends_on`: it then waits for ROOT's units marked "
                        "`\"base\": true`.")
    s.append(_order_note(ws, tree, node))
    if opts := option_items(ws, tree, node):
        s.append("\n### Settings chosen when the code is built, which the tests vary (the analysis)\n" +
                 "".join(f"- `{o['name']}` (default `{o['default']}`, in `{o['file']}`; other values in "
                         f"{', '.join(map(str, o.get('varied_by') or []))}): {o.get('reason', '')}\n" for o in opts) +
                 "The target is built once, so a build-time switch cannot give a test another value. The usual "
                 "answer is a runtime setting with the same default (a field of an options value the entry points "
                 "take), listed in \"api\" with the option's name as `source`, or a reason in \"dropped\" when the "
                 "target leaves it out; the tests that build with other values then set the field.\n")
    whose = ("a name of the package that the source code uses, as the source writes it"
             if deps.facade_package(node) else "a public name of this code")
    s.append("\n### Names the target leaves out\n"
             f"A name of the source code ({whose}) that the target leaves out on purpose goes to "
             "`\"dropped\": {\"<name>\": \"<why>\"}`: a reviewer sees it, and the tests that need it are recorded as "
             "not applicable. A part of a package the source never uses is no such name: leave it out of the plan.\n")
    s.append(_facade(ws, node))
    if node != ROOT:
        s.append(decisions.render(ws))
    if node != ROOT:
        s.append("**Your target_module is your choice:** follow where ROOT.md's \"Module mapping\" puts this module"
                 + (f", under your parent's `{above}`" if above else "") + ". All your files live under it"
                 + (" (a module file keeps its submodules in the folder of its name)" if ws.profile.target.module_dir
                    else "") + "; a file another plan owns is sent back to one of the two.\n")
    ctx = context_nodes(ws, tree)
    if ctx_kids := [c for c in n.children if c in ctx]:
        s.append("\n### Children with no code to translate\n" +
                 "".join(f"- `{c}` ({tree.doc_path(c)})\n" for c in ctx_kids) +
                 "They hold only tests, docs, copied or kept code: read their pages for how the code is used, but do\n"
                 "not plan them (no files). The tests stage translates their tests, the gen\n"
                 "phase their generators, and a native group builds their copied code as it is.\n")
    vend = {c: why for c, why in analyze.base.vendored_nodes(ws, tree).items() if c in n.children and c not in ctx}
    if vend:
        s.append("\n### Vendored children (the source analysis says this code was copied in)\n" +
                 "".join(f"- `{c}`: {why or 'vendored'}\n" for c, why in sorted(vend.items())) +
                 "If the project's shipped code calls one, plan it as usual (translate it, or use a package from the\n"
                 "dependency lock). If nothing shipped uses it (a bundled test framework, a copy no one calls), list it\n"
                 "in the sidecar's `\"skip\": {\"<child>\": \"<reason>\"}`: it is not translated.\n")
    if gs := grammar.of_node(ws, tree, node):   # the draft's node: most code files of its folder (any plan may take it)
        H.offer(ws, "grammar.node", {f: grammar.node_of(tree, f) for f in sorted(gs)}, "tak/units/grammar.py node_of",
                "the node that holds most code files of each grammar file's folder: these files are listed in its "
                "brief; a plan whose reach holds one may take it instead")
        H.offer(ws, "grammar.tools", {f: grammar.tools_for(ws, g) for f, g in sorted(gs.items())
                                      if grammar.tools_for(ws, g)},
                "the target profile's grammar_tools and profiles/grammars/<tool>/tool.toml",
                "the target tools of the same kind its build can run, the first the usual one")
        s.append("\n### Grammar files (code of the source language inside a generator's rules)\n" +
                 "".join(f"- `{f}`: the old build runs {g} on it\n" for f, g in sorted(gs.items())) +
                 "CodeWiki does not read them, so the docs above may not show them: read each one. Each is code to\n"
                 "migrate: put it in one unit's \"sources\" (here, or in the plan of the code that uses it). Its unit\n"
                 "writes it again for a tool of the target, with the same rules and the code inside each rule\n"
                 "translated, and the target's build makes the parser from it (the bridge rules say how); with no tool\n"
                 "of the target fit for it, the unit writes the parser by hand. Say which\n"
                 "in the sidecar: `\"grammars\": [{\"source\": \"<the file>\", \"target\": \"<one of this plan's files>\",\n"
                 "\"tool\": \"<the target's tool>\", \"reason\": \"<why this tool>\"}]`. The target's build and the run's\n"
                 "tests measure it.\n")
    if cs := grammar.committed_of_node(ws, tree, node):
        s.append("\n### Generated code kept in git (the old build compiles it as it is)\n" +
                 "".join(f"- `{f}`: {t or 'a tool'} made it from `{x}` (kept as material)\n"
                         for f, (x, t) in sorted(cs.items())) +
                 "The old build never runs the tool: it compiles these files from git. Translate each one like any\n"
                 "code of this node, with no generator in the target's build (no build step, no tool, no grammar\n"
                 "file). The input file is the readable form of the same logic: read it to understand the code, and\n"
                 "you may write the target code by hand from its rules instead of porting the generated state\n"
                 "machine line by line, as long as the behaviour is the same.\n")
    s.append(_gen_note(ws, tree, node))
    s.append(_native_note(ws, node))
    s.append("\n## Deliverables\n")
    if node == ROOT:
        s.append(f"""1. `{ws.plan_md(ROOT)}`, for example with headings ## Architecture, ## Layout, ## Conventions, ## Module mapping.
   Decide the whole target layout (packages, modules, dirs) — you are free to restructure; justify it.
2. `{ws.plan_json(ROOT)}` sidecar: {{"node": "ROOT", "target_module": "", "integration_files": [workspace-level
   wiring: manifests, the package roots' module declarations and re-exports, .gitignore]}}
   integration_files hold no logic: the integrator only wires. Code with logic that belongs to no module (a C-ABI
   or language-binding layer, a CLI entry point) goes in ROOT's own "owned_files" (or "units" to split it, ids
   "ROOT__<part>", each with its "sources" and "deps") with its signatures in `{ws.contract_md(ROOT)}`; in the
   draft order it is implemented after every module.
   ROOT.md's "Module mapping" gives each top-level module whose files your units do not take its own place in
   the target, none inside another's: {', '.join(c for c in n.children if c not in ctx) or 'none'} (except
   vendored ones in `skip`; the ones with no code to translate above are left out). Each module's planner sets its
   target_module from it.
""" + ("   No \"extra_packages\": this run allows no package from outside the workspace (std_only).\n" if ws.top.config.get("std_only") else
       '   Optional "extra_packages": ["thiserror", ...] — small helper packages of the target allowed in addition to '
       'the dependency lock.\n') + _exports_note(ws) + f"""   If ROOT owns files, it also lists their public items in "api" (see below), and the names the tests use
   that the target leaves out on purpose in "dropped": {{"<name>": "<why>"}}.
   (`deps`, if listed, is the subtree of dependency facades: one module per third-party library.)
{_decisions_note(ws)}3. `{ws.contract_md(ROOT)}` (needed if ROOT owns files; else optional): cross-cutting shared types/errors every module
   may use (and assign their files to a child), and the interface of ROOT's own files.
""")
    else:
        kids = ", ".join(c for c in n.children if c not in ctx)
        used_key = (',\n    "decisions_used": [<ids of ROOT\'s program-wide decisions above that this node\'s code relies '
                    'on (its units read those word for word in their briefs, the others in a line each); [] when '
                    'none>]' if decisions.active(ws) and decisions.answers(ws) else "")
        # the modules below plan after this one and write their own files: with no word of it, the planner of an
        # internal node with no code of its own wrote units for its children's files, and every child plan failed on
        # owned_once. measured: wrong 5 of 10 without it, 0 of 5 with it.
        below = (f" Each module below ({kids}) is planned after you, by its own planner, and writes its own files: "
                 "a unit of yours takes a module below only by taking its source files in `sources`, so a module "
                 "below with no source file of its own is never one of your units' work." if kids else "")
        s.append(f"""1. `{ws.plan_md(node)}`, for example with headings ## Overview, ## Target files, ## Interfaces, ## Translation notes.
2. `{ws.contract_md(node)}`: the PUBLIC interface of this node in {ws.profile.target.lang}: every public type, function
   signature, constant, error type, with one-line doc each. Siblings and parents code against this before your code exists.
3. `{ws.plan_json(node)}` sidecar, schema:
   {{"node": "{node}", "target_module": "<dir or file>", "owned_files": [...], "integration_files": [...],
    "units": [{{"id": "{node}__<part>", "sources": [...], "owned_files": [...], "summary": "...",
               "deps": [<units or nodes it waits for>],                            # to split the code
               "tests": [{{"path": "<target test file>", "name": "<test>"}}]}}],      # optional, see below
    "tests": [{{"path": "<target test file>", "name": "<test>"}}],                   # optional: owned_files' tests
    "depends_on": [<other module names>],                                           # optional ("ROOT": only its
                                                                                    #   "base" units, see ROOT's plan)
    "skip": {{<vendored child>: "<why it is not translated>"}},                      # optional
    "dropped": {{<source name>: "<why the target leaves it out>"}}{used_key}}}       # optional, see above
   - Leaf: list owned_files (implementation files), or split the code into `units` (see "Source files and their
     size" above).
   - Internal: integration_files (module wiring); units only for code of the modules below that you take (each
     with its `sources`). Each module below ({kids or 'n/a'}) picks its own place under your target_module.{below}
   - Paths are relative to the target repo root; never overlap another node's files.
   - `tests` (optional): target tests that show a unit works, named as the recipe's test reader gives them. A unit
     is done when its files build and these pass (`tak verify` runs them with the recipe's test command); its
     implementer may add its own. Name only tests that exist by the end of implement (in the unit's own files).
""")
    s.append("""4. The api map (sidecar key "api", required when the node owns implementation files, may be empty):
   [{"source": "<public name in the source>", "target": "<the item that replaces it, e.g. Type::method>",
     "file": "<one of this node's own implementation files that defines it>"}]
   One entry per public item of the source code this node translates: what other code or users call (names the
   interface files declare, exported functions, classes, constants). Contracts that say another node writes an
   item put the entry in that node's plan. The implementers write each item in its file, and the review reads it
   next to its source. A target is an item path, no prose: a source method that becomes a trait implementation or
   a derive (equals, toString, hashCode, __eq__, operator==) maps to its type.
""")
    s.append(f"\nFinish: `{finish or f'tak verify plan {node}'} --ws {ws.root}` must print \"ok\": true.\n")
    _pair_prompt(ws, "plan")
    return "".join(s)


def _decisions_note(ws: Workspace) -> str:
    """ROOT writes the program-wide decisions once, with evidence; the source profile's questions are a hint."""
    if not decisions.active(ws):
        return ""
    qs = decisions.questions(ws)
    spec = decisions._spec(ws)
    hints.offer(ws, "decisions.questions",
                "\n".join(f"- `{q['id']}`: {q['ask']}" + (f" The language: {q['fact']}" if q.get("fact") else "")
                          + (f" Look for: {q['look']}." if q.get("look") else "") for q in qs),
                "the source profile's [[decisions]] (profiles/langs/<lang>/lang.toml)",
                "Questions a program in this language usually has to settle once. Use their ids where they fit; one "
                "that does not apply to this code may be left out or answered with why.")
    return ("   \"decisions\": the choices the whole program makes once, so that every unit makes them the same way: "
            "the\n   things no single file settles, e.g. how text is held (bytes or checked strings), who owns and "
            "frees memory\n   (and whether the caller can hook the allocator), how errors travel, what global state "
            "there is, what may run\n   on several threads" + (" (the hint `decisions.questions` lists this language's "
                                                              "usual ones)" if qs and not hints.off(ws) else "")
            + ". Every unit follows them, and reads in its brief the ones its node relies on word for word (the others in "
            "a line each), so decide them here and do not "
            "write them again under \"## Conventions\".\n   Read the code before you answer: what the source really "
            "does (an option, a check that runs only\n   sometimes, a hook the caller gives)"
            + (", and what the spec says" if spec else "") + ". A reviewer reads each answer against the lines you "
            'cite.\n   Form: [{"id": "<a short id>", "answer": "<what the whole program does, and why>", "source": '
            '["<source file>:<line>", ...]'
            + (f', "spec": ["{spec.name}:<line>", ...]' if spec else "")
            + "}, ...]. Files are relative to the source repo; a line range is <file>:<first>-<last>. When the source "
              'has no such thing (no allocator hook), "absent": "<what you searched for>" replaces "source"'
            + ('; when the spec says nothing on it, "spec_silent": "<what you searched for>" replaces "spec"'
               if spec else "") + "."
            + (f" The bridge rules (`{rules}`) say how each answer usually maps to the target."
               if (rules := ws.profile.bridge_dir / "RULES.md").is_file() and not hints.off(ws) else "")
            + ' List in "decisions_used" the ids your own code relies on.\n')


def _decide_root(ws, tree, uid, r) -> str:
    """Phase `decide` (tak/units/decisions.py): ROOT planned again on the decisions the reviewer sent back (any other
    unit than ROOT: unknown)."""
    if uid != ROOT:
        raise TakError(f"unknown decide unit {uid}")
    st = ws.state.get("decide") or {}
    s = ["# ROOT's program-wide decisions sent back\n\n"]
    for i, whys in (st.get("open") or {}).items():
        old = (st.get("before") or {}).get(i) or {}
        s.append(f"## `{i}`\nYour answer: {old.get('answer', '(none)')}\n" + "".join(f"- {w}\n" for w in whys))
    s.append("\nRead the lines each one cites, then change the answer in the sidecar's \"decisions\" (with the new "
             "evidence), or keep it and say why the report is wrong in \"kept_because\". "
             # Was "A changed decision is sent to every node that lists it in "decisions_used": their contracts and
             # code are written again", true only of a decision a fixer reported once the code was written; those
             # reports are gone, and here the plans below ROOT are not written yet. No error behind it.
             "The plans below ROOT are written after you, from the new words. "
             "They come back this one time and nobody reads your answer again: say in your result what you "
             "changed and what you kept and why.\n\n")
    return "".join(s) + _plan(ws, tree, ROOT, r, finish=f"tak verify decide {uid}")


def _decision_review(ws) -> str:
    """The decision-reviewer: each of ROOT's answers against the spec and the source."""
    asks = {q["id"]: q for q in decisions.questions(ws)}
    spec = decisions._spec(ws)
    s = ["# Review ROOT's program-wide decisions\n", _common(ws),
         "\nROOT's planner answered these questions once for the whole program; every unit will follow the answers. "
         "A wrong one is wrong in every unit at once, and nothing later checks it. Read each answer, the lines it "
         f"cites, and search the source (`{ws.source}`)" + (f" and the spec (`{spec}`)" if spec else "") +
         " for what says otherwise: an option or a flag that turns a check on, a hook or an API that the answer leaves "
         "out, a case the answer does not cover, a premise that is not true of the code. You only read: do not change "
         "any file of the plan, the source or the target.\n"]
    hints.offer(ws, "decisions.valid_input",
                "An answer that assumes the input is always valid (text is always valid UTF-8, an option is always "
                "one of its values, a name is always known) is a premise to check: when the target's type can hold "
                "what breaks it (the language's fact above says so) and the source has code for a caller that "
                "breaks it (a decoder with an error rule, a fallback, an error raised for a bad value), say conflict "
                "and cite those source lines. For example, an answer that keeps text as a string \"holding valid UTF-8\" "
                "where the language's string holds any bytes and the source decodes bytes with an error rule: a "
                "public function that takes such a string then meets bytes the answer says never come.",
                "a premise the code does not enforce")     # the difftest counts what it never reaches
    if decisions.active(ws) and not decisions.answers(ws):
        s.append("\n(ROOT has no program-wide decisions to review.)\n")
    for d in decisions.answers(ws):
        q = asks.get(d["id"], {})
        s.append(f"\n## `{d['id']}`\n" + (f"Question: {q['ask']}\n" if q.get("ask") else "")
                 + (f"The language: {q['fact']}\n" if q.get("fact") else "")
                 + f"ROOT's answer: {d.get('answer', '')}\n"
                 + "".join(f"{k}: {v}\n" for k in ("source", "absent", "spec", "spec_silent", "kept_because")
                           if (v := d.get(k))))
    s.append(f"""
### Answer
Write {decisions.review_draft(ws)}:
```json
{{"decisions": {{"<id>": {{"verdict": "ok"}}, "<id>": {{"verdict": "conflict", "why": "what the answer gets wrong", "evidence": ["<file>:<line>", ...]}}}}}}
```
One entry per decision above. A conflict needs lines of the source (relative to the source repo) or of the spec
that show it. Say conflict only for what the lines show, not for style or for a choice the code leaves open.
Finish: `tak verify decide {decisions.REVIEW} --ws {ws.root}` must print "ok": true.
""")
    return "".join(s)
