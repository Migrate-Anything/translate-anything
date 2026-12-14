"""Briefs for old and new code side by side: the mixed-build integrator and the final wire."""

from __future__ import annotations

from tak.boundary import callers, design, exportlayer, layout
from tak.core.util import read_json
from tak.phases.analyze.brief_kept import suite_files_note
from tak.phases.common.briefing import (
    _build_style,
    _common,
    _module_options,
    _pair_prompt,
    _paths,
    last_failed,
)
from tak.phases.modules import hybrid, wire
from tak.run import hints
from tak.source import analyze
from tak.source.analyze import keptbook
from tak.testing import acceptance, kept, mixedbook, schemas
from tak.units import grammar, plan


def _options_note(ws) -> str:
    """The module's build-time settings the tests vary: the Rust side reads them at run time (the plan's api)."""
    if not (opts := _module_options(ws)):
        return ""
    return ("   The tests build the old code with other values of settings chosen at build time: " +
            ", ".join(f"`{o['name']}` (default `{o['default']}`)" for o in opts) + ". The target reads them at run "
            "time (the plan's api has their settings): make the kept interface files pass a program's build-time "
            "values on to the target at run time, as the edge kind's hybrid notes say; a flag on a compile line "
            "does not reach a library built once.\n")


def _build_notes(ws) -> str:
    """The old build's own way to run the layer's build command and link what it makes: for each layer the
    boundary-designer's answer builds into a file (its build words, else the target's out face of the way: design.
    build_of), one section for each build system the repo is built with (its card), those words in the placeholders.
    The build systems' cards are hints (none with hints off): the answer's words are then said plainly."""
    seen, out = set(), []
    for g, bw in design.builds(ws):
        if (k := tuple(bw.get(x, "") for x in design.BUILD_KEYS)) in seen:
            continue
        seen.add(k)
        holes = hybrid.build_holes(ws, bw)
        systems = hybrid.build_systems(ws)
        out += [f"\n## The repo's build system `{s.name}`: running the build of way `{g['way']}` and linking what it "
                f"makes\n\n" + s.notes(holes, mixed=True) for s in systems]
        if not systems:
            out.append(f"\nWay `{g['way']}` is built by `{holes['build_cmd'] or 'the target build'}` and makes "
                       f"`{holes['artifact']}`" + (f"; link lines add `{holes['link_flags']}`" if holes["link_flags"]
                                                   else "") + ".\n")
    return "".join(out)


