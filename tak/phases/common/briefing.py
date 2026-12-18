"""What every brief shares: the header every brief starts with (_common), the paths and pair prompts, a unit's facts,
the module and facade notes."""

from __future__ import annotations

import json
import re
from pathlib import Path, PurePosixPath

from tak.boundary import callers, design, linkage
from tak.boundary.exportlayer import shown
from tak.core.util import TakError, read_json
from tak.profiles import cards
from tak.profiles.pairs import PRECEDENCE
from tak.run import env, hints, modulesjson, recipe
from tak.run.ws import Workspace
from tak.source import analyze, deps
from tak.source.tree import ROOT, ModuleTree
from tak.units import ownbook
from tak.units.plan import find_unit
from tak.units.plannames import package


def _paths(title: str, items) -> str:
    items = [str(i) for i in items if i]
    if not items:
        return ""
    return f"### {title}\n" + "\n".join(f"- {i}" for i in items) + "\n"


# The words of a master's brief (tak/phases/common/brief_master.py, tak/phases/measure/brief_measure.py): the one agent of a whole job may start
# sub agents of its own. "if your program has a tool for that": the same words for every agent program.
SUB_AGENTS = ("You may start sub agents, if your program has a tool for that, as many as you want and in whatever way "
              "you choose.\n")
# The head of a master's "an agent worked on this before you" (tak/phases/common/brief_master.py `_again`, tak/phases/measure/brief_measure.py):
# in a trial, three sessions of one agent were cut in the middle, and the agent sent after them found no word of
# what was done.
AGAIN = ("\n## An agent worked on this before you\n"
         "Its session ended before the job was handed in (it was cut, or it came back without what the check asks). ")


def last_failed(last: dict | None) -> str:
    """The unit's last receipt (`ws.receipt(phase, uid)`), when its check failed: the errors on one line."""
    return f"\nThe last check failed: {last['errors']}\n" if last and not last.get("ok") else ""


def last_said(rc: dict) -> str:
    """The errors of the unit's last check (its receipt, or {}), one per line under a heading of their own."""
    last = "".join(f"- {e}\n" for e in rc.get("errors") or [])
    return f"\n## The last check said\n\n{last}" if last else ""


def ran_last(rc: dict) -> str:
    """What the unit's last check ran (its receipt's `ran`, or {}), cut at 600 characters."""
    return f"\nWhat it ran last time: `{json.dumps(rc.get('ran'))[:600]}`\n" if rc.get("ran") else ""


# Where the boundary layer stands against the target's rules on clean code: said once by the
# kit, in every brief and with hints off, for every target, so no profile (nor one an agent drafts) has to remember
# to leave room for it, and no note of a profile reads as "the old code cannot call the new"
#
# "the standard library only" is among the rules it names only in a run that has that rule (config std_only). The
# sentence named it in every run, and the agents that decide on the source's libraries read it as a rule of their
# run: they rewrote, by hand and on the standard library, libraries the target's registry has a mature package for,
# and said so ("the package would be the choice, but this run allows the standard library only"). Every rewrite is a
# module of its own to plan, write and review, and code a library would have given tested.
# Seen on one agent program (in four runs of one project, 13 of 29, 42 of 54, 34 of 58 and 11 of 20 rewrites gave
# such a rule as their reason); not measured there with the words changed. Measured on Claude Code, whose agents
# gave no such reason: a library with a mature package rewritten by hand 2 of 3 before, 2 of 3 after (no more wrong
# than before).
def layer_rule(ws: Workspace) -> str:
    std = "the standard library only, " if deps.std_only(ws) else ""
    return ("The target's rules on clean code (none of its forbidden constructs, no foreign-function calls, "
            f"{std}and every ban of the kit's notes) are about the code translated to the target. The boundary "
            "layer (the files the boundary-designer names in `layer_files`, through which code still in the old "
            "language, a kept test suite or a caller, reaches the new code) may use what they forbid, in its own "
            "files only. None of these rules is a reason to give up a kept suite or a caller.\n")


def _build_style(ws: Workspace) -> None:
    """A hint for the units that change the repo's own build (the mixed build, the delivery)."""
    hints.offer(ws, "build.style", "Follow the repo's own build style: the same commands, the same flags, the "
                "target's output linked or installed where the old build's was. Keep the change as small as it can "
                "be.", "tak/phases/common/briefing.py (the kit's own advice)",
                "How to change a build that is not yours: advice, no check reads it.")


