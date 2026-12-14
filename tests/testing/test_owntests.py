"""The tests units wrote for their own code, told from the translated tests by where their file comes from
(tak/testing/translated/owntests.py): a file a test unit registered holds translated tests, any other file of the
target that holds tests of the delivered round is a unit's own."""

from helpers.core import target_as

from tak.core.util import read_json, write_json
from tak.testing.translated import owntests, testmap, tests, testunits


def _round(ws, n, rows):
    """Round n is the delivered one, with these tests: (path, name, status)."""
    ws.state["testfix"] = {"round": n, "history": [{"round": n, "tests_total": len(rows),
                                                    "tests_passed": sum(1 for r in rows if r[2] == "pass")}]}
    ws.save()
    write_json(tests.results_path(ws, n), {"total": len(rows), "tests": [
        {"path": p, "name": name, "status": st} for p, name, st in rows]})


def _files(ws, *rels):
    for rel in rels:
        (ws.target / rel).parent.mkdir(parents=True, exist_ok=True)
        (ws.target / rel).write_text("// tests\n")


def test_a_test_in_a_file_no_test_unit_registered_is_a_units_own(ws, monkeypatch):
    """A C to Java run: 73 tests in 11 files read "translated tests 73/73"; one file was the translation of
    a source test, ten were tests the implement units wrote for their own code."""
    monkeypatch.setattr(testmap, "listed", lambda *a, **k: 1 / 0)       # every path is a file: the runner is not asked
    _files(ws, "tests/eval_test.rs", "tests/own_a.rs", "tests/own_b.rs")
    testunits.register(ws, "t.test_eval.c", ["tests/eval_test.rs"])
    _round(ws, 3, [("tests/eval_test.rs", "adds", "pass"), ("tests/eval_test.rs", "subs", "fail"),
                   ("tests/own_a.rs", "a1", "pass"), ("tests/own_a.rs", "a2", "pass"),
                   ("tests/own_b.rs", "b1", "fail")])
    assert owntests.stale(ws)
    b = owntests.take(ws)
    assert not owntests.stale(ws)
    assert b["rounds"] == {"": 3} and not b["listed"]
    assert b["files"] == {"tests/own_a.rs": {"tests": 2, "passed": 2}, "tests/own_b.rs": {"tests": 1, "passed": 0}}
    assert b["own"] == [2, 3] and b["unplaced"] == [0, 0]
    assert owntests.files(ws) == {"tests/own_a.rs": 2, "tests/own_b.rs": 1}
    assert owntests.split(ws, 3, 5) == ("1/2 translated from the source's tests, 2/3 written by units for their own "
                                        "code")
    # where the profile says where tests live, a file elsewhere is a code file with tests inside: not a test file
    _files(ws, "src/inline.rs")
    _round(ws, 3, [("tests/own_a.rs", "a1", "pass"), ("src/inline.rs", "tests::i", "pass")])
    assert set(owntests.take(ws)["files"]) == {"src/inline.rs", "tests/own_a.rs"}
    assert ws.profile.target.test_globs == ["**/tests/**/*.rs"] and owntests.test_files(ws) == {"tests/own_a.rs": 1}
    target_as(monkeypatch, test_globs=[])                               # no place named: every file of the book
    assert owntests.test_files(ws) == {"src/inline.rs": 1, "tests/own_a.rs": 1}
    _files(ws, "tests/own_b.rs")
    (ws.target / "tests" / "own_b.rs").unlink()                         # a file that is gone is in no list
    assert "tests/own_b.rs" not in owntests.files(ws)
    # another round is the delivered one (the delivery sent the code back to the fix loop): the book is made again
    _round(ws, 4, [("tests/eval_test.rs", "adds", "pass")])
    assert owntests.stale(ws)
    assert owntests.take(ws)["files"] == {} and owntests.split(ws, 1, 1) == ""


