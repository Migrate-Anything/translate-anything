"""The answers of the fake agent of a whole run (tests/helpers/fake_agent.py drives it): what a good agent would
answer at each step for a small fixture repo, from the repo and never from tak's drafts, with errors planted that the
measures must see (a build error in the wiring and in one unit, a failing test, a wrong message of the program).

Used by the smokes tests/driver/test_hints_off.py (tiny-c and tiny-py to a made-up target) and
tests/driver/test_pairs_smoke.py (every language of the kit, as the old code and as the new). What the agent knows
of one repo and one target is a `Repo` record (`Run.info`); nothing here names a language: a target's file ending
and the texts of its files come from the record.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import stat
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from conftest import FAKE, ROOT

from helpers.actions import phase_of
from helpers.fake_agent import Run
from helpers.flow import plan as write_plan
from helpers.flow import write
from helpers.process_layer import BUILD, LINK
from tak.core.util import read_json, write_json
from tak.run import env, recipe
from tak.source import analyze, deps, materials

CARGO = f"{sys.executable} {ROOT}/profiles/targets/rust/runner/cargo.py build"   # the fake check prints as cargo
NEXTEST = f"{sys.executable} {ROOT}/profiles/targets/rust/runner/nextest.py results"   # the fake runner prints as nextest

# ------------------------------------------------------------------ did the measures see the planted errors?

def gate_seen(run: Run, cmd, rc, out):
    """The scaffolder left a build error in the wiring: the build gate must fail."""
    planted = run.memo.get("build_error")
    if rc == 0 and planted and "COMPILE_ERROR" in (run.ws.target / planted).read_text():
        b = run.hit("scaffold", f"silent mismeasure: `tak {' '.join(cmd[:3])}` passed a build error in {planted} "
                                f"(build command {run.ws.profile.target.check!r})")
        b.bypass(run, cmd)


def unit_seen(run: Run, cmd, rc, out):
    """Once the tests start: the unit with the planted build error came back and fixed it."""
    f = run.memo.get("unit_error")
    if f and "COMPILE_ERROR" in (run.ws.target / f).read_text():
        r = run.ws.current().receipt("implement", repo_of(run).bad_unit) or {}
        b = run.hit("implement", f"silent mismeasure: implement passed a build error in {f} (build "
                                 f"{json.dumps(r.get('build'))}, diagnostics "
                                 f"{run.ws.profile.target.diagnostics!r})")
        b.bypass(run, cmd)


def round_seen(run: Run, cmd, rc, out):
    """The test round must read the tests: the translator wrote them, one fails."""
    n = cmd[2]
    r = read_json(run.ws.current().tak / "tests" / f"results_{n}.json")
    if r["total"] == 0:
        t = run.ws.profile.target
        b = run.hit("testfix", f"silent mismeasure: the test round {n} read 0 tests (test command "
                               f"{t.test!r}, test reader {t.test_parser!r})")
        b.bypass(run, cmd)


AFTER = [(r"^verify scaffold gate", gate_seen), (r"^verify tests gate", unit_seen), (r"^check run \d+", round_seen)]


# ------------------------------------------------------------------ what a good agent knows of each fixture repo

@dataclass
class Repo:
    name: str
    pair: str
    roles: dict
    suites: dict
    packages: list[dict]                 # the dep-lister's answer
    files: dict[str, list[str]]          # unit -> its target files
    wiring: dict[str, list[str]]         # integration node -> its files
    plans: dict[str, dict]               # plan node -> its sidecar
    bad_unit: str                        # the unit whose first try has a build error
    tests: dict[str, tuple[str, list[str]]]   # test unit -> (the target test file, its tests' names)
    failing: str                         # the test that fails at first (planted)
    owner: Callable[[str], str]          # a failure's key -> the unit whose code it is about
    harness: Callable | None = None      # harness-builder: (run) -> None
    wrong: str = ""                      # the planted wrong output of the target's program, and the source's
    right: str = ""
    resolve: Callable | None = None      # dep-resolver: (run, package) -> None
    no_contract: set[str] = field(default_factory=set)
    layer: dict[str, str] = field(default_factory=dict)   # a kept suite's layer: its files and their text
    ext: str = ".rs"                     # the ending of the target's code files (the fake compiler reads these)
    manifest: str = "Cargo.toml"         # the build file the agent writes for a project of its own (a spike)
    source: Callable | None = None       # recipe-writer, source side: (folder of the sample) -> its recipe
    tool: str = ""                       # a test runner the machine lacks: the recipe-writer asks for it (yolo)
    own_tool: str = ""                   # a program of the agent's own choice, no profile names: its build runs it
    fetch: str = ""                      # the recipe's own `fetch` command (no profile's)
    layer_names: tuple[str, ...] = ()    # the names a kept suite calls, each in the layer's shim
    layer_core: str = ""                 # the unit whose code the layer forwards to


def kept_files(run: Run) -> dict[str, str]:
    return repo_of(run).layer


def repo_of(run: Run) -> Repo:
    return run.info


def is_code(run: Run, f: str) -> bool:
    return f.endswith(repo_of(run).ext)


def c_source(d: Path) -> dict:
    """A C repo's source side: the sample is built and run with cc."""
    (d / "sample.c").write_text('#include <stdio.h>\nint main(void) { puts("ok"); return 0; }\n')
    return {"run_program": {"cmd": "cc -o {tmp}/p {file} {flags} && {tmp}/p"},
            "sample": {"program": {"file": "sample.c", "prints": "ok"}}}


