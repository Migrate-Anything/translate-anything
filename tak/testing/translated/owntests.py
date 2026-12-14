"""The tests the units of the implement step wrote to check their own code, told from the translated tests.

An implementer may add tests that show its code works (tak/phases/build/brief_implement.py), and `tak verify` runs
them. Where the target keeps its tests in files of their own (Java, Zig, C#), those are new files of the target that
the source has no test for. Each round's test command runs them with the translated tests, and a round's count read
"translated tests 73/73" when 67 of them were tests an agent wrote for its own code; the delivered repo held their
files as the product's (in a C to Java run, 10 such files next to 1 translated one, and a scan of the whole tree
by the one who received it tripped on two of them).

What tells one from the other is where a test's file comes from, not its name or its folder: a file a test unit
registered (tak/testing/translated/testunits.py: the translation of a source test file, or a probe of a package) holds
translated tests; a test in any other file of the target is a unit's own.

.tak/tests/own.json   tak: made once the fix loop is over (tak/phases/finish/step_finish.py), from the results of
                      the delivered round: {"rounds": {"<module, or empty>": n}, "files": {"<target file>":
                      {"tests": k, "passed": j}}, "own": [passed, total], "unplaced": [passed, total], "listed":
                      bool, "at"}; `files`: the files that hold tests no test unit registered; `unplaced`: the
                      tests tak knows no file for; made again when the delivered round is another one (the
                      delivery sent the code back to the fix loop)

A test reader names a test's file, or a test binary or a package (Go, Rust): for those the target's runner is asked
once which file each test is in (testmap.listed), and only then, so a target whose reader names files runs nothing
more. A test with no file known is `unplaced`: counted, in no list.

Not seen: a file of tests none of which ran in the delivered round; a probe unit's tests count as translated (a
test unit registered them). A test written inside a code file is counted, and its file is in the book, but the
delivery and the report name only the test files (`test_files`); where the profile names no place for tests, a
code file with a test inside is named with the others, and nothing here says it is code too (the deliverer reads
it).
"""

from __future__ import annotations

from pathlib import Path

from tak.core.paths import glob_path
from tak.core.util import NotJson, TakError, now, read_json, write_json
from tak.run.ws import Workspace
from tak.testing.translated import testmap, tests, testunits

UNIT = "own"            # the name of the listing in the run's logs


def book_path(ws: Workspace) -> Path:
    return testunits.tests_dir(ws.top) / "own.json"


def _delivered(w: Workspace) -> int | None:
    """The round whose code is delivered, as tak/testing/rounds.py `delivered` reads it (not imported: the rounds
    import the delivery, which reads this book)."""
    try:
        hist = (w.state.get("testfix") or {}).get("history") or []
    except TakError:                # a module with no state of its own: it measured no round
        return None
    return hist[-1]["round"] if hist else None


def _spaces(ws: Workspace) -> list[Workspace]:
    return [ws.top, *ws.top.done_spaces()]


def _rounds(ws: Workspace) -> dict[str, int]:
    """The delivered round of this run and of each done module that has one, by module ("" for the run itself)."""
    return {w.module or "": n for w in _spaces(ws) if (n := _delivered(w)) is not None}


def stale(ws: Workspace) -> bool:
    """The book is not there, or is of other rounds than the ones delivered now."""
    return load(ws).get("rounds") != _rounds(ws)


def _listing(w: Workspace) -> dict[tuple[str, str], str] | None:
    """(path, name) as a round names a test -> the target file the runner says it is in; None when the target lists
    no tests, or the runner gave no list."""
    if not testmap.runner_checked(w):
        return None
    try:
        got = testmap.listed(w, None, unit=UNIT)
    except TakError:
        return None
    if not got.get("ok") and not got.get("tests"):
        return None
    return {(t.get("path") or "", t.get("name") or ""): f for t in got.get("tests") or []
            if (f := testunits.target_rel(w, t.get("file") or ""))}


