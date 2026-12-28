"""Run acceptance programs in isolated case directories using the profiles' real commands.
Each program must read its own case inputs without consuming or creating files in the target repository."""

import os
import shlex
import shutil
import subprocess
from pathlib import Path

import pytest
import tomllib
from conftest import ROOT
from helpers.core import commit_all

PROFILES = ROOT / "profiles"


def _tool(*names):
    return pytest.mark.skipif(not all(shutil.which(n) for n in names),
                              reason=f"needs {', '.join(names)} (source ~/.local/opt/toolchains.env)")


def _listing(d: Path) -> dict[str, float]:
    return {str(p.relative_to(d)): p.stat().st_mtime for p in sorted(d.rglob("*")) if p.is_file()}


def _run(cmd: str, case: Path) -> subprocess.CompletedProcess:
    (case / "data.json").write_text('"from the case"')
    return subprocess.run(cmd, shell=True, cwd=case, capture_output=True, text=True, timeout=300, check=False,
                          env={**os.environ})


def _check(r, case: Path, before: dict, root: Path) -> None:
    assert r.returncode == 0, r.stderr[-2000:]
    assert r.stdout.strip() == "ok", (r.stdout, r.stderr[-1000:])
    assert (case / "out.txt").read_text() == '"from the case"'
    after = _listing(root)
    assert after == before, f"the program changed the build folder: {sorted(set(after) ^ set(before))}"


def _target(name: str) -> dict:
    raw = tomllib.loads((PROFILES / "targets" / name / "target.toml").read_text())
    return raw.get("target", raw)


def _snippet(tmp_path: Path, name: str, lib: dict[str, str], prog: str) -> None:
    t = _target(name)
    target, case = tmp_path / "target", tmp_path / "case"
    case.mkdir()
    for rel, text in lib.items():
        (target / rel).parent.mkdir(parents=True, exist_ok=True)
        (target / rel).write_text(text)
    f = target / t["snippet_file"].format(id="cwd")
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(prog)
    before = _listing(target)
    # as tak/testing/acceptance/run.py _snippet_cmd fills it, after the profile's own folder (a script the kit ships
    # beside it), filled when a profile is loaded (tak/profiles/pairs.py fill_readers)
    tpl = t["snippet_run"].replace("{target_dir}", shlex.quote(str(PROFILES / "targets" / name)))
    cmd = tpl.format(target=shlex.quote(str(target)), file=shlex.quote(str(f)), name=f.stem, tmp=case)
    _check(_run(cmd, case), case, before, target)


@_tool("javac", "java")
def test_java_snippet_runs_in_the_case_folder(tmp_path):
    lib = {"src/main/java/org/calc/Calc.java": "package org.calc;\npublic final class Calc {\n"
           "    public static String echo(String s) { return s; }\n}\n"}
    prog = ("import java.nio.file.*;\nimport org.calc.Calc;\npublic class acc_cwd {\n"
            "  public static void main(String[] a) throws Exception {\n"
            "    String s = Files.readString(Path.of(\"data.json\"));\n"
            "    Files.writeString(Path.of(\"out.txt\"), Calc.echo(s));\n    System.out.println(\"ok\");\n  }\n}\n")
    _snippet(tmp_path, "java", lib, prog)


@_tool("go")
def test_go_snippet_runs_in_the_case_folder(tmp_path):
    lib = {"go.mod": "module example.com/calc\n\ngo 1.21\n",
           "calc/calc.go": "package calc\n\nfunc Echo(s string) string { return s }\n"}
    prog = ('package main\n\nimport (\n\t"fmt"\n\t"os"\n\n\t"example.com/calc/calc"\n)\n\n'
            'func main() {\n\tb, err := os.ReadFile("data.json")\n\tif err != nil {\n\t\tpanic(err)\n\t}\n'
            '\tif err := os.WriteFile("out.txt", []byte(calc.Echo(string(b))), 0o644); err != nil {\n\t\tpanic(err)\n\t}\n'
            '\tfmt.Println("ok")\n}\n')
    _snippet(tmp_path, "go", lib, prog)


@_tool("tsc", "node")
def test_ts_snippet_runs_in_the_case_folder(tmp_path):
    lib = {"src/calc.ts": "export function echo(s: string): string { return s; }\n"}
    prog = ('import * as fs from "fs";\nimport { echo } from "../src/calc";\n'
            'fs.writeFileSync("out.txt", echo(fs.readFileSync("data.json", "utf8")));\nconsole.log("ok");\n')
    _snippet(tmp_path, "ts", lib, prog)


