"""Delivery: the target put back inside a copy of the source repo, as a contract asks (simulated agent)."""

import json
import os
import shutil
import subprocess
import sys

import pytest
from conftest import ROOT, profiles_at
from helpers.flow import nxt, units_of

from tak.cli import main
from tak.core.paths import glob_part
from tak.core.util import TakError, read_json, write_json
from tak.phases.table import brief
from tak.run import delivercontract, trust
from tak.testing import deliver

SOURCE_INSTALL = """set -e
test -f src/eval.c
test "$DELIVER_TEST" = 1
mkdir -p "$1/bin" "$1/include" "$1/lib"
printf '#!/bin/sh\\necho c\\n' > "$1/bin/tool"; chmod +x "$1/bin/tool"
cp src/eval.h "$1/include/eval.h"
echo lib > "$1/lib/libcalc.so.1"; ln -s libcalc.so.1 "$1/lib/libcalc.so"
"""

CONTRACT = """[deliver]
place = "rust"
delete = ["**/*.c", "src/*.h"]
keep = ["src/eval.h"]
ignore = ["build/"]
env = { DELIVER_TEST = "1" }

[[deliver.build]]
name = "main"
commands = ["sh install.sh {prefix}"]
checks = ["test -x {prefix}/bin/tool"]
"""


def tak(ws, *args):
    return main([*args, "--ws", str(ws.root)])


def contract_ws(ws, text=CONTRACT, source_install=SOURCE_INSTALL):
    (ws.source / "install.sh").write_text(source_install)
    c = ws.root.parent / "contract.toml"
    c.write_text(text)
    assert main(["init", str(ws.source), "--pair", "fake-rust", "--out", str(ws.root), "--deliver", str(c)]) == 0
    (ws.target / "Cargo.toml").write_text('[package]\nname = "calc"\n')
    (ws.target / "src").mkdir(exist_ok=True)
    (ws.target / "src" / "lib.rs").write_text("pub fn eval() {}\n")
    ws.set_phase("deliver")
    return ws


def install(prefix_cmds: str) -> str:
    return "set -e\ntest -f rust/src/lib.rs\n" + prefix_cmds


GOOD = install('mkdir -p "$1/bin" "$1/include" "$1/lib"\n'
               'printf \'#!/bin/sh\\necho c\\n\' > "$1/bin/tool"; chmod +x "$1/bin/tool"\n'
               'cp src/eval.h "$1/include/eval.h"\n'
               'echo lib > "$1/lib/libcalc.so.1"; ln -s libcalc.so.1 "$1/lib/libcalc.so"\n')


def test_contract_errors(tmp_path, ws):
    bad = {"place": "../x", "delete": ["/abs"], "timeout": 0, "biuld": [],
           "build": [{"name": "a", "commands": []}, {"name": "a", "commands": ["x"], "chekcs": []}]}
    errs = delivercontract.contract_errors(bad)
    assert any("'biuld'" in e and "'build'" in e for e in errs)
    errs = delivercontract.contract_errors({k: v for k, v in bad.items() if k != "biuld"})
    assert any("place" in e for e in errs) and any("delete" in e for e in errs) and any("timeout" in e for e in errs)
    assert not any("needs commands" in e for e in errs) and any("used twice" in e for e in errs)   # optional now
    assert any("'chekcs'" in e for e in errs)
    assert any("at least one" in e for e in delivercontract.contract_errors({}))
    # a pattern that climbs out of the repo matches no path of it: refused like `place`, not taken and never matched
    ok = {"build": [{"name": "a", "commands": ["x"]}]}
    assert delivercontract.contract_errors({**ok, "delete": ["build/", "a..b/*.c"], "ignore": ["**/*.o"]}) == []
    for k in ("delete", "keep", "ignore"):
        errs = delivercontract.contract_errors({**ok, k: ["../build"]})
        assert len(errs) == 1 and f"[deliver] {k}: each entry is a pattern relative to the repo root" in errs[0], k
        assert delivercontract.contract_errors({**ok, k: ["src/../../x"]}), k
    c = tmp_path / "c.toml"
    c.write_text(CONTRACT.replace('keep = ["src/eval.h"]', 'keep = ["src/nothing.h"]'))
    with pytest.raises(TakError, match="matches no file"):
        delivercontract.load_contract(c, ws.source)
    # a bad contract stops `tak init`, before anything runs
    assert main(["init", str(ws.source), "--pair", "fake-rust", "--out", str(tmp_path / "o2"), "--deliver", str(c)]) != 0
    assert not (tmp_path / "o2" / ".tak").exists()


def test_patterns():
    m = glob_part
    assert m("src/a.c", "**/*.c") and m("a.c", "**/*.c") and m("a.c", "*.c") and m("x/y/a.c", "*.c")
    assert m("build/x/y.o", "build/") and m("sub/build/y.o", "build") and not m("builder/y", "build")
    assert m("src/eval.h", "src/eval.h") and not m("lib/eval.h", "src/eval.h")
    assert m("build-shared/CMakeCache.txt", "build-*/")


def _lists(delete, keep):
    return {"delete": delete, "keep": keep}


def test_a_keep_name_does_not_reach_into_a_folder_the_contract_deletes_whole():
    """A real contract deleted `third_party/**` and kept `LICENSE` and `examples`, meant for the repo's root. The two
    names (no `/`: a name at any depth) also matched six files deep in the deleted folder, and keep always won: the
    deliverer deleted the folder, the check said "the contract keeps it, but it is gone" for the six, and no
    delivery could pass. A `keep` name now stops at a folder `delete` removes as a whole, however that is written."""
    K, D = delivercontract._kept, delivercontract._deletes
    for whole in ("third_party", "third_party/", "third_party/*", "third_party/**", "third_party/**/*"):
        c = _lists([whole, "*.cpp"], ["LICENSE", "examples"])
        for f in ("LICENSE", "examples/a.c", "examples/x/b.cpp", "examples"):
            assert K(c, f) and not D(c, f), (whole, f)
        for f in ("third_party/LICENSE", "third_party/json/LICENSE", "third_party/r/examples/m.cpp",
                  "third_party/r/examples"):                      # a folder's path has its files' answer
            assert not K(c, f) and D(c, f), (whole, f)
    # an entry with a `/` says where it is, and wins as ever: a file out of a deleted folder, or every depth
    c = _lists(["src", "vendor"], ["src/api.h", "**/LICENSE"])
    assert K(c, "src/api.h") == "src/api.h" and D(c, "src/b.c") == "src" and not D(c, "src/api.h")
    assert K(c, "vendor/x/LICENSE") and K(c, "LICENSE") and D(c, "vendor/x/x.c") == "vendor"
    # the outermost match of the name is the one that counts: a kept folder above the deleted one keeps it all
    c = _lists(["third_party", "vendor"], ["doc", "examples", "vendor", "*.md"])
    assert K(c, "doc/third_party/x.js") and K(c, "examples/third_party/examples/x") and K(c, "vendor/x/y.c")
    assert K(c, "README.md") and K(c, "notes/a.md") and D(c, "third_party/x/README.md") == "third_party"
    # "delete everything" leaves the names of the root, and a kept folder whole
    for everything in ("*", "**"):
        c = _lists([everything], ["LICENSE", "docs"])
        assert K(c, "LICENSE") and K(c, "docs/a/b.md") and D(c, "src/LICENSE") and D(c, "src/a.c"), everything


def test_the_files_both_lists_match_on_purpose_are_kept_as_before():
    """What must not change: the 13 files of seven real contracts that match both lists and are meant to stay. No
    folder above them is deleted whole (`*.h` and `Makefile` name files), or the kept folder is the one above, or
    the `delete` pattern is read from the root and names another folder."""
    K, D = delivercontract._kept, delivercontract._deletes
    c = _lists(["*.h", "*.cpp", "*.inc", "Makefile", ".travis.yml", "third_party/**"],
               ["src/cmark.h", "zlib.h", "test_cmd", "case_studies", "doc"])
    for f in ("src/cmark.h", "zlib.h", "test_cmd/help.golden.stdout.cpp", "case_studies/fractal/Makefile",
              "case_studies/fractal/tilegen/mandelbrot.cpp", "doc/_includes/demo.inc",
              "doc/third_party/MathJax/.travis.yml"):
        assert K(c, f) and not D(c, f), f
    assert D(c, "src/node.h") == "*.h" and D(c, "cmd/main.cpp") == "*.cpp" and D(c, "third_party/a/b.txt")
    assert delivercontract.overridden(c, ["src/cmark.h", "zlib.h", "test_cmd/a.cpp", "third_party/a/b.txt"]) == []
    assert delivercontract.overridden(_lists(["third_party/**"], ["LICENSE"]), ["LICENSE", "third_party/a/LICENSE"]) \
        == [("third_party/a/LICENSE", "LICENSE", "third_party/**")]


def test_the_rule_of_the_two_lists_is_the_same_on_every_python(monkeypatch):
    """`x/**` matches the folder x itself from Python 3.13 on (PurePath.full_match) and not before: the rule asks
    for the pattern's folder too, so a file right under a deleted folder has one answer."""
    from tak.core import paths
    real = paths.glob_path
    table = [(_lists([d], ["LICENSE", "examples", "src/api.h"]), f)
             for d in ("third_party/**", "third_party/*", "third_party", "src/**", "**/gen/**")
             for f in ("LICENSE", "third_party/LICENSE", "third_party/a/LICENSE", "third_party/examples/x", "src/api.h",
                       "src/LICENSE", "a/gen/LICENSE", "a/gen/b/LICENSE", "gen/LICENSE", "doc/third_party/LICENSE")]

    def answers():
        delivercontract._folder_deleted.cache_clear()
        return [(bool(delivercontract._kept(c, f)), bool(delivercontract._deletes(c, f))) for c, f in table]
    old = answers()
    newer = lambda rel, pat: real(rel, pat) or (pat.endswith("/**") and real(rel, pat[:-3]))
    monkeypatch.setattr(paths, "glob_path", newer)
    monkeypatch.setattr(delivercontract, "glob_path", newer)
    assert answers() == old
    delivercontract._folder_deleted.cache_clear()
    c = _lists(["third_party/**"], ["LICENSE"])
    assert not delivercontract._kept(c, "third_party/LICENSE") and delivercontract._kept(c, "doc/third_party/LICENSE")


