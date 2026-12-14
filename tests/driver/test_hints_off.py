"""A run with hints off (`hints=off`, tak/run/hints.py) goes to the end, on the fake agent.

With hints off the kit reads none of its hand-written knowledge: the profiles keep only each language's name and file
endings, there are no boundaries, bridges, builds, grammars or RULEBOOK, and every draft computed by code is empty.
The fake agent answers from the repo, as a good agent would, never from tak's drafts, and plants errors the measures
must see (a build error in the wiring and in one unit, a failing test, a wrong message of the program). KNOWN lists
every place where the kit still cannot go on without its hints (a stop, a Python error, a check that fails a right
answer, a measure that reads nothing), each with a bypass (what a person or a real agent would do), so one run finds
them all. The test fails on a break not in the list (a new rule the run cannot do without) and on a listed break that
did not happen (fixed: delete its line). A change that removes a break deletes its line; with an empty list this is
a plain smoke test.
"""
from __future__ import annotations

import dataclasses
import os
import stat

import pytest
from conftest import make_ws
from helpers.actions import tally
from helpers.analyze import ROLES, SUITES
from helpers.briefs import assert_no_mold
from helpers.fake_agent import RUN_SETS, Break, Run, drive
from helpers.fake_answers import AFTER, ANSWERS, Repo, c_source, py_source
from helpers.flow import FILES, INT, write
from helpers.process_layer import LAYER, SERVER, SHIM

from tak.core.util import read_json, write_json
from tak.source import deps

# ------------------------------------------------------------------ the known breaks and their bypasses


KNOWN: list[Break] = []


# ---- tiny-c: a calculator in C (src/: lexer, parser, evaluator, main), one test file of eval

def calc_harness(run: Run):
    """The source's program and the target's on the same cases (`tinycalc <expr>`)."""
    dt = run.ws.tak / "difftest"
    write_json(dt / "config.json", {"corpus_none_reason": "tiny-c has only hand-written cases",
                                    "source_build": "make -s tinycalc", "target_build": "",
                                    "programs": {"calc": {"source": "tinycalc", "target": "bin/program"}}})
    write(run.ws, "bin/program", f"#!/bin/sh\ncase \"$1\" in *'/0'*) echo 'error: {TINY_C.wrong}'; exit 1;; esac\necho 7\n")
    os.chmod(run.ws.target / "bin/program", stat.S_IRWXU)
    for i, expr in enumerate(["1+2*3", "7", "3+4", "14/2", "1/0"]):
        write_json(dt / "cases" / f"c{i}.json", {"id": f"c{i}", "args": [expr]})
    run.tak("verify", "harness")


TINY_C = Repo(
    "tiny-c", "fake-rust", ROLES, SUITES, packages=[], files={**FILES, "ROOT__eval_h": ["calc/src/eval_h.rs"]},
    wiring=INT,
    plans={"ROOT": {"target_module": "", "integration_files": INT["ROOT"], "api": [],
                    # src/eval.h is in no module of CodeWiki's tree: a unit translates it
                    "units": [{"id": "ROOT__eval_h", "sources": ["src/eval.h"], "owned_files": ["calc/src/eval_h.rs"],
                               "deps": ["Evaluator"]}]},
           "Expression_Frontend": {"target_module": "calc/src/frontend", "integration_files": INT["Expression_Frontend"]},
           **{n: {"target_module": fs[0], "owned_files": fs} for n, fs in FILES.items()}},
    no_contract={"Expression_Frontend"}, bad_unit="Evaluator",
    tests={"t.tests_test_eval.c": ("calc/tests/eval.rs", ["test_precedence", "test_div_zero"])},
    failing="test_div_zero",
    owner=lambda key: "CLI" if key.startswith("diff:") else "Evaluator",     # main.c prints the message
    harness=calc_harness, wrong="div by zero", right="division by zero", source=c_source,
    layer_names=("parse_expr", "eval_node", "node_free"), layer_core="Evaluator")

# ---- tiny-py: a Python tool (tinypy/: config with PyYAML, util, cli with click), one test file of util

PY_FILES = {"Config": ["tinypy/src/config.rs"], "Util": ["tinypy/src/util.rs"], "CLI": ["tinypy/src/main.rs"],
            "deps.PyYAML": ["tinypy/src/compat/yaml.rs"]}      # the facade of PyYAML (its decision says facade)
