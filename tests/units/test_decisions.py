"""Program-wide decisions (tak/units/decisions.py): ROOT writes the program's decisions once (the source
language's questions are a hint), with the lines of the source and the spec they rest on; a reviewer reads them before
the plans below ROOT; every brief that writes code shows them word for word."""

import pytest
from conftest import configure
from helpers.acceptance import guard_says, plan_calc
from helpers.briefs import ALLOC, TEXT, dec_ws, planned, root_sidecar, used
from helpers.briefs import plan_errors as errors
from helpers.flow import nxt, tak, units_of

from tak.core.util import write_json
from tak.phases.table import brief
from tak.source import moduletree


@pytest.fixture
def dws(tmp_path):
    return dec_ws(tmp_path)


def lint(ws, node):
    from tak.phases.build.verify import verify_plan
    return "\n".join(x["text"] for x in verify_plan(ws, node).get("lint") or [])


def test_root_writes_its_decisions_with_the_lines_they_rest_on(dws):
    """What the briefs and the reviewer read is checked (a list of entries, each a new id with an answer, lines that
    are there); a short answer, no lines, the spec not looked at are advice. The profile's questions are a hint of
    the brief, and no decision at all is no advice either (neither was seen in 79 runs)."""
    ws = dws
    plan_calc(ws)
    root_sidecar(ws)
    assert errors(ws, "ROOT") == []
    assert "decisions." not in lint(ws, "ROOT")
    root_sidecar(ws, decisions=[{"id": "text", "answer": "bytes", "source": ["src/lexer.c:9999", "lexer.c"]}])
    errs = errors(ws, "ROOT")
    assert any(e.startswith("[decisions.shape] decisions[text].source: src/lexer.c:9999: lexer.c has") for e in errs)
    assert "[decisions.shape] decisions[text].source: 'lexer.c' is not <file>:<line> (or <file>:<first>-<last>)" in errs
    lt = lint(ws, "ROOT")
    assert '[decisions.form] decisions[text]: "answer" is a few words' in lt
    assert "this run has a spec" in lt and "spec_silent" in lt                          # the spec is read too
    assert "decisions.answered" not in lt and "no decision on alloc" not in lt
    root_sidecar(ws, decisions=[TEXT, {**TEXT, "answer": ""}])
    assert errors(ws, "ROOT") == ["[decisions.shape] decisions[text]: answered twice (one entry per id)",
                                  '[decisions.shape] decisions[text]: "answer" says what the whole program does']
    root_sidecar(ws, decisions=[TEXT, {**ALLOC, "spec": ["SPEC.md:99"], "spec_silent": ""}])
    assert errors(ws, "ROOT") == ["[decisions.shape] decisions[alloc].spec: SPEC.md:99: SPEC.md has 8 lines"]
    root_sidecar(ws, decisions=[TEXT, ALLOC])
    assert errors(ws, "ROOT") == [] and lint(ws, "ROOT") == ""
    # a node with code says which decisions it relies on; a node with only wiring need not. Advice since:
    # without the list each of its units reads every decision in full
    assert errors(ws, "Lexer") == []
    assert ('[decisions.used] "decisions_used": list the ids of ROOT\'s program-wide decisions this node\'s code '
            "relies on (alloc, text; [] when none)") in lint(ws, "Lexer")
    used(ws, "Lexer", ["text", "unicode"])
    assert errors(ws, "Lexer") == []
    assert 'decisions_used: "unicode" is not one of ROOT\'s decisions (alloc, text)' in lint(ws, "Lexer")
    used(ws, "Lexer", ["text"])
    assert errors(ws, "Lexer") == [] and errors(ws, "Expression_Frontend") == []
    assert "decisions.used" not in lint(ws, "Lexer")


def test_a_profile_with_no_questions_still_has_roots_decisions_and_their_review(ws):
    """Require program-wide decision review even when the source profile offers no decision hints."""
    from tak.units import decisions
    root = str(ws.root)
    assert decisions.questions(ws) == [] and decisions.active(ws)
    configure(ws, acceptance={"kind": "off"})
    assert "deps scan" in nxt(ws)["cmd"] and tak("deps", "scan", "--ws", root) == 0
    assert [u["id"] for u in units_of(nxt(ws))] == ["ROOT"]
    b = brief(ws, "plan", "ROOT")
    assert '"decisions": the choices the whole program makes once' in b and "decisions.questions" not in b
    plan_calc(ws)
    for n in moduletree.tree(ws).nodes:
        assert errors(ws, n) == [], n
    assert "decisions." not in lint(ws, "ROOT")
    errs_ = {"id": "errors", "answer": "Every failure returns an error value up to main, which prints it and exits 1.",
             "source": ["src/main.c:1"]}
    root_sidecar(ws, decisions=[errs_])
    for n in moduletree.tree(ws).nodes:
        ws.receipt_path("plan", n).unlink(missing_ok=True)
    assert tak("verify", "plan", "ROOT", "--ws", root) == 0 and lint(ws, "ROOT") == ""
    assert [(u["id"], u["agent"]) for u in units_of(nxt(ws))] == [("decisions.review", "decision-reviewer")]
    assert errs_["answer"] in brief(ws, "decide", "decisions.review")


