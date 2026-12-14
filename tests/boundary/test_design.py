"""The boundary-designer: before the plan, an agent says how the code still in the old language
reaches the new code; tak checks only that the answer can be read and names every caller once."""
from __future__ import annotations

from pathlib import Path

import pytest
from conftest import analysis, configure

from tak.boundary import callers as callers_mod
from tak.boundary import design
from tak.cli import main
from tak.cli.report import reportmd
from tak.core.util import read_json, write_json
from tak.phases.build import designreport, step_build
from tak.run import trust
from tak.source import moduletree

SUITE = "the kept test suite tests/"
CLI = "cli"


@pytest.fixture
def callers(ws, monkeypatch):
    edges = [{"from": SUITE, "to": "root", "kind": "c-abi", "surface": [{"name": "calc_eval"}], "kept_suite": "tests/"},
             {"from": CLI, "to": "root", "kind": "unknown", "surface": [{"name": "Calc::eval", "linkage": ["cpp"]}]}]
    monkeypatch.setattr("tak.boundary.callers.callers", lambda w: list(edges))
    return edges


def answer(ws, groups):
    write_json(design.answer_path(ws), {"groups": groups})


def verify(ws) -> dict:
    return design.verify(ws)


def test_no_caller_no_unit(ws, monkeypatch):
    monkeypatch.setattr("tak.boundary.callers.callers", lambda w: [])
    assert step_build._boundary(ws) is None
    assert not (ws.tak / "receipts" / design.PHASE).exists()


def test_callers_get_one_unit_and_no_stop(ws, callers):
    """A caller no card carries (`unknown`: C++ names with only c-abi) once stopped the run before the plan; now the
    boundary-designer is sent out for it."""
    act = step_build._boundary(ws)
    assert act["action"] == "workflow" and act["units"] == 1, act
    script = Path(act["script_path"]).read_text()
    assert "boundary-designer" in script and '"root"' in script
    assert main(["brief", design.PHASE, "root", "--ws", str(ws.root)]) == 0


def test_the_brief_names_each_caller_and_the_finish(ws, callers, capsys):
    main(["brief", design.PHASE, "root", "--ws", str(ws.root)])
    out = capsys.readouterr().out
    assert f"`{SUITE}`" in out and f"`{CLI}`" in out and "tak verify boundary" in out
    assert "boundary.draft" in out and "boundary.cards" in out and "boundary.no_card" in out


def test_every_caller_once(ws, callers):
    answer(ws, [{"callers": [SUITE], "way": "c-abi"}])
    r = verify(ws)
    assert not r["ok"] and any("[boundary.callers]" in str(e) and CLI in str(e) for e in r["errors"])
    answer(ws, [{"callers": [SUITE, "nobody"], "way": "c-abi"}, {"callers": [CLI, SUITE], "way": "cxx-bridge"}])
    errs = " ".join(map(str, verify(ws)["errors"]))
    assert "no such caller" in errs and "more than one group" in errs
    answer(ws, [{"callers": [SUITE], "way": "c-abi"}, {"callers": [CLI], "way": "none"}])
    r = verify(ws)
    assert not r["ok"] and "[boundary.shape]" in str(r["errors"])           # none says why
    answer(ws, [{"callers": [SUITE], "way": "c-abi"},
                {"callers": [CLI], "way": "cxx-bridge", "layer_files": ["calc/src/bridge.rs"], "notes": "a C++ shim"}])
    r = verify(ws)
    assert r["ok"], r
    assert [c.kind for c in design.cards(ws)] == ["c-abi"]                  # a way of the agent's own has no card
    assert design.layer_files(ws) == ["calc/src/bridge.rs"]
    assert "calc/src/bridge.rs" in design.forbidden_allowed_in(ws)


