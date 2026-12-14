"""The review at the end of implement: a code-reviewer judges each source function against its target code, once;
what it finds goes to acceptance cases, the test loop's master and the report, and no unit is sent back
(tak/testing/target/review.py)."""

import json
import subprocess
import sys

import pytest
from conftest import configure
from helpers.briefs import implemented
from helpers.flow import FILES, nxt, tak, units_of, write

from tak.core.util import read_json, write_json
from tak.phases.table import brief
from tak.source import moduletree


@pytest.fixture(autouse=True)
def _review_on(monkeypatch):
    import tak.run.config as mcfg
    monkeypatch.setitem(mcfg.DEFAULT_CONFIG["review"], "on", True)

REAL_EVAL = """pub fn eval_node(n: &Node, out: &mut f64) -> i32 {
    match n.kind {
        Kind::Num => { *out = n.value; OK }
        Kind::Neg => { let mut a = 0.0; let rc = eval_node(n.lhs(), &mut a); if rc != 0 { return rc; } *out = -a; OK }
        Kind::Bin => {
            let (mut a, mut b) = (0.0, 0.0);
            let rc = eval_node(n.lhs(), &mut a); if rc != 0 { return rc; }
            let rc = eval_node(n.rhs(), &mut b); if rc != 0 { return rc; }
            *out = match n.op { '+' => a + b, '-' => a - b, '*' => a * b,
                                '/' => { if b == 0.0 { return DIV_ZERO; } a / b } _ => *out };
            OK
        }
    }
}
"""


def sent_in(ws, a):
    """The dispatch phase of a workflow (the action's own "phase" is the run's)."""
    from tak.driver import dispatch
    return dispatch.load(ws, a["label"])["phase"]


def answer(ws, bid, functions):
    write_json(ws.tak / "review" / "draft" / f"{bid}.json", {"functions": functions})
    return tak("verify", "review", bid, "--ws", str(ws.root))


def done(ws, unit, **extra):
    from tak.testing.target import review
    b = next(b for b in review.batches(ws) if b["id"] == unit)
    return {c: {"verdict": "done", "target": f"{FILES[unit][0]}::{c.split('::')[1]}", **extra.get(c, {})}
            for c in b["functions"]}


def test_one_read_of_every_batch_then_the_tests_with_no_unit_sent_back(ws):
    """Every batch goes out in one dispatch; the answer is checked for its form; a hollow function sends nobody back:
    the run goes on to the tests."""
    implemented(ws)
    a = nxt(ws)
    assert ws.state["phase"] == "implement" and a["action"] == "workflow"
    us = units_of(a)
    assert sorted(u["id"] for u in us) == ["CLI", "Evaluator", "Lexer", "Parser"]
    assert {u["agent"] for u in us} == {"code-reviewer"}
    b = brief(ws, "review", "Evaluator")
    assert "`src/eval.c::eval_node`" in b and "draft/Evaluator.json" in b and "tak verify review Evaluator" in b
    assert "reviewed before" not in b and "another unit fixed" not in b
    # the answer is checked: every function, a target that exists, a reason, a short "done" explained
    ev = "src/eval.c::eval_node"
    tgt = f"{FILES['Evaluator'][0]}::eval_node"
    assert answer(ws, "Evaluator", {}) == 1
    assert any("no verdict" in e for e in ws.receipt("review", "Evaluator")["errors"])
    assert answer(ws, "Evaluator", {ev: {"verdict": "done", "target": f"{FILES['Evaluator'][0]}::evaluate"}}) == 1
    assert any("does not define `evaluate`" in e for e in ws.receipt("review", "Evaluator")["errors"])
    assert answer(ws, "Evaluator", {ev: {"verdict": "hollow", "target": tgt}}) == 1
    assert any("says why" in e for e in ws.receipt("review", "Evaluator")["errors"])
    assert answer(ws, "Evaluator", {ev: {"verdict": "done", "target": tgt}}) == 1        # 3 lines against 17
    assert any("short_ok" in e for e in ws.receipt("review", "Evaluator")["errors"])
    assert answer(ws, "Evaluator", {ev: {"verdict": "done", "target": tgt, "short_ok": "it does"}}) == 0  # trusted
    assert answer(ws, "Evaluator", {ev: {"verdict": "hollow", "target": tgt,
                                         "reason": "returns 0 for every node; computes nothing"}}) == 0
    assert read_json(ws.tak / "review" / "Evaluator.json")["functions"][ev]["verdict"] == "hollow"
    for u in ("Lexer", "Parser", "CLI"):
        assert answer(ws, u, done(ws, u)) == 0, ws.receipt("review", u)["errors"]
    nxt(ws)
    ws._state = None
    assert ws.state["phase"] == "tests"
    assert not (ws.tak / "receipts" / "rework").exists() and not (ws.tak / "attempts" / "rework").exists()
    from tak.testing.target import review
    t = review.totals(ws)
    assert t["functions"] == 8 and t["done"] == 7 and t["hollow"] == 1 and t["units_with_findings"] == 1
    assert "rework_tries" not in t


