"""Splitting a repo over the module budget into modules: the top-down split rounds, each checked (a block's parts,
an agent's groups, the links between them). The modules they make, their edges and order, and modules.json are
tak/source/analyze/split_finish.py; the re-split of a module that failed is tak/source/analyze/resplit.py."""

from __future__ import annotations

from collections import defaultdict
from pathlib import Path

from tak.core import checks, evidence, itemcheck
from tak.core.util import NotJson, TakError, mtime, now, read_json, write_json
from tak.run.ws import Workspace
from tak.source.analyze.base import (
    CONFIDENCE,
    MODULE_ID,
    PHASE,
    SPLIT,
    adir,
    files_with,
)
from tak.source.analyze.links import (
    OWN,
    _dkey,
    _examples,
    code_files,
    crossing,
    files_of_part,
    has_subfolders,
    is_folder_part,
    names_path,
    part_links,
    part_stats,
    parts_of_dir,
    side_finder,
)
from tak.source.tree import scc_condense


# ---------------------------------------------------------------- split rounds (a repo over the module budget)
# A block (the repo root, or a group a round made that is still over the budget) is split by one agent unit
# `split.<block>` that sees only the block's parts: its sub-folders with code to migrate and its own files; a folder
# it opens gives its sub-folders, or its files when it has none (a file is the smallest piece).
# The links between the parts are a draft read in the code (include / import lines, names); the agent adds the ones
# it misses (`links_added`, with the lines) and drops the ones that are wrong (`links_dropped`), and may give the
# order of its groups. tak measures, decides when a block needs a round, checks what the steps after read (every
# part in one group, no cycle on the links as the agent left them, cited lines that are there), and makes the
# edges, surfaces, tests and order of the final modules (finish_split).
def answer_path(ws: Workspace, bid: str) -> Path:
    """A round's answer: {"open": [folders], "groups": [{"id", "parts", "purpose", "reason", "confidence",
    "over_budget_reason"?, "unlinked"?, "tests"?}], "deferred": [{"from", "to", "reason", "confidence"}],
    "not_carried": [...], "links_added": [{"from_file", "to_file", "at", "why",
    "names"?}], "links_dropped": [{"from", "to", "why"}], "order"?: [group ids, called first]} (from / to: group
    ids)."""
    return adir(ws.top) / "split" / f"{bid}.json"


def round_uid(bid: str) -> str:
    return f"{SPLIT}.{bid}"


def _descend(ws: Workspace, parts: list[str]) -> list[str]:
    """One folder with sub-folders stands for its parts, one folder with none for its files (tak does it, no
    round)."""
    while len(parts) == 1:
        if has_subfolders(ws, parts[0]):
            parts = parts_of_dir(ws, _dkey(parts[0]))
        elif is_folder_part(parts[0]) and len(fs := files_of_part(ws, parts[0])) > 1:
            parts = fs
        else:
            break
    return parts


def _lines(ws: Workspace, parts: list[str]) -> int:
    return sum(v["lines"] for v in part_stats(ws, parts).values())


def _no_split(ws: Workspace, parts: list[str]) -> str:
    return "cannot be split: " + (f"one file of code ({parts[0]})" if parts else "no code")


def _answer(ws: Workspace, bid: str) -> dict:
    """A round's answer as `walk` takes it: {} when there is none, when the file is no JSON, and when it holds no
    object. Its block is then open, and the round's own check (verify_block) says what is wrong with the file: `walk`
    runs inside `tak next` before any unit is settled, so an error here would stop the run, not fail the round."""
    try:
        a = read_json(answer_path(ws, bid), default={})
    except NotJson:
        return {}
    return a if isinstance(a, dict) else {}