def test_init_says_what_a_keep_name_lost_and_refuses_one_that_keeps_nothing(ws, tmp_path, capsys):
    """The writer of a contract learns at `tak init` which reading tak took. A `keep` name whose every file is under
    a folder the contract deletes whole keeps nothing: the line does nothing, so init stops with the way to write
    it. One that still keeps a file elsewhere is taken, and the files it lost are said (a warning of init, a note,
    .tak/deliver/overridden.json): nothing is stopped."""
    for rel in ("vendor/z/LICENSE", "vendor/z/z.c"):
        (ws.source / rel).parent.mkdir(parents=True, exist_ok=True)
        (ws.source / rel).write_text("of another project\n")
    text = CONTRACT.replace('delete = ["**/*.c", "src/*.h"]', 'delete = ["**/*.c", "src/*.h", "vendor/**"]') \
        .replace('keep = ["src/eval.h"]', 'keep = ["src/eval.h", "LICENSE"]')
    c = tmp_path / "c.toml"
    c.write_text(text)
    with pytest.raises(TakError, match=r"keep: 'LICENSE' keeps no file.*`vendor/z/LICENSE`.*'vendor/\*\*'.*`\*\*/LICENSE`"):
        delivercontract.load_contract(c, ws.source)
    assert main(["init", str(ws.source), "--pair", "fake-rust", "--out", str(tmp_path / "o2"), "--deliver", str(c)]) != 0
    assert not (tmp_path / "o2" / ".tak").exists()
    (ws.source / "LICENSE").write_text("the repo's own\n")
    capsys.readouterr()
    assert main(["init", str(ws.source), "--pair", "fake-rust", "--out", str(ws.root), "--deliver", str(c)]) == 0
    out = json.loads(capsys.readouterr().out)
    ws._state = None                                         # init wrote the state: read it again
    (w,) = out["warnings"]
    assert w.startswith("delivery contract: 1 file of the source match a name `keep` lists (`LICENSE`) but are inside "
                        "a folder `delete` removes whole (`vendor/**`): the contract deletes them (`vendor/z/LICENSE`;")
    assert "`**/<name>` for every depth" in w
    assert read_json(delivercontract.overridden_path(ws)) == {"files": [["vendor/z/LICENSE", "LICENSE", "vendor/**"]]}
    assert [n for n in ws.state["notes"] if n["msg"] == w and n["level"] == "info"]
    # a contract with no such file says nothing, and takes the book of the one before away
    c.write_text(text.replace('"vendor/**"', '"vendor/z/z.c"'))
    assert main(["init", str(ws.source), "--pair", "fake-rust", "--out", str(ws.root), "--deliver", str(c)]) == 0
    assert "warnings" not in json.loads(capsys.readouterr().out)
    assert not delivercontract.overridden_path(ws).exists() and delivercontract.overridden_line(ws) == ""


def test_a_delivery_that_deletes_a_whole_folder_passes_with_a_kept_name_inside_it(ws, tmp_path):
    """The run that showed it: the deliverer deleted the folder the contract deletes, and its check failed three
    times on the licence files in it. The check, tak's own copy of a test round and the report now read one rule:
    the folder gone passes, and a file of it left behind is one "the contract deletes"."""
    for rel in ("vendor/z/LICENSE", "vendor/z/z.c", "LICENSE"):
        (ws.source / rel).parent.mkdir(parents=True, exist_ok=True)
        (ws.source / rel).write_text("a licence\n")
    contract_ws(ws, CONTRACT.replace('delete = ["**/*.c", "src/*.h"]', 'delete = ["**/*.c", "src/*.h", "vendor/**"]')
                .replace('keep = ["src/eval.h"]', 'keep = ["src/eval.h", "LICENSE"]'))
    assert tak(ws, "deliver", "baseline") == 0
    nxt(ws)
    d = delivercontract.delivered(ws)
    assert (d / "vendor/z/LICENSE").exists()                 # the delivered repo starts as the source: the deliverer deletes
    t = tmp_path / "round"
    deliver.place._assemble(ws, delivercontract.contract(ws), t, ws.source, delete=True)
    assert not (t / "vendor").exists() and (t / "LICENSE").exists()      # the folder too: the deliverer's `rm -rf`
    assert (t / "src/eval.h").exists() and not (t / "src/eval.c").exists()
    for f in [*d.rglob("*.c"), d / "src/lexer.h", d / "src/parser.h"]:
        f.unlink()
    (d / "install.sh").write_text(GOOD)
    assert tak(ws, "verify", "deliver") == 1
    (e,) = ws.receipt("deliver", "deliver")["errors"]
    assert "1 files the contract deletes are still there: ['vendor/z/LICENSE']" in e
    shutil.rmtree(d / "vendor")
    assert tak(ws, "verify", "deliver") == 0
    (d / "LICENSE").unlink()                                 # the root's own is still the contract's to keep
    assert tak(ws, "verify", "deliver") == 1
    assert any("LICENSE: the contract keeps it, but it is gone" in e for e in ws.receipt("deliver", "deliver")["errors"])
    line = next(x for x in deliver.report.section(ws) if x.startswith("The delivered repo is"))
    assert "Of the contract's two lists: 1 file of the source match a name `keep` lists (`LICENSE`)" in line


@pytest.mark.parametrize("keep", [["src/eval.h"], ["src/eval.h", "*.md"]])
def test_a_round_s_tree_holds_no_folder_the_deletes_left_without_a_file(ws, tmp_path, keep):
    """tak's own copy of a test round left out each file the contract deletes and kept the folders, empty: a real
    contract's check "this folder must not exist" failed in every round on seven of them, and the fix loop ended
    with a failure no code could fix. The deliverer's `rm -rf` leaves none, nor does git. Both ways tak deletes
    are read: the copy that skips a path (no glob in `keep`), and file by file after it (a glob in `keep`). A
    folder with no file that no delete touched stays, as the source has it."""
    for rel in ("vendor/z/z.c", "vendor/z/LICENSE", "gen/a.c", "gen/deep/b.c", "mixed/a.c", "mixed/notes.txt",
                "links/a.c", "README.md"):
        (ws.source / rel).parent.mkdir(parents=True, exist_ok=True)
        (ws.source / rel).write_text("text\n")
    (ws.source / "links" / "cur").symlink_to("a.c")         # a link to a file the contract deletes: deleted with it
    (ws.source / "vendor" / "sub").mkdir()                  # empty in the source, inside a folder deleted whole
    (ws.source / "spare").mkdir()                           # empty in the source, and no delete names it
    contract_ws(ws, CONTRACT.replace('delete = ["**/*.c", "src/*.h"]',
                                     'delete = ["**/*.c", "src/*.h", "vendor/**", "links/**"]')
                .replace('keep = ["src/eval.h"]', f"keep = {json.dumps(keep)}"))
    c = delivercontract.contract(ws)
    t = tmp_path / "round"
    deliver.place._assemble(ws, c, t, ws.source, delete=True)
    assert not [x for x in ("vendor", "gen", "links") if (t / x).exists() or (t / x).is_symlink()]
    assert sorted(q.name for q in (t / "mixed").iterdir()) == ["notes.txt"]
    assert (t / "spare").is_dir() and not any((t / "spare").iterdir())
    assert (t / "src/eval.h").exists() and (t / "rust/src/lib.rs").exists() and (t / "README.md").exists()
    assert not [q for q in t.rglob("*") if q.is_dir() and not q.is_symlink() and q.name != "spare"
                and not any(q.iterdir())]
    # the delivered repo itself keeps what the contract deletes, for the deliverer: no folder goes there
    k = tmp_path / "kept"
    deliver.place._assemble(ws, c, k, ws.source)
    assert (k / "vendor/z/z.c").exists() and (k / "vendor/sub").is_dir() and (k / "links/cur").is_symlink()


def test_no_contract_goes_to_report(ws):
    ws.set_phase("deliver")
    a = nxt(ws)
    assert ws.state["phase"] == "report" and "report" in a["cmd"]
    assert not delivercontract.delivered(ws).exists()


def test_a_file_of_the_repo_where_the_target_has_a_folder_gives_way_and_a_kept_file_never_does(ws):
    """The target's files are placed over the repo's. The repo has a FILE `rust/extra` where the target has a folder
    `extra/`: the copy stopped on FileExistsError (the folder could not be made). And the other way round, a target
    FILE `docs` over the repo's folder `rust/docs/` took the whole folder away, a file the contract keeps with it:
    "keep wins" held for a kept file itself, not for one under a folder the target replaces."""
    for rel, text in {"rust/extra": "a file of the repo\n", "rust/docs/README": "kept\n", "rust/docs/old.txt": "x\n",
                      "rust/notes/a.txt": "not kept\n"}.items():
        (ws.source / rel).parent.mkdir(parents=True, exist_ok=True)
        (ws.source / rel).write_text(text)
    contract_ws(ws, CONTRACT.replace('keep = ["src/eval.h"]', 'keep = ["src/eval.h", "rust/docs/README"]'))
    for rel, text in {"extra/mod.rs": "pub fn x() {}\n", "docs": "a file of the target\n",
                      "notes": "a file of the target\n"}.items():
        (ws.target / rel).parent.mkdir(parents=True, exist_ok=True)
        (ws.target / rel).write_text(text)
    t = ws.root.parent / "tree"
    p = deliver.place._assemble(ws, delivercontract.contract(ws), t, ws.source)
    assert (t / "rust/extra/mod.rs").read_text() == "pub fn x() {}\n" and p["files"]["rust/extra/mod.rs"] == "extra/mod.rs"
    assert "rust/extra" in p["replaced"]                                 # the repo's file, named once
    assert (t / "rust/docs/README").read_text() == "kept\n" and (t / "rust/docs/old.txt").exists()
    assert "rust/docs" in p["skipped"] and "rust/docs" not in p["files"]
    assert (t / "rust/notes").read_text() == "a file of the target\n" and "rust/notes" in p["replaced"]   # as before


