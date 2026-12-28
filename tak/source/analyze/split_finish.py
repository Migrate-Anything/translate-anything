"""The split's end: modules.json (one module `root` under the budget, else the modules the rounds made, with
their files, tests, edges, surfaces and order, `finish_split`), and the native groups: code that stays in its
language next to the target. The rounds that make the modules are tak/source/analyze/split.py; the re-split of a
module that failed, tak/source/analyze/resplit.py.
"""

from __future__ import annotations

import posixpath
import re
from collections import defaultdict
from collections.abc import Callable
from pathlib import Path

from tak.core.paths import under_any
from tak.core.util import write_json
from tak.run import trust
from tak.run.modulesjson import modules_path
from tak.run.ws import Workspace
from tak.source.analyze import owners
from tak.source.analyze.base import (
    CONFIDENCE,
    PHASE,
    SPLIT,
    adir,
    files_with,
    lang_exts,
    line_count,
    resolved,
    source_tables,
    split_path,
    vendored_libraries,
)
from tak.source.analyze.langs import endings, file_lang, file_langs
from tak.source.analyze.links import (
    _carried,
    _links_key,
    file_finder,
    file_pairs,
    name_data,
)
from tak.source.analyze.split import cycles, walk


def native_langs(ws: Workspace) -> set[str]:
    """The languages copied code (`vendored`) of a native group may be in: one the kit can build next to the target
    (its profile's native_build), or one the run migrates (the run stops on it when it cannot build it); never the
    target's own. Copied code in another language (build tools in Python, JS, Rust crates when the target is Rust)
    is no native group: it stays as it is (vendored-plan.md 4.4)."""
    langs = {src["lang"] for src in source_tables(ws.drafts) if src.get("native_build")}
    return (langs | {s.lang for s in ws.profile.sides}) - {ws.langs[1]}


def _vendored_other(ws: Workspace) -> list[str]:
    """`vendored` code files in no native group and replaced by no package: in a language native_langs leaves out."""
    ok, pkg = native_langs(ws), list(vendored_libraries(ws))
    fl = file_langs(ws)
    return sorted(f for f, e in resolved(ws).items() if e["role"] == "vendored" and f in fl
                  and fl[f] not in ok and not under_any(f, pkg))


def native_groups(ws: Workspace, taken: set[str]) -> list[dict]:
    """Code that stays in its language in groups the target builds next to its own code: the project's `boundary` code by the entries' "group", else by folder
    (Zend/asm/ -> zend_asm); copied libraries (`vendored`, vendored-plan.md 4.4) by the entries' "group", else one
    group per entry (all of ext/lexbor/lexbor/), only their code files in a language of native_langs, and not the
    copies a package replaces (libraries.json "vendored"). Not modules: no turn in the order, always there (the
    mixed builds keep it as it is, the target builds it as is)."""
    exts = lang_exts(ws.profile.source.lang, ws.drafts)
    ok, pkg = native_langs(ws), list(vendored_libraries(ws))
    by: dict[tuple[bool, str], list[str]] = defaultdict(list)
    for f, e in resolved(ws).items():
        if e["role"] == "boundary":
            by[(False, str(e.get("group") or posixpath.dirname(f) or "root"))].append(f)
        elif e["role"] == "vendored" and file_lang(ws, f, exts) in ok and not under_any(f, pkg):
            p = str(e.get("path", ""))
            by[(True, str(e.get("group") or (p.rstrip("/") if p.endswith("/") else posixpath.dirname(f)) or
                         "root"))].append(f)
    out, used = [], set(taken)
    for (vend, key), fs in sorted(by.items()):
        gid = re.sub(r"[^a-z0-9_]+", "_", key.lower()).strip("_") or "root"
        gid = gid if gid[0].isalpha() and gid not in used else f"native_{gid}"
        while gid in used:
            gid += "_2"
        used.add(gid)
        out.append({"id": gid, "kind": "native", "paths": sorted(fs), "langs": sorted({file_lang(ws, f, exts) for f in fs}),
                    "loc": sum(line_count(ws, f) for f in fs), **({"vendored": True} if vend else {})})
    return out


def surfaces_dir(ws: Workspace) -> Path:
    return adir(ws.top) / "surfaces"


def _rank(c: str) -> int:
    return CONFIDENCE.index(c) if c in CONFIDENCE else 0


def _split_key(ws: Workspace) -> list:
    d = adir(ws) / "split"
    return [_links_key(ws), sorted((p.name, p.stat().st_mtime_ns) for p in d.glob("*.json")) if d.exists() else [],
            ws.state.get("resplit_from", []), ws.config["analyze"], owners.answers_mtime(ws)]


