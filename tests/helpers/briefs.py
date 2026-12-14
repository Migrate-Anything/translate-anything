"""What no brief may say any more: a sentence that forces the answer to match a draft of
the kit's rules, the word "binding" for the kit's rules, "do exactly what the brief asks". And the fake runs several
test files build to read the briefs of the plan, the code and its fixes (the decisions workspace, tiny-c implemented)."""
from __future__ import annotations

from conftest import FIX, make_ws

from helpers.acceptance import plan_calc
from helpers.flow import FILES, write
from tak.core.util import read_json, write_json
from tak.source import moduletree

MOLD = ("of the draft once", "every case of the draft", "must list every symbol from the inventory",
        "binding rule", "(binding", "rules (binding)", "Do exactly", "`tak verify analyze` checks it",
        "answer every case of a draft", "is binding",
        "Fix those entries", "a wrong answer\n     comes back to you", "a file it does compile comes back to you",
        "never single files", "you only choose the groups",
        "children_modules MUST cover", "_with_options", "each must be at most", "exactly as the brief specifies")


def assert_no_mold(text: str, where: str = "") -> None:
    bad = [m for m in MOLD if m in text]
    assert not bad, f"{where}: the brief still says {bad}"


# ---------------------------------------------------------------- tiny-c with a spec and ROOT's decisions
SPEC = ("# The run's spec\n\nThe calculator reads expressions.\n\nIt allocates through the caller's allocator: every\n"
        "buffer comes from the functions the caller gives.\n\nNumbers are doubles.\n")
TEXT = {"id": "text", "answer": "Input stays bytes everywhere: the lexer reads chars and never checks UTF-8.",
        "source": ["src/lexer.c:1-3"], "spec": ["SPEC.md:3"]}
ALLOC = {"id": "alloc", "answer": "The engine never calls the caller's allocator; Rust's Vec allocates everything.",
         "absent": "searched for allocator structs and malloc hooks", "spec_silent": "searched for allocator"}


def dec_ws(tmp_path):
    """tiny-c with a spec, on the fake pair whose profile has the questions `text` and `alloc`."""
    (tmp_path / "spec.md").write_text(SPEC)
    return make_ws(tmp_path, pair="fake-dec-rust", sets=("max_attempts=2",),
                   args=("--spec", str(tmp_path / "spec.md")))


def root_sidecar(ws, **extra):
    sc = read_json(ws.plan_json("ROOT"))
    sc.update(extra)
    write_json(ws.plan_json("ROOT"), sc)


def used(ws, node, ids):
    sc = read_json(ws.plan_json(node))
    sc["decisions_used"] = ids
    write_json(ws.plan_json(node), sc)


def plan_errors(ws, node):
    from tak.phases.build.verify import verify_plan
    return verify_plan(ws, node)["errors"]


def planned(ws):
    """tiny-c planned with ROOT's decisions answered; Lexer relies on `text`, Evaluator on `alloc`."""
    plan_calc(ws)
    root_sidecar(ws, decisions=[TEXT, ALLOC])
    for n, ids in {"Lexer": ["text"], "Parser": [], "Evaluator": ["alloc"], "CLI": []}.items():
        used(ws, n, ids)
    for n in moduletree.tree(ws).nodes:
        assert plan_errors(ws, n) == [], n
    return ws


# ---------------------------------------------------------------- tiny-c at the end of implement
EVAL_C = (FIX / "tiny-c" / "src" / "eval.c").read_text()
# the Rust each unit wrote: Evaluator's is hollow (the source switches on the node kind and computes a value)
CODE = {
    "Lexer": "pub fn lexer_init(s: &str) -> usize { s.len() }\npub fn lexer_next(p: usize) -> usize { p + 1 }\n",
    "Parser": ("pub fn parse_expr(s: &str) -> i64 { expr(s) }\npub fn expr(s: &str) -> i64 { term(s) }\n"
               "pub fn term(s: &str) -> i64 { s.parse().unwrap_or(0) }\npub fn node_free() {}\n"),
    "Evaluator": "pub fn eval_node(_n: &Node, _out: &mut f64) -> i32 {\n    0\n}\n",
    "CLI": "pub fn main() { println!(\"{}\", 1); }\n",
}


def implemented(ws, plan=True):
    """tiny-c planned and implemented (no stubs, builds), CodeWiki's graph with its kinds, at the end of implement."""
    from tak.phases.build.verify import verify_plan
    if plan:
        plan_calc(ws)
    for n in moduletree.tree(ws).nodes:
        assert verify_plan(ws, n)["ok"], n
    g = next((ws.source_docs / "temp" / "dependency_graphs").glob("*.json"))
    graph = read_json(g)
    for cid, info in graph.items():
        info["component_type"] = "struct" if cid.endswith(("::Token", "::Node")) else "function"
    graph["src/eval.c::eval_node"]["source_code"] = EVAL_C.split("\n", 2)[2]
    write_json(g, graph)
    for n, code in CODE.items():
        write(ws, FILES[n][0], code)
    from tak.units.plan import build_units
    for u in build_units(ws, moduletree.tree(ws)):
        ws.write_receipt("scaffold", u.id, True, {})
        ws.write_receipt("implement", u.id, True, {})
    ws.write_receipt("scaffold", "gate", True, {})
    ws.set_phase("implement")
    return ws


# ---------------------------------------------------------------- tiny-c as big as a real run where a brief grows
LAYER = "calc/src/capi.rs"
SUITE = "the kept test suite tests/"
MORE = [{"id": f"d{i}", "answer": f"Decision {i} of the whole program: " + "the engine keeps one way for it. " * 17,
         "source": ["src/lexer.c:1-3"], "spec_silent": "searched for it"} for i in range(3, 9)]
NOTES = "The layer hands values across and holds no logic of its own. " * 16


def size_run(tmp_path, monkeypatch):
    """tiny-c implemented, made to look like a real run where it matters for a brief's size: eight program-wide
    decisions of about 600 characters (real runs: a block of 7 to 10 KB), a boundary-designer's answer with two
    groups, notes and layer files (real runs: 2.5 KB), and three findings of the code review."""
    import tak.run.config as mcfg
    from tak.boundary import design
    monkeypatch.setitem(mcfg.DEFAULT_CONFIG["review"], "on", True)
    ws = planned(dec_ws(tmp_path))
    root_sidecar(ws, decisions=[TEXT, ALLOC, *MORE])
    for n, ids in {"Lexer": ["text", "d3"], "Parser": ["d4", "d5"], "Evaluator": ["alloc", "d6"], "CLI": []}.items():
        used(ws, n, ids)
    write_json(design.answer_path(ws), {"groups": [
        {"callers": [SUITE], "way": "c-abi", "layer_files": [LAYER], "notes": NOTES},
        {"callers": ["cli"], "way": "none", "why": "it runs the program as a user does"}]})
    implemented(ws, plan=False)
    from tak.testing.target import review
    for b in review.batches(ws):        # the code review found three functions that do not do the work
        if b["unit"] == "Evaluator":
            ws.write_receipt("review", b["id"], True, {"checked_with": "x", "counts": {"hollow": 3}, "findings": [
                {"function": f"src/eval.c::f{i}", "verdict": "hollow", "target": "calc/src/eval.rs::eval_node",
                 "reason": "returns 0 for every node; the source computes the value of each operator " * 2}
                for i in range(3)]})
    return ws
