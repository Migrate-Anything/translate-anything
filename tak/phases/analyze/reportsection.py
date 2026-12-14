"""REPORT.md's "Source analysis" section: the roles the analysis gave, its low-confidence choices, the test suites
not carried over, generated code, copied libraries and the code the old build does not compile here. (ANALYSIS.md,
the analysis's own page, is tak/phases/analyze/analysismd.py.)"""

from __future__ import annotations

from collections import Counter

from tak.core.util import answer_list
from tak.phases.analyze import analysismd
from tak.run.ws import Workspace
from tak.source import analyze, materials, moduletree
from tak.source.analyze import oldbuild
from tak.units import grammar
from tak.units.plan import load_sidecar


def section(ws: Workspace) -> list[str]:
    if not ws.is_done(analyze.base.PHASE, analyze.base.UID):
        return []
    st = analyze.base.state(ws)
    counts = Counter(e["role"] for e in analyze.base.resolved(ws).values())
    lines = ["## Source analysis", "",
             f"Roles ({'taken without review, --yolo' if st.get('mode') == 'yolo' else 'reviewed'}; "
             f"`{analyze.base.md_path(ws)}`): " + ", ".join(f"{r} {n}" for r, n in counts.most_common()), ""]
    low = analysismd.low_confidence(ws)
    if low:
        lines += ["Low-confidence decisions:", ""] + [f"- `{e.get('path')}` → {e.get('role') or e.get('strategy')}: "
                                                      f"{e.get('reason', '')}" for e in low] + [""]
    dropped = [x for x in analyze.base.suites(ws) if x.get("strategy") == "drop"]
    if dropped:
        lines += ["Test suites not carried over:", ""] + [f"- `{x.get('path')}`: {x.get('reason', '')}"
                                                          for x in dropped] + [""]
    lines += generated_lines(ws)
    copied = Counter()
    for r in analysismd.copied_rows(ws):
        copied[r["kind"]] += r["lines"]
    if parts := [f"{copied[k]} {what}" for k, what in (
            ("native", "kept in their language next to the target"), ("package", "replaced by packages"),
            ("idle", "not built on this machine"), ("other", "in another language, not built with the target")) if copied[k]]:
        lines += [(f"Copied libraries, not translated: {sum(copied[k] for k in ('native', 'package', 'idle', 'other'))} "
                  f"lines of code ({', '.join(parts)}); "
                  f"{copied['migrate']} lines of copied code translated (`migrate`). See `{analyze.base.md_path(ws)}`."), ""]
    note = materials.kept_note(ws)
    return lines + unbuilt_section(ws) + ([note, ""] if note else [])


def generated_lines(ws: Workspace) -> list[str]:
    """Generated code: the files the target's build makes again (and the outside tools it runs for them, beyond the
    target's toolchain: a build machine needs them), and the made files kept in git that the run translated, as
    the old build compiles them as they are (checked against the old build, or not: analyze.oldbuild.remade)."""
    lines = []
    gen = analyze.base.files_with(ws, "generated")
    if gen:
        lines += [f"Generated files dropped (the target build makes its own): {len(gen)}, e.g. "
                  + ", ".join(f"`{f}`" for f in gen[:8]), ""]
    tools = {}
    rows = []
    if (ws.source_docs / "module_tree.json").exists():
        for node in moduletree.tree(ws).nodes:
            for g in (load_sidecar(ws, node) or {}).get("grammars") or []:
                if isinstance(g, dict) and g.get("tool"):
                    tools.setdefault(str(g["tool"]), []).append(str(g.get("source", "")))
                    rows.append(grammar.report_row(g))
    if tools:
        lines += ["Outside tools the target's build runs (a machine that builds the delivered code needs them): "
                  + "; ".join(f"`{t}` (for {', '.join(f'`{f}`' for f in sorted(fs)[:4])})"
                              for t, fs in sorted(tools.items())), ""]
    if rows:
        lines += ["Grammar files rewritten for the target's tools (the target's build and the run's tests measure them):",
                  "", "| source | target | tool |", "|---|---|---|", *rows, ""]
    if cs := grammar.committed(ws):
        how = ("checked against the old build: it wrote none of them" if analyze.oldbuild.remade(ws) is not None
               else "not checked (no kept test suite built the old code)")
        lines += [f"Generated code kept in git and translated as code (the old build compiles it as it is, so the "
                  f"target's build runs no generator; {how}): "
                  + ", ".join(f"`{f}` (from `{x}`)" for f, (x, _) in sorted(cs.items())[:8]), ""]
    return lines


def unbuilt_section(ws: Workspace) -> list[str]:
    """Code the old build does not compile on this machine: left out of the migration (boundary-plan.md 4.5)."""
    es = [e for e in answer_list(analyze.base.roles_path(ws), "entries") or [] if e.get("role") == "unbuilt"]
    if not es:
        return []
    res = analyze.base.resolved(ws)
    b = oldbuild.built(ws)
    lines = ["### Not built on this machine", "",
             "Not migrated, not tested: " + ("checked against the old build (none of these files was compiled)."
                                             if b is not None else "not checked (no old build was made: no kept "
                                                                   "test suite builds the source)."), "",
             "| path | files | lines | why |", "|---|---|---|---|"]
    for e in sorted(es, key=lambda e: str(e["path"])):
        fs = [f for f, r in res.items() if r is e or r.get("path") == e["path"]]
        lines.append(f"| `{e['path']}` | {len(fs)} | {sum(analyze.base.line_count(ws, f) for f in fs)} | {e.get('reason', '')} |")
    return lines + [""]
