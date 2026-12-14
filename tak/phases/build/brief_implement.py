"""Briefs for writing the code: scaffold, implement, build repair, code review, a unit written again."""

from __future__ import annotations

from tak.boundary import design, layout
from tak.boundary.exportlayer import export_unit
from tak.core.util import TakError
from tak.phases.build import verify
from tak.phases.build.verify import tests_path
from tak.phases.common.briefing import (
    CONTRACT_RULE,
    _common,
    _facade,
    _idiom,
    _layer_mode,
    _pair_prompt,
    _paths,
    _unit,
    _writes_target,
)
from tak.source.tree import ROOT, component_file
from tak.testing.acceptance.base import api_boundary
from tak.testing.target import buildplace, review
from tak.units import decisions, grammar
from tak.units.plan import build_units, dropped, load_sidecar, unit_files
from tak.units.plannames import item_name

# What an integration unit never does to make the build pass (it wires what others wrote).
INT_SCOPE = "Do not write missing features here, and do not delete code to make the build pass.\n"


# ---------------------------------------------------------------- scaffold
def _gate(ws, tree, uid, _r) -> str:
    """The scaffold's gate: repair the wiring until the whole skeleton builds."""
    layout.offer(ws, None)
    text = (f"# Scaffold gate repair\n{_common(ws, rules=True)}\nThe skeleton must compile. Run `tak build --ws {ws.root}`, "
            f"fix wiring/manifests/stub signatures until it passes. Do not implement logic.\n"
            f"Read `{ws.plan_md(ROOT)}` and the sidecars in `{ws.plan_dir}`.\n"
            f"Finish: `tak verify scaffold gate --ws {ws.root}` must print \"ok\": true.\n")
    _pair_prompt(ws, "scaffold")
    return text


def _scaffold_unit(ws, tree, uid, _r) -> str:
    """One unit's scaffold: its owned files as compilable stubs, or its wiring."""
    u = _unit(ws, tree, uid)
    s = [f"# Scaffold unit `{uid}` ({u.kind}) for node `{u.node}`\n",
         _common(ws, rules=_writes_target(ws, u.owned_files), layer=_layer_mode(ws, uid, u.owned_files))]
    s.append(_paths("Read", [ws.plan_md(ROOT), ws.plan_md(u.node), ws.contract_md(u.node) if ws.contract_md(u.node).exists() else "",
                             ws.plan_json(u.node)]))
    s.append(_paths("Files you own (create ALL of them)", u.owned_files))
    layout.offer(ws, u.owned_files)
    if u.kind == "impl":
        s.append("\nCreate each owned file as a COMPILABLE STUB: every item of the contract with the exact public\n"
                 "signature, the imports the signatures need, bodies replaced by the pair's stub marker. No logic, "
                 "no tests.\n")
    else:
        kids = tree.get(u.node).children
        s.append(f"\nCreate the integration files wiring this node's children ({', '.join(kids) or 'none'}) and own files:\n"
                 "module declarations, re-exports, package manifests. Read children's sidecars for their locations.\n")
    s.append(f"To try a build, use `tak build --unit {uid} --ws {ws.root}`, never the toolchain's own build command "
             "(files of other units may not be there yet; the gate builds the whole skeleton after you). "
             f"Finish: `tak verify scaffold {uid} --ws {ws.root}` must print \"ok\": true.\n")
    _pair_prompt(ws, "scaffold")
    return "".join(s)


