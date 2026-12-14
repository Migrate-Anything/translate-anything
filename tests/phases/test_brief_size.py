"""How big a brief is, and which shared blocks each kind of brief carries.

The fake run here is made to look like a real one where it matters for size: eight program-wide decisions of about
600 characters (real runs: a block of 7 to 10 KB), a boundary-designer's answer with two groups, notes and layer files
(real runs: 2.5 KB). CEIL is each brief's size measured on it plus 15%: a ratchet, so the kit's own words cannot grow
back unseen. A change that needs more room first tries to drop an older sentence of that brief (the sentence whose
comment names the oldest error, measured by running the step again 5 times without it), says in its commit which
one it tried, and only then raises its number here, where a person sees it. In a real run
nothing is refused: REPORT.md counts the briefs over the shell tool's cut (tak/phases/common/size.py).
"""
import pytest
from helpers.briefs import (
    ALLOC,
    LAYER,
    MORE,
    NOTES,
    SUITE,
    TEXT,
    root_sidecar,
    size_run,
    used,
)

from tak.boundary import design
from tak.core.util import PLUGIN_ROOT, write_json
from tak.phases.common import size
from tak.phases.table import brief
from tak.source import moduletree

PHASES = [("plan", "ROOT"), ("plan", "Lexer"), ("scaffold", "Lexer"), ("implement", "Lexer"), ("decide", "decisions.review"),
          ("review", "Lexer"), ("materials", "plan"), ("testfix", "master"), ("measure", "master"),
          ("tests", "master")]
# bytes. MEASURED: each brief of this fake run, as it is built now. CEIL: that plus 15%, the room a brief has to
# grow before a person must look. testfix:master is the brief of the one agent that owns a fix loop
# (tak/phases/common/brief_master.py): its own words, the head every brief has, and the three findings of the code
# review the fake run carries (`_review_notes`: a few lines of words, then a line per finding, at most REVIEW_MAX
# lines of REASON_MAX characters of reason); a real run has such a block. measure:master and tests:master are the
# two briefs of the one agent that builds the measure (tak/phases/measure/brief_measure.py), early and late (the
# late one lists four parts here), each with the head every brief has.
MEASURED = {"plan:ROOT": 14388, "plan:Lexer": 15353, "scaffold:Lexer": 4069, "implement:Lexer": 7914,
            "decide:decisions.review": 9476, "review:Lexer": 5043, "materials:plan": 5523, "testfix:master": 8086,
            "measure:master": 5867, "tests:master": 8153}
# The pages of the measure (`tak brief tests <part>`): what its master, or a sub agent it gives a part to, reads to
# write one part. Measured with their pointers to the formats as `tak schema <name>`, not to the kit's code.
PAGES = [("tests", "difftest.source"), ("tests", "difftest.harness"), ("tests", "acc.features"),
         ("tests", "source_rule"), ("tests", "t.tests_test_eval.c")]
MEASURED |= {"tests:difftest.source": 11339, "tests:difftest.harness": 7242, "tests:acc.features": 6043,
             "tests:source_rule": 4916, "tests:t.tests_test_eval.c": 11385}
CEIL = {k: round(n * 1.15) for k, n in MEASURED.items()}


@pytest.fixture
def run(tmp_path, monkeypatch):
    return size_run(tmp_path, monkeypatch)


def fixed(ws, text: str) -> str:
    """The brief with the run's own paths as fixed words: a tmp folder's name must not move the number."""
    for p, word in ((str(ws.root), "<ws>"), (str(ws.source), "<source>"), (str(PLUGIN_ROOT), "<kit>")):
        text = text.replace(p, word)
    return text


def sizes(ws) -> dict:
    return {f"{phase}:{uid}": len(fixed(ws, brief(ws, phase, uid)).encode()) for phase, uid in PHASES + PAGES}


def test_no_brief_grows_past_its_ceiling(run):
    got = sizes(run)
    assert set(got) == set(CEIL)
    over = {k: (n, CEIL[k]) for k, n in got.items() if n > CEIL[k]}
    assert not over, (f"briefs over their ceiling (measured, ceiling): {over}; all of them now: {got}. Before raising "
                      f"MEASURED, try to drop an older sentence of that brief (measured as any change to it: the step "
                      f"run again 5 times, before and after) and say in the commit which one")
    assert all(n < size.CUT for n in got.values())


def test_the_blocks_are_in_the_fake_run(run):
    """The fake run carries what makes a real brief big, so the ceilings mean something."""
    b = brief(run, "implement", "Lexer")
    assert "## Program-wide decisions" in b and MORE[0]["answer"] in b and MORE[0]["answer"] in brief(run, "plan", "Lexer")
    assert design.notes_text(run) and NOTES.strip() in design.notes_text(run)
    assert "### `rules.files`" in b


