"""Review of the implement step's code: every source function a unit translates gets a verdict from a code-reviewer
agent. One read, before the measure: nobody is sent back and nobody reads again.

A successful build and absence of stub markers cannot establish translation completeness.
Reviewers compare each source function with its implementation; tak checks the form of their answers.

Flow (end of implement; `tak next` -> next.building._review):
  batches      each impl unit's source functions (CodeWiki components of kind function/method/constructor in the
               unit's `sources`), cut into batches of at most leaf_token_budget source tokens: <unit> or <unit>.<k>
  review       one code-reviewer per batch, all batches in one dispatch, writes .tak/review/draft/<batch>.json;
               `tak verify review <batch>` checks it and keeps it in .tak/review/<batch>.json (agents cannot write
               there), with a digest of the unit's files it read (checked_with).
  findings     a function found hollow or missing, a layer item that works: (1) one that names an input becomes an
               acceptance case (`acc.review.<unit>`, written by the measure's master in its late send: the answer
               comes from the old code); (2) every one is a section of the test loop's master brief
               (tak/phases/common/brief_master.py), a note it may act on or leave; (3) the report lists each, with the case it
               became, whether the unit's files changed since the review, and what the master said of it in its
               `left.md`.

A unit with findings is not sent back to an implementer and reviewed again: such a fix loop of rules took more than
half of the review's time to fix 1 to 4 functions (on three runs); the test loop's master fixes such code as part of
its own work.

Answer: {"functions": {"<file>::<name>": {"verdict": "done|hollow|missing|not_needed", "target": "<file>::<item>",
"reason": "...", "short_ok": "...", "input": "..."}}}.
`input` (hollow/missing, optional): an input that shows the wrong or missing result.

The layer: the files the boundary-designer named so that code still in the old language (a kept
suite) calls the new code are one more batch per unit that owns them, `layer.<unit>`. Its items are the layer's own
(`<layer file>::<item>`, named by the reviewer: a layer file may be in another language than the target); each
`forwards` (converts values and calls the new code: `target` the item it calls, in the translated code) or `works`
(does work the new code should do: a kept suite through it measures the layer, not the new code). `works` is a
finding like `hollow`.

Not covered: a note without an input binds nobody (the master fixes it or not); the review's table is of the code
before the test loop; a function CodeWiki's graph does not see is not reviewed.
"""

from __future__ import annotations

import hashlib

from tak.boundary import design
from tak.core import evidence, lexical
from tak.core.util import TakError, read_json, slug, write_json
from tak.run.codefiles import production_files
from tak.run.ws import Workspace
from tak.source import moduletree
from tak.source.tree import ModuleTree, component_file
from tak.testing.acceptance.base import REVIEW
from tak.testing.target import symbols
from tak.testing.target.symbols import defines
from tak.units.plan import Unit, build_units, file_tokens, ownership, unit_files
from tak.units.plannames import item_name

PHASE = "review"
KINDS = ("function", "method", "constructor")       # CodeWiki component kinds that hold code that runs
VERDICTS = {"done": "translated: the target does what the source does",
            "hollow": "the target item exists but does not do the source's work (made-up value, input ignored or "
                      "thrown away, main branch left out)",
            "missing": "no target code does this function's work",
            "not_needed": "the target needs no code for it (the language or a library does it); say why"}
NEEDS_TARGET = ("done", "hollow")
LAYER = "layer."                                    # a layer batch's id: layer.<unit>
LAYER_VERDICTS = {"forwards": "converts values and calls the new code (`target`: the item of the translated code it "
                              "calls); keeping an old name, field or error the callers read counts, when its value "
                              "comes from the new code's state",
                  "works": "does work the new code should do (parses, computes, decides, keeps state the old code "
                           "kept): a kept suite through it would measure the layer, not the new code"}
FINDING = ("hollow", "missing", "works")            # verdicts that are findings


def rdir(ws: Workspace):
    return ws.tak / "review"


def draft_path(ws: Workspace, bid: str):
    return rdir(ws) / "draft" / f"{slug(bid)}.json"


def answer_path(ws: Workspace, bid: str):
    return rdir(ws) / f"{slug(bid)}.json"


