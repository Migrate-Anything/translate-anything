"""The units and their order are the planner's answer: the module tree is a draft, and a unit waits for another only
where a plan writes it (which code calls which, the source graph, is a note and each unit's `uses`); tak checks only
that every file to migrate is in exactly one unit, that the ids are there, and that no unit waits for itself through
a loop."""
from __future__ import annotations

from conftest import configure
from helpers.acceptance import plan_calc
from helpers.flow import FILES, INT, nxt, plan, units_of

from tak.core.util import read_json, write_json
from tak.phases.build import plancheck
from tak.phases.build.verify import verify_plan
from tak.source import moduletree
from tak.units import plan as mplan


def units(ws):
    return {u.id: u for u in mplan.build_units(ws, moduletree.tree(ws))}


def files_of(ws, node):
    return sorted(mplan.subtree_files(ws, moduletree.tree(ws), node))


def test_a_plan_cuts_the_code_its_own_way_and_orders_it(ws):
    """The parent takes its children's files into two units of its own (the children get no plan) and orders them
    with `deps`: accepted, and the order is what the plans say. The source graph's edges (the CLI calls the Parser,
    the Parser the Lexer) make no unit wait: they are each unit's `uses`."""
    plan_calc(ws)
    before = units(ws)
    assert before["CLI"].deps == [] and before["Parser"].deps == []                # no plan wrote a wait
    assert "Parser" in before["CLI"].uses and before["Parser"].uses == ["Lexer"]   # the source graph: a note
    assert before["int.ROOT"].deps                         # wiring still waits for its subtree: the kit's own step
    lex, par = files_of(ws, "Lexer"), files_of(ws, "Parser")
    assert lex and par
    ef = read_json(ws.plan_json("Expression_Frontend"))
    plan(ws, "Expression_Frontend", {**ef, "units": [
        {"id": "Expression_Frontend__lex", "sources": lex, "owned_files": FILES["Lexer"]},
        {"id": "Expression_Frontend__parse", "sources": par, "owned_files": FILES["Parser"],
         "deps": ["Expression_Frontend__lex"]}]})
    for n in ("Lexer", "Parser"):
        ws.plan_json(n).unlink()
    assert verify_plan(ws, "Expression_Frontend")["ok"], ws.receipt("plan", "Expression_Frontend")["errors"]
    assert {"Lexer", "Parser"} <= mplan.unplanned_nodes(ws, moduletree.tree(ws))     # their code is the parent's plan's now
    us = units(ws)
    assert "Lexer" not in us and "Parser" not in us
    assert us["Expression_Frontend__parse"].deps == ["Expression_Frontend__lex"]
    assert us["CLI"].deps == [] and "Expression_Frontend__parse" in us["CLI"].uses  # the unit that took the Parser's
    cli = read_json(ws.plan_json("CLI"))                                             # files stands for it
    write_json(ws.plan_json("CLI"), {**cli, "depends_on": ["Parser"]})     # a plan that names the node waits for it
    assert verify_plan(ws, "CLI")["ok"], ws.receipt("plan", "CLI")["errors"]
    assert units(ws)["CLI"].deps == ["Expression_Frontend__parse"]
    order = [u.id for u in mplan.topo(list(units(ws).values()))]
    assert order.index("Expression_Frontend__lex") < order.index("Expression_Frontend__parse") < order.index("CLI")


def test_an_old_plans_dropped_draft_edges_are_read_and_ignored(ws):
    """An older plan dropped a wait of the draft with `depends_dropped`. A plan that still has the key,
    whatever its shape, is read as if it were not there: no error, no advice, no change of the order."""
    plan_calc(ws)
    before = {i: (u.deps, u.uses) for i, u in units(ws).items()}
    cli = read_json(ws.plan_json("CLI"))
    for old in ({"Parser": "main only calls the evaluator"}, {"Lexer": " "}, ["x"], "Parser"):
        write_json(ws.plan_json("CLI"), {**cli, "depends_dropped": old})
        rc = verify_plan(ws, "CLI")
        assert rc["ok"] and not any("depends_dropped" in x["text"] for x in rc.get("lint") or []), rc
        assert {i: (u.deps, u.uses) for i, u in units(ws).items()} == before