def test_deliver_flow(ws, tmp_path):
    contract_ws(ws)
    assert delivercontract.contract_path(ws).read_text() == CONTRACT
    a = nxt(ws)
    assert a["action"] == "job" and "deliver baseline" in a["cmd"]
    assert tak(ws, "deliver", "baseline") == 0
    base = read_json(delivercontract.baseline_path(ws, "main"))
    assert base["ok"] and base["tree"] == {"bin/tool": "exec", "include/eval.h": "file", "lib/libcalc.so.1": "file",
                                           "lib/libcalc.so": "link:libcalc.so.1"}

    a = nxt(ws)
    assert [(u["id"], u["agent"]) for u in units_of(a)] == [("deliver", "deliverer")]
    d = delivercontract.delivered(ws)
    assert (d / "rust" / "src" / "lib.rs").exists() and (d / "src" / "eval.c").exists() and (d / ".git").is_dir()
    assert deliver.place.placed(ws)["files"]["rust/src/lib.rs"] == "src/lib.rs"
    b = brief(ws, "deliver", "deliver")
    assert "bin/tool  (exec)" in b and "sh install.sh {prefix}" in b and "test -x {prefix}/bin/tool" in b
    assert "### `build.style`" in b.split("\n## Hints\n")[1] and "deliver.library" not in b   # no shared library
    assert str(d) in b

    # the old files are still there: no build runs
    assert tak(ws, "verify", "deliver") == 1
    rec = ws.receipt("deliver", "deliver")
    assert any("still there" in e and "src/lexer.c" in e for e in rec["errors"]) and not rec["builds"]
    for f in ("lexer.c", "lexer.h", "parser.c", "parser.h", "eval.c", "main.c"):
        (d / "src" / f).unlink()
    (d / "tests" / "test_eval.c").unlink()
    (d / "src" / "eval.h").write_text("changed\n")
    (d / "rust" / "src" / "lib.rs").write_text("pub fn other() {}\n")
    assert tak(ws, "verify", "deliver") == 1
    errs = ws.receipt("deliver", "deliver")["errors"]
    assert any("src/eval.h" in e and "changed" in e for e in errs)
    assert any("rust/src/lib.rs" in e and "code changed" in e for e in errs)
    (d / "src" / "eval.h").write_bytes((ws.source / "src" / "eval.h").read_bytes())
    (d / "rust" / "src" / "lib.rs").write_text("pub fn eval() {}\n")

    # the old install script still needs the C code
    assert tak(ws, "verify", "deliver") == 1
    errs = ws.receipt("deliver", "deliver")["errors"]
    assert any("command `sh install.sh" in e and "failed" in e for e in errs)

    # a missing link, an extra file, a program that lost its executable bit (and so its check)
    (d / "install.sh").write_text(GOOD.replace('; ln -s libcalc.so.1 "$1/lib/libcalc.so"', "")
                                  .replace('chmod +x "$1/bin/tool"', 'touch "$1/bin/extra"'))
    assert tak(ws, "verify", "deliver") == 1
    errs = ws.receipt("deliver", "deliver")["errors"]
    assert any("missing" in e and "lib/libcalc.so" in e for e in errs)
    assert any("does not install" in e and "bin/extra" in e for e in errs)
    assert any("check `test -x" in e for e in errs)
    assert any("give the reason in" in e and str(deliver.commands.notes_path(ws)) in e for e in errs)
    # each difference from the source's build passes with the deliverer's reason; the contract's check still runs
    write_json(deliver.commands.notes_path(ws), {"lib/libcalc.so": "gone", "bin/extra": "new", "bin/tool": "a script now"})
    assert tak(ws, "verify", "deliver") == 1
    rec = ws.receipt("deliver", "deliver")
    assert not [e for e in rec["errors"] if e.startswith("[deliver.tree]")] and any("check `test -x" in e
                                                                                    for e in rec["errors"])
    assert rec["builds"]["main"]["tree"] == {"reason": ["bin/extra", "bin/tool", "lib/libcalc.so"]}
    deliver.commands.notes_path(ws).unlink()
    (d / "install.sh").write_text(GOOD)
    (d / "build").mkdir()
    (d / "build" / "junk.o").write_text("left by a build\n")          # ignored: not in the clean copy
    # a std_only run: build glue that pulls a crate fails the delivery (the user's word); the code's own are its
    # units', not the deliverer's
    st = read_json(ws.state_path)
    st["config"]["std_only"] = True
    write_json(ws.state_path, st)
    ws._state = None
    (d / "glue").mkdir()
    (d / "glue" / "Cargo.toml").write_text('[package]\nname = "glue"\n[build-dependencies]\ncmake = "0.1"\n')
    assert tak(ws, "verify", "deliver") != 0
    errs = ws.receipt("deliver", "deliver")["errors"]
    assert [e for e in errs if e.startswith("[std_only] ")] == [
        ("[std_only] glue/Cargo.toml depends on `cmake`: the delivery adds a package from outside the workspace; "
         "this run allows none (std_only)")]
    assert ws.receipt("deliver", "deliver")["builds"]["main"]["ok"]        # the builds still ran
    shutil.rmtree(d / "glue")
    st["config"]["std_only"] = False
    write_json(ws.state_path, st)
    ws._state = None
    assert tak(ws, "verify", "deliver") == 0
    assert not (delivercontract.ddir(ws) / "work" / "delivered-main" / "build").exists()

    a = nxt(ws)
    assert ws.state["phase"] == "report" and "report" in a["cmd"]
    log = subprocess.run(["git", "-C", str(d), "log", "--format=%s"], capture_output=True, text=True, check=False).stdout
    assert "tak: delivered" in log
    assert "build/" not in subprocess.run(["git", "-C", str(d), "ls-files"], capture_output=True, text=True, check=False).stdout

    # export: never into the locked source; a folder with files must be a git repo
    with pytest.raises(TakError, match="locked"):
        deliver.check.export(ws, ws.source)
    assert tak(ws, "report") == 0
    rep = (ws.root / "REPORT.md").read_text()
    assert "## Delivery" in rep and "It passed its check" in rep and "| `main` | 4 paths | ok, 4 paths |" in rep
    plain = tmp_path / "plain"
    plain.mkdir()
    (plain / "x").write_text("x")
    with pytest.raises(TakError, match="not a git repo"):
        deliver.check.export(ws, plain)
    dest = tmp_path / "dest"
    (dest / ".git").mkdir(parents=True)
    (dest / "src").mkdir()
    (dest / "src" / "old.c").write_text("old\n")
    (dest / "build").mkdir()
    (dest / "build" / "keep.o").write_text("ignored: stays\n")
    assert tak(ws, "deliver", "export", str(dest)) == 0
    assert not (dest / "src" / "old.c").exists() and (dest / "rust" / "src" / "lib.rs").exists()
    assert (dest / "src" / "eval.h").exists() and (dest / ".git").is_dir() and (dest / "build" / "keep.o").exists()
    assert (dest / "install.sh").read_text() == GOOD and not (dest / "tests").exists()
    with pytest.raises(TakError, match="outside the workspace"):
        deliver.check.export(ws, ws.root / "x")

    # a path the source's build never installed, with its reason: it passes, and REPORT.md says why
    (d / "install.sh").write_text(GOOD + 'touch "$1/include/eval.d.ts"\n')
    assert tak(ws, "verify", "deliver") == 1
    write_json(deliver.commands.notes_path(ws), {"include/eval.d.ts": "the typed API's declarations"})
    assert tak(ws, "verify", "deliver") == 0
    assert tak(ws, "report") == 0
    rep = (ws.root / "REPORT.md").read_text()
    assert "- `main`: `include/eval.d.ts`: the typed API's declarations" in rep
    assert "the same paths as the source's (or another, with the deliverer's reason above)" in rep


def test_the_install_tree_takes_a_reason_against_the_source_s_build_only():
    want = {"a": "file", "b": "exec", "c": "file"}
    have = {"b": "file", "c": "file", "d": "file"}
    probs, given = deliver.install.tree_problems(want, have)
    assert len(probs) == 3 and given == [] and "give the reason" in probs[-1]
    probs, given = deliver.install.tree_problems(want, have, why={"a": "x", "b": "y", "d": "z"}, where="notes.json")
    assert probs == [] and given == ["a", "b", "d"]
    probs, given = deliver.install.tree_problems(want, have, why={"a": "x"}, where="notes.json")
    assert given == ["a"] and not any("missing" in p for p in probs) and "in notes.json" in probs[-1]
    # the contract's install list is the user's word: no reason passes it, nor is one asked for
    probs, given = deliver.install.tree_problems(want, have, "the contract's `install` list", {"a": "x", "b": "y", "d": "z"})
    assert len(probs) == 3 and given == [] and not any("reason" in p for p in probs)


def _measures(ws):
    """A target with a difftest driver (named by its program), two acceptance snippets (one of them a file a plan unit
    owns: the product's), and a real program whose files are the product's."""
    from tak.testing.acceptance import base as acc
    from tak.testing.diff import difftest
    for f in ("src/bin/dump.rs", "examples/acc_x.rs", "examples/real.rs"):
        (ws.target / f).parent.mkdir(parents=True, exist_ok=True)
        (ws.target / f).write_text("fn main() {}\n")
    write_json(difftest.dt_dir(ws) / "config.json", {
        "source_build": "", "target_build": "",
        "programs": {"calc": {"source": "calc", "target": "target/release/calc", "target_files": []},
                     "dump": {"source": "dump", "target": "target/release/dump", "api_dump": True,
                              "target_files": ["src/bin/"]}}})
    write_json(acc.cases_dir(ws) / "x.json", {"id": "x", "target_snippet": "examples/acc_x.rs"})
    write_json(acc.cases_dir(ws) / "real.json", {"id": "real", "target_snippet": "./examples/real.rs"})


def test_the_measure_files_are_left_out_of_the_delivery(ws, tmp_path, monkeypatch):
    """Exclude measurement drivers and snippets from delivery unless the deliverer restores them with a reported reason."""
    from tak.units import plan as uplan
    contract_ws(ws)
    _measures(ws)
    monkeypatch.setattr(uplan, "file_owners", lambda w: {"src/lib.rs": "ROOT__lib", "examples/real.rs": "ROOT__ex"})
    assert deliver.place.measure_files(ws) == {"src/bin/": "the difftest driver `dump`",
                                         "examples/acc_x.rs": "the snippet of acceptance case `x`"}
    assert tak(ws, "deliver", "baseline") == 0
    nxt(ws)
    d = delivercontract.delivered(ws)
    p = deliver.place.placed(ws)
    assert not (d / "rust" / "src" / "bin").exists() and not (d / "rust" / "examples" / "acc_x.rs").exists()
    assert (d / "rust" / "src" / "lib.rs").exists() and (d / "rust" / "examples" / "real.rs").exists()
    assert p["measure"] == {"rust/src/bin/dump.rs": "the difftest driver `dump`",
                            "rust/examples/acc_x.rs": "the snippet of acceptance case `x`"}
    assert "rust/src/bin/dump.rs" not in p["files"] and p["files"]["rust/examples/real.rs"] == "examples/real.rs"
    assert (ws.target / "src" / "bin" / "dump.rs").exists()                 # the rounds still run them
    b = brief(ws, "deliver", "deliver")
    assert "only for the kit's measures" in b and "`rust/src/bin/dump.rs`: the difftest driver `dump`" in b

    # put back with no reason: advice; with one: none
    shutil.copy2(ws.target / "examples" / "acc_x.rs", d / "rust" / "examples" / "acc_x.rs")
    tak(ws, "verify", "deliver")
    lint = ws.receipt("deliver", "deliver").get("lint") or []
    assert any("[deliver.measure_file]" in x["text"] and "rust/examples/acc_x.rs" in x["text"] for x in lint)
    write_json(deliver.commands.notes_path(ws), {"rust/examples/acc_x.rs": "the user asks for the examples"})
    tak(ws, "verify", "deliver")
    assert not any("measure_file" in x["text"] for x in ws.receipt("deliver", "deliver").get("lint") or [])
    sec = "\n".join(deliver.report.section(ws))
    assert "1 files of the target are only for the kit's measures" in sec and "`rust/src/bin/dump.rs`" in sec
    assert "The deliverer put `rust/examples/acc_x.rs` back: the user asks for the examples." in sec
    assert deliver.report.measure_section(ws) == []                                # a contract: the Delivery says it

    # a split repo's mixed tree may hold a driver: it goes, a file of the source at the same path stays
    start = tmp_path / "start"
    shutil.copytree(ws.source, start, ignore=shutil.ignore_patterns(".git"))
    (start / "rust" / "src" / "bin").mkdir(parents=True)
    (start / "rust" / "src" / "bin" / "dump.rs").write_text("fn main() {}\n")
    deliver.place._assemble(ws, delivercontract.contract(ws), tmp_path / "mixed", start)
    assert not (tmp_path / "mixed" / "rust" / "src" / "bin").exists()       # nor the folder it leaves empty
    assert (tmp_path / "mixed" / "rust" / "src" / "lib.rs").exists()


def test_the_delivery_goes_by_the_books_not_by_the_targets_gitignore(ws, monkeypatch):
    """An agent wrote the target's .gitignore again: without the profile's build folder line, and with a line of its
    own over an acceptance snippet and over a file a unit owns, which it also took out of git's index. The delivery
    is the same as with the file not touched: no build output, the owned file delivered, the snippet a measure file."""
    from tak.core import git
    from tak.testing.target import tfiles
    from tak.units import plan as uplan
    contract_ws(ws)
    _measures(ws)
    monkeypatch.setattr(uplan, "file_owners", lambda w: {"src/lib.rs": "ROOT__lib", "examples/real.rs": "ROOT__ex"})
    (ws.target / "target" / "debug").mkdir(parents=True)
    (ws.target / "target" / "debug" / "calc").write_text("a build's output")
    before = deliver.place.target_files(ws)
    assert before == sorted(git.files(ws.target)) == [".gitignore", "Cargo.toml", "examples/acc_x.rs",
                                                      "examples/real.rs", "src/bin/dump.rs", "src/lib.rs"]
    untouched = deliver.place._assemble(ws, delivercontract.contract(ws), ws.root.parent / "untouched", ws.source)
    assert untouched["files"] == {f"rust/{f}": f for f in before if f not in ("examples/acc_x.rs", "src/bin/dump.rs")}
    tfiles.snapshot(ws, "tak: test round 0")

    (ws.target / ".gitignore").write_text("calc\nexamples/\n")
    git.git(ws.target, "rm", "-r", "-q", "--cached", "examples")
    assert "examples/real.rs" not in git.files(ws.target) and deliver.place.target_files(ws) == before
    assert tak(ws, "deliver", "baseline") == 0
    nxt(ws)
    d, p = delivercontract.delivered(ws), deliver.place.placed(ws)
    assert {k: v for k, v in p.items() if k != "start"} == {k: v for k, v in untouched.items() if k != "start"}
    assert p["measure"] == {"rust/src/bin/dump.rs": "the difftest driver `dump`",
                            "rust/examples/acc_x.rs": "the snippet of acceptance case `x`"}
    assert (d / "rust" / "examples" / "real.rs").exists() and not (d / "rust" / "target").exists()
    assert not (d / "rust" / "examples" / "acc_x.rs").exists()