def _code_lines(text: str, style) -> int:
    return sum(1 for line in lexical.strip(text or "", style).splitlines() if line.strip())


def assign(ws: Workspace, tree: ModuleTree) -> tuple[dict[str, list[str]], list[str]]:
    """({unit: its source functions}, units left out). A unit translates every function in its source files
    (CodeWiki's graph: its module tree lists only some of a file's components, e.g. 234 of lua's 1,120 functions);
    a unit with no `sources` has its node's files. A function of a file two units list goes to the one whose node
    the tree gives it, else the first. Left out: the units of a node split by a plan that says no unit's `sources`
    (each would claim all the node's files; nothing says which unit wrote which function)."""
    units = [u for u in build_units(ws, tree) if u.kind == "impl"]
    per_node: dict[str, list[Unit]] = {}
    for u in units:
        per_node.setdefault(u.node, []).append(u)
    left = [u.id for us in per_node.values() if len(us) > 1 and all(u.sources is None for u in us) for u in us]
    by_file: dict[str, list[Unit]] = {}
    for u in units:
        if u.id not in left:
            for f in unit_files(ws, tree, u):
                by_file.setdefault(f, []).append(u)
    out: dict[str, list[str]] = {u.id: [] for u in units if u.id not in left}
    for c in sorted(tree.graph, key=lambda c: (component_file(c), (tree.graph[c] or {}).get("start_line") or 0)):
        f = component_file(c)
        if f not in by_file or (tree.graph[c] or {}).get("component_type") not in KINDS \
                or (tree.migrate and f not in tree.migrate):
            continue
        cands = by_file[f]
        out[next((u for u in cands if u.node == tree.full_owner.get(c)), cands[0]).id].append(c)
    # a file the unit translates that CodeWiki's graph has nothing of (a header of macros, a language it does not
    # read): the file itself is one item, so no unit's code goes unread. A file of types only has no item (as before)
    seen = {component_file(c) for c in tree.graph}
    for f, cands in sorted(by_file.items()):
        if f not in seen and (not tree.migrate or f in tree.migrate):
            out[cands[0].id].append(f)
    return out, left


def batches(ws: Workspace, tree: ModuleTree | None = None) -> list[dict]:
    """[{"id", "unit", "functions"}]: each impl unit's functions in source order, cut every leaf_token_budget
    tokens (the planner's measure of what one agent reads well)."""
    tree = tree or moduletree.tree(ws)
    cap = ws.config["leaf_token_budget"]
    out = []
    for uid, fns in assign(ws, tree)[0].items():
        cuts: list[list[str]] = []
        size = 0
        sizes = file_tokens(ws, tree, [c for c in fns if is_file_item(c)])
        for c in fns:
            t = sizes[c] if c in sizes else tree.component_tokens(c)
            if not cuts or (size + t > cap and cuts[-1]):
                cuts.append([])
                size = 0
            cuts[-1].append(c)
            size += t
        for k, part in enumerate(cuts, 1):
            out.append({"id": uid if len(cuts) == 1 else f"{uid}.{k}", "unit": uid, "functions": part})
    return out + layer_batches(ws, tree)


def layer_batches(ws: Workspace, tree: ModuleTree) -> list[dict]:
    """One batch per unit that owns layer files (the boundary-designer's `layer_files` there now): does the layer only
    forward? Its "functions" are the layer files; the reviewer names the items."""
    files = [f for f in design.layer_files(ws) if (ws.target / f).is_file()]
    if not files:
        return []
    owners, _ = ownership(ws, tree, strict=False)
    by: dict[str, list[str]] = {}
    for f in files:
        if f in owners:
            by.setdefault(owners[f], []).append(f)
    return [{"id": f"{LAYER}{slug(u)}", "unit": u, "functions": sorted(fs), "layer": True} for u, fs in sorted(by.items())]


def is_file_item(c: str) -> bool:
    """A review item that is a whole source file (no `::`): CodeWiki's graph has nothing of it."""
    return "::" not in c


def _batch(ws: Workspace, bid: str, tree: ModuleTree | None = None) -> dict | None:
    return next((b for b in batches(ws, tree) if b["id"] == bid), None)


def _units(ws: Workspace, tree: ModuleTree) -> dict[str, Unit]:
    return {u.id: u for u in build_units(ws, tree)}


