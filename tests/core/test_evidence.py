"""One place reads and checks the evidence an agent cites (tak/core/evidence.py): lines of a file, lines of a log tak
saved, and the words of a line (a library's evidence in the analysis)."""

import subprocess

from tak.core import evidence, logs


def test_cited_lines_exist_and_may_have_to_hold_a_name(ws):
    p = ws.source / "src" / "lexer.c"
    n = len(p.read_bytes().splitlines())
    assert evidence.problem(ws, "src/lexer.c:1-3", ("source",)) is None
    assert evidence.problem(ws, "`src/lexer.c:2`", ("source",)) is None          # quoted as an agent writes it
    assert evidence.problem(ws, f"src/lexer.c:{n + 1}", ("source",)) == f"src/lexer.c:{n + 1}: lexer.c has {n} lines"
    assert evidence.problem(ws, "src/nope.c:1", ("source",)) == "src/nope.c:1: no such file in the source"
    line = next(i for i, x in enumerate(p.read_text().splitlines(), 1) if "lex" in x)
    word = next(w for w in __import__("re").findall(r"[A-Za-z_]\w+", p.read_text().splitlines()[line - 1])
                if "lex" in w)
    assert evidence.problem(ws, f"src/lexer.c:{line}", ("source",), contains=word) is None
    assert "is not on line" in evidence.problem(ws, f"src/lexer.c:{line}", ("source",), contains="no_such_name_q")
    assert "is not on line" in evidence.problem(ws, f"src/lexer.c:{line}", ("source",), contains=word[:-1])  # whole
    assert evidence.problem(ws, "cmd:x/y:1", ("source",)) == "cmd:x/y:1: no such file in the source"   # no logs


def test_a_log_tak_saved_is_evidence_until_someone_changes_it(ws):
    rec = logs.save(ws, "tests", "test:a$b", text="first line\nthe cause: overflow in parse_num\nthird\n", round=3)
    cite = f"cmd:{rec['id']}:3-4"            # line 1 is the key line, the text starts on line 2
    w = ("source", "cmd")
    assert evidence.problem(ws, cite, w) is None
    assert evidence.problem(ws, cite, w, contains="parse_num") is None
    assert "is not on lines 3-4" in evidence.problem(ws, cite, w, contains="nothing_here")
    assert evidence.problem(ws, f"cmd:{rec['id']}", w, contains="overflow") is None
    assert "has 4 lines" in evidence.problem(ws, f"cmd:{rec['id']}:9", w)
    assert "no log" in evidence.problem(ws, "cmd:tests/3/none-1:1", w)
    f = logs.find(ws, rec["id"])[0]
    (ws.tak / "logs" / f["file"]).write_text("first line\nthe cause: something else\n")
    assert "not the one tak wrote" in evidence.problem(ws, cite, w)


def test_a_library_evidence_must_be_in_its_file(ws):
    """Require cited evidence text to occur in the referenced file."""
    from tak.source.analyze.check import _library_problems
    ev = ws.source / "src" / "eval.c"
    first = ev.read_text().splitlines()[0]                                  # #include "eval.h"
    assert evidence.text_problem(ws, f"src/eval.c: {first}") is None
    assert evidence.text_problem(ws, f"src/eval.c:1: {first}") is None
    assert evidence.text_problem(ws, f"src/eval.c: `{first}`  (the header of the evaluator)") is None
    assert "is not in line 2 of src/eval.c" in evidence.text_problem(ws, f"src/eval.c:2: {first}")
    assert "is not in src/eval.c" in evidence.text_problem(ws, "src/eval.c: #include <zlib.h>")
    assert "is not a file of the source" in evidence.text_problem(ws, "src/nope.c: -lm")
    assert evidence.text_problem(ws, "src/eval.c:1") is None
    probs = _library_problems(ws, [{"name": "z", "evidence": "src/eval.c: #include <zlib.h>"},
                                   {"name": "e", "evidence": f"src/eval.c: {first}"}], {})
    assert len(probs) == 1 and probs[0].startswith("libraries[0] (z): the evidence is a file of the source")


