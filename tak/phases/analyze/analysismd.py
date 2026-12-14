"""What a human reads: ANALYSIS.md (render), the session summary, approval, and the low-confidence choices the report
lists."""

from __future__ import annotations

from collections import defaultdict
from pathlib import Path

from tak.boundary import linksurface, native
from tak.core.paths import lookup, under_any
from tak.core.util import answer_list, now, read_json, write_json
from tak.phases.analyze.gaps import gaps
from tak.run.modulesjson import modules, modules_path
from tak.run.ws import Workspace
from tak.source.analyze import check
from tak.source.analyze.base import (
    CONFIDENCE,
    COPIED,
    PHASE,
    ROLES,
    SPLIT,
    UID,
    facts_path,
    files_with,
    found,
    generator_inputs,
    in_code_paths,
    in_repo,
    lang_exts,
    libraries,
    libraries_path,
    line_count,
    md_path,
    needs_split,
    resolved,
    roles_path,
    split_path,
    state,
    suite_paths,
    suites,
    support_entries,
    tests_path,
    vendored_libraries,
)
from tak.source.analyze.facts import hints
from tak.source.analyze.langs import endings, file_lang, file_langs
from tak.source.analyze.links import _system_note, links_fresh, links_path, name_data
from tak.source.analyze.oldbuild import remade
from tak.source.analyze.split import (
    recheck_rounds,
    reopened_path,
    round_uid,
    verify_block,
    walk,
)
from tak.source.analyze.split_finish import _vendored_other, finish_split, native_groups
from tak.testing import modcoverage
from tak.units import grammar


# ---------------------------------------------------------------- for humans
def _copy_hints(ws: Workspace) -> dict[str, str]:
    """Path (no trailing /) -> what in the facts pointed at it as a copied library."""
    f = read_json(facts_path(ws.top), default={})
    out: dict[str, str] = {}
    for x in (f.get("license_dirs") or {}).get("items", []):
        out.setdefault(x["path"].rstrip("/"), f"own licence `{x['license']}` ({x['first_line'][:60]})")
    for x in (f.get("named_third_party") or {}).get("items", []):
        out.setdefault(x["path"].rstrip("/"), f"named in `{x['where']}`")
    for p in f.get("attr_vendored", []):
        out.setdefault(p.rstrip("/"), ".gitattributes: linguist-vendored")
    for p in (f.get("vendored_hints") or {}).get("items", []):
        out.setdefault(p.rstrip("/"), "its folder's name")
    for x in found(ws):
        if x["kind"] == COPIED:
            out.setdefault(x["path"].rstrip("/"), "found by the analyst" + (
                f" (`{x['evidence'][0]}`)" if isinstance(x.get("evidence"), list) and x["evidence"] else ""))
    return out


def found_rows(ws: Workspace) -> list[dict]:
    """The analyst's own finds (roles.json "found") with whether a hint of the facts pointed there (the same path, a
    folder above or below it): [{"path", "kind", "by", "evidence", "role", "hinted"}]."""
    hs = list(hints(ws))
    es = answer_list(roles_path(ws), "entries") or []
    own = {str(e.get("path", "")): e for e in es}
    find = lookup(es)
    out = []
    for x in found(ws):
        p = x["path"]
        role = (own.get(p) or find(p.rstrip("/")) or {}).get("role", "")
        out.append({"path": p, "kind": x["kind"], "by": str(x.get("by") or ""),
                    "evidence": [str(e) for e in x.get("evidence") or []], "role": role,
                    "hinted": any(under_any(p.rstrip("/"), [h]) or under_any(h.rstrip("/"), [p]) for h in hs)})
    return out