def digest(ws: Workspace, u: Unit) -> str:
    """What a review read: the unit's own target files, as they are now."""
    h = hashlib.sha256()
    for f in sorted(u.owned_files):
        p = ws.target / f
        h.update(f.encode() + b"\0" + (p.read_bytes() if p.is_file() else b"<none>") + b"\0")
    return h.hexdigest()[:16]


def fn_body_lines(ws: Workspace, f: str, name: str, defs=None) -> int | None:
    """Code lines of the longest item called `name` (`A::fmt`: of A) in target file f, from its definition to the
    end of its body: the item's own text as the target's symbols tool or the parser gives it
    (tak/testing/target/symbols.py). None when no such item has a body."""
    defs = defs or symbols.Defs(ws)
    hits = defs.items(f, name)
    if not hits:
        return None
    # a function first; a module of the same name is never its body
    hits = [it for it in hits if it["kind"] == "fn"] or [it for it in hits if it["kind"] != "module"]
    bodies = [n for it in hits for n, empty in [defs.body(it)] if empty is not None]
    return max(bodies) if bodies else None


def function_info(ws: Workspace, tree: ModuleTree, c: str) -> dict:
    g = tree.graph.get(c) or {}
    return {"lines": f"{g.get('start_line')}-{g.get('end_line')}" if g.get("start_line") else "",
            "code_lines": _code_lines(g.get("source_code") or "", ws.profile.source)}


def _target_problems(ws: Workspace, c: str, target, files: set[str], defs=None) -> tuple[list[str], str, str]:
    """(problems, file, item) of a `<file>::<item>` the answer names (item: `fmt`, or `A::fmt` for A's)."""
    if not isinstance(target, str) or "::" not in target:
        return [f"{c}: target must be \"<file>::<item>\" (a target file and the item in it), got {target!r}"], "", ""
    f, _, item = target.partition("::")
    if f not in files:
        return [f"{c}: target file {f} is not a code file of the target (paths are relative to {ws.target})"], f, item
    if not defines(ws, f, item, defs):
        seen = (f"; `tak symbols {f} --ws {ws.top.root}` lists the items tak sees there"
                if defs is not None and defs.by else "")
        return [f"{c}: {f} does not define `{item_name(item)}`{seen}"], f, item
    return [], f, item


def check_layer_answer(ws: Workspace, b: dict, ans, defs=None) -> tuple[list[str], dict]:
    """(problems, counts) of a layer batch's answer: each layer file has an item; each item's name is in its file (a
    word of it: the layer may be in any language); a `forwards` item names an item the translated code (the target's
    code files, not the layer's) defines; a `works` item says why."""
    if not isinstance(ans, dict) or not isinstance(ans.get("functions"), dict):
        return ['the answer must be {"functions": {"<layer file>::<item>": {"verdict": ...}}}'], {}
    got, want = ans["functions"], set(b["functions"])
    probs = [f"{f}: no item of it is judged (name each function, class or block of it that runs)"
             for f in sorted(want) if not any(k.partition("::")[0] == f for k in got)]
    layer = set(design.layer_files(ws))
    core = {x for f in production_files(ws) if (x := f.relative_to(ws.target).as_posix()) not in layer}
    counts = dict.fromkeys(LAYER_VERDICTS, 0)
    for k, v in got.items():
        f, _, item = k.partition("::")
        if f not in want or not item:
            probs.append(f"{k}: an item of a layer file of this batch, \"<layer file>::<item>\" ({sorted(want)})")
            continue
        text = (ws.target / f).read_text(errors="replace") if (ws.target / f).is_file() else ""
        if not evidence.word(item_name(item)).search(text):
            probs.append(f"{k}: `{item_name(item)}` is not a word of {f}")
        if not isinstance(v, dict) or v.get("verdict") not in LAYER_VERDICTS:
            probs.append(f"{k}: verdict must be one of {', '.join(LAYER_VERDICTS)}")
            continue
        counts[v["verdict"]] += 1
        if v["verdict"] == "works" and not str(v.get("reason") or "").strip():
            probs.append(f"{k}: a works verdict says why (\"reason\": what work it does that the new code should)")
        if v["verdict"] == "forwards":
            probs += _target_problems(ws, k, v.get("target"), core, defs)[0]
    return probs, counts