def test_every_brief_that_writes_or_fixes_code_shows_roots_decisions_word_for_word(dws):
    ws = planned(dws)
    b = brief(ws, "plan", "ROOT")
    assert '"decisions": the choices the whole program makes once' in b and "### `decisions.questions`" in b
    assert "`alloc`: Can a caller give its own allocator?" in b                    # the profile's, as a hint
    assert "The language: A struct of malloc/free pointers." in b and '"spec": ["SPEC.md:<line>", ...]' in b
    assert "fake-dec-rust/RULES.md" in b
    head = "## Program-wide decisions (ROOT's plan; every unit follows them)"
    b = brief(ws, "plan", "Lexer")                    # the planner chooses what its node relies on: all, in full
    assert head in b and TEXT["answer"] in b and ALLOC["answer"] in b
    # the units that write or fix the code: the ones Lexer lists (`text`) word for word, the other one in a line
    # (its id and question) with where it is in full (the whole list was 7 to 10 KB of each such brief)
    b = brief(ws, "implement", "Lexer")
    assert head in b and TEXT["answer"] in b and ALLOC["answer"] not in b
    assert "- `alloc`: Can a caller give its own allocator?" in b
    assert f"key `decisions` of `{ws.plan_json('ROOT')}`" in b
    assert "say where and why in your result" in b and "tak wrong" not in b         # no report is taken
    assert '"decisions_used": [<ids of ROOT' in brief(ws, "plan", "Lexer")


def test_the_reviewer_sends_a_wrong_decision_back_to_root_before_the_plans_below(dws):
    ws = dws
    root = str(ws.root)
    configure(ws, acceptance={"kind": "off"})
    a = nxt(ws)
    assert "deps scan" in a["cmd"] and tak("deps", "scan", "--ws", root) == 0
    a = nxt(ws)
    assert [u["id"] for u in units_of(a)] == ["ROOT"]
    planned(ws)                                     # every plan written at once: the children must still wait
    for n in moduletree.tree(ws).nodes:
        ws.receipt_path("plan", n).unlink(missing_ok=True)
    tak("verify", "plan", "ROOT", "--ws", root)
    a = nxt(ws)
    assert [(u["id"], u["agent"]) for u in units_of(a)] == [("decisions.review", "decision-reviewer")]
    b = brief(ws, "decide", "decisions.review")
    assert ALLOC["answer"] in b and "spec_silent: searched for allocator" in b and "Question: Can a caller" in b
    draft = ws.tak / "decisions" / "draft" / "review.json"
    write_json(draft, {"decisions": {"text": {"verdict": "ok"}, "alloc": {"verdict": "conflict", "why": "x"}}})
    assert tak("verify", "decide", "decisions.review", "--ws", root) == 1
    assert ws.receipt("decide", "decisions.review")["errors"] == [
        'alloc: a conflict needs "why": what the decision gets wrong, against which lines',
        'alloc: a conflict needs "evidence": ["<file>:<line>", ...] of the source or the spec']
    why = "the spec says every buffer comes from the caller's functions"
    write_json(draft, {"decisions": {"text": {"verdict": "ok"},
                                     "alloc": {"verdict": "conflict", "why": why, "evidence": ["SPEC.md:5-6"]}}})
    assert tak("verify", "decide", "decisions.review", "--ws", root) == 0
    assert guard_says(ws, ws.tak / "decisions" / "review.json") == "deny"      # tak keeps the checked answer
    assert guard_says(ws, draft) == "allow"
    a = nxt(ws)                                     # back to ROOT's planner, with the reviewer's words
    assert [(u["id"], u["agent"]) for u in units_of(a)] == [("ROOT", "planner")]
    b = brief(ws, "decide", "ROOT")
    assert why in b and "kept_because" in b and "tak verify decide ROOT" in b and "tak verify plan ROOT" not in b
    assert tak("verify", "decide", "ROOT", "--ws", root) == 1
    assert "decisions[alloc] was sent back" in ws.receipt("decide", "ROOT")["errors"][0]
    assert "They come back this one time" in b and "The plans below ROOT are written after you" in b
    new = "Every buffer of the engine (arena chunks, output) comes from the caller's allocator."
    root_sidecar(ws, decisions=[TEXT, {**ALLOC, "answer": new}])
    assert tak("verify", "decide", "ROOT", "--ws", root) == 0
    # read once, sent back once: nobody reads ROOT's answer again, the plans below go on
    a = nxt(ws)
    assert sorted(u["id"] for u in units_of(a)) == ["CLI", "Evaluator", "Expression_Frontend"]
    assert ws.state["decisions_reviewed"] and "decide" not in ws.state
    from tak.run import budget, trust
    from tak.units import decisions
    assert [(h["id"], h["new"]) for h in decisions.history(ws)] == [("alloc", new)]
    [line] = [x for x in trust.lines(ws) if x.get("kind") == "decide.sent_back_once"]
    assert line["unit"] == "alloc" and why in line["errors"][0] and new[:40] in line["errors"][1]
    assert [s["to"] for s in budget.sends(ws, "alloc")] == ["ROOT"]          # one of its sends in the run
    rep = "\n".join(decisions.section(ws))
    assert "## Program-wide decisions" in rep and "| `alloc` | Every buffer" in rep and "| conflict | 1 |" in rep
    assert "read once: ROOT changed the answer" in rep