def read_round(ws: Workspace, bid: str) -> list[dict]:
    """A round's answer as walk and finish_split read it: its groups, each an id and parts, every part of the block
    in exactly one group. Raises when they could not (tak/run/trust.py: then the block is one module)."""
    a = read_json(answer_path(ws.top, bid), default={})
    gs = a.get("groups") if isinstance(a, dict) else None
    if not isinstance(gs, list) or not gs:
        raise TakError(f"{answer_path(ws.top, bid)} holds no list of groups")
    seen: dict[str, str] = {}
    for g in gs:
        if not (isinstance(g, dict) and isinstance(g.get("id"), str) and MODULE_ID.match(g["id"])
                and isinstance(g.get("parts"), list) and g["parts"]):
            raise TakError(f"a group with no id or no parts: {str(g)[:200]}")
        for p in g["parts"]:
            if p in seen:
                raise TakError(f"part {p} is in groups {seen[p]} and {g['id']}")
            seen[p] = g["id"]
    r = ws.top.receipt(PHASE, round_uid(bid)) or {}
    if r.get("parts") and (miss := [p for p in r["parts"] if p not in seen]):
        raise TakError(f"parts of the block in no group: {miss[:10]}")
    return gs


def walk(ws: Workspace) -> dict:
    """The split as the answers on disk make it, from the root down: {"modules": [...], "rounds": {block: parts}
    (blocks that need a round), "open": [blocks whose round has not passed], "answers": {block: answer}}. Each
    module: {"id", "parts", "lines", "lineage": [[block, group id], ...], round fields}. Applied re-splits
    (state resplit_from) replace their module last."""
    ws = ws.top
    budget = int(ws.config["analyze"]["module_budget"])
    cap = int(ws.config["analyze"].get("split_rounds", 6))
    out: dict = {"modules": [], "rounds": {}, "open": [], "answers": {}, "lineage": {}}
    queue: list[tuple[str, list[str], list, dict | None]] = [("root", parts_of_dir(ws, "."), [], None)]
    while queue:
        bid, parts, lineage, grp = queue.pop(0)
        parts = _descend(ws, parts)
        lines = _lines(ws, parts)
        mod = {"id": grp["id"] if grp else "root", "parts": parts, "lines": lines, "lineage": lineage,
               **{k: grp[k] for k in ("purpose", "reason", "confidence", "over_budget_reason", "unlinked", "tests")
                  if grp and k in grp}}
        if lines <= budget:
            out["modules"].append(mod)
            continue
        r = ws.receipt(PHASE, round_uid(bid))
        why = (_no_split(ws, parts) if len(parts) < 2 else
               f"{len(lineage)} rounds deep (analyze.split_rounds)" if len(lineage) >= cap else
               grp.get("over_budget_reason") or grp.get("reason") if grp and grp.get("whole") else
               "its split round could not be read after every try (the rules' draft: the block is one module)"
               if r and r.get("state") == "warned" and (r.get("settled") or {}).get("how") == "draft"
               and r.get("parts", parts) == parts else "")
        if why:
            out["modules"].append({**mod, "over_budget_reason": why})
            continue
        out["rounds"][bid] = parts
        out["lineage"][bid] = lineage
        a = _answer(ws, bid)
        if not (r and r.get("ok") and r.get("parts") == parts and isinstance(a.get("groups"), list)):
            out["open"].append(bid)
            continue
        out["answers"][bid] = a
        groups = [g for g in a["groups"] if isinstance(g, dict)]
        for g in groups:
            g = {**g, "whole": len(groups) == 1}
            queue.append((g["id"], list(g["parts"]), [*lineage, [bid, g["id"]]], g))
    for m in ws.state.get("resplit_from", []):
        a = _answer(ws, f"resplit.{m}")
        old = next((x for x in out["modules"] if x["id"] == m), None)
        if not isinstance(a.get("groups"), list) or old is None:
            continue
        out["answers"][f"resplit.{m}"] = a
        out["modules"].remove(old)
        for g in a.get("groups", []):
            lines = _lines(ws, g["parts"])
            out["modules"].append({"id": g["id"], "parts": g["parts"], "lines": lines,
                                   "lineage": [*old["lineage"], [f"resplit.{m}", g["id"]]],
                                   **{k: g[k] for k in ("purpose", "reason", "confidence", "unlinked", "tests")
                                      if k in g},
                                   **({"over_budget_reason": g.get("over_budget_reason")
                                       or "made by a re-split (no more rounds)"} if lines > budget else {})})
    return out