# Include instructions for long-running `tak verify` commands in every brief, even with hints disabled.
# The runner must support background commands or polling a log without losing the process.
# The kit's own words, each said once to the agent whose brief uses it. They are plain English
# words with a meaning of the kit, and no brief said that meaning. One text per word, here; brief() (tak/phases/table.py)
# adds the "## Words" block. `seen` is how a brief is known to use the word: as a whole word, any case, except "way",
# which is also a plain word: it counts as the kit's word next to a card or a face, or as a key of an answer.
WORDS = {
    "way": (r'"way"|`way`|\bcards?\b|\bfaces?\b',
            ("how code still in the old language (a kept test suite, a module not yet rewritten) calls the new code, "
            "by a short name (`c-abi`, `binding`, ...); the boundary-designer chooses it.")),
    "card": (r"\bcards?\b",
             ("a file of the kit's profiles that describes one thing the kit knows how to do (a way, a build system, "
             "a tool that makes code, what a language does). A person wrote it, so what it says is a hint.")),
    "face": (r"\bfaces?\b",
             ("the part of a language's profile that says how that language serves one way: what it builds and how "
             "(`[[target.out_faces]]` of a target.toml, `[[source.in_faces]]` of a lang.toml).")),
    "twin": (r"\btwins?\b",
             ("a small program in the old language, written for a measure, that does what the spec asks where the "
             "old code has no program of its own; the new code's output is compared with what it prints.")),
    "glue": (r"\bglue\b",
             ("small code that only joins two parts and has no logic of its own. For a measure: the files that run "
             "a case on the new code (a kept suite's bridge, a driver, a twin).")),
}


def words(text: str) -> str:
    """The "## Words" block of a brief: the meaning of each word of WORDS the text uses; "" when it uses none."""
    got = [(w, say) for w, (seen, say) in WORDS.items() if re.search(seen, text, re.IGNORECASE)]
    if not got:
        return ""
    return ("\n## Words\nWords of the kit this brief uses:\n" + "".join(f"- **{w}**: {say}\n" for w, say in got))


LONG_RULE = ("\nA `tak verify`, a build or a test run can take longer than one shell command may run (a corpus "
             "recorded on the old program, builds from a clean copy: 20 to 30 minutes). Run it with a timeout as long "
             "as your shell tool allows, or with that tool's own background mode, which tells you when it ends. A "
             "process you start with `&`, `nohup` or `setsid` can be stopped from outside without a trace: its log "
             "stays empty and no exit line is written. When you wait on such a log, check at each look that the "
             "process still runs (`kill -0 <pid>`); when it does not, start the check again, do not go on waiting.\n"
             # Bound the output and duration of manually run cases, as tak does for its own case runs.
             "When you run the old or the new program yourself to look at a case, give it a time limit (`timeout`) "
             "and cap what you read of its output (`| head -c 1000000`), into a file rather than a shell variable: "
             "a program under test can loop or print without end, and a few such runs at once fill the machine's "
             "memory.\n")

# State behavior-preservation and target-language design requirements in every plan and implementation brief.
CONTRACT_RULE = ("\n### What is the contract\nThe target must keep (a) the behaviour a caller sees from outside: "
                 "results, output, errors, files written; and (b) the public interface the run keeps: the installed "
                 "interface files or exported API, the programs and their command lines, the names the run's spec pins, the "
                 "contract files of the plan, and the types a layout table lists (old code reads them straight from "
                 "memory). Nothing else of the source is a contract: its internal types and structs, how it splits its "
                 "functions, its variable names, the order of its statements. Do the source's work, and write the code "
                 "the target language's own way (its usual types, error handling, collections and ownership); keep a "
                 "shape of the source language (a record laid out its way, an error code, a pointer walk) only where the public "
                 "interface or a layout table needs it, and only there.\n")


def _writes_target(ws: Workspace, files) -> bool:
    """Does a unit with these files write code of the target language: one of them has an ending of the target's
    profile. Not known (no file said yet, a profile with no endings yet) counts as yes: the notes are offered."""
    exts = set(ws.profile.target.exts or [])
    files = [f for f in files or [] if f]
    return not exts or not files or any(PurePosixPath(str(f)).suffix in exts for f in files)