def test_tak_brief_books_its_size_and_the_report_counts_the_cut_ones(run, capsys):
    """`tak brief` is the one place a brief leaves the kit: its bytes are booked there, and REPORT.md says how many
    were over the shell tool's cut (a count for a person: nothing is refused)."""
    from tak.cli import main
    root = str(run.root)
    assert size.report_section(run) == []
    assert main(["brief", "implement", "Lexer", "--ws", root]) in (0, None)
    small = capsys.readouterr().out
    root_sidecar(run, decisions=[TEXT, ALLOC, *MORE, {"id": "big", "answer": "It is long. " * 3000}])
    assert main(["brief", "plan", "Lexer", "--ws", root]) in (0, None)
    big = capsys.readouterr().out
    rows = size.rows(run)
    assert [(r["phase"], r["unit"], r["bytes"]) for r in rows] == [
        ("implement", "Lexer", len(small.encode()) - 1), ("plan", "Lexer", len(big.encode()) - 1)]   # print's newline
    assert rows[1]["bytes"] > size.CUT > rows[0]["bytes"]
    rep = "\n".join(size.report_section(run))
    assert "## Brief sizes" in rep and "1 of 2 here" in rep
    assert f"| plan | 1 | {rows[1]['bytes']} | {rows[1]['bytes']} | 1 |" in rep
    assert f"| implement | 1 | {rows[0]['bytes']} | {rows[0]['bytes']} | 0 |" in rep


# ---------------------------------------------------------------- the kit's rule files: for who writes target code
def hints_of(b: str) -> str:
    return b.split("\n## Hints\n")[1] if "\n## Hints\n" in b else ""


def test_the_rule_files_are_offered_to_the_units_that_write_target_code(run):
    """`rules.files` (and `profile.drafted` with it) is about writing code of the target language. The planner (it
    writes the target's signatures) and the units that write or fix that code get it; a reviewer, a docs unit, the
    decisions' reviewer do not: to them it could only be noise in the book of hints set aside."""
    for phase, uid in (("plan", "ROOT"), ("plan", "Lexer"), ("scaffold", "Lexer"), ("implement", "Lexer"),
                       ("scaffold", "gate")):
        assert "### `rules.files`" in hints_of(brief(run, phase, uid)), (phase, uid)
    for phase, uid in (("review", "Lexer"), ("materials", "plan"), ("decide", "decisions.review")):
        b = brief(run, phase, uid)
        assert "### `rules.files`" not in b and "RULEBOOK.md" not in b, (phase, uid)


def test_a_unit_whose_files_are_not_target_code_is_not_offered_the_rule_files(run):
    """Which language a unit writes is read from its files' endings against the target profile's (no language is
    named): a unit with only a manifest, or a layer file in the callers' language, writes no target code. Not known
    (no file, a profile with no endings) counts as target code."""
    from tak.phases.common.briefing import _writes_target
    assert run.profile.target.exts
    assert _writes_target(run, ["calc/src/lexer.rs", "Cargo.toml"]) and not _writes_target(run, ["Cargo.toml", "x.h"])
    assert _writes_target(run, []) and _writes_target(run, None)
    from types import SimpleNamespace as NS
    assert _writes_target(NS(profile=NS(target=NS(exts=[]))), ["Cargo.toml"])


# ---------------------------------------------------------------- ROOT's decisions: in full where the node relies
def test_a_code_brief_shows_in_full_the_decisions_its_node_relies_on(run):
    """Lexer's plan lists `text` and `d3`: its code briefs show those word for word, and each other decision in one
    line (the profile's question, or the answer's first words when the id is ROOT's own) with the file that holds
    them all. Its planner, who chooses the list, reads all of them in full."""
    from tak.units import decisions
    d3, d4 = MORE[0]["answer"], MORE[1]["answer"]
    for phase in ("implement",):
        b = brief(run, phase, "Lexer")
        assert TEXT["answer"] in b and d3 in b and ALLOC["answer"] not in b and d4 not in b, phase
        assert "- `alloc`: Can a caller give its own allocator?" in b
        assert f"- `d4`: {d4[:decisions.SHORT].rstrip()} ...\n" in b
        assert f"key `decisions` of `{run.plan_json('ROOT')}`" in b
    b = brief(run, "plan", "Lexer")
    assert all(d["answer"] in b for d in (TEXT, ALLOC, *MORE))


def test_a_node_with_no_list_shows_every_decision_and_an_empty_list_shows_each_in_a_line(run):
    """No `decisions_used` (a node planned before the list): all in full, as before. An empty list is the node's own
    word that its code relies on none: one line each. An id that is no decision any more shows nothing."""
    from tak.core.util import read_json
    sc = read_json(run.plan_json("Lexer"))
    del sc["decisions_used"]
    write_json(run.plan_json("Lexer"), sc)
    b = brief(run, "implement", "Lexer")
    assert all(d["answer"] in b for d in (TEXT, ALLOC, *MORE)) and "in short" not in b
    b = brief(run, "implement", "CLI")
    assert not any(d["answer"] in b for d in (TEXT, ALLOC, *MORE))
    assert "Your node's plan lists none of them as relied on; in short" in b and "- `d8`: " in b
    used(run, "CLI", ["gone", "text"])
    b = brief(run, "implement", "CLI")
    assert TEXT["answer"] in b and "gone" not in b