def _group_links(inner: dict[tuple[str, str], int], gof: dict[str, str]) -> dict[tuple[str, str], int]:
    out: dict[tuple[str, str], int] = defaultdict(int)
    for (a, b), n in inner.items():
        if a in gof and b in gof and gof[a] != gof[b]:
            out[(gof[a], gof[b])] += n
    return dict(out)


def backward_order(nodes: list[str], w: dict[tuple[str, str], int]) -> tuple[list[str], float]:
    """A good order (called first) of nodes with weighted links (from uses to): a greedy feedback-arc pass; and
    the share of the link weight that points backwards in it (what would have to wait to the end)."""
    left, order = set(nodes), []
    out_w = {n: {b: x for (a, b), x in w.items() if a == n} for n in nodes}
    in_w = {n: {a: x for (a, b), x in w.items() if b == n} for n in nodes}
    while left:
        # a node that uses nothing left goes first; else the one whose links to the rest weigh least
        n = min(sorted(left), key=lambda v: (sum(x for b, x in out_w[v].items() if b in left)
                                             - sum(x for a, x in in_w[v].items() if a in left)))
        order.append(n)
        left.discard(n)
    pos = {n: i for i, n in enumerate(order)}
    total = sum(w.values())
    back = sum(x for (a, b), x in w.items() if pos[b] > pos[a])
    return order, (back / total if total else 0.0)


def _pieces(parts: list[str], inner: dict[tuple[str, str], int]) -> list[list[str]]:
    """The parts in pieces that link to each other (either way)."""
    up = {p: p for p in parts}

    def root(p):
        while up[p] != p:
            p = up[p]
        return p
    for (a, b) in inner:
        if a in up and b in up:
            up[root(a)] = root(b)
    out: dict[str, list[str]] = defaultdict(list)
    for p in parts:
        out[root(p)].append(p)
    return list(out.values())


def _check_round(ws: Workspace, parts: list[str], a, taken: set[str]) -> tuple[list[str], dict]:
    """A round's answer against its block's parts: (problems, {"parts" after opening, "groups", ...}). The problems
    are what the steps after need (protocol): every part in one group, ids, no cycle on the links as the agent left
    them (the draft's, less `links_dropped`, plus `links_added`), an order that fits them, citations that are there.
    What only weighs the answer by the draft's rules is advice (lint): parts in one group
    with no link, the deferred names over the cap, a group with no purpose or reason."""
    budget = int(ws.config["analyze"]["module_budget"])
    if not isinstance(a, dict) or not isinstance(a.get("groups"), list):
        return ['the answer must hold {"open": [...], "groups": [...], "deferred": [...]}'], {}
    after, probs = _opened(ws, parts, a)
    groups = [g for g in a["groups"] if isinstance(g, dict)]
    gof, ids, gprobs = _group_problems(ws, groups, after, taken)
    probs += gprobs
    if left := [p for p in after if p not in gof]:
        probs.append(f"{len(left)} parts are in no group: {left[:20]}")
    inner, _ = part_links(ws, after)
    draft_gl = _group_links(inner, gof)
    sides = {gid: [p for p in after if gof.get(p) == gid] for gid in ids}
    add_probs, added = _links_added(ws, a, sides)
    probs += add_probs
    drop_probs, dropped_pairs = _links_dropped(ws, a, draft_gl)
    probs += drop_probs
    gl = {k: n for k, n in draft_gl.items() if k not in dropped_pairs}
    for k, fs in added.items():
        gl[k] = gl.get(k, 0) + len(fs)
    _lint_groups(ws, groups, gof, inner, after, budget)
    deferred, dprobs = _deferred_problems(a, gl)
    probs += dprobs
    total = sum(gl.values())
    share = sum(gl[k] for k in deferred if k in gl) / total if total else 0.0     # reported only
    nc_probs, dropped = _not_carried(ws, a, gl, sides)
    probs += nc_probs
    carried, names, cap = _deferred_names(ws, gl, sides, deferred, added, dropped)
    probs += _cycle_problems(ids, gl, deferred)
    probs += _order_problems(a, ids, gl, deferred)
    return probs, {"after_open": after, "groups": ids, "deferred_share": round(share, 3),
                   "deferred_names": len(names), "deferred_types": sum(1 for n in names if any(
                       x.get(n) == "type" for x in carried.values())),
                   "deferred_links": {f"{x} -> {y}": len(v) for (x, y), v in carried.items()},
                   "deferred_list": sorted(names)[:cap + 1],
                   "not_carried": sum(len(v) for v in dropped.values()),
                   "links_added": sum(len(v) for v in added.values()), "links_dropped": len(dropped_pairs)}