def py_source(d: Path) -> dict:
    """A Python repo's source side: the sample imports a package of the repo's (its setup error is told apart)."""
    (d / "sample.py").write_text("import yaml\nprint('ok')\n")
    return {"env": {"PYTHONHASHSEED": "0"},
            "run_program": {"cmd": sys.executable + " {file}", "setup_error": "^(?:ModuleNotFoundError|ImportError): "},
            "sample": {"program": {"file": "sample.py", "prints": "ok"}}}


def sh_source(d: Path) -> dict:
    """A source side with no tool of its language on the machine: a shell script stands for its program."""
    (d / "sample.sh").write_text("echo ok\n")
    return {"run_program": {"cmd": "sh {file}"}, "sample": {"program": {"file": "sample.sh", "prints": "ok"}}}


def files_of(run: Run, uid: str) -> list[str]:
    r = repo_of(run)
    if uid.startswith("int."):          # ROOT's int unit owns the layer too once its plan gave it
        return r.wiring[uid[4:]] + (list(r.layer) if uid == "int.ROOT" else [])
    return r.files[uid]


def analyst(run: Run, a, u):
    r, w = repo_of(run), run.ws.current()
    write_json(analyze.base.roles_path(w), {"found": [], **r.roles})
    write_json(analyze.base.tests_path(w), r.suites)
    write_json(analyze.base.libraries_path(w), {"libraries": []})
    run.tak("verify", "analyze")


def recipe_writer(run: Run, a, u):
    """Each side's commands for the fake toolchain (tests/fake_pair), tried on a sample: what a good agent finds by
    reading the repo and running its tools, never from the kit's profile."""
    side = u["id"].split(".", 1)[1]
    w, r = run.ws.current(), repo_of(run)
    d = recipe.files_dir(w, side, draft=True) / "sample"
    py = sys.executable
    if side == "target" and r.tool and not shutil.which(r.tool):
        # the test runner this repo uses is not on the machine: ask for it (yolo), and end this try
        write_json(env.wanted_dir(w) / f"{u['id']}.json", {"tools": [{"tool": r.tool, "why": "runs the target's tests"}]})
        return
    if side == "target":
        code = f"src/lib{r.ext}"
        write_json(d / ".fake_tests.json", {"adds": True, "fails": False})
        (d / "src").mkdir(parents=True, exist_ok=True)
        (d / code).write_text("pub fn add() {}\n")
        (d / "prog.sh").write_text("echo ok\n")
        build = f"{py} {FAKE}/fakecheck.py {r.ext}"
        rec = {"exts": [r.ext], "build": {"cmd": f"{r.own_tool} && {build}" if r.own_tool else build,
                                          "reader": {"cmd": CARGO}},
               "test": {"cmd": r.tool or f"{py} {FAKE}/faketest.py", "reader": {"cmd": NEXTEST}},
               "run_program": {"cmd": "sh {file}"},
               "sample": {"bad": {"file": code, "text": "COMPILE_ERROR\n"},
                          "tests": [{"name": "adds", "status": "pass"}, {"name": "fails", "status": "fail"}],
                          "program": {"file": "prog.sh", "prints": "ok"}}}
        if r.own_tool:
            rec["tools"] = [r.own_tool]
        if r.fetch:
            rec["fetch"] = {"cmd": r.fetch}
    else:
        d.mkdir(parents=True, exist_ok=True)
        rec = r.source(d)
    write_json(recipe.draft_path(w, side), rec)
    run.tak("verify", "recipe", side)