def _module_files(ws: Workspace, mods: list[dict]) -> tuple[list[dict], dict, object, dict, list[str], list[str]]:
    """The files with role `migrate` of each module of the split (walk's modules). -> (the modules kept, their files
    by module, find (a file -> its part), the module of each part, the files in no module as problems, the modules
    left out)."""
    empty: list[str] = []
    while True:
        probs: list[str] = []
        find = file_finder([p for m in mods for p in m["parts"]])
        pmod = {p: m["id"] for m in mods for p in m["parts"]}
        files: dict[str, list[str]] = defaultdict(list)
        for f in files_with(ws, "migrate"):
            p = find(f)
            if p is None:
                probs.append(f"{f}: in no module (a tak bug: the parts cover every folder with code)")
            else:
                files[pmod[p]].append(f)
        # a module of a round's answer taken after its tries (tak/run/trust.py) may hold no code: it is left out
        # (no file of another module moves: its parts held none), unless no module would be left
        none = [m["id"] for m in mods if not files[m["id"]]]
        if not none or len(none) == len(mods):
            return mods, files, find, pmod, probs, empty
        empty += none
        mods = [m for m in mods if m["id"] not in none]


def _round_of(lin: dict[str, list], answers: dict, a: str, b: str) -> tuple[dict, str, str]:
    """The answer of the round that put modules a and b apart, and their groups in it (`lin`: each module's
    lineage)."""
    la, lb = lin[a], lin[b]
    i = next((i for i in range(min(len(la), len(lb))) if la[i] != lb[i]), None)
    rnd, ga, gb = (la[i][0], la[i][1], lb[i][1]) if i is not None else (None, a, b)
    return answers.get(rnd, {}), ga, gb


def _dropped_by(lin: dict[str, list], answers: dict, a: str, b: str) -> bool:
    ans, ga, gb = _round_of(lin, answers, a, b)
    return any(isinstance(x, dict) and (x.get("from"), x.get("to")) == (ga, gb)
               for x in ans.get("links_dropped") or [])


def _said_not_carried(lin: dict[str, list], answers: dict, a: str, b: str) -> dict[str, dict]:
    ans, ga, gb = _round_of(lin, answers, a, b)
    return {x["name"]: {"why": x.get("why", ""), "at": x.get("at") or []} for x in ans.get("not_carried") or []
            if isinstance(x, dict) and (x.get("from"), x.get("to")) == (ga, gb) and x.get("name")}


def _module_links(ws: Workspace, answers: dict, mods: list[dict], find, pmod: dict, lin: dict[str, list]):
    """The links between the modules and what each carries. Links: the draft's rolled up to modules, less the ones
    the round that separated the two dropped (links_dropped), plus the links its agent added (links_added). Names:
    what each edge carries (crossing), less the names the round that separated the two said it does not carry
    (not_carried), plus the names an added link gives; a pair with no include line, only names reached through
    other files (ext/ctype -> main/php.h -> Zend/zend.h), is an edge too, weighed in its names. -> (links per pair,
    the added links per pair, the names carried per pair, the names left out per pair, the pairs of names only)."""
    ml: dict[tuple[str, str], int] = defaultdict(int)
    for (a, b), n in file_pairs(ws, find).items():
        if a and b and pmod[a] != pmod[b] and not _dropped_by(lin, answers, pmod[a], pmod[b]):
            ml[(pmod[a], pmod[b])] += n
    added: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for ans in answers.values():
        for x in ans.get("links_added") or []:
            if not isinstance(x, dict):
                continue
            pa, pb = find(str(x.get("from_file"))), find(str(x.get("to_file")))
            if pa and pb and pmod[pa] != pmod[pb]:
                added[(pmod[pa], pmod[pb])].append(x)
    for k, xs in added.items():
        ml[k] += len(xs)
    carried = {k: v for k, v in _carried(ws, {m["id"]: m["parts"] for m in mods}).items()
               if not _dropped_by(lin, answers, *k)}
    left_out: dict[tuple[str, str], dict[str, dict]] = {}
    for k, v in carried.items():
        if nc := {n: d for n, d in _said_not_carried(lin, answers, *k).items() if n in v}:
            left_out[k] = nc
            carried[k] = {n: d for n, d in v.items() if n not in nc}
    for k, xs in added.items():
        for x in xs:
            for n in x.get("names") or []:
                carried.setdefault(k, {}).setdefault(n, {"kind": "symbol", "file": x["to_file"]})
    through = set()
    for k, v in carried.items():
        if k not in ml and v:
            ml[k] = len(v)
            through.add(k)
    return ml, added, carried, left_out, through


