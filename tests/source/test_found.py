"""Generated and copied code the analyst finds itself (roles.json "found"): tak's hints are drafts of
regexes, the analyst searches, lists what it found with <file>:<line> citations tak checks, each path then needs its
own entry (no LLM: the test answers as the analyst would)."""

import json

import pytest
from helpers.analyze import ROLES, answer, drafts, fresh

from tak.cli import main
from tak.phases.table import brief
from tak.run import srclock
from tak.source import analyze


@pytest.fixture
def aws(ws):
    return fresh(ws)


def put(w, path: str, text: str) -> None:
    p = w.source / path
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)


GEN = 'import os\nmode = "w"\nwith open(os.path.join(os.path.dirname(__file__), "../src/gen.c"), mode) as f:\n' \
      '    f.write("int gen;\\n")\n'
ITEM = {"path": "src/gen.c", "kind": "generated", "by": "tools/gen.py", "evidence": ["tools/gen.py:3"],
        "why": "gen.py opens ../src/gen.c to write it, with the write mode in a variable"}
TOOLS = {"path": "tools/", "role": "build", "reason": "the generator script", "confidence": "high"}


def errors(w) -> list[str]:
    return w.receipt("analyze", "analyze")["errors"]


def gen_repo(w) -> str:
    """A Python script writes ../src/gen.c (a sibling folder) with its mode in a variable: no hint of tak sees it."""
    srclock.unlock(w)
    put(w, "tools/gen.py", GEN)
    put(w, "src/gen.c", "int gen;\n")
    root = str(w.root)
    assert main(["analyze", "facts", "--ws", root]) == 0
    return root


def test_code_a_script_writes_that_no_hint_sees_is_found_cited_and_needs_its_own_entry(aws):
    gen_repo(aws)
    f = json.loads(analyze.base.facts_path(aws).read_text())
    assert f["written_by"] == [] and "src/gen.c" not in analyze.facts.must_look(aws)    # the rule misses it
    b = brief(aws, "analyze", "analyze")
    assert "Find generated and copied code yourself" in b and '"found"' in b
    entries = [*ROLES["entries"], TOOLS]
    assert answer(aws, {"entries": entries, "found": [ITEM]}) == 1     # the analyst's own word: its entry is asked
    err = next(e for e in errors(aws) if "give each its own entry" in e)
    assert "`src/gen.c` (you found it generated (tools/gen.py:3))" in err
    assert analyze.facts.must_look(aws)["src/gen.c"] == "you found it generated (tools/gen.py:3)"
    entries.append({"path": "src/gen.c", "role": "migrate", "reason": "made by gen.py once, kept in git: the build "
                    "never runs gen.py", "confidence": "high"})
    assert answer(aws, {"entries": entries, "found": [ITEM]}) == 0
    md = analyze.base.md_path(aws).read_text()
    assert "## Generated and copied code the analyst found" in md and "1 of them no hint" in md
    assert "| `src/gen.c` | generated | tools/gen.py | `tools/gen.py:3` | migrate | no |" in md


def test_found_is_required_even_when_empty(aws):
    gen_repo(aws)
    entries = [*ROLES["entries"], TOOLS]
    from tak.core.util import write_json
    write_json(analyze.base.roles_path(aws), {"entries": entries})
    write_json(analyze.base.tests_path(aws), {"suites": [{"path": "tests/", "lang": "c", "drives": "api",
                                                          "strategy": "translate", "reason": "x",
                                                          "confidence": "high"}]})
    write_json(analyze.base.libraries_path(aws), {"libraries": []})
    assert main(["verify", "analyze", "--ws", str(aws.root)]) == 1
    assert any(e.startswith('[analyze.found_shape] roles.json "found"') for e in errors(aws))
    assert answer(aws, {"entries": entries, "found": []}) == 0
    assert "src/gen.c" not in analyze.facts.must_look(aws)


@pytest.mark.parametrize("change, error", [
    ({"path": "src/nope.c"}, '"path" is a file or a folder'),
    ({"path": "tests/"}, "no citation is a line of a file under `tests/` or a line holding its name `tests`"),
    ({"kind": "made"}, '"kind" is `generated`'),
    ({"evidence": []}, '"evidence" lists'),
    ({"evidence": ["tools/gen.py:30"]}, "tools/gen.py:30: gen.py has 4 lines"),
    ({"evidence": ["tools/nope.py:1"]}, "no such file in the source"),
    ({"evidence": ["Makefile:1"]}, "no citation is a line of `src/gen.c` or a line holding its name `gen.c`"),
    ({"evidence": ["tools/gen.py:2"]}, "no citation is a line of `src/gen.c`"),
    ({"evidence": ["src/gen.c:1"]}, "its generator `tools/gen.py` is a file of the repo: cite the line"),
    ({"by": "tools/other.py"}, "generator tools/other.py: no such file in the source"),
])
def test_a_found_item_tak_cannot_check_is_refused(aws, change, error):
    gen_repo(aws)
    entries = [*ROLES["entries"], TOOLS, {"path": "src/gen.c", "role": "generated", "generator": "tools/gen.py",
                                          "reason": "made by gen.py", "confidence": "high"}]
    item = {**ITEM, **change}
    assert answer(aws, {"entries": entries, "found": [item]}) == 1
    assert any(error in e for e in errors(aws)), errors(aws)