def env_installer(run: Run, a, u):
    """Installs each tool of its unit into the run's prefix: here a wrapper of the fake toolchain's test runner."""
    w, uid = run.ws.current(), u["id"]
    bin_ = env.prefix(w) / uid.split(".")[1] / "bin"
    bin_.mkdir(parents=True, exist_ok=True)
    out = []
    for t in env.unit(w, uid)["tools"]:
        p = bin_ / t["tool"]
        p.write_text(f"#!/bin/sh\nexec {sys.executable} {FAKE}/faketest.py \"$@\"\n")
        p.chmod(0o755)
        out.append({"tool": t["tool"], "commands": [f"write {p}"], "source": "tests/fake_pair", "version": "0.1",
                    "path": [str(bin_)], "check": f"command -v {t['tool']}"})
    write_json(env.answer_path(w, uid), {"tools": out})
    run.tak("verify", "env", uid.split(".", 1)[1])


def boundary_designer(run: Run, a, u):
    """Every caller still in the old language reaches the new code through the program the target builds (the fake
    toolchain has no other layer): what an agent says after reading the callers, never from the kit's cards."""
    from tak.boundary import design
    w = run.ws.current()
    layer = ({"layer_files": sorted(repo_of(run).layer), "build_cmd": BUILD, "artifact": "calcsrv",
              "notes": "a program of the target, one JSON line in and out; a C shim keeps the old functions"}
             if repo_of(run).layer else {"notes": "the callers run the target's program"})
    write_json(design.answer_path(w), {"groups": [{"callers": sorted(design.callers(w)), "way": "subprocess",
                                                   **layer}]})
    run.tak("verify", "boundary")


def lister(run: Run, a, u):
    write_json(deps.list_path(run.ws.current()), {"packages": repo_of(run).packages})
    run.tak("verify", "deps", deps.LIST_UID)


def resolver(run: Run, a, u):
    """The package's decision; the spike (a small build of the crate it picked) must really be built."""
    name = u["id"].removeprefix("dep.")
    repo_of(run).resolve(run, name)
    run.tak("verify", "dep", name)
    rec = run.ws.current().receipt("deps", u["id"]) or {}
    sp = rec.get("spike") or {}
    if not sp.get("dir"):
        run.hit("deps", f"silent mismeasure: the spike of {name} was not built: "
                        f"{sp.get('skipped') or sp.get('not_run') or rec.get('errors')}")
    probes = deps.probes_dir(run.ws.current(), name)
    if probes.is_dir() and any(probes.iterdir()) and not rec.get("probes"):
        b = run.hit("deps", f"silent mismeasure: the probes of {name} were not run: {rec.get('warnings')}")
        b.bypass(run, name)


def architect(run: Run, a, u):
    """The packages' conventions in one file, and the combined spike as a whole project of its own (tak fills no
    template)."""
    w = run.ws.current()
    (deps.deps_dir(w) / "CONVENTIONS.md").write_text(
        "# Conventions\n\n## click\nclap derive.\n\n## Errors\nthiserror.\n")
    crates, _ = deps.merged_packages(deps.all_decisions(w))
    d = deps.deps_dir(w) / "spikes" / "_combined"
    (d / "src").mkdir(parents=True, exist_ok=True)
    (d / "src" / f"main{repo_of(run).ext}").write_text("fn main() {}\n")
    (d / repo_of(run).manifest).write_text('[package]\nname = "combined"\n[dependencies]\n'
                                           + "".join(f'{c} = "{x["version"]}"\n' for c, x in sorted(crates.items())))
    run.tak("verify", "deps", "consolidate")


def planner(run: Run, a, u):
    """The plans; with a kept suite's layer, ROOT owns its files and lists the names the suite calls,
    each in the layer's C shim, as the boundary-designer's answer says."""
    r, w = repo_of(run), run.ws.current()
    sc = r.plans[u["id"]]
    if u["id"] == "ROOT" and r.layer:
        sc = {**sc, "integration_files": sc["integration_files"] + sorted(r.layer),
              "exports": [{"name": n, "file": "layer/shim.c"} for n in r.layer_names]}
    write_plan(w, u["id"], sc, contract=u["id"] not in r.no_contract)
    run.tak("verify", "plan", u["id"])


