"""Grammar files: a bison or re2c file with C code in its rules is code to
migrate; the plan node of its folder lists where its Rust grammar goes and with which tool of the target (of the
same kind as the old one). tak compares no grammar: the target's build and the run's tests measure it."""

import json

from conftest import analysis

from tak.cli import main
from tak.phases.table import brief
from tak.run import srclock
from tak.source import analyze, moduletree
from tak.units import grammar

YACC_C = r"""%{
#include "eval.h"
static int depth;   /* { not an action } */
%}
%code requires { typedef int value; }
%define api.pure full
%token <num> NUM "number"
%token END 0 "end of file"
%token '\''
%left '+' '-'
%precedence NEG
%expect 0
%%
expr: expr[l] '+' expr[r] { $$ = $l + $r; }
    | expr '-' expr { if ($1 > 0) { $$ = $1 - $3; } else { $$ = 0; } }
    | '-' expr %prec NEG { $$ = -$2; }
    | NUM { $$ = $1; }
    | quote
    ;
quote: '\'' expr '\'' { $$ = $2; } ;
%%
int yyerror(const char *s) { return 0; }
"""

YACC_RUST = r"""%start expr
%token NUM END
%token "'"
%left '+' '-'
%nonassoc NEG
%expect 0
%%
expr -> Result<ast::Expr, ()>:
      expr '+' expr { Ok(ast::add($1?, $3?)) }
    | expr '-' expr { let a: &'static str = "}"; Ok(ast::sub($1?, $3?)) }
    | '-' expr %prec NEG { Ok(ast::neg($2?)) }
    | 'NUM' { Ok(ast::num($lexer.span_str($1.map_err(|_| ())?.span()))) }
    | quote { $1 }
    ;
quote -> Result<ast::Expr, ()>: "'" expr "'" { $2 } ;
%%
use crate::ast;
"""

def test_a_grammar_file_is_a_unit_s_source_and_its_tool_is_advice(ws):
    """Plan grammar files as ordinary source files, treating unsupported tools and missing suggested entries as advice."""
    from helpers.acceptance import plan_calc
    from helpers.flow import FILES, plan

    from tak.phases.build.verify import verify_plan
    from tak.units.plan import node_sources
    srclock.unlock(ws)
    (ws.source / "src" / "calc.y").write_text(YACC_C)
    main(["analyze", "facts", "--ws", str(ws.root)])
    analysis(ws, [{"path": "src/", "role": "migrate"}, {"path": "tests/", "role": "test"},
                  {"path": "Makefile", "role": "build"},
                  {"path": "src/calc.y", "role": "migrate", "generator": "bison"}])
    assert grammar.grammar_files(ws) == {"src/calc.y": "bison"}
    plan_calc(ws)
    tree = moduletree.tree(ws)
    node = grammar.node_of(tree, "src/calc.y")
    assert node in FILES and grammar.of_node(ws, tree, node) == {"src/calc.y": "bison"}
    b = brief(ws, "plan", node)
    assert "### Grammar files" in b and "`src/calc.y`: the old build runs bison on it" in b
    assert "grammar.tools" in b and '"grmtools",' in b and '"lalrpop"' in b                  # a hint now
    assert "src/calc.y" in node_sources(ws, tree, "ROOT")      # no unit names it yet: ROOT's own code
    own = sorted(node_sources(ws, tree, node))
    owned = [*FILES[node], "calc/src/calc.y"]
    entry = {"source": "src/calc.y", "target": "calc/src/calc.y", "tool": "grmtools"}
    plan(ws, node, {"target_module": FILES[node][0], "owned_files": owned, "grammars": [entry]})
    assert any(e.startswith("[grammar.plan_shape]") and "in no unit's \"sources\"" in e
               for e in verify_plan(ws, node)["errors"])         # the leaf's own code does not hold it
    split = {"target_module": FILES[node][0],
             "units": [{"id": f"{node}__p", "sources": [*own, "src/calc.y"], "owned_files": owned}]}

    def checked(sc):
        plan(ws, node, sc)
        r = verify_plan(ws, node)
        assert not any("grammar" in e for e in r["errors"]), r["errors"]
        return {x["check"]: x["text"] for x in r.get("lint") or [] if x["check"].startswith("grammar.")}
    assert list(checked(split)) == ["grammar.entry"]                   # taken with no entry: the tests measure it
    assert "lalrpop instead of grmtools with no \"reason\"" in checked({**split, "grammars": [{**entry, "tool": "lalrpop"}]})[
        "grammar.tool"]
    assert checked({**split, "grammars": [entry]}) == {}
    assert "kind of bison (['grmtools', 'lalrpop']; lr)" in checked({**split, "grammars": [{**entry, "tool": "re2c"}]})["grammar.tool"]
    assert "not on the target's grammar_tools" in checked({**split, "grammars": [{**entry, "tool": "hand-written"}]})[
        "grammar.tool"]                                                  # no card: the implementer's choice
    plan(ws, node, {**split, "grammars": [entry]})
    other = next(n for n in FILES if n != node)
    plan(ws, other, {"target_module": FILES[other][0], "owned_files": FILES[other],
                     "grammars": [{"source": "src/calc.y", "target": FILES[other][0], "tool": "grmtools"}]})
    assert any(e.startswith("[grammar.plan_shape]") and "in no unit's" in e for e in verify_plan(ws, other)["errors"])
    (ws.target / "calc" / "src").mkdir(parents=True, exist_ok=True)
    (ws.target / "calc" / "src" / "calc.y").write_text(YACC_RUST)
    assert json.loads(analyze.base.facts_path(ws).read_text())["embedded_inputs"][0]["path"] == "src/calc.y"


