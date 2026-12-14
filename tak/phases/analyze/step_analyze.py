"""Steps before the plan: the analysis and its old-build checks (repo tests, link surface, struct layouts, what the
kit has no hints for or the old build does not build), generators, split rounds, drafted profiles, the docs, the
dependency phase."""

from __future__ import annotations

from tak.boundary import casemap, layout, linksurface
from tak.core.util import TakError, json_sha, now
from tak.driver import docs
from tak.driver.docs import finished, skip
from tak.phases.analyze import (
    analysismd,
    drafts,
    gaps,
    recipecheck,
    step_tools,
    toolneeds,
)
from tak.phases.analyze import kinds as K
from tak.phases.common.reopen import reopen_analysis
from tak.phases.common.send import _dispatch, _job, _out, _send, _settle, _unit
from tak.run import env, recipe, trust
from tak.source import analyze, moduletree
from tak.source.analyze import keptbook
from tak.source.tree import ROOT


# ---------------------------------------------------------------- phases
def _analyze(ws):
    # The source side's tools: the ones its recipe names (or the profile's, when the profile's commands are the
    # run's: rules.recipe=profile) stop the run when missing; before the recipe, the profile's are a hint (`hint`),
    # installed in a yolo run and a warning line otherwise (tak/run/env.py run_tools). A profile drafted after the
    # roles (tak/phases/analyze/drafts.py) has no tools yet.
    if missing := [m["tool"] for m in toolneeds.missing_tools(ws, ("source",))]:
        if not step_tools.yolo(ws):
            return {"action": "stop", "why": f"the source side needs {missing} ({ws.profile.source.lang} tools), "
                                             "not found on PATH", "fix": step_tools.hint(missing)}
        if act := step_tools.install(ws, ("source",)):     # yolo: an agent installs them (tak/run/env.py)
            return act
    if step_tools.yolo(ws):
        if act := step_tools.install(ws, ("hint",)):
            return act
    elif hinted := toolneeds.missing_tools(ws, ("hint",)):
        trust.record(ws, env.PHASE, "hint", [f"not on PATH: {', '.join(m['tool'] for m in hinted)}"],
                     next=env.NOT_STOPPING["hint"], not_run=True, kind="env.hint_not_found")
    if analyze.base.state(ws).get("approved"):
        _gaps(ws)
        if step_tools.yolo(ws):
            # Install generators, kept-suite runners, CodeWiki, and target tools from the frozen recipe when available.
            if act := step_tools.install(ws, ("gen", "kept", "docs", "target")):
                return act
            _gaps(ws)                        # a kept suite's runner installed: its gap is gone
        elif gone := env.absent(ws, gaps.needed_tools(ws)):
            return {"action": "stop", "why": f"the analysis found code generators the old build runs ({', '.join(gone)}"
                                             "), not found on PATH: the old build and the target's build need them",
                    "fix": step_tools.hint(gone)}
        if act := _recipes(ws):
            return act
        if act := _repo_tests(ws):
            return act
        if not analyze.base.state(ws).get("approved"):
            return None                      # opened again (the old build disagreed): the analysis starts over
        _gaps(ws)                            # what waited for the old build (a native group with no build hints)
        ws.set_phase("gen")
        return None
    if not analyze.base.facts_path(ws).exists():
        return _job(ws, "analyze facts", "count files, lines and languages per directory of the source (cheap facts "
                                         "for the analysis)")
    if act := _send(ws, "analyze", [analyze.base.UID], K.ANALYZE,
                    "analyze the source: every file's role (code to migrate, tests, build, docs, vendored, ...) "
                    "and how each test suite is handled"):
        return act
    if not ws.is_done("analyze", analyze.base.UID):
        # out of tries: taken as it is when the steps after it can read it; else nothing after it can work
        if not trust.settle(ws, "analyze", analyze.base.UID, lambda: analyze.check.read_answer(ws),
                            next="the analysis is taken as it is"):
            errs = (ws.receipt("analyze", analyze.base.UID) or {}).get("errors", [])
            return {"action": "stop", "why": "the source analysis cannot be read after every try, and no step after "
                                             f"it can work without it: {errs[:5]}",
                    "fix": f"fix {analyze.base.roles_path(ws)} / {analyze.base.tests_path(ws)} by hand, run "
                           f"`tak verify analyze --ws {ws.root}`, then `tak analyze approve --ws {ws.root}`"}
        # taken after its tries with its checks still failing: what a passing check is followed by (modules.json,
        # ANALYSIS.md), without the kept suites joined (a join is the analyst's answer, not tak's)
        analysismd.write_modules(ws.top)
        analysismd.render(ws.top)
    if act := _suite_review(ws):
        return act
    if act := _drafts(ws):
        return act
    if analyze.base.needs_split(ws) and (act := _split_rounds(ws)):
        return act
    if ws.config.get("yolo"):
        analysismd.approve(ws, "yolo")
        return None
    if not analyze.base.state(ws).get("review_at"):
        analyze.base.state(ws)["review_at"] = now()      # the run log counts the review wait
        ws.save()
    return analysismd.review(ws)