def scaffolder(run: Run, a, u):
    """Stubs and wiring; the first wiring of the root has a build error (planted: the gate must see it), which the
    gate unit fixes."""
    if u["id"] == "gate":
        f = run.memo["build_error"]
        write(run.ws, f, (run.ws.target / f).read_text().replace("COMPILE_ERROR\n", ""))
        return
    for f in files_of(run, u["id"]):
        if f in kept_files(run):           # the layer's files: a first version of what they say
            write(run.ws, f, kept_files(run)[f])
            continue
        write(run.ws, f, ("pub mod x;\n" if u["id"].startswith("int.") else "pub fn run() { todo!() }\n")
              if is_code(run, f) else "[package]\n")
    if u["id"] == "int.ROOT" and "build_error" not in run.memo:
        lib = [f for f in files_of(run, u["id"]) if is_code(run, f) and f not in kept_files(run)][-1]
        write(run.ws, lib, "COMPILE_ERROR\n" + (run.ws.target / lib).read_text())
        run.memo["build_error"] = lib


def implementer(run: Run, a, u):
    """The code; the first try of one unit has a build error (planted: the unit must come back). The layer's files
    (a kept suite's way to the new code) are what they say."""
    for f in files_of(run, u["id"]):
        if f in kept_files(run):
            write(run.ws, f, kept_files(run)[f])
            os.chmod(run.ws.target / f, stat.S_IRWXU)
        elif is_code(run, f):
            write(run.ws, f, f"// {u['id']}\npub fn run() {{}}\n")
    if u["id"] == repo_of(run).bad_unit and "unit_error" not in run.memo:
        f = files_of(run, u["id"])[0]
        write(run.ws, f, "COMPILE_ERROR\n" + (run.ws.target / f).read_text())
        run.memo["unit_error"] = f


def fake_tests(run: Run, passing: bool):
    """What the fake test runner reports: the tests of the test files written so far."""
    r = repo_of(run)
    names = [n for uid, (f, ns) in r.tests.items() if (run.ws.target / f).exists() for n in ns]
    write(run.ws, ".fake_tests.json", json.dumps({n: passing or n != r.failing for n in names}))


def translator(run: Run, a, u):
    """The repo's tests in the target; on the fake toolchain one fails at first (planted)."""
    from helpers.testmaps import map_of
    f, names = repo_of(run).tests[u["id"]]
    write(run.ws, f, "".join(f"#[test] fn {n.removeprefix('test_')}(){{}}\n" for n in names))
    fake_tests(run, passing=False)
    run.tak("tests", "register", u["id"], f)
    w = run.ws.current()
    from tak.testing.translated import testunits
    if not next(x for x in testunits.inventory(w)["units"] if x["id"] == u["id"]).get("package"):   # a probe: no map
        m = w.root / f"map_{u['id']}.json"
        m.write_text(json.dumps(map_of(w, u["id"], {n: [n.removeprefix("test_")] for n in names})))
        run.tak("tests", "map", u["id"], str(m))
    run.tak("verify", "tests", u["id"])


def fixer(run: Run, a, u):
    """The fixers fix the failing test and the program's message."""
    fake_tests(run, passing=True)
    r = repo_of(run)
    if (p := run.ws.target / "bin" / "program").exists():
        p.write_text(p.read_text().replace(r.wrong, r.right))


def master(run: Run, a, u):
    """The agent that owns the fix loop: it reads what fails in the round it starts from, fixes the failing test and
    the program's message, measures a round of its own, and hands in with nothing left."""
    from tak.phases import loops
    from tak.phases.common import master as m
    w = run.ws.current()
    ph = phase_of(a)
    base = m.base(w, loops.loop(ph))
    _, out = run.tak("check", "failing", str(base))
    assert json.loads(out)["failures"], f"the master was sent with nothing failing in round {base}: {out}"
    fixer(run, a, u)
    run.tak("check", "run", str(base + 1), job=True)
    for rx, fn in run.after:                                # the round the master ran is a measure as any other
        if re.search(rx, f"check run {base + 1}"):
            fn(run, ["check", "run", str(base + 1)], 0, "")
    _, out = run.tak("check", "failing", str(base + 1))
    assert not json.loads(out)["failures"], out
    run.tak("verify", "master", ph)