def test_every_file_is_in_exactly_one_unit_and_ids_are_there(ws):
    plan_calc(ws)
    ev = read_json(ws.plan_json("Evaluator"))
    lex = files_of(ws, "Lexer")
    # a module may not take a sibling's file; a dep must name a node or a unit
    plan(ws, "Evaluator", {**{k: v for k, v in ev.items() if k != "owned_files"}, "units": [
        {"id": "Evaluator__x", "sources": files_of(ws, "Evaluator") + lex[:1], "owned_files": FILES["Evaluator"],
         "deps": ["Nope"]}]})
    errs = verify_plan(ws, "Evaluator")["errors"]
    assert any("[plan.sources]" in e and lex[0] in e for e in errs), errs
    assert any("[plan.deps]" in e and "Evaluator__x -> Nope" in e for e in errs), errs
    # ROOT may take it, but then the Lexer's own plan has it too: one file, two units
    plan(ws, "Evaluator", ev)
    root = read_json(ws.plan_json("ROOT"))
    plan(ws, "ROOT", {**root, "units": [{"id": "ROOT__lex", "sources": lex, "owned_files": ["calc/src/lex2.rs"]}]})
    lx = read_json(ws.plan_json("Lexer"))
    plan(ws, "Lexer", {**{k: v for k, v in lx.items() if k != "owned_files"}, "units": [
        {"id": "Lexer__all", "sources": lex, "owned_files": FILES["Lexer"]}]})
    assert any("another plan's unit translates too" in e for e in verify_plan(ws, "Lexer")["errors"])


def test_a_loop_goes_back_to_the_planners_and_is_cut_by_file_order_after_their_tries(ws):
    """Evaluator's unit waits for the CLI, whose plan makes it wait for the Evaluator: a loop. Each plan in it is
    sent back; after the tries tak keeps the waits that go to a unit whose first source file comes first, drops the
    rest, and the warnings book says which."""
    from tak.run import trust
    plan_calc(ws)
    cli = read_json(ws.plan_json("CLI"))
    write_json(ws.plan_json("CLI"), {**cli, "depends_on": ["Evaluator"]})
    for n in moduletree.tree(ws).nodes:                    # every plan passed its check; then the Evaluator's changed
        assert verify_plan(ws, n)["ok"], n
    ev = read_json(ws.plan_json("Evaluator"))
    plan(ws, "Evaluator", {**{k: v for k, v in ev.items() if k != "owned_files"}, "units": [
        {"id": "Evaluator__all", "sources": files_of(ws, "Evaluator"), "owned_files": FILES["Evaluator"],
         "deps": ["CLI"]}]})
    assert "Evaluator__all" in units(ws)["CLI"].deps
    rc = verify_plan(ws, "Evaluator")
    assert not rc["ok"] and any("[plan.cycle]" in e and "CLI, Evaluator__all" in e for e in rc["errors"])
    for _ in range(ws.config["max_attempts"]):
        ws.bump_attempt("plan", "Evaluator")
    ws.set_phase("plan")
    a = nxt(ws)                                  # Evaluator taken as it is; the CLI's plan is in the loop: back to it
    assert ws.receipt_state("plan", "Evaluator") == "warned"
    assert [u["id"] for u in units_of(a)] == ["CLI"] and not ws.is_done("plan", "CLI")
    for _ in range(ws.config["max_attempts"]):
        ws.bump_attempt("plan", "CLI")
    nxt(ws)
    ws._state = None
    assert ws.state["phase"] == "scaffold"
    us = units(ws)                               # src/eval.c comes before src/main.c: the CLI waits, Evaluator not
    assert "Evaluator__all" in us["CLI"].deps and "CLI" not in us["Evaluator__all"].deps
    mplan.topo(list(us.values()))                # no loop left
    [line] = [x for x in trust.lines(ws) if (x["phase"], x["unit"]) == ("plan", "graph")]
    assert "Evaluator__all -> CLI" in line["errors"][0]


def test_a_unit_that_waits_for_no_one_still_gets_the_contracts_of_the_code_it_calls(ws):
    """The implement brief lists the contracts a unit codes against. They come from which code calls which (`uses`),
    not from the waits: a unit no plan makes wait reads the contract of each module its code calls."""
    from tak.phases.table import brief
    plan_calc(ws)
    for n in ("Lexer", "Parser", "Evaluator"):
        ws.contract_md(n).parent.mkdir(parents=True, exist_ok=True)
        ws.contract_md(n).write_text(f"# {n}\n")
    cli = units(ws)["CLI"]
    assert cli.deps == [] and {"Parser", "Evaluator"} <= set(cli.uses)
    text = brief(ws, "implement", "CLI")
    listed = text.split("### Contracts of modules you depend on", 1)[1].split("###", 1)[0]
    assert str(ws.contract_md("Parser")) in listed and str(ws.contract_md("Evaluator")) in listed
    assert str(ws.contract_md("Lexer")) not in listed            # the CLI calls no code of the Lexer