def _hybrid(ws, tree, uid, rnd) -> str:
    """The mixed build of one module: the old build of the whole repo with this module's new code in it."""
    bs = hybrid.boundaries(ws)
    pk = ws.profile.target.pkg_word
    base = ws.receipt(hybrid.PHASE, uid + ".baseline")
    last = ws.receipt(hybrid.PHASE, uid)
    why = ("Code still in the old language calls it" if callers.callers(ws) else
           "No code in the old language calls it, but the repo's tests reach it, and they run through the old build")
    _card_hint(ws, bs)
    return "".join([
        f"# Mixed build: wire module `{ws.module}` into the old build\n", _common(ws, layer="full"),
        f"\nModule `{ws.module}` is now in {ws.profile.target.lang} (its {pk} `{ws.module}` in the target repo). {why}, "
        "so before the next module starts, the old build of the WHOLE repo must "
        "work with the new code in place of the old one, and the repo's tests must still pass.\n\n"
        f"1. Change the mixed tree `{mixedbook.tree(ws)}` (a copy of the source with the modules done before already "
        "wired in; edit it freely, tak saves your change as this module's patch): delete the module's old source "
        "files and take them out of the build files; keep what the callers still need (an interface file they "
        "include, a small shim) and name each such old file in `\"kept_old\": {\"<file>\": \"<why>\"}`; link the target's "
        "build of the module where the old code was linked, the way the callers reach it (above: the boundary-"
        "designer's answer).\n"
        + _paths("The module's old source files", [ws.source / f for f in analyze.base.files_with(ws, "migrate")]) +
        (f"   Its grammar files go too, with their generator's rule in the build files: {grammar.files_of(ws)}.\n"
         if grammar.files_of(ws) else "") +
        _options_note(ws) +
        # the format by a command, not by the kit's code file (the story and the counts: tak/testing/schemas.py)
        f"2. Write `{mixedbook.config_path(ws)}` in the format of a kept test suite (`{schemas.cmd('kept')}`) "
        "with `\"suite\": \"integrate\"`: `source_build` builds the repo and its tests the old way (in a fresh "
        f"copy of the source), `target_prebuild` builds the module's {pk} in the target repo (release), "
        "`target_build` builds the mixed tree the same way (tak runs it in a fresh copy of the tree)"
        + (", and tak runs the kept suites' cases below in that copy. Add `cases` of your own only for tests of the "
           "old build that no kept suite has (e.g. a `make check` of a library), one case per test, with the source "
           "test files each runs.\n" if any(hybrid.kept_cases(ws).values()) else
           ", and the cases run the repo's tests and programs that reach this module (its own tests, the callers' "
           "tests, programs that use it), one case per test, with the source test files each runs.\n"),
        ("   `checks` (optional): `[{\"cmd\": \"<a command>\", \"why\": \"<what it tries>\"}]`, your own tries of the "
         "layer (a small program that calls the module through it); tak runs each in the built copy of the mixed "
         "tree, and each must exit 0.\n"),
        _kept_suites_note(ws),
        _build_notes(ws),
        ("\nFacade headers: tak copies each of the module's facade headers over the old header before every build "
         "of the callers (in its own copy of the tree; do not edit these headers or copy them yourself): "
         + ", ".join(f"`{h}` (from `{f}`)" for h, f in exportlayer.facade_headers(ws).items())
         + ". The callers compile "
         f"against them unchanged and link the {pk}'s library with the C++ standard library.\n")
        if exportlayer.facade_headers(ws) else "",
        ("\nC code of the mixed build reads some of the module's structs straight from memory: tak reads their "
         "layout from the debug info of the mixed build's object files and compares it with the old build's. Build "
         "the C side with the old build's flags and `-g` (" + "; ".join(layout.view(ws).get("build_flags") or [])
         + ").\n") if layout.types(ws) else "",
        ("\ntak also runs the repo's acceptance cases that cover this module on the programs the mixed build makes: "
         + ", ".join(f"`{p}`" for p in hybrid.acc_programs(ws).values()) + ". target_build must build them where "
         "the old build does.\n") if hybrid.acc_programs(ws) else "",
        last_failed(last),
        f"\nThe cases failed on the source: {base['errors']}\n" if base and not base.get("ok") else "",
        kept.answer_note(ws, mixedbook.idir(ws) / "baseline.json") if kept.cases(
            read_json(mixedbook.config_path(ws), default={}) or {}, ws.source) else "",
        # The end of each of the two sentences changed with the fix rounds, no error behind it: they named a command
        # that is gone (`tak route hint`) and a first round's fixer; one agent owns the fix loop after this step now.
        ("\nDo not change the target repo: a problem in the module's own code (a missing export, a wrong result) is for "
        "the fix loop after this step (say what you found in your result).\n"
        "\nWhen the mixed build fails only because the target does not export a name the kept interface files call, "
        "finish anyway: the fix loop after this step has it.\n"
        f"\nFinish: `tak verify hybrid --ws {ws.root}` must print \"ok\": true (the old code is out but `kept_old`, the "
        "mixed build builds, the first cases pass on the source, your checks pass).\n")])


def _card_hint(ws, bs: list) -> None:
    """The kit's cards of the ways chosen (c-abi, binding): which old files stay, how the old build links the
    target's library. A hint."""
    _build_style(ws)
    if bs:
        hints.offer(ws, "mixed.card", [{"way": b.kind, "old_files_that_stay": b.keep_globs, "how": str(b.hybrid)}
                                       for b in bs], "profiles/boundaries/*/ (keep_globs, hybrid.md)",
                    "How the kit's card of each way wires a mixed build. Files its keep_globs match stay without a "
                    "word in kept_old.")


def _all_in(ws) -> str:
    """The first words of a final wiring's brief: no module is in the old language any more."""
    return f"\nEvery module of the repo is now in {ws.profile.target.lang}"