def copied_rows(ws: Workspace) -> list[dict]:
    """Every `vendored` entry, and every copied-library hint the analyst gave `migrate` on its own entry, with what
    happens to its code: [{"path", "files", "lines" (code), "way", "hint", "kind": native|idle (its groups are not
    built here)|package|other|migrate|none}]."""
    res = resolved(ws)
    if not res:
        return []
    exts = lang_exts(ws.profile.source.lang, ws.drafts)
    hints = _copy_hints(ws)
    pkg = vendored_libraries(ws)
    groups = modules(ws).get("native", [])
    in_group = {f: g for g in groups for f in g["paths"]}
    other = set(_vendored_other(ws))

    def hint(p: str) -> str:
        p = p.rstrip("/")
        return hints.get(p) or next((h for q, h in hints.items() if under_any(q, [p]) or under_any(p, [q])), "")
    out = []
    for e in answer_list(roles_path(ws), "entries") or []:
        p, role = str(e.get("path", "")), e.get("role")
        if role != "vendored" and not (role == "migrate" and p.rstrip("/") in hints):
            continue
        fs = [f for f, r in res.items() if r is e or r.get("path") == p]
        code = [f for f in fs if Path(f).suffix in exts]
        if role == "migrate":
            kind, way = "migrate", f"translated: {e.get('reason', '')}"
        elif lib := next((name for q, name in pkg.items() if under_any(p.rstrip("/"), [q])), None):
            kind, way = "package", f"package `{lib}`"
        elif gs := sorted({in_group[f]["id"] for f in code if f in in_group}):
            off = [g for g in groups if g["id"] in gs and native.idle(ws, g)]
            kind = "idle" if len(off) == len(gs) else "native"
            way = f"native group {', '.join(f'`{g}`' for g in gs)}" + (" (not built on this machine)" if off else "")
        elif any(f in other for f in code):
            kind, way = "other", "not built with the target (a language no native group takes): the materials step decides"
        else:
            kind, way = "none", "no code"
        out.append({"path": p, "files": len(fs), "lines": sum(line_count(ws, f) for f in code), "way": way,
                    "hint": hint(p), "kind": kind})
    return sorted(out, key=lambda r: r["path"])


def _lowfirst(xs: list[dict]) -> list[dict]:
    rank = {c: i for i, c in enumerate(reversed(CONFIDENCE))}
    return sorted(xs, key=lambda e: (rank.get(e.get("confidence"), -1), str(e.get("path"))))


def _capped(rows: list[str], n: int, where: Path) -> list[str]:
    return rows if len(rows) <= n else rows[:n] + [f"\n({len(rows) - n} more rows: the full list is in `{where}`)"]


def render(ws: Workspace) -> Path:
    """ANALYSIS.md: a summary a human can read on a huge repo too (every table at most analyze.md_rows rows)."""
    n = int(ws.config["analyze"].get("md_rows", 300))
    es = answer_list(roles_path(ws), "entries") or []
    res = resolved(ws)
    counts = _role_counts(res)
    md = read_json(modules_path(ws), default={})
    mods, edges = md.get("modules", []), linksurface.all_edges(ws) if md else []

    def checked() -> str:
        return f" {linksurface.edges_check(ws, edges)}" if linksurface.pairs(ws) is not None else ""
    s = (_head(ws, res) + _low_section(ws, n) + _roles_section(counts) + _generators_section(ws, res, n)
         + _committed_section(ws, n) + _native_section(md, n, ws) + _copied_section(ws, n)
         + _submodules_section(ws, n) + _found_section(ws, n) + _suites_section(ws, n) + _libraries_section(ws, n)
         + _modules_section(ws, mods, edges, n) + _rounds_section(ws, n) + _edges_section(ws, md, edges, n, checked)
         + _entries_section(ws, es, n))
    md_path(ws).write_text("\n".join(s) + "\n")
    return md_path(ws)


def _role_counts(res: dict[str, dict]) -> dict[str, int]:
    """How many files of `res` (resolved) have each role, in the order the roles first come."""
    counts: dict[str, int] = defaultdict(int)
    for e in res.values():
        counts[e["role"]] += 1
    return counts


def _head(ws: Workspace, res: dict) -> list[str]:
    """ANALYSIS.md's title, the source and the answer's files, and what the kit has no hints for (gaps)."""
    s = ["# Source analysis\n", (f"Source: `{ws.source}` — {len(res)} files. "
         f"Decisions: `{roles_path(ws)}`, `{tests_path(ws)}`.\n")]
    if gs := gaps(ws):
        s += ["## No hints for these (the run goes on; agents work them out, the measures check what comes out)\n",
              *[f"- {b}" for b in gs], ""]
    return s