# ---------------------------------------------------------------- the boundary-designer's answer: for who needs it
def give(ws, uid, files):
    """What the kit does with a layer file no plan took (tak/units/ownbook.py give_files)."""
    from tak.core.util import slug
    write_json(ws.tak / "owners" / f"{slug(uid)}.json", {"unit": uid, "files": files})


def test_the_layers_notes_are_in_full_for_the_unit_that_owns_a_layer_file(run):
    """The boundary-designer's answer (each group's way, files and notes) was in two briefs of three, 2.5 KB each.
    The unit that owns a layer file reads it in full; every other brief has one line saying where it is."""
    from tak.phases.common.briefing import _owns_layer
    notes, where = NOTES.strip(), f"the boundary-designer's answer, `{design.answer_path(run)}`"
    for phase, uid in (("scaffold", "Lexer"), ("implement", "Lexer"),
                       ("plan", "Lexer"), ("review", "Lexer"), ("materials", "plan"), ("decide", "decisions.review")):
        b = brief(run, phase, uid)
        assert notes not in b and where in b and f"layer files `{LAYER}`" in b and "ways `c-abi`" in b, (phase, uid)
    assert _owns_layer(run, "Parser", ["a.rs", LAYER]) and not _owns_layer(run, "Parser", ["a.rs"])   # by its plan
    give(run, "Lexer", [LAYER])                                                             # or given by the kit
    for phase in ("scaffold", "implement"):
        b = brief(run, phase, "Lexer")
        assert b.count(notes) == 1 and "Read it when your work comes near" not in b, phase
    assert notes not in brief(run, "implement", "Parser")


def test_roots_plan_and_the_layers_review_show_the_notes_once(run, monkeypatch):
    """Both printed the answer in their own text and in the head again."""
    notes = NOTES.strip()
    assert brief(run, "plan", "ROOT").count(notes) == 1                # no caller read yet: the head has it
    monkeypatch.setattr("tak.boundary.callers.callers", lambda w: [
        {"from": SUITE, "to": "root", "kind": "c-abi", "surface": [{"name": "calc_eval"}], "kept_suite": "tests/"}])
    b = brief(run, "plan", "ROOT")
    assert b.count(notes) == 1 and f"Give the layer files (`{LAYER}`) to a unit" in b
    from helpers.flow import write

    from tak.testing.target import review
    give(run, "Lexer", [LAYER])
    write(run, LAYER, "pub fn calc_eval() {}\n")
    [batch] = review.layer_batches(run, moduletree.tree(run))
    b = brief(run, "review", batch["id"])
    assert b.count(notes) == 1 and "does the layer only forward to the new code?" in b


def test_with_no_answer_no_brief_speaks_of_one(run):
    design.answer_path(run).unlink()
    for phase, uid in (("implement", "Lexer"), ("plan", "ROOT"), ("materials", "plan")):
        assert "boundary-designer's answer" not in brief(run, phase, uid)


def test_a_brief_says_the_meaning_of_each_kit_word_it_uses(run):
    """The words "card", "face", "twin", "glue" and "way" are plain words with a meaning of the kit. A brief that uses
    one says that meaning once, in "## Words" before the hints; a brief that uses none has no such block."""
    import re

    from tak.phases.common.briefing import WORDS, words
    with_block = 0
    for phase, uid in PHASES:
        b = brief(run, phase, uid)
        body = re.sub(r"\n## Words\n.*?(?=\n## |\Z)", "", b, flags=re.DOTALL)       # the brief and its hints, without the block
        for w, (seen, say) in WORDS.items():
            assert (f"- **{w}**: {say}" in b) == bool(re.search(seen, body, re.IGNORECASE)), (phase, uid, w)
        assert b.count("\n## Words\n") == (1 if any(re.search(seen, body, re.IGNORECASE) for seen, _ in WORDS.values()) else 0)
        if "\n## Hints\n" in b and "\n## Words\n" in b:
            assert b.index("\n## Words\n") < b.index("\n## Hints\n")          # the hints stay last
        with_block += "\n## Words\n" in b
    assert 0 < with_block < len(PHASES)                 # ROOT's plan speaks of the layer's card; a code brief of none
    assert words("Write it the target's own way, in a new file.") == ""          # "way" alone is a plain word
    assert "**way**" in words('{"callers": [], "way": "c-abi"}') and "**card**" not in words('"way": "c-abi"')
    assert [w for w in WORDS if f"**{w}**" in words("The twins and the glue of the measure.")] == ["twin", "glue"]