def test_the_order_is_the_same_with_hints_on_and_off(ws):
    """Hints off takes the note away (`uses` is empty), never a wait: the order is what the plans say either way."""
    plan_calc(ws)
    par = read_json(ws.plan_json("Parser"))
    write_json(ws.plan_json("Parser"), {**par, "depends_on": ["Lexer"]})
    on = units(ws)
    assert on["Parser"].deps == ["Lexer"] and on["CLI"].deps == [] and on["CLI"].uses
    configure(ws, hints="off")
    off = units(ws)
    assert {i: u.deps for i, u in off.items()} == {i: u.deps for i, u in on.items()}
    assert not any(u.uses for u in off.values())
    assert off["int.ROOT"].deps                           # wiring still waits for its subtree: the kit's own step


def test_a_file_codewiki_has_nothing_of_is_in_a_unit(ws, monkeypatch):
    """lua: 20 of its 62 files (headers of macros, lctype.c) were in no unit and no one was told."""
    from tak.source import analyze
    files = ["src/eval.c", "src/eval.h", "src/lexer.c", "src/lexer.h", "src/main.c", "src/parser.c", "src/parser.h"]
    monkeypatch.setattr(analyze.base, "files_with", lambda w, *roles: files)
    plan_calc(ws)
    assert mplan.outside_tree(ws, moduletree.tree(ws)) == ["src/eval.h"]
    errs = verify_plan(ws, "ROOT")["errors"]
    assert any("[plan.sources]" in e and "src/eval.h" in e for e in errs), errs
    ev = read_json(ws.plan_json("Evaluator"))             # any unit may take it: the one that uses it
    plan(ws, "Evaluator", {**{k: v for k, v in ev.items() if k != "owned_files"}, "units": [
        {"id": "Evaluator__all", "sources": ["src/eval.c", "src/eval.h"], "owned_files": FILES["Evaluator"]}]})
    assert verify_plan(ws, "Evaluator")["ok"], ws.receipt("plan", "Evaluator")["errors"]
    assert verify_plan(ws, "ROOT")["ok"], ws.receipt("plan", "ROOT")["errors"]
    assert mplan.uncovered(ws, moduletree.tree(ws)) == []


def test_a_plans_advice_is_never_an_error(ws):
    """Headings and size of plan.md, unit size: advice the planner may set aside."""
    plan_calc(ws)
    ws.plan_md("CLI").write_text("# CLI\nthe main loop\n")
    configure(ws, leaf_token_budget=1)
    rc = verify_plan(ws, "CLI")
    assert rc["ok"] and {x["check"] for x in rc["lint"]} >= {"plan.headings"}
    ws.plan_md("CLI").write_text("")
    assert any("[plan.md]" in e for e in verify_plan(ws, "CLI")["errors"])


def test_a_node_picks_its_own_place_and_a_place_outside_its_parents_is_advice(ws):
    """no parent assigns places (`children_modules` is gone). A child whose target_module is not
    under its parent's, or a file outside its own target_module, is advice (`plan.place`), never a refusal; an old
    sidecar's `children_modules` and `merged_into` are read as if they were not there."""
    plan_calc(ws)
    before = units(ws)
    lx = read_json(ws.plan_json("Lexer"))
    plan(ws, "Lexer", {**lx, "target_module": "calc/src/lexing", "owned_files": ["calc/src/lexing/mod.rs"]})
    rc = verify_plan(ws, "Lexer")
    assert rc["ok"], rc["errors"]
    assert any("[plan.place]" in x["text"] and "not under the parent Expression_Frontend" in x["text"]
               for x in rc["lint"])
    plan(ws, "Lexer", {**lx, "merged_into": "Parser", "children_modules": {"X": "y"}})
    assert verify_plan(ws, "Lexer")["ok"]
    assert units(ws).keys() == before.keys()