def _low_section(ws: Workspace, n: int) -> list[str]:
    """The low-confidence choices, first: the ones to check."""
    s: list[str] = []
    low = low_confidence(ws)
    s += ["## Check first: low-confidence choices\n"]
    s += _capped([f"- `{e.get('path')}` → {e.get('role') or e.get('strategy')}: {e.get('reason', '')}" for e in low],
                 n, roles_path(ws)) or ["- none"]
    return s


def _roles_section(counts: dict[str, int]) -> list[str]:
    """How many files have each role."""
    s: list[str] = []
    s += ["", "## Roles\n", "| role | files | meaning |", "|---|---|---|"]
    s += [f"| `{r}` | {counts[r]} | {m} |" for r, m in ROLES.items() if counts.get(r)]
    return s


def _generators_section(ws: Workspace, res: dict, n: int) -> list[str]:
    """The code generators the analysis found: in the repo or outside tools."""
    s: list[str] = []
    if gens := generator_inputs(ws):
        made = defaultdict(int)
        for e in res.values():
            if e["role"] == "generated" and e.get("generator"):
                made[e["generator"]] += 1
        s += ["", "## Code generators\n", ("In the repo: rewritten in the target first, and checked to make the same "
              "files. Outside tools: the target's build runs a tool of the same kind (profiles/grammars/<tool>/tool.toml, "
              "the target's grammar_tools)."), "",
              "| generator | in the repo | inputs | made files in git | inputs with no made file in git |",
              "|---|---|---|---|---|"]
        s += _capped([f"| `{g}` | {'yes' if in_repo(ws, g) else 'no'} | {len(ins)} | {made.get(g, 0)} | "
                      f"{sum(1 for o in ins.values() if not o)} |" for g, ins in sorted(gens.items())], n,
                     roles_path(ws))
    return s


def _committed_section(ws: Workspace, n: int) -> list[str]:
    """Made files kept in git that the old build compiles as they are: code to migrate."""
    s: list[str] = []
    if cs := grammar.committed(ws):
        s += ["", "## Generated code kept in git, translated as code\n",
              "The old build compiles these made files from git as they are and never runs their tool, so they are "
              "code to migrate and their input is `material`; the target's build runs no generator. "
              + ("Checked against the old build: it wrote none of them." if remade(ws) is not None else
                 "Checked against the old build once the kept test suites have built it."), "",
              "| made file | input | tool |", "|---|---|---|"]
        s += _capped([f"| `{f}` | `{x}` | {t} |" for f, (x, t) in sorted(cs.items())], n, roles_path(ws))
    return s


def _native_section(md: dict, n: int, ws: Workspace) -> list[str]:
    """The native groups: code that stays in its language, built next to the target."""
    s: list[str] = []
    if nat := md.get("native"):
        s += ["", "## Native groups (code that stays in its language, built next to the target)\n",
              "| group | kind | files | lines | languages |", "|---|---|---|---|---|"]
        s += _capped([f"| `{g['id']}` | {native.kind(g)} | {len(g['paths'])} | {g['loc']} | {', '.join(g['langs'])} |"
                      for g in nat], n, modules_path(ws))
    return s


def _copied_section(ws: Workspace, n: int) -> list[str]:
    """Copied libraries (another project's code in the repo) and what happens to each."""
    s: list[str] = []
    if rows := copied_rows(ws):
        s += ["", "## Copied libraries (another project's code in the repo)\n",
              ("What happens to each: kept in its language in a native group (by default), replaced by a package "
              "(libraries.json \"vendored\"), not built with the target (copied code in a language no native group "
              "takes: the materials step, at the end of the run, says whether it is copied to the target), or "
              "translated (the analyst gave it `migrate`). The hint is what pointed at it."), "",
              "| path | files | code lines | what happens | hint |", "|---|---|---|---|---|"]
        s += _capped([f"| `{r['path']}` | {r['files']} | {r['lines']} | {r['way']} | {r['hint']} |" for r in rows], n,
                     roles_path(ws))
    return s


