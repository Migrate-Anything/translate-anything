"""A round of the measure: run (`run`, `tak check run <n>`), and read from what it left on the disk.

A round is one run of the whole measure on the code as it was: the translated tests, the differential tests and their
input corpus, the kept suites, the acceptance cases, the public API check, the delivery contract (the parts the run
has). Round 0 is run by `tak next`; every later one by the agent that owns the fix loop (tak/phases/common/fixloop.py), when and
as often as it chooses. Nothing here decides anything about a round: it runs one (`run`), says which rounds there are
(`last`), what failed in one (`items`), its totals (`entry`), and both for the agent to read (`failing`, `tak check
failing <n>`).

Not covered: a round whose files were only half written (a measure killed in the middle) is no round (`measured`); the
parts written before are read by no one (`parts_done` only names them, for a round still running).
"""

from __future__ import annotations

import time
from collections import Counter

from tak.boundary import publicapi
from tak.core import git
from tak.core.util import TakError, now, read_json, round_numbers, write_json
from tak.run import trust
from tak.run.ws import Workspace
from tak.source import moduletree
from tak.testing import acceptance, apiround, deliver, kepttarget, kinds, leftout
from tak.testing.diff import difftest
from tak.testing.target import fmt, tfiles
from tak.testing.translated import tests, testunits
from tak.units.route import Router


def _parts(ws: Workspace, n: int) -> dict:
    """Which parts of the measure round n has (by the run's state, and for the kept suites by the round's own results
    once it ran: tak/testing/kepttarget.py in_round)."""
    return {"acc": acceptance.base.active(ws), "kept": kepttarget.in_round(ws, n), "api": bool(publicapi.entries(ws)),
            "deliver": deliver.rounds.round_active(ws)}


def measured(ws: Workspace, n: int) -> bool:
    """Round n ran to its end: each part the run has left its results."""
    p = _parts(ws, n)
    return (tests.results_path(ws, n).exists()
            and difftest.results_path(ws, n).exists()
            and (not p["acc"] or acceptance.base.results_path(ws, n).exists())
            and (not p["kept"] or kepttarget.results_path(ws, n).exists())
            and (not p["api"] or apiround.results_path(ws, n).exists())
            and (not p["deliver"] or deliver.rounds.round_path(ws, n).exists()))


def parts_done(ws: Workspace, n: int) -> list[str]:
    """The parts of round n that left their results, in the order they run: what a round still running has behind
    it."""
    return [k for k, p in (("tests", tests.results_path(ws, n)), ("difftest", difftest.results_path(ws, n)),
                           ("kept", kepttarget.results_path(ws, n)), ("acceptance", acceptance.base.results_path(ws, n)),
                           ("public_api", apiround.results_path(ws, n)),
                           ("delivery_contract", deliver.rounds.round_path(ws, n))) if p.exists()]