# ---------------------------------------------------------------- implement
def _implement(ws, tree, uid, _r) -> str:
    u = _unit(ws, tree, uid)
    units = {x.id: x for x in build_units(ws, tree)}
    # the contracts a unit codes against: of the units it waits for (the plans' waits) and of the units whose code
    # its own code calls (the source graph: `uses`), which it does not wait for
    dep_nodes = sorted({units[d].node for d in (*u.deps, *u.uses) if d in units} - {u.node})
    s = [f"# Implement unit `{uid}` ({'integration' if u.kind == 'int' else 'implementation'}) — node `{u.node}`\n",
         _common(ws, rules=_writes_target(ws, u.owned_files), layer=_layer_mode(ws, uid, u.owned_files))]
    if u.summary:
        s.append(f"Split-unit scope: {u.summary}\n")
    s.append(_paths("Read first", [ws.plan_md(ROOT), ws.plan_md(u.node),
                                   ws.contract_md(u.node) if ws.contract_md(u.node).exists() else "",
                                   tree.doc_path(u.node), *ws.profile.spec_files]))
    s.append(_paths("Contracts of modules you depend on (code against these; their impls may be stubs)",
                    [ws.contract_md(d) for d in dep_nodes if ws.contract_md(d).exists()]))
    s.append(decisions.render(ws, used=decisions.shown_for(ws, u.node)))
    s.append(_facade(ws, u.node))
    if u.kind == "impl" and u.sources is not None:
        s.append(f"### Source files to translate ({len(u.sources)}: this unit's part of node `{u.node}`)\n" +
                 "".join(f"- {ws.source / f}\n" for f in u.sources[:300]) if u.sources else
                 "### Source files to translate: none (this unit writes new code; its summary and the plan say what)\n")
    elif u.kind == "impl" and (files := unit_files(ws, tree, u)):
        s.append(f"### Source files to translate ({len(files)})\n" + "\n".join(f"- {ws.source / f}" for f in files[:300]) + "\n")
    s.append(_paths(f"Files you own (edit only these; a new one goes under your module's folder and is registered "
                    f"first: `tak own {uid} <file> --ws {ws.root}`)", u.owned_files))
    if u.kind == "impl":
        _idiom(ws)
        s.append(CONTRACT_RULE + f"""
Replace every stub in your files with complete code that does what the source does (every feature, edge case, error
and output), written the target's own way. A body that returns a made-up value, ignores its input or skips the main
branch is not done: it comes back to you.
Keep the contract's public signatures (if a contract is wrong, fix it minimally and note it in your result), but
never one the run's spec pins: the spec wins over a contract and every note.
Loop: edit -> `tak build --unit {uid} --ws {ws.root}` -> fix errors in YOUR files. Errors elsewhere are
other agents' in-flight work: ignore them.
""")
    elif u.node == ROOT:
        s.append(f"\nYou are the ROOT integrator: make the whole workspace build. `tak build --ws {ws.root}` must pass.\n"
                 "You may make minimal wiring fixes in any integration file; report non-trivial fixes to others' files.\n"
                 + INT_SCOPE)
    else:
        s.append(f"\nIntegrate this node: wiring, re-exports, glue between children. `tak build --unit {uid} --ws {ws.root}`.\n"
                 + INT_SCOPE)
    s.append(buildplace.brief_section(ws, uid))     # build failures that name no file, placed on this unit
    s.append(grammar.brief_section(ws, load_sidecar(ws, u.node), u.owned_files, u.sources))
    s.append(_tests_note(ws, u))
    s.append(f"Finish: `tak verify implement {uid} --ws {ws.root}` must print \"ok\": true: your files "
             "build, and the tests the unit declares pass. It also prints advice (`lint`: a stub marker left): "
             "advice blocks nothing, but the code-reviewer reads "
             "it, so act on each item that is true.\n")
    _pair_prompt(ws, "implement" if u.kind == "impl" else "integrate")
    return "".join(s)


def _tests_note(ws, u) -> str:
    """The tests that show the unit works: the plan's, and how the implementer adds its own."""
    have = "".join(f"- `{t['name']}` ({t['path']})\n" for t in u.tests)
    return ((f"\nThe plan names tests of the target that show this unit works; `tak verify` runs them with the "
             f"recipe's test command, and they must pass:\n{have}" if have else "")
            + f"\nYou may add tests that show your code works (in your files, the target's own way) and list them in "
              f"`{tests_path(ws, u.id)}` as `[{{\"path\": \"<file of the target>\", \"name\": \"<test name as the "
              "recipe's test reader gives it>\"}]`: `tak verify` runs them too, and the unit is done only when "
              "they pass.\n")