def _submodules_section(ws: Workspace, n: int) -> list[str]:
    """The repo's git submodules."""
    s: list[str] = []
    if subs := read_json(facts_path(ws.top), default={}).get("submodules"):
        named = vendored_libraries(ws)
        s += ["", "## Git submodules (dependencies: another repo checked out in a folder of this one)\n",
              ("tak does not list their files: they have no role, CodeWiki does not read them, and they are no "
              "native group. What the code uses of one is a library of the deps step (the table of third-party "
              "libraries below; \"library\": the one whose copy libraries.json says this folder is). One that is "
              "not checked out has no files on the disk: `git submodule update --init --recursive` in the source."),
              "", "| path | url | checked out | files | library |", "|---|---|---|---|---|"]
        s += _capped([f"| `{x['path']}` | {x.get('url', '')} | {'yes' if x.get('checked_out') else 'no'} | "
                      f"{x.get('files', 0)} | "
                      f"{next((n for p, n in named.items() if under_any(p, [x['path']])), '')} |" for x in subs], n,
                     facts_path(ws.top))
    return s


def _found_section(ws: Workspace, n: int) -> list[str]:
    """The generated and copied code the analyst found and cited itself."""
    s: list[str] = []
    if rows := found_rows(ws):
        miss = sum(1 for r in rows if not r["hinted"])
        s += ["", "## Generated and copied code the analyst found\n",
              (f"{len(rows)} paths the analyst found and cited itself (roles.json \"found\"); {miss} of them no hint of "
              "tak's rules pointed at (a rule that missed them)."), "",
              "| path | kind | by | evidence | role | a hint pointed at it |", "|---|---|---|---|---|---|"]
        s += _capped([f"| `{r['path']}` | {r['kind']} | {r['by']} | {', '.join(f'`{e}`' for e in r['evidence'][:3])} "
                      f"| {r['role']} | {'yes' if r['hinted'] else 'no'} |" for r in rows], n, roles_path(ws))
    return s


def _suites_section(ws: Workspace, n: int) -> list[str]:
    """The test suites, and the support files of their tests."""
    s: list[str] = []
    s += ["", "## Test suites\n", "| suite | lang | drives | strategy | confidence | reason |", "|---|---|---|---|---|---|"]
    s += _capped([f"| `{x.get('path')}`{f' ({len(suite_paths(x))} folders and files)' if x.get('paths') else ''}"
                  f"{f' (tests in the code of {len(in_code_paths(x))} files and folders)' if in_code_paths(x) else ''} | "
                  f"{x.get('lang', '')} | {x.get('drives', '')} | {x.get('strategy')} | "
                  f"{x.get('confidence')} | {x.get('reason', '')} |" for x in _lowfirst(suites(ws))], n,
                 tests_path(ws)) or ["| (none) | | | | | |"]
    if sup := support_entries(ws):
        s += ["", ("Support files (no test of their own: data the tests read, helpers, setup; translated as they are, "
              "before the tests that use them):"), ""]
        s += [f"- `{e['path']}`: {e.get('reason', '')}" for e in sup]
    return s


def _libraries_section(ws: Workspace, n: int) -> list[str]:
    """The third-party libraries the deps step decides."""
    s: list[str] = []
    s += ["", "## Third-party libraries (the deps step decides how each is replaced)\n",
          "| library | evidence | copy in the repo it replaces |", "|---|---|---|"]
    copies = {name: p for p, name in vendored_libraries(ws).items()}
    s += _capped([f"| {k} | `{ev}` | {f'`{copies[k]}`' if k in copies else ''} |"
                  for k, ev in sorted(libraries(ws).items())], n, libraries_path(ws)) or ["| (none) | | |"]
    return s


