"""Which module each test file belongs to (tak/source/analyze/owners.py): a code file or the split round's choice goes
straight, in every mode; for every other file tak lays out facts (the folder above it and whose code is there, the
names and files of each module its code uses) and the test-placer places it with lines tak checks (no LLM: a fake
agent answers)."""

import json
import re

import pytest
from conftest import configure, hand_in
from helpers.analyze import nxt, split_repo, units_of

from tak.cli import main
from tak.core.util import read_json, write_json
from tak.phases.table import brief
from tak.run import modulesjson
from tak.source import analyze


def pad(text: str, n: int = 40) -> str:
    return text + "".join(f"static int pad_{i};\n" for i in range(n))


C_FILES = {
    "a/a.h": "int a_init(void);\nint a_x(void);\nint a_y(void);\n",
    "a/a2.h": "int a_two(void);\n",
    "a/a.c": pad('#include "a.h"\nint a_init(void) { return 0; }\nint a_x(void) { return 1; }\n'
                 "int a_y(void) { return 2; }\nint a_two(void) { return 3; }\n"),
    "b/b.h": "int b_parse(const char *s);\nvoid b_free(int x);\n",
    "b/b.c": pad('#include "b.h"\n#include "../a/a.h"\nint b_parse(const char *s) { return a_init() + (s != 0); }\n'
                 "void b_free(int x) { (void)x; }\n"),
    "c/c.h": "int c_run(void);\n",
    "c/c.c": pad('#include "c.h"\n#include "../b/b.h"\nconst char *c_tool = "c_tool";\n'
                 "int c_run(void) { return b_parse(c_tool); }\n"),
    # includes two headers of a, one of b; uses 3 names of a and 2 of b, b's ten times: the old rule took a
    "tests/t_mix.c": ('#include "../a/a.h"\n#include "../a/a2.h"\n#include "../b/b.h"\n'
                      "int main(void) {\n  a_init(); a_x(); a_y();\n"
                      + "".join(f'  b_free(b_parse("{i}"));\n' for i in range(5)) + "  return 0;\n}\n"),
    "tests/t_c.c": '#include "../c/c.h"\nint main(void) { return c_run(); }\n',            # one module: a fact
    "tests/t_none.c": 'int main(void) { return system("c_tool --version"); }\n',   # nothing but the root folder
    "b/tests/t_b.c": "int main(void) { return 0; }\n",                                     # in b's folder: a fact
    "scripts/x.sh": "uname -s | grep Linux\n",                                             # a kept suite's files
    "scripts/y.sh": "uname -m\n",
}
C_ROLES = {"entries": [
    {"path": d, "role": "migrate", "reason": "the code", "confidence": "high"} for d in ("a/", "b/", "c/")] + [
    {"path": d, "role": "test", "reason": "tests", "confidence": "high"} for d in ("tests/", "b/tests/", "scripts/")]}
C_SUITES = {"suites": [
    {"path": "tests/", "lang": "c", "drives": "api", "strategy": "translate", "reason": "unit tests",
     "confidence": "high"},
    {"path": "b/tests/", "lang": "c", "drives": "api", "strategy": "translate", "reason": "b's tests",
     "confidence": "high"},
    {"path": "scripts/", "lang": "sh", "drives": "cli", "strategy": "keep", "runner": ["sh"],
     "reason": "platform checks", "confidence": "high"}]}
G = {"purpose": "p", "reason": "r", "confidence": "high"}
ANSWER = {"groups": [{"id": "a", "parts": ["a/"], **G}, {"id": "b", "parts": ["b/"], **G},
                     {"id": "c", "parts": ["c/"], **G}]}


def to_placer(w):
    """Links scanned, the round answered: the test-placer goes out."""
    a = nxt(w)
    assert a["action"] == "job" and "analyze scan-links" in a["cmd"]
    assert main(["analyze", "scan-links", "--ws", str(w.root)]) == 0
    a = nxt(w)
    assert [u["id"] for u in units_of(a)] == ["split.root"]
    write_json(analyze.split.answer_path(w, "root"), ANSWER)
    assert main(["verify", "split", "root", "--ws", str(w.root)]) == 0
    return nxt(w, place=False)