# ---------------------------------------------------------------- the source side: probe_run
def _probe(tmp_path: Path, lang: str, env_files: dict[str, str], prog: str, ext: str) -> None:
    s = tomllib.loads((PROFILES / "langs" / lang / "lang.toml").read_text())["source"]
    env, case, acc = tmp_path / "env", tmp_path / "case", tmp_path / "acc"
    for d in (env, case, acc):
        d.mkdir(exist_ok=True)
    for rel, text in env_files.items():
        (env / rel).write_text(text)
    f = acc / f"acc_cwd{ext}"
    f.write_text(prog)
    before = _listing(env)
    cmd = s["probe_run"].format(env=env, file=shlex.quote(str(f)), tmp=case, flags="")
    r = _run(cmd, case)
    assert r.returncode == 0, r.stderr[-2000:]
    assert r.stdout.strip() == "ok", (r.stdout, r.stderr[-1000:])
    assert (case / "out.txt").read_text() == '"from the case"'
    assert not {Path(p).name for p in set(_listing(env)) - set(before)} & {"out.txt", "data.json"}


@_tool("go")
def test_go_probe_runs_in_the_case_folder(tmp_path):
    prog = ('package main\n\nimport (\n\t"fmt"\n\t"os"\n)\n\nfunc main() {\n\tb, err := os.ReadFile("data.json")\n'
            '\tif err != nil {\n\t\tpanic(err)\n\t}\n\tos.WriteFile("out.txt", b, 0o644)\n\tfmt.Println("ok")\n}\n')
    _probe(tmp_path, "go", {"go.mod": "module example.com/src\n\ngo 1.21\n"}, prog, ".go")


@_tool("node")
def test_js_probe_runs_in_the_case_folder(tmp_path):
    prog = ('const fs = require("fs");\nfs.writeFileSync("out.txt", fs.readFileSync("data.json", "utf8"));\n'
            'console.log("ok");\n')
    _probe(tmp_path, "js", {}, prog, ".js")


def test_python_probe_runs_in_the_case_folder(tmp_path):
    env = tmp_path / "env"
    (env / "bin").mkdir(parents=True)
    (env / "bin" / "python").symlink_to(shutil.which("python3"))
    prog = 'open("out.txt", "w").write(open("data.json").read())\nprint("ok")\n'
    _probe(tmp_path, "python", {}, prog, ".py")


# ---------------------------------------------------------------- a measure must leave the target as it found it (A2)
def test_git_put_back_undoes_only_what_a_command_did(tmp_path):
    from tak.core import git
    repo = tmp_path / "t"
    (repo / "src").mkdir(parents=True)
    (repo / "src" / "a.txt").write_text("a\n")
    (repo / "keep.txt").write_text("k\n")
    (repo / ".gitignore").write_text("/build\n")
    commit_all(repo, "base")
    (repo / "keep.txt").write_text("an edit made before the command\n")
    before = git.status(repo)
    (repo / "src" / "a.txt").write_text("changed by the command\n")
    (repo / "data" / "deep").mkdir(parents=True)
    (repo / "data" / "deep" / "bank.json").write_text("{}")
    (repo / "build").mkdir()
    (repo / "build" / "out.o").write_text("")                             # gitignored: a build folder
    d = git.dirtied(before, git.status(repo))
    assert d == {"data/deep/bank.json": "??", "src/a.txt": " M"}
    git.put_back(repo, d)
    assert (repo / "src" / "a.txt").read_text() == "a\n" and not (repo / "data").exists()
    assert (repo / "keep.txt").read_text() == "an edit made before the command\n"     # not the command's
    assert (repo / "build" / "out.o").exists()
    assert git.status(repo) == before


