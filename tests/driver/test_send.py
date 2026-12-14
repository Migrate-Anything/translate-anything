"""The frame of a step of `tak next` (tak/phases/common/send.py): the units that came back with no receipt are checked, then
the ones still to do go out. `_send` is both halves; a step with something between them calls `_settle` and `_out`
apart. The end of a fix loop (tak/phases/common/fixloop.py): said once, and the failures left said alike by each loop. And
what `tak next` asks before any phase (tak/phases/machine.py)."""

from helpers.acceptance import plan_calc
from helpers.flow import run_job

from tak.driver import dispatch, job, swarm
from tak.phases import machine
from tak.phases.build import kinds as build_kinds
from tak.phases.common import fixloop
from tak.phases.common.send import _errors, _out, _send, _unit
from tak.phases.finish import kinds as finish_kinds
from tak.run import dispatched, srclock, trust

P = "scaffold"


def never(pending):
    raise AssertionError(f"no unit goes out, so nobody asks why: {pending}")


def test_a_step_checks_what_came_back_then_sends_what_is_left(ws):
    """The gate's check builds, so it is a job; while it is to run nothing goes out. Then every unit not done and
    not out of tries goes out in one dispatch, with the reason said from those units; all done: None."""
    plan_calc(ws)
    ws.bump_attempt(P, "gate")                                   # sent once, back with no receipt
    ids = ["Lexer", "Parser", "Evaluator", "gate"]
    a = _send(ws, P, ids, build_kinds.SCAFFOLD, never, check="build the skeleton")
    assert a["action"] == "job" and a["cmd"] == f"tak settle {P} gate --ws {ws.root}" and a["why"] == "build the skeleton"
    assert run_job(a) == 0 and ws.is_done(P, "gate")
    ws.write_receipt(P, "Parser", True, {})
    a = _send(ws, P, ids, build_kinds.SCAFFOLD, lambda pending: f"scaffold {len(pending)} units: {pending}")
    assert a["action"] == "workflow" and a["units"] == 2 and a["why"] == "scaffold 2 units: ['Lexer', 'Evaluator']"
    rec = dispatched.open_dispatches(ws)[-1]
    assert rec["units"] == ["Lexer", "Evaluator"] and rec["models"]["Lexer"]["agent"] == "scaffolder"
    for u in ("Lexer", "Evaluator"):
        ws.write_receipt(P, u, True, {})
    assert _send(ws, P, ids, build_kinds.SCAFFOLD, never) is None


def test_the_second_half_alone_checks_nothing(ws):
    """A step that settled its units itself (with other units, or before something else it does) sends with `_out`:
    a unit back with no receipt is not checked there, and goes out again."""
    plan_calc(ws)
    ws.bump_attempt(P, "Lexer")
    a = _out(ws, P, ["Lexer"], lambda i: _unit(i, build_kinds.IMPLEMENT, label="int"), "again")
    assert a["action"] == "workflow" and a["why"] == "again"
    assert dispatched.open_dispatches(ws)[-1]["models"]["Lexer"]["agent"] == "integrator"          # the unit as made
    ws.write_receipt(P, "Lexer", True, {})
    assert _out(ws, P, ["Lexer"], build_kinds.SCAFFOLD, never) is None


def test_how_a_dispatch_goes_out_is_passed_on(ws):
    plan_calc(ws)
    a = _send(ws, P, ["Lexer"], build_kinds.SCAFFOLD, "one unit", route=swarm.PROCESS)
    assert a["action"] == "job" and " swarm run " in a["cmd"]          # a process of its own, whatever the run's route
    assert dispatched.open_dispatches(ws)[-1]["route"] == swarm.PROCESS


def test_a_unit_and_the_errors_of_its_last_check(ws):
    u = _unit("x", finish_kinds.SURVEY)
    assert u == {"id": "x", "kind": "doc", "agent": "materials-surveyor", "deps": []}
    assert list(u) == ["id", "kind", "agent", "deps"]                  # the order the units file is written in
    v = _unit("x", build_kinds.IMPLEMENT, ["a", "b"], label="int")       # a kind with two words: the plan's says which
    assert (v["kind"], v["agent"], v["deps"]) == ("int", "integrator", ["a", "b"])
    assert _unit("x", build_kinds.IMPLEMENT)["agent"] == "implementer"
    assert _errors(ws, P, "x") == [] and _errors(ws, P, "x", "no valid answer") == ["no valid answer"]
    ws.write_receipt(P, "x", False, {"errors": ["it does not build"]})
    assert _errors(ws, P, "x", "no valid answer") == ["it does not build"]
    ws.write_receipt(P, "x", False, {"errors": []})
    assert _errors(ws, P, "x", "no valid answer") == ["no valid answer"]