def _opened(ws: Workspace, parts: list[str], a: dict) -> tuple[list[str], list[str]]:
    """The block's parts after the answer's "open" (a folder for its sub-folders, else its files), and the problems
    of what it opens."""
    probs: list[str] = []
    after = list(parts)
    for o in a.get("open") or []:
        if o not in after:
            probs.append(f"open: {o} is not a part of this block (parts: {parts[:30]})")
        elif not is_folder_part(o):
            probs.append(f"open: {o} is one file: there is nothing inside it to open")
        elif has_subfolders(ws, o):
            after.remove(o)
            after += parts_of_dir(ws, _dkey(o))
        elif len(fs := files_of_part(ws, o)) > 1:
            after.remove(o)
            after += fs
        else:
            probs.append(f"open: {o} holds one file of code: keep it as it is")
    return after, probs


def _group_problems(ws: Workspace, groups: list[dict], after: list[str], taken: set[str]
                    ) -> tuple[dict[str, str], list[str], list[str]]:
    """The answer's groups: (the group of each part, the ids in order, the problems). A group with no purpose or
    reason is advice."""
    probs: list[str] = []
    gof: dict[str, str] = {}
    ids: list[str] = []
    for i, g in enumerate(groups):
        gid = g.get("id")
        where = f"groups[{i}] ({gid or 'no id'})"
        if not isinstance(gid, str) or not MODULE_ID.match(gid):
            probs.append(f'{where}: "id" must be lower case letters, digits and _ (e.g. "core", "cli_tools")')
        elif gid in ids or gid in taken:
            probs.append(f"{where}: the id is already used (by this answer, another round, or a module): pick another")
        ids.append(str(gid))
        ps = g.get("parts")
        if not isinstance(ps, list) or not ps:
            probs.append(f'{where}: "parts" must list parts of this block')
            ps = []
        for p in ps:
            if p not in after:
                probs.append(f"{where}: {p} is not a part of this block. A part is a folder (`dir/`), a folder's "
                             f"own files (`dir/{OWN}`), or a file; open a folder (`open`) to use its sub-folders, "
                             "or its files when it has no sub-folders")
            elif p in gof:
                probs.append(f"{where}: {p} is already in group {gof[p]}: every part in exactly one group")
            else:
                gof[p] = str(gid)
        if not str(g.get("purpose", "")).strip() or not str(g.get("reason", "")).strip():
            checks.fail(ws, "split.group_form", str(gid), f'{where}: give its "purpose" and the "reason" these parts '
                                                          "go together")
        if g.get("confidence") not in CONFIDENCE:
            probs.append(f'{where}: "confidence" must be one of {", ".join(CONFIDENCE)}')
        for t in g.get("tests") or []:
            if not isinstance(t, str) or not (ws.source / t).exists():
                probs.append(f"{where}: tests: {t} is no file or folder of the source")
    return gof, ids, probs