def test_the_report_lists_each_finding_with_its_case_its_change_and_the_masters_words(ws):
    """REPORT.md: the table per unit, each finding with what became of it (an acceptance case or a note only), whether
    the unit's files changed since the review, and the line the test loop's master wrote of it in its left.md."""
    from tak.phases.common import master
    implemented(ws)
    ev = "src/eval.c::eval_node"
    nxt(ws)
    assert answer(ws, "Evaluator", {ev: {"verdict": "missing", "reason": "no code evaluates a node"}}) == 0
    for u in ("Lexer", "Parser", "CLI"):
        nn = {"src/parser.c::node_free": {"verdict": "not_needed", "reason": "Drop frees the tree"}} if u == "Parser" else {}
        assert answer(ws, u, {**done(ws, u), **nn}) == 0
    nxt(ws)
    ws._state = None
    assert ws.state["phase"] == "tests"
    assert tak("report", "--ws", str(ws.root)) == 0
    rep = (ws.root / "REPORT.md").read_text()
    assert "## Review of translated functions" in rep and "once, before the test loop" in rep
    assert "| `Evaluator` | 1 | 0 | 0 | 1 | 0 | — |" in rep and "sent back" not in rep
    assert ("- `src/eval.c::eval_node` (Evaluator, missing): no code evaluates a node; a note only; unchanged since"
            in rep)
    assert "- `src/parser.c::node_free` (Parser): Drop frees the tree" in rep
    assert "| `Evaluator` |" in rep.split("## Translated size per unit")[1].split("##")[0]
    rl = read_json(ws.tak / "runlog.json")
    assert rl["review"]["missing"] == 1 and rl["review"]["units_with_findings"] == 1
    assert "Review of translated functions | 8 functions: 6 done, 0 hollow, 1 missing, 1 not needed" in rep
    # the test loop's master changed the unit's files and wrote a line of the finding
    write(ws, FILES["Evaluator"][0], REAL_EVAL)
    left = master.left_path(ws, "testfix")
    left.parent.mkdir(parents=True, exist_ok=True)
    left.write_text(f"- `{ev}`: written, it evaluates every node now\n")
    assert tak("report", "--ws", str(ws.root)) == 0
    rep = (ws.root / "REPORT.md").read_text()
    assert ("- `src/eval.c::eval_node` (Evaluator, missing): no code evaluates a node; a note only; changed since; "
            "the test loop's agent: written, it evaluates every node now") in rep


def test_review_batches_follow_the_leaf_budget_and_can_be_turned_off(ws):
    """A unit bigger than one agent reads well is reviewed in batches (the planner's leaf_token_budget); no
    function to judge (CodeWiki gave no kinds) or `review.on=false`: no review at all."""
    from tak.phases.build import reviewreport
    from tak.testing.target import review
    implemented(ws)
    configure(ws, leaf_token_budget=300)                   # tiny-c's graph counts each component at ~150-300 tokens
    ws._state = None
    tree = moduletree.tree(ws)
    parts = [b for b in review.batches(ws, tree) if b["unit"] == "Parser"]
    assert len(parts) > 1 and [b["id"] for b in parts] == [f"Parser.{k}" for k in range(1, len(parts) + 1)]
    assert sorted(c for b in parts for c in b["functions"]) == sorted(
        f"src/parser.c::{n}" for n in ("parse_expr", "expr", "term", "node_free"))        # each once
    assert all(len(b["functions"]) == 1 or sum(tree.component_tokens(c) for c in b["functions"]) <= 300
               for b in parts)
    # every function of a unit's files, not only the few CodeWiki's module tree lists (lua: 234 of 1,120)
    g = next((ws.source_docs / "temp" / "dependency_graphs").glob("*.json"))
    graph = read_json(g)
    graph["src/eval.c::eval_helper"] = {"component_type": "function", "start_line": 30, "source_code": "int x;"}
    write_json(g, graph)
    assert "src/eval.c::eval_helper" in next(b for b in review.batches(ws) if b["unit"] == "Evaluator")["functions"]
    # an older plan splits a node into units without `sources`: nothing says which unit wrote which function
    sc = read_json(ws.plan_json("Parser"))
    write_json(ws.plan_json("Parser"), {**{k: v for k, v in sc.items() if k != "owned_files"}, "units": [
        {"id": "Parser__a", "owned_files": [FILES["Parser"][0]]},
        {"id": "Parser__b", "owned_files": ["calc/src/frontend/parser_b.rs"]}]})
    assert not any(b["unit"].startswith("Parser") for b in review.batches(ws))
    assert review.left_out(ws) == ["Parser__a", "Parser__b"]
    assert "Not reviewed: `Parser__a`, `Parser__b`" in "\n".join(reviewreport.section(ws))
    write_json(ws.plan_json("Parser"), sc)
    configure(ws, review={"on": False})
    nxt(ws)
    ws._state = None
    assert ws.state["phase"] == "tests"


