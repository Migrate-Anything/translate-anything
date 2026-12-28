"""The measure as `tak next` gets it built: the half the old code alone gives, by one agent, its master
(tak/phases/measure/measure.py), beside the phases that plan the new code; and tak's own steps between that and the agent that
writes the code.

`early` is called beside those phases. Once the docs are there it sends the master as a dispatch that works beside the
phases (tak/driver/side.py): nothing is given back to the driver, and the phases go on. Sent again within its tries when
it came back without what its check asks, or was cut. Config `measure.early` false: it is not sent, and the agent that
writes the code builds the whole measure.

The agent that writes the code (tak/phases/measure/step_lead.py) is sent once the master is back and tak's own steps are
done: the acceptance cases whose needs this machine lacks are skipped (`--yolo`) or shown to a person (`_needs`: the run
stops there), the list of the tests to translate is written once (`_inventory`: it reads the plan, so not before), and
the answers not recorded yet are recorded (`_record`).

A repo split in modules: each module is a run of its own phases, so it has a send of its own, for its own difftest and
tests. The whole repo's acceptance cases are the top's: `repo` sends one master for them when the modules start
(the top's only send), and the steps that run those cases wait for it (`repo_ready`).

Not covered: the target side of the whole repo's kept suites and acceptance snippets, which the final wire's own
units write (tak/phases/modules/step_modules.py `_wire`); a helper file among the source tests is a unit
of its own unless the analysis calls it a support file (no agent lists the test files).
"""

from __future__ import annotations

from tak.core.util import now
from tak.driver import swarm
from tak.phases.common import master
from tak.phases.common.send import (
    _dispatch,
    _errors,
    _job,
    _pending,
    _settle,
    _unit,
)
from tak.phases.measure import kinds as K
from tak.phases.measure import lead, measure
from tak.run import dispatched, modulesjson, trust
from tak.run.modulesjson import split_top
from tak.run.ws import Workspace
from tak.source.analyze import keptbook
from tak.testing import acceptance
from tak.testing.translated import sourcelist as SL
from tak.testing.translated import testcmd, testunits

E, L, U = measure.EARLY, measure.LATE, measure.UID
BESIDE = ("deps", "plan", "scaffold")      # the phases the early master works beside: after the docs


def _master(kind=K.EARLY_MASTER) -> dict:
    """The unit of the measure's master: the same at each of its sends but for the phase its kind is of."""
    return _unit(U, kind)


def _on(ws: Workspace) -> bool:
    """Does this workspace send a master beside its phases: config `measure.early`. A repo in one piece, or a module
    of a split one; the top of a split repo has `repo` below."""
    return bool(ws.config["measure"]["early"]) and not split_top(ws)


def repo(top: Workspace) -> dict | None:
    """The top of a repo split in modules, when its modules start: the acceptance cases of the whole repo are the
    old code's alone to give, so one master builds them (the only send the top has: each module has
    its own tests). With config `measure.early` it works beside the modules (nothing given back); without, the
    run waits for it here. A module's mixed build and the final wire, which run those cases, ask `repo_ready`
    first."""
    if not modulesjson.split_top(top) or acceptance.base.detect_kind(top) == "off" or _lane(top):
        return None
    _settle(top, E, [U], K.EARLY_MASTER)
    if not _pending(top, E, [U]) or not measure.todo(top, E):
        return None
    k = top.tries(E, U)
    why = ("the acceptance cases of the whole repo, from the old code: one agent builds them"
           + (f" (sent again: try {k + 1})" if k else ""))
    if top.config["measure"]["early"]:
        return _dispatch(top, E, [_master()], why + ", beside the modules", side=True)
    return _dispatch(top, E, [_master()], why, route=swarm.PROCESS)


def repo_ready(ws: Workspace) -> dict | None:
    """Before a step that runs the whole repo's acceptance cases (a module's mixed build, the final wire): the
    master that builds them is back (else the job `tak side wait`, or it is sent again), the cases a person must
    unlock are asked for, their answers are recorded, and what it left is in the warnings book, once."""
    top = ws.top
    if not modulesjson.split_top(top) or acceptance.base.detect_kind(top) == "off":
        return None
    if act := repo(top):
        return act
    if _lane(top):
        return _job(top.current(), "side wait", "the agent that builds the whole repo's acceptance cases is still "
                    "at work: this step runs them")
    if act := _needs(top) or _record(top):
        return act
    st = top.state.setdefault("measure", {})
    if not st.get("booked"):
        left, fs = _book(top, E)
        st["booked"] = True
        top.save()
        if master.sent(top, E):
            top.note("the whole repo's acceptance cases: "
                     + (f"{len(left)} parts not in place ({', '.join(p.key for p in left[:8])})" if left else
                        "every part in place") + (f", {len(fs)} things tak's measures still find" if fs else ""),
                     "warn" if left or fs else "info")
    return None


