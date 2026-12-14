"""The baselines of the kept suites, and the test-fix loop: round 0 of the measure, then one agent that owns the loop
(tak/phases/common/fixloop.py). The tests phase itself, the building of the measure, is tak/phases/measure/step_measure.py."""

from __future__ import annotations

from tak.core.util import read_json
from tak.phases.common import fixloop, master
from tak.phases.measure import kinds as K
from tak.phases.measure.loops import TESTFIX
from tak.run import trust
from tak.testing import deliver, rounds
from tak.testing.target import tfiles
from tak.testing.translated import tests


def kept_not_built_warning(ws, r: int, nb: int, total: int) -> None:
    """Round r counted `nb` of the kept suites' `total` cases as not passed because their test files are left out of
    the target build (kepttarget.py NOT_BUILT): a warning, so the count is not read as cases that fail on the code."""
    every = " (every case of the kept suites)" if nb >= total else ""
    what = (f"round {r}: {nb} of {total} kept-suite cases{every} did not run: their test files are left out of the "
            "suite's target build")
    trust.record(ws, "testfix", "kept.not_built", [what],
                 next="counted as not passed; REPORT.md lists each entry with its reason",
                 kind="kept.not_built")


def _testfix(ws):
    """The test-fix loop. tak measures round 0 (a job); then one agent, the master, owns the loop
    (tak/phases/common/fixloop.py, tak/phases/common/master.py): it reads what fails, fixes, measures again when it chooses and says
    when it is done. tak sends no other agent and counts no round. When the master is back the loop is over
    (`_close`). A loop the delivery reopened (tak/phases/finish/step_finish.py reopen_fix) starts from the round measured then."""
    _dirtied(ws, rounds.numbers(ws))
    reo = ws.state["testfix"].get("reopen") or {}
    why = f"the delivery says {len(reo.get('keys') or [])} failures of its contract are the code's" if reo else ""
    if act := fixloop.step(ws, TESTFIX, K.TESTFIX_MASTER, master.base(ws, TESTFIX), why):
        return act
    return _close(ws)


def _close(ws):
    """The test-fix loop is over. Once: every round the master measured becomes an entry of the loop's history (read
    from the disk: tak/testing/rounds.py), the last one is the code's (`round`), what it still fails is a [warn] with
    the keys and a line of the warnings book, and the code is committed. tak measures nothing here: a master that
    changed code after its last round leaves numbers older than the code (said when it measured no round at all).
    Config `testfix.on_left`: with failures left the run goes on to deliver them (counted as known failures), or
    stops for a person."""
    st = ws.state["testfix"]
    ns = rounds.numbers(ws)
    n = ns[-1]
    its = rounds.items(ws, n)

    def book():
        fixloop.history(ws, TESTFIX)
        _book(ws, ns, its)
        # the materials step finds stray files against it
        tfiles.snapshot(ws, f"tak: {ws.module + ' ' if ws.module else ''}code done")
    fixloop.close(ws, st, book)
    if its and ws.config["testfix"]["on_left"] == "stop":
        return {"action": "stop", "why": f"the fix loop ended with {len(its)} failures left in round {n} (the last "
                                          "one its agent measured); config testfix.on_left=stop",
                "fix": f"read `tak check failing {n} --ws {ws.root}` and what the agent said of each "
                       f"({_left_file(ws)}); to deliver them as known failures, run again with --set "
                       "testfix.on_left=deliver"}
    ws.set_phase(ws.after_testfix)
    return None


def _dirtied(ws, ns: list[int]) -> None:
    """A measure of these rounds wrote into the target: tak put the files back (`tak check run`), and says it once
    per round and measure."""
    for k in ns:
        for what, files in read_json(tests.dirtied_path(ws, k), default={}).items():
            ws.note(f"test round {k}: {what} changed the target repo ({len(files)} files: {', '.join(files[:8])}"
                    f"{' ...' if len(files) > 8 else ''}); tak put them back. A measure must leave the target as it "
                    "found it: this is the kit's or a profile's fault, not the code's", "warn", once=True)


def _left_file(ws):
    return master.left_path(ws, "testfix")


def _book(ws, ns: list[int], its: list[dict]) -> None:
    """What the loop's end says, in the notes and the warnings book: the last round's failures, what no round could
    measure, a master that never handed in or never measured, a measure that changed the target's files."""
    n, P = ns[-1], "testfix"
    _dirtied(ws, ns)
    h = next(x for x in ws.state["testfix"]["history"] if x["round"] == n)
    if nb := h.get("kept_not_built"):
        kept_not_built_warning(ws, n, nb, h["kept_total"])
    was_sent = master.sent(ws, P)
    fixloop.book(ws, TESTFIX, n, its)
    if off := rounds.difftest_off(ws, n):
        trust.record(ws, P, "final.unmeasured",
                     [f"the loop ended at round {n}, which ran no case of the difftest harness ({off})"],
                     not_run=True, next="the delivered code is not compared with the old program's answers",
                     kind="testfix.stopped_unmeasured")
    ds = deliver.rounds.summary(ws, n) if deliver.rounds.round_active(ws) else {}
    dfail = (ds["total"] - ds["passed"]) if ds else 0
    if its:
        fixloop.left(ws, "the fix loop", P, n, its)
    elif dfail:
        why = (f"{dfail} of {ds['total']} commands of the delivery contract still fail and no case names them (they "
               f"follow a failed command of their build: {deliver.rounds.round_path(ws, n)})")
        ws.note(f"the fix loop ended at round {n}: {why}", "warn", once=True)
        trust.record(ws, P, "final", [why], next="the delivery reads them; a failure it says is the code's comes "
                     "back to the fix loop (`tak deliver code-bug`)", kind="testfix.contract_fails_unsent")
    else:
        ws.note(f"the fix loop ended at round {n}: nothing fails"
                + (" (no agent was needed)" if not was_sent else ""))