def measurer(run: Run, a, u):
    """The agent that builds the measure (tak/phases/measure/measure.py): for each part that is not in place it does what the
    unit of that name did when the tests phase was a chain of units, in the order of the list, then hands in."""
    from tak.phases.measure import measure as m
    from tak.source.analyze import keptbook
    w = run.ws.current()
    ph = phase_of(a)
    did: set[str] = set()
    while todo := [p for p in m.todo(w, ph) if p.key not in did]:
        key = todo[0].key
        did.add(key)
        if key == "difftest.source":
            repo_of(run).harness(run)
            run.tak("verify", "harness", "source")
        elif key == "difftest.harness":
            run.tak("verify", "harness")
        elif key == "gate":
            run.tak("verify", "tests", "gate", job=True)
        elif key.endswith(".baseline"):
            s = next(s for s in keptbook.suites(w) if keptbook.baseline_uid(s) == key)
            run.tak("kept", "baseline", keptbook.sid(s), job=True)
        elif key.startswith("kept."):
            kept_harness(run, a, {"id": key})
        elif key.startswith("t."):
            translator(run, a, {"id": key})
        else:
            raise AssertionError(f"the fake agent that builds the measure has no answer for the part {key!r}")
    rc, _ = run.tak("verify", "master", ph, ok=False)
    if rc and (found := m.told(w)):        # what tak's own measures found, said this once: it leaves each, with a word
        from tak.run import scratch
        (scratch.folder(w, ph, m.UID) / m.LEFT).write_text(
            "".join(f"- `{f['id']}`: the fake program has no such case to add\n" for f in found))
    if rc:
        run.tak("verify", "master", ph)


def surveyor(run: Run, a, u):
    """The repo's non-code files (its build file, notes) are not needed in the target."""
    w = run.ws.current()
    write_json(materials.plan_path(w), {"entries": [{"path": f["path"], "verdict": "drop",
                                                     "reason": "the build file and notes of the source program"}
                                                    for f in materials.inventory(w)["files"]]})
    run.tak("verify", "materials", "plan")


def reviewer(run: Run, a, u):
    """A code-reviewer: each item of its batch (a whole file here: the fake graph has no functions) needs no code; the
    layer's items  forward to the evaluator."""
    from tak.testing.target import review
    b = next(b for b in review.batches(run.ws) if b["id"] == u["id"])
    if b.get("layer"):
        core = f"{repo_of(run).files[repo_of(run).layer_core][0]}::run"
        ans = {f"{f}::{'eval_node' if f.endswith('.c') else 'json'}": {"verdict": "forwards", "target": core}
               for f in b["functions"]}
        run.memo["layer_reviewed"] = True
    else:
        ans = {c: {"verdict": "not_needed", "reason": "the fake toolchain has nothing to judge"} for c in b["functions"]}
    write_json(run.ws.tak / "review" / "draft" / f"{u['id']}.json", {"functions": ans})
    run.tak("verify", "review", u["id"])


def kept_harness(run: Run, a, u):
    """A kept suite's two halves: the source's test program built by its Makefile, and on the target side
    the same test program linked with the layer's C shim, which runs the layer's program."""
    from tak.source.analyze import keptbook
    w = run.ws.current()
    s = next(s for s in keptbook.suites(w) if u["id"].startswith(keptbook.uid_of(s)))
    if u["id"].endswith(keptbook.TARGET):
        write_json(keptbook.target_path(w, s), {"target_prebuild": BUILD, "target_build": LINK})
    else:
        write_json(keptbook.config_path(w, s), {"suite": s["path"], "needs": ["cc", "make"],
                                            "source_build": "make -s test_eval", "programs": [],
                                            "cases": [{"id": "eval", "cmd": "./test_eval", "check": "exit",
                                                       "files": ["tests/test_eval.c"]}]})
    run.tak("verify", "kept", u["id"])


def harness_builder(run: Run, a, u):
    return kept_harness(run, a, u) if u["id"].startswith("kept.") else repo_of(run).harness(run)


def suite_judge(run: Run, a, u):
    """The test-judge on the suites the analyst did not keep: it agrees with each."""
    from tak.source.analyze import suitereview
    write_json(suitereview.answer_path(run.ws), {"suites": [
        {"path": p, "verdict": "agree", "reason": "the fake suite tests the code's internals"}
        for p in suitereview.to_review(run.ws)]})
    run.tak("verify", "analyze", suitereview.UID)


ANSWERS = {("analyze", "source-analyst"): analyst, ("analyze", "recipe-writer"): recipe_writer,
           ("analyze", "test-judge"): suite_judge,
           ("env", "env-installer"): env_installer, ("deps", "dep-lister"): lister,
           ("boundary", "boundary-designer"): boundary_designer, ("deps", "dep-resolver"): resolver,
           ("deps", "dep-architect"): architect,
           ("plan", "*"): planner, ("scaffold", "*"): scaffolder, ("implement", "*"): implementer,
           ("tests", "harness-builder"): harness_builder,          # a kept suite's source half, after the analysis
           ("tests|measure", "measure-master"): measurer,
           ("testfix", "master-fixer"): master,
           ("materials", "materials-surveyor"): surveyor, ("review", "code-reviewer"): reviewer}
