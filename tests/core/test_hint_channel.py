"""The one channel of the kit's hints (tak/run/hints.py): a brief offers its hints (rule files,
prompts, drafts computed on the repo) by name and source, and they come in one "## Hints" section at its end with one
word for all; an agent lists the ones it set aside in `hints_ignored` of its result, booked in
.tak/hints/ignored.jsonl, counted in REPORT.md and across runs. A check that only asked an answer to match a draft
never fails it: the receipt keeps what the answer set aside, and the warnings book one line per unit, cleared once
the answer follows the draft."""
from __future__ import annotations

import json
from pathlib import Path

from conftest import configure, hand_in
from helpers.briefs import assert_no_mold

from tak.cli import main
from tak.cli.workspaces import clone_workspace
from tak.phases.table import brief
from tak.run import hints
from tak.run.ws import ModuleWorkspace


def test_a_brief_has_its_hints_in_one_section_at_the_end_and_a_file(ws):
    hints.start(ws, "deps", "list")
    hints.offer(ws, "deps.draft", "| pkg |\n|---|\n| zlib |", "tak/source/depscan.py", "tak's draft.")
    hints.offer(ws, "deps.local", ["a", "b"], "tak/source/depscan.py")
    hints.offer(ws, "deps.empty", [], "nowhere")                         # nothing to say: no hint
    s = hints.brief_section(ws, "deps", "list")
    assert s.startswith("\n## Hints\n") and hints.WORDING in s and "`hints_ignored`" in s
    assert "### `deps.draft` (from tak/source/depscan.py)\ntak's draft.\n| pkg |" in s and "- a\n- b" in s
    assert "deps.empty" not in s
    got = json.loads(hints.path(ws, "deps", "list").read_text())
    assert list(got) == ["deps.draft", "deps.local"] and got["deps.local"]["source"] == "tak/source/depscan.py"
    hints.start(ws, "deps", "list")                                      # built again: computed again
    assert not hints.path(ws, "deps", "list").exists() and hints.brief_section(ws, "deps", "list") == ""
    hints.offer(ws, "late", "x", "y")                                    # outside a brief: kept nowhere
    assert hints.brief_section(ws, "deps", "list") == ""


def test_hints_off_offers_nothing(ws):
    configure(ws, hints="off")
    hints.start(ws, "plan", "ROOT")
    hints.offer(ws, "rules.files", ["RULEBOOK.md"], "profiles")
    assert hints.brief_section(ws, "plan", "ROOT") == ""


def test_a_brief_ends_with_the_rule_files_as_hints_and_no_mold(ws):
    """The rule files are a hint at the end of the briefs that write target code (the planner's here), never in the
    body; the analyst writes no code and is not offered them."""
    b = brief(ws, "plan", "ROOT")
    assert_no_mold(b)
    h = b[b.index("\n## Hints\n"):]
    assert "### `rules.files`" in h and "RULEBOOK.md" in h and "RULEBOOK.md" not in b[:b.index("\n## Hints\n")]
    b = brief(ws, "analyze", "analyze")
    assert_no_mold(b)
    assert "### `rules.files`" not in b and "RULEBOOK.md" not in b and "tak verify analyze" in b


def test_the_kits_own_advice_is_a_hint_and_goes_with_hints_off(ws):
    """Advice the kit wrote by hand (it was in the agent files, where hints=off could not reach it) is offered as a
    hint: in the Hints section only, and gone with hints off."""
    head, h = brief(ws, "plan", "ROOT").split("\n## Hints\n")
    assert "### `plan.files`" in h and "fewer, cohesive" in h and "fewer, cohesive" not in head
    configure(ws, hints="off")
    b = brief(ws, "plan", "ROOT")
    assert "fewer, cohesive" not in b and "## Hints" not in b


def test_the_hints_an_agent_set_aside_are_booked_counted_and_gathered(ws, tmp_path):
    from tak.cli.report.reportmd import write_report
    from tak.driver import dispatch
    hints.start(ws, "implement", "a")
    hints.offer(ws, "prompt.implement", "use Box<T>", "the kit's profiles")
    hints.brief_section(ws, "implement", "a")
    dispatch.start(ws, "implement", "L1", ["a", "b"], Path("swarm.js"))
    hand_in(ws, "L1", words={
        "a": {"summary": "done", "hints_ignored": [
            {"hint": "prompt.implement", "why": "the source frees by hand: an arena fits"}, {"why": "no name"}, "x"]},
        "b": {"summary": "stuck", "hints_ignored": [{"hint": "`rules.files`", "why": "w"}]}})
    rows = hints.rows(ws)
    assert [(r["unit"], r["hint"], r["source"]) for r in rows] == [("a", "prompt.implement", "the kit's profiles"),
                                                                    ("b", "rules.files", "")]
    m = ModuleWorkspace(ws, "core")                                      # a module's line says its module
    hints.ignored(m, "implement", "c", [{"hint": "prompt.implement", "why": "again"}])
    assert hints.rows(ws)[-1]["module"] == "core" and hints.ignored_path(m) == hints.ignored_path(ws)
    rep = write_report(ws)
    assert "## Hints agents set aside" in rep and "| `prompt.implement` | 2 | 2 |" in rep
    c = clone_workspace(ws, tmp_path / "clone")                          # a clone's book starts with the original's
    hints.ignored(c, "implement", "d", [{"hint": "rules.files", "why": "only in the clone"}])
    d = hints.gather([str(ws.root), str(c.root)])
    by = {g["hint"]: g for g in d["hints"]}
    assert by["prompt.implement"]["times"] == 2 and by["rules.files"]["times"] == 2
    assert [r["rows"] for r in d["runs"]] == [3, 1]
    assert main(["hints", "gather", str(ws.root), "--ws", str(ws.root)]) == 0