def take(ws: Workspace) -> dict:
    """Make the book from the delivered round of this run (and, in a repo split in modules, of each done module),
    and return it. A run with no delivered round, or whose round read no test, has an empty one."""
    spaces = _spaces(ws)
    registered: set[str] = set()
    for w in spaces:
        registered |= testunits.registered_files(w)
    files: dict[str, dict] = {}
    own, unplaced = [0, 0], [0, 0]
    rounds = _rounds(ws)
    asked = False
    for w in spaces:
        if (n := rounds.get(w.module or "")) is None:
            continue
        try:
            res = read_json(tests.results_path(w, n), default={})
        except NotJson:
            res = {}
        got = [t for t in (res.get("tests") if isinstance(res, dict) else None) or [] if isinstance(t, dict)]
        if not got:
            continue
        where = {i: testunits.target_rel(w, str(t.get("path") or "")) for i, t in enumerate(got)}
        if None in where.values():                  # a binary or a package for a path: the runner knows the file
            asked = True
            listing = _listing(w) or {}
            for i, t in enumerate(got):
                if where[i] is None:
                    where[i] = listing.get((str(t.get("path") or ""), str(t.get("name") or "")))
        for i, t in enumerate(got):
            f, ok = where[i], t.get("status") == "pass"
            if f is None:
                unplaced[0] += ok
                unplaced[1] += 1
            elif f not in registered:
                rec = files.setdefault(f, {"tests": 0, "passed": 0})
                rec["tests"] += 1
                rec["passed"] += ok
                own[0] += ok
                own[1] += 1
    book = {"rounds": rounds, "files": dict(sorted(files.items())), "own": own, "unplaced": unplaced,
            "listed": asked, "at": now()}
    write_json(book_path(ws), book)
    return book


def load(ws: Workspace) -> dict:
    """The book, or an empty one (a run of an older kit, or one whose fix loop is not over)."""
    try:
        b = read_json(book_path(ws), default={})
    except NotJson:
        b = {}
    return b if isinstance(b, dict) and isinstance(b.get("files"), dict) else {}


def files(ws: Workspace) -> dict[str, int]:
    """Target file -> how many tests of its ran in the delivered round, for the files that hold tests a unit wrote
    for its own code and that are still there."""
    return {f: int((r or {}).get("tests") or 0) for f, r in load(ws).get("files", {}).items()
            if (ws.top.target / f).is_file()}


def test_files(ws: Workspace) -> dict[str, int]:
    """Of `files`, the ones the deliverer and REPORT.md are told of. Where the target's profile says where its tests
    live (`test_globs`, a hint), the files there: a file elsewhere is a code file with tests written inside it (the
    way of Rust or Zig), the product's whoever wrote its tests, and a list of such files would name most of the code
    in every run and ask nothing anyone can act on. A profile that names no place (a drafted one, a run with the
    hints off): every file, and the one who reads each file tells."""
    fs = files(ws)
    globs = list(ws.profile.target.test_globs or [])
    return {f: n for f, n in fs.items() if any(glob_path(f, g) for g in globs)} if globs else fs


def split(ws: Workspace, passed: int, total: int) -> str:
    """A round's count of tests said by where its tests come from, for REPORT.md: "" when no test of the delivered
    round is a unit's own (the count is then of translated tests, as it always read)."""
    b = load(ws)
    own, un = b.get("own") or [0, 0], b.get("unplaced") or [0, 0]
    if not own[1]:
        return ""
    tr = [passed - own[0] - un[0], total - own[1] - un[1]]
    if tr[0] < 0 or tr[1] < 0:              # the book is of another round than the count: say nothing wrong
        return ""
    return (f"{tr[0]}/{tr[1]} translated from the source's tests, {own[0]}/{own[1]} written by units for their own "
            "code" + (f", {un[0]}/{un[1]} in no file tak could name" if un[1] else ""))