def test_a_file_the_spec_names_by_its_whole_path_is_part_of_the_spec(ws, tmp_path, monkeypatch):
    """A spec may hand part of its word over in a file of its own (a JSON contract next to it): cited by its whole
    path, it counts as the spec; a file the spec does not name does not."""
    named, other, spec = tmp_path / "contract.json", tmp_path / "other.json", tmp_path / "SPEC.md"
    named.write_text('{"a": 1}\n')
    other.write_text('{"b": 2}\n')
    spec.write_text(f"The API is the one in {named}.\n")
    monkeypatch.setattr(evidence, "_spec", lambda ws: spec)
    assert evidence.resolve(ws, str(named), ("spec",)) == named
    assert evidence.resolve(ws, str(other), ("spec",)) is None
    assert evidence.resolve(ws, "SPEC.md", ("spec",)) == spec


def test_a_cited_file_is_one_path_from_the_source_root_however_it_is_written(ws):
    """Every step that asks "which file does this citation name" (a found item, a link of the split, a test file's
    place, a package's manifest) gets the same answer: the path from the source root as the repo's file list has it.
    A link is the path cited, not the file it points at; a file that is not there, or not in the source, is None."""
    subprocess.run(["chmod", "-R", "u+w", str(ws.source)], check=True)          # the test edits the locked source
    (ws.source / "src" / "link.c").symlink_to("lexer.c")
    (ws.source / "srclink").symlink_to("src")
    for ref, want in (("src/lexer.c:1", "src/lexer.c"), ("./src/lexer.c:1-3", "src/lexer.c"),
                      ("src//lexer.c:1", "src/lexer.c"), ("src/./lexer.c:1", "src/lexer.c"),
                      ("`src/lexer.c:2`", "src/lexer.c"), (f"{ws.source}/src/lexer.c:1", "src/lexer.c"),
                      ("src/link.c:1", "src/link.c"), ("srclink/lexer.c:1", "srclink/lexer.c"),
                      ("src/../src/lexer.c:1", None), ("../x.c:1", None), ("src/nope.c:1", None), ("src:1", None),
                      (f"{ws.root}/x.c:1", None), (f"{ws.source}/../../etc/hostname:1", None),
                      ("src/lexer.c", None), ("", None)):
        assert evidence.source_file(ws, ref) == want, ref


def test_an_absolute_path_that_climbs_out_of_the_source_is_no_file_of_it(ws, tmp_path):
    """`<source>/../x` starts with the source's path and is not in it: the same `..` a relative path is refused for."""
    (tmp_path / "outside.txt").write_text("a\n")
    up = "/".join([".."] * len(ws.source.relative_to(tmp_path).parts))
    ref = f"{ws.source}/{up}/outside.txt:1"
    assert (ws.source / up / "outside.txt").is_file()
    assert evidence.problem(ws, ref, ("source",)) == f"{ref}: no such file in the source"


def test_a_name_is_a_whole_word_in_any_script(ws):
    """A letter is a letter whatever its script: `caf` is no word of the line `café = 1`, and `данн` none of
    `данные`. An ASCII-only rule called both found, so a citation "held" a name the line does not have."""
    subprocess.run(["chmod", "-R", "u+w", str(ws.source)], check=True)
    (ws.source / "src" / "u.py").write_text("café = 1\nданные = café + x1\n")
    for name, line, found in (("café", 1, True), ("caf", 1, False), ("данные", 2, True), ("данн", 2, False),
                              ("x1", 2, True), ("x", 2, False), ("caf", 2, False)):
        got = evidence.problem(ws, f"src/u.py:{line}", ("source",), contains=name)
        assert (got is None) == found, (name, got)
    assert evidence.word("a.b").search("x = a.b(1)") and not evidence.word("a.b").search("x = axb(1)")
