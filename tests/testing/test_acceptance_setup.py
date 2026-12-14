"""Return snippet setup failures to the builder instead of treating them as source-program answers."""

import dataclasses
import json
import re
import shutil
import subprocess

import pytest
import tomllib
from conftest import ROOT
from helpers.flow import tak

from tak.core.util import read_json, write_json
from tak.testing import acceptance


def _snippet(ws, cid, code, kind="snippet"):
    fx = acceptance.base.acc_dir(ws) / "fixtures" / cid
    fx.mkdir(parents=True, exist_ok=True)
    (fx / "use.py").write_text(code)
    case = {"id": cid, "unit": "acc.x", "task": "use it", "kind": kind, "source_snippet": f"fixtures/{cid}/use.py",
            "target_snippet": f"tp/examples/acc_{cid}.sh", "judge": {"mode": "exact"}}
    write_json(acceptance.base.cases_dir(ws) / f"{cid}.json", case)
    return case


def _profile(ws, monkeypatch, env_setup):
    prof = ws.profile
    p = dataclasses.replace(prof, source=dataclasses.replace(
        prof.source, env_setup=env_setup, probe_run="PYTHONPATH={env} " + prof.source.probe_run))
    monkeypatch.setattr(type(ws), "profile", property(lambda self: p))


def test_a_snippet_that_cannot_load_its_code_is_not_recorded_as_the_answer(pyws, monkeypatch):
    """whether a run reached the code is the acceptance-builder's word. The case that died on a
    missing module is not an answer (it ended with an error): it goes back to its unit, with the profile's
    setup_error as a hint; the unit answers `cannot_run` of kind setup, and the case is recorded again once the env's
    setup changes."""
    ws, root = pyws, str(pyws.root)
    _profile(ws, monkeypatch, "mkdir -p {env}")
    _snippet(ws, "plain", "print('ok')\n")
    case = _snippet(ws, "dep", "import tiny_dep\nprint(tiny_dep.X)\n")
    _snippet(ws, "fails", "import sys\nprint('no', file=sys.stderr)\nsys.exit(3)\n")    # the source's own failure
    assert tak("acceptance", "record", "--ws", root) == 0
    dep = read_json(acceptance.base.expected_path(ws, "dep"))
    assert dep["state"] == "fails" and "ModuleNotFoundError: No module named 'tiny_dep'" in dep["setup_hint"]
    assert "setup_hint" not in read_json(acceptance.base.expected_path(ws, "fails"))
    assert acceptance.run.recorded(ws, case) is None               # not graded: no answer yet
    uns, _ = acceptance.run.settle(ws)
    assert {i for i, e in uns.items()} == {"dep", "fails"}        # both go back to their unit
    assert acceptance.run.pending_record(ws) == []
    # the unit says the env did not load what it imports
    write_json(acceptance.base.cases_dir(ws) / "dep.json", {**case, "cannot_run": {
        "kind": "setup", "sign": "No module named 'tiny_dep'", "evidence": [f"cmd:{dep['log']}:1-6"],
        "why": "the source env does not have the repo's own tiny_dep module installed"}})
    acceptance.run.record(ws)                                      # (the case changed: recorded again, same answer)
    uns, _ = acceptance.run.settle(ws)
    assert uns["dep"].get("left_out") and not uns["fails"].get("left_out")
    assert acceptance.run.setup_broken(ws) == ["dep"]
    assert acceptance.run.pending_record(ws) == []                 # the same setup: not run again every time
    # the env's setup changes: the case is recorded again, now with its answer
    _profile(ws, monkeypatch, "mkdir -p {env} && echo X=7 > {env}/tiny_dep.py")
    assert [c["id"] for c in acceptance.run.pending_record(ws)] == ["dep"]
    assert tak("acceptance", "record", "--ws", root) == 0
    dep = read_json(acceptance.base.expected_path(ws, "dep"))
    assert dep["stdout"] == "7\n" and "setup_hint" not in dep and not dep.get("state")


def test_a_program_case_that_prints_the_same_words_keeps_its_answer(pyws):
    """A cli case runs the program itself: its own message that looks like a missing module is its behavior."""
    ws = pyws
    out = {"exit_code": 1, "stdout": "", "stderr": "ImportError: cannot import plugin 'x'\n"}
    assert acceptance.run.setup_failure(ws, {"kind": "cli"}, out) == ""
    assert acceptance.run.setup_failure(ws, {"kind": "snippet"}, out) == "ImportError: cannot import plugin 'x'"
    assert acceptance.run.setup_failure(ws, {"kind": "snippet"}, {**out, "exit_code": 0}) == ""