def _split_rounds(ws):
    """The code to migrate is over the module budget: split it top-down. tak finds the links between folders (a
    job), then each block over the budget gets one module-splitter round that sees only its parts (all open blocks
    at once); a round's groups still over the budget are the next blocks; tak then makes the final modules."""
    if not analyze.links.links_fresh(ws):
        return _job(ws, "analyze scan-links", "find the include/import links between the folders of the code to "
                                              "migrate (the facts of the split rounds)")
    analyze.split.recheck_rounds(ws)                   # names read again: a round that no longer passes is open again
    w = analyze.split.walk(ws)
    ids = [analyze.split.round_uid(b) for b in w["open"]]
    if act := _settle(ws, "analyze", ids, K.ANALYZE):
        return act
    for b in w["open"]:                          # an answer written before (a human, an earlier try): check it
        r = ws.receipt("analyze", analyze.split.round_uid(b))
        if analyze.split.answer_path(ws, b).exists() and r and r.get("ok") and r.get("parts") != w["rounds"][b]:
            analyze.split.verify_block(ws, b)
    w = analyze.split.walk(ws)
    ids = [analyze.split.round_uid(b) for b in w["open"]]
    if act := _out(ws, "analyze", ids, K.ANALYZE,
                   lambda pending: "the code to migrate is over the module budget "
                                   f"({ws.config['analyze']['module_budget']} lines): split {len(pending)} "
                                   f"blocks into modules, one round each ({', '.join(pending[:8])})"):
        return act
    if ids:
        # out of tries: an answer walk can read is taken; else the rules' draft: the block is one module as it is
        for i in ids:
            b = i.split(".", 1)[1]
            trust.settle(ws, "analyze", i, lambda b=b: analyze.split.read_round(ws, b), draft=lambda: None,
                         next="the round's answer is taken as it is, or its block is one module")
        return _split_rounds(ws)     # settled rounds are open no more: their groups' rounds, or the final split
    r = analysismd.end_split(ws)
    if not r["ok"]:
        return {"action": "stop", "why": f"the split into modules does not pass: {r['errors'][:5]}",
                "fix": f"fix the round answers in {analyze.base.adir(ws) / 'split'}, run `tak verify split --ws {ws.root}`"}
    if act := _place_tests(ws):                        # the test files whose module the rule could only draft
        return act
    analysismd.end_split(ws)                     # their answers in modules.json (nothing new: as it was)
    return None


def _place_tests(ws):
    """The next action of the test-placer, or None once every file sent is placed (or its batch is out of tries: one
    line of the warnings book per batch, its files where `owners.table` puts a file with no answer)."""
    ws = ws.top
    bs = analyze.owners.batches(ws)
    if not bs:
        return None
    ids = [b["id"] for b in bs]
    if act := _send(ws, analyze.owners.PHASE, ids, K.ANALYZE,
                    lambda pend: f"{sum(len(b['files']) for b in bs if b['id'] in pend)} test files: the test-placer "
                                 "places them in modules, from the facts tak lays out, before the review"):
        return act
    for b in bs:
        if not ws.is_done(analyze.owners.PHASE, b["id"]):
            trust.settle(ws, analyze.owners.PHASE, b["id"], lambda b=b: _all_placed(ws, b), draft=lambda: None,
                         next=f"of its files not placed ({analyze.owners.table_path(ws)}), a test to translate goes to the module "
                              "last in the order, a kept suite's file to no module")
    return None


def _all_placed(ws, b: dict) -> None:
    if miss := [f for f in b["files"] if f not in analyze.owners.answers(ws)]:
        raise TakError(f"{len(miss)} files of batch {b['id']} not placed: {miss[:5]}")