def _lane(ws: Workspace) -> bool:
    """The early master is out: its dispatch is open."""
    return dispatched.is_out(ws, E, U)


def early(ws: Workspace) -> None:
    """Beside a phase of BESIDE: the early master is sent when it is not out, not back with its check passed and
    not out of tries, and a part the old code gives is still to build. Gives nothing back: the phase goes on. The
    last time is when the agent that writes the code (tak/phases/measure/lead.py) is about to be sent."""
    beside = ws.state["phase"] in BESIDE or (ws.state["phase"] == lead.PHASE and not master.sent(ws, lead.PHASE))
    if not beside or not _on(ws) or _lane(ws):
        return
    _settle(ws, E, [U], K.EARLY_MASTER)         # back without its check: read in place (it runs nothing)
    if not _pending(ws, E, [U]) or not measure.todo(ws, E):
        return
    k = ws.tries(E, U)
    _dispatch(ws, E, [_master()], "the half of the measure the old code alone gives: one agent builds it beside the "
              "phases that plan and write the new code" + (f" (sent again: try {k + 1})" if k else ""), side=True)


def _needs(ws: Workspace) -> dict | None:
    """The acceptance cases that need a key, a login or a service this machine lacks: skipped with `--yolo`, else the
    run stops for a person (NEEDS.md), once the cases are there."""
    if acceptance.base.detect_kind(ws) == "off" or not acceptance.base.load_cases(ws):
        return None
    acc = acceptance.base.st(ws)
    if need := acceptance.checks.unmet(ws):
        if ws.config.get("yolo"):
            acceptance.checks.skip(ws, "unmet", "yolo: need not met")
            ws.note(f"acceptance: {len(need)} needs not met; their cases are skipped (--yolo)")
            return None
        gd = acceptance.checks.verify_needs(ws)       # the how-to a person reads in NEEDS.md
        if not gd["ok"]:
            trust.record(ws, L, acceptance.base.NEEDS, gd["errors"],
                         next="the how-to for the acceptance needs is taken as it is (incomplete)",
                         action="accepted", kind="tests.acc_needs_incomplete")
        md = acceptance.checks.write_needs_md(ws, need)
        if not acc.get("review_at"):
            acc["review_at"] = now()          # the run log counts the wait
            ws.save()
        return {"action": "review", "file": str(md),
                "approve": f"tak acceptance skip unmet --reason \"<why>\" --ws {ws.root}",
                "why": "acceptance cases need keys, logins or services this machine lacks: fill .tak/secrets.env "
                       "(or log in), or skip them, then re-run /translate"}
    if acc.get("review_at") and not acc.get("resolved_at"):
        acc["resolved_at"] = now()
        ws.save()
    return None


def _record(ws: Workspace) -> dict | None:
    """Acceptance cases whose answer is not recorded once the master is back (a person filled the keys they need
    after it left): tak records them on the old program, a job."""
    if acceptance.base.detect_kind(ws) == "off" or not acceptance.run.pending_record(ws):
        return None
    return _job(ws, "acceptance record", "run the acceptance cases on the source to record the expected output "
                "(live services are called once and recorded)")


def _inventory(ws: Workspace) -> dict | None:
    """The list of the source tests to translate, written once: the source's runner lists its tests first (a job:
    the draft of the cases each unit's map answers; the source does not change, so once), then tak's own draft of the
    units is kept: it follows what the early master said each test file is (`tak tests rule`: tak/testing/
    sourcelist.py), and with no such list it is a unit per test file, the analysis's support files as support units.
    A list written before (a run taken up again) keeps its units; the runner's listing is made for those not
    translated yet."""
    why = "the source's runner lists the source tests: the draft of the cases their translations answer"
    if not testunits.inventory_path(ws).exists():
        if testunits.candidate_files(ws) and SL.has_runner(ws) and not SL.listed_fresh(ws):
            return _job(ws, "tests source-list", why)
        if testunits.candidate_files(ws) and master.sent(ws, E) and SL.file_kinds(ws) is None:
            none = ("the agent that builds the measure left no list of what each source test file is (tests, a "
                    "helper, nothing to translate) that reads")
            trust.record(ws, L, SL.RULE, [none],
                         next="the test units are the draft: a unit per test file, the analysis's support files as "
                              "support units", action="draft", kind="tests.files_draft")
        testunits.inventory(ws, freeze=True)
    todo = [u for u in testunits.inventory(ws)["units"] if "support" not in u and not u.get("package")
            and not ws.is_done(L, u["id"]) and not ws.is_failed(L, u["id"])]
    if todo and SL.has_runner(ws) and not SL.listed_fresh(ws):
        return _job(ws, "tests source-list", why)
    return None