def _lint_groups(ws: Workspace, groups: list[dict], gof: dict[str, str], inner: dict, after: list[str],
                 budget: int) -> None:
    """Advice on the groups by the draft's links: parts in one group that do not include each other, with no word
    in "unlinked"; one group holding the whole block (`after`), over the budget, with no "over_budget_reason"."""
    for i, g in enumerate(groups):
        ps = [p for p in g.get("parts") or [] if p in gof and gof[p] == g.get("id")]
        if len(_pieces(ps, inner)) > 1 and not str(g.get("unlinked", "")).strip():
            checks.fail(ws, "split.unlinked", str(g.get("id")),
                        f'groups[{i}] ({g.get("id")}): its parts do not include each other in the draft '
                        f'({_pieces(ps, inner)}): say why they go together in "unlinked" (it is shown first in the '
                        "review)")
    if len(groups) == 1 and _lines(ws, after) > budget and not str(groups[0].get("over_budget_reason", "")).strip():
        checks.fail(ws, "split.group_form", str(groups[0].get("id")),
                    'one group holds the whole block, over the budget: give "over_budget_reason" (why it cannot be '
                    "split), or split it")


def _deferred_problems(a: dict, gl: dict) -> tuple[set[tuple[str, str]], list[str]]:
    """The answer's "deferred" links (each a link between two of its groups, with a reason and a confidence): (the
    pairs, the problems)."""
    probs: list[str] = []
    deferred: set[tuple[str, str]] = set()
    for i, d in enumerate(a.get("deferred") or []):
        k = (d.get("from"), d.get("to")) if isinstance(d, dict) else (None, None)
        if k not in gl:
            probs.append(f"deferred[{i}] ({k[0]} -> {k[1]}): no link from group {k[0]} to group {k[1]}")
        elif not str(d.get("reason", "")).strip() or d.get("confidence") not in CONFIDENCE:
            probs.append(f'deferred[{i}] ({k[0]} -> {k[1]}): give the "reason" it can wait to the end and a '
                         f'"confidence" ({", ".join(CONFIDENCE)})')
        deferred.add(k)
    return deferred, probs


def _deferred_names(ws: Workspace, gl: dict, sides: dict[str, list[str]], deferred: set, added: dict,
                    dropped: dict) -> tuple[dict, set[str], int]:
    """The names each deferred link carries (the draft's, less the answer's `not_carried`, plus the names of its
    added links), and advice when they are over analyze.max_deferred_names: (names per link, all the names, the
    cap)."""
    carried = {k: {n: x for n, x in v.items() if n not in dropped.get(k, {})}
               for k, v in crossing(ws, sides, sorted(k for k in deferred if k in gl)).items()}
    for k in deferred:
        for x in (added.get(k) or []):
            for n in x.get("names") or []:
                carried.setdefault(k, {})[n] = "symbol"
    names = {n for x in carried.values() for n in x}
    cap = int(ws.config["analyze"].get("max_deferred_names", 100))
    if len(names) > cap:
        checks.fail(ws, "split.deferred_cap", "names",
                    f"the deferred links carry {len(names)} names, over analyze.max_deferred_names ({cap}): a "
                    "deferred link's names are used through the old code until the final wire, so defer only "
                    "links that carry few; merge groups that need each other instead. Per deferred link: "
                    + "; ".join(f"{x} -> {y} {len(v)} ({_examples(v, 8)})" for (x, y), v in
                                sorted(carried.items(), key=lambda kv: -len(kv[1]))))
    return carried, names, cap


def cycles(ids: list[str], links) -> tuple[dict[str, set[str]], list[list[str]]]:
    """The graph of `links` ((from, to) pairs, the ones that do not wait) over the nodes `ids`, and its parts
    (scc_condense: a part of more than one node is a cycle)."""
    graph: dict[str, set[str]] = defaultdict(set)
    for (x, y) in links:
        graph[x].add(y)
    _, comps = scc_condense(ids, {n: graph[n] for n in ids})
    return graph, comps


def _cycle_problems(ids: list[str], gl: dict, deferred: set) -> list[str]:
    """Groups that use each other in a cycle over the links that do not wait."""
    _, comps = cycles(ids, [k for k in gl if k not in deferred])
    out = []
    for c in comps:
        if len(c) > 1:
            ring = sorted(((x, y, n) for (x, y), n in gl.items() if x in c and y in c), key=lambda t: t[2])
            out.append(f"the groups {sorted(c)} use each other in a cycle (links, lightest first: "
                       f"{', '.join(f'{x} -> {y} {n}' for x, y, n in ring[:8])}): merge them, defer a weak link, "
                       "or drop a link the draft read wrong (`links_dropped`)")
    return out