def test_a_run_with_no_contract_lists_the_measure_files_in_the_report(ws):
    """No contract: target/ is the delivery; nothing is deleted from it (the rounds run the measures), REPORT.md
    names what the user can delete. A target with no measure file has no such section."""
    assert deliver.report.measure_section(ws) == []
    _measures(ws)
    sec = "\n".join(deliver.report.measure_section(ws))
    assert "## Files only for measuring" in sec and "| `src/bin/` | the difftest driver `dump` |" in sec
    assert "| `examples/acc_x.rs` | the snippet of acceptance case `x` |" in sec
    assert (ws.target / "src" / "bin" / "dump.rs").exists()


def _done(d):
    """The deliverer's work on the delivered repo `d` of `contract_ws`: the old files gone, the new install script."""
    for f in ("lexer.c", "lexer.h", "parser.c", "parser.h", "eval.c", "main.c"):
        (d / "src" / f).unlink()
    (d / "tests" / "test_eval.c").unlink()
    (d / "install.sh").write_text(GOOD + "test -f rust/Cargo.lock\n")       # the build needs the lock file


def _nobodys(ws, monkeypatch, files=("err.txt", "Cargo.lock", "probe.rs")):
    """A unit owns the code and the manifest; these files are in the target and on no book of tak's."""
    from helpers.core import target_as

    from tak.units import plan as uplan
    monkeypatch.setattr(uplan, "file_owners", lambda w: {"src/lib.rs": "ROOT__lib", "Cargo.toml": "int.ROOT"})
    target_as(monkeypatch, lockfile="Cargo.lock")
    for f in files:
        (ws.target / f).write_text("left behind\n")


def test_the_files_on_no_book_are_placed_named_and_the_deliverers_to_delete(ws, monkeypatch):
    """What a command an agent ran in the target left behind (a real run: `./prog 2>err.txt`, seven files delivered
    and called the product) is placed as every file is, since a real file no unit listed reads the same to tak:
    placed.json names both, the deliverer may delete one, and REPORT.md says what was deleted and what ships."""
    from tak.run import trust
    contract_ws(ws)
    _nobodys(ws, monkeypatch)
    assert tak(ws, "deliver", "baseline") == 0
    nxt(ws)
    d, p = delivercontract.delivered(ws), deliver.place.placed(ws)
    assert {"rust/err.txt", "rust/Cargo.lock", "rust/probe.rs", "rust/src/lib.rs"} <= set(p["files"])   # nothing is stopped
    assert p["unheld"] == ["rust/err.txt", "rust/probe.rs"]                 # not the lock file, nor a held file
    assert deliver.place.unheld(ws) == {"where": "delivered", "files": ["rust/err.txt", "rust/probe.rs"], "deleted": []}
    # the deliverer is told of the ones it may delete: not a code file of the target, which `deliver.code` keeps
    note = next(x for x in brief(ws, "deliver", "deliver").split("\n\n") if "came with the target" in x)
    assert "These 1 files came with the target" in note and "`rust/err.txt`" in note and "delete it here" in note
    assert "probe.rs" not in note and "Cargo.lock" not in note and "Any other stays as it is." in note
    _done(d)
    (d / "rust" / "err.txt").unlink()                                       # the deliverer's to delete
    assert tak(ws, "verify", "deliver") == 0                                # and the build still has its lock file
    assert deliver.place.unheld(ws) == {"where": "delivered", "files": ["rust/probe.rs"], "deleted": ["rust/err.txt"]}
    sec = "\n".join(deliver.report.section(ws))
    assert "2 of the target's files are on no book of tak's" in sec and "the deliverer deleted 1 (`rust/err.txt`)" in sec
    assert "; 1 are delivered as they are: `rust/probe.rs`" in sec and deliver.report.unheld_section(ws) == []
    deliver.place.say_unheld(ws)
    deliver.place.say_unheld(ws)                                                  # said once
    said = [x for x in trust.lines(ws) if x.get("kind") == "target.unheld_files"]
    assert len(said) == 1 and "1 file(s) of the delivered repo" in said[0]["errors"][0]
    assert "`rust/probe.rs`" in said[0]["errors"][0] and "err.txt" not in said[0]["errors"][0]
    # a code file of the target stays, on a book or not: the delivery changes no code
    (d / "rust" / "probe.rs").unlink()
    assert tak(ws, "verify", "deliver") == 1
    assert any("[deliver.code]" in e and "rust/probe.rs" in e for e in ws.receipt("deliver", "deliver")["errors"])
    # the delivered repo made again (the fix loop ran once more): what the deliverer deleted is deleted again
    (d / "rust" / "probe.rs").write_text("left behind\n")
    assert deliver.place.save_overlay(ws)["deleted"].count("rust/err.txt") == 1
    shutil.rmtree(d)
    deliver.place.prepare(ws)
    assert not (d / "rust" / "err.txt").exists() and (d / "rust" / "probe.rs").exists()
    assert deliver.place.placed(ws)["unheld"] == ["rust/err.txt", "rust/probe.rs"]


def test_a_delivery_with_every_file_on_a_book_reads_as_before(ws, monkeypatch):
    """A target with no file on no book: no name in placed.json, no word in REPORT.md, no line of the warnings. So
    does a placed.json an older kit wrote (it has no `unheld`)."""
    from tak.run import trust
    contract_ws(ws)
    _nobodys(ws, monkeypatch, files=("Cargo.lock",))
    assert tak(ws, "deliver", "baseline") == 0
    nxt(ws)
    p = deliver.place.placed(ws)
    assert p["unheld"] == [] and "rust/Cargo.lock" in p["files"]
    assert "came with the target" not in brief(ws, "deliver", "deliver")
    deliver.place.say_unheld(ws)
    assert "on no book" not in "\n".join(deliver.report.section(ws)) and trust.lines(ws) == []
    (ws.target / "err.txt").write_text("made after the delivered repo\n")    # not placed: not named here
    write_json(delivercontract.ddir(ws) / "placed.json", {k: v for k, v in p.items() if k != "unheld"})
    deliver.place.say_unheld(ws)
    assert "on no book" not in "\n".join(deliver.report.section(ws)) and trust.lines(ws) == []
    assert deliver.place.unheld(ws) == {"where": "delivered", "files": [], "deleted": []}
    assert "came with the target" not in brief(ws, "deliver", "deliver")


def _own_tests(ws, monkeypatch):
    """The delivered round ran four tests: one in a file a test unit registered (the translation of a source test),
    and three that units wrote for their own code: in a test file a unit owns, in one on no book (the fix loop's
    agent moved it), and inside a code file."""
    from tak.testing.translated import tests as ttests
    from tak.testing.translated import testunits
    from tak.units import plan as uplan
    _nobodys(ws, monkeypatch, files=("Cargo.lock",))
    monkeypatch.setattr(uplan, "file_owners", lambda w: {"src/lib.rs": "ROOT__lib", "Cargo.toml": "int.ROOT",
                                                         "tests/own_test.rs": "ROOT__lib"})
    (ws.target / "tests").mkdir(exist_ok=True)
    for f in ("eval_test.rs", "own_test.rs", "moved_test.rs"):
        (ws.target / "tests" / f).write_text("// tests\n")
    testunits.register(ws, "t.test_eval.c", ["tests/eval_test.rs"])
    ws.state["testfix"] = {"round": 0, "history": [{"round": 0, "tests_total": 4, "tests_passed": 4, "pass_rate": 1.0,
                                                    "diff_total": 0, "diff_matched": 0}]}
    ws.save()
    write_json(ttests.results_path(ws, 0), {"total": 4, "passed": 4, "tests": [
        {"path": f, "name": n, "status": "pass"} for f, n in (
            ("tests/eval_test.rs", "adds"), ("tests/own_test.rs", "mine"), ("tests/moved_test.rs", "moved"),
            ("src/lib.rs", "tests::inline"))]})


def test_the_files_of_tests_units_wrote_for_their_own_code_are_named_and_the_deliverers_to_delete(ws, monkeypatch):
    """An implementer may add tests of its own, and where the target keeps tests in files of their own they are new
    files the source has no test for (a C to Java run: 10 of them were delivered as the product's, next to
    the one translated test file). They are placed as every file is (one may hold code too), placed.json names
    them, the deliverer deletes the ones that are only tests, and REPORT.md says what was deleted and what ships."""
    from helpers.core import target_as

    from tak.run import trust
    contract_ws(ws)
    _own_tests(ws, monkeypatch)
    target_as(monkeypatch, lockfile="Cargo.lock", test_globs=[])    # the profile names no place for tests: every file
    assert tak(ws, "deliver", "baseline") == 0
    nxt(ws)
    d, p = delivercontract.delivered(ws), deliver.place.placed(ws)
    own = ["rust/src/lib.rs", "rust/tests/moved_test.rs", "rust/tests/own_test.rs"]
    assert set(own) | {"rust/tests/eval_test.rs"} <= set(p["files"])                # nothing is left out by tak
    assert p["own_tests"] == dict.fromkeys(own, 1) and p["unheld"] == []           # on this book, not on none
    assert deliver.place.own_tests(ws) == {"where": "delivered", "files": own, "deleted": []}
    note = next(x for x in brief(ws, "deliver", "deliver").split("\n\n") if "hold tests" in x)
    assert "These 3 files hold tests that units of the migration wrote" in note and "delete it here" in note
    assert all(f"`{r}`" in note for r in own) and "eval_test.rs" not in note
    assert "One that also holds code of the product stays as it is." in note
    _done(d)
    (d / "rust" / "tests" / "own_test.rs").unlink()                                 # the deliverer's to delete
    (d / "rust" / "tests" / "moved_test.rs").unlink()
    assert tak(ws, "verify", "deliver") == 0                                        # the code file with a test stays
    assert deliver.place.own_tests(ws) == {"where": "delivered", "files": ["rust/src/lib.rs"], "deleted": own[1:]}
    sec = "\n".join(deliver.report.section(ws))
    assert "3 of the target's files hold tests that units of the migration wrote" in sec
    assert "the deliverer deleted 2 (`rust/tests/moved_test.rs`, `rust/tests/own_test.rs`)" in sec
    assert "; 1 are delivered as they are: `rust/src/lib.rs`" in sec and "on no book" not in sec
    assert deliver.report.own_tests_section(ws) == []
    deliver.place.say_own_tests(ws)
    deliver.place.say_own_tests(ws)                                                 # said once
    said = [x for x in trust.lines(ws) if x.get("kind") == "target.own_tests"]
    assert len(said) == 1 and "1 file(s) of the delivered repo hold tests" in said[0]["errors"][0]
    assert "`rust/src/lib.rs`" in said[0]["errors"][0] and "own_test.rs" not in said[0]["errors"][0]
    # one that stays is as the target has it, and a translated test is the product's: neither is the deliverer's
    (d / "rust" / "src" / "lib.rs").write_text("pub fn eval() {} // no tests now\n")
    assert tak(ws, "verify", "deliver") == 1
    assert any("[deliver.code]" in e and "rust/src/lib.rs" in e and "changed" in e
               for e in ws.receipt("deliver", "deliver")["errors"])
    (d / "rust" / "src" / "lib.rs").write_text((ws.target / "src" / "lib.rs").read_text())
    (d / "rust" / "tests" / "eval_test.rs").unlink()
    assert tak(ws, "verify", "deliver") == 1
    assert any("[deliver.code]" in e and "rust/tests/eval_test.rs" in e and "gone" in e
               for e in ws.receipt("deliver", "deliver")["errors"])
    # the delivered repo made again (the fix loop ran once more): what the deliverer deleted is deleted again
    (d / "rust" / "tests" / "eval_test.rs").write_text("// tests\n")
    assert set(own[1:]) <= set(deliver.place.save_overlay(ws)["deleted"])
    shutil.rmtree(d)
    deliver.place.prepare(ws)
    assert not (d / "rust" / "tests" / "own_test.rs").exists() and (d / "rust" / "src" / "lib.rs").exists()
    assert deliver.place.placed(ws)["own_tests"] == dict.fromkeys(own, 1)
    # the profile says where the target's tests live: a code file with a test written inside it is the product's,
    # and only the test files are named (in a target that writes its tests in the code, that is most of the code)
    target_as(monkeypatch, lockfile="Cargo.lock", test_globs=["**/tests/**/*.rs"])
    shutil.rmtree(d)
    assert deliver.place.prepare(ws)["own_tests"] == dict.fromkeys(own[1:], 1)
    note = next(x for x in brief(ws, "deliver", "deliver").split("\n\n") if "hold tests" in x)
    assert "These 2 files hold tests" in note and "src/lib.rs" not in note