def _rules_hint(ws: Workspace) -> None:
    """The kit's notes on writing the target's code, and the word that an agent drafted them in this run: for the
    units that write code of the target language (and the planner, who writes its signatures). A unit that writes
    docs, an answer file, a review, or code in the source's language is not offered them: they are not about its
    work, and it could only set them aside (half of the 205 lines the book of set-aside hints had on `rules.files`)."""
    prof = ws.profile
    hints.offer(ws, "rules.files", [f"`{f}`" for f in prof.rule_notes], "the kit's profiles (the target's RULEBOOK.md, "
                "the bridge's RULES.md)", f"The kit's notes on writing {prof.target.lang} code from "
                f"{prof.source.lang} code; read them before you write code. Order: {PRECEDENCE}.")
    if prof.drafted and not prof.pending:
        hints.offer(ws, "profile.drafted", f"The {', '.join(prof.drafted)} profile and rules were drafted in this run "
                    "by an agent (the kit has no hand-written ones): they are newer and less tried than the others.",
                    "tak/phases/analyze/drafts.py")


def _owns_layer(ws: Workspace, uid: str, files) -> bool:
    """Is a file of the layer (the boundary-designer's `layer_files`) this unit's: by its plan, or given to it by the
    kit (`.tak/owners`: a layer file no plan took goes to ROOT's integration unit, tak/units/ownbook.py)."""
    layer = set(design.layer_files(ws))
    return bool(layer and (layer & set(files or []) or any(u == uid and f in layer
                                                           for f, u in ownbook.by_file(ws).items())))


def _layer_mode(ws: Workspace, uid: str, files) -> str:
    return "full" if _owns_layer(ws, uid, files) else "pointer"


def ws_line(ws: Workspace) -> str:
    """The first line of a brief's head: the workspace every tak command of the brief takes."""
    return f"Workspace: `{ws.root}` (always pass `--ws {ws.root}` to tak)\n"


def _common(ws: Workspace, *, rules: bool = False, layer: str = "pointer") -> str:
    """The head of every brief. `rules`: the unit writes code of the target language (_rules_hint). `layer`, how much
    of the boundary-designer's answer is shown: "full" for a unit that writes or builds the layer, "pointer" (one
    line: where the answer is) for the others, "own" for a builder that prints the designer's notes in its own
    text (ROOT's plan, the layer's review: they were printed twice). The lean form is the default, so a new builder
    shows nothing it did not ask for. In real runs the full answer was 2.5 KB of two briefs in three."""
    prof = ws.profile
    if rules:
        _rules_hint(ws)
    lock = deps.lock_path(ws).exists()
    allowed = design.forbidden_allowed_in(ws)
    return (ws_line(ws)
            + f"Source repo (READ-ONLY): `{ws.source}`\n"
            f"Target repo (write here): `{ws.target}`\n"
            f"Languages: {prof.source.lang} -> {prof.target.lang}\n"
            + "".join(f"The run's spec (the user's words: a requirement, it wins over every note of the kit): `{f}`\n"
                      for f in prof.spec_files)
            + (f"Forbidden patterns ({', '.join(f'`{rx}`' for rx in prof.target.forbidden)}) are allowed only in "
               f"these target paths (a run setting; the rule files say how to use them there): "
               + ", ".join(f"`{g}`" for g in allowed) + "\n" if allowed else "")
            + layer_rule(ws)
            + (f"Dependency decisions of this run (made by the deps step; every unit follows them): "
               f"`{deps.deps_md(ws)}` — allowed packages, facades, conventions\n" if lock else "")
            + (_std_only_note(ws) if deps.std_only(ws) else "")
            + (_module_note(ws, layer) if ws.module else _layer_note(ws, layer)) + _kept_code_note(ws)
            + _tools_note(ws)
            + _recipe_note(ws) + LONG_RULE)


def _recipe_note(ws: Workspace) -> str:
    """Once the target's recipe is frozen (a recipe-writer wrote it): how a unit says one of its commands is wrong or
    missing for its work (tak/run/recipewrong.py), so that it is fixed where it is, not worked around."""
    if not recipe.by_agent(ws) or recipe.load(ws, "target") is None:
        return ""
    return (f"\nThe target's commands (build, test, fetch, packages, the programs in `tools`) are the run's recipe, "
            f"`{recipe.path(ws, 'target')}`: no agent can change it. When one of them is wrong or missing for your work "
            "(the build tool fetches no package and the recipe has no `fetch`, a test command that cannot run one "
            "file), do not work around it: report it, then end your turn, saying so: `tak recipe wrong target --key "
            "<the recipe's key> --why \"<what it does wrong, what it should do>\" --unit <your unit id> --evidence "
            f"cmd:<log id> --ws {ws.top.root}` (the log of the failed run, as tak printed it; or `--run \"<a command "
            "that shows it>\"`: tak runs it and keeps its log). The recipe-writer changes the recipe and your unit "
            "goes out again; that return is not counted as a try.\n")