def test_a_card_against_the_answer_is_advice(ws, callers, monkeypatch):
    """c-abi carries no C++ name; a card that does not build for this target. A package in a std_only run is the
    user's word: it fails the answer."""
    from tak.profiles import cards
    real = cards.load_boundary
    monkeypatch.setattr(cards, "load_boundary", lambda k, t="": cards.Boundary(
        **{**real(k, t).__dict__, "linkages": ["c"], "crates": ["libc"]}) if k == "c-abi" else real(k, t))
    monkeypatch.setattr(cards, "serves", lambda b, t: False)
    ws.state.setdefault("config", {})["std_only"] = True
    ws.save()
    answer(ws, [{"callers": [SUITE, CLI], "way": "c-abi"}, {"callers": [], "way": "pyo3", "needs": ["pyo3"]}])
    r = verify(ws)
    got = {x["check"] for x in r.get("lint") or []}
    assert {"boundary.kind", "boundary.card_target"} <= got and "boundary.std_only" not in got, got
    assert not r["ok"] and {x.split("] ", 1)[0] for x in r["errors"]} == {"[boundary.std_only"}
    configure(ws, std_only=False)
    assert verify(ws)["ok"]


def test_out_of_tries_missing_callers_reach_nothing(ws, callers):
    answer(ws, [{"callers": [SUITE, "nobody"], "way": "c-abi"}])
    verify(ws)
    for _ in range(ws.config["max_attempts"]):
        ws.bump_attempt(design.PHASE, "root")
    assert step_build._boundary(ws) is None
    a = read_json(design.answer_path(ws))
    assert a["groups"][0]["callers"] == [SUITE]
    assert a["groups"][-1] == {"callers": [CLI], "way": "none", "why": "the boundary-designer gave no way for them"}
    assert any(x["phase"] == design.PHASE and x["action"] == "accepted" for x in trust.lines(ws))


def test_out_of_tries_unreadable_takes_the_draft(ws, callers):
    design.answer_path(ws).parent.mkdir(parents=True, exist_ok=True)
    design.answer_path(ws).write_text("{not json")
    verify(ws)
    for _ in range(ws.config["max_attempts"]):
        ws.bump_attempt(design.PHASE, "root")
    assert step_build._boundary(ws) is None
    gs = {g["way"]: g["callers"] for g in read_json(design.answer_path(ws))["groups"]}
    assert gs == {"c-abi": [SUITE], "none": [CLI]}                          # a card per drafted kind, the rest none


def test_migrate_callers_opens_the_analysis_once(ws, callers):
    analysis(ws, [])
    ws.state["analyze"]["approved"] = True
    ws.state["phase"] = "plan"
    ws.save()
    answer(ws, [{"callers": [SUITE], "way": "migrate_callers"}, {"callers": [CLI], "way": "none", "why": "x"}])
    assert verify(ws)["ok"]
    assert step_build._boundary(ws) is None
    ws._state = None
    st = ws.state["analyze"]
    assert ws.state["phase"] == "analyze" and not st["approved"] and st["reopen"]["kind"] == "boundary"
    assert "tests/" in st["reopen"]["why"][0]
    assert not design.answer_path(ws).exists() and ws.receipt(design.PHASE, "root") is None
    # the analyst keeps the suite; the designer says the same again: shown once, then a warning
    ws.state["analyze"]["approved"] = True
    ws.state["phase"] = "plan"
    ws.save()
    answer(ws, [{"callers": [SUITE], "way": "migrate_callers"}, {"callers": [CLI], "way": "none", "why": "x"}])
    verify(ws)
    assert step_build._boundary(ws) is None and ws.state["phase"] == "plan"
    assert any("the analysis kept them" in e for x in trust.lines(ws) for e in x["errors"])


def test_a_kept_suite_in_any_language_is_a_caller(ws):
    """A suite run as it is against the target, whatever its language (a Python suite of a Python -> Rust run):
    the cards only draft its kind."""
    analysis(ws, [], suites=[{"path": "tests/", "lang": "python", "strategy": "keep", "runner": "pytest"},
                             {"path": "other/", "lang": "rust", "strategy": "keep", "runner": "cargo"}])
    got = [(st["path"], ks) for st, ks in callers_mod._kept_caller_suites(ws)]
    assert got == [("tests/", set())]                                       # the target's own language is not
    [e] = [e for e in callers_mod.kept_callers(ws) if e.get("kept_suite") == "tests/"]
    assert e["from"] == SUITE and e["surface"] == []        # no name read: the boundary-designer reads its code