def _wire_edge(ws, tree, uid, _r) -> str:
    """A split repo's final wiring of one edge: the layer an old caller used, kept, dropped or wired."""
    e = wire.edge_of(ws, uid)
    layer = sorted({x["file"] for x in plan.exports(ws, e["to"], strict=True)})
    way = design.way_into(ws.top, e["to"], e)
    b = design.card(ws, way)
    pk, lang = ws.profile.target.pkg_word, ws.profile.target.lang
    text = "".join([
        f"# Final wire: edge `{e['from']}` → `{e['to']}` ({way}{', deferred' if e.get('deferred') else ''})\n",
        _common(ws),
        _all_in(ws) + f". While `{e['from']}` was still in the old "
        f"language, `{e['to']}` exported an extra layer for it (way `{way}`{f': {b.summary}' if b else ''}): "
        + (", ".join(f"`{f}`" for f in layer) or "no files listed") + ".\n"
        + (f"This edge was deferred: nothing wired it yet. Make the caller's {pk} use the module's {pk} directly "
           "(a dependency in its manifest, calls to its API), then write action `wired`.\n" if e.get("deferred") else
           "Decide: **keep** the layer when something outside the migrated code still needs it (users of the "
           "library's C API, a kept test suite or boundary code that links it, a rule of the run's spec), or **drop** "
           f"it (delete its files, take them out of the {pk}, and set its library types back to what it needs "
           f"now; tak removes its own layout file then). Callers in {lang} use the module's {pk} API directly.\n"
           + ((b.drop_hint or f"A layer with facade headers also has their build in the {pk}'s build files "
                                "(the edge kind's rules): take them out with it.") + "\n" if b and b.facade_dir else ""))
        + f"Write `{wire.decision_path(ws, uid)}`: {{\"action\": \"drop\" | \"keep\" | \"wired\", \"files\": [...], "
        "\"reason\", \"confidence\"}. Do not change the modules' own logic.\n"
        f"Finish: `tak verify wire {uid} --ws {ws.root}` must print \"ok\": true (the target builds; a dropped layer's "
        "files are gone).\n"])
    _pair_prompt(ws, "integrate")
    return text


def _wire_kept(ws, uid: str) -> str:
    """A kept suite's target half for the whole target (split repo, final wire)."""
    s = wire.suite_of(ws, uid)
    cfg = read_json(keptbook.config_path(ws, s))
    base = read_json(keptbook.baseline_path(ws, s)).get("cases", {})
    eg = [c["cmd"] for c in kept.cases(cfg, ws.source) if c["id"] in base][:3]
    last = ws.receipt(wire.PHASE, uid)
    return "".join([
        f"# Kept test suite `{s['path']}`: build it against the whole target\n", _common(ws),
        _all_in(ws) + f". This suite of the source's own tests ran on "
        f"the old code at the start ({len(base)} cases; their outputs are the expected ones), and the modules' mixed "
        "builds ran its cases for each module. Now it runs on the whole target, with no old code left.\n\n"
        f"How it builds and runs on the source: `{keptbook.config_path(ws, s)}` (do not change it). Its source_build: "
        f"`{cfg.get('source_build', '')}`. Its cases run from the root of the built copy, e.g. "
        + "; ".join(f"`{c}`" for c in eg) + ".\n\n"
        f"Write `{wire.kept_path(ws, s)}` with only these keys:\n"
        "- `target_prebuild`: runs in the target repo (e.g. a release build of the programs and libraries).\n"
        "- `target_build`: runs in a fresh copy of the source (the cases then run there, as they are): put the "
        "target's programs and libraries exactly where the cases run them (copy or link the target's build "
        f"output in place of the old one, e.g. a program of `$TAK_TARGET_DIR` (built: `{ws.profile.target.binaries}`) "
        "to the path the cases call), and "
        "build what else the suite needs as the source_build does. Do not build the old code being migrated into "
        "it: the suite must test the target.\n" + suite_files_note(ws, s),
        last_failed(last),
        (f"\nFinish: `tak verify wire {uid} --ws {ws.root}` must print \"ok\": true (the suite builds against the "
        f"target and its first {kept.VERIFY_CASES} cases start; a case that fails for real goes to the final "
        "check's fix rounds).\n")])