def _tools_note(ws: Workspace) -> str:
    """Tools installed for the run (tak/run/env.py): a shell of this session does not see them by itself; in a yolo
    run, how to ask for one the machine lacks."""
    out = ""
    if env.book(ws)["path"] or env.book(ws)["vars"]:
        out += (f"\nTools installed for this run: run `source {env.sh_path(ws)}` in your shell before a build or test "
                "command (tak's own commands see them already).\n")
    if ws.top.config.get("yolo"):
        out += ("\nA tool your work needs is not on this machine (a compiler, a runner, a generator): do not install it "
                f"yourself. Write `{{\"tools\": [{{\"tool\": \"<name>\", \"why\": \"<one line>\"}}]}}` to "
                f"`{env.wanted_dir(ws)}/<your unit id>.json` and end your work, saying so: tak has an env-installer "
                "install it, then sends your unit out again.\n")
    return out


def _layer_note(ws: Workspace, layer: str = "full") -> str:
    """A repo of one module whose kept suites or public API reach the code: the boundary-designer's answer (`layer`:
    see _common)."""
    if layer == "own":
        return ""
    return ("\n" + txt) if (txt := design.notes_text(ws) if layer == "full" else design.pointer_text(ws)) else ""


def _std_only_note(ws: Workspace) -> str:
    """A std_only run (config): the target's rule, and how each boundary kind's export layer works with no crate."""
    t = ws.profile.target
    rule = t.std_only_rule or f"Only {t.lang}'s standard library: no package from outside the workspace."
    layers = [f"an export layer of kind `{b.kind}`: {b.std_only}" for k in cards.boundary_kinds()
              if (b := cards.load_boundary(k, ws.langs[1])).crates and b.std_only]
    return (f"This run allows no package from outside the workspace (a setting of this run: it wins over every "
            f"note of the kit): {rule}"
            + (" In " + "; in ".join(layers) + "." if layers else "") + "\n")


def _kept_code_note(ws: Workspace) -> str:
    fs = ws.top.state.get("target_code_kept") or []
    if not fs:
        return ""
    dirs = sorted({f.split("/")[0] + ("/" if "/" in f else "") for f in fs})
    return (f"Code already in {ws.profile.target.lang} is kept as it is in the target repo ({len(fs)} files: "
            f"{', '.join(f'`{d}`' for d in dirs[:10])}): use it as a dependency (a workspace member or a path "
            "dependency), never change it.\n")


def _module_options(ws: Workspace) -> list[dict]:
    mine = set(analyze.base.module_entry(ws).get("paths") or []) if ws.module else None
    return [o for o in analyze.base.options(ws) if mine is None or o.get("file") in mine]