def line(w, f, word):
    return next(i for i, x in enumerate((w.source / f).read_text().splitlines(), 1)
                if re.search(rf"\b{word}\b", x))


def place(w, module, files=(), *, name, ev, why="it calls the code this module defines, which is what it checks",
          match=""):
    args = ["place", "assign", module, "--why", why, "--name", name, "--evidence", *ev, "--ws", str(w.root)]
    if files:
        args += ["--files", *files]
    if match:
        args += ["--match", match]
    return main(args)


def last_error(capsys):
    return capsys.readouterr().out


def test_every_open_test_file_goes_to_the_test_placer_with_its_facts(tmp_path, capsys):
    """No rule picks a module, not even a sure-looking one (a folder of one module's code, a test that calls one
    module only): tak lays the facts out and the agent places each file with a line of the test and of the code."""
    w = split_repo(tmp_path, C_FILES, C_ROLES, C_SUITES)
    root = str(w.root)
    a = to_placer(w)
    assert a["action"] == "workflow" and [(u["id"], u["agent"]) for u in units_of(a)] == [("place.1", "test-placer")]
    t = read_json(analyze.owners.table_path(w))["files"]
    # no answer yet: where a file with no answer goes (the module last in the order, a kept file nowhere), its facts
    assert {f: (r["module"], r["by"], "facts" in r) for f, r in t.items()} == {
        **{f: ("c", "last", True) for f in ("tests/t_mix.c", "tests/t_c.c", "tests/t_none.c", "b/tests/t_b.c")},
        **{f: (None, "unplaced", True) for f in ("scripts/x.sh", "scripts/y.sh")}}
    mix = t["tests/t_mix.c"]["facts"]
    assert mix["folder"] == "" and mix["folder_code"] == {"a": 3, "b": 2, "c": 2}
    assert mix["uses"]["a"]["names"] == 3 and mix["uses"]["b"] == {"names": 2, "includes": 1,
                                                                     "examples": ["b_free", "b_parse"]}
    assert t["b/tests/t_b.c"]["facts"] == {"folder": "b", "folder_code": {"b": 2}}
    assert list(t["tests/t_c.c"]["facts"]["uses"]) == ["c"]
    rows = analyze.owners.batch_rows(w, "place.1")
    # a folder's files of one kind that use the same modules are one row
    assert [(r["key"], r["files"]) for r in rows] == [
        ("b/tests/t_b.c", ["b/tests/t_b.c"]), ("scripts/", ["scripts/x.sh", "scripts/y.sh"]),
        ("tests/t_c.c", ["tests/t_c.c"]), ("tests/t_mix.c", ["tests/t_mix.c"]), ("tests/t_none.c", ["tests/t_none.c"])]
    assert all("draft" not in r and "sure" not in r and "unsure" not in r for r in rows)
    b = brief(w, "analyze", "place.1")
    assert "`facts`" in b and "tak place assign <module|none>" in b and "`a` → `b` → `c`" in b
    assert "confirm" not in b and "draft" not in b
    mixf = "tests/t_mix.c"
    call = f"{mixf}:{line(w, mixf, 'b_parse')}"
    # refused answers record nothing
    assert place(w, "zz", [mixf], name="b_parse", ev=[call, "b/b.h:1"]) == 2
    assert "[place.module]" in last_error(capsys)
    assert place(w, "b", [mixf], name="b_parse", ev=[call]) == 2                          # no line of b's code
    assert "no citation is a line of a file of b" in last_error(capsys)
    assert place(w, "b", [mixf], name="b_parse", ev=[call, "a/a.h:1"]) == 2               # a's file, not b's
    assert "no citation is a line of a file of b" in last_error(capsys)
    assert place(w, "b", [mixf], name="b_parse", ev=["b/b.h:1", "b/b.c:3"]) == 2          # no line of the test
    assert "no citation is a line of a file you place" in last_error(capsys)
    assert place(w, "b", ["c/c.c"], name="b_parse", ev=[call, "b/b.h:1"]) == 2           # not in the batch
    assert "[place.key]" in last_error(capsys)
    assert place(w, "none", ["tests/t_none.c"], name="c_tool", ev=["tests/t_none.c:1"]) == 2
    assert "only for a kept suite's file" in last_error(capsys)
    with pytest.raises(SystemExit):                                                   # no answer without a line
        main(["place", "confirm", "--files", "tests/t_c.c", "--ws", root])
    capsys.readouterr()
    assert analyze.owners.answers(w) == {}
    assert place(w, "b", [mixf], name="b_parse", ev=[call, "b/b.h:1"], why="b") == 0     # a short reason: advice
    assert "[place.why]" in last_error(capsys)
    assert main(["verify", "place", "place.1", "--ws", root]) == 1
    assert "[place.unanswered]" in w.receipt("analyze", "place.1")["errors"][0]
    # answers
    assert place(w, "b", [mixf], name="b_parse", ev=[call, "b/b.h:1"],
                 why="it checks b_parse on five inputs; a_init and friends only set up") == 0
    assert place(w, "c", ["tests/t_none.c"], name="c_tool", ev=["tests/t_none.c:1", "c/c.c:3"]) == 0
    assert place(w, "c", ["tests/t_c.c"], name="c_run", ev=["tests/t_c.c:2", "c/c.h:1"]) == 0
    assert place(w, "b", ["b/tests/t_b.c"], name="main", ev=["b/tests/t_b.c:1", "b/b.c:3"],
                 why="it lies with b's code and tests b's build, nothing else") == 0
    assert place(w, "none", ["scripts/"], name="uname", ev=["scripts/x.sh:1"],
                 why="they check the machine the suite runs on, no code of the repo") == 0
    assert main(["verify", "place", "place.1", "--ws", root]) == 0
    hand_in(w, a["label"])
    a = nxt(w)
    assert a["action"] == "review"
    md = modulesjson.modules(w)
    assert {m["id"]: m["tests"] for m in md["modules"]} == {
        "a": [], "b": ["b/tests/t_b.c", "tests/t_mix.c"], "c": ["tests/t_c.c", "tests/t_none.c"]}
    find = analyze.owners.finder(w)
    assert (find("scripts/x.sh"), find("tests/t_mix.c"), find("c/c.c")) == (None, "b", "c")
    text = analyze.base.md_path(w).read_text()
    assert "0 by a fact" in text and "6 by the test-placer agent." in text
    assert "- 2 kept test files in no module: they check the machine the suite runs on" in text
    assert {r["by"] for r in read_json(analyze.owners.table_path(w))["files"].values()} == {"agent"}


