"""`tak verify target <name>`: the kit's check of every target.toml, on its [sample], by one set of checks
(tak/cli/targetcheck.py); the recipe the profile drafts passes the recipe's own check there (the `recipe` check).
A target with a wrong field is caught by the check that reads the field. The real tools run; a target whose tools
this machine lacks is skipped by name."""
import shutil

import pytest
from conftest import ROOT

from tak.cli import targetcheck

NAMES = sorted(p.parent.name for p in (ROOT / "profiles/targets").glob("*/target.toml"))


@pytest.mark.parametrize("name", NAMES)
def test_every_target_passes_its_own_check(name, tmp_path, monkeypatch):
    monkeypatch.setenv("TAK_SCRATCH", str(tmp_path))
    r = targetcheck.verify_target(name, ROOT / "profiles")
    assert r["ok"], r["errors"]
    assert {c["name"] for c in r["checks"]} == {n for n, *_ in targetcheck.CHECKS}
    if gone := [c["why"] for c in r["checks"] if c.get("skipped") and "not on this machine" in c["why"]]:
        pytest.skip(gone[0])


@pytest.mark.parametrize("folder", [d for d in __import__("os").environ.get("TAK_ZIGS", "").split(":") if d] or [None])
def test_the_zig_sample_passes_on_every_release(folder, monkeypatch):
    """A run builds the Zig profile's programs (its runner, the sample's example and program) with the release it has
    (a repo may pin an old one): TAK_ZIGS names folders that each hold a `zig` of another release."""
    import os
    if folder is None:
        pytest.skip("TAK_ZIGS names no Zig release (folders holding a `zig`, joined by `:`)")
    monkeypatch.setenv("PATH", f"{folder}:{os.environ['PATH']}")
    r = targetcheck.verify_target("zig", ROOT / "profiles")
    assert r["ok"] and not [c for c in r["checks"] if c.get("skipped")], r["errors"]


def fake_root(tmp_path, name, edit, kind="targets"):
    """The kit's profiles with one target's file changed by `edit` (a function of its text); kind "langs": its
    lang.toml (what the language is in both roles: its comments and strings)."""
    root = tmp_path / "profiles"
    root.mkdir()
    for d in (ROOT / "profiles").iterdir():
        if d.name != kind:
            (root / d.name).symlink_to(d)
    shutil.copytree(ROOT / "profiles" / kind, root / kind)
    f = root / kind / name / ("target.toml" if kind == "targets" else "lang.toml")
    f.write_text(edit(f.read_text()))
    return root


def test_a_wrong_diag_regex_is_caught(tmp_path):
    if not shutil.which("go") or not shutil.which("gofmt"):
        pytest.skip("go, gofmt not on PATH (source ~/.local/opt/toolchains.env)")
    root = fake_root(tmp_path, "go", lambda t: t.replace("(?P<file>[^\\s:][^:\\n]*\\.go)", "(?P<file>NOPE)"))
    r = targetcheck.verify_target("go", root, only=["diagnostics"])
    assert not r["ok"] and "diagnostics" in r["errors"][0]


def test_a_stub_marker_the_compiler_refuses_is_caught(tmp_path):
    if not shutil.which("go") or not shutil.which("gofmt"):
        pytest.skip("go, gofmt not on PATH (source ~/.local/opt/toolchains.env)")
    root = fake_root(tmp_path, "go", lambda t: t.replace('stub_markers = ["panic(nil)"]', 'stub_markers = ["panic(nil"]'))
    r = targetcheck.verify_target("go", root, only=["stub_builds"])
    assert not r["ok"] and "does not build" in r["errors"][0]


def test_a_stub_marker_in_a_string_is_not_a_stub_but_in_code_it_is(tmp_path):
    root = fake_root(tmp_path, "go", lambda t: t.replace('strings = [{ open = "`", close = "`", escape = false, '
                                                          'multiline = true }, ', "strings = [").replace(
        '{ open = \'"\', close = \'"\' }]', "]"), kind="langs")
    r = targetcheck.verify_target("go", root, only=["stub_markers"])
    assert not r["ok"] and "string" in r["errors"][0]


def test_a_target_with_no_sample_is_refused(tmp_path):
    root = fake_root(tmp_path, "go", lambda t: t.split("\n[sample]")[0] + "\n")
    with pytest.raises(Exception, match=r"no \[sample\]"):
        targetcheck.verify_target("go", root)


def test_a_hang_that_does_not_fail_alone_is_caught(tmp_path):
    if not shutil.which("go"):
        pytest.skip("go is not on this machine")
    root = fake_root(tmp_path, "go", lambda t: t.replace('name = "TestHang"', 'name = "TestNotThere"'))
    r = targetcheck.verify_target("go", root, only=["hang"])
    assert not r["ok"] and "hang" in r["errors"][0]