def test_a_grammar_file_of_a_tool_with_no_card_is_the_implementer_s(ws):
    """flex has no card: the plan takes the file with no entry (or a tool of its choice), the implementer's brief
    says to choose how the target makes the parser, and with an entry it says the plan's tool; no check of the
    implement step reads the grammar (the tests measure it)."""
    from helpers.acceptance import plan_calc
    from helpers.flow import FILES, plan

    from tak.core import checks_table
    from tak.phases.build.verify import verify_plan
    from tak.units.plan import load_sidecar, node_sources
    srclock.unlock(ws)
    (ws.source / "src" / "scan.l").write_text("%%\n[0-9]+ { return NUM; }\n%%\n")
    main(["analyze", "facts", "--ws", str(ws.root)])
    analysis(ws, [{"path": "src/", "role": "migrate"}, {"path": "tests/", "role": "test"},
                  {"path": "Makefile", "role": "build"},
                  {"path": "src/scan.l", "role": "migrate", "generator": "flex", "lang": "c"}])
    assert grammar.grammar_files(ws) == {"src/scan.l": "flex"}
    plan_calc(ws)
    tree = moduletree.tree(ws)
    node = grammar.node_of(tree, "src/scan.l")
    own = sorted(node_sources(ws, tree, node))
    owned = [*FILES[node], "calc/src/scan.rs"]
    unit = {"id": f"{node}__s", "sources": [*own, "src/scan.l"], "owned_files": owned}
    plan(ws, node, {"target_module": FILES[node][0], "units": [unit]})
    r = verify_plan(ws, node)
    assert not any("grammar" in e for e in r["errors"]) and "grammar.entry" in [x["check"] for x in r["lint"]]
    s = grammar.brief_section(ws, load_sidecar(ws, node), owned, unit["sources"])
    assert "`src/scan.l` (the old build runs flex on it)" in s and "or code written by hand" in s
    plan(ws, node, {"target_module": FILES[node][0], "units": [unit],
                    "grammars": [{"source": "src/scan.l", "target": "calc/src/scan.rs", "tool": "hand-written"}]})
    s = grammar.brief_section(ws, load_sidecar(ws, node), owned, unit["sources"])
    assert "- `calc/src/scan.rs` (hand-written) from `" in s and "the run's tests measure it" in s
    assert "or code written by hand" not in s and "map" not in s
    assert not [c for c in checks_table.CHECKS.values() if c.id.startswith("grammar.") and c.phase == "implement"]