PY_INT = {"ROOT": ["Cargo.toml", "tinypy/Cargo.toml", "tinypy/src/lib.rs"], "deps": ["tinypy/src/compat/mod.rs"]}


def py_resolve(run: Run, name: str):
    """PyYAML -> serde_yaml behind a facade, click -> clap (what tests/source/test_deps.py answers)."""
    w = run.ws.current()
    entry = deps.packages(w)[name]
    crate = {"PyYAML": {"name": "serde_yaml", "version": "0.9"},
             "click": {"name": "clap", "version": "4", "features": ["derive"]}}[name]
    write_json(deps.decision_path(w, name), {
        "dep": name, "category": "framework" if name == "click" else "library", "strategy": "swap",
        "packages": [crate], "facade": name != "click",
        "surface": [{"symbol": s["symbol"], "target": "x", "notes": ""} for s in entry["surface"]],
        "gaps": [], "io": "none", "env": [], "slice": None,
        "conventions": "CLI: one clap derive struct per command; same flags and help text." if name == "click" else "",
        "rationale": "the fake resolver: the usual crate for it"})
    sd = deps.spike_dir(w, name)                  # the brief's spike: a whole small project, on every target
    entry = sd / "src/main.rs"
    entry.parent.mkdir(parents=True, exist_ok=True)
    entry.write_text("fn main() {}\n")
    (sd / "Cargo.toml").write_text(f'[package]\nname = "spike"\n[dependencies]\n{crate["name"]} = '
                                   f'"{crate["version"]}"\n')
    if name == "PyYAML":                 # how the old library behaves where the crate may differ: key order
        probe = deps.probes_dir(w, name) / "dump.py"
        probe.parent.mkdir(parents=True, exist_ok=True)
        probe.write_text("import json\nprint(json.dumps({'b': 1, 'a': [1, 2]}, sort_keys=True))\n")


PY_RUN = ("cat > tinypy-run <<'EOF'\n#!/bin/sh\nd=$(cd \"$(dirname \"$0\")\" && pwd)\n"
          "PYTHONPATH=\"$d\" exec python3 -c 'from tinypy.cli import main; main()' \"$@\"\nEOF\nchmod +x tinypy-run")
PY_PROGRAM = """#!/bin/sh
case "$*" in
  *"--key a"*) echo 1;;
  *"--key b"*) echo 2;;
  *"--key env"*) echo prod;;
  *in2.yaml*) printf 'env: dev\\nx:\\n- 1\\n- 2\\n\\n';;
  *) printf 'a: 1\\nb: 2\\nenv: dev\\n\\n';;
esac
"""


def py_harness(run: Run):
    """`main` of tinypy/cli.py on small YAML files (cli.py has no __main__: a script calls `main`)."""
    dt = run.ws.tak / "difftest"
    write_json(dt / "config.json", {"corpus_none_reason": "tiny-py has only hand-written cases",
                                    "source_build": PY_RUN, "target_build": "",
                                    "programs": {"tinypy": {"source": "tinypy-run", "target": "bin/program"}}})
    write(run.ws, "bin/program", PY_PROGRAM)
    os.chmod(run.ws.target / "bin/program", stat.S_IRWXU)
    one, two = {"in.yaml": "a: 1\nb: 2\n"}, {"in2.yaml": "x: [1, 2]\n"}
    for i, (args, files) in enumerate([(["in.yaml", "--key", "a"], one), (["in.yaml", "--key", "b"], one),
                                       (["in.yaml", "--key", "env"], one), (["in.yaml"], one), (["in2.yaml"], two)]):
        write_json(dt / "cases" / f"c{i}.json", {"id": f"c{i}", "args": args, "files": files,
                                                 "env": {"TINYPY_ENV": "dev"}})
    run.tak("verify", "harness")