def test_a_run_with_no_contract_names_the_files_of_units_own_tests_and_counts_them_apart(ws, monkeypatch):
    """No contract: target/ is the delivery and nothing is deleted from it. REPORT.md names the files of tests units
    wrote for their own code, one line of the warnings counts them, and the delivered round's count says how many
    of its tests are translated from the source's and how many a unit wrote for its own code."""
    from tak.run import trust
    (ws.target / "Cargo.toml").write_text("[package]\n")
    (ws.target / "src").mkdir(exist_ok=True)
    (ws.target / "src" / "lib.rs").write_text("pub fn eval() {}\n")
    _own_tests(ws, monkeypatch)
    ws.set_phase("deliver")
    nxt(ws)
    assert ws.state["phase"] == "report" and not delivercontract.delivered(ws).exists()
    own = ["tests/moved_test.rs", "tests/own_test.rs"]         # the profile's test places: not the code file
    assert deliver.place.own_tests(ws) == {"where": "target", "files": own, "deleted": []}
    sec = deliver.report.own_tests_section(ws)
    assert sec[0] == "## Tests the units wrote" and "holds 2 files with tests that units of the migration" in sec[2]
    assert sec[4:6] == [f"- `{f}`" for f in own]
    assert deliver.report.unheld_section(ws) == []                      # the moved one is on this book, said once
    assert tak(ws, "report") == 0
    text = (ws.root / "REPORT.md").read_text()
    assert ("tests 4/4 pass (1/1 translated from the source's tests, 3/3 written by units for their own code)"
            in text) and "## Tests the units wrote" in text and "translated tests 4/4" not in text
    assert read_json(ws.root / ".tak" / "runlog.json")["tests"]["own"] == {"passed": 3, "total": 3}
    said = [x for x in trust.lines(ws) if x.get("kind") == "target.own_tests"]
    assert len(said) == 1 and "2 file(s) of the target hold tests" in said[0]["errors"][0]
    assert "REPORT.md (Tests the units wrote)" in said[0]["next"] and (ws.target / "tests" / "own_test.rs").exists()


def test_a_delivery_with_no_test_of_a_units_own_reads_as_before(ws, monkeypatch):
    """Every test of the delivered round is in a file a test unit registered (or the run has no round): no name in
    placed.json, no word in the brief or REPORT.md, no line of the warnings, and the count reads "translated
    tests" as it did. So does a placed.json an older kit wrote."""
    from tak.run import trust
    from tak.testing.translated import testunits
    contract_ws(ws)
    _own_tests(ws, monkeypatch)
    testunits.register(ws, "t.test_eval.c", ["tests/own_test.rs", "tests/moved_test.rs", "src/lib.rs"])
    assert tak(ws, "deliver", "baseline") == 0
    nxt(ws)
    p = deliver.place.placed(ws)
    assert "own_tests" not in p and "hold tests" not in brief(ws, "deliver", "deliver")
    deliver.place.say_own_tests(ws)
    assert "hold tests" not in "\n".join(deliver.report.section(ws)) and deliver.report.own_tests_section(ws) == []
    assert not [x for x in trust.lines(ws) if x.get("kind") == "target.own_tests"]
    assert deliver.place.own_tests(ws) == {"where": "delivered", "files": [], "deleted": []}
    d = delivercontract.delivered(ws)
    _done(d)
    (d / "rust" / "tests" / "own_test.rs").unlink()                     # a translated test now: not the deliverer's
    assert tak(ws, "verify", "deliver") == 1


def _author(repo):
    return subprocess.run(["git", "-C", str(repo), "log", "-1", "--format=%an <%ae>"], capture_output=True, text=True,
                          check=True).stdout.strip()


def test_the_commits_of_the_delivered_repo_have_the_author_of_the_targets(ws):
    """tak commits in the target (each round) and in the delivered repo (its start, its end): one author for both,
    so what is handed over reads the same with a delivery contract and without."""
    from tak.testing.target import tfiles
    contract_ws(ws)
    assert tak(ws, "deliver", "baseline") == 0
    nxt(ws)
    tfiles.snapshot(ws, "tak: a round")
    assert _author(delivercontract.delivered(ws)) == _author(ws.target) == "translate-anything <tak@localhost>"


def test_a_file_the_deliverer_wrote_where_a_folder_was_comes_back_as_that_file(ws):
    """The deliverer deleted the only file of a folder of the repo and wrote one file with the folder's name. The
    delivered repo made again (the fix loop ran once more) starts from the source, which has the folder: the file
    takes the folder's place, as it had in the deliverer's tree, and is not put inside it."""
    (ws.source / "docs").mkdir()
    (ws.source / "docs" / "a.txt").write_text("the old page\n")
    contract_ws(ws)
    assert tak(ws, "deliver", "baseline") == 0
    nxt(ws)
    d = delivercontract.delivered(ws)
    (d / "docs" / "a.txt").unlink()
    (d / "docs").rmdir()
    (d / "docs").write_text("one page now\n")
    rec = deliver.place.save_overlay(ws)
    assert rec["deleted"] == ["docs/a.txt"] and "docs" in rec["files"]
    shutil.rmtree(d)
    deliver.place.prepare(ws)
    assert (d / "docs").is_file() and (d / "docs").read_text() == "one page now\n"


def test_a_folder_the_deliverer_deleted_is_gone_again_when_the_repo_is_made_again(ws, tmp_path):
    """The deliverer deleted a whole folder of the repo. Its work is kept as the files it deleted, so the delivered
    repo made again (the fix loop ran once more) had the folder back, empty, and so had a test round's tree: a
    check that the folder is gone would fail on work the deliverer had done. The folder goes with its files; the
    one above it, which still holds a file, stays."""
    for rel in ("docs/old/a.txt", "docs/old/more/b.txt", "docs/index.txt"):
        (ws.source / rel).parent.mkdir(parents=True, exist_ok=True)
        (ws.source / rel).write_text("a page\n")
    contract_ws(ws)
    assert tak(ws, "deliver", "baseline") == 0
    nxt(ws)
    d = delivercontract.delivered(ws)
    shutil.rmtree(d / "docs" / "old")
    assert deliver.place.save_overlay(ws)["deleted"] == ["docs/old/a.txt", "docs/old/more/b.txt"]
    shutil.rmtree(d)
    deliver.place.prepare(ws)
    assert not (d / "docs" / "old").exists() and (d / "docs" / "index.txt").exists()
    t = tmp_path / "round"
    deliver.place._assemble(ws, delivercontract.contract(ws), t, ws.source, delete=True)
    assert not (t / "docs" / "old").exists() and (t / "docs" / "index.txt").exists()


def _kept_work(ws):
    """The deliverer's work on a delivered repo, kept for a fix loop that runs again: an install script that names a
    file of the code, a note, a file it will not need. (the delivered repo, the folder of the kept files)"""
    contract_ws(ws)
    assert tak(ws, "deliver", "baseline") == 0
    nxt(ws)
    d = delivercontract.delivered(ws)
    (d / "install.sh").write_text(GOOD)
    (d / "NOTES").write_text("kept\n")
    (d / "OLD").write_text("to go\n")
    rec = deliver.place.save_overlay(ws)
    assert {"install.sh", "NOTES", "OLD"} <= set(rec["files"]) and set(rec["sha"]) == set(rec["files"])
    return d, deliver.place.overlay_dir(ws) / "files"


def test_what_the_overlay_folder_holds_now_is_what_a_round_and_the_next_delivery_get(ws, tmp_path):
    """The agent of a fix loop that runs again moves a file of the code. The build file the deliverer wrote, kept
    and put back on every round's tree, names the old path: the agent changes the kept file with its code (a real
    run could not, and its last round failed the contract's build on a file that was no code). What the folder
    holds when a tree is made is what the tree gets: a file changed, a file added, a file taken away; build output
    left there is no file of it. The report can name each."""
    d, of = _kept_work(ws)
    ignore = delivercontract.contract(ws)["ignore"]
    assert deliver.place.overlay_changed(ws, ignore) == []
    new = GOOD.replace("rust/src/lib.rs", "rust/src/core/lib.rs")
    (of / "install.sh").write_text(new)
    (of / "cmake").mkdir()
    (of / "cmake" / "extra.cmake").write_text("added by the loop's agent\n")
    (of / "OLD").unlink()
    (of / "build").mkdir()
    (of / "build" / "out.o").write_text("what a try-out build left\n")
    assert deliver.place.overlay_changed(ws, ignore) == ["OLD (gone)", "cmake/extra.cmake (new)", "install.sh"]
    shutil.rmtree(d)
    deliver.place.prepare(ws)
    t = tmp_path / "round"
    deliver.place._assemble(ws, delivercontract.contract(ws), t, ws.source, delete=True)
    for tree in (t, d):
        assert (tree / "install.sh").read_text() == new and (tree / "NOTES").read_text() == "kept\n"
        assert (tree / "cmake" / "extra.cmake").is_file()
        assert not (tree / "OLD").exists() and not (tree / "build").exists()
    assert not [x for x in trust.lines(ws) if x.get("kind") == "deliver.overlay_skipped"]


def test_an_overlay_an_older_kit_saved_names_no_change(ws, tmp_path):
    """An overlay written before the kit kept each file's hash: nothing says how the deliverer left a file, so the
    report names no change; a round still gets what the folder holds."""
    _, of = _kept_work(ws)
    p = deliver.place.overlay_dir(ws) / "overlay.json"
    rec = json.loads(p.read_text())
    p.write_text(json.dumps({k: v for k, v in rec.items() if k != "sha"}))
    (of / "NOTES").write_text("changed\n")
    assert deliver.place.overlay_changed(ws, []) == []
    t = tmp_path / "round"
    deliver.place._assemble(ws, delivercontract.contract(ws), t, ws.source, delete=True)
    assert (t / "NOTES").read_text() == "changed\n" and (t / "install.sh").read_text() == GOOD
    shutil.rmtree(deliver.place.overlay_dir(ws))                # no overlay at all: nothing to name, nothing put
    assert deliver.place.overlay_changed(ws, []) == [] and deliver.place.overlay_files(ws, []) == {}