def _modules_section(ws: Workspace, mods: list[dict], edges: list[dict], n: int) -> list[str]:
    """The modules (or why there are none yet over the budget), and what the kept suites' cases cover."""
    s: list[str] = []
    budget = int(ws.config["analyze"]["module_budget"])
    s += ["", "## Modules\n"]
    if not mods and needs_split(ws):
        s.append(f"- over the module budget ({budget} lines): the split into modules does not pass its checks yet")
    if mods:
        calls, called = defaultdict(int), defaultdict(int)
        for e in edges:
            calls[e["from"]] += 1
            called[e["to"]] += 1
        s += ["| module | lines | files | parts | calls | called by | purpose / why |", "|---|---|---|---|---|---|---|"]
        rows = []
        for m in _lowfirst(mods):
            parts = m.get("parts") or []
            note = (m.get("purpose") or "") if m["id"] != "root" else ""
            note += f" — over the budget: {m['over_budget_reason']}" if m.get("over_budget_reason") else ""
            note += f" [{m['confidence']}: {m['reason']}]" if m.get("reason") else ""
            rows.append(f"| `{m['id']}` | {m['loc']} | {len(m['paths'])} | "
                        f"{', '.join(f'`{x}`' for x in parts[:4])}{' ...' if len(parts) > 4 else ''} | "
                        f"{calls[m['id']]} | {called[m['id']]} | {note.strip()} |")
        s += _capped(rows, n, modules_path(ws))
        s += modcoverage.analysis_rows(ws)
    return s


def _rounds_section(ws: Workspace, n: int) -> list[str]:
    """The split rounds' deferred links and the names they carry."""
    s: list[str] = []
    if rounds := deferred_rounds(ws):
        allnames = {x for r in rounds for x in r["list"]}
        s += ["", "### Split rounds\n",
              (f"Deferred links carry {len(allnames)} names in all (a round may defer at most "
              f"{ws.config['analyze'].get('max_deferred_names', 100)}; no limit for the whole repo: the rounds go out "
              "at once). Each is used through the old code until the final wire."), "",
              "| round | groups | deferred links | names (types and macros) | share of the round's include lines |",
              "|---|---|---|---|---|"]
        s += _capped([f"| `{r['round']}` | {r['groups']} | "
                      + (", ".join(f"{k} ({v})" for k, v in r["links"].items()) or "none")
                      + f" | {r['names']} ({r['types']}) | {r['share']:.1%} |" for r in rounds], n, split_path(ws))
        if raw := name_data(ws)["raw_langs"]:
            s.append(f"\nNames of {', '.join(raw)} code are counted roughly (no parser for it: every "
                     "word of its interface files): they may be too many.")
        if note := _system_note(ws):
            s.append(f"\n{note}")
    return s


def _edges_section(ws: Workspace, md: dict, edges: list[dict], n: int, checked) -> list[str]:
    """The order and the edges between the modules, deferred and low-confidence ones first. `checked`: the words of
    the check of the edges against the old build's links ("" without them), asked when there are edges."""
    s: list[str] = []
    if edges:
        nc = [e for e in edges if e.get("not_carried")]
        first = [e for e in edges if e.get("deferred") or e.get("confidence") == "low"]
        rest = [e for e in edges if e not in first]
        s += ["", f"Order (called modules first): {' → '.join(md.get('order', []))}", "",
              f"Edges: {len(edges)}, {len(first)} of them deferred or of low confidence (listed first); "
              f"{sum(1 for e in edges if e.get('via'))} with no include line, only names reached through another "
              "module's file (the reason names it)."
              + (f" The split rounds said {sum(len(e['not_carried']) for e in nc)} names the code's reading gave "
                 f"{len(nc)} edges are not uses of the called module's code (not_carried, left out): "
                 + "; ".join(f"`{e['from']}` → `{e['to']}`: " + ", ".join(f"`{x}`" for x in list(e["not_carried"])[:4])
                             for e in nc[:5]) + ("; ..." if len(nc) > 5 else "") + "." if nc else "")
              + checked(), "",
              "| caller | called | deferred | surface | confidence | reason |", "|---|---|---|---|---|---|"]
        def shown(e: dict) -> list[str]:        # an edge only the old build found: the names it links
            return [x["name"] for x in e.get("surface", [])] or e.get("link_names", [])
        s += _capped([f"| `{e['from']}` | `{e['to']}` | {'yes' if e.get('deferred') else ''} | "
                      f"{', '.join(shown(e)[:8])}{' ...' if len(shown(e)) > 8 or e.get('surface_file') else ''}"
                      f" | {e.get('confidence')} | {e.get('reason', '')} |" for e in _lowfirst(first) + rest],
                     n, modules_path(ws))
    return s


