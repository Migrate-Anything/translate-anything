"""The kinds of unit of the analysis and what goes with it: the analysis and its suite review, the split rounds and
a module split again, the test placer, the drafted profiles, the recipes, the tools the machine lacks, and the kept
test suites (sent right after the analysis, in the phase `tests`)."""

from __future__ import annotations

from tak.core.util import TakError
from tak.phases.analyze import analysismd as an_report
from tak.phases.analyze import drafts, envcheck, recipecheck
from tak.phases.analyze.brief_analysis import (
    _analysis,
    _draft,
    _place,
    _resplit_brief,
    _split,
    _suite_review,
)
from tak.phases.analyze.brief_kept import _kept
from tak.phases.analyze.brief_recipe import brief as _recipe
from tak.phases.common.brief_env import _env_brief
from tak.phases.common.record import NO_DOCS, Check, Kind, is_, starts
from tak.run.ws import Workspace
from tak.source import analyze
from tak.source.analyze import keptbook, owners, resplit, split, suitereview
from tak.testing import kepttarget


def _analysis_own(ws: Workspace, phase: str, uid: str) -> dict:
    r = an_report.verify_and_write(ws)
    return {**r, "summary": an_report.summary(ws)} if r["ok"] else r


def _analyze_args(ws, i, x):
    return "analyze", suitereview.UID if i == suitereview.UID else "analyze"


def _split_args(ws, i, x):
    return "analyze", split.round_uid(i) if i else analyze.base.SPLIT


def _recipe_args(ws, id_, extra):
    if id_ not in ("source", "target"):
        raise TakError("usage: tak verify recipe source|target (the recipe-writer's .tak/recipes/draft/<side>.json)")
    return "analyze", recipecheck.uid(id_)


def _env_args(ws, id_, extra):
    if not id_:
        raise TakError("usage: tak verify env <group>.<id> (the env-installer's .tak/env/answers/env.<group>.<id>.json)")
    return "env", f"env.{id_}"


def _kept_args(ws, i, x):
    return "tests", i


SLOW = True         # (read as a word in the records below)
# ---- analyze: the split rounds, the test placer, the drafted profiles, the recipes, the suite review, the analysis
SPLIT = Kind("analyze.split", "analyze", starts(analyze.base.SPLIT + "."),
             lambda ws, tree, uid, r: _split(ws, uid.split(".", 1)[1]),
             Check("split", lambda ws, ph, u: split.verify_block(ws, u.split(".", 1)[1]), args=_split_args),
             (("analyze", "module-splitter"),), NO_DOCS)
SPLIT_WHOLE = Kind("split.whole", None,                         # `tak verify split`: the whole split
                   check=Check("split", lambda ws, ph, u: an_report.verify_split(ws), args=_split_args))
PLACE = Kind("analyze.place", "analyze", starts(owners.PREFIX), lambda ws, tree, uid, r: _place(ws, uid),
             Check("place", lambda ws, ph, u: owners.verify(ws.top, u), args=lambda ws, i, x: ("analyze", i)),
             (("analyze", owners.AGENT),), NO_DOCS)
PROFILE = Kind("analyze.profile", "analyze", starts(drafts.PROFILE), lambda ws, tree, uid, r: _draft(ws, uid),
               Check("profile", lambda ws, ph, u: drafts.verify_profile(ws),
                     args=lambda ws, i, x: ("analyze", drafts.profile_uid(ws))),
               (("analyze", "lang-profiler"),), NO_DOCS)
# its check runs the bridge's examples on both sides
BRIDGE = Kind("analyze.bridge", "analyze", starts(drafts.BRIDGE), lambda ws, tree, uid, r: _draft(ws, uid),
              Check("bridge", lambda ws, ph, u: drafts.verify_bridge(ws), SLOW,
                    args=lambda ws, i, x: ("analyze", drafts.bridge_uid(ws))),
              (("analyze", "bridge-writer"),), NO_DOCS)
# its check runs the recipe on a sample program; a recipe is the whole repo's (a module's agent checks the top's)
RECIPE = Kind("analyze.recipe", "analyze", starts(recipecheck.PREFIX), lambda ws, tree, uid, r: _recipe(ws, uid),
              Check("recipe", lambda ws, ph, u: recipecheck.verify(ws.top, u.split(".")[1]), SLOW, args=_recipe_args),
              (("analyze", "recipe-writer"),), NO_DOCS)
SUITES = Kind("analyze.suites", "analyze", is_(suitereview.UID), lambda ws, tree, uid, r: _suite_review(ws),
              Check("analyze", lambda ws, ph, u: suitereview.verify(ws), args=_analyze_args),
              (("review", "test-judge"),), NO_DOCS)
ANALYSIS = Kind("analyze", "analyze", is_(analyze.base.UID), _analysis,
                Check("analyze", lambda ws, ph, u: an_report.verify_and_write(ws), own=_analysis_own,
                      args=_analyze_args),
                (("analyze", "source-analyst"),), NO_DOCS)
# Kept as it was before the two tables became one: `tak brief analyze <any other id>` prints the analysis's brief,
# and no check takes that id.
ANALYSIS_OTHER = Kind("analyze.other", "analyze", None, _analysis, docs=NO_DOCS)
ANALYZE = (SPLIT, PLACE, PROFILE, BRIDGE, RECIPE, SUITES, ANALYSIS, ANALYSIS_OTHER)
# ---- env: its check runs each installed tool
ENV = Kind("env", "env", None, _env_brief, Check("env", lambda ws, ph, u: envcheck.verify(ws, u), SLOW, args=_env_args),
           (("env", "env-installer"),), NO_DOCS)
# ---- a module of a split repo split again
RESPLIT = Kind("resplit", "resplit", None, _resplit_brief,
               Check("resplit", lambda ws, ph, u: resplit.verify_resplit(ws),
                     args=lambda ws, i, x: ("resplit", f"resplit.{ws.module}")),
               (("analyze", "module-splitter"),), NO_DOCS)
# ---- a kept test suite: its check builds the suite on the source and runs its first cases
KEPT = Kind("tests.kept", "tests", starts(keptbook.PREFIX), lambda ws, tree, uid, r: _kept(ws, tree, uid),
            Check("kept", lambda ws, ph, u: kepttarget.verify_unit(ws, u), SLOW, args=_kept_args),
            (("test", "harness-builder"),), NO_DOCS)
KEPT_ANY = Kind("kept.any", None, check=Check("kept", lambda ws, ph, u: kepttarget.verify_unit(ws, u), SLOW,
                                              args=_kept_args))

KINDS = (*ANALYZE, SPLIT_WHOLE, ENV, RESPLIT, KEPT, KEPT_ANY)