def test_a_test_file_that_is_a_link_is_cited_by_its_own_path(tmp_path, capsys):
    """The placer cites a file of its batch by the path the batch gives it. For a link that path is the link's, not
    the file it points at (which may be no file of the batch): the citation was refused as "no line of a file you
    place"."""
    (tmp_path / "repo" / "tests").mkdir(parents=True)
    (tmp_path / "repo" / "tests" / "t_link.c").symlink_to("t_c.c")
    w = split_repo(tmp_path, C_FILES, C_ROLES, C_SUITES)
    to_placer(w)
    assert "tests/t_link.c" in read_json(analyze.owners.table_path(w))["files"]
    assert place(w, "c", ["tests/t_link.c"], name="c_run", ev=["tests/t_link.c:2", "c/c.h:1"]) == 0, last_error(capsys)
    assert analyze.owners.answers(w)["tests/t_link.c"]["module"] == "c"


def test_a_batch_out_of_tries_puts_tests_last_and_kept_files_nowhere(tmp_path):
    """No answer after every try: a test to translate goes to the module last in the order (all the code it calls is
    migrated by then), a kept suite's file to no module, and the warnings book has one line for the batch."""
    from tak.run import trust
    w = split_repo(tmp_path, C_FILES, C_ROLES, C_SUITES)
    a = to_placer(w)
    for _ in range(2):
        assert [u["id"] for u in units_of(a)] == ["place.1"]
        hand_in(w, a["label"])
        a = nxt(w, place=False)
    assert a["action"] == "review"
    t = read_json(analyze.owners.table_path(w))["files"]
    assert {f: (r["module"], r["by"]) for f, r in t.items()} == {
        "tests/t_mix.c": ("c", "last"), "tests/t_c.c": ("c", "last"), "tests/t_none.c": ("c", "last"),
        "b/tests/t_b.c": ("c", "last"), "scripts/x.sh": (None, "unplaced"), "scripts/y.sh": (None, "unplaced")}
    (ln,) = [x for x in trust.lines(w) if x["unit"] == "place.1"]
    assert "a test to translate goes to the module last in the order" in ln["next"]
    assert w.receipt("analyze", "place.1")["state"] == "warned"
    text = analyze.base.md_path(w).read_text()
    assert "4 tests to translate with no answer in the module last in the order" in text
    assert "2 kept test files with no answer in no module" in text