def run(ws: Workspace, n: int) -> dict:
    """`tak check run <n>`: format the target's code (fmt_fix), commit+tag, run translated tests, difftests, kept
    suites, acceptance cases, the public API check and the delivery contract; their totals."""
    formatted = fmt.fix(ws)          # a hint of the target profile (fmt_fix): the round measures formatted code
    tfiles.snapshot(ws, f"tak: {ws.module + ' ' if ws.module else ''}test round {n}", tag=ws.tag(f"test-round-{n}"))
    snap, dirt = tfiles.status(ws), {}

    def left(what: str) -> None:
        """A measure must leave the target as it found it: what one left is put back and said; which
        of its cases did it is not known here (acceptance checks each case itself)."""
        if d := git.dirtied(snap, tfiles.status(ws)):
            git.put_back(ws.target, d)
            dirt[what] = list(d)
    secs, t0 = {}, [time.monotonic()]

    def took(name: str) -> None:
        secs[name] = round(time.monotonic() - t0[0], 1)
        t0[0] = time.monotonic()
    t = tests.run_tests(ws, n)
    left("the translated tests")
    took("tests")
    d = difftest.round_cases(ws, n)
    left("the differential tests")
    took("difftest")              # the input corpus too
    out = {"round": n, "tests": {k: v for k, v in t.items() if k != "tests"},
           "difftest": {k: d.get(k) for k in ("total", "matched", "flaky", "skipped")} |
                       {"mismatches": len(d.get("mismatches", []))} |
                       {k: len(d[k]) for k in ("source_did_not_run", "weak", "left_out") if d.get(k)}}
    if kepttarget.ready(ws):
        k = kepttarget.run_cases(ws, n)
        left("the kept test suites")
        took("kept")
        out["kept"] = {"total": k["total"], "passed": k["passed"], "build_errors": len(k["build_errors"])}
    if acceptance.base.active(ws):
        r = acceptance.run.run_cases(ws, n)
        left("the acceptance cases")
        took("acceptance")
        kept_scores = acceptance.judge.carry(ws, n)         # an output a judge scored in an earlier round keeps it
        out["acceptance"] = dict(Counter(x["status"] for x in r["cases"].values()))
        if kept_scores:
            out["acceptance"]["scores_kept"] = len(kept_scores)
    if publicapi.entries(ws):
        e = apiround.check_round(ws, n)
        left("the public API check")
        took("public_api")
        out["public_api"] = {"names": e["checked"], "missing": len(e["missing"])}
    if deliver.rounds.round_active(ws):
        out["delivery_contract"] = deliver.rounds.check_round(ws, n)
        left("the delivery contract")
        took("deliver")
    if formatted.get("ran"):
        out["formatted"] = {k: v for k, v in formatted.items() if k != "ran"}
    write_json(tests.seconds_path(ws, n), secs)
    if dirt:
        write_json(tests.dirtied_path(ws, n), dirt)
        out["dirtied"] = {k: len(v) for k, v in dirt.items()}
    return out


def numbers(ws: Workspace) -> list[int]:
    """The rounds measured to their end, in order."""
    return [n for n in round_numbers(testunits.tests_dir(ws), "results") if measured(ws, n)]


def delivered(ws_or_state) -> int | None:
    """The round whose code is delivered: the last one of the loop's history (the last round its agent measured);
    None before the loop is over. The report, the run log, the case map and the mixed build read this one."""
    state = ws_or_state if isinstance(ws_or_state, dict) else ws_or_state.state
    hist = (state.get("testfix") or {}).get("history") or []
    return hist[-1]["round"] if hist else None


def items(ws: Workspace, n: int) -> list[dict]:
    """Round n's failures, one per failing case: {key, kind, detail, candidates, ...}. `candidates` is a draft (the
    units whose words are nearest the failure's, tak/units/route.py): a hint for whoever reads it, nothing follows
    it."""
    p = _parts(ws, n)
    router = Router(ws, moduletree.tree(ws))      # one for the round: each measure that drafts candidates asks it
    out = tests.failures(ws, n, router=router)
    try:
        out += difftest.failures(ws, n, router=router)
    except TakError as e:          # no results of the round: said, never silent
        trust.record(ws, "testfix", f"difftest.round_{n}", [str(e)], not_run=True,
                     next="the round counts no difftest failure", kind="testfix.difftest_results_missing")
    if p["acc"]:
        out += acceptance.judge.failures(ws, n, router=router)
    if p["kept"]:
        out += kepttarget.failures(ws, n, router=router)
    if p["api"]:
        out += apiround.failures(ws, n)
    if p["deliver"]:
        out += deliver.rounds.failures(ws, n)
    return out


def blind(its: list[dict]) -> list[str]:
    """A round's failures that say a check did not run at all (a build that failed, a case that never ran because
    of one): the round counts no failure of what it could not run."""
    return [it["key"] for it in its if str(it.get("kind", "")).endswith("_build") or it.get("blocked")]


def difftest_off(ws: Workspace, n: int) -> str | None:
    """Why round n ran no case of the difftest harness there is (its results say `skipped`), else None. A run with no
    harness at all is not this: it never had the measure."""
    if not difftest.active(ws):
        return None
    return read_json(difftest.results_path(ws, n), default={}).get("skipped") or None