def _part_left(ws: Workspace, p: measure.Part, said: str) -> None:
    """One line of the warnings book for a part that is not in place, with what follows from it. The kind is
    written out for each sort of part: the report counts warnings by it, the same name in every repo and run."""
    errs = [f"not in place: {p.what}", *(str(e)[:300] for e in _errors(ws, L, p.key)[:3])]
    tail = f"; its builder said: {said or '(nothing)'}"
    if p.key.startswith("difftest."):
        trust.record(ws, L, p.key, errs, not_run=True, kind="tests.difftest_harness_unverified",
                     next="the differential test is not verified; the test rounds rely on the other measures" + tail)
    elif p.key == testcmd.GATE:
        trust.record(ws, L, p.key, errs, not_run=True, kind="tests.gate_fails",
                     next="the test rounds run with translated tests that do not build" + tail)
    elif p.key.startswith(keptbook.PREFIX):
        trust.record(ws, L, p.key, errs, not_run=True, kind="tests.kept_cannot_run",
                     next="the kept suite is not run" + tail)
    elif p.key.startswith(acceptance.base.PREFIX):
        trust.record(ws, L, p.key, errs, not_run=True, kind="tests.acc_part_not_built",
                     next="the acceptance cases it would hold are not in the test rounds" + tail)
    else:
        trust.record(ws, L, p.key, errs, not_run=True, kind="tests.part_not_built",
                     next="this part of the measure is not in the test rounds" + tail)


def _found_left(ws: Workspace, f: dict, said: str) -> None:
    """One line of the warnings book for a thing tak's own measures still found at the master's last check. The
    kinds are those of the measures (tak/phases/measure/measure.py `measured`), each written out as above."""
    errs = [f"{f['id']}: {f['text']}"]
    nxt = ("said once to the agent that builds the measure, and still so at its last check; it said: "
           + (said or "(nothing)"))
    k = f["kind"]
    if k == "tests.map_unconfirmed":
        trust.record(ws, L, f["unit"], errs, next=nxt, kind="tests.map_unconfirmed")
    elif k == "tests.runner_cannot_list":
        trust.record(ws, L, f["unit"], errs, next=nxt, kind="tests.runner_cannot_list")
    elif k == "tests.entry_unreached":
        trust.record(ws, L, f["unit"], errs, next=nxt, kind="tests.entry_unreached")
    elif k == "tests.files_unread":
        trust.record(ws, L, f["unit"], errs, next=nxt, kind="tests.files_unread")
    elif k == "tests.error_side_unseen":
        trust.record(ws, L, f["unit"], errs, next=nxt, kind="tests.error_side_unseen")
    else:
        trust.record(ws, L, f["unit"], errs, next=nxt, kind="tests.acc_coverage_incomplete")


def _book(ws: Workspace, phase: str) -> tuple[list, list]:
    """What the report must know of the measure the master of `phase` left: each part not in place and each thing
    tak's own measures still found, one line of the warnings book each, with the master's words; a master that
    never handed in. (the parts left, the findings left)."""
    left = measure.todo(ws, phase)
    fs = measure.found(ws, phase)
    said = measure.reasons(ws, phase, [p.key for p in left] + [f["id"] for f in fs])
    if master.sent(ws, phase) and not ws.is_done(phase, U):
        none = "the agent that builds the measure never handed in its work (its sessions were cut)"
        trust.record(ws, phase, U, _errors(ws, phase, U, none),
                     next="the measure is taken as its last session left it", kind="tests.master_no_answer")
    for p in left:
        _part_left(ws, p, said.get(p.key, ""))
    for f in fs:
        _found_left(ws, f, said.get(f["id"], ""))
    return left, fs