def test_two_sibling_plans_that_own_one_file_send_one_of_them_back(ws):
    """Two siblings are planned at once, so neither saw the other's files. When both have the file inside their own
    target_module, only the node whose name sorts last is charged (`plan.owned_once`), so they never both move; the
    whole-graph check finds it on a plan whose own check passed first."""
    plan_calc(ws)
    common = "calc/src/frontend/common.rs"
    plan(ws, "Parser", {"target_module": "calc/src/frontend", "owned_files": [*FILES["Parser"], common]})
    assert verify_plan(ws, "Parser")["ok"]                 # the Lexer's plan does not have it yet
    plan(ws, "Lexer", {"target_module": "calc/src/frontend", "owned_files": [*FILES["Lexer"], common]})
    assert verify_plan(ws, "Lexer")["ok"]                  # Lexer sorts first: not charged
    probs = plancheck.graph_problems(ws, moduletree.tree(ws), ["Lexer", "Parser"])
    assert list(probs) == ["Parser"] and "[plan.owned_once]" in probs["Parser"][0] and common in probs["Parser"][0]
    # the plan that wrote the file outside its own place is the one charged, whatever its name
    plan(ws, "Lexer", {"target_module": FILES["Lexer"][0], "owned_files": [*FILES["Lexer"], common]})
    probs = plancheck.graph_problems(ws, moduletree.tree(ws), ["Lexer", "Parser"])
    assert list(probs) == ["Lexer"] and "[plan.owned_once]" in probs["Lexer"][0]


def _no_code(monkeypatch, node):
    """`node` has no source file of its own, as a dependency facade."""
    real = mplan.subtree_files
    monkeypatch.setattr(mplan, "subtree_files", lambda w, t, n: set() if n == node else real(w, t, n))


PARENT = "Expression_Frontend"
LEX = FILES["Lexer"][0]


def _parent_writes_the_lexer(ws):
    plan(ws, PARENT, {"target_module": "calc/src/frontend", "integration_files": INT[PARENT],
                      "units": [{"id": f"{PARENT}__lex", "sources": [], "owned_files": [LEX]}]})


def test_a_node_above_that_writes_the_file_of_a_node_with_no_source_is_the_one_sent_back(ws, monkeypatch):
    """A node with no source file of its own (a dependency facade) must keep a file of its own (plan.leaf_files), and
    no plan above can take it by `sources`; so when a unit of a node above writes its file, the plan above is sent
    back, not the facade's, whatever their names (seen in a run: the facades' parent wrote one unit per facade file,
    and every facade failed owned_once on all its tries). Protocol: hints off too."""
    from tak.run import hints
    plan_calc(ws)
    _no_code(monkeypatch, "Lexer")
    _parent_writes_the_lexer(ws)
    for off in (False, True):
        monkeypatch.setattr(hints, "off", lambda w, off=off: off)
        assert not any("[plan.owned_once]" in e for e in verify_plan(ws, "Lexer")["errors"])
        probs = plancheck.graph_problems(ws, moduletree.tree(ws), [PARENT, "Lexer", "Parser"])
        assert list(probs) == [PARENT] and "[plan.owned_once]" in probs[PARENT][0] and LEX in probs[PARENT][0]


def test_a_node_with_source_files_is_still_charged_as_before(ws):
    """A node that has source files can give a file up: the old rule (place, then the name that sorts last)."""
    plan_calc(ws)
    _parent_writes_the_lexer(ws)
    probs = plancheck.graph_problems(ws, moduletree.tree(ws), [PARENT, "Lexer", "Parser"])
    assert list(probs) == ["Lexer"] and "[plan.owned_once]" in probs["Lexer"][0]


def test_the_wiring_of_the_node_above_stays_its_own(ws, monkeypatch):
    """A wiring file of the node above (integration_files) that a node with no source file also writes: that node
    gives it up, as before."""
    plan_calc(ws)
    _no_code(monkeypatch, "Lexer")
    wiring = INT[PARENT][0]
    plan(ws, "Lexer", {"target_module": FILES["Lexer"][0], "owned_files": [*FILES["Lexer"], wiring]})
    probs = plancheck.graph_problems(ws, moduletree.tree(ws), [PARENT, "Lexer", "Parser"])
    assert list(probs) == ["Lexer"] and wiring in probs["Lexer"][0]