def test_the_report_says_each_way_and_what_checked_it(ws, callers):
    """REPORT.md's "How far to trust": one line per module (here the repo), its ways, and what measured them."""
    answer(ws, [{"callers": [SUITE], "way": "c-abi"}, {"callers": [CLI], "way": "none", "why": "it runs the program"}])
    lines = designreport.report_lines(ws)
    assert any(x.startswith("- the repo: `c-abi` for 1 caller; `none` for 1 caller; only the agents' own commands")
               for x in lines), lines
    ws.state.setdefault("testfix", {})["history"] = [{"round": 0, "pass_rate": 1.0, "kept_passed": 4, "kept_total": 5}]
    ws.save()
    assert any("kept suites 4/5 cases pass" in x for x in designreport.report_lines(ws))
    assert "How the code still in the old language reaches the new code" in "\n".join(reportmd.trust_section(ws))


# ----------------------------------------------------------------: the build words, the process way
@pytest.mark.parametrize("hints", ["on", "off"])
def test_the_program_way_is_in_the_brief_hints_on_or_off(ws, callers, capsys, hints):
    """a way that works for every pair (a program of the target, one JSON line in and one out)
    is the brief's own word, so a run with hints off (no card, no face) still has a layer to build; `none` is never
    "no layer seems possible"."""
    configure(ws, hints=hints)
    main(["brief", design.PHASE, "root", "--ws", str(ws.root)])
    out = capsys.readouterr().out
    assert "run a program of the target" in out and '{"call": "<the old name>"' in out and "$TAK_TARGET_DIR" in out
    assert "Never because no layer seems possible" in out and '"build_cmd"' in out and '"link_flags"' in out
    assert ("boundary.cards" in out) == (hints == "on")


def test_the_build_words_come_from_the_answer_then_the_card(ws, callers):
    """The mixed build, the kept suites' build and the export checks read a group's build words: the answer's first,
    each one it leaves out from the kit's card of the way (its target half), none for a way of the agent's own."""
    answer(ws, [{"callers": [SUITE], "way": "c-abi"}, {"callers": [CLI], "way": "none", "why": "w"}])
    assert design.build_of(ws, design.groups(ws)[0]) == {"artifact": "release/lib{package}.a"}   # the fake card's
    answer(ws, [{"callers": [SUITE], "way": "c-abi", "artifact": "out/lib{package}.a", "link_flags": "-lm"},
                {"callers": [CLI], "way": "subprocess", "build_cmd": "make calc", "artifact": "calc"}])
    assert verify(ws)["ok"]
    g = design.groups(ws)
    assert design.build_of(ws, g[0]) == {"artifact": "out/lib{package}.a", "link_flags": "-lm"}
    assert design.card(ws, "c-abi").artifact == "out/lib{package}.a" and design.card(ws, "c-abi").link_libs == "-lm"
    assert [(x["way"], b) for x, b in design.builds(ws)][1] == ("subprocess", {"build_cmd": "make calc",
                                                                               "artifact": "calc"})
    assert "Built by `make calc`; it makes `$TAK_TARGET_DIR/calc`." in design.notes_text(ws)
    assert design.build_of(ws, {"way": "none"}) == {}


def test_build_words_that_are_not_text_go_back(ws, callers):
    answer(ws, [{"callers": [SUITE, CLI], "way": "subprocess", "artifact": ["calc"]}])
    r = verify(ws)
    assert not r["ok"] and any('"artifact" is text' in e for e in r["errors"])