def check_answer(ws: Workspace, b: dict, ans, defs=None) -> tuple[list[str], dict]:
    """(problems, counts) of a batch's answer."""
    if b.get("layer"):
        return check_layer_answer(ws, b, ans, defs)
    tree = moduletree.tree(ws)
    rc = ws.config["review"]
    if not isinstance(ans, dict) or not isinstance(ans.get("functions"), dict):
        return ['the answer must be {"functions": {"<file>::<name>": {"verdict": ...}}}'], {}
    got = ans["functions"]
    want = b["functions"]
    probs = [f"{c}: no verdict" for c in want if c not in got]
    probs += [f"{c}: not a function of this batch (answer only the ones the brief lists)" for c in got if c not in want]
    files = {f.relative_to(ws.target).as_posix() for f in production_files(ws)}
    defs = defs or symbols.Defs(ws)
    counts = dict.fromkeys(VERDICTS, 0)
    for c in want:
        v = got.get(c)
        if v is None:
            continue
        if not isinstance(v, dict) or v.get("verdict") not in VERDICTS:
            probs.append(f"{c}: verdict must be one of {', '.join(VERDICTS)}")
            continue
        verdict = v["verdict"]
        counts[verdict] += 1
        reason = str(v.get("reason") or "").strip()
        if verdict != "done" and not reason:
            probs.append(f"{c}: a {verdict} verdict says why (\"reason\": what the source does that the target "
                         "does not, or why the target needs no code)")
        if verdict not in NEEDS_TARGET:
            continue
        tp, f, item = _target_problems(ws, c, v.get("target"), files, defs)
        probs += tp
        if tp or verdict != "done" or str(v.get("short_ok") or "").strip():
            continue
        src = function_info(ws, tree, c)["code_lines"]
        name = item_name(item)
        body = fn_body_lines(ws, f, item, defs)
        if body is not None and src >= rc["short_min_lines"] and body < rc["short_ratio"] * src:
            probs.append(f"{c}: done, but `{name}` in {f} is {body} code lines against the source's {src}: read it "
                         "again; if it really does the same work, say how in \"short_ok\" (it calls X, the "
                         "language does Y), else it is hollow")
    return probs, counts


def verify(ws: Workspace, bid: str) -> dict:
    tree = moduletree.tree(ws)
    b = _batch(ws, bid, tree)
    if b is None:
        return ws.write_receipt(PHASE, bid, False, {"errors": [f"unknown review batch {bid}"]})
    ans, bad = ws.read_answer(PHASE, bid, draft_path(ws, bid))
    if bad:
        return bad
    defs = symbols.Defs(ws)
    probs, counts = check_answer(ws, b, ans, defs)
    if probs:
        return ws.write_receipt(PHASE, bid, False, {"errors": probs[:60], "problems": len(probs), **defs.receipt()})
    u = _units(ws, tree)[b["unit"]]
    found = [{"function": c, **{k: v[k] for k in ("verdict", "target", "reason") if v.get(k)}}
             for c, v in ans["functions"].items() if v["verdict"] in FINDING]
    for f in found:                              # the input an acceptance case is written from (optional)
        if str(ans["functions"][f["function"]].get("input") or "").strip():
            f["input"] = str(ans["functions"][f["function"]]["input"]).strip()
    write_json(answer_path(ws, bid), ans)
    return ws.write_receipt(PHASE, bid, True, {"errors": [], "checked_with": digest(ws, u), "counts": counts,
                                               "findings": found, **defs.receipt()})


def findings(ws: Workspace, unit: str, tree: ModuleTree | None = None, bs: list[dict] | None = None) -> list[dict]:
    """The findings of a unit's batches: functions found hollow or missing, layer items that work. `bs`: the
    batches, for a caller that asks unit after unit (making them reads every unit's files against the whole graph)."""
    out = []
    for b in batches(ws, tree) if bs is None else bs:
        if b["unit"] == unit and (r := ws.receipt(PHASE, b["id"])) and r.get("ok"):
            out += r.get("findings") or []
    return out


