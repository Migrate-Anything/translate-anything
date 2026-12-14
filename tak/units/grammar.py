"""Grammar files: the input files of a code generator that hold code of the old language in their rules (bison .y,
re2c .re / .l) are code to migrate like any other. The analyst says which files are (`migrate` with an outside tool
as "generator"), and the planner puts each in one unit's "sources" (CodeWiki reads none, so any unit may take it:
tak/units/plan.py takeable). The node that holds most code files of its folder (the parser next to the compiler) is
only a draft (`node_of`, hint grammar.node).

The unit keeps the rules and translates the code inside each one; the target's build makes the parser with a tool of
its own. Which tools exist is said once a tool, not once a pair of languages: a card per tool
(profiles/grammars/<tool>/tool.toml: its kind, lr or lexer), and the target profile's `grammar_tools` (the ones its
build can run). Both are hints: a grammar of a tool of one kind is usually rewritten for a tool of the same kind the
target lists, the first one the default (bison -> grmtools for Rust); a tool with no card (flex), or none of the kind
on the list, is the implementer's to choose or to write by hand.

The plan says, for a file it takes, the target tool and the file the unit writes: "grammars": [{"source":
"src/parse.y", "target": "crates/foo/src/parse.y", "tool": "grmtools", "reason"?: "..."}]. The implementer's brief,
REPORT.md (the outside tools a machine that builds the delivered code needs) and the delivery contract check read it.
Only an entry the next step cannot read is refused (grammar.plan_shape); a missing entry, a tool off the list or a
missing reason are advice (grammar.entry, grammar.tool).

What measures a rewritten grammar is the target's build and the run's tests (kept suite, difftest), not a comparison
of the two grammars through the tools: two re2c spellings of the same meaning could fail such a comparison.
"""

from __future__ import annotations

import posixpath
from collections import Counter

from tak.core import checks
from tak.core.util import TakError
from tak.profiles.cards import load_grammar_tool
from tak.run.ws import Workspace
from tak.source import analyze
from tak.source.tree import ROOT
from tak.units.plan import _file_nodes, node_sources, sidecar_files


def card(name: str):
    """The tool's card, None when the kit has none (flex, dynasm)."""
    try:
        return load_grammar_tool(name)
    except TakError:
        return None


def kind_of(name: str) -> str:
    c = card(name)
    return c.kind if c else ""


def tools_for(ws: Workspace, generator: str) -> list[str]:
    """The target tools a generator's grammar files may be rewritten for (its kind), the first one the default."""
    k = kind_of(generator)
    return [t for t in ws.profile.target.grammar_tools if k and kind_of(t) == k]



def grammar_files(ws: Workspace) -> dict[str, str]:
    """This workspace's grammar files to migrate (a module: its own) -> the outside tool the old build runs on it: the
    analyst's word (a `migrate` entry whose "generator" is a tool's name, not a file of the repo), not the profile's
    rules, so a run with hints off sees them too."""
    res = analyze.base.resolved(ws)
    return {f: g for f in analyze.base.files_with(ws, "migrate")
            if isinstance(g := (res.get(f) or {}).get("generator"), str) and g.strip()
            and not analyze.base.in_repo(ws, g)}


def node_of(tree, f: str) -> str:
    """The plan node that answers for grammar file f: the one holding most code files of its folder (then of the
    folders above it), else ROOT."""
    by = _file_nodes(tree)
    d = posixpath.dirname(f)
    while True:
        near = Counter(n for g, n in by.items() if posixpath.dirname(g) == d)
        if near:
            return min(near.items(), key=lambda kv: (-kv[1], kv[0]))[0]
        if not d:
            return ROOT
        d = posixpath.dirname(d)


def of_node(ws: Workspace, tree, node: str) -> dict[str, str]:
    """The grammar files node answers for -> their generator."""
    return {f: g for f, g in grammar_files(ws).items() if node_of(tree, f) == node}


def committed(ws: Workspace) -> dict[str, tuple[str, str]]:
    """Made files of an outside generator that the old build compiles from git as they are, so the run translates
    them (`migrate`, their input `material`: analyze.oldbuild.remade_problems) -> (the input, the tool)."""
    res = analyze.base.resolved(ws)
    exts = set(ws.profile.source.exts)
    out = {}
    for x, info in analyze.base.embedded_inputs(ws).items():
        if x not in res or res[x].get("role") == "migrate":
            continue
        d, stem = posixpath.dirname(x), posixpath.basename(x).split(".")[0]
        for f, e in res.items():
            if (e.get("role") == "migrate" and posixpath.dirname(f) == d and posixpath.basename(f).split(".")[0] == stem
                    and posixpath.splitext(f)[1] in exts):
                out[f] = (x, info.get("tool") or " or ".join(info.get("tools") or []))
    return out


def committed_of_node(ws: Workspace, tree, node: str) -> dict[str, tuple[str, str]]:
    return {f: v for f, v in committed(ws).items() if node_of(tree, f) == node}


def _taken(ws: Workspace, tree, node: str, sc: dict) -> set[str]:
    """The source files a plan's units take: their "sources", or with no split the node's own (ROOT's own are also
    the files CodeWiki's graph has nothing of, a grammar file among them: tak/units/plan.py node_sources)."""
    units = [u for u in sc.get("units") or [] if isinstance(u, dict)]
    if not units:
        return set(node_sources(ws, tree, node)) if sc.get("owned_files") else set()
    return {f for u in units if isinstance(u.get("sources"), list) for f in u["sources"] if isinstance(f, str)}