def test_the_targets_files_win_over_a_file_the_deliverer_wrote_in_their_place(ws, monkeypatch):
    """After the deliverer worked, the fixers gave the target a folder where the deliverer had written a file, and a
    file where the deliverer had made a folder. The delivered repo made again keeps the target's files (the code
    is the fixers', and `deliver.code` would call a deleted one the deliverer's fault): the deliverer's two files
    are not put back, and one line of the warnings names them."""
    from tak.run import trust
    contract_ws(ws)
    _nobodys(ws, monkeypatch, files=("Cargo.lock",))
    assert tak(ws, "deliver", "baseline") == 0
    nxt(ws)
    d = delivercontract.delivered(ws)
    (d / "rust" / "extra").write_text("a note of the deliverer\n")
    (d / "rust" / "gen").mkdir()
    (d / "rust" / "gen" / "notes.txt").write_text("another\n")
    (d / "NOTES").write_text("kept\n")
    assert {"rust/extra", "rust/gen/notes.txt", "NOTES"} <= set(deliver.place.save_overlay(ws)["files"])
    (ws.target / "extra").mkdir()
    (ws.target / "extra" / "mod.rs").write_text("pub fn more() {}\n")
    (ws.target / "gen").write_text("made by the build script\n")
    shutil.rmtree(d)
    deliver.place.prepare(ws)
    assert (d / "rust" / "extra" / "mod.rs").read_text() == "pub fn more() {}\n"
    assert sorted(p.name for p in (d / "rust" / "extra").iterdir()) == ["mod.rs"]
    assert (d / "rust" / "gen").read_text() == "made by the build script\n"
    assert (d / "NOTES").read_text() == "kept\n"                            # the rest of the overlay is put back
    said = [x for x in trust.lines(ws) if x.get("kind") == "deliver.overlay_skipped"]
    assert len(said) == 1 and "`rust/extra`" in said[0]["errors"][0] and "`rust/gen/notes.txt`" in said[0]["errors"][0]
    deliver.place.prepare(ws)                                               # said once
    assert len([x for x in trust.lines(ws) if x.get("kind") == "deliver.overlay_skipped"]) == 1


def test_a_run_with_no_contract_names_the_files_on_no_book(ws, monkeypatch):
    """No contract: target/ is the delivery and no deliverer looks at it. REPORT.md names the files on no book and
    one line of the warnings counts them; nothing is deleted. A target with none has no section and no line."""
    from tak.run import trust
    _nobodys(ws, monkeypatch, files=("Cargo.lock",))
    (ws.target / "Cargo.toml").write_text("[package]\n")
    (ws.target / "src").mkdir(exist_ok=True)
    (ws.target / "src" / "lib.rs").write_text("pub fn eval() {}\n")
    deliver.place.say_unheld(ws)
    assert deliver.report.unheld_section(ws) == [] and trust.lines(ws) == []
    _nobodys(ws, monkeypatch, files=("err.txt", "probe.rs"))
    sec = deliver.report.unheld_section(ws)
    assert sec[0] == "## Files on no book" and "holds 2 files that no unit of the plan owns" in sec[2]
    assert sec[4:6] == ["- `err.txt`", "- `probe.rs`"]
    deliver.place.say_unheld(ws)
    deliver.place.say_unheld(ws)
    said = [x for x in trust.lines(ws) if x.get("kind") == "target.unheld_files"]
    assert len(said) == 1 and "2 file(s) of the target are on no book" in said[0]["errors"][0]
    assert "REPORT.md (Files on no book)" in said[0]["next"] and (ws.target / "err.txt").exists()


def test_source_build_fails(ws):
    contract_ws(ws, CONTRACT.replace('env = { DELIVER_TEST = "1" }\n', ""))
    nxt(ws)
    assert tak(ws, "deliver", "baseline") == 0
    assert not read_json(delivercontract.baseline_path(ws, "main"))["ok"]
    a = nxt(ws)
    assert ws.state["phase"] == "report" and "report" in a["cmd"]
    assert any("delivery skipped" in n["msg"] for n in ws.state["notes"])
    assert not delivercontract.delivered(ws).exists()
    assert tak(ws, "report") == 0
    assert "did not run with the contract's commands" in (ws.root / "REPORT.md").read_text()


def test_a_changed_contract_is_measured_again(ws):
    contract_ws(ws)
    nxt(ws)
    assert tak(ws, "deliver", "baseline") == 0
    assert deliver.install.baselined(ws)
    c = ws.root.parent / "contract.toml"
    c.write_text(CONTRACT + "\n# changed\n")             # another contract: its builds are measured again
    assert main(["init", str(ws.source), "--pair", "fake-rust", "--out", str(ws.root), "--deliver", str(c)]) == 0
    assert not deliver.install.baselined(ws)


def test_guard_during_delivery(tmp_path):
    reg = tmp_path / "reg.json"
    ws = tmp_path / "out"
    (ws / ".tak").mkdir(parents=True)
    (ws / ".tak" / "state.json").write_text(json.dumps({"phase": "deliver", "source_lang": "c", "target_lang": "rust"}))
    reg.write_text(json.dumps({str(ws): str(tmp_path / "src")}))

    def call(p):
        payload = {"tool_name": "Edit", "tool_input": {"file_path": str(p)}, "cwd": str(ws)}
        r = subprocess.run([sys.executable, str(ROOT / "hooks" / "guard.py")], input=json.dumps(payload),
                           capture_output=True, text=True,
                           env={"TAK_REGISTRY": str(reg), "CLAUDE_PLUGIN_ROOT": str(ROOT), "PATH": os.environ["PATH"],
                                "HOME": str(tmp_path)}, check=False)
        return json.loads(r.stdout)["hookSpecificOutput"]["permissionDecision"] if r.stdout.strip() else "allow"
    assert call(ws / "delivered" / "CMakeLists.txt") == "allow"
    assert call(ws / "target" / "src" / "lib.rs") == "deny"
    assert call(ws / ".tak" / "rules" / "DELIVER.toml") == "deny"
    assert call(ws / ".tak" / "deliver" / "baseline" / "main.json") == "deny"
    # what the deliverer wrote, kept for a fix loop that runs again: the one folder of the delivery's records an
    # agent writes (the loop's agent, with its change of the code); the list beside it is tak's
    assert call(ws / ".tak" / "deliver" / "overlay" / "files" / "CMakeLists.txt") == "allow"
    assert call(ws / ".tak" / "deliver" / "overlay" / "files" / "cmake" / "x.cmake") == "allow"
    assert call(ws / ".tak" / "deliver" / "overlay" / "overlay.json") == "deny"
    assert call(ws / ".tak" / "deliver" / "placed.json") == "deny"
    assert call(ws / ".tak" / "deliver" / "code_bugs.json") == "deny"
    assert call(tmp_path / "src" / "a.c") == "deny"


def test_a_split_repo_starts_from_the_mixed_tree(ws, monkeypatch):
    """Every module's mixed build already wired its new code into the old build: the delivery starts from there."""
    from tak.testing import mixedbook
    contract_ws(ws)
    mixed = ws.root.parent / "mixed"
    (mixed / "src").mkdir(parents=True)
    (mixed / "src" / "eval.h").write_bytes((ws.source / "src" / "eval.h").read_bytes())
    (mixed / "CMakeLists.txt").write_text("# links the target\n")
    monkeypatch.setattr(mixedbook, "final_tree", lambda top: mixed)
    ws.state["modules_done"] = ["core"]
    ws.save()
    nxt(ws)
    assert tak(ws, "deliver", "baseline") == 0
    nxt(ws)
    d = delivercontract.delivered(ws)
    assert (d / "CMakeLists.txt").exists() and not (d / "src" / "eval.c").exists()
    assert deliver.place.placed(ws)["start"] == "the mixed tree of every module"


# A build system's package file, a file holding the build folder, a binary file, a file whose kind changes, and a
# file the source's own build writes differently from each folder (a hash of the folder: the install is "unstable").
TEXTS = r'''mkdir -p "$1/lib/cmake/calc" "$1/share"
printf 'add_library(calc::calc STATIC IMPORTED)\nset_target_properties(calc::calc PROPERTIES\n  INTERFACE_COMPILE_DEFINITIONS "CALC_STATIC_DEFINE"\n  IMPORTED_LOCATION "%s/lib/libcalc.a")\n' "$1" > "$1/lib/cmake/calc/calc-targets.cmake"
printf 'built in %s\n' "$PWD" > "$1/share/where.txt"
printf 'blob\000%s' "$PWD" > "$1/share/blob.bin"
echo "$PWD" | cksum > "$1/share/stamp.txt"
'''
SOURCE_TEXTS = SOURCE_INSTALL + TEXTS + "printf 'text\\n' > \"$1/share/kind\"\n"


def delivered_texts(cmake: str) -> str:
    """The delivered install: GOOD, the same text files, but the package file as given, and `kind` now binary."""
    return GOOD + TEXTS.replace("add_library(calc::calc STATIC IMPORTED)\\n", cmake) \
        + "printf 'bin\\000' > \"$1/share/kind\"\n"


def test_installed_text_files_keep_their_content(ws):
    """Compare installed text-file contents as well as paths and file kinds."""
    contract_ws(ws, source_install=SOURCE_TEXTS)
    nxt(ws)
    assert tak(ws, "deliver", "baseline") == 0
    base = read_json(delivercontract.baseline_path(ws, "main"))
    # the source's build ran twice from two folders: only the hash of the folder differs
    assert base["unstable"] == ["share/stamp.txt"]
    assert "share/blob.bin" not in base["texts"] and "lib/cmake/calc/calc-targets.cmake" in base["texts"]
    kept = (delivercontract.texts_dir(ws, "main") / "lib/cmake/calc/calc-targets.cmake").read_text()
    assert '"{prefix}/lib/libcalc.a"' in kept
    assert (delivercontract.texts_dir(ws, "main") / "share/where.txt").read_text() == "built in {build}"
    assert not (delivercontract.ddir(ws) / "prefix" / "source-again-main").exists()

    nxt(ws)
    b = brief(ws, "deliver", "deliver")
    assert "`lib/cmake/calc/calc-targets.cmake`" in b and "same content" in b and "deliver_notes.json" in b
    assert "Not judged" in b and "`share/stamp.txt`" in b
    d = delivercontract.delivered(ws)
    for f in ("lexer.c", "lexer.h", "parser.c", "parser.h", "eval.c", "main.c"):
        (d / "src" / f).unlink()
    (d / "tests" / "test_eval.c").unlink()

    # the shared build's package file: the line that differs is shown, with where a reason goes
    (d / "install.sh").write_text(delivered_texts("add_library(calc::calc SHARED IMPORTED)\\n"))
    assert tak(ws, "verify", "deliver") == 1
    rec = ws.receipt("deliver", "deliver")
    errs = rec["errors"]
    assert len(errs) == 1, errs
    e = errs[0]
    assert e.startswith("[deliver.texts] build `main`: lib/cmake/calc/calc-targets.cmake: its content is not the "
                        "source's")
    assert "-add_library(calc::calc STATIC IMPORTED)" in e and "+add_library(calc::calc SHARED IMPORTED)" in e
    assert str(deliver.commands.notes_path(ws)) in e and "texts.diff" in e
    assert rec["builds"]["main"]["texts"] == {"same": 4, "differ": ["lib/cmake/calc/calc-targets.cmake"],
                                              "reason": [], "unstable": ["share/stamp.txt"]}

    # the same content, with blank lines and spaces at line ends more: passes
    (d / "install.sh").write_text(delivered_texts("\\n  \\nadd_library(calc::calc STATIC IMPORTED)   \\n\\n"))
    assert tak(ws, "verify", "deliver") == 0

    # a dropped line fails; with the deliverer's reason it passes, and REPORT.md says why
    (d / "install.sh").write_text(delivered_texts("add_library(calc::calc STATIC IMPORTED)\\n")
                                  .replace('  INTERFACE_COMPILE_DEFINITIONS "CALC_STATIC_DEFINE"\\n', ""))
    assert "CALC_STATIC_DEFINE" not in (d / "install.sh").read_text()
    assert tak(ws, "verify", "deliver") == 1
    assert '-  INTERFACE_COMPILE_DEFINITIONS "CALC_STATIC_DEFINE"' in ws.receipt("deliver", "deliver")["errors"][0]
    write_json(deliver.commands.notes_path(ws), {"lib/cmake/calc/calc-targets.cmake": "the define only hid a Windows import"})
    assert tak(ws, "verify", "deliver") == 0
    assert tak(ws, "report") == 0
    rep = (ws.root / "REPORT.md").read_text()
    assert "| `main` | 4/5 | 1 | 0 | 1 |" in rep
    assert "- `lib/cmake/calc/calc-targets.cmake`: the define only hid a Windows import" in rep

    # a baseline made before the kit read text files is made again
    write_json(delivercontract.baseline_path(ws, "main"), {k: v for k, v in base.items() if k != "texts"})
    assert not deliver.install.baselined(ws)