def test_only_tak_writes_a_checked_review_answer(ws):
    from conftest import ROOT
    guard = ROOT / "hooks" / "guard.py"

    def denied(rel):
        data = json.dumps({"tool_name": "Write", "tool_input": {"file_path": str(ws.tak / rel)}})
        return "deny" in subprocess.run([sys.executable, str(guard)], input=data, capture_output=True, text=True,
                                         check=False).stdout
    assert denied("review/Evaluator.json") and denied("receipts/review/Evaluator.json")
    assert not denied("review/draft/Evaluator.json")


def hollow_sent_back(ws):
    implemented(ws)
    ev, tgt = "src/eval.c::eval_node", f"{FILES['Evaluator'][0]}::eval_node"
    assert answer(ws, "Evaluator", {ev: {"verdict": "hollow", "target": tgt, "reason": "returns 0 for every node"}}) == 0
    for u in ("Lexer", "Parser", "CLI"):
        assert answer(ws, u, done(ws, u)) == 0
    nxt(ws)


def test_the_review_totals_of_a_repo_add_up_its_modules(ws):
    from tak.phases.build import reviewreport
    from tak.testing.target import review
    hollow_sent_back(ws)
    one = review.totals(ws)
    assert [m for m, _ in review.workspaces(ws)] == [""]
    assert one["functions"] == 8 and one["hollow"] == 1
    assert reviewreport.section(ws)[0] == "## Review of translated functions"


def test_a_finding_with_an_input_becomes_an_acceptance_unit(ws):
    """Each finding that names an input becomes an acceptance unit of the measure's master (no one is sent back
    first)."""
    from tak.testing.acceptance import checks
    from tak.testing.target import review
    implemented(ws)
    ev, tgt = "src/eval.c::eval_node", f"{FILES['Evaluator'][0]}::eval_node"
    hollow = {"verdict": "hollow", "target": tgt, "reason": "returns 0 for every node"}
    assert answer(ws, "Evaluator", {ev: hollow}) == 0
    assert review.case_findings(ws) == {}                      # no input named: nothing to run
    assert answer(ws, "Evaluator", {ev: {**hollow, "input": " 1/0 "}}) == 0
    cf = review.case_findings(ws)
    assert list(cf) == ["acc.review.Evaluator"] and cf["acc.review.Evaluator"][0]["input"] == "1/0"
    assert "input" in brief(ws, "review", "Evaluator") and "input the reviewer named: 1/0" in brief(ws, "tests", "acc.review.Evaluator")
    uid, notes = "acc.review.Evaluator", checks.api_notes_path(ws, "acc.review.Evaluator")
    assert "no case" in "".join(checks.review_case_problems(ws, uid, []))          # a case, or why not
    line = next(i for i, x in enumerate(FILES_SRC(ws, "src/eval.c"), 1) if "eval_node" in x)
    case = {"id": "div", "review": {"function": ev}, "from": [f"src/eval.c:{line}"]}
    assert checks.review_case_problems(ws, uid, [case]) == []
    assert any("review" in p for p in checks.review_case_problems(ws, uid, [{**case, "review": {"function": "x::y"}}]))
    assert any("from" in p for p in checks.review_case_problems(ws, uid, [{**case, "from": ["src/eval.c:1"]}]))
    write_json(notes, {ev: "needs a tree only the parser can build"})
    assert checks.review_case_problems(ws, uid, []) == []
    assert checks.review_case_problems(ws, "acc.review.Nobody", []) == ["unknown acceptance unit acc.review.Nobody"]
    # a unit the review found nothing on, or a review turned off: no unit
    assert answer(ws, "Evaluator", {ev: {"verdict": "done", "target": tgt, "short_ok": "it does"}}) == 0
    assert review.case_findings(ws) == {}