def _review(ws, tree, bid, _r) -> str:
    """A code-reviewer: one batch of a unit's source functions, a verdict each (tak/testing/target/review.py)."""
    b = next((x for x in review.batches(ws, tree) if x["id"] == bid), None)
    if b is None:
        raise TakError(f"unknown review batch {bid}")
    if b.get("layer"):
        return _layer_review(ws, tree, b)
    u = _unit(ws, tree, b["unit"])
    names = {item_name(c.partition("::")[2]) for c in b["functions"] if "::" in c}
    gone = {k: v for k, v in dropped(ws, tree).items() if item_name(k) in names}
    s = [f"# Review `{bid}`: does the target do the work of each source function?\n", _common(ws),
         (f"\nUnit `{u.id}` (node `{u.node}`) was translated and builds. Builds is not enough: a body that returns "
         "a made-up value, ignores or throws away its input, still holds a stub, or leaves out the main branch "
         "compiles too. Read each source function below and the target code that replaces it, and say what the "
         "target does. You only read: do not change any file of the target or the source.\n"), _advice_note(ws, u)]
    if u.summary:
        s.append(f"Unit scope: {u.summary}\n")
    s.append(_paths("The unit's target files (start here; the work may also be elsewhere in the target: search it)",
                    [ws.target / f for f in u.owned_files]))
    s.append(_paths("Plan and contract of the node", [ws.plan_md(u.node),
                                                      ws.contract_md(u.node) if ws.contract_md(u.node).exists() else ""]))
    s.append(f"\n### Source functions to judge ({len(b['functions'])}; source lines, code lines)\n")
    for c in b["functions"]:
        if review.is_file_item(c):               # CodeWiki's graph has no function of it: the file is the item
            s.append(f"- `{c}` ({ws.source / c}: the whole file; CodeWiki's graph has nothing of it, so judge "
                     "everything it defines that runs or is used: one verdict for the file, `target` the main item "
                     "that replaces it)\n")
            continue
        i = review.function_info(ws, tree, c)
        s.append(f"- `{c}` ({ws.source / component_file(c)}:{i['lines']}, {i['code_lines']} lines)\n")
    if gone:
        s.append("\n### Names the plan says the target leaves out (sidecar `dropped`)\nCheck each claim: the target "
                 "really needs no code for it (not_needed), or the replacement it names exists and does the work "
                 "(done, with that target), else missing.\n" + "".join(f"- `{k}`: {v['reason']}\n"
                                                                         for k, v in sorted(gone.items())))
    s.append(_export_layer_note(ws, u.id))
    verdicts = "".join(f"- `{k}`: {m}\n" for k, m in review.VERDICTS.items())
    rc = ws.config["review"]
    s.append(f"""
### How to judge
{verdicts}
Judge the work, not the style: other names, types, idioms and a different split into functions are fine when the
target does the same thing for every input the source handles (same results, same errors, same side effects). A
source function that itself returns a constant or does nothing is `done`. Code that only logs, returns a default,
discards what it read, or is never called where the source calls it, is `hollow`. When the work is spread over
several target items, give the main one.

### Answer
Write {review.draft_path(ws, bid)}:
```json
{{"functions": {{"<file>::<name>": {{"verdict": "hollow", "target": "<target file>::<item>", "reason": "what the source does that the target does not"}}}}}}
```
One entry per function above, keyed exactly as listed. `target` (for done and hollow): a file path relative to
`{ws.target}`, then `::`, then the item (e.g. `src/x.rs::Type::method`, `lexer/lexer.go::Lexer.Next`; with its
type, a method is that type's own); tak checks the file defines it (`tak symbols <file> --ws {ws.top.root}` lists
what tak sees there). `reason`: required
for hollow, missing and not_needed. A `done` function whose target body is under {rc['short_ratio']} of the source's
code lines (source of {rc['short_min_lines']}+ lines) also needs `"short_ok"`: how the shorter code does the same work.
For hollow and missing, add `"input"` when you know an input (a command line, a call with its arguments, a text) on
which the source and the target give different results: it is turned into a test run on the source and the target.
Say what to run and the input, not the result you expect.
Finish: `tak verify review {bid} --ws {ws.root}` must print "ok": true.
""")
    return "".join(s)