def test_a_source_build_that_runs_once_is_no_measure(ws):
    """The baseline runs each build twice; a build that fails the second time cannot be compared against."""
    marker = "if [ -e ../ran-once ]; then exit 3; fi\ntouch ../ran-once\n"     # ../ is shared by both copies
    contract_ws(ws, source_install=SOURCE_INSTALL.replace("set -e\n", "set -e\n" + marker, 1))
    nxt(ws)
    assert tak(ws, "deliver", "baseline") == 0
    base = read_json(delivercontract.baseline_path(ws, "main"))
    assert not base["ok"] and "not a second time" in base["errors"][0]


CMAKE = """cmake_minimum_required(VERSION 3.10)
project(gen NONE)
set(G ${CMAKE_CURRENT_BINARY_DIR}/gen.txt)
set(U ${CMAKE_CURRENT_BINARY_DIR}/use.txt)
add_custom_command(OUTPUT ${G} COMMAND ${CMAKE_COMMAND} -E touch ${G})
add_custom_target(gen_files ALL DEPENDS ${G})
add_custom_command(OUTPUT ${U} COMMAND ${CMAKE_COMMAND} -E copy ${G} ${U} DEPENDS ${G})
add_custom_target(use_files ALL DEPENDS ${U})
"""
ORDERED = CMAKE + "add_dependencies(use_files gen_files)\n"
CMAKE_BUILD = 'cmake -S cm -B build-cm >/dev/null && cmake --build build-cm --parallel >/dev/null\n'


@pytest.mark.skipif(not shutil.which("cmake"), reason="needs cmake")
@pytest.mark.parametrize("source_cmake", [ORDERED, CMAKE])
def test_a_file_two_unordered_targets_build(ws, source_cmake):
    """Report parallel build races introduced by delivery glue as advice; ignore races already present in the source build."""
    (ws.source / "cm").mkdir()
    (ws.source / "cm" / "CMakeLists.txt").write_text(source_cmake)
    contract_ws(ws, source_install=SOURCE_INSTALL.replace("set -e\n", "set -e\n" + CMAKE_BUILD, 1))
    nxt(ws)
    assert tak(ws, "deliver", "baseline") == 0
    base = read_json(delivercontract.baseline_path(ws, "main"))
    clash = ["build-cm: gen.txt (built by CMakeFiles/gen_files.dir and CMakeFiles/use_files.dir)"]
    assert base["ok"] and base["findings"]["cmake/parallel"] == ([] if source_cmake == ORDERED else clash)
    assert base["systems"]["cmake"] == ["build-cm"] and "build-cm" in base["systems"]["make"]

    nxt(ws)
    b = brief(ws, "deliver", "deliver")
    assert "## Build system `cmake`" in b and "add_dependencies(lib_shared lib_target)" in b
    assert "runs its `parallel` check" in b
    d = delivercontract.delivered(ws)
    for f in ("lexer.c", "lexer.h", "parser.c", "parser.h", "eval.c", "main.c"):
        (d / "src" / f).unlink()
    (d / "tests" / "test_eval.c").unlink()
    (d / "install.sh").write_text(GOOD.replace("set -e\n", "set -e\n" + CMAKE_BUILD, 1))
    (d / "cm" / "CMakeLists.txt").write_text(CMAKE)
    if source_cmake == CMAKE:
        assert tak(ws, "verify", "deliver") == 0
        return
    assert tak(ws, "verify", "deliver") == 0
    rec = ws.receipt("deliver", "deliver")
    (e,) = [x["text"] for x in rec["lint"] if x["check"] == "deliver.findings"]
    assert e.startswith("[deliver.findings] build `main`: 1 findings of the cmake build's `parallel` check the "
                        "source's build does not")
    assert clash[0] in e and "add_dependencies(" in e
    write_json(deliver.commands.notes_path(ws), {"cmake/parallel": "the two targets never build at once here"})
    tak(ws, "verify", "deliver")
    assert any("The deliverer's reason: the two targets never build at once here" in x["text"]
               for x in ws.receipt("deliver", "deliver")["lint"])
    assert rec["builds"]["main"]["findings"]["cmake/parallel"] == clash
    assert tak(ws, "report") == 0
    rep = (ws.root / "REPORT.md").read_text()
    assert "| `main` | `cmake/parallel` | 0 | 1 |" in rep and f"- `main`, `cmake/parallel`: {clash[0]}" in rep

    (d / "cm" / "CMakeLists.txt").write_text(ORDERED)
    assert tak(ws, "verify", "deliver") == 0
    assert tak(ws, "report") == 0
    assert "| `main` | `cmake/parallel` | 0 | 0 |" in (ws.root / "REPORT.md").read_text()

    # a baseline made before the kit read the build system's checks is made again
    write_json(delivercontract.baseline_path(ws, "main"), {k: v for k, v in base.items() if k != "findings"})
    assert not deliver.install.baselined(ws)
    write_json(delivercontract.baseline_path(ws, "main"), {k: v for k, v in base.items() if k != "systems"})
    assert not deliver.install.baselined(ws)


def test_a_build_check_that_fails_to_run_is_an_error(tmp_path):
    """A check of a build system's profile that exits non-zero is reported, never read as "no finding"."""
    (tmp_path / "builds" / "x").mkdir(parents=True)
    (tmp_path / "builds" / "x" / "build.toml").write_text(
        '[build]\ndetect = "X.marker"\n[[build.check]]\nname = "c"\ncommand = "echo {folder}/f; exit 2"\n')
    profiles_at(tmp_path)
    work = tmp_path / "w"
    (work / "out").mkdir(parents=True)
    (work / "out" / "X.marker").write_text("")
    found, systems, errs = deliver.install.build_findings(work, dict(os.environ), 60)
    assert found == {} and systems == {"x": ["out"]} and len(errs) == 1 and "x/c check" in errs[0] and "exit 2" in errs[0]
    (tmp_path / "builds" / "x" / "build.toml").write_text(
        '[build]\ndetect = "X.marker"\n[[build.check]]\nname = "c"\ncommand = "echo {folder}/f"\n')
    assert deliver.install.build_findings(work, dict(os.environ), 60) == ({"x/c": ["out: {build}/out/f"]}, {"x": ["out"]}, [])


MAKE_STAMP = """all: out/lib.a out/tool
cargo.stamp: gen.sh
\tsh gen.sh
\ttouch $@
out/lib.a out/tool: cargo.stamp ;
"""
MAKE_TWICE = """all: out/lib.a out/tool
out/lib.a out/tool: gen.sh
\tsh gen.sh
"""


@pytest.mark.skipif(not shutil.which("make"), reason="needs GNU make")
def test_a_make_rule_that_runs_one_command_once_per_file(ws):
    """Detect duplicate make recipes that race under parallel execution; accept a shared stamp-file dependency."""
    (ws.source / "mk").mkdir()
    (ws.source / "mk" / "gen.sh").write_text("mkdir -p out && touch out/lib.a out/tool\n")
    (ws.source / "mk" / "Makefile").write_text(MAKE_STAMP)
    contract_ws(ws, source_install=SOURCE_INSTALL.replace("set -e\n", "set -e\nmake -C mk -j4 >/dev/null\n", 1))
    nxt(ws)
    assert tak(ws, "deliver", "baseline") == 0
    base = read_json(delivercontract.baseline_path(ws, "main"))
    assert base["ok"] and "mk" in base["systems"]["make"] and set(base["systems"]) == {"make"}
    assert base["findings"] == {"make/recipes": []}
    nxt(ws)
    b = brief(ws, "deliver", "deliver")
    assert "## Build system `make`" in b and "runs its `recipes` check" in b and "Build system `cmake`" not in b
    d = delivercontract.delivered(ws)
    for f in ("lexer.c", "lexer.h", "parser.c", "parser.h", "eval.c", "main.c"):
        (d / "src" / f).unlink()
    (d / "tests" / "test_eval.c").unlink()
    (d / "install.sh").write_text(GOOD.replace("set -e\n", "set -e\nmake -C mk -j4 >/dev/null\n", 1))
    (d / "mk" / "Makefile").write_text(MAKE_TWICE)
    assert tak(ws, "verify", "deliver") == 0                  # advice since
    e = [x["text"] for x in ws.receipt("deliver", "deliver")["lint"] if x["check"] == "deliver.findings"]
    assert len(e) == 1 and "the make build's `recipes` check" in e[0], e
    assert "mk: out/lib.a and out/tool (one recipe, Makefile:3)" in e[0] and "stamp file" in e[0]
    (d / "mk" / "Makefile").write_text(MAKE_STAMP)
    assert tak(ws, "verify", "deliver") == 0


NEW_BUILD = """[deliver]
place = "rust"
delete = ["**/*.c", "src/*.h", "install.sh"]

[[deliver.build]]
name = "new"
commands = ["sh build.sh {prefix}"]
checks = ["test -x {prefix}/bin/tool"]
source = false
install = { "bin/tool" = "exec", "share/doc/tool/README" = "file" }
"""

NEW_GOOD = ('set -e\ntest -f rust/src/lib.rs\nmkdir -p "$1/bin" "$1/share/doc/tool"\n'
            'printf \'#!/bin/sh\\necho r\\n\' > "$1/bin/tool"; chmod +x "$1/bin/tool"\n'
            'echo readme > "$1/share/doc/tool/README"\n')


def test_contract_install_list_errors():
    """`source = false` (a build the source does not have) needs `install`; `install` is only for such a build;
    each entry is a path inside the install folder with a kind."""
    def errs(**b):
        return delivercontract.contract_errors({"build": [{"name": "x", "commands": ["c"], **b}]})
    assert any("needs `install`" in e for e in errs(source=False))
    assert any("only for a build the source does not have" in e for e in errs(install={"bin/x": "exec"}))
    e = errs(source=False, install={"../x": "exec", "bin/y": "dir", "lib/z": "link:"})
    assert any("'../x'" in x and "inside the install folder" in x for x in e)
    assert any("'bin/y'" in x for x in e) and any("'lib/z'" in x for x in e)
    assert any("source must be a bool" in x for x in errs(source="no", install={"a": "file"}))
    assert not errs(source=False, install={"bin/x": "exec", "lib/a.so": "link:a.so.1", "README": "file"})