def _links_added(ws: Workspace, a: dict, sides: dict[str, list[str]]
                 ) -> tuple[list[str], dict[tuple[str, str], list[dict]]]:
    """A round's "links_added": a file of one group uses a file of another one, and the draft (include / import
    lines read by regexes) missed it (a call through a function pointer table, a name the regex does not read, a
    language with no profile, hints off). Each one cites lines of the `from` file that show it; tak checks the lines
    are there and the two files are code of two groups of this round. -> (problems, {(from group, to group): [the
    items]})."""
    raw = a.get("links_added")
    if raw is None:
        return [], {}
    if not isinstance(raw, list):
        return [checks.fail(ws, "split.link_added", "links_added", '"links_added" must be a list of {"from_file", '
                            '"to_file", "at": ["<file>:<line>"], "why"} (or leave it out)')], {}
    find, side = side_finder(sides)
    code = code_files(ws) or {f: {} for f in files_with(ws, "migrate")}
    probs: list[str] = []
    out: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for i, x in enumerate(raw):
        x = x if isinstance(x, dict) else {}
        ff, tf, at = x.get("from_file"), x.get("to_file"), x.get("at")
        where = f"links_added[{i}] ({ff} -> {tf})"
        bad = []
        ga = side.get(find(ff)) if isinstance(ff, str) and ff in code else None
        gb = side.get(find(tf)) if isinstance(tf, str) and tf in code else None
        if ga is None or gb is None:
            bad.append('"from_file" and "to_file" are files of code to migrate in this block')
        elif ga == gb:
            bad.append(f"both files are in group {ga}: a link inside a group is no edge")
        if not (at and itemcheck.strs(at)):
            bad.append('"at" lists <file>:<line> citations of the from file\'s lines that use the to file')
        else:
            bad += [e for c in at if (e := evidence.problem(ws, c, where=("source",)))]
            bad += [f"{c}: not a line of {ff}" for c in at if evidence.lines_of(c) and evidence.source_file(ws, c) != ff]
        if (ns := x.get("names")) is not None and not (isinstance(ns, list) and all(isinstance(n, str) and n
                                                                                      for n in ns)):
            bad.append('"names" (optional) lists the names the from file uses of the to file')
        if bad:
            probs.append(checks.fail(ws, "split.link_added", f"{ff}->{tf}", f"{where}: " + "; ".join(bad[:5])))
            continue
        if len(str(x.get("why", "")).strip()) < itemcheck.WHY_MIN:
            checks.fail(ws, "split.link_form", f"{ff}->{tf}", f'{where}: "why" says how the from file uses the to '
                                                               "file and why the draft missed it (a sentence)")
        out[(ga, gb)].append({"from_file": ff, "to_file": tf, "at": list(at), "why": str(x.get("why", "")).strip(),
                              **({"names": list(ns)} if ns else {})})
    return probs, dict(out)


def _links_dropped(ws: Workspace, a: dict, gl: dict) -> tuple[list[str], set[tuple[str, str]]]:
    """A round's "links_dropped": a link of the draft between two of its groups that is no use of one by the other
    (a regex read a comment, a name of the same spelling, an include the build never takes). -> (problems, the
    dropped pairs)."""
    raw = a.get("links_dropped")
    if raw is None:
        return [], set()
    if not isinstance(raw, list):
        return [checks.fail(ws, "split.link_dropped", "links_dropped", '"links_dropped" must be a list of {"from", '
                            '"to", "why"} (or leave it out)')], set()
    probs, out = [], set()
    for i, x in enumerate(raw):
        k = (x.get("from"), x.get("to")) if isinstance(x, dict) else (None, None)
        if k not in gl:
            probs.append(checks.fail(ws, "split.link_dropped", f"{k[0]}->{k[1]}",
                                     f"links_dropped[{i}] ({k[0]} -> {k[1]}): the draft has no link from group "
                                     f"{k[0]} to group {k[1]}"))
            continue
        if len(str(x.get("why", "")).strip()) < itemcheck.WHY_MIN:
            checks.fail(ws, "split.link_form", f"{k[0]}->{k[1]}", f'links_dropped[{i}] ({k[0]} -> {k[1]}): "why" '
                                                                 "says what the draft read and why it is no use (a "
                                                                 "sentence)")
        out.add(k)
    return probs, out