def test_a_target_with_no_hang_sample_skips_that_check_and_says_why(tmp_path):
    if not shutil.which("go") or not shutil.which("gofmt"):
        pytest.skip("go, gofmt not on PATH (source ~/.local/opt/toolchains.env)")
    def cut(t):
        a = t.index("# a test that never ends")
        return t[:a] + t[t.index("\n[sample.files]"):]
    root = fake_root(tmp_path, "go", cut)
    r = targetcheck.verify_target("go", root, only=["hang"])
    c = r["checks"][0]
    assert r["ok"] and c.get("skipped") and "no [sample.hang]" in c["why"]


def _old_go_snippet_run(t):
    """Reject a snippet runner that executes in the target repository instead of the case directory."""
    import re
    return re.sub(r"(?m)^snippet_run = .*$", "snippet_run = 'cd {target} && go run \"$(dirname {file})\"'", t)


def test_a_snippet_run_that_runs_the_program_in_the_target_is_caught(tmp_path):
    """Run snippets in their case directory so they read case inputs and cannot pollute the delivery."""
    if not shutil.which("go"):
        pytest.skip("go not on PATH")
    r = targetcheck.verify_target("go", fake_root(tmp_path, "go", _old_go_snippet_run), only=["snippet"])
    assert not r["ok"] and "snippet:" in r["errors"][0]
    assert "in.txt" in r["errors"][0] or "changed the target repo" in r["errors"][0]


def test_a_target_with_snippet_run_needs_a_sample_program(tmp_path):
    root = fake_root(tmp_path, "go", lambda t: t.replace("\nprogram = {", "\nunused = {"))
    with pytest.raises(Exception, match=r"lacks: program"):
        targetcheck.verify_target("go", root)


def test_a_draft_whose_test_reader_reads_nothing_fails_the_recipe_check(tmp_path, monkeypatch):
    """The recipe the profile drafts goes through the recipe's own check: a test reader that reads no test is seen
    there (recipe.tests_read), not by a check of the kit's own."""
    if not shutil.which("go"):
        pytest.skip("go not on PATH")
    monkeypatch.setenv("TAK_SCRATCH", str(tmp_path / "scratch"))
    root = fake_root(tmp_path, "go", lambda t: t.replace(
        'test_parser = "cmd:python3 {target_dir}/runner/gotest.py results"', 'test_parser = "cmd:cat >/dev/null"'))
    r = targetcheck.verify_target("go", root, only=["recipe"])
    assert not r["ok"] and "recipe.tests_read" in r["errors"][0]


def test_a_list_reader_that_names_a_lib_test_by_another_path_fails_the_recipe_check(tmp_path, monkeypatch):
    """The Rust list reader once named a test by nextest's binary id (`probe` for the lib) while the results name it
    `probe/probe`: the sample's test in src/ shows it to the recipe's check (recipe.list_names)."""
    if not shutil.which("cargo-nextest"):
        pytest.skip("cargo-nextest not on PATH")
    monkeypatch.setenv("TAK_SCRATCH", str(tmp_path / "scratch"))
    root = fake_root(tmp_path, "rust", lambda t: t)
    reader = root / "targets" / "rust" / "runner" / "nextest.py"
    text = reader.read_text()
    assert '"path": path,' in text
    reader.write_text(text.replace('"path": path,', '"path": bid.replace("::", "/"),'))
    r = targetcheck.verify_target("rust", root, only=["recipe"])
    assert not r["ok"] and "recipe.list_names" in r["errors"][0] and "tests::inner" in r["errors"][0], r["errors"]


def test_a_filter_that_joins_two_tests_wrong_is_caught(tmp_path, monkeypatch):
    """The recipe's check filters one test; the kit's check asks for two at once (the filter's `join`)."""
    if not shutil.which("go"):
        pytest.skip("go not on PATH")
    monkeypatch.setenv("TAK_SCRATCH", str(tmp_path / "scratch"))
    root = fake_root(tmp_path, "go", lambda t: t.replace('join = "|"', 'join = "&"'))
    r = targetcheck.verify_target("go", root, only=["filter_join"])
    assert not r["ok"] and "filter_join" in r["errors"][0]


def test_a_target_with_no_bridge_builds_its_sample_with_any_language(tmp_path):
    """a new target has no hand-written bridge (any pair is composed in the run); its check still builds a
    workspace, with the run's own language first when there is one."""
    root = fake_root(tmp_path, "go", lambda t: t)
    (root / "bridges").unlink()
    (root / "bridges").mkdir()
    lang, ext = targetcheck._pair_for("go", root)
    assert lang != "go" and ext.startswith(".")
    assert targetcheck._pair_for("go", root, prefer="java") == ("java", ".java")
    r = targetcheck.verify_target("go", root, only=["regexes"])
    assert r["ok"], r["errors"]