def _drafts(ws):
    """The run's source language has no hand-written profile: one agent drafts its profile, one its bridge rules;
    tak checks them on the repo."""
    if not drafts.needed(ws):
        return None
    ids = drafts.unit_ids(ws)
    def what(_):
        return (f"the kit has no hand-written profile for {drafts.lang(ws)}: draft its profile and its rules to "
                f"{ws.langs[1]} from the repo itself" if drafts.profile_needed(ws) else
                f"the kit has no hand-written bridge {drafts.lang(ws)} -> {ws.langs[1]}: compose its rules from the "
                "two [semantics] cards and this repo")
    if act := _send(ws, "analyze", ids, (K.PROFILE, K.BRIDGE), what,
                    check="check the drafted rules whose agents returned without their verify step (a bridge's "
                          "examples run on both sides)"):
        return act
    for i in [i for i in ids if not ws.is_done("analyze", i)]:
        # out of tries: drafted rules the kit can read are taken; else they are dropped, and the run goes on with no
        # hints for the language
        prof = i == drafts.profile_uid(ws)
        trust.settle(ws, "analyze", i, (lambda: _load_drafted(ws)) if prof else (lambda: _bridge_there(ws)),
                     draft=(lambda: drafts.lang_path(ws).unlink(missing_ok=True)) if prof else None,
                     next="the drafted rules are taken as they are" if not prof else
                     f"the drafted profile is taken as it is, or dropped: the run reads {drafts.lang(ws)} with no "
                     "profile hints",
                     dropped=f"the run goes on with no bridge rules for {drafts.lang(ws)}")
    if not (drafts.lang_path(ws).is_file() or (drafts.bridge_dir(ws) / "RULES.md").is_file()):
        return None                            # nothing drafted is left: no note
    if not ws.state.get("drafted_note"):
        ws.state["drafted_note"] = True
        ws.note(f"the {drafts.lang(ws)} profile and bridge rules were drafted in this run (weaker than a "
                f"hand-written profile): {drafts.lang_path(ws)}, {drafts.bridge_dir(ws)}" if drafts.profile_needed(ws)
                else f"the {drafts.lang(ws)} -> {ws.langs[1]} bridge rules were composed in this run from the two "
                     f"cards (weaker than a hand-written bridge): {drafts.bridge_dir(ws)}")
        if drafts.profile_needed(ws):
            analysismd.write_modules(ws)        # the code's language is known now
        analysismd.render(ws)
    return None


def _load_drafted(ws) -> None:
    """The reader of a drafted profile: the loader reads it (each field it cannot read is only left out)."""
    if bad := drafts.reads_problems(drafts.lang_path(ws), drafts.lang(ws)):
        raise TakError("; ".join(bad))


def _bridge_there(ws) -> None:
    if not (drafts.bridge_dir(ws) / "RULES.md").is_file():
        raise TakError(f"no {drafts.bridge_dir(ws)}/RULES.md")


def _recipes(ws):
    """The commands of each side (tak/run/recipe.py): one recipe-writer per side, both at once, as soon as the
    analysis is approved: the old code's tests, the deps' probes and spikes, the target's build all run them. Out of
    tries: an answer the run can read is frozen as it is; else the kit's profile stands (its draft); with hints off
    there is none, and the measures that need a command are booked as not run."""
    if not recipe.by_agent(ws) or ws.module:
        return None
    ids = [recipecheck.uid(s) for s in recipe.SIDES]
    if act := _send(ws, "analyze", ids, K.ANALYZE,
                    "write the commands of each side (build, tests, a program run) and try them on a sample "
                    "program: every measure of the run runs them",
                    check="run the recipes on a sample program: their writers returned without their verify step"):
        return act
    for i in ids:
        if not ws.is_done("analyze", i):
            side = i.split(".", 1)[1]
            trust.settle(ws, "analyze", i, lambda s=side: recipecheck.accept(ws, s),
                         draft=lambda s=side: _draft_recipe(ws, s),
                         next="the recipe is frozen with its check failing: the run's measures run it",
                         dropped="the run has no command for this side: the measures that need one are booked as not "
                                 "run")
    return None


def _draft_recipe(ws, side: str) -> None:
    """The kit's profile drafts the recipe: it stands as it is (no recipe frozen), when it has the commands."""
    d = recipe.draft(ws, side)
    if not (d.get("build") and d.get("test") if side == "target" else d.get("run_program") or d.get("setup")):
        raise TakError(f"the kit's profile has no {side} commands to draft a recipe from")