def _order_problems(a: dict, ids: list[str], gl: dict, deferred: set) -> list[str]:
    """A round's "order" (optional): its groups, each once, called first: a group comes after every group it uses
    over a link that does not wait (the mixed build of a module needs what it calls migrated)."""
    o = a.get("order")
    if o is None:
        return []
    if not (isinstance(o, list) and sorted(map(str, o)) == sorted(ids) and len(set(o)) == len(o)):
        return [f'"order" lists every group of this answer once, called first: {ids}']
    pos = {g: i for i, g in enumerate(o)}
    late = [f"{x} uses {y}" for (x, y) in sorted(gl) if (x, y) not in deferred and pos[y] > pos[x]]
    return [f'"order": {"; ".join(late[:8])}, so each comes after what it uses (or defer the link)'] if late else []


def _not_carried(ws: Workspace, a: dict, gl: dict, sides: dict[str, list[str]]
                 ) -> tuple[list[str], dict[tuple[str, str], dict[str, dict]]]:
    """A round's "not_carried": names the code's reading gave a link between two of its groups that the agent says
    the link does not carry (the `from` side's own local, a field, another library's name of the same spelling),
    each with lines of the `from` side's code that hold it. -> (problems, {(from, to): {name: item}} of the good
    ones): tak checks the name is one of the draft's and the lines are there, not what the word means."""
    raw = a.get("not_carried")
    if raw is None:
        return [], {}
    if not isinstance(raw, list):
        return [checks.fail(ws, "split.not_carried_shape", "not_carried",
                            '"not_carried" must be a list of {"from", "to", "name", "why", "at"} (or leave it out)')], {}
    links = sorted({k for x in raw if isinstance(x, dict) and (k := (x.get("from"), x.get("to"))) in gl})
    draft = crossing(ws, sides, links) if links else {}
    find, side = side_finder(sides)
    files: dict[str, set[str]] = defaultdict(set)
    for f in files_with(ws, "migrate"):
        if (p := find(f)) is not None:
            files[side[p]].add(f)
    probs: list[str] = []
    out: dict[tuple[str, str], dict[str, dict]] = {}
    item = itemcheck.ItemCheck(ws, "split.not_carried_shape", "split.not_carried_form")
    for i, x in enumerate(raw):
        x = x if isinstance(x, dict) else {}
        k, n = (x.get("from"), x.get("to")), x.get("name")
        where = f"not_carried[{i}] ({k[0]} -> {k[1]}: {n})"
        case = f"{k[0]}->{k[1]}:{n}"
        at = x.get("at")
        shape, form = [], []
        if k not in gl:
            shape.append(f"no link from group {k[0]} to group {k[1]} in this round")
        if not isinstance(n, str) or not n:
            shape.append('"name" is one name the link carries')
        elif k in out and n in out[k]:
            form.append("the same name of the same link again")
        if len(str(x.get("why", "")).strip()) < itemcheck.WHY_MIN:
            form.append('"why" says what the word is in the `from` code and why it is not the `to` group\'s name '
                        "(a sentence)")
        if not (at and itemcheck.strs(at)):
            shape.append('"at" lists <file>:<line> citations of the `from` group\'s code where the word is used')
        if not item.report(probs, case, where, shape, form):
            continue
        if n not in draft.get(k, {}):           # nothing of the draft to take out: the item says nothing
            checks.fail(ws, "split.not_carried_draft", case,
                        f"{where}: not a name this link carries in the draft (the names: "
                        f"{_examples(draft.get(k, {}), 8) or 'none'})")
            continue
        bad = [e for c in at if (e := evidence.cited(ws, c, case, where=("source",), contains=n))]
        bad += [f"{c}: not a file of group {k[0]}'s code" for c in at
                if evidence.lines_of(c) and evidence.source_file(ws, c) not in files[k[0]]]
        if not item.cited(probs, "split.not_carried", case, where, bad):
            continue
        out.setdefault(k, {})[n] = {"why": str(x.get("why", "")).strip(), "at": list(at)}
    return probs, out


