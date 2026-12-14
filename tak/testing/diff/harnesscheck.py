"""The check of the difftest harness (units `difftest.source` and `difftest.harness`).

What is checked: the shape of config.json and of the cases, then the old code built and every case run twice on
it, and the corpus's answers recorded (tak/testing/diff/difftest.py, corpus.py, sourceside.py, reach.py). It has a
module of its own because difftest, corpus and reach are all read here, and each of them is read by the others.
The table of checks (tak/phases/table.py) points here.
"""
from __future__ import annotations

import time

from tak.core import checks, logs, octets
from tak.run import trust
from tak.run.ws import Workspace
from tak.testing import answers, normalize
from tak.testing.diff import corpus, difftest, reach, sourceside


def verify_harness(ws: Workspace, side: str = "") -> dict:
    """The check of the difftest harness. `side` "source": the source side alone (unit `difftest.source`,
    tak/testing/diff/sourceside.py): the old code is built and run, no target command runs and no target key is asked
    for; when it passes, tak holds the source side. Else the whole harness (unit `difftest.harness`): what changed in
    the source side since it passed is taken (the agent that owns the harness owns both sides) and said in one line
    of the warnings book.
    The whole check holds the old code's copy's lock (difftest.LOCK): it rebuilds the copy and writes the source check
    and the recorded answers, so a second harness check, a round or a fixer's rerun waits for it to end."""
    unit = sourceside.UNIT if side == "source" else sourceside.TARGET_UNIT
    if not difftest.active(ws):
        return ws.write_receipt("tests", unit, False, {"errors": ["missing difftest/config.json"]})
    with ws.lock(difftest.LOCK):
        return _verify_harness(ws, side, unit)


def _verify_harness(ws: Workspace, side: str, unit: str) -> dict:
    src_only = side == "source"
    probs = []
    extra = {}
    if not src_only and (h := sourceside.hold(ws)):
        # the agent that owns the harness changed what asks the old code, after that side had passed its check: its
        # own to change (it owns both sides), and a line of the warnings book, so a reader knows the answers the new
        # code is held to are not those of the first check
        trust.record(ws, ws.state.get("phase") or "testfix", "difftest.source_side",
                     [f"changed after the source side passed: {x}" for x in h["changed"][:sourceside.SHOWN]],
                     next="the answers are recorded again from the changed source side; tak holds it as it is now",
                     kind="testfix.answer_side_changed")
    cs = difftest.cases(ws)
    cfg = difftest.config(ws)
    # weak cases go back to the builder; on its last try they pass here and each round leaves them out
    last = answers.out_of_tries(ws, "tests", unit)
    # What needs no build and no run to see comes first, and alone: otherwise the check builds both sides and runs
    # every case and the corpus on the old code before it says that a driver's file path in config.json does not
    # exist. Nothing is built or run on such a config; the full check below looks at the
    # same things again (a path inside tak's copy of the old code is there only once the copy is built).
    if shape := _shape_problems(ws, cfg, cs, src_only):
        return ws.write_receipt("tests", unit, False, {"errors": shape, "cases": len(cs), **extra, "not_run": True})
    did: dict = {}                      # what this check ran and how long each part took (the receipt's `did`)
    try:
        b, checked, rec = _harness_runs(ws, src_only, last, cfg, did)
    except difftest.CopyGone:
        # A program gone from tak's own copy while the check ran it is tak's doing (once, a lint of the harness
        # rebuilt the copy under a verify): the rows it gave are dropped and the check runs once more on a new copy.
        difftest.forget_kept(ws)
        try:
            b, checked, rec = _harness_runs(ws, src_only, last, cfg, did)
        except difftest.CopyGone as e:
            difftest.forget_kept(ws)
            return ws.write_receipt("tests", unit, False, {"errors": [checks.fail(
                ws, "diff.copy_gone", "source_copy",
                f"the program `{e}` was gone from tak's copy of the old code while the check ran it, twice, each "
                "time on a copy just built: does the source build or a corpus input command delete or move it?")],
                "cases": len(cs), **extra})
    if not b["ok"]:
        # Include each failed side's output so the builder can diagnose build and missing-program errors.
        probs.append(difftest.build_error_text(b))
    elif checked is not None:
        unsettled, weak = checked
        probs += unsettled
        if not probs and not last:
            probs += weak
    probs += _config_problems(ws, cfg, cs, src_only)
    if rec is not None:
        probs += corpus.problems(ws, rec, weak_too=not last)
        if last and (quiet := corpus.silent_left(ws, rec)):     # out of tries: taken as it is, with a warning
            trust.record(ws, "tests", f"{unit}.silent", quiet,
                         next="the new program is compared with these answers: where the source side says nothing, "
                              "it is made to say nothing too (REPORT.md, the input corpus)",
                         kind="tests.source_side_silent")
        extra["corpus"] = {"runs": len(rec.get("runs") or []), "of": rec.get("sampled_of"),
                           "flaky": len(rec.get("flaky") or []), "did_not_run": len(rec.get("no_start") or {}),
                           "weak": rec.get("weak") or {}, "seconds": rec.get("seconds")}
    if not b["steps"]["target"]["ok"]:     # often other units' code (a translated test): wait for the test gate
        extra |= {"blocked_by": "target build", "target_tail": logs.excerpt(b["steps"]["target"].get("tail", ""), 1500)}
    if src_only and not probs:
        sourceside.freeze(ws)
    return ws.write_receipt("tests", unit, not probs, {"errors": probs, "cases": len(cs), **extra, "did": did})