def _module_note(ws: Workspace, layer: str = "full") -> str:
    """A repo split into modules: where this module stands among the others (for every unit), then who calls it from
    the old language and what it must keep exporting (`layer`, see _common: "pointer" gives a count and where the
    answer is; "own" keeps the callers and leaves the designer's notes to the builder's own text)."""
    md = modulesjson.modules(ws)
    done = ws.modules_done
    pk, word = package(ws), ws.profile.target.pkg_word or "package"
    said = isinstance((read_json(ws.plan_json(ROOT), default={}) or {}).get("package"), dict)
    s = [(f"\nThis repo is migrated module by module ({' → '.join(md['order'])}). This is module `{ws.module}` "
         f"({analyze.base.module_entry(ws).get('purpose', '')}); its code is the source files listed for it. The target "
         f"repo is one {ws.profile.target.lang} workspace with one {word} per module; this module's {word} is "
         f"`{pk['name']}`, in the directory `{pk['dir']}/` of the target repo"
         + ("" if said else " (a draft: ROOT's plan may put it elsewhere or name it otherwise with "
            '`"package": {"dir": "<folder>", "name": "<name>"}`; tak builds and links it there, by that name)')
         + ".\n")]
    if done:
        plans = ", ".join(f"`{ws.top.tak / 'modules' / d / 'plan'}`" for d in done)
        where = ", ".join(f"`{d}` (`{package(ws, d)['dir']}/`)" for d in done)
        s.append(f"Modules done before it are already in the target repo: {where} (their "
                 f"{ws.profile.target.pkg_word}s). Use them as dependencies where this module's code calls them. Do not change their files, "
                 "but in a fix round of the mixed build, when a failing case's cause is in their code (the case runs "
                 "it and the wrong output comes from there): then fix it there. tak runs their translated tests and "
                 "difftest again after the round, and a test of theirs that passed and fails now comes back to you as "
                 f"a failure. Their plans and contracts: {plans}.\n")
    es = [e for e in callers.callers(ws) if design.layered(ws, e)]   # not `none`, `migrate_callers`: the notes say why
    if layer == "pointer":
        if es:
            s.append(f"Code still in the old language calls this module through a layer ({len(es)} callers: a module "
                     "done later, a kept test suite, a native group, programs outside the repo), and it must keep exporting "
                     "the names they use: ROOT's plan of this module lists them (`exports`).\n")
        return "".join(s) + design.pointer_text(ws)
    for e in es:
        b = design.card_of(ws, e)
        way = design.way_of(ws, e) or "no way said"
        sym = linkage.surface(ws, e, symbols=True)
        types = [x["name"] for x in linkage.surface(ws, e) if x.get("kind") == "type" and not x.get("qualified")]
        names = ", ".join(shown(x) for x in sym[:30]) + (" ..." if len(sym) > 30 else "")
        who = (f"The native group `{e['native']}` (code that stays in its language for good) calls this module"
               if e.get("native") else
               f"Programs outside the repo call this module's public API (the run keeps "
               f"{', '.join(e['headers'][:4] + e['libraries'][:2])})" if e.get("public_api") else
               f"The kept test suite `{e['kept_suite']}` runs as it is and calls this module" if e.get("kept_suite") else
               f"Module `{e['from']}` stays in the old language until later and calls this module"
               + (" (found only by the old build: its objects link these names, no include line shows it)"
                  if e.get("link_pair") else ""))
        s.append(f"{who} (way `{way}`" + (f": {b.summary}" if b else "") + "). This module must keep exporting "
                 f"what it uses ({len(sym)} names: {names})"
                 + (f"; the card's rules (a hint): `{b.rules}`." if b else "; the boundary-designer's notes say how.")
                 + (f" It also uses {len(types)} types and macros of this module's interface files (they stay as they "
                    f"are in the mixed build{', in their facade if they have one' if b and b.facade_dir else ''}"
                    f"): {', '.join(types[:20])}{' ...' if len(types) > 20 else ''}."
                    if types else "") + "\n")
    if layer == "full" and (txt := design.notes_text(ws)):
        s.append(txt)
    return "".join(s)


def _facade(ws: Workspace, node: str) -> str:
    """Extra context for a dependency facade node (empty for normal nodes)."""
    name = deps.facade_package(node)
    lock = deps.load_lock(ws) if name else None
    p = (lock or {}).get("packages", {}).get(name)
    if not p:
        return ""
    v = p.get("vendor") or {}
    rec = deps.recorded_path(ws, name)
    return "".join([
        (f"\nThis is the dependency FACADE for source package `{name}` (strategy `{p.get('strategy')}`). Its public API is\n"
        "exactly the used surface in the spec, shaped the way the source uses it; the "
        f"{ws.profile.target.pkg_word}s it wraps stay private to it. It writes a file of its own (in `owned_files` or "
        "a unit), which the code that used the package calls: no other node's unit is given this contract.\n"),
        _paths("Facade inputs", [deps.spec_md(ws, name), deps.decision_path(ws, name),
                                 *deps.probe_files(ws, name), rec if rec.exists() else ""]),
        _paths("Library source to translate (vendored)", [Path(v["dir"]) / f for f in v.get("files", [])]) if v else "",
    ])


def _idiom(ws: Workspace) -> None:
    """The target profile's `idiom`: how code of that language is usually written (a hint)."""
    t = ws.profile.target
    hints.offer(ws, "target.idiom", (t.idiom or "").strip(), f"the {t.lang} profile's idiom",
                "How code of this language is usually written: write yours this way; the contract above still wins.")


def _pair_prompt(ws: Workspace, name: str) -> None:
    """The profiles' notes for this phase: a hint (tak/run/hints.py), in the brief's Hints section."""
    hints.offer(ws, f"prompt.{name}", ws.profile.prompt(name).strip(), f"the kit's profiles ({ws.profile.name}: "
                f"prompts/{name}.md of the target and the bridge)", "Notes for this phase; later sections win.")


def _unit(ws: Workspace, tree: ModuleTree, uid: str):
    if (u := find_unit(ws, tree, uid)) is None:
        raise TakError(f"unknown unit {uid}")
    return u