def test_every_language_that_runs_snippets_says_what_a_broken_setup_looks_like():
    seen = {}
    for f in sorted((ROOT / "profiles" / "langs").glob("*/lang.toml")):
        s = tomllib.loads(f.read_text())["source"]
        if f.parent.name == "_template":
            assert "setup_error" in s
            continue
        rx = s.get("setup_error", "")
        if s.get("probe_run"):
            assert rx, f"{f.parent.name}: probe_run without setup_error"
        if rx:
            seen[f.parent.name] = re.compile(rx, re.MULTILINE)
    said = {"js": "Error: Cannot find module 'acorn-loose'\nRequire stack:\n  code: 'MODULE_NOT_FOUND',",
            "python": "ModuleNotFoundError: No module named 'tinydb'",
            "c": "use.c:1:10: fatal error: cJSON.h: No such file or directory",
            "cpp": "/usr/bin/ld: use.o: undefined reference to `foo()'",
            "go": "use.go:3:8: no required module provides package example.com/x; to add it:",
            "java": "Exception in thread \"main\" java.lang.NoClassDefFoundError: org/x/Y",
            "csharp": "Program.cs(1,7): error CS0246: The type or namespace name 'Foo' could not be found",
            "ts": "Error: Cannot find module '/x/node_modules/superstruct/dist/index.js'",
            "ruby": "<internal:require>:136:in 'require': cannot load such file -- rainbow (LoadError)",
            "php": "PHP Fatal error:  Uncaught Error: Class \"Composer\\Semver\\Semver\" not found in /x/acc_1.php:3",
            "dart": "tool/tak_probe/acc_1.dart:1:8: Error: Couldn't resolve the package 'pub_semver' in 'package:pub_semver/pub_semver.dart'.",
            "rust": "error[E0432]: unresolved import `semver::Versio`"}
    for lang, text in said.items():
        assert seen[lang].search(text), lang
    for rx in seen.values():                       # a program's ordinary failure is not a broken setup
        assert not rx.search("Error: invalid input at line 3\nusage: prog [file]\n")


@pytest.mark.skipif(not shutil.which("node"), reason="node not installed")
def test_every_package_of_a_js_repo_is_importable_by_its_name(tmp_path):
    """Link local packages by name over installed releases when the repository's packages depend on them."""
    def put(rel, text):
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text(text)
    put("package.json", json.dumps({"devDependencies": {"bundler": "1"}}))
    put("core/package.json", json.dumps({"name": "core", "version": "8.0.0"}))
    put("core/index.js", "module.exports = 'repo core'\n")
    put("loose/package.json", json.dumps({"name": "@x/loose", "dependencies": {"core": "^8"}}))
    put("loose/index.js", "module.exports = 'loose on ' + require('core')\n")
    put("test/fixture/package.json", json.dumps({"name": "bundler"}))                # a fixture named like a dep
    put("node_modules/core/package.json", json.dumps({"name": "core", "version": "6.4.2"}))
    put("node_modules/core/index.js", "module.exports = 'npm core 6'\n")
    put("node_modules/bundler/package.json", json.dumps({"name": "bundler"}))
    put("node_modules/bundler/index.js", "module.exports = 'npm bundler'\n")
    script = str(ROOT / "scripts" / "link_local_packages.js")
    first = subprocess.run(["node", script, str(tmp_path)], capture_output=True, text=True, check=True).stdout
    assert "replaced node_modules/core -> core" in first and "linked node_modules/@x/loose -> loose" in first
    assert "bundler" not in first
    put("use.js", "console.log(require('@x/loose'), '|', require('bundler'))\n")
    out = subprocess.run(["node", "use.js"], cwd=tmp_path, capture_output=True, text=True, check=True).stdout
    assert out == "loose on repo core | npm bundler\n"
    again = subprocess.run(["node", script, str(tmp_path)], capture_output=True, text=True, check=True).stdout
    assert again == ""                                                    # all in place: nothing printed


def test_the_js_profile_links_the_repo_packages():
    s = tomllib.loads((ROOT / "profiles" / "langs" / "js" / "lang.toml").read_text())["source"]
    assert "{kit}/scripts/link_local_packages.js {src}" in s["env_setup"]
    assert "{kit}/scripts/link_local_packages.js {src}" in s["env_refresh"]
    s["env_setup"].format(env="E", src="S", kit="K")