def test_the_dep_lister_brief_shows_the_draft_as_a_hint_and_asks_no_answer_per_package(pyws):
    assert main(["deps", "scan", "--ws", str(pyws.root)]) == 0
    b = brief(pyws, "deps", "list")
    assert_no_mold(b, "deps list")
    body, h = b.split("\n## Hints\n")
    assert "### `deps.draft`" in h and "PyYAML" in h and "### `deps.blind_spots`" in h
    assert "| package | imports |" not in body and "tak verify deps list" in body


def test_the_book_counts_by_the_id_the_agent_wrote_and_guesses_none(ws, tmp_path):
    """An id written as it is, or a lint advice quoted as the verify command prints it, is counted by that id; a
    sentence that only holds an id is counted under `?` with the words kept (guessing placed one line of 1,747,
    on the wrong hint)."""
    from tak.cli.report.reportmd import write_report
    hints.start(ws, "analyze", "analyze")
    hints.offer(ws, "analyze.facts", ["test_like: tests/a.c"], "tak/source/analyze/facts.py")
    hints.offer(ws, "recipe.draft", {"build": "make", "list_tests": "make list"}, "tak/run/recipe.py")
    hints.brief_section(ws, "analyze", "analyze")
    rows = hints.ignored(ws, "analyze", "analyze", [
        {"hint": "analyze.facts", "why": "a"},
        {"hint": "analyze.facts test_like (36 test-looking paths by name)", "why": "b"},
        {"hint": "`analyze.facts`: Test-looking paths (by name)", "part": "test_like", "why": "c"},
        {"hint": "recipe.draft list_tests (the kit's list.mjs)", "why": "d"},
        {"hint": "[plan.exports] exports miss 1 names the callers use: run", "why": "e"},
        {"hint": "lint advice cite.name: the name is not on line 7", "why": "f"},
        {"hint": "lint forbidden: src/db.rs uses unsafe", "why": "f2"},              # the word after "lint"
        {"hint": "lint advice draft_answered: yargs is not in the draft", "why": "f3"},  # half an id: not guessed
        {"hint": "api lint (not a rules.files note)", "why": "f4"},     # the line guessing booked as `rules.files`
        {"hint": "the stub marker in a helper", "why": "g"},          # `stub` is a lint id, but also a plain word
        {"hint": "The draft put all 100 failures on int.ROOT.", "why": "h"},
        {"hint": "rules.files", "why": "i"}])                         # an id this brief does not offer: kept as it is
    got = [(r["hint"], r["source"], r.get("part", ""), "said" in r) for r in rows]
    assert got == [("analyze.facts", "tak/source/analyze/facts.py", "", False),
                   ("?", "", "", True),
                   ("?", "", "test_like", True),                    # the part the agent gave is kept as given
                   ("?", "", "", True),
                   ("plan.exports", "lint", "", True),
                   ("cite.name", "lint", "", True),
                   ("forbidden", "lint", "", True),
                   ("?", "", "", True), ("?", "", "", True),
                   ("?", "", "", True), ("?", "", "", True),
                   ("rules.files", "", "", False)]
    assert rows[1]["said"] == "analyze.facts test_like (36 test-looking paths by name)"
    rep = write_report(ws)
    assert "| `analyze.facts` | 1 | 1 |" in rep and "| `?` (named no hint) | 7 | 1 |" in rep
    assert "“analyze.facts test_like (36 test-looking paths by name)”" in rep      # the words are shown as written
    by = {g["hint"]: g for g in hints.gather([str(ws.root)])["hints"]}
    assert by["analyze.facts"]["times"] == 1 and by["?"]["times"] == 7


def test_an_old_book_is_read_by_id_too(ws):
    """A line booked before ids (its name as the agent typed it, no `said`) is placed again when read; the file stays."""
    hints.start(ws, "analyze", "analyze")
    hints.offer(ws, "analyze.facts", ["x"], "facts")
    hints.brief_section(ws, "analyze", "analyze")
    p = hints.ignored_path(ws)
    p.parent.mkdir(parents=True, exist_ok=True)
    old = [{"at": "t", "phase": "analyze", "unit": "analyze", "module": "", "hint": h, "source": "", "why": "w"}
           for h in ("analyze.facts test_like (36 paths)", "analyze.facts", "lint plan.exports (exports miss 'run')",
                     "a fact about the code")]
    p.write_text("".join(json.dumps(r) + "\n" for r in old))
    assert [(r["hint"], r["source"]) for r in hints.rows(ws)] == [
        ("?", ""), ("analyze.facts", ""), ("plan.exports", "lint"), ("?", "")]
    assert p.read_text() == "".join(json.dumps(r) + "\n" for r in old)


def test_only_a_wrong_note_is_listed_says_the_brief_and_the_task():
    """The book is read to find wrong notes of the kit. A note that is right but about another unit's work is noise
    there (about half of the 205 lines on `rules.files` said "this unit writes no code"), so both places that
    teach `hints_ignored` say it is not listed."""
    from tak.driver import task
    word = "does not bear on your work"
    assert word in hints.WORDING and word in task.TEXT