def _edges(ws: Workspace, answers: dict, mods: list[dict], lin: dict[str, list], ml: dict, added: dict,
           carried: dict, left_out: dict, through: set) -> list[dict]:
    """modules.json's edges, each with its surface (the names it carries, symbols first; over analyze.surface_cap in
    a file of surfaces_dir, whose old files go first)."""
    conf = {m["id"]: m.get("confidence", "high") for m in mods}
    cap = int(ws.config["analyze"].get("surface_cap", 200))
    types = {n for ns in name_data(ws)["files"].values() for n, k in ns.items() if k == "type"}  # a macro anywhere
    surfaces_dir(ws).mkdir(parents=True, exist_ok=True)
    for old in surfaces_dir(ws).glob("*.json"):
        old.unlink()
    edges = []
    for (a, b), n in sorted(ml.items()):
        ans, ga, gb = _round_of(lin, answers, a, b)
        dfr = next((d for d in ans.get("deferred") or [] if (d.get("from"), d.get("to")) == (ga, gb)), None)
        got = carried.get((a, b), {})
        names = sorted(got, key=lambda x: (x in types, x))   # symbols first
        surf = [{"name": x, "file": got[x]["file"], **({"kind": "type"} if x in types else {})} for x in names]
        vs = sorted(d["via"] for d in got.values() if "via" in d)
        via = max(vs, key=vs.count) if vs else ""
        nadd = len(added.get((a, b), []))
        why = (f"uses {n} names only {b} declares through {via} (no include line)" if (a, b) in through else
               f"{n - nadd} include/import lines from {a} to {b}" if not nadd else
               f"{n - nadd} include/import lines and {nadd} links the split added from {a} to {b} ("
               + "; ".join(f"{x['from_file']} -> {x['to_file']}" for x in added[(a, b)][:3]) + ")")
        e = {"from": a, "to": b, "links": n,
             "reason": why + (f"; deferred: {dfr['reason']}" if dfr else ""),
             "confidence": dfr["confidence"] if dfr else max(conf[a], conf[b], key=_rank),
             "surface": surf[:cap]}
        if (a, b) in through:
            e["via"] = via
        if (a, b) in left_out:
            e["not_carried"] = left_out[(a, b)]
        if dfr:
            e["deferred"] = True
        if len(surf) > cap:
            e["surface_file"] = f"{a}__{b}.json"
            write_json(surfaces_dir(ws) / e["surface_file"], surf)
        edges.append(e)
    return edges


def _name_links_wait(ids: list[str], edges: list[dict]) -> list[dict]:
    """The links of names alone (an edge with "via": no include line) that wait to the final wire because they close
    a cycle of the modules: the ones that carry the fewest names first, until no cycle holds one. They are marked
    `deferred` in place, and given back.
    A round cannot always see such a link: it weighs a name by the parts of its block, and a name two parts declare is
    no part's own; once the two parts are one module it is that module's. Its agent was never told, so it has nothing
    to put right. The link stays an edge with its surface: a real use goes through the old code until the wire, as
    over any deferred link."""
    out: list[dict] = []
    while True:
        _, comps = cycles(ids, [(e["from"], e["to"]) for e in edges if not e.get("deferred")])
        at = {m: i for i, c in enumerate(comps) for m in c}
        ring = [e for e in edges if e.get("via") and not e.get("deferred") and at[e["from"]] == at[e["to"]]]
        if not ring:
            return out
        e = min(ring, key=lambda e: (e["links"], e["from"], e["to"]))
        e.update(deferred=True, confidence="low",
                 reason=e["reason"] + "; deferred by tak: it closes a cycle of the modules, and no include line shows it")
        out.append(e)


