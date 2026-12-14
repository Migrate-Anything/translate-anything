"""Every problem of a plan is a named check: protocol only where the steps after it cannot read the
plan or act on it (read_plan, build_units, scaffold), advice for the rest. A plan taken after its tries holds only
advice, never a path scaffold must not write."""
from __future__ import annotations

from helpers.acceptance import plan_calc
from helpers.flow import plan

from tak.core.util import TakError, read_json, write_json
from tak.phases.build import plancheck
from tak.phases.build.verify import verify_plan
from tak.run import trust
from tak.source import moduletree
from tak.units import plan as mplan


def setp(ws, node, **kw):
    sc = read_json(ws.plan_json(node))
    sc.update(kw)
    write_json(ws.plan_json(node), sc)


def lint(rc, check):
    return [x["text"] for x in rc.get("lint") or [] if x["check"] == check]


def test_a_plan_whose_faults_are_advice_is_accepted_and_booked(ws):
    """The api map and ROOT's wiring are advice: the plan is ok, the receipt and the warnings book say what the
    check saw. ROOT's extra packages are not looked up anywhere (scaffold's build is the measure)."""
    plan_calc(ws)
    setp(ws, "Evaluator", api=[{"source": "no_such_name", "target": "eval", "file": "calc/src/main.rs"}])
    rc = verify_plan(ws, "Evaluator")
    assert rc["ok"] and len(lint(rc, "plan.api")) == 2, rc
    assert any(x["checks"] == ["plan.api"] for x in trust.lines(ws) if x["unit"] == "Evaluator")
    setp(ws, "ROOT", integration_files=[], extra_packages=["nopkg", "oldpkg"])
    rc = verify_plan(ws, "ROOT")
    assert rc["ok"], rc["errors"]
    assert lint(rc, "plan.root_wiring") and [x["check"] for x in rc.get("lint") or []] == ["plan.root_wiring"]


def test_every_error_of_a_plan_has_a_name(ws):
    """No bare error is left: each one names its check (`[plan.shape] ...`), so its layer is known."""
    plan_calc(ws)
    ev = read_json(ws.plan_json("Evaluator"))
    for bad in [{"node": "Lexer"}, {"api": "eval"}, {"dropped": ["x"]}, {"skip": ["x"]},
                {"owned_files": ["/abs/eval.rs"]}, {"owned_files": ["../eval.rs"]}, {"skip": {"Lexer": "no"}}]:
        write_json(ws.plan_json("Evaluator"), {**ev, **bad})
        rc = verify_plan(ws, "Evaluator")
        assert not rc["ok"] and rc["errors"], bad
        assert all(e.startswith("[") for e in rc["errors"]), (bad, rc["errors"])
    write_json(ws.plan_json("Evaluator"), {**ev, "owned_files": ["../eval.rs"]})
    assert any(e.startswith("[plan.paths]") for e in verify_plan(ws, "Evaluator")["errors"])
    write_json(ws.plan_json("Evaluator"), {**ev, "skip": {"Lexer": "no"}})
    assert any(e.startswith("[plan.skip]") for e in verify_plan(ws, "Evaluator")["errors"])
    ws.contract_md("Evaluator").unlink()
    write_json(ws.plan_json("Evaluator"), ev)
    assert any(e.startswith("[plan.contract]") for e in verify_plan(ws, "Evaluator")["errors"])


def test_a_sidecar_that_is_no_json_keeps_the_sentence_it_had(ws):
    """The decoder's own words after the colon, the file named once: as before the kit's reader named the file too."""
    plan_calc(ws)
    p = ws.plan_json("Evaluator")
    p.write_text("{cut")
    why = "Expecting property name enclosed in double quotes: line 1 column 2 (char 1)"
    assert verify_plan(ws, "Evaluator")["errors"] == [f"[plan.shape] sidecar {p} is not one JSON object: {why}"]


def test_a_plan_taken_after_its_tries_holds_no_path_outside_the_target(ws):
    """read_plan decides what a plan out of tries is: taken as it is when the steps after can read it. A path that
    leaves the target, or a sidecar of another node, is never taken: scaffold would write there."""
    plan_calc(ws)
    ev = read_json(ws.plan_json("Evaluator"))
    tree = moduletree.tree(ws)
    for bad in [{"owned_files": ["../../outside.rs"]}, {"owned_files": ["/etc/x.rs"]}, {"node": "Lexer"},
                {"units": [{"id": "Evaluator__a", "owned_files": "calc/src/eval.rs"}]}]:
        write_json(ws.plan_json("Evaluator"), {**ev, **bad})
        try:
            plancheck.read_plan(ws, tree, "Evaluator")
            raise AssertionError(bad)
        except TakError:
            pass
    write_json(ws.plan_json("Evaluator"), {**ev, "api": [{"source": "x"}], "depends_dropped": ["x"]})
    assert plancheck.read_plan(ws, tree, "Evaluator")["node"] == "Evaluator"       # advice only: taken


