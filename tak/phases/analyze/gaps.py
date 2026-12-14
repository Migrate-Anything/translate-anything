"""What the analysis means for the run's tools and hints: the outside code generators the run needs on this machine
(`needed_tools`), and what the kit has no hints for in the repo as analyzed (`gaps`: never a stop; lines of the
run's warnings and of ANALYSIS.md)."""

from __future__ import annotations

from collections import defaultdict

from tak.boundary import native
from tak.profiles.cards import grammar_tool_names
from tak.profiles.pairs import has_bridge, lang_folders
from tak.run import env
from tak.run.modulesjson import modules
from tak.run.ws import Workspace
from tak.source.analyze import oldbuild
from tak.source.analyze.base import (
    KEPT_STRATEGIES,
    embedded_inputs,
    generator_inputs,
    in_repo,
    libraries_path,
    resolved,
    source_tables,
    suites,
)
from tak.source.analyze.langs import file_langs
from tak.units import grammar


def needed_tools(ws: Workspace) -> list[str]:
    """The outside code generators the run needs on this machine (tak doctor; the run stops without them): the
    old build runs them (php-src's bison and re2c), and the target's build may run the same tool (re2c --lang
    rust)."""
    res = resolved(ws)
    tools = {g for f in embedded_inputs(ws) if (e := res.get(f)) and e.get("role") == "migrate"
             and isinstance(g := e.get("generator"), str) and g}
    tools |= {g for g in generator_inputs(ws) if not in_repo(ws, g)}
    return sorted(t for t in tools if t != "unknown")


def gaps(ws: Workspace) -> list[str]:
    """What the kit has no hints for in this repo as analyzed: never a
    stop. Each is a line of the run's warnings (`tak next`, once the analysis is approved) and of ANALYSIS.md; the
    agents work without the hint, and the step that needs it measures what comes out."""
    out = []
    by_role = defaultdict(list)
    res = resolved(ws)
    for f, e in res.items():
        by_role[e["role"]].append(f)
    if rw := [f for f in by_role.get("target", []) if res[f].get("action") == "rewrite"]:
        out.append(f"{len(rw)} files already in the target language are to be rewritten, which the kit does not do "
                   f"yet: they are kept as they are: {rw[:5]}")
    folders, fl = lang_folders(ws.drafts), file_langs(ws)
    by_lang = defaultdict(list)
    for f in by_role.get("migrate", []):
        by_lang[fl.get(f, "")].append(f)
    for lang, fs in sorted(by_lang.items()):
        if lang and lang not in folders:
            out.append(f"{len(fs)} files with role `migrate` are {lang}, which the kit has no profile for: their "
                       f"agents read them with no hints: {fs[:5]}")
        elif lang and folders[lang] != ws.langs[0] and not has_bridge(folders[lang], ws.langs[1], ws.drafts):
            out.append(f"{len(fs)} files with role `migrate` are {lang}, which the kit has no rules to translate to "
                       f"{ws.langs[1]} for (no bridge): they are translated with none: {fs[:5]}")
    builds = {src["lang"]: src.get("native_build", "") for src in source_tables(ws.drafts)}
    b = oldbuild.built(ws)
    wait = b is None and any(s.get("strategy") in KEPT_STRATEGIES for s in suites(ws))
    for g in modules(ws).get("native", []):
        if wait or (not g.get("vendored") and b is not None and not any(f in b for f in g["paths"])) \
                or native.idle(ws, g):
            continue     # the old build tells first whether it uses the group at all (unbuilt_problems)
        if bad := [lang for lang in g["langs"] if not builds.get(lang)]:
            out.append(f"the native group {g['id']} ({g['paths'][:3]}) is in {', '.join(bad)}, which the kit has no "
                       "build hints for (its profile has no native_build): its agent builds it next to the target "
                       "with none" + (f"; or name the copied library in {libraries_path(ws)} with \"vendored\" (a "
                                     "package of the target replaces it)" if g.get("vendored") else ""))

    def no_recipe(g: str) -> str:
        """Why the kit has no hint for the target to make what tool g makes ("" when it has): a tool with no card,
        or a target with no tool of its kind."""
        k = grammar.kind_of(g)
        if not k:
            return (f"the kit has no card for {g} (profiles/grammars/<tool>/tool.toml; it has: "
                    f"{', '.join(grammar_tool_names()) or 'none'})")
        if not grammar.tools_for(ws, g):
            return (f"the {ws.langs[1]} target lists no {k} tool its build can run (target.toml grammar_tools: "
                    f"{', '.join(ws.profile.target.grammar_tools) or 'none'})")
        return ""

    emb = embedded_inputs(ws)
    for g, ins in sorted(generator_inputs(ws).items()):
        if not in_repo(ws, g) and (why := no_recipe(g)):
            out.append(f"{len(ins)} files are inputs of the code generator {g}, which the kit has no hints to run in "
                       f"the target: {why}: {sorted(ins)[:5]}")
    by_tool = defaultdict(list)
    for f in emb:
        if res.get(f, {}).get("role") == "migrate" and (g := res[f].get("generator")) and no_recipe(g):
            by_tool[g].append(f)
    for g, fs in sorted(by_tool.items()):
        out.append(f"{len(fs)} files with role `migrate` are inputs of {g}, whose grammar the kit has no hints to "
                   f"rewrite: {no_recipe(g)}: {fs[:5]}")
    for s in suites(ws):
        if s.get("strategy") in KEPT_STRATEGIES and (gone := env.absent(ws, s.get("runner"))):
            out.append(f"the {s.get('strategy')} suite {s.get('path')} needs {', '.join(gone)}, not on this machine's "
                       "PATH: the suite cannot run until it is installed")
    return out