def _layer_review(ws, tree, b) -> str:
    """A code-reviewer on the layer: does each item of the layer only convert and forward to the
    new code, or does it do the work itself (then the kept suites through it measure the layer, not the new code)?"""
    bid = b["id"]
    verdicts = "".join(f"- `{k}`: {m}\n" for k, m in review.LAYER_VERDICTS.items())
    return "".join([
        f"# Review `{bid}`: does the layer only forward to the new code?\n", _common(ws, layer="own"),
        (f"\nThe files below are the layer the boundary-designer chose, owned by unit `{b['unit']}`: code that lets "
         "the code still in the old language (a kept test suite, a module done later) call the new code. The kept "
         "suites run through it and are the run's strongest measure, but only of what the layer leaves to the new "
         "code: a layer that parses, computes or keeps state itself passes them with the new code doing nothing. "
         "Read each file and the new code it calls. You only read: change no file.\n"),
        _paths("The layer's files", [ws.target / f for f in b["functions"]]),
        (f"\nThe boundary-designer's notes: {design.notes_text(ws).strip()}\n" if design.notes_text(ws) else ""),
        f"""
### How to judge
Name every item of each file that runs: a function, a method, a class, a block run at load. For each:
{verdicts}
Converting values between the two languages, rebuilding the old errors from the new code's, starting a program and
reading its replies, and keeping a name the callers use are forwarding. Choosing results, looping over the data,
checking or changing the module's state, or holding a copy of what the new code holds are work.

### Answer
Write {review.draft_path(ws, bid)}:
```json
{{"functions": {{"<layer file>::<item>": {{"verdict": "forwards", "target": "<target file>::<item it calls>", "reason": "..."}}}}}}
```
Each layer file above has at least one item; the item's name is a word of its file. `target` (for forwards): a file
of the translated code relative to `{ws.target}` (not a layer file), then `::`, then the item it calls; tak checks the
file defines it. `reason`: required for works: what work it does that the new code should.
Finish: `tak verify review {bid} --ws {ws.root}` must print "ok": true.
"""])


def _advice_note(ws, u) -> str:
    """tak's advice on the unit's code now (stub markers, forbidden patterns): rules of the profile, which can be
    wrong; the reviewer checks each against the code."""
    adv = verify.code_advice(ws, {u.id}).get(u.id) or []
    if not adv:
        return ""
    return ("\n### tak's advice on this unit's code\ntak's rules see these in the unit's files now. A rule can be "
            "wrong (a marker in a string); where one is right, the "
            "function it points at is likely `hollow`:\n" + "".join(f"- {x}\n" for x in adv[:40])
            + (f"- ... and {len(adv) - 40} more\n" if len(adv) > 40 else ""))


def _export_layer_note(ws, uid: str) -> str:
    """The unit owns the export layer that keeps the old C API: read it against the boundary's rules on threads and
    memory too (tak's memory checker and two-thread cases measure the same thing later, on the API cases)."""
    try:
        b = api_boundary(ws)
        mine = b is not None and export_unit(ws) == uid
    except Exception:                         # no plan or tree to read the owner from  # noqa: BLE001
        return ""
    if not mine:
        return ""
    return (f"\n### The export layer\nThis unit owns the export layer that keeps the old C API ({b.kind}). Read it "
            f"against the section \"Threads and memory\" of `{b.rules}` (and the bridge rules on handles): a function "
            "that turns C's pointer back into the object through per-thread state, or that hands C memory nobody "
            "ever frees (leaked to get a long lifetime), does not do the source's work for every caller: `hollow`, "
            "with the reason.\n")