def entry(ws: Workspace, n: int, its: list[dict] | None = None) -> dict:
    """Round n's totals, one record (an entry of the loop's history in the state, which the report, the run log and
    the trust lines read): what each part ran and passed, how many cases failed, what could not run."""
    its = items(ws, n) if its is None else its
    p = _parts(ws, n)
    tr = read_json(tests.results_path(ws, n))
    dr = read_json(difftest.results_path(ws, n))
    ar = acceptance.judge.summary(ws, n) if p["acc"] else {}
    ks = kepttarget.summary(ws, n) if p["kept"] else {}
    ds = deliver.rounds.summary(ws, n) if p["deliver"] else {}
    e = {"round": n, "tests_total": tr["total"], "tests_passed": tr["passed"],
         "tests_ignored": len(tr.get("ignored_unexplained") or []),
         "tests_not_written": len(tr.get("not_written") or []),
         "pass_rate": tr["pass_rate"], **({"tests_none": tr["none"]} if tr.get("none") else {}),
         "diff_total": dr.get("total", 0),
         **({"diff_not_run": off} if (off := difftest_off(ws, n)) else {}),
         "diff_matched": dr.get("matched", 0), "failures": len(its), "at": now(),
         **({"excluded": ex} if (ex := leftout.counts(leftout.rows(ws))) else {}),
         **({"blind": True, "builds_failed": bk} if (bk := blind(its)) else {}),
         **({"corpus_runs": dr["corpus"].get("runs", 0), "corpus_matched": dr["corpus"].get("matched", 0),
             "corpus_groups": len(dr["corpus"].get("groups") or [])} if dr.get("corpus") else {}),
         **({"acc_total": ar["total"], "acc_passed": ar["passed"], "acc_skipped": ar["skipped"],
             "acc_not_checked": ar["not_checked"]} if p["acc"] else {}),
         **({"kept_total": ks["total"], "kept_passed": ks["passed"],
             **({"kept_stopped": ks["stopped"], "kept_not_run": ks["not_run"]} if ks["stopped"] else {}),
             **({"kept_not_built": ks[kepttarget.NOT_BUILT]} if ks[kepttarget.NOT_BUILT] else {})} if p["kept"] else {}),
         **({"deliver_total": ds["total"], "deliver_passed": ds["passed"]} if ds else {})}
    e["uncounted"] = uncounted(its, e)
    if secs := read_json(tests.seconds_path(ws, n), default={}):
        e["seconds"] = secs
    return e


def not_judged(ws: Workspace, n: int) -> list[str]:
    """The acceptance cases of round n that wait for a judge's score (`judge.mode` llm, no verdict on this output
    yet): they count neither as passed nor as failed until one is given (`tak acceptance verdict`)."""
    if not acceptance.base.active(ws):
        return []
    return sorted(c for c, x in acceptance.judge.final(ws, n).items() if x["status"] == "not_judged")


def totals(e: dict) -> dict[str, dict]:
    """An entry's parts: name -> {passed, total}, the parts the round has (the measures with a total:
    tak/testing/kinds.py)."""
    return {name: {"passed": e.get(got) or 0, "total": e[of]}
            for name, got, of in (m.total for m in kinds.TABLE if m.total) if of in e}


def uncounted(items: list[dict], entry: dict) -> int:
    """How many of a round's failures no measure of its history entry counts: a failure of a kind no measure has (the
    exports, a package, the final check's build, a done module's recheck), or of a measure the round has no total
    for (it ran no case)."""
    ran = {k for m in kinds.TABLE if m.total and entry.get(m.total[2]) for k in m.kinds}
    return sum(1 for it in items if str(it.get("kind", "")) not in ran
               and not str(it.get("kind", "")).endswith("_build") and not it.get("blocked"))


def no_rate(x: dict) -> str | None:
    """Why a test round (a line of testfix's history) has no pass rate of its translated tests, None when it has one.
    A round that ran no test passed 0 of 0: that is no measure of the code, and no report writes it as "0%". The
    tests did not build, or there are none to run (`tests_none` says why)."""
    total = x.get("tests_total")
    if total:
        return None
    if "tests:build" in (x.get("builds_failed") or []):
        return "translated tests did not build (none ran)"
    if total == 0:
        why = (x.get("tests_none") or "").removeprefix("no translated tests: ")
        return "no translated tests" + (f" ({why})" if why else "")
    return None
