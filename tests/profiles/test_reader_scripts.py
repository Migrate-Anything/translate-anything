"""Run profile reader scripts on recorded tool output using the recipe contract: stdin to one JSON object.
Real tool integration tests live in test_testmap.py and test_source_draft.py."""

import json
import subprocess
import sys

from conftest import ROOT
from helpers.core import read_gotest, read_with

from tak.run import recipe

NEXTEST = ROOT / "profiles" / "targets" / "rust" / "runner" / "nextest.py"
GOTEST = ROOT / "profiles" / "targets" / "go" / "runner" / "gotest.py"


def _run(script, *args, stdin="", cwd=None) -> str:
    return subprocess.run([sys.executable, str(script), *args], input=stdin, capture_output=True, text=True,
                          cwd=cwd, check=True).stdout


def _crate(tmp_path):
    """A crate's files and the `cargo metadata` that names its targets."""
    for f in ("src/lib.rs", "src/a.rs", "src/b/mod.rs", "tests/it.rs"):
        (tmp_path / f).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / f).write_text("\n")
    meta = {"packages": [{"name": "calc", "targets": [
        {"name": "calc", "kind": ["lib"], "src_path": str(tmp_path / "src/lib.rs")},
        {"name": "it", "kind": ["test"], "src_path": str(tmp_path / "tests/it.rs")}]}]}
    (tmp_path / "meta.json").write_text(json.dumps(meta))
    return tmp_path / "meta.json"


def test_nextest_list_places_each_test_in_its_module_file(tmp_path):
    meta = _crate(tmp_path)
    out = {"rust-suites": {
        "calc": {"package-name": "calc", "binary-name": "calc", "kind": "lib",
                 "testcases": {"a::tests::x": {"ignored": False}, "b::y": {"ignored": True}, "top": {}}},
        "calc::it": {"package-name": "calc", "binary-name": "it", "kind": "test", "testcases": {"z": {}}}}}
    got = json.loads(_run(NEXTEST, "list", "--metadata", str(meta), stdin="noise\n" + json.dumps(out), cwd=tmp_path))
    lc = recipe.list_common(got)
    assert [(t["name"], t["file"], t["path"], t["ignored"]) for t in lc["tests"]] == [
        ("a::tests::x", "src/a.rs", "calc/calc", False), ("b::y", "src/b/mod.rs", "calc/calc", True),
        ("top", "src/lib.rs", "calc/calc", False), ("z", "tests/it.rs", "calc/it", False)]
    assert not lc["build_error"]
    assert recipe.list_common(json.loads(_run(NEXTEST, "list", "--metadata", str(meta), stdin="error: no",
                                              cwd=tmp_path)))["build_error"]


NEXTEST_FIX = ROOT / "tests" / "fixtures" / "nextest"
NEXTEST_FILES = ["same/src/lib.rs", "same/src/main.rs", "nx-probe/src/lib.rs", "nx-probe/src/a.rs",
                 "nx-probe/src/bin/tool.rs", "nx-probe/tests/it.rs", "nx-probe/examples/ex.rs"]


def test_nextest_list_and_results_name_each_test_the_same_way(tmp_path):
    """A unit's own test is found by the pair (path, name) the list gives, looked up in the results: the two must be
    one name. Real output of cargo-nextest 0.9.148 (`list --all-targets --message-format json`, `run --all-targets
    --message-format libtest-json-plus`, `cargo metadata`, the crate's folder written @ROOT@) on a workspace of two
    packages: `same` (a lib and a bin of one name, each with `tests::shared`) and `nx-probe` (a name with a hyphen,
    so its lib is `nx_probe`: a lib test, a bin, an integration test, an example; a test fails, one is ignored)."""
    for f in NEXTEST_FILES:
        (tmp_path / f).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / f).write_text("\n")
    put = lambda f: (tmp_path / f).write_text((NEXTEST_FIX / f).read_text().replace("@ROOT@", str(tmp_path)))
    for f in ("list.json", "meta.json"):
        put(f)
    listed = recipe.list_common(json.loads(_run(NEXTEST, "list", "--metadata", str(tmp_path / "meta.json"),
                                                stdin=(tmp_path / "list.json").read_text(), cwd=tmp_path)))
    ran = read_with("targets/rust/runner/nextest.py", (NEXTEST_FIX / "run.jsonl").read_text())
    have = {(t["path"], t["name"]) for t in listed["tests"]}
    got = {(t["path"], t["name"]) for t in ran["tests"]}
    assert got and got <= have, sorted(got - have)
    assert ("nx-probe/nx_probe", "a::tests::skipped") in have and ran["ignored_names"] == ["a::tests::skipped"]
    files = {(t["path"], t["name"]): t["file"] for t in listed["tests"]}
    assert files[("nx-probe/nx_probe", "a::tests::in_a")] == "nx-probe/src/a.rs"
    assert files[("nx-probe/tool", "in_tool")] == "nx-probe/src/bin/tool.rs"
    assert files[("nx-probe/it", "in_it")] == "nx-probe/tests/it.rs"
    assert {f for (p, n), f in files.items() if p == "same/same"} == {"same/src/lib.rs", "same/src/main.rs"}