def _shape_problems(ws: Workspace, cfg: dict, cs: list[dict], src_only: bool) -> list[str]:
    """What is wrong with the harness that shows without a build or a run: the shape of config.json and of the
    cases, the files they name. A driver's path inside tak's copy of the old code is not asked for here."""
    if bad := difftest.programs_problems(cfg):      # alone: every other problem would be of a config with no program
        return bad
    return answers.shape_problems(cfg.get("cannot_run")) + _config_problems(ws, cfg, cs, src_only, built=False)


def _config_problems(ws: Workspace, cfg: dict, cs: list[dict], src_only: bool, built: bool = True) -> list[str]:
    """The cases' inputs, normalize rules and expected files, the corpus's entries and config, the drivers, the
    target's files and the reach config. `built` False (the shape check): asked before tak's copy of the old code is
    built, so a driver's file inside the copy is not missed yet (difftest.driver_problems)."""
    probs = [f"case {c.get('id')}: {k}: {why}" for c in cs for k, v in
              [("stdin", c.get("stdin")), *[(f"files.{n}", x) for n, x in (c.get("files") or {}).items()]]
              if (why := octets.bad_input(v))]
    probs += [p for c in cs for p in normalize.rule_problems(c.get("normalize"), f"case {c.get('id')}")]
    probs += [p for c in cs for p in difftest.expect_files_problems(c, f"case {c.get('id')}")]
    probs += [p for c in cs for p in difftest.compare_problems(c, f"case {c.get('id')}")]
    probs += [p for n, e in enumerate(corpus.entries(cfg))
              for p in normalize.why_problems(e.get("normalize"), f"corpus[{n}] `{e.get('id')}`")]
    probs += corpus.config_problems(ws, cfg) + corpus.api_dump_problems(ws, cfg)
    probs += difftest.driver_problems(ws, cfg, ("source",) if src_only else difftest.DRIVER_SIDES, built=built)
    if not src_only:
        probs += difftest.target_files_problems(ws, cfg) + reach.config_problems(ws, cfg)
    return probs


def _harness_runs(ws: Workspace, src_only: bool, last: bool, cfg: dict, did: dict | None = None):
    """What the harness check runs on the old code: the build, every case twice (source_check), and the corpus's
    answers recorded (the target is not needed). (the build's receipt, source_check's pair or None, the corpus record
    or None). difftest.CopyGone when a program left the copy under it.
    `did`: filled with what the check ran, for its receipt: the seconds of each part (the copy of the old code, the
    two builds, the cases, the corpus) and how many cases and corpus runs ran on the old program now against how
    many were taken from an earlier check. Without it, a harness check that holds the old code's copy for hours
    cannot say which part took them."""

    did = {} if did is None else did
    did.clear()
    b = difftest.build(ws, ("source",) if src_only else difftest.DRIVER_SIDES)
    secs = {"copy": b.get("copy_seconds"), **{f"{side}_build": st["seconds"] for side, st in b["steps"].items()
                                              if "seconds" in st}}
    cases: dict = {}
    t0 = time.monotonic()
    checked = difftest.source_check(ws, last, cases) if b["ok"] else None     # every case twice on the source
    if checked is not None:
        secs["cases"] = round(time.monotonic() - t0, 1)
    source_ok = b["steps"]["source"]["ok"] and not any(m.startswith("source") for m in b["missing"])
    rec, runs = None, {}
    if source_ok and corpus.entries(cfg) and not corpus.config_problems(ws, cfg):
        t0 = time.monotonic()
        rec = difftest.with_stubs(ws, lambda env: corpus.record(ws, env, runs))
        secs["corpus"] = round(time.monotonic() - t0, 1)
    did.update({"seconds": secs, **({"cases": cases} if cases else {}), **({"corpus": runs} if runs else {})})
    return b, checked, rec