def _docs(ws):
    if not finished(ws.source_docs):
        try:
            b = docs.codewiki_bin(ws)
        except TakError as e:
            if not step_tools.yolo(ws):
                return {"action": "stop", "why": str(e), "fix": step_tools.hint(["codewiki"])}
            if act := step_tools.install(ws, ("docs",)):
                return act
            b = docs.codewiki_bin(ws)
        if why := docs.cannot_read(b, ws.profile.source.exts):
            # no CodeWiki docs: the module tree is ROOT alone and the planner splits the code itself (a docs tool is a
            # hint of how to cut the code)
            skip(ws.source_docs, why)
            trust.record(ws, "docs", "codewiki", [why], next="the run goes on without CodeWiki's docs: the module "
                                                             "tree is the repo alone, the planner splits its code",
                         kind="docs.codewiki_failed")
        else:
            return _job(ws, "docs source", "generate CodeWiki docs for the source repo (long-running)")
    tree = moduletree.tree(ws)
    if not tree.nodes[ROOT].children and (own := tree.own_tokens(ROOT)) > ws.config["leaf_token_budget"] * 1.5:
        ws.note(f"CodeWiki made no module tree (source_docs/module_tree.json is empty) for ~{own} tokens of code: "
                "the plan splits ROOT's code into units by source files itself")
    ws.set_phase("deps")


def _repo_tests(ws):
    """Right after the analysis, every repo: the old code's side of the tests, once,
    at the repo level: each kept suite's source half and its baseline, then the map of its cases to modules. The
    target side is built where it runs: a repo of one module in its tests phase, a module's mixed build, the wire."""
    st = ws.state.setdefault("repo_tests", {})
    if st.get("finished"):
        return None
    kids = keptbook.unit_ids(ws)
    if act := _send(ws, "tests", kids, K.KEPT,
                    lambda pending: f"write how {len(pending)} source test suites build and run on the old code "
                                    "(they run as they are on the new code later)",
                    check="verify the kept test suites' configs (source build, first cases)"):
        return act
    if act := _kept_baselines(ws):
        return act
    if act := _link_surface(ws):
        return act
    if act := _unbuilt_check(ws):
        return act
    if not analyze.base.state(ws).get("approved"):
        return None                          # the analysis was opened again: its unit goes back to the analyst
    if act := _layouts(ws, retry=True):
        return act
    if ready := keptbook.baselined(ws):
        cm = casemap.case_map(ws)
        mods = cm["by_module"]
        ws.note(f"repo tests: {len(cm['cases'])} cases of {len(ready)} kept suites recorded on the old code"
                + (f"; {sum(1 for m in mods.values() if m['own'])} of {len(mods)} modules have cases of their own"
                   if len(mods) > 1 else ""))
    st["finished"] = now()
    ws.save()
    return None


def _link_surface(ws):
    """The modules' link surfaces, read from the old build (a job): again when modules.json changed (a re-split)."""
    if linksurface.stale(ws):
        return _job(ws, "kept link-surface", "read from the old build which names each module's object files define "
                                             "that the rest of the program needs (its link surface)")
    return None


def _gaps(ws) -> None:
    """Warn about missing profile hints once per distinct gap list (tak/phases/analyze/gaps.py gaps); do not stop the run."""
    if gs := gaps.gaps(ws):
        trust.record(ws, "analyze", "gaps", gs, next="the run goes on; the agents work without these hints, and the "
                                                    "measures check what comes out", kind="analyze.gaps")


def _unbuilt_check(ws):
    """What the old build shows against the analysis: it compiles files the
    analysis calls `unbuilt`, or none of a native group's files, or it uses a generator's made files from git as they
    are where the analysis has the target's build make them again, or the other way round
    (analyze.oldbuild.remade_problems). These are facts for the analyst, not a rule its answer must match: the analysis opens again once for each new set of them, the analyst fixes its entries or keeps
    them and says why in their reasons, and what still disagrees is advice of its check (analyze.old_build,
    analyze.remade: the warnings book and REPORT count it)."""
    probs = analyze.oldbuild.unbuilt_problems(ws) + analyze.oldbuild.remade_problems(ws)
    if not probs:
        return
    reopen_analysis(ws, "old_build_shown", json_sha(sorted(probs), 16, alg="sha1", sort_keys=False), probs,
                    kind="old_build", error=("the old build shows facts against the analysis: look at them once (the "
                                             "brief's \"What the old build shows\")"),
                    late="the analysis is taken as it is (no try left to show the analyst what the old build shows)")
    return