def test_nextest_results_a_skip_and_a_suite_cut_short():
    from helpers.core import _nextest_stream, read_nextest
    r = read_nextest(_nextest_stream())
    assert (r["total"], r["passed"], r["failed"], r["ignored"]) == (5, 2, 1, 2)
    assert sorted(r["ignored_names"]) == ["skip1", "skip2"]
    assert {t["path"] for t in r["tests"]} == {"c/a", "c/b"}           # the round's key: test:c/a$ok


def test_nextest_scope_with_no_files_is_the_workspace():
    assert _run(NEXTEST, "scope").strip() == "--workspace"


def test_gotest_list_finds_each_test_where_its_package_declares_it(tmp_path):
    (tmp_path / "calc").mkdir()
    (tmp_path / "calc" / "calc_test.go").write_text("package calc\n\nfunc TestAdd(t *testing.T) {}\n"
                                                   "// func TestOld(t *testing.T) {}\nfunc TestSub(t *testing.T) {}\n")
    (tmp_path / "bad").mkdir()
    (tmp_path / "bad" / "b_test.go").write_text("package bad\n")
    folders = tmp_path / "folders.txt"
    folders.write_text(f"ex/calc\t{tmp_path / 'calc'}\nex/bad\t{tmp_path / 'bad'}\n")
    out = "\n".join(json.dumps(o) for o in [
        {"Action": "output", "Package": "ex/calc", "Output": "TestAdd\n"},
        {"Action": "output", "Package": "ex/calc", "Output": "TestSub\n"},
        {"Action": "output", "Package": "ex/calc", "Output": "ok  \tex/calc\t0.01s\n"},
        {"Action": "pass", "Package": "ex/calc"}, {"Action": "fail", "Package": "ex/bad"}])
    got = json.loads(_run(GOTEST, "list", "--folders", str(folders), stdin=out, cwd=tmp_path))
    assert [(t["name"], t["file"], t["line"], t["path"]) for t in got["tests"]] == [
        ("TestAdd", "calc/calc_test.go", 3, "ex/calc"), ("TestSub", "calc/calc_test.go", 5, "ex/calc")]
    assert list(got["failed_files"]) == ["bad/b_test.go"]


def test_gotest_results_a_subtest_is_its_test_and_a_failed_build_is_said():
    ev = [{"Action": "run", "Package": "p", "Test": "TestA"}, {"Action": "run", "Package": "p", "Test": "TestA/x"},
          {"Action": "fail", "Package": "p", "Test": "TestA/x"}, {"Action": "pass", "Package": "p", "Test": "TestA"},
          {"Action": "skip", "Package": "p", "Test": "TestS"},
          {"Action": "build-output", "ImportPath": "q [q.test]", "Output": "q.go:1: undefined: z\n"},
          {"Action": "fail", "Package": "q", "FailedBuild": "q [q.test]"}]
    d = read_gotest("\n".join(json.dumps(e) for e in ev))
    assert [(t["name"], t["path"], t["status"]) for t in d["tests"]] == [("TestA", "p", "pass")]
    assert d["ignored_names"] == ["TestS"] and "undefined: z" in d["build_error"]
    assert _run(GOTEST, "scope", "a/x_test.go", "a/y_test.go", "z_test.go").strip() == ". ./a"


def test_pytest_list_reads_the_plugins_lines_and_says_when_there_are_none():
    lines = "\n".join(json.dumps(o) for o in [{"file": "tests/t.py", "line": 4, "name": "test_a"},
                                              {"error": "tests/u.py", "text": "ModuleNotFoundError: yaml"}])
    got = read_with("langs/python/runner/pytest_list.py", "collected\n" + lines, mode="")
    assert got == {"tests": [{"file": "tests/t.py", "line": 4, "name": "test_a"}],
                   "failed_files": {"tests/u.py": "ModuleNotFoundError: yaml"}}
    r = subprocess.run([sys.executable, str(ROOT / "profiles/langs/python/runner/pytest_list.py")], input="x\n",
                       capture_output=True, text=True, check=False)
    assert r.returncode == 1 and "no line" in r.stderr


def test_a_profile_names_its_script_by_path_once_loaded():
    """{target_dir} and {kit} are filled when the profile is loaded, so the recipe drafted from it runs."""
    from tak.profiles import pairs
    d = ROOT / "profiles" / "targets" / "rust"
    p = pairs.Profile(source=pairs.Side(lang="x", exts=[]), target=pairs._target_file("rust", d / "target.toml"),
                      target_dir=d, bridge_dir=d)
    assert p.target.test_parser == f"cmd:python3 {d}/runner/nextest.py results"
    assert p.target.test_list["parser"] == f"cmd:python3 {d}/runner/nextest.py list"
    assert f"python3 {d}/runner/nextest.py scope" in p.target.test_list["cmd"]   # the list command too
    assert f"tak:{d}/nextest.toml" in p.target.test