def FILES_SRC(ws, f):
    return (ws.source / f).read_text().splitlines()


# ----------------------------------------------------------------: the layer only forwards

SHIM = "int parse_expr(const char *s) { return call_core(\"parse_expr\", s); }\nint eval_node(int n) { return n * 2; }\n"
FFI = "pub fn call_core(name: &str) -> i64 { crate::frontend::parser::parse_expr(name) }\n"


def with_layer(ws, monkeypatch):
    """tiny-c implemented, a kept C suite calling it through a layer of two files (a C shim and a Rust entry) that
    ROOT's plan left to nobody, so the kit gave them to int.ROOT."""
    from tak.boundary import design
    from tak.phases.build.plancheck import give_layer_files
    implemented(ws)
    monkeypatch.setattr("tak.boundary.callers.callers", lambda w: [{"from": "the kept test suite tests/", "to": "root",
                                                     "kind": "c-abi", "kept_suite": "tests/", "surface": []}])
    write_json(design.answer_path(ws), {"groups": [{"callers": ["the kept test suite tests/"], "way": "subprocess",
                                                    "layer_files": ["layer/shim.c", "calc/src/ffi.rs"]}]})
    write(ws, "layer/shim.c", SHIM)
    write(ws, "calc/src/ffi.rs", FFI)
    assert give_layer_files(ws) == ["calc/src/ffi.rs", "layer/shim.c"]
    return ws


def test_the_layer_is_a_batch_of_its_owner_and_each_item_forwards_or_works(ws, monkeypatch):
    """Review compatibility-layer items to ensure they forward work to the target implementation."""
    from tak.phases.build import designreport
    from tak.testing.target import review
    with_layer(ws, monkeypatch)
    b = next(b for b in review.batches(ws) if b.get("layer"))
    assert b == {"id": "layer.int.ROOT", "unit": "int.ROOT", "functions": ["calc/src/ffi.rs", "layer/shim.c"],
                 "layer": True}
    assert "does the layer only forward" in brief(ws, "review", b["id"])
    fwd = {"verdict": "forwards", "target": "calc/src/frontend/parser.rs::parse_expr"}
    assert answer(ws, b["id"], {"layer/shim.c::parse_expr": {"verdict": "forwards", "target": "calc/src/ffi.rs::call_core"}}) == 1
    errs = ws.receipt("review", b["id"])["errors"]
    assert any("calc/src/ffi.rs: no item of it is judged" in e for e in errs)            # each file has an item
    assert any("not a code file of the target" in e for e in errs)                       # a forward goes to the core
    assert answer(ws, b["id"], {"layer/shim.c::parse_expr": fwd, "layer/shim.c::eval_node": {"verdict": "works"},
                                "calc/src/ffi.rs::nope": fwd}) == 1
    errs = ws.receipt("review", b["id"])["errors"]
    assert any("works verdict says why" in e for e in errs) and any("`nope` is not a word" in e for e in errs)
    assert answer(ws, b["id"], {"layer/shim.c::parse_expr": fwd, "calc/src/ffi.rs::call_core": fwd,
                                "layer/shim.c::eval_node": {"verdict": "works",
                                                            "reason": "it computes the value itself"}}) == 0
    r = ws.receipt("review", b["id"])
    assert r["counts"] == {"forwards": 2, "works": 1}
    assert [f["function"] for f in review.findings(ws, "int.ROOT")] == ["layer/shim.c::eval_node"]
    n = designreport.layer_size(ws)
    assert n["files"] == 2 and 0 < n["words"] < n["code_words"]
    line = next(x for x in designreport.report_lines(ws) if "the repo" in x)
    assert "layer: 2 files" in line and "2 items forward, 1 do work the new code should" in line


def test_no_layer_file_no_layer_batch(ws):
    from tak.testing.target import review
    implemented(ws)
    assert not [b for b in review.batches(ws) if b.get("layer")]