def test_a_build_the_source_does_not_have(ws):
    """Skip source execution for source=false builds and validate delivery against the contract's install list and checks."""
    contract_ws(ws, NEW_BUILD)
    a = nxt(ws)
    assert "deliver baseline" in a["cmd"]
    assert tak(ws, "deliver", "baseline") == 0
    base = read_json(delivercontract.baseline_path(ws, "new"))
    assert base["ok"] and base["from_contract"] and base["tree"] == {"bin/tool": "exec",
                                                                     "share/doc/tool/README": "file"}
    assert not (delivercontract.ddir(ws) / "work" / "source-new").exists()        # nothing ran on the source
    assert deliver.install.baselined(ws) and not deliver.install.baseline_errors(ws)
    a = nxt(ws)
    assert [u["id"] for u in units_of(a)] == ["deliver"]
    b = brief(ws, "deliver", "deliver")
    assert "The source has no such build" in b and "share/doc/tool/README  (file)" in b
    d = delivercontract.delivered(ws)
    for f in ("lexer.c", "lexer.h", "parser.c", "parser.h", "eval.c", "eval.h", "main.c"):
        (d / "src" / f).unlink()
    (d / "tests" / "test_eval.c").unlink()
    (d / "install.sh").unlink()
    # one path short, one too many: named against the contract's list, not the source's build
    (d / "build.sh").write_text(NEW_GOOD.replace('echo readme > "$1/share/doc/tool/README"\n',
                                                 'echo x > "$1/bin/extra"\n'))
    assert tak(ws, "verify", "deliver") == 1
    errs = ws.receipt("deliver", "deliver")["errors"]
    assert any("of the contract's `install` list are missing" in e and "share/doc/tool/README" in e for e in errs)
    assert any("the contract's `install` list does not have" in e and "bin/extra" in e for e in errs)
    (d / "build.sh").write_text(NEW_GOOD.replace('chmod +x "$1/bin/tool"', "true"))
    assert tak(ws, "verify", "deliver") == 1
    errs = ws.receipt("deliver", "deliver")["errors"]
    assert any("bin/tool: the contract's `install` list has it as exec" in e for e in errs)
    (d / "build.sh").write_text(NEW_GOOD)
    assert tak(ws, "verify", "deliver") == 0
    nxt(ws)
    assert tak(ws, "report") == 0
    assert "| `new` | 2 paths (no such build: the contract's list) | ok, 2 paths |" in (ws.root / "REPORT.md").read_text()


def _strip_old(d):
    for f in ("lexer.c", "lexer.h", "parser.c", "parser.h", "eval.c", "main.c"):
        (d / "src" / f).unlink()
    (d / "tests" / "test_eval.c").unlink()


def test_a_contract_with_no_commands_takes_the_source_recipe_s_and_the_deliverer_s_checks(ws):
    """Use source-recipe delivery commands and compare the deliverer's checks on source and delivered builds."""
    from tak.run import recipe, trust
    contract_ws(ws, CONTRACT.replace('commands = ["sh install.sh {prefix}"]\n', ""))
    assert delivercontract.contract(ws)["build"][0]["commands"] == [] and deliver.commands.needs_recipe(delivercontract.contract(ws)) == ["main"]
    tak(ws, "deliver", "baseline")
    assert "no command builds it" in deliver.install.baseline_errors(ws)[0]
    write_json(recipe.path(ws, "source"), {"deliver": {"main": ["sh install.sh {prefix}"]}})
    assert not deliver.install.baselined(ws)                          # the recipe's commands are part of the baseline
    assert tak(ws, "deliver", "baseline") == 0
    assert read_json(delivercontract.baseline_path(ws, "main"))["tree"]["bin/tool"] == "exec"
    nxt(ws)
    b = brief(ws, "deliver", "deliver")
    assert "The source's own commands (its recipe" in b and "sh install.sh {prefix}" in b and "build.json" in b
    d = delivercontract.delivered(ws)
    _strip_old(d)
    (d / "Makefile").unlink()                                  # no build folder a card knows (make's) is left
    (d / "install.sh").write_text(GOOD)
    assert tak(ws, "verify", "deliver") == 0
    rec = ws.receipt("deliver", "deliver")
    assert rec["builds"]["main"]["commands"] == "recipe" and not rec["builds"]["main"]["findings"]
    (line,) = [x for x in trust.lines(ws) if x["phase"] == "deliver" and "no build system card" in x["errors"][0]]
    assert line["not_run"]                                     # no card, no check of its own: said, not silent

    write_json(deliver.commands.build_path(ws), {"builds": {"main": {"checks": [
        "test -x {prefix}/bin/tool", "test -f src/eval.c", "test -f nowhere"]}}})
    assert tak(ws, "verify", "deliver") == 1
    rec = ws.receipt("deliver", "deliver")
    (e,) = rec["errors"]
    assert e.startswith("[deliver.checks] build `main`: your check `test -f src/eval.c` exits 1 on the delivered "
                        "build and 0 on the source's")
    assert rec["builds"]["main"]["checks"]["test -x {prefix}/bin/tool"] == {"delivered": 0, "source": 0}
    assert any("`test -f nowhere` fails on the source's build too" in x["errors"][0] for x in trust.lines(ws))

    write_json(deliver.commands.build_path(ws), {"builds": {"main": {"commands": ["sh install.sh {prefix}", "true"],
                                                            "why": "the glue needs a second step"}}})
    assert tak(ws, "verify", "deliver") == 0
    (x,) = [x for x in ws.receipt("deliver", "deliver")["lint"] if x["check"] == "deliver.commands_changed"]
    assert "the glue needs a second step" in x["text"]
    assert ws.receipt("deliver", "deliver")["builds"]["main"]["commands"] == "deliverer"
    write_json(deliver.commands.build_path(ws), {"builds": {"nope": {}}})
    assert tak(ws, "verify", "deliver") == 1
    assert ws.receipt("deliver", "deliver")["errors"][0].startswith("[deliver.build_shape]")


def test_a_build_the_source_lacks_with_no_commands_is_the_deliverer_s(ws):
    contract_ws(ws, NEW_BUILD.replace('commands = ["sh build.sh {prefix}"]\n', ""))
    assert deliver.commands.needs_recipe(delivercontract.contract(ws)) == []           # the source has no such build to run
    assert tak(ws, "deliver", "baseline") == 0
    nxt(ws)
    assert "No command builds it yet" in brief(ws, "deliver", "deliver")
    d = delivercontract.delivered(ws)
    for f in ("lexer.c", "lexer.h", "parser.c", "parser.h", "eval.c", "eval.h", "main.c"):
        (d / "src" / f).unlink()
    (d / "tests" / "test_eval.c").unlink()
    (d / "install.sh").unlink()
    (d / "build.sh").write_text(NEW_GOOD)
    assert tak(ws, "verify", "deliver") == 1
    (e,) = ws.receipt("deliver", "deliver")["errors"]
    assert e.startswith("[deliver.build_shape] build `new`: no command builds and installs it")
    write_json(deliver.commands.build_path(ws), {"builds": {"new": {"commands": ["sh build.sh {prefix}"]}}})
    assert tak(ws, "verify", "deliver") == 0
    assert ws.receipt("deliver", "deliver")["builds"]["new"]["commands"] == "deliverer"


def test_the_source_recipe_s_install_commands_are_run_once(ws):
    """The recipe check runs the `deliver` commands it was asked for on a clean copy: they must install something."""
    from tak.phases.analyze import recipecheck
    contract_ws(ws, CONTRACT.replace('commands = ["sh install.sh {prefix}"]\n', ""))
    probs, out = [], {}
    recipecheck._install(ws, {}, probs, out)
    assert len(probs) == 1 and probs[0].startswith("[recipe.shape]") and "`main`" in probs[0]
    probs = []
    recipecheck._install(ws, {"deliver": {"main": ["true"]}}, probs, out)
    assert len(probs) == 1 and probs[0].startswith("[recipe.install]") and "installed nothing" in probs[0]
    probs = []
    recipecheck._install(ws, {"deliver": {"main": ["sh install.sh {prefix}"]}}, probs, out)
    assert probs == [] and out["deliver"]["main"] == {"built": True, "installed": 4}
    assert not (delivercontract.ddir(ws) / "work" / "recipe-main").exists()
    assert recipecheck.shape_problems("source", {"run_program": {"cmd": "x"}, "deliver": {"main": "sh x"},
                                                 "sample": {"program": {"file": "a", "prints": ""}}}) \
        == ["`deliver` is {\"<build of the delivery contract>\": [commands that build and install into {prefix}]}"]


SIGN = "Signature: 8a477f597d28d172789f06886806bc55\n"


def test_a_cache_folder_of_a_tool_is_not_placed_nor_named(ws, monkeypatch):
    """A package inside the target was built where it stands, and its build tool tagged the folder as a cache (real
    runs: hundreds of such files delivered, and named before the leftovers in the list the deliverer reads): the
    folder is tak's own, so it is not placed, not delivered and not on the list of files on no book."""
    contract_ws(ws)
    _nobodys(ws, monkeypatch, files=("err.txt",))
    for f, text in {"tools/gen/target/CACHEDIR.TAG": SIGN, "tools/gen/target/debug/gen": "bin"}.items():
        (ws.target / f).parent.mkdir(parents=True, exist_ok=True)
        (ws.target / f).write_text(text)
    assert tak(ws, "deliver", "baseline") == 0
    nxt(ws)
    p = deliver.place.placed(ws)
    assert p["unheld"] == ["rust/err.txt"] and not [f for f in p["files"] if "tools/" in f]
    assert not (delivercontract.delivered(ws) / "rust" / "tools").exists()
    assert "tools/gen" not in brief(ws, "deliver", "deliver")


def test_what_the_source_languages_tools_left_beside_its_code_is_not_placed_nor_named(ws, monkeypatch):
    """The target holds a file of the source language that a unit owns (a shim of a mixed build), and that
    language's compiler left its output beside it: the source language's own ignore lines hold under that folder,
    so the output is not placed, not delivered, and not on the list the deliverer reads."""
    from tak.profiles import pairs
    from tak.units import plan as uplan
    contract_ws(ws)
    monkeypatch.setattr(pairs, "target_gitignore", lambda lang: ["*.o", "/build"] if lang == "c" else [])
    monkeypatch.setattr(uplan, "file_owners", lambda w: {"src/lib.rs": "ROOT__lib", "Cargo.toml": "int.ROOT",
                                                      "shim/glue.c": "int.ROOT"})
    for f in ("err.txt", "shim/glue.c", "shim/glue.o", "shim/build/glue.a", "shim/notes.txt"):
        (ws.target / f).parent.mkdir(parents=True, exist_ok=True)
        (ws.target / f).write_text("x\n")
    assert tak(ws, "deliver", "baseline") == 0
    nxt(ws)
    p = deliver.place.placed(ws)
    assert p["unheld"] == ["rust/err.txt", "rust/shim/notes.txt"]
    assert sorted(f for f in p["files"] if "shim/" in f) == ["rust/shim/glue.c", "rust/shim/notes.txt"]
    d = delivercontract.delivered(ws) / "rust" / "shim"
    assert sorted(x.name for x in d.iterdir()) == ["glue.c", "notes.txt"]