def _calc_ws(ws, monkeypatch, snippet_run):
    """The tinypy workspace of test_acceptance.py, at its first test round, with two snippet cases: `junk` writes a
    file into its current folder, `cfg` writes nothing (and fails: the library is wrong)."""
    import dataclasses
    import json

    from helpers.flow import tak, write
    from helpers.measure import hands_in
    from test_acceptance import builder_out, nxt, plan_py

    from tak.core.util import write_json
    from tak.testing import acceptance
    root = str(ws.root)
    prof = ws.profile
    good = dataclasses.replace(prof, target=dataclasses.replace(prof.target, snippet_run=snippet_run))
    monkeypatch.setattr(type(ws), "profile", property(lambda self: good))
    plan_py(ws)
    ws.set_phase("testfix")
    builder_out(ws)                       # the agent that builds the measure is out: the test writes its cases
    write_json(acceptance.base.features_path(ws), {"kind": "app", "backends": [], "features": [
        {"id": "junk", "title": "save", "group": "use"}, {"id": "cfg", "title": "load", "group": "use"}]})
    assert tak("verify", "acceptance", "acc.features", "--ws", root) == 0
    for cid, mod, src, tgt in (("junk", "Util", "open('bank.json', 'w').write('1')\nprint('saved')\n",
                                "echo 1 > bank.json\necho saved\n"),
                               ("cfg", "Config", "print('cfg ok')\n", "echo cfg\n")):
        fx = acceptance.base.acc_dir(ws) / "fixtures" / cid
        fx.mkdir(parents=True, exist_ok=True)
        (fx / "use.py").write_text(src)
        write(ws, f"tp/examples/acc_{cid}.sh", tgt)
        write_json(acceptance.base.cases_dir(ws) / f"{cid}.json", {
            "id": cid, "unit": "acc.use", "task": f"use {mod}", "kind": "snippet",
            "source_snippet": f"fixtures/{cid}/use.py", "target_snippet": f"tp/examples/acc_{cid}.sh",
            "covers": {"features": [cid], "modules": [mod]}, "judge": {"mode": "exact"}})
    assert tak("verify", "acceptance", "acc.use", "--ws", root) == 0
    assert tak("acceptance", "record", "--ws", root) == 0
    assert hands_in(ws) == 0
    write(ws, ".fake_tests.json", json.dumps({"test_a": True}))
    assert "check run 0" in nxt(ws)["cmd"]
    return root


def test_a_snippet_run_in_the_target_is_caught_and_its_files_put_back(pyws, monkeypatch):
    """A profile whose snippet_run cds into the target: the case that wrote a file there is not graded and no fixer
    gets it (the kit's fault, not the code's); the file is gone; a case that left nothing is graded as before."""
    from helpers.flow import tak

    from tak.testing import acceptance
    ws = pyws
    root = _calc_ws(ws, monkeypatch, "cd {target} && sh {file}")
    assert tak("check", "run", "0", "--ws", root) == 0
    res = acceptance.judge.final(ws, 0)
    assert res["junk"]["status"] == "target_dirtied" and res["junk"]["files"] == ["bank.json"]
    assert "bank.json" in res["junk"]["reason"] and "not the code's" in res["junk"]["reason"]
    assert not (ws.target / "bank.json").exists()
    assert res["cfg"]["status"] == "fail"
    assert [f["key"] for f in acceptance.judge.failures(ws, 0)] == ["acc:cfg"]


def test_a_snippet_run_in_its_folder_leaves_the_target_alone(pyws, monkeypatch):
    from helpers.flow import tak

    from tak.testing import acceptance
    ws = pyws
    root = _calc_ws(ws, monkeypatch, "sh {file}")
    assert tak("check", "run", "0", "--ws", root) == 0
    res = acceptance.judge.final(ws, 0)
    assert res["junk"]["status"] == "pass" and res["cfg"]["status"] == "fail"
    assert not (ws.target / "bank.json").exists()
    assert not (ws.tak / "tests" / "round_0" / "dirtied.json").exists()


def test_a_measure_that_leaves_files_in_the_target_is_cleaned_and_said(pyws, monkeypatch):
    """The translated tests (or difftest, kept suites) wrote into the target: which case did it is not known there,
    so tak only puts the files back and says it in REPORT's notes."""
    from helpers.flow import tak
    from test_acceptance import nxt

    from tak.testing.translated import tests
    ws = pyws
    root = _calc_ws(ws, monkeypatch, "sh {file}")
    real = tests.run_tests

    def leaky(ws_, n):
        (ws_.target / "test.db").write_text("x")
        return real(ws_, n)
    monkeypatch.setattr(tests, "run_tests", leaky)
    assert tak("check", "run", "0", "--ws", root) == 0
    assert not (ws.target / "test.db").exists()
    from tak.core.util import read_json
    assert read_json(tests.dirtied_path(ws, 0)) == {"the translated tests": ["test.db"]}
    nxt(ws)
    notes = [n["msg"] for n in ws.state.get("notes", [])]
    assert any("the translated tests changed the target repo" in m and "test.db" in m for m in notes)