def test_a_folder_answer_and_a_match_cover_their_files(tmp_path, capsys):
    w = split_repo(tmp_path, C_FILES, C_ROLES, C_SUITES)
    to_placer(w)
    assert place(w, "c", match="scripts/*", name="uname", ev=["scripts/x.sh:1", "c/c.c:1"]) == 0   # c/c.c:1 lacks it
    out = last_error(capsys)
    assert "[cite.name]" in out and "uname` is not on line 1" in out                   # advice, the answer is taken
    assert place(w, "none", match="scripts/*", name="uname", ev=["scripts/y.sh:1"],
                 why="platform checks only, they run no code of the repo") == 0
    assert json.loads(capsys.readouterr().out)["placed"] == ["scripts/x.sh", "scripts/y.sh"]
    assert set(analyze.owners.answers(w)) == {"scripts/x.sh", "scripts/y.sh"}


@pytest.mark.parametrize("hints", ["on", "off"])
def test_no_agent_when_every_test_is_placed_by_a_code_file_or_the_round(tmp_path, hints):
    """The split round's own choice (a group's "tests": the module-splitter's answer) is not sent again, with hints
    on or off: it is an agent's answer, not a hint (with hints off it was once lost, every file sent again)."""
    files = {k: v for k, v in C_FILES.items() if k not in ("tests/t_mix.c", "tests/t_none.c", "scripts/x.sh",
                                                           "scripts/y.sh")}
    roles = {"entries": [e for e in C_ROLES["entries"] if e["path"] != "scripts/"]}
    w = split_repo(tmp_path, files, roles, {"suites": C_SUITES["suites"][:2]})
    configure(w, hints=hints)
    assert main(["analyze", "scan-links", "--ws", str(w.root)]) == 0
    nxt(w)
    write_json(analyze.split.answer_path(w, "root"), {"groups": [
        {"id": "a", "parts": ["a/"], **G}, {"id": "b", "parts": ["b/"], "tests": ["b/tests/"], **G},
        {"id": "c", "parts": ["c/"], "tests": ["tests/t_c.c"], **G}]})
    assert main(["verify", "split", "root", "--ws", str(w.root)]) == 0
    assert nxt(w)["action"] == "review"
    assert not (analyze.owners.pdir(w) / "batches.json").exists()
    assert {m["id"]: m["tests"] for m in modulesjson.modules(w)["modules"]}["c"] == ["tests/t_c.c"]
    t = read_json(analyze.owners.table_path(w))["files"]
    assert {f: r["by"] for f, r in t.items()} == {"tests/t_c.c": "round", "b/tests/t_b.c": "round"}


