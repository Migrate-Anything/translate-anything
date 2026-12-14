"""Briefs for the dependency phase: one per third-party package, and the consolidation."""

from __future__ import annotations

import json

from tak.boundary import callers
from tak.core import itemcheck
from tak.core.util import TakError
from tak.phases.common.briefing import _common, _pair_prompt, _paths
from tak.run import hints
from tak.source import analyze, deps

# ---------------------------------------------------------------- deps
STRATEGY_TABLE = """| strategy | when | facade? |
|---|---|---|
| `std` | the target's standard library covers it | no |
| `swap` | a good package of the target does the same job | yes |
| `shim` | a target package exists but behaves differently (adapter hides the gaps) | yes |
| `binding` | a native library that already has bindings for the target (e.g. tree-sitter) — use them | yes |
| `keep` | code in the old language still calls the new code and hands this package's own objects in or gets them back: the package stays as it is, and the facade calls it through the old language | yes |
| `translate` | no target package, tricky behaviour, the used part of the library is small: translate that slice | yes |
| `rewrite` | no target package, small use, but the library itself is huge: rewrite just the used surface | yes |
| `drop` | logging/telemetry/dev tools, or replaced by a target idiom | no |
"""

DECISION_SCHEMA = """{"dep": "<package name, exactly as in the inventory>",
 "category": "library" | "framework",       # framework = it calls our code and shapes the program (web app, CLI, ORM, settings)
 "strategy": "std|swap|shim|binding|keep|translate|rewrite|drop",
 "packages": [{"name": "<a package of the target>", "version": "<the version requirement its package system reads>", "features": [], "default_features": true}],   # the target's packages, as its package system names them (e.g. {"name": "golang.org/x/text", "version": "v0.14.0"}, {"name": "@scope/x", "version": "^1.2.0"}); features: optional parts, where the system has them
 "facade": true,                            # false only for std/drop, frameworks, or with "facade_reason"
 "facade_reason": "",                       # required when a facade strategy has facade=false
 "surface": [{"symbol": "<each name of the package the code uses>", "target": "<what implements it>", "notes": ""}],
 "gaps": ["<behaviour differences the facade must hide, e.g. ordering, formatting, errors>"],
 "io": "none" | "network" | "llm" | "process",
 "env": ["OPENAI_BASE_URL"],                # io facades: env vars the source reads for base URL / keys
 "conventions": "",                         # frameworks: the rule every agent must follow (required)
 "slice": null,                             # translate: {"files": [paths relative to site-packages], "symbols": [...]}
 "probes_skipped": "",                      # reason, only if probes are impossible (e.g. needs a live service)
 "probe_flags": "",                         # optional extra flags for the pair's probe command
 "rationale": "<why this choice; alternatives you rejected>"}"""


def _spike_run(t) -> str:
    """What tak runs on a spike: the target recipe's commands only."""
    cmd = t.check.strip()
    if not cmd:
        return "The target's recipe has no build command, so tak cannot build it: the spike is recorded as not run."
    pk = t.packages if isinstance(t.packages, dict) else {}
    return ("tak copies the folder and runs there, from the target's recipe: "
            + (f"its `fetch` (`{t.spike_install.strip()}`), then " if t.spike_install.strip() else "")
            + f"its build command `{cmd}`"
            + (", then its `packages` command, which must list each chosen "
               f"{t.pkg_word} at the chosen version" if pk else
               " (the recipe has no `packages` command: which packages it names is not measured)")
            + ". A command of the recipe that is wrong or missing for this (no `fetch` where the build tool does not "
              "fetch by itself): report it with the log of the failed run (`tak recipe wrong`, as said above).")


def _spike_how(ws) -> str:
    """How the agent writes a spike: always the whole small project (the profile's template is a hint)."""
    t = ws.profile.target
    if t.spike_template:
        hints.offer(ws, "deps.spike_template", f"```\n{t.spike_template}\n```", "the target profile's spike_template",
                    f"A build file of a small project of this target, from the kit's profile: `{{deps}}` stands for "
                    f"the {t.pkg_word}s you choose, `{{name}}` for the project's name. A start, not a rule: build "
                    "another way where the repo or the machine does.")
    return (f"Write the whole small project there: a build file naming exactly the chosen {t.pkg_word}s (at the "
            f"chosen versions) and the program. {_spike_run(t)}")


def _combined_how(ws) -> str:
    t = ws.profile.target
    d = deps.deps_dir(ws) / "spikes" / "_combined"
    return (f"A spike in `{d}/`: a small project naming every chosen {t.pkg_word} (one version each) and a program "
            f"using them together. {_spike_run(t)}")