def test_a_loops_end_is_booked_once(ws):
    """The step that ends a loop comes back to it (a run stopped on the failures left, a module that cannot be split
    again): what the end says is said the first time only, and the state that says so is saved."""
    st, said = ws.state["testfix"], []
    fixloop.close(ws, st, lambda: said.append("first"))
    fixloop.close(ws, st, lambda: said.append("again"))
    assert said == ["first"] and st["closed"] is True
    ws.reload()
    assert ws.state["testfix"]["closed"] is True


def test_the_failures_a_loop_leaves_are_a_warning_and_a_line_of_the_book(ws):
    its = [{"key": f"t::case{i}"} for i in range(10)]
    fixloop.left(ws, "the final check", "wire", 3, its)
    first8 = ", ".join(f"t::case{i}" for i in range(8))
    assert {"level": "warn", "msg": f"the final check ended at round 3 with 10 failures left: {first8} ... (REPORT.md, "
                                    "Known failures: what its agent said of each)"} in \
        [{k: n[k] for k in ("level", "msg")} for n in ws.state["notes"]]
    line = trust.lines(ws)[-1]
    assert (line["phase"], line["unit"], line["kind"]) == ("wire", "final", "wire.left_after_loop")
    assert line["errors"] == [f"10 failures left in round 3 (the last one measured): {first8}"]
    assert line["next"] == "delivered with them (REPORT.md: Known failures)"
    fixloop.left(ws, "the fix loop", "testfix", 1, its[:1])
    line = trust.lines(ws)[-1]
    assert (line["phase"], line["unit"], line["kind"]) == ("testfix", "final", "testfix.left_after_loop")
    assert ws.state["notes"][-2]["msg"].startswith("the fix loop ended at round 1 with 1 failures left: t::case0 (REPORT")
    # said again after the delivery: the delivered repo's own check passes some of them; the line takes the place
    # of the loop's own
    fixloop.left(ws, "the fix loop", "testfix", 1, its[:1], later=["deliver:main:command1"])
    (line,) = [x for x in trust.lines(ws) if x["phase"] == "testfix"]
    assert line["errors"] == [("1 failures left in round 1 (the last one measured): t::case0; 1 more failed there "
                               "and pass in the delivered repo's own check: deliver:main:command1")]
    assert ws.state["notes"][-2]["msg"] == (
        "the fix loop ended at round 1 with 1 failures left: t::case0; 1 more failed there and pass in the "
        "delivered repo's own check: deliver:main:command1 (REPORT.md, Known failures: what its agent said of each)")


def test_what_tak_next_asks_before_the_phases(ws, monkeypatch):
    """A job, the source kept as it was, a dispatch that ended, a dispatch of the process route still open, tools
    asked for, a recipe reported wrong: asked in this order, and the first that answers is the action (with the
    phase), so nothing after it is asked. Each is found through its module at each call: a test can swap it."""
    asked = []

    def step(name, answer=None):
        def f(w):
            asked.append(name)
            return answer
        return f
    steps = [(job, "check"), (srclock, "changed"), (dispatch, "recover"), (swarm, "pending"), (machine, "wanted"),
             (machine, "reopen")]
    for mod, name in steps:
        monkeypatch.setattr(mod, name, step(name))
    assert machine.next_action(ws)["action"] and asked == [n for _, n in steps]     # none answers: the phase's step
    for k, (mod, name) in enumerate(steps):
        asked.clear()
        monkeypatch.setattr(mod, name, step(name, ["a.c"] if name == "changed" else {"action": "wait", "why": name}))
        a = machine.next_action(ws)
        assert asked == [n for _, n in steps[:k + 1]]
        assert a["phase"] == ws.state["phase"]
        assert a["action"] == "stop" and "a.c" in a["why"] if name == "changed" else a == {
            "action": "wait", "why": name, "phase": ws.state["phase"]}
        monkeypatch.setattr(mod, name, step(name))