def _wire_acc_build(ws, uid: str) -> str:
    """A split repo's acceptance at the final wire: the programs' target build."""
    fin = f"\nFinish: `tak verify wire {uid} --ws {ws.root}` must print \"ok\": true.\n"
    last = ws.receipt(wire.PHASE, uid)
    err = last_failed(last)
    progs = {n: p["path"] for n, p in acceptance.base.read_programs(ws).items() if not p.get("suite")}
    return "".join([
        "# Acceptance programs: build them against the whole target\n", _common(ws),
        _all_in(ws) + ". The acceptance cases ran these programs "
        f"of the old build (`{acceptance.base.build_path(ws)}`: `{acceptance.base.own_build(ws).get('source_build', '')}`): "
        + ", ".join(f"`{n}` at `{p}`" for n, p in progs.items()) + ". Now they run on the target.\n"
        f"Write `{wire.acc_build_path(ws)}` with only `{'` and `'.join(kept.TARGET_KEYS)}`: target_prebuild runs "
        "in the target repo (e.g. a release build); target_build runs in a fresh copy of the source and must put "
        f"the target's programs at those same paths (copy or link them; built: `{ws.profile.target.binaries}`). Do not "
        "build the old code being migrated into it.\n", err, fin])


def _wire_snippets(ws, uid: str) -> str:
    """A split repo's acceptance at the final wire: the snippets' target side."""
    fin = f"\nFinish: `tak verify wire {uid} --ws {ws.root}` must print \"ok\": true.\n"
    last = ws.receipt(wire.PHASE, uid)
    err = last_failed(last)
    cids = wire.snip_cases(ws, uid)
    cs = {c["id"]: c for c in acceptance.base.load_cases(ws)}
    rows = "".join(f"- `{c}`: {cs[c].get('task', '')} (source side: "
                   f"`{acceptance.base.acc_dir(ws) / cs[c].get('source_snippet', '')}`)\n" for c in cids if c in cs)
    return "".join([
        "# Acceptance snippets: write the target side\n", _common(ws, rules=True),
        (_all_in(ws) + ", so its API is final. These acceptance cases "
        "were written at the start with their source side only (code that uses the old library, the way real users "
        "do). Write the same use against the target's public API, printing the results exactly the same way:\n"),
        rows,
        f"Write each as `{ws.profile.target.snippet_run or '(the pair has no snippet_run)'}` expects"
        + (f" (the file: `{ws.profile.target.snippet_file.format(id='<id>')}`)" if ws.profile.target.snippet_file
           else "") + ", and map each case id to its file, relative to the target repo, in "
        f"`{acceptance.base.target_snippets_path(ws)}` (keep the entries already there). Do not change the cases or "
        "the library: a snippet that shows a real gap is still written; the final check sends its failure to the "
        "module.\n", err, fin])


def _kept_suites_note(ws) -> str:
    """Suites the analysis keeps to run as they are: in a split repo, the mixed build is where they run. tak runs
    the cases of a suite with a baseline at the repo level; the agent lists the others."""
    done = {str(s["path"]): s for s in keptbook.baselined(ws)}
    mine = hybrid.kept_cases(ws)
    out = ""
    if done and any(mine.values()):
        n = {g: len(v) for g, v in mine.items() if v}
        say = {"own": "its own (their test files are in this module)", "indirect": "a fixed sample of the whole "
               "suite (no test of the suite is in this module)", "callers": "some own cases of the modules that call "
               "this one (still the old code: they run this module's new code through it)", "regression": "the own "
               "cases of the modules done before that it calls (they passed then: a failure now is most likely this "
               "module's)"}
        out = ("\ntak runs these cases of the kept test suites (the old code's outputs are recorded) in the copy "
               "target_build built, with the same commands as on the source: "
               + "; ".join(f"{v} {say[g]}" for g, v in n.items()) + ". So target_build must build everything they "
               "run, as each suite's source_build does on the source: "
               + "; ".join(f"`{p}`: `{kept.full_config(ws, s).get('source_build', '')}`" for p, s in done.items())
               + f" (the cases: `{keptbook.config_path(ws, next(iter(done.values())))}`).\n")
    ss = [s for s in analyze.base.suites(ws) if s.get("strategy") in analyze.base.KEPT_STRATEGIES and str(s["path"]) not in done]
    if not ss:
        return out
    return out + ("\nThe analysis keeps these test suites to run as they are against the new code: "
            + "; ".join(f"`{s['path']}` ({s.get('drives')}, runner {', '.join(s.get('runner') or [])}: "
                        f"{s.get('reason', '')})" for s in ss)
            + ". Include, as cases, the ones that reach this module: `tak verify hybrid` checks that each of their "
              "test files in this module is in the \"files\" of a case that runs it (a test's name in a command is no "
              "proof); a test file, or a whole suite, the mixed build cannot run goes in "
              "`\"left_out\": {\"<test file or suite path>\": \"<why>\"}` of integrate.json.\n")