def finish_split(ws: Workspace, force: bool = False, then: Callable[[Workspace], None] | None = None) -> dict:
    """Every round has passed: tak makes the final modules (their files, tests), the edges between them
    (surface, deferred) and the order; writes split.json and modules.json (receipt `split`). `then`: called with
    the workspace when the split was made anew and passed (tak/phases/analyze/analysismd.py end_split writes
    ANALYSIS.md again with it; the page is written above this file)."""
    ws = ws.top
    key = _split_key(ws)
    r = ws.receipt(PHASE, SPLIT)
    if r and r.get("ok") and r.get("key") == key and modules_path(ws).exists() and not force:
        return r
    w = walk(ws)
    if w["open"]:
        return ws.write_receipt(PHASE, SPLIT, False, {"errors": [f"rounds not passed yet: {w['open'][:20]}"],
                                                     "key": key})
    exts = lang_exts(ws.profile.source.lang, ws.drafts)
    mods, files, find, pmod, probs, empty = _module_files(ws, w["modules"])
    lin = {m["id"]: m["lineage"] for m in mods}
    edges = _edges(ws, w["answers"], mods, lin, *_module_links(ws, w["answers"], mods, find, pmod, lin))
    ids = [m["id"] for m in mods]
    waits = _name_links_wait(ids, edges)
    graph, comps = cycles(ids, [(e["from"], e["to"]) for e in edges if not e.get("deferred")])
    for c in comps:
        if len(c) > 1:
            probs.append(f"the modules {sorted(c)} use each other in a cycle (a tak bug: each round checks its groups)")
    order = [c[0] for c in comps if len(c) == 1]
    if not probs and any(isinstance(ans.get("order"), list) for ans in w["answers"].values()):
        order = _agents_order(ids, graph, lin, w["answers"])
    # every test file's module: a fact goes straight, else the test-placer's answer from the facts tak laid out
    # (tak/source/analyze/owners.py)
    otable = owners.table(ws, [{"id": m["id"], "paths": files[m["id"]], "tests": m.get("tests") or []} for m in mods],
                          order)
    tmod = {t: r["module"] for t, r in otable.items() if r["kind"] == "translate" and r["module"]}
    out_mods = []
    for m in mods:
        fs = sorted(files[m["id"]])
        if not fs:
            probs.append(f"module {m['id']}: holds no file with role `migrate`")
        out_mods.append({"id": m["id"], "paths": fs, "tests": sorted(t for t, x in tmod.items() if x == m["id"]),
                         "langs": sorted({file_lang(ws, f, exts) for f in fs}), "loc": m["lines"], "parts": m["parts"],
                         **{k: m[k] for k in ("purpose", "reason", "confidence", "over_budget_reason", "unlinked")
                            if k in m}})
    split = {"modules": [{k: m[k] for k in ("id", "parts", "lines", "lineage", "purpose", "reason", "confidence",
                                            "over_budget_reason", "unlinked") if k in m} for m in mods],
             "rounds": w["rounds"], "resplits": ws.state.get("resplit_from", [])}
    if not probs:
        owners.write_table(ws, otable)
        write_json(split_path(ws), split)
        write_json(modules_path(ws), {"modules": out_mods, "edges": edges, "order": order,
                                      "native": native_groups(ws, {m["id"] for m in out_mods}),
                                      "lang_endings": endings(file_langs(ws))})
    r = ws.write_receipt(PHASE, SPLIT, not probs, {"errors": probs, "modules": len(mods), "edges": len(edges),
                                                   "deferred": sum(1 for e in edges if e.get("deferred")),
                                                   "key": key})
    if not probs:
        for m in empty:
            trust.record(ws, PHASE, SPLIT, f"module {m} of the split holds no file with role `migrate`: left out",
                         next="its folders are in no module (they hold no code to migrate)",
                         kind="analyze.module_empty")
        for e in waits:
            trust.record(ws, PHASE, SPLIT, f"the link {e['from']} -> {e['to']} ({e['reason']}; names: "
                         + ", ".join(x["name"] for x in e["surface"][:8]) + ")",
                         next="its names, if they are used, go through the old code until the final wire",
                         kind="analyze.name_link_waits")
        if then:
            then(ws)
    return r


def _agents_order(ids: list[str], graph: dict[str, set[str]], lin: dict[str, list], answers: dict) -> list[str]:
    """The modules called first (every module after the ones it uses over an edge that does not wait), and among
    the ones that may go next, the rounds' own "order": a module's place is its groups' places along its lineage
    (a round with no order: its groups in the order it lists them)."""
    def place(m: str) -> tuple:
        out = []
        for rnd, g in lin[m]:
            a = answers.get(rnd, {})
            o = a.get("order") if isinstance(a.get("order"), list) else [x.get("id") for x in a.get("groups", [])
                                                                         if isinstance(x, dict)]
            out.append(o.index(g) if g in o else len(o))
        return (*out, m)
    left = set(ids)
    out: list[str] = []
    while left:
        ready = [m for m in left if not (graph.get(m, set()) & left)]
        m = min(ready or left, key=place)
        out.append(m)
        left.discard(m)
    return out