# ---------------------------------------------------------------- a list that says it may run beside another
SLOT_OUT = ".tak-test/list.${TAK_SLOT:-0}"


def _beside_errors(tmp_path, monkeypatch, edit) -> str:
    if not shutil.which("javac"):
        pytest.skip("javac not on PATH (source ~/.local/opt/toolchains.env)")
    monkeypatch.setenv("TAK_SCRATCH", str(tmp_path))
    root = fake_root(tmp_path, "java", edit)
    r = targetcheck.verify_target("java", root, only=["recipe"])
    assert not r["ok"]
    return " ".join(r["errors"])


def test_a_list_that_names_the_slot_and_builds_beside_others_is_caught(tmp_path, monkeypatch):
    """The step that compiles the program is told it runs alone (TAK_SLOT emptied for it): with a slot it would put
    a new build in the place of the one other lists read, or remove it when the program does not build."""
    def edit(t: str) -> str:
        step = "python3 {target_dir}/runner/tak_once.py --out .tak-test/main"
        assert t.count(step) == 2
        return t.replace(step, "TAK_SLOT= " + step)
    e = _beside_errors(tmp_path, monkeypatch, edit)
    assert "names $TAK_SLOT" in e and "made, changed or removed" in e and ".tak-test/main" in e


def test_a_list_that_names_the_slot_and_writes_in_a_folder_every_call_shares_is_caught(tmp_path, monkeypatch):
    def edit(t: str) -> str:
        assert t.count(SLOT_OUT) == 2
        return t.replace("--out " + SLOT_OUT, "--out .tak-test/list")       # the wipe still names the slot
    e = _beside_errors(tmp_path, monkeypatch, edit)
    assert "names $TAK_SLOT" in e and "made, changed or removed" in e and ".tak-test/list/" in e


# ---------------------------------------------------------------- a file broken for one command is put right
def _sample(tmp_path):
    from types import SimpleNamespace
    (tmp_path / "target").mkdir()
    return SimpleNamespace(target=tmp_path / "target", root=tmp_path)


@pytest.mark.parametrize("broken, said", [
    ({"ok": True, "scope_ok": True, "errors_in_scope": []}, "is not read as an error of that file"),
    ({"ok": False, "scope_ok": False, "errors_in_scope": ["a.x:1: other words"]}, "do not say"),
])
def test_the_diagnostics_check_leaves_the_good_file_when_it_fails(tmp_path, monkeypatch, broken, said):
    """The check puts a type error in a file of the sample and builds. When the errors are not read as that file's,
    or do not say the sample's message, it answers at once: the good file is back for the checks after it."""
    ws = _sample(tmp_path)
    p = {"files": {"a.x": "good\n", "b.x": "clean\n"},
         "bad": {"file": "a.x", "text": "TYPE ERROR\n", "sibling": "b.x", "message": "mismatched"}}
    monkeypatch.setattr(targetcheck, "build", lambda w, files=None: broken if files else {"ok": True})
    ok, why = targetcheck.check_diagnostics(ws, p)
    assert not ok and said in why
    assert (ws.target / "a.x").read_text() == "good\n"


def test_the_cache_check_leaves_no_file_that_was_not_there(tmp_path, monkeypatch):
    """`[sample.edit]` with an empty `from` on a file the sample does not have: the changed file is there for the one
    test run, and gone after it (an empty file left there would be one more code file for the checks after)."""
    ws = _sample(tmp_path)
    p = {"files": {"a.x": "good\n"}, "tests": [{"name": "t", "path": "a", "status": "pass"}],
         "edit": {"file": "new.x", "from": "", "to": "broken", "test": "t"}}
    seen = []

    def tests_(w, fs, d):
        seen.append((w.target / "new.x").read_text() if (w.target / "new.x").exists() else None)
        return {fs[0]["key"]: {"status": targetcheck.FAIL if seen[-1] else targetcheck.PASS}}
    monkeypatch.setattr(targetcheck, "_tests", tests_)
    assert targetcheck.check_cache(ws, p) == (True, "")
    assert seen == [None, "broken", None] and not (ws.target / "new.x").exists()
    # a raising test run in between: the file is still put right
    (ws.target / "new.x").write_text("was here\n")

    def raising(w, fs, d):
        if (w.target / "new.x").read_text() != "was here\n":
            raise RuntimeError("stopped")
        return {fs[0]["key"]: {"status": targetcheck.PASS}}
    monkeypatch.setattr(targetcheck, "_tests", raising)
    with pytest.raises(RuntimeError):
        targetcheck.check_cache(ws, p)
    assert (ws.target / "new.x").read_text() == "was here\n"