def _taken(ws: Workspace, skip: str) -> set[str]:
    """Ids a new group may not use: every group of the other rounds, every block, `root`, re-split modules."""
    w = walk(ws)

    def mine(lineage) -> bool:              # made from the skipped round's answer (a check of it again)
        return any(b == skip for b, _ in lineage)
    ids = {"root", *(b for b in w["rounds"] if not mine(w["lineage"][b])),
           *(m["id"] for m in w["modules"] if not mine(m["lineage"])), *ws.top.state.get("resplit_from", [])}
    for bid, a in w["answers"].items():
        if bid != skip and not mine(w["lineage"].get(bid, [])):
            ids |= {g.get("id") for g in a.get("groups", []) if isinstance(g, dict)}
    return ids


def verify_block(ws: Workspace, bid: str) -> dict:
    """`tak verify split <block>`: one round's answer (unit split.<block>)."""
    ws = ws.top
    uid = round_uid(bid)
    rounds = walk(ws)["rounds"]
    if bid not in rounds:
        return ws.write_receipt(PHASE, uid, False, {"errors": [(f"no round for block {bid} (blocks that need one: "
                                                              f"{sorted(rounds)})")]})
    try:            # here, not left to the checks' runner: two steps call this check themselves
        a = read_json(answer_path(ws, bid), default={})
    except NotJson as e:
        return ws.write_receipt(PHASE, uid, False, {"errors": [str(e)]})
    taken = _taken(ws, bid)
    if bid != "root" and isinstance(a, dict) and isinstance(a.get("groups"), list) and len(a["groups"]) == 1:
        taken.discard(bid)          # one group keeping the whole block may keep its id (it is a module now)
    probs, info = _check_round(ws, rounds[bid], a, taken)
    if not probs:
        reopened_path(ws, bid).unlink(missing_ok=True)
    return ws.write_receipt(PHASE, uid, not probs, {"errors": probs, "parts": rounds[bid], **info,
                                                    "checked_with": _round_inputs(ws)})


def _round_inputs(ws: Workspace) -> dict:
    """What a round's check read besides its answer: names.json and links.json (made again by scan-links when
    roles.json or tests.json change; one write, so names.json's time stands for both) and the analyze config (the
    cap on deferred names)."""
    p = names_path(ws.top)
    return {"names": mtime(p), "analyze": ws.config["analyze"]}


def reopened_path(ws: Workspace, bid: str) -> Path:
    """Why a round that passed was opened again (recheck_rounds): {"at", "errors"}; gone once it passes."""
    return adir(ws.top) / "split_reopened" / f"{bid}.json"


def recheck_rounds(ws: Workspace) -> list[str]:
    """Rounds that passed are checked again, with their old answer and no agent, when what they were checked with
    changed (names read again, the cap changed); a receipt from before this record counts as changed. Top-down,
    one at a time: a round's check needs its parent's groups. A round that no longer passes is open again, with
    fresh tries (new facts, not the agent's mistake) and the reason kept for its brief (a dispatch deletes the
    receipt). Returns those blocks."""
    ws = ws.top
    inputs, failed = _round_inputs(ws), []
    while True:
        stale = [b for b in walk(ws)["answers"] if not b.startswith("resplit.")
                 and (ws.receipt(PHASE, round_uid(b)) or {}).get("checked_with") != inputs]
        if not stale:
            return failed
        bid = stale[0]
        r = verify_block(ws, bid)
        if not r["ok"]:
            failed.append(bid)
            write_json(reopened_path(ws, bid), {"at": now(), "errors": r["errors"]})
            ws.reset_tries(PHASE, round_uid(bid))