def test_a_test_in_one_modules_folder_that_calls_others_is_laid_out_apart(tmp_path):
    """Files of one folder that use other modules are rows of their own: the agent sees the folder and the calls."""
    files = {**C_FILES, "b/tests/t_ab.c": '#include "../../a/a.h"\nint main(void) { return a_init(); }\n',
             "b/tests/t_bb.c": '#include "../b.h"\n#include "../../a/a.h"\nint main(void) { return a_init() + '
                               'b_parse("x"); }\n'}
    w = split_repo(tmp_path, files, C_ROLES, C_SUITES)
    to_placer(w)
    t = read_json(analyze.owners.table_path(w))["files"]
    ab = t["b/tests/t_ab.c"]["facts"]
    assert ab["folder"] == "b" and list(ab["uses"]) == ["a"] and ab["uses"]["a"]["names"] == 1
    assert sorted(t["b/tests/t_bb.c"]["facts"]["uses"]) == ["a", "b"]
    rows = {r["key"]: r["files"] for r in analyze.owners.batch_rows(w, "place.1") if r["key"].startswith("b/")}
    assert rows == {"b/tests/t_ab.c": ["b/tests/t_ab.c"], "b/tests/t_b.c": ["b/tests/t_b.c"],
                    "b/tests/t_bb.c": ["b/tests/t_bb.c"]}


PY_FILES = {
    "pkg/a/__init__.py": "",
    "pkg/a/core.py": "def a_one():\n    return 1\n\n\ndef a_two():\n    return 2\n" + "".join(
        f"\n\ndef a_pad{i}():\n    return {i}\n" for i in range(12)),
    "pkg/b/__init__.py": "",
    "pkg/b/parse.py": "from pkg.a.core import a_one\n\n\ndef b_parse(s):\n    return a_one() + len(s)\n\n\n"
                      "def b_free(x):\n    return None\n" + "".join(f"\n\ndef b_pad{i}():\n    return {i}\n"
                                                                     for i in range(12)),
    # imports a once, b once: two modules
    "tests/test_mix.py": "from pkg.a.core import a_one\nfrom pkg.b.parse import b_parse, b_free\n\n\n"
                         "def test_mix():\n    a_one()\n    assert b_parse('x') == 2\n    b_free(1)\n",
    "tests/test_a.py": "from pkg.a.core import a_one, a_two\n\n\ndef test_a():\n    assert a_one() + a_two() == 3\n",
}


def test_the_facts_read_python_imports_too(tmp_path):
    """Not a C rule: a Python test's import lines are its facts the same way. The fake Python profile reads no
    declarations (`raw`: every word of a file counts, `from` and `import` too), so its words are no names here."""
    roles = {"entries": [{"path": "pkg/", "role": "migrate", "reason": "code", "confidence": "high"},
                         {"path": "tests/", "role": "test", "reason": "tests", "confidence": "high"}]}
    suites = {"suites": [{"path": "tests/", "lang": "python", "drives": "api", "strategy": "translate",
                          "reason": "unit tests", "confidence": "high"}]}
    w = split_repo(tmp_path, PY_FILES, roles, suites, pair="fake-py-rust", budget=60)
    a = nxt(w)
    assert main(["analyze", "scan-links", "--ws", str(w.root)]) == 0
    a = nxt(w)
    bid = units_of(a)[0]["id"].split(".", 1)[1]
    parts = analyze.split.walk(w)["rounds"][bid]
    write_json(analyze.split.answer_path(w, bid), {"groups": [
        {"id": "a", "parts": [p for p in parts if "/a/" in p or p.endswith("a/")], **G},
        {"id": "b", "parts": [p for p in parts if not ("/a/" in p or p.endswith("a/"))], **G}]})
    assert main(["verify", "split", bid, "--ws", str(w.root)]) == 0
    a = nxt(w, place=False)
    assert analyze.links._links(w)["test_names"] == {}
    t = read_json(analyze.owners.table_path(w))["files"]
    assert list(t["tests/test_a.py"]["facts"]["uses"]) == ["a"]
    assert {m: v["includes"] for m, v in t["tests/test_mix.py"]["facts"]["uses"].items()} == {"a": 1, "b": 2}
    assert [u["id"] for u in units_of(a)] == ["place.1"]
