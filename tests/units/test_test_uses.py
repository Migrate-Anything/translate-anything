"""The words of the source tests' code (tak/units/testuse.py), in a language that calls the code by name: what a kept
suite calls (kept_callers). The plan no longer answers a draft of them: an old sidecar's
"not_used" and "used" are read as nothing."""

import json

import pytest
from helpers.analyze import answer, drafts, fresh

from tak.core.util import read_json, write_json
from tak.phases.build.verify import verify_plan
from tak.phases.table import brief
from tak.run import srclock
from tak.units import testuse

TEST_C = """#include <assert.h>
#include <stdio.h>
#include "../src/parser.h"
#include "../src/eval.h"

/* term is a helper of the parser: never called here */
static double run(const char *s) {
    int e; double v; int expr = 0;
    Node *n = parse_expr(s, &e);
    assert(n);
    if (expr) puts("lexer_init");
    _eval_trace(n);
    assert(eval_node(n, &v) == EVAL_OK);
    node_free(n);
    return v;
}

int main(void) { assert(run("1+2*3") == 7.0); puts("ok"); return 0; }
"""
LUA = "-- a script the interpreter runs\nlexer_next()\n"


def line(text: str, needle: str, f: str = "tests/test_eval.c") -> str:
    return f"{f}:{next(i for i, x in enumerate(text.splitlines(), 1) if needle in x)}"


@pytest.fixture
def tws(ws):
    """tiny-c with a test whose comment names `term`, whose local variable is `expr`, which names `lexer_init` only
    in a string and calls `_eval_trace`; a Lua script naming `lexer_next`; CodeWiki's graph with a component `if`
    (a parse slip) and a test component that calls `Token`."""
    w = fresh(ws)
    srclock.unlock(w)
    (w.source / "tests" / "test_eval.c").write_text(TEST_C)
    (w.source / "tests" / "run.lua").write_text(LUA)
    with open(w.source / "src" / "eval.c", "a") as fh:
        fh.write("void _eval_trace(const Node *n) { (void)n; }\n")
    g = next((w.source_docs / "temp" / "dependency_graphs").glob("*.json"))
    d = read_json(g)
    d["src/eval.c::_eval_trace"] = {"depends_on": [], "source_code": "void _eval_trace(const Node *n) { (void)n; }"}
    d["src/eval.c::if"] = {"depends_on": [], "source_code": "if (x) {}"}
    d["tests/test_eval.c::run"] = {"depends_on": ["src/lexer.h::Token"], "start_line": 7, "end_line": 16}
    write_json(g, d)
    assert answer(w) == 0
    from helpers.acceptance import plan_calc
    plan_calc(w)
    testuse._OCC.clear()
    return w


def errors(w, node):
    return w.receipt("plan", node)["errors"]


def setp(w, node, **kw):
    sc = json.loads(w.plan_json(node).read_text())
    sc.update(kw)
    for k in [k for k, v in kw.items() if v is None]:
        del sc[k]
    write_json(w.plan_json(node), sc)
    return sc


def test_the_words_are_the_tests_code_in_a_language_that_names_the_code(tws):
    occ = testuse.occurrences(tws)
    # a name only in a comment or a string is no use; a local variable and a `_name` are words of the code
    assert {"expr", "parse_expr", "node_free", "_eval_trace", "eval_node"} <= set(occ)
    assert "term" not in occ and "lexer_init" not in occ
    assert "lexer_next" not in occ                      # a Lua script names no C function
    assert occ["expr"]["at"] == [line(TEST_C, "int expr"), line(TEST_C, "if (expr)")]
    assert occ["expr"]["files"] == {"tests/test_eval.c"}
    # a reserved word is never a name (CodeWiki read `if` as a function); a member may take one
    assert testuse.keyword(tws, "src/eval.c", "if") and not testuse.keyword(tws, "src/eval.c", "Map.if")


def test_a_language_that_calls_through_a_boundary_names_the_code(tws, monkeypatch):
    """A C++ test calls C code by its names (a boundary's caller_langs hold both); a Lua script never does."""
    from tak.profiles import cards
    srclock.unlock(tws)
    (tws.source / "tests" / "wrap.cpp").write_text("#include \"../src/lexer.h\"\nvoid f(Lexer *l) { lexer_next(l); }\n")
    from tak.source.analyze import base
    base._CACHE.clear()                     # a file added after the analysis: the roles' cache is read again
    testuse._OCC.clear()
    assert "lexer_next" not in testuse.occurrences(tws)      # c-abi: C callers only
    real = cards.load_boundary

    def both(kind):
        b = real(kind)
        monkeypatch.setattr(b, "caller_langs", ["c", "cpp"], raising=False)
        return b
    monkeypatch.setattr(cards, "load_boundary", both)
    testuse._OCC.clear()
    assert testuse.occurrences(tws)["lexer_next"]["at"] == ["tests/wrap.cpp:2"]


def test_a_test_in_a_language_with_no_comment_style_names_nothing(tws, monkeypatch):
    """Read no test names without lexical rules; with those rules, exclude comments and strings."""
    from tak.core import lexical
    from tak.source.analyze import names
    assert "expr" in testuse.occurrences(tws) and "term" not in testuse.occurrences(tws)
    monkeypatch.setitem(names.name_rules(tws)["rules"]["c"], "lexical", lexical.NONE)
    testuse._OCC.clear()
    assert testuse.occurrences(tws) == {}


def test_the_plan_answers_no_draft_of_the_tests_words(tws):
    """The brief lists no draft of names and asks for no "not_used" or "used"; a sidecar written before still holding
    them verifies as if they were not there, and REPORT lists only what the plan leaves out on purpose."""
    b = brief(tws, "plan", "Parser")
    assert '"not_used"' not in b and '"used"' not in b and "plan.test_names" not in b and '"dropped"' in b
    f = json.loads(tws.plan_json("Parser").read_text())["owned_files"][0]
    api = [{"source": n, "target": n, "file": f} for n in ("Node", "parse_expr", "node_free")]
    setp(tws, "Parser", api=api, not_used=["expr"], used={"nope": "tests/test_eval.c:1"})
    assert verify_plan(tws, "Parser")["ok"], errors(tws, "Parser")
    assert drafts(tws, "plan.not_used", "plan", "Parser") == drafts(tws, "plan.used", "plan", "Parser") == ""
    setp(tws, "Evaluator", dropped={"_eval_trace": "a debug hook the target leaves out: it prints nothing"})
    assert verify_plan(tws, "Evaluator")["ok"], errors(tws, "Evaluator")
    from tak.cli.report.reportmd import write_report
    rep = write_report(tws)
    assert "Words of the source tests" not in rep and "`_eval_trace` (Evaluator): a debug hook" in rep