def test_a_test_named_by_its_package_is_placed_by_the_runners_list(ws, monkeypatch):
    """A test reader may name a test by its package or its binary, not its file (Go, Rust): the target's runner is
    asked once which file each test is in. One it does not list is in no file tak can name: counted, in no list."""
    asked = []

    def listed(w, files, unit=None):
        asked.append(files)
        return {"ok": True, "tests": [
            {"path": "example.com/calc", "name": "TestEval", "file": "eval_test.rs"},
            {"path": "example.com/calc", "name": "TestOwn", "file": "own_test.rs"}], "failed_files": {}}
    monkeypatch.setattr(testmap, "runner_checked", lambda w: True)
    monkeypatch.setattr(testmap, "listed", listed)
    _files(ws, "eval_test.rs", "own_test.rs")
    testunits.register(ws, "t.test_eval.c", ["eval_test.rs"])
    _round(ws, 0, [("example.com/calc", "TestEval", "pass"), ("example.com/calc", "TestOwn", "pass"),
                   ("example.com/calc", "TestNowhere", "pass")])
    b = owntests.take(ws)
    assert asked == [None] and b["listed"]
    assert b["files"] == {"own_test.rs": {"tests": 1, "passed": 1}} and b["own"] == [1, 1] and b["unplaced"] == [1, 1]
    assert owntests.split(ws, 3, 3) == ("1/1 translated from the source's tests, 1/1 written by units for their own "
                                        "code, 1/1 in no file tak could name")
    # a runner that gives no list: no test is placed, so none is called a unit's own
    monkeypatch.setattr(testmap, "listed", lambda *a, **k: {"ok": False, "tests": [], "error": "does not build"})
    _round(ws, 1, [("example.com/calc", "TestEval", "pass"), ("example.com/calc", "TestOwn", "pass")])
    b = owntests.take(ws)
    assert b["files"] == {} and b["own"] == [0, 0] and b["unplaced"] == [2, 2] and owntests.split(ws, 2, 2) == ""


def test_a_run_with_no_round_or_no_test_has_an_empty_book(ws):
    """Before the fix loop is over, with a round that read no test, or with a book of an older kit (none): no file
    is named and the round's count reads as it always did."""
    assert owntests.load(ws) == {} and owntests.files(ws) == {} and owntests.split(ws, 2, 2) == ""
    b = owntests.take(ws)                                               # no delivered round
    assert b["rounds"] == {} and b["files"] == {} and not owntests.stale(ws)
    _round(ws, 0, [])
    b = owntests.take(ws)
    assert b["rounds"] == {"": 0} and b["files"] == {} and owntests.split(ws, 0, 0) == ""
    owntests.book_path(ws).write_text("not json")                       # a broken book reads as none
    assert owntests.load(ws) == {} and owntests.files(ws) == {}
    assert read_json(tests.results_path(ws, 0))["tests"] == []


def test_a_translated_test_file_that_moved_is_still_a_translated_one(ws, monkeypatch):
    """The agent of the test-fix loop moves a translated test file to another folder. Its registered path names no
    file any more: read by that path alone, its tests counted as tests a unit wrote for its own code, and the
    deliverer was told the file holds nothing of the product. The move is read from the target's history
    (tak/run/moved.py), so the file is the test unit's under the path it has now."""
    from tak.testing.target import tfiles
    from tak.testing.translated import writers
    monkeypatch.setattr(testmap, "listed", lambda *a, **k: 1 / 0)
    _files(ws, "tests/own_a.rs")
    (ws.target / "tests" / "eval_test.rs").write_text("".join(f"#[test] fn eval_{i}() {{ assert!(true); }}\n"
                                                              for i in range(30)))
    testunits.register(ws, "t.test_eval.c", ["tests/eval_test.rs"])
    ws.set_phase("testfix")
    tfiles.snapshot(ws, "tak: test round 0")
    (ws.target / "tests" / "core").mkdir()
    (ws.target / "tests" / "eval_test.rs").rename(ws.target / "tests" / "core" / "eval_test.rs")
    tfiles.snapshot(ws, "tak: test round 1")
    _round(ws, 1, [("tests/core/eval_test.rs", "eval_0", "pass"), ("tests/core/eval_test.rs", "eval_1", "fail"),
                   ("tests/own_a.rs", "a1", "pass")])
    b = owntests.take(ws)
    assert b["files"] == {"tests/own_a.rs": {"tests": 1, "passed": 1}} and b["own"] == [1, 1]
    assert owntests.split(ws, 2, 3) == "1/2 translated from the source's tests, 1/1 written by units for their own code"
    assert testunits.registered_unit_files(ws, "t.test_eval.c") == ["tests/core/eval_test.rs"]
    write_json(testunits.inventory_path(ws), {"units": [{"id": "t.test_eval.c", "source_files": ["tests/test_eval.c"]}]})
    assert writers.writer_of(ws, "tests/core/eval_test.rs")["unit"] == "t.test_eval.c"     # `tak who` says so