TINY_PY = Repo(
    "tiny-py", "fake-py-rust",
    roles={"entries": [
        {"path": "tinypy/", "role": "migrate", "reason": "the tool", "confidence": "high"},
        {"path": "tests/", "role": "test", "reason": "its tests", "confidence": "high"},
        {"path": "pyproject.toml", "role": "build", "reason": "its package", "confidence": "high"}]},
    suites={"suites": [{"path": "tests/", "lang": "python", "drives": "api", "strategy": "translate",
                        "reason": "unit tests of util", "confidence": "high"}]},
    packages=[
        {"name": "PyYAML", "action": "resolve", "imports": ["yaml"], "at": ["tinypy/config.py:3"],
         "why": "config.py reads and writes YAML with it"},
        {"name": "click", "action": "resolve", "imports": ["click"], "at": ["tinypy/cli.py:1"],
         "why": "cli.py builds the command line with it"},
        {"name": "pytest", "action": "drop", "imports": ["pytest"], "at": ["tests/test_util.py:1"],
         "why": "the test framework: the tests are translated to the target's own"},
        {"name": "black", "action": "drop", "imports": ["black"], "at": ["pyproject.toml:7"],
         "why": "a formatter of the source, a dev tool no code imports"}],
    files=PY_FILES, wiring=PY_INT,
    plans={"ROOT": {"target_module": "", "integration_files": PY_INT["ROOT"]},
           "deps": {"target_module": "tinypy/src/compat", "integration_files": PY_INT["deps"]},
           **{n: {"target_module": fs[0], "owned_files": fs} for n, fs in PY_FILES.items()}},
    no_contract={"deps"},
    bad_unit="Util", failing="test_merge_none",
    tests={"t.tests_test_util.py": ("tinypy/tests/util.rs", ["test_merge", "test_merge_none"]),
           "t.deps.PyYAML": ("tinypy/tests/yaml_probes.rs", ["test_dump_sorts_keys"])},   # the probe's record
    owner=lambda key: "CLI" if key.startswith("diff:") else "Util", resolve=py_resolve,
    harness=py_harness, wrong="echo prod", right="echo dev", source=py_source)

# a target the kit has no profile for (no target.toml): the same repo and fake toolchain, all from the recipe
NEW_TARGET = dataclasses.replace(TINY_C, pair="fake-zz")
#the same, its C suite also kept as it is (`both`), on a target with no face: the boundary-designer takes the
# program way, ROOT's plan gives the layer to its integration unit, the layer is reviewed, the kept case runs through
# the layer's C shim and program
_KEPT_SUITES = {"suites": [{**SUITES["suites"][0], "strategy": "both", "runner": ["cc", "make"]}]}
KEPT = dataclasses.replace(NEW_TARGET, suites=_KEPT_SUITES, layer=dict(zip(LAYER, (SERVER, SHIM), strict=True)))
# a yolo run whose target test runner is not on the machine: the recipe-writer asks for it, an env-installer puts it
# in env.prefix, the run goes on with it
TOOL, TOOL_REPO = "tak-fake-runner", "tiny-c-tool"
REPOS = {"tiny-c": TINY_C, "tiny-py": TINY_PY, "tiny-c-new-target": NEW_TARGET,
         TOOL_REPO: dataclasses.replace(TINY_C, tool=TOOL), "tiny-c-kept": KEPT}


# ------------------------------------------------------------------ the runs

def _init(tmp_path, monkeypatch, repo: Repo, harness: str | None = None):
    monkeypatch.setenv("PATH", os.environ.get("PATH", ""))          # a tool the run installs leaves with the test
    # not only the test's own registry (_own_registry): a second run in a folder of its own gets one of its own
    monkeypatch.setenv("TAK_REGISTRY", str(tmp_path / "registry.json"))
    import tak.run.registry as mreg
    monkeypatch.setattr(mreg, "REGISTRY", tmp_path / "registry.json")
    from tak.profiles import folder
    tgt = repo.pair.rsplit("-", 1)[1]
    assert not (folder.profiles_dir() / "targets" / tgt).exists() or tgt == "rust"
    # CodeWiki: a tool, not a hint; acceptance cases: their own tests; another agent program: the process route
    return make_ws(tmp_path, repo.name, repo.pair, sets=("hints=off", *RUN_SETS), analyzed=False,
                   config={"acceptance": {"kind": "off"}, **({"harness": harness} if harness else {})})