def _dep(ws, tree, uid, _r) -> str:
    """`dep.<package>`: the decision of one package of the source (any other unit of the phase: unknown)."""
    name = uid.removeprefix(deps.PREFIX)
    pk = deps.packages(ws)
    if name not in pk:
        raise TakError(f"unknown package {name}")
    entry = pk[name]
    env = deps.env_info(ws) or {}
    prof = ws.profile
    s = [f"# Resolve third-party package `{name}`\n", _common(ws),
         (f"\nThe source uses `{name}`. Decide how the {prof.target.lang} target replaces it, prove the choice "
         "compiles, and record how the real library behaves. You write files under `.tak/deps/` of the workspace only. "
         "What tak's "
         "scan saw the code use of it is the hint `deps.inventory` (at the end).\n")]
    hints.offer(ws, "deps.inventory", "```json\n" + json.dumps(entry, indent=1)[:15000] + "\n```",
                "tak/source/depscan.py (the scan of imports and names) and the dep-lister's list",
                "The inventory entry of the package: its import names, the files that use it, and the names of it the "
                "scan read in the code (`surface`). A word the scan took for a use may be none, and a name reached "
                "another way (a re-export, a string, a build flag) is missed. `listed_by` says who put the package "
                "on the list: `rule` when tak's rules found it, `agent` when the dep-lister added it, with its "
                "`why` and the lines `at`.")
    if entry["files"]:
        s.append(_paths("Source files that use it (read the call sites)", [ws.source / f for f in entry["files"][:40]]))
    if env.get("site_packages"):
        s.append(f"Installed library source (read it for exact behaviour): `{env['site_packages']}`\n")
    if env.get("ok") is False:
        s.append("Note: installing the source's packages failed, so probes cannot be recorded; set "
                 "\"probes_skipped\" with that reason.\n")
    std_only = deps.std_only(ws)
    # The row `keep`. When a library's callers stay in the old language, resolvers kept its packages of the old
    # language and called them through the interpreter, under the name `binding`, which the table gives to another
    # thing (a native library with bindings of the target). Keeping is a valid choice; the row gives it a name of its
    # own, so that the steps after can tell the two. measured on a strong tier: kept under `binding` 4 of 5 without
    # the row, under `keep` 5 of 5 with it; on the cheap tier, which rewrites the package for the target: kept 0 of 5
    # without, 1 of 5 with, so the row names the choice and does not push toward it. A run with no caller in the old
    # language has no such row.
    offered = {s for s in deps.STRATEGIES if (not std_only or s in deps.STD_ONLY_STRATEGIES)
               and (s != "keep" or callers.callers(ws))}
    table = "\n".join(r for r in STRATEGY_TABLE.splitlines() if not r.startswith("| `") or r.split("`")[1] in offered
                      ) + ("" if std_only else "\n")
    s.append("\n## Strategies\n" + table + ("\nThis run allows no package from outside the workspace (std_only): only these strategies, with "
                                            '`"packages": []`.\n' if std_only else ""))
    crate_rules = ("- No package: the target's standard library, or the used surface translated or rewritten in the "
                   "facade." if std_only else
                   "- Native libraries that already have bindings for the target: use the binding.\n"
                   "- Prefer mature, widely used packages. Pin a version line (e.g. \"0.6\"). Check names and versions "
                   "exist.")
    s.append(f"""
Rules:
- Facade (one module per library) is the default: its contract lists ONLY the API the source uses, shaped the
  way the source uses it. Other modules will call the facade, never the package.
{crate_rules}
- Dev tools, linters, formatters, type checkers and packages used only by tests: usually `drop`.
- If the package is not imported at all (`imported: false`) it is a tool or plugin: decide from its role.

## Deliverables
1. `{deps.decision_path(ws, name)}`:
```
{DECISION_SCHEMA if "keep" in offered else DECISION_SCHEMA.replace("|keep|", "|")}
```
   `surface` lists every name of the package the code uses, read from the call sites (a trailing `*`, e.g.
   `yaml.*`, covers a prefix); the inventory's names are where to start.
2. If you chose packages: a spike in `{deps.spike_dir(ws, name)}/`, a tiny program that calls each used API of the
   packages the way the facade will. {_spike_how(ws)}
3. Facade strategies: probes in `{deps.probes_dir(ws, name)}/` — small {prof.source.lang} scripts
   (`*{prof.source.exts[0]}`) that call the REAL library with realistic inputs taken from the call sites and print
   the results deterministically (sort keys, no timestamps, no addresses). tak runs them in the source env
   and records the output as the oracle for the facade's tests. Cover edge cases the gaps mention.
   Probes run with: `{prof.source.probe_run or '(this pair has no probe runner)'}`.

Finish: `tak verify dep {name} --ws {ws.root}` must print "ok": true.
""")
    _pair_prompt(ws, "deps")
    return "".join(s)