def test_a_skip_drops_only_a_real_child_and_a_skip_of_code_not_vendored_is_booked(ws):
    """A plan taken after its tries may name any node in `skip`: only its own children are left out. A skip of a
    child the analysis does not call vendored is advice (`plan.skip_form`); its files are then no unit's, and the
    plan step's book names them, never silently."""
    plan_calc(ws)
    tree = moduletree.tree(ws)
    setp(ws, "ROOT", skip={"Lexer": "a grandchild"})
    ws.write_receipt("plan", "ROOT", True, {"errors": []})
    assert mplan.skipped_nodes(ws, tree) == set()
    setp(ws, "ROOT", skip={})
    plan(ws, "Expression_Frontend", {**read_json(ws.plan_json("Expression_Frontend")),
                                     "skip": {"Lexer": "the planner thinks nothing uses it"}}, contract=False)
    rc = verify_plan(ws, "Expression_Frontend")
    assert rc["ok"], rc["errors"]
    assert any("is not vendored code" in t for t in lint(rc, "plan.skip_form"))
    assert mplan.skipped_nodes(ws, tree) == {"Lexer"}
    ws.plan_json("Lexer").unlink()
    assert any(f.startswith("src/lexer") for f in mplan.uncovered(ws, tree)), mplan.uncovered(ws, tree)


def test_with_hints_off_a_bare_plan_is_accepted(ws, monkeypatch):
    """A plan with no api map, no decisions_used and a ROOT with no wiring files reads fine: advice only."""
    from tak.run import hints
    monkeypatch.setattr(hints, "off", lambda w: True)
    plan_calc(ws)
    sc = read_json(ws.plan_json("Evaluator"))
    sc.pop("api", None)
    write_json(ws.plan_json("Evaluator"), sc)
    assert verify_plan(ws, "Evaluator")["ok"]
    setp(ws, "ROOT", integration_files=[])
    assert verify_plan(ws, "ROOT")["ok"]


def test_a_dependency_facade_that_writes_nothing_is_refused(ws, monkeypatch):
    """Seen in a run: a facade leaf (no source file of its own) whose plan leaves its items to another node's file has no writer:
    only a node's own units are given its contract, so the package's probe test does not build. It writes a file or a
    unit of its own, or the plan goes back (protocol, hints off too)."""
    from tak.run import hints
    plan_calc(ws)
    monkeypatch.setattr(mplan, "subtree_files", lambda w, t, n: [] if n == "Evaluator" else ["x"])
    setp(ws, "Evaluator", owned_files=[], units=[])
    for off in (False, True):
        monkeypatch.setattr(hints, "off", lambda w, off=off: off)
        rc = verify_plan(ws, "Evaluator")
        assert not rc["ok"] and any(e.startswith("[plan.leaf_files]") for e in rc["errors"]), rc
    setp(ws, "Evaluator", owned_files=["calc/src/eval.rs"])
    assert not any(e.startswith("[plan.leaf_files]") for e in verify_plan(ws, "Evaluator")["errors"])


def test_a_facade_planner_is_told_to_write_a_file_and_what_dropped_holds(ws, monkeypatch):
    """The brief of a facade says it writes a file of its own, and that "dropped" holds names the source uses, not
    the parts of the package the source never uses (seen in a run: six facades listed those, and plan.dropped then said each
    is not in the source)."""
    from tak.phases.common import briefing
    from tak.source import deps
    monkeypatch.setattr(deps, "load_lock", lambda w: {"packages": {"PyYAML": {"strategy": "swap"}}})
    assert "It writes a file of its own" in briefing._facade(ws, "deps.PyYAML")
    assert briefing._facade(ws, "Evaluator") == ""
    from tak.phases.table import brief
    plan_calc(ws)
    b = brief(ws, "plan", "Evaluator")
    assert "(a public name of this code)" in b and "the source never uses is no such name" in b


def test_an_internal_planner_is_told_its_children_plan_after_it_and_write_their_own_files(ws):
    """The planner of a node with modules below hears that they are planned after it and write their own files, so
    a module below with no source file of its own (a facade) is not one of its units' work (seen in a run: the planner of the
    facades' parent wrote a unit per facade file, and every facade's plan then failed on owned_once). A leaf's brief
    has no such line."""
    from tak.phases.table import brief
    plan_calc(ws)
    kids = moduletree.tree(ws).nodes["Expression_Frontend"].children
    b = brief(ws, "plan", "Expression_Frontend")
    assert kids and f"Each module below ({', '.join(kids)}) is planned after you" in b
    assert "a module below with no source file of its own is never one of your units' work" in b
    assert "is planned after you" not in brief(ws, "plan", "Evaluator")