def _entries_section(ws: Workspace, es: list[dict], n: int) -> list[str]:
    """Every role entry, low confidence first."""
    s: list[str] = []
    s += ["", "## Every entry (low confidence first)\n", "| path | role | confidence | reason |", "|---|---|---|---|"]
    s += _capped([f"| `{e.get('path')}` | {e.get('role')}{' (' + e['action'] + ')' if e.get('action') else ''} | "
                  f"{e.get('confidence')} | {e.get('reason', '')} |" for e in _lowfirst(es)], n, roles_path(ws))
    return s


def deferred_rounds(ws: Workspace) -> list[dict]:
    """Each passed split round of the split on disk: its groups, deferred links (with the names each carries), the
    names in all ("list") and the old share of include lines (for the reports)."""
    out = []
    for bid, a in walk(ws)["answers"].items():
        r = ws.top.receipt(PHASE, round_uid(bid)) or {}
        if r.get("ok") and "deferred_names" in r:
            out.append({"round": bid, "groups": len(a.get("groups") or []), "links": r.get("deferred_links", {}),
                        "names": r["deferred_names"], "types": r.get("deferred_types", 0),
                        "share": r.get("deferred_share", 0.0), "list": r.get("deferred_list", [])})
    return out


def summary(ws: Workspace) -> str:
    """The short text a reviewer reads in the session."""
    if not ws.top.is_done(PHASE, UID):
        errs = (ws.top.receipt(PHASE, UID) or {}).get("errors", [])
        return "The analysis does not pass its checks yet:\n" + "\n".join(f"- {e}" for e in errs[:20])
    counts = _role_counts(resolved(ws))
    low = low_confidence(ws)
    md = modules(ws)
    lines = ["Roles: " + ", ".join(f"{r} {n}" for r, n in sorted(counts.items(), key=lambda kv: -kv[1])),
             *([f"Modules ({len(md['modules'])}, called first): " + " → ".join(md["order"][:40])
                + (" ..." if len(md["order"]) > 40 else "") + f"; edges ({len(md['edges'])}): "
                + (", ".join(f"{e['from']} → {e['to']}" + (" (deferred)" if e.get("deferred") else "")
                             for e in md["edges"][:20]) or "none") + (" ..." if len(md["edges"]) > 20 else "")]
               if len(md.get("modules", [])) > 1 else []),
             "Test suites: " + (", ".join(f"`{x.get('path')}` {x.get('strategy')}" for x in suites(ws)[:12]) or "none"),
             "Libraries: " + (", ".join(sorted(libraries(ws))[:20]) or "none")]
    if rounds := deferred_rounds(ws):
        lines.append(f"Deferred links carry {len({x for r in rounds for x in r['list']})} names in all ("
                     + ", ".join(f"round {r['round']}: {r['names']}" for r in rounds) + ")")
    if gens := generator_inputs(ws):
        lines.append("Code generators: " + ", ".join(f"`{g}` ({len(ins)} inputs)" for g, ins in sorted(gens.items())))
    if low:
        lines += ["Low confidence (check these):"] + [f"- `{e.get('path')}` → {e.get('role') or e.get('strategy')}: "
                                                       f"{e.get('reason', '')}" for e in low[:15]]
    if gs := gaps(ws):
        lines += ["No hints for these (the run goes on):"] + [f"- {b}" for b in gs]
    return "\n".join(lines)