LIST_SCHEMA = """{"packages": [
  {"name": "<a package the code uses, named as the draft writes it when the draft has it>", "action": "resolve"},
  {"name": "pytest", "action": "drop", "why": "only the tests import it: the target's own test framework replaces it"},
  {"name": "foo", "action": "not_a_package", "at": ["tests/old/x.c:12"],
   "why": "the include is inside a comment of an old test, no file of the repo or build uses it"},
  {"name": "PyYAML", "action": "resolve", "imports": ["yaml"], "at": ["tools/conf.py:3"],
   "why": "the rules took `yaml` for the repo's own folder examples/yaml/; the code imports the PyPI package"}
]}"""

BLIND_SPOTS = """- An import that names no file of the repo for sure but one its files could answer to (a file of that name
  anywhere, a folder of code of that name) is taken for the repo's own unless a manifest declares a package of it
  (the hint `deps.guessed` lists them); a quoted `#include "x.h"` that names no file is too (a generated header).
- Only the files git tracks are read, and of them only the code the analysis says the run builds and the tests it
  translates or keeps: vendored, generated or dropped files are not; manifests and build files in folders named like
  build output or environments ({skip}, and dot folders) are not either.
- A file that does not parse is not read (its imports are missing; see the hint `deps.unread`).
- An import whose package has another name than the import is named by the profile's short table of such names
  (`import_aliases`), else by the import's first part.
- Manifests are read only where the profile's patterns find them (its `manifest_deps`); a language with none
  declares no package, so only its imports make the draft. Build files are not read for the libraries they link
  or find, and a library loaded at run time (dlopen, a foreign-function call, a subprocess calling a tool the code
  needs) is not seen.
- An include or import of no standard module and no file of the repo becomes a package named by its first part
  (any unknown header is taken for a package, and a library with several header folders shows up several times).
{dev}"""