def _suite_review(ws):
    """The suites the analyst did not keep (`translate`, `drop`) are read by a test-judge,
    each once, when it is first lowered (a suite lowered when the analysis is opened again starts a round of its own):
    the ones it says can be kept go back to the analyst once a round (reopen_analysis), who has the last word; a suite
    still not kept against its word is a named warning. No suite lowered: nothing is sent."""
    sr = analyze.suitereview
    if not sr.start(ws):
        return None
    if act := _send(ws, "analyze", [sr.UID], K.ANALYZE,
                    "read the test suites the analysis does not keep: can a layer let them run as they are on "
                    "the new code?"):
        return act
    if not ws.is_done("analyze", sr.UID):
        trust.settle(ws, "analyze", sr.UID, lambda: sr.read(ws), next="its verdicts go back to the analyst",
                     dropped="the suites the analyst did not keep are not read again (REPORT lists them)")
    if (why := sr.why_lines(ws)) and reopen_analysis(
            ws, "suite_review_shown", sr.shown_key(ws), why, kind="suite_review",
            error="a reviewer says some suites you did not keep can be kept (the brief's \"What the suite reviewer "
                  "says\"): keep them, or say why no layer can carry them"):
        return _analyze(ws)                 # the analyst's unit is open again: it goes out now (shown once)
    rec = analyze.base.state(ws).get(sr.KEY) or {}
    warned = set(rec.get("paths", [])) if rec.get("warned") is True else set(rec.get("warned") or [])
    if left := [p for p in sr.not_kept_against_review(ws) if p not in warned]:
        rec["warned"] = sorted(warned | set(left))
        ws.top.save()
        trust.record(ws.top, "analyze", sr.UID,
                     [f"`{p}` stays not kept, though the suite reviewer says a layer can carry it" for p in left],
                     next="the run has no kept suite for it; REPORT lists it", kind="analyze.suite_not_kept")
    return None


def _layouts(ws, retry: bool = False):
    """The struct layouts C code outside each module reads, from the old build's debug info (a job, after the link
    surface). A kept suite whose build made objects with no debug info goes back to its
    harness-builder for -g, within its tries (retry: the repo-tests step only); then the run goes on, the layouts
    of what had no debug info not checked."""
    if layout.stale(ws):
        return _job(ws, "kept layouts", "read from the old build's debug info the memory layout of each struct C code "
                                        "outside a module reads (sizes, field offsets)")
    idx = layout.index(ws) if layout.needed(ws) else {}
    for s in keptbook.baselined(ws) if retry else []:
        uid = keptbook.uid_of(s)
        if (objs := idx.get("missing_debug_info", {}).get(keptbook.sid(s))) \
                and ws.attempts("tests", uid) < ws.config["max_attempts"]:
            return _dispatch(ws, "tests", [_unit(uid, K.KEPT)],
                             f"kept test suite {s['path']}: its build made {len(objs)} object files with no debug "
                             f"info ({objs[:3]}): source_build must keep it ("
                             f"{layout.boundary(ws).debug_hint or 'the compiler flag for debug info'}), so tak can "
                             "read the struct layouts the code that stays reads")
    if miss := idx.get("missing_debug_info"):
        ws.note("struct layouts: " + (idx.get("not_checked") or f"{sum(map(len, miss.values()))} object files of "
                                      "the old build have no debug info; the types only they see are not checked"),
                "warn", once=True)
    return None


def _kept_baselines(ws):
    """Kept suites, right after the analysis (tak/phases/analyze/step_analyze.py `_repo_tests`): once a suite's unit passed, the
    source runs every case twice (a job); a failed baseline goes back to its harness-builder, within its tries."""
    for s in keptbook.suites(ws):
        uid, bid = keptbook.uid_of(s), keptbook.baseline_uid(s)
        if not ws.is_done("tests", uid):
            continue
        b = ws.receipt_path("tests", bid)
        if not b.exists() or b.stat().st_mtime < ws.receipt_path("tests", uid).stat().st_mtime:
            return _job(ws, f"kept baseline {keptbook.sid(s)}", f"run the kept test suite {s['path']} on the source "
                         "(every case twice: failing and flaky cases are left out)")
        if not ws.is_done("tests", bid) and ws.attempts("tests", uid) < ws.config["max_attempts"]:
            errs = ws.receipt("tests", bid)["errors"]
            return _dispatch(ws, "tests", [_unit(uid, K.KEPT)],
                             f"kept test suite {s['path']}: its baseline on the source failed: {errs[:2]}")
    for s in keptbook.suites(ws):
        if not ws.is_done("tests", (b := keptbook.baseline_uid(s))):
            trust.record(ws, "tests", b, (ws.receipt("tests", b) or ws.receipt("tests", keptbook.uid_of(s)) or {})
                         .get("errors") or ["no passing baseline after its tries"],
                         next=f"the kept suite {s['path']} is not run", not_run=True, kind="tests.kept_cannot_run")
    return None