def test_the_draft_takes_the_build_words_of_the_targets_face(ws, callers, monkeypatch):
    from tak.profiles import cards
    monkeypatch.setattr(cards, "target_faces", lambda t: [{"way": "c-abi", "summary": "s", "build_cmd": "zz {package}",
                                                           "artifact": "lib{package}.zz", "link_libs": "-lzz"}])
    design.draft(ws)
    g = read_json(design.answer_path(ws))["groups"][0]
    assert g["way"] == "c-abi" and g["build_cmd"] == "zz {package}" and g["link_flags"] == "-lzz"
    assert g["artifact"] == "lib{package}.zz"                 # the face's, over what the fake card holds itself


def test_layer_files_in_the_node_owned_files_beside_units_are_no_units(ws, callers):
    """Require layer files to belong to a unit when ROOT's plan declares units; node-level ownership is not used."""
    from helpers.acceptance import plan_calc

    from tak.phases.build.plancheck import (
        _unit_shape_problems,
        give_layer_files,
        layer_owned_problems,
    )
    from tak.source.tree import ROOT
    from tak.units.plan import load_sidecar, sidecar_files_all
    plan_calc(ws)
    layer = ["calc/src/bin/serve.rs", "layer/shim.c"]
    answer(ws, [{"callers": [SUITE, CLI], "way": "subprocess", "layer_files": layer}])
    sc = read_json(ws.plan_json(ROOT))
    write_json(ws.plan_json(ROOT), {**sc, "owned_files": [*(sc.get("owned_files") or []), *layer],
                                    "units": [{"id": f"{ROOT}__entry", "sources": [], "owned_files": ["calc/README"]}]})
    sc = load_sidecar(ws, ROOT)
    assert not set(layer) & set(sidecar_files_all(sc))
    assert "no unit owns 2 layer files" in layer_owned_problems(ws, set(sidecar_files_all(sc)))[0]
    (e,) = [p for p in _unit_shape_problems(moduletree.tree(ws), ROOT, sc) if "owned_files" in p]
    assert "is not read" in e and all(f in e for f in layer)
    assert give_layer_files(ws) == layer                      # out of tries: ROOT's integration unit writes them
    # a node without units: its own owned_files are its unit's, as before
    write_json(ws.plan_json(ROOT), {k: v for k, v in sc.items() if k != "units"})
    assert set(layer) <= set(sidecar_files_all(load_sidecar(ws, ROOT)))


def test_a_layer_file_no_unit_owns_goes_back_then_goes_to_roots_last_unit(ws, callers):
    """Require ownership of every boundary-layer file; assign unresolved files to ROOT integration after planner retries."""
    from helpers.acceptance import plan_calc

    from tak.core import checks_table
    from tak.phases.build.plancheck import give_layer_files, layer_owned_problems
    from tak.source.tree import ROOT
    from tak.units.plan import build_units, load_sidecar, sidecar_files_all
    from tak.units.plannames import int_id
    plan_calc(ws)
    answer(ws, [{"callers": [SUITE, CLI], "way": "subprocess", "layer_files": ["calc/src/bin/serve.rs",
                                                                               "layer/shim.c"]}])
    owned = set(sidecar_files_all(load_sidecar(ws, ROOT)))
    assert checks_table.CHECKS["plan.layer_owned"].layer == "protocol"
    assert "no unit owns 2 layer files" in layer_owned_problems(ws, owned)[0]
    assert layer_owned_problems(ws, owned | {"calc/src/bin/serve.rs", "layer/shim.c"}) == []
    assert give_layer_files(ws) == ["calc/src/bin/serve.rs", "layer/shim.c"]
    assert layer_owned_problems(ws, owned) == [] and give_layer_files(ws) == []    # once
    us = {u.id: u for u in build_units(ws, moduletree.tree(ws))}
    assert {"calc/src/bin/serve.rs", "layer/shim.c"} <= set(us[int_id(ROOT)].owned_files)
    assert any(x.get("kind") == "plan.layer_owned" for x in trust.lines(ws))