def _deps_list(ws) -> str:
    dr = deps.draft(ws)
    pk = dr["packages"]
    rows = [f"| {p['name']} | {', '.join(p.get('imports', [])[:3]) or '—'} | {len(p.get('files', []))} | "
            f"{'yes' if p.get('test_only') else ''} | {', '.join(p.get('declared_in', [])[:2]) or '—'} | "
            f"{p.get('draft_action')} |" for p in pk[:400]]
    hints.offer(ws, "deps.draft", "| package | imports | files | tests only | declared in | draft_action |\n"
                "|---|---|---|---|---|---|\n" + "\n".join(rows) + "\n"
                + (f"\n... and {len(pk) - 400} more (in the draft)\n" if len(pk) > 400 else ""),
                f"tak/source/depscan.py (scanner: {dr.get('scanner')}, {dr.get('files_scanned')} files read)",
                f"tak's rules made a draft of {len(pk)} packages. The whole draft, with the files and lines that use "
                f"each package and the manifests that declare it, is `{deps.draft_path(ws)}`. `draft_action` is "
                "what the old rule would do with no agent: drop one the code never imports or only its tests use.")
    hints.offer(ws, "deps.local", ", ".join(dr.get("local", [])[:200]), "tak/source/depscan.py",
                "Names the rules took for the repo's own code.")
    hints.offer(ws, "deps.stdlib", ", ".join(dr.get("stdlib", [])[:200]), "tak/source/depscan.py",
                "Names the rules took for the standard library.")
    hints.offer(ws, "deps.guessed", ", ".join(dr.get("guessed", [])[:200]), "tak/source/analyze/imports.py",
                "Imports the rules took for the repo's own with no file they name for sure: a file or folder of the "
                "repo has that name. A package of the same name is the likeliest miss.")
    hints.offer(ws, "deps.unread", [str(e) for e in dr.get("errors", [])[:50]], "tak/source/depscan.py",
                "Files the scan did not read (they do not parse): their imports are missing from the draft.")
    hints.offer(ws, "deps.blind_spots",
                BLIND_SPOTS.format(skip=", ".join(sorted(ws.profile.source.skip_dirs)) or "none named",
                                   dev=(f"- A manifest whose file name holds {', '.join(ws.profile.source.dev_words)}"
                                        " is read as dev-only packages." if ws.profile.source.dev_words else "")).rstrip(),
                "tak/phases/deps/brief_deps.py BLIND_SPOTS", "Where the scan's rules go wrong: search the code for these.")
    libs = analyze.base.libraries(ws)
    where = (f"the module `{ws.module}`'s own code and tests (the other modules list their own)" if ws.module
             else "the whole repo")
    text = "".join([
        "# The full list of third-party packages\n", _common(ws),
        f"""
Every later step works only from this list: a package that is not on it is never replaced, and the code that uses
it is translated with nothing to call. List the third-party packages of {where}. tak's rules made a draft
({len(pk)} packages: the hint `deps.draft`, at the end); rules miss things silently, so search the code yourself,
do not only read the draft.
""",
        ("\n### Libraries the analysis names (" + str(analyze.base.libraries_path(ws)) + ")\n"
         + "\n".join(f"- {n}: {e}" for n, e in sorted(libs.items())) + "\n") if libs else "",
        f"""
## Deliverable
`{deps.list_path(ws)}` (the one file you write):
```
{LIST_SCHEMA}
```
- Each third-party package the code uses, once: `resolve` (a resolver decides what replaces it), or `drop` (no
  resolver: the code never imports it, or only its tests do; it is a tool, a plugin, a pin of another package, or
  the target's own test framework replaces it).
- A name of the draft that is no package (the repo's own code, the standard library, a name in a comment or a
  string): `not_a_package`, best with the lines that show it (`at`), so a person can see which rule was wrong. A
  name of the draft you leave out of the list is not replaced either.
- A package the draft does not have: give `imports` (the names as the code or the build file writes them: a
  module, a header, an import path, `-lz`), `at` (the lines of the source that import, link or declare it) and
  `why` (which rule hid it). Its used names are then read from the code like any other package's.
- `drop` and `not_a_package` need a `why` of a sentence ({itemcheck.WHY_MIN}+ characters).
- `resolve` is the safe answer when you are not sure: its resolver reads the call sites and may still drop it. You
  may drop a package the code imports (its use is dead, the target does it another way); say why.

tak checks (`tak verify deps list`): the list's form (each item a name and an action, a `why` for `drop` and
`not_a_package`), and that each line you cite in `at` is there. What it notices beyond that (a package of the draft
left out, a dropped package the code imports, a cited line without the name) is advice, shown with the result.

Finish: `tak verify deps list --ws {ws.root}` must print "ok": true.
"""])
    _pair_prompt(ws, "deps")
    return text


def _deps_consolidate(ws) -> str:
    decs = deps.all_decisions(ws)
    _pkgs, conflicts = deps.merged_packages({n: x for n, x in decs.items() if not x.get("_invalid")},
                                            ws.profile.target.manifest_name_fold, ws.profile.target.pkg_word)
    rows = [f"| {n} | {x.get('category')} | {x.get('strategy')} | "
            f"{', '.join(c['name'] + ' ' + c['version'] for c in deps.chosen(x)) or '—'} | "
            f"{'yes' if x.get('facade') else 'no'} | {'FALLBACK' if x.get('fallback') else ''} |"
            for n, x in sorted(decs.items())]
    frameworks = [n for n, x in decs.items() if x.get("category") == "framework"]
    text = "".join([
        "# Consolidate third-party dependency decisions\n", _common(ws),
        f"\nEvery package has a verified decision in `{deps.deps_dir(ws) / 'decisions'}`. Make them work as ONE set.\n",
        "\n| package | category | strategy | target packages | facade | |\n|---|---|---|---|---|---|\n", "\n".join(rows), "\n",
        ("\n### Version conflicts to fix\n" + "\n".join(f"- {c}" for c in conflicts) + "\n") if conflicts else "",
        f"""
## Tasks
1. Same target package => one version and one feature set everywhere. Edit the decisions that disagree.
2. Pick ONE async runtime (if any package needs async), one error style, one logging package, and make the
   decisions agree with that choice.
3. Write `{deps.conventions_md(ws)}`: sections for the shared runtime, error style, logging, and one section per
   framework ({', '.join(frameworks) or 'none'}) holding its convention merged from the decisions. Every agent of
   the migration must follow this file, so be concrete (types, patterns, where things go).
4. {_combined_how(ws)}
5. For EVERY decision you changed, `tak verify dep <package> --ws {ws.root}` must print "ok": true.

Finish: `tak verify deps consolidate --ws {ws.root}` must print "ok": true (no version clashes, every framework
has a convention, all packages build together).
"""])
    _pair_prompt(ws, "deps")
    return text