@pytest.mark.parametrize("name", sorted(REPOS))
def test_a_run_with_hints_off_goes_to_the_end(name, tmp_path, monkeypatch):
    repo = REPOS[name]
    path = os.environ.get("PATH", "")
    ws = _init(tmp_path, monkeypatch, repo)
    run = Run(ws, name, KNOWN, ANSWERS, AFTER, briefs={}, info=repo)
    drive(run)
    # the same run with tak starting the agents itself (the process route, tak/driver/swarm.py; a fake agent
    # program, tests/conftest.py): the same steps, and every unit with the same receipt, tries and interruptions
    (tmp_path / "process").mkdir()
    monkeypatch.setenv("PATH", path)          # the tool the first run installed is not there for the second
    pw = _init(tmp_path / "process", monkeypatch, repo, harness="fake")
    prun = Run(pw, name, KNOWN, ANSWERS, AFTER, briefs={}, info=repo)
    drive(prun)
    assert prun.steps == run.steps and tally(pw) == tally(ws)
    # every brief an agent read: no sentence that forces a draft, no Hints section with hints off, and still
    # how to hand in the answer
    assert run.briefs
    for k, b in run.briefs.items():
        assert_no_mold(b, k)
        assert "## Hints" not in b, k
        assert "`tak " in b, f"{k}: the brief names no command to hand in the answer"
    steps = " ".join(run.steps)
    assert "['gate']" in steps, f"the planted build error of the wiring was never sent back: {run.steps}"
    # the unit's planted build error went back to it: straight (the recipe's build reader names its file) or through
    # the failure-router (a reader that names none)
    first = next(i for i, s in enumerate(run.steps) if s.startswith("implement:workflow:implement:"))
    assert any(repo.bad_unit in s for s in run.steps[first + 1:] if s.startswith(("implement:workflow:implement:",
                                                                                     "implement:workflow:buildfix:"))), \
        "the unit's planted build error was never sent back"
    assert "Hints: off" in (ws.root / "REPORT.md").read_text()
    if name == TOOL_REPO:                    # the tool was asked for, installed, and the report says so
        assert any(s.startswith("analyze:workflow:env:") or ":env:" in s for s in run.steps), run.steps
        rep = (ws.root / "REPORT.md").read_text()
        assert "## Environment" in rep and TOOL in rep
    # the code review: a unit with nothing CodeWiki read is reviewed by whole files; the units with nothing
    # to read are booked, never skipped in silence
    from tak.run import trust
    assert any(x["phase"] == "review" and x["unit"] == "unreviewed" for x in trust.lines(ws)), "review skipped"
    #with no profile, the measures that read one cannot run, and the ledger and REPORT.md say which; the target's
    #items are read by the parser, which hints off keeps (tak/core/syntax.py)
    unm = {x["unit"] for x in trust.lines(ws) if x["action"] == "not_measured"}
    from tak.profiles import folder
    has_parser = (folder.profiles_dir() / "langs" / repo.pair.rsplit("-", 1)[1] / "syntax.scm").exists()
    assert {"stub", "forbidden"} <= unm and ("definitions" in unm) != has_parser, unm
    assert "Measures that cannot run on this target" in (ws.root / "REPORT.md").read_text()
    if "ROOT__eval_h" in repo.files:         # (with a kept suite's layer, its batch goes out in the same dispatch)
        assert any(x.startswith("implement:workflow:review:[") and "'ROOT__eval_h'" in x for x in run.steps), steps
    res = read_json(ws.tak / "tests" / f"results_{ws.state['testfix']['round']}.json")
    assert res["total"] == sum(len(ns) for _, ns in repo.tests.values()) and res["failed"] == 0
    if repo.layer:                           #the layer went back to the planner, was reviewed, ran
        assert run.memo.get("layer_reviewed"), run.memo
        h = ws.state["testfix"]["history"][-1]
        assert (h.get("kept_total"), h.get("kept_passed")) == (1, 1), h
        rep = (ws.root / "REPORT.md").read_text()
        assert "layer: 2 files" in rep and "2 items forward, 0 do work" in rep, rep
    missing = {b.id for b in KNOWN if not b.repos or name in b.repos} - set(run.seen)
    assert not missing, f"known breaks that did not happen on {name} (fixed? delete their lines from KNOWN): {missing}"