def verify_and_write(ws: Workspace) -> dict:
    """The analysis checked (check.verify), and for an answer that passes: its modules written (modules.json) and
    ANALYSIS.md written again. What `tak verify analyze` and the approval run."""
    r = check.verify(ws)
    if r["ok"]:
        write_modules(ws.top)
        render(ws.top)
    return r


def approve(ws: Workspace, mode: str = "human") -> dict:
    # an analysis taken after its tries with its checks still failing (tak/run/trust.py) is not checked again
    r = ws.top.receipt(PHASE, UID) if ws.top.receipt_state(PHASE, UID) == "warned" else verify_and_write(ws)
    if r["ok"] and needs_split(ws):     # the roles may have changed since the split was checked
        if not links_fresh(ws):
            r = {"ok": False, "errors": [(f"roles.json or tests.json changed since {links_path(ws)} was made: "
                                         f"`tak analyze scan-links --ws {ws.top.root}`, then the split rounds again")]}
        elif bad := recheck_rounds(ws):
            r = {"ok": False, "errors": [f"split round {b} no longer passes with the names read again: "
                                         f"{read_json(reopened_path(ws, b))['errors'][:3]}" for b in bad]
                 + [f"run /translate (or `tak next --ws {ws.top.root}`) to give the rounds to the splitter again"]}
        else:
            r = end_split(ws)
    if not r["ok"]:
        return {"ok": False, "errors": r["errors"]}
    st = state(ws)
    st.update({"approved": True, "mode": mode, "approved_at": now()})
    ws.save()
    return {"ok": True, "mode": mode, "gaps": gaps(ws)}


def low_confidence(ws: Workspace) -> list[dict]:
    """For REPORT.md: every low-confidence decision (role entries and suites)."""
    es = answer_list(roles_path(ws), "entries") or []
    return [e for e in es if e.get("confidence") == "low"] + [x for x in suites(ws) if x.get("confidence") == "low"]


def write_modules(ws: Workspace) -> dict | None:
    """modules.json: one module `root` holding every `migrate` file, or the split of a repo over the budget once
    every round has passed (None until then)."""
    ws = ws.top
    if needs_split(ws):
        if not (links_fresh(ws) and ws.is_done(PHASE, SPLIT)):
            modules_path(ws).unlink(missing_ok=True)
            return None
        r = end_split(ws)
        return modules(ws) if r["ok"] else None
    fs = files_with(ws, "migrate")
    exts = lang_exts(ws.profile.source.lang, ws.drafts)
    mods = {"modules": [{"id": "root", "paths": fs, "langs": sorted({file_lang(ws, f, exts) for f in fs}),
                         "loc": sum(line_count(ws, f) for f in fs), "purpose": "the whole repo"}],
            "edges": [], "order": ["root"], "native": native_groups(ws, {"root"}),
            "lang_endings": endings(file_langs(ws))}
    write_json(modules_path(ws), mods)
    return mods


def verify_split(ws: Workspace, bid: str = "") -> dict:
    """`tak verify split [<block>]`: one round's answer, or (no block) the whole split once every round passed."""
    return verify_block(ws, bid) if bid else end_split(ws, force=True)


def review(ws: Workspace) -> dict:
    """The review action for the analysis; `tak review` prints the same summary."""
    root = ws.root
    return {"action": "review", "kind": "analyze", "file": str(render(ws)), "summary": summary(ws),
            "decisions": [str(roles_path(ws)), str(tests_path(ws))],
            "verify": f"tak verify analyze --ws {root}", "approve": f"tak analyze approve --ws {root}",
            "why": "review the source analysis: every file's role and each test suite's strategy"}


def end_split(ws: Workspace, force: bool = False) -> dict:
    """The split finished (tak/source/analyze/split_finish.py finish_split), and ANALYSIS.md written again when it
    was made anew and passed."""
    return finish_split(ws, force, then=render)


def link_surface(ws: Workspace) -> dict:
    """The link surface of every module read from the old build (tak/boundary/linksurface.py scan), and ANALYSIS.md
    written again with the edges the old build adds."""
    return linksurface.scan(ws, then=render)