@pytest.mark.parametrize("change, advice", [
    ({"why": " "}, 'give the "why"'),
    ({"kind": "copied"}, '"by" (optional) names the generator of generated code'),
])
def test_a_found_item_written_short_of_the_rules_gets_advice(aws, change, advice):
    gen_repo(aws)
    entries = [*ROLES["entries"], TOOLS, {"path": "src/gen.c", "role": "migrate", "reason": "kept in git, never made "
                                          "again by the build", "confidence": "high"}]
    assert answer(aws, {"entries": entries, "found": [{**ITEM, **change}]}) == 0, errors(aws)
    assert advice in drafts(aws, "analyze.found_form")


def test_a_line_of_the_file_itself_ties_it_and_a_path_twice_is_advice(aws):
    gen_repo(aws)
    entries = [*ROLES["entries"], TOOLS, {"path": "src/gen.c", "role": "migrate", "reason": "kept in git, never made "
                                          "again by the build", "confidence": "high"}]
    own = {"path": "src/gen.c", "kind": "generated", "evidence": ["src/gen.c:1"], "why": "x"}
    assert answer(aws, {"entries": entries, "found": [own]}) == 0
    assert answer(aws, {"entries": entries, "found": [own, own]}) == 0
    assert "the same path again" in drafts(aws, "analyze.found_form")


def test_a_copied_library_a_credits_file_names_without_a_slash_is_found(aws):
    """README.REDIST.BINS names `pcre2lib` with no `/`: no hint; the analyst cites the line, tak checks it holds the
    folder's name."""
    srclock.unlock(aws)
    put(aws, "lib/foo/foo.c", "int foo;\n")
    put(aws, "CREDITS", "This product includes\n  foo (MIT), by the foo authors\n")
    assert main(["analyze", "facts", "--ws", str(aws.root)]) == 0
    assert "lib/foo/" not in analyze.facts.must_look(aws)
    entries = [*ROLES["entries"], {"path": "CREDITS", "role": "material", "reason": "x", "confidence": "high"},
               {"path": "lib/", "role": "migrate", "reason": "x", "confidence": "high"}]
    item = {"path": "lib/foo/", "kind": "copied", "evidence": ["CREDITS:2"], "why": "the credits list foo, MIT"}
    assert answer(aws, {"entries": entries, "found": [{**item, "evidence": ["CREDITS:1"]}]}) == 1
    assert any("a line holding its name `foo`" in e for e in errors(aws))
    assert answer(aws, {"entries": entries, "found": [item]}) == 1
    assert any("`lib/foo/` (you found it copied (CREDITS:2))" in e for e in errors(aws))
    entries.append({"path": "lib/foo/", "role": "vendored", "reason": "the foo library", "confidence": "high"})
    assert answer(aws, {"entries": entries, "found": [item]}) == 0
    md = analyze.base.md_path(aws).read_text()
    assert "| `lib/foo/` | 1 | 1 | native group" in md and "found by the analyst (`CREDITS:2`)" in md


def test_a_folder_named_vendor_hides_no_hint_below_it_and_is_asked_itself(aws):
    """Find nested license hints even under conventional vendor and extern directories."""
    srclock.unlock(aws)
    put(aws, "extern/ours.c", "int ours;\n")
    put(aws, "extern/zz/LICENSE", "Copyright (c) the zz authors\n")
    put(aws, "extern/zz/zz.c", "int zz;\n")
    assert main(["analyze", "facts", "--ws", str(aws.root)]) == 0
    f = json.loads(analyze.base.facts_path(aws).read_text())
    assert f["vendored_hints"]["items"] == ["extern/"]
    assert [x["path"] for x in f["license_dirs"]["items"]] == ["extern/zz/"]
    look = analyze.facts.must_look(aws)
    assert look["extern/"].startswith("its folder's name: a copied library")
    entries = [*ROLES["entries"], {"path": "extern/", "role": "migrate", "reason": "ours", "confidence": "high"},
               {"path": "extern/zz/LICENSE", "role": "material", "reason": "a licence: no code (lang_missing)",
                "confidence": "high"}]
    assert answer(aws, {"entries": entries, "found": []}) == 0
    assert drafts(aws, "analyze.must_look") == ""          # the brief's hint; extern/zz/ is not argued after
    assert analyze.facts.must_look(aws)["extern/zz/"].startswith("own licence file")
    entries.append({"path": "extern/zz/", "role": "vendored", "reason": "zz", "confidence": "high"})
    assert answer(aws, {"entries": entries, "found": []}) == 0


def test_a_hint_the_analyst_answers_with_migrate_is_taken_and_a_found_one_is_shown(aws):
    """A generated-code marker the analyst checked and gave `migrate` on its own entry: the analyst's word is taken;
    a made file kept in git that is `migrate` and listed as found is shown as found."""
    srclock.unlock(aws)
    put(aws, "src/table.c", "/* DO NOT EDIT: made by hand once, now maintained */\nint t;\n")
    assert main(["analyze", "facts", "--ws", str(aws.root)]) == 0
    entries = [*ROLES["entries"], {"path": "src/table.c", "role": "migrate", "reason": "edited by hand since",
                                   "confidence": "medium"}]
    assert answer(aws, {"entries": entries, "found": []}) == 0
    item = {"path": "src/table.c", "kind": "generated", "evidence": ["src/table.c:1"], "why": "its marker"}
    assert answer(aws, {"entries": entries, "found": [item]}) == 0
    md = analyze.base.md_path(aws).read_text()
    assert "| `src/table.c` | generated |  | `src/table.c:1` | migrate | yes |" in md