def test_a_plan_above_kept_after_its_tries_is_set_aside_and_the_facade_keeps_its_file(ws, monkeypatch):
    """The plan above that still writes the facade's file after its tries cannot be read (read_plan), so it is set
    aside: the file is the facade's unit's, and the facade-only package check (deps.lock) blames no one."""
    import pytest

    from tak.core.util import TakError
    from tak.phases.build.verify import dep_problems, with_advice
    from tak.run import targetpkgs
    from tak.source import deps
    plan_calc(ws)
    _no_code(monkeypatch, "Lexer")
    _parent_writes_the_lexer(ws)
    (ws.target / LEX).write_text("pub fn lex() { netx::Graph::new(); }\n")
    monkeypatch.setattr(deps, "load_lock", lambda w: {"packages": {}, "target_packages": {"netx": {}},
                                                       "facade_packages": {"netx": ["Lexer"]}})
    monkeypatch.setattr(deps, "std_only", lambda w: False)
    monkeypatch.setattr(targetpkgs, "package_cmd", lambda w: {})
    lock_errs = lambda u: [p for p in with_advice(dep_problems, ws, u) if "deps.lock" in p]
    assert lock_errs(units(ws)[f"{PARENT}__lex"])          # the unit above holds it: it uses netx outside the facade
    with pytest.raises(TakError):
        plancheck.read_plan(ws, moduletree.tree(ws), PARENT)
    sc = ws.plan_json(PARENT)
    sc.rename(sc.with_name(sc.name + ".unread"))           # as the plan step does with a plan it cannot read
    us = units(ws)
    assert mplan.ownership(ws, moduletree.tree(ws))[LEX] == "Lexer" and f"{PARENT}__lex" not in us
    assert lock_errs(us["Lexer"]) == []


def test_the_loops_and_the_cuts_come_in_one_fixed_order():
    """The loops of the units' order, and the waits dropped to cut them, come out in an order that the words of
    `plan.cycle` and the line of the warnings book show: the loops as the search leaves them (ids in order, each
    unit's waits in order; a loop is told when the search is done with its first unit), each loop's units by name,
    the cuts loop after loop. A loop inside a loop is one loop; a unit that waits for itself is one too; a wait for
    an id that is no unit is not followed and not cut."""
    def unit(uid, deps, src=None, kind="impl"):
        return mplan.Unit(uid, kind, "N", [f"out/{uid}.rs"], deps=list(deps), sources=[src] if src else [])

    def graph():
        return {u.id: u for u in [
            unit("z", ["y"], "src/1.c"), unit("y", ["x", "w"], "src/2.c"), unit("x", ["z"], "src/3.c"),
            unit("w", ["y"], "src/0.c"),                                    # a loop inside the loop of three
            unit("m", ["n"], "src/9.c"), unit("n", ["m", "ghost"], "src/8.c"),    # a second loop, apart
            unit("self", ["self", "z"], "src/7.c"),
            unit("a", ["z", "b"], "src/a.c"), unit("b", [], "src/b.c"),     # in no loop
            unit("int.N", ["a", "m", "int.N2"], kind="int"), unit("int.N2", ["int.N"], kind="int")]}
    want = [["w", "x", "y", "z"], ["m", "n"], ["int.N", "int.N2"], ["self"]]
    us = graph()
    assert mplan._loops(us) == want
    loops, cuts = mplan._cut_cycles(None, None, us)             # each unit names its sources: nothing else is read
    assert loops == want
    assert cuts == [("w", "y"), ("y", "x"), ("z", "y"), ("n", "m"), ("int.N", "int.N2"), ("self", "self")]
    assert {u: x.deps for u, x in us.items()} == {
        "z": [], "y": ["w"], "x": ["z"], "w": [], "m": ["n"], "n": ["ghost"], "self": ["z"], "a": ["z", "b"],
        "b": [], "int.N": ["a", "m"], "int.N2": ["int.N"]}
    assert mplan._loops(us) == [] and len(mplan.topo(list(us.values()))) == len(us)     # no loop left
    assert mplan._loops({}) == [] and mplan._loops({"one": unit("one", ["ghost"])}) == []
    deep = {f"u{i:04}": unit(f"u{i:04}", [f"u{i + 1:04}"]) for i in range(3000)}      # no recursion: a long chain
    deep["u2999"].deps = ["u0000"]
    assert mplan._loops(deep) == [sorted(deep)]