def plan_problems(ws: Workspace, tree, node: str, sc: dict) -> list[str]:
    """What the steps after the plan cannot read in its "grammars" (protocol, grammar.plan_shape): an entry is a
    grammar file this plan's units take, a tool, its target one of the plan's files. The rest is advice: a grammar
    file a unit takes with no entry (grammar.entry), a tool that is not on the target's list of its kind or has no
    card, another than the first with no reason (grammar.tool)."""
    gs = sc.get("grammars") or []
    if not isinstance(gs, list) or not all(isinstance(g, dict) for g in gs):
        return [checks.fail(ws, "grammar.plan_shape", node,
                            '"grammars" must be a list of {"source", "target", "tool", "reason"?}')]
    every = grammar_files(ws)
    taken = _taken(ws, tree, node, sc)
    mine = {f: g for f, g in every.items() if f in taken}
    if not mine and not gs:
        return []
    owned = {f for fs in sidecar_files(sc).values() for f in fs}
    errs = []
    listed = {}
    for g in gs:
        f = str(g.get("source"))
        listed[f] = g
        if f not in every:
            errs.append(checks.fail(ws, "grammar.plan_shape", f,
                                    f"grammars: {f} is not a grammar file to migrate (the analysis names "
                                    f"{sorted(every)[:8] or 'none'})"))
        elif f not in taken:
            errs.append(checks.fail(ws, "grammar.plan_shape", f,
                                    f"grammars: {f} is in no unit's \"sources\" of this plan: the unit that takes it "
                                    "writes its target"))
        if not isinstance(g.get("tool"), str) or not g["tool"].strip():
            errs.append(checks.fail(ws, "grammar.plan_shape", f, f'grammars: {f}: "tool" names the target\'s tool'))
        if g.get("target") not in owned:
            errs.append(checks.fail(ws, "grammar.plan_shape", f,
                                    f"grammars: {f}: the target {g.get('target')} must be one of this plan's files"))
    for f, gen in sorted(mine.items()):
        g = listed.get(f)
        allowed = tools_for(ws, gen)
        if g is None:
            checks.fail(ws, "grammar.entry", f,
                        f"grammars: {f} (a {gen} grammar file) has no entry: list it with \"target\" (one of this "
                        f"plan's files) and \"tool\" ({' or '.join(allowed) or 'a tool of the target'})", unit=node)
            continue
        tool = str(g.get("tool"))
        if tool not in allowed:
            checks.fail(ws, "grammar.tool", f,
                        f"grammars: {f}: {tool} is not on the target's grammar_tools of the kind of {gen} "
                        f"({allowed or 'none'}; {kind_of(gen) or 'no card for ' + gen})", unit=node)
        elif tool != allowed[0] and not str(g.get("reason") or "").strip():
            checks.fail(ws, "grammar.tool", f, f'grammars: {f}: {tool} instead of {allowed[0]} with no "reason"',
                        unit=node)
    return [e for e in errs if e]


def _of_unit(node_sc: dict | None, owned: list[str]) -> list[dict]:
    return [g for g in (node_sc or {}).get("grammars") or [] if isinstance(g, dict) and g.get("target") in owned]


def generator_of(ws: Workspace, source: str) -> str:
    return str((analyze.base.resolved(ws).get(source) or {}).get("generator") or "")


def brief_section(ws: Workspace, node_sc: dict | None, owned: list[str], sources: list[str] | None = None) -> str:
    """The implementer of a unit that takes a grammar file: the target tool its plan chose, or none chosen."""
    gs = _of_unit(node_sc, owned)
    listed = {str(g.get("source")) for g in (node_sc or {}).get("grammars") or [] if isinstance(g, dict)}
    free = {f: g for f, g in grammar_files(ws).items() if f in (sources or []) and f not in listed}
    loose = ("\n### Grammar files you take with no tool chosen\n"
             + "".join(f"- `{f}` (the old build runs {g} on it)\n" for f, g in sorted(free.items()))
             + "Choose how the target makes this parser: one of its tools (the hints may list the ones the kit knows), "
               "or code written by hand. Keep every rule and translate the code inside each one. The run's tests "
               "measure it.\n") if free else ""
    if not gs:
        return loose
    # These words say what the plan chose. Not measured: no saved run has a unit that takes a grammar file.
    rows = [f"- `{g['target']}` ({g.get('tool')}) from `{ws.source / str(g.get('source'))}` "
            f"({generator_of(ws, str(g.get('source')))})\n" for g in gs]
    return ("\n### Grammar files you write\n" + "".join(rows)
            + "Keep every rule of the source; translate the code inside each one for the tool your plan chose, and\n"
              "make the target's build run that tool. The target's build and the run's tests measure it.\n" + loose)


def report_row(g: dict) -> str:
    """REPORT.md: one target grammar the plan lists, with its tool."""
    return f"| `{g.get('source')}` | `{g.get('target')}` | {g.get('tool')} |"


def files_of(ws: Workspace) -> list[str]:
    """For the mixed build's brief: this module's grammar files (their generator rules leave the old build)."""
    return [f"{f} ({g})" for f, g in sorted(grammar_files(ws).items())]