def test_a_plan_may_not_write_a_file_the_delivery_contract_deletes(ws):
    """Warn when the delivery contract would delete a planned grammar file."""
    from helpers.acceptance import plan_calc
    from helpers.flow import FILES, plan

    from tak.phases.build.verify import verify_plan
    from tak.run import delivercontract
    srclock.unlock(ws)
    (ws.source / "src" / "calc.y").write_text(YACC_C)
    main(["analyze", "facts", "--ws", str(ws.root)])
    analysis(ws, [{"path": "src/", "role": "migrate"}, {"path": "tests/", "role": "test"},
                  {"path": "Makefile", "role": "build"},
                  {"path": "src/calc.y", "role": "migrate", "generator": "bison"}])
    plan_calc(ws)
    node = grammar.node_of(moduletree.tree(ws), "src/calc.y")
    sc = {"target_module": FILES[node][0], "owned_files": [*FILES[node], "calc/src/calc.y"],
          "grammars": [{"source": "src/calc.y", "target": "calc/src/calc.y", "tool": "grmtools"}]}
    plan(ws, node, sc)

    def said():
        rc = verify_plan(ws, node)
        assert not any("delivery contract" in e for e in rc["errors"])
        return [x["text"] for x in rc.get("lint") or [] if x["check"] == "plan.delivery"]
    assert said() == []                                                                     # no contract
    delivercontract.contract_path(ws).parent.mkdir(parents=True, exist_ok=True)
    delivercontract.contract_path(ws).write_text('[deliver]\ndelete = ["*.c", "*.y"]\n'
                                         '[[deliver.build]]\nname = "b"\ncommands = ["make"]\n')
    (err,) = said()
    assert err.startswith("[plan.delivery] 1 files of this plan match a `delete` pattern") and "`calc/src/calc.y` (*.y)" in err
    delivercontract.contract_path(ws).write_text('[deliver]\ndelete = ["*.c", "*.y"]\nkeep = ["calc/src/calc.y"]\n'
                                         '[[deliver.build]]\nname = "b"\ncommands = ["make"]\n')
    assert said() == []                                                                     # keep wins
    assert delivercontract.deleted(ws, ["calc/src/lib.rs", "x/y.c"]) == [("x/y.c", "*.c")]


def test_a_made_file_kept_in_git_is_planned_as_code_with_no_generator(ws):
    """cmark: the old build compiles src/scanners.c from git; the plan translates it as code, its input file
    showing the logic, with no grammar and no tool in the target's build."""
    from helpers.acceptance import plan_calc
    srclock.unlock(ws)
    (ws.source / "src" / "calc.y").write_text(YACC_C)
    (ws.source / "src" / "calc.c").write_text("/* A Bison parser */\nint calc_parse(void) { return 0; }\n")
    main(["analyze", "facts", "--ws", str(ws.root)])
    analysis(ws, [{"path": "src/", "role": "migrate"}, {"path": "tests/", "role": "test"},
                  {"path": "Makefile", "role": "build"}, {"path": "src/calc.y", "role": "material"}])
    assert grammar.grammar_files(ws) == {} and grammar.committed(ws) == {"src/calc.c": ("src/calc.y", "bison")}
    plan_calc(ws)
    node = grammar.node_of(moduletree.tree(ws), "src/calc.c")
    b = brief(ws, "plan", node)
    assert "### Generated code kept in git" in b and "- `src/calc.c`: bison made it from `src/calc.y`" in b
    assert "### Grammar files" not in b