def case_findings(ws: Workspace, tree: ModuleTree | None = None) -> dict[str, list[dict]]:
    """{acceptance unit `acc.review.<unit>`: the unit's findings that name an input}: what the review found and can
    be shown by running something. Empty when the review is off or found nothing."""
    if not ws.config["review"]["on"]:
        return {}
    try:
        tree = tree or moduletree.tree(ws)
        bs = batches(ws, tree)
        units = sorted({b["unit"] for b in bs})
    except TakError:
        return {}
    out = {}
    for uid in units:
        fs = [f for f in findings(ws, uid, tree, bs) if f.get("input")]
        if fs:
            out[f"{REVIEW}{slug(uid)}"] = [{**f, "unit": uid} for f in fs]
    return out


def summary(ws: Workspace) -> dict:
    """Per unit: verdict counts, its findings (each with `changed`: the unit's files changed since the batch was
    read), the not-needed list, batches never reviewed."""
    try:
        tree = moduletree.tree(ws)
        bs = batches(ws, tree)
        units_ = _units(ws, tree)
    except TakError:                         # no docs or plan yet
        return {}
    units: dict[str, dict] = {}
    now_: dict[str, str] = {}
    for b in bs:
        e = units.setdefault(b["unit"], {"functions": 0, **dict.fromkeys(VERDICTS, 0), "findings": [],
                                         "not_needed_list": [], "unreviewed": []})
        e["functions"] += 0 if b.get("layer") else len(b["functions"])   # a layer batch's are files, not functions
        r = ws.receipt(PHASE, b["id"])
        if not (r and r.get("ok")):
            e["unreviewed"].append(b["id"])
            continue
        for k, n in (r.get("counts") or {}).items():
            e[k] = e.get(k, 0) + n
        if (fs := r.get("findings") or []) and b["unit"] in units_ and b["unit"] not in now_:
            now_[b["unit"]] = digest(ws, units_[b["unit"]])
        e["findings"] += [{**f, "changed": r.get("checked_with") != now_.get(b["unit"])} for f in fs]
        ans = read_json(answer_path(ws, b["id"]), default={}).get("functions") or {}
        e["not_needed_list"] += [{"function": c, "reason": v.get("reason", "")} for c, v in ans.items()
                                 if isinstance(v, dict) and v.get("verdict") == "not_needed"]
    return units


def unreviewed(ws: Workspace, tree: ModuleTree) -> list[str]:
    """Implementation units the review has nothing to read for, each with why: a unit of a plan that names no
    `sources` (left out by assign), a unit of new code with no spec item. Booked, never skipped in silence."""
    fns, left = assign(ws, tree)
    out = [f"{u}: its node is split by a plan that names no unit's sources, so no function is the unit's" for u in left]
    out += [f"{u}: it translates no source file and writes no spec item" for u, fs in sorted(fns.items()) if not fs]
    return out


def left_out(ws: Workspace) -> list[str]:
    """Units the review cannot judge (assign): their node is split by a plan that names no unit's sources."""
    try:
        return assign(ws, moduletree.tree(ws))[1]
    except TakError:
        return []


def workspaces(ws: Workspace) -> list[tuple[str, Workspace]]:
    """[(module id or "", its workspace)] of a repo: the top itself, then each module of a repo split into modules
    (each module reviews its own units in its own implement phase)."""
    top = ws.top
    return [("", top), *((w.module, w) for w in top.module_spaces())]


def totals(ws: Workspace) -> dict:
    """The run log's numbers of the whole repo: the sum over its modules."""
    parts = [t for _, w in workspaces(ws) if (t := _totals(w))]
    if len(parts) < 2:
        return parts[0] if parts else {}
    return {k: sum(t.get(k, 0) for t in parts) for k in {k for t in parts for k in t}}


def _totals(ws: Workspace) -> dict:
    """One workspace's numbers: functions per verdict, units with findings, batches never reviewed."""
    units = summary(ws)
    if not units:
        return {}
    return {"functions": sum(e["functions"] for e in units.values()),
            **{k: sum(e[k] for e in units.values()) for k in VERDICTS},
            "units_with_findings": sum(1 for e in units.values() if e["findings"]),
            "unreviewed_batches": sum(len(e["unreviewed"]) for e in units.values()),
            "units_left_out": len(left_out(ws))}
