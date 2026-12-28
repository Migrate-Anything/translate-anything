"""A repo split into modules (no LLM): one split round groups tiny-c's folders (src/core/, src/cli/) into `core` and
`cli`; each module runs the usual phases in its own .tak/modules/<id>/, called modules first; then the whole repo goes
on to materials and report."""

import json

import pytest
from conftest import FIX, drop_materials
from helpers.analyze import nxt, units_of
from helpers.fixloop import master_returns, the_master
from helpers.flow import phase_of, plan, tak, write
from helpers.modules import to_modules
from helpers.snapshot import same_as_golden

from tak.boundary import design, exportlayer, linkage
from tak.core.util import read_json, write_json
from tak.phases.modules import hybrid
from tak.phases.modules.loops import INTFIX, WIREFIX
from tak.phases.table import brief
from tak.run import modulesjson, trust
from tak.run.ws import ModuleWorkspace, Workspace
from tak.source import analyze, moduletree
from tak.testing import mixedbook


@pytest.fixture
def ws(mws):
    """tiny-c with folders: a folder is the smallest piece of a module."""
    return mws


def plan_core(core):
    """core's plans (tests/driver/test_flow.py tests the plan step) and its "target crate": the C code built as libcore.a."""
    plan(core, "Expression_Frontend", {"target_module": "core/src/frontend", "integration_files": ["core/src/frontend/mod.rs"]}, contract=False)
    for n, f in (("Lexer", "core/src/frontend/lexer.rs"), ("Parser", "core/src/frontend/parser.rs"),
                 ("Evaluator", "core/src/eval.rs")):
        plan(core, n, {"target_module": f, "owned_files": [f]})
    for f in ("core/src/frontend/lexer.rs", "core/src/frontend/parser.rs", "core/src/eval.rs", "core/src/ffi.rs",
              "core/src/frontend/mod.rs", "Cargo.toml", "core/Cargo.toml", "core/src/lib.rs"):
        write(core, f, "pub fn x() {}\n")
    for f in ("lexer.c", "lexer.h", "parser.c", "parser.h", "eval.c", "eval.h"):
        write(core, f"core/csrc/{f}", (FIX / "tiny-c" / "src" / f).read_text())


PREBUILD = "mkdir -p target/release && cd core/csrc && cc -c lexer.c parser.c eval.c && ar rcs ../../target/release/libcore.a *.o"
MIXED_MAKEFILE = ("tinycalc:\n\t$(CC) -O2 -o $@ src/cli/main.c $(TAK_TARGET_DIR)/release/libcore.a\n"
                  "test_eval:\n\t$(CC) -O2 -o $@ tests/test_eval.c $(TAK_TARGET_DIR)/release/libcore.a\n")


def mixed_build(ws, core):
    """integrate: the hybrid-builder wires core into the old build; one wrong answer is found and fixed."""
    root = str(ws.root)
    a = nxt(ws)
    assert [(u["id"], u["agent"]) for u in units_of(a)] == [("hyb.core", "hybrid-builder")]
    t = mixedbook.tree(core)
    assert (t / "src" / "core" / "eval.c").exists() and (t / ".git").exists()
    b = brief(core, "integrate", "hyb.core")
    assert "### `build.style`" in b.split("\n## Hints\n")[1]                 # the kit's advice: a hint
    assert "wire module `core`" in b and "fake mixed build" not in b and str(t) in b
    assert "build system `make`" in b and "Linking a ready-made static library into a make build" in b
    assert "cargo" not in b.lower().split("build system `make`")[1]
    cases = [{"id": "eval", "cmd": "./test_eval", "check": "exit", "files": ["tests/test_eval.c"]},
             *[{"id": f"calc{i}", "cmd": f"./tinycalc '{e}'", "check": "same", "files": ["src/cli/main.c"]}
               for i, e in enumerate(["1+2*3", "2*3", "(1+2)*3", "7", "1/0"])]]
    write_json(mixedbook.config_path(core), {"suite": "integrate", "needs": ["cc", "make", "ar"],
                                          "source_build": "make -s tinycalc test_eval", "target_prebuild": PREBUILD,
                                          "target_build": "make -s tinycalc test_eval", "cases": cases})
    assert tak("verify", "hybrid", "--ws", root) == 1                      # the old code is still in the tree
    assert any("old code is still in the mixed tree" in e for e in core.receipt("integrate", "hyb.core")["errors"])
    for f in ("lexer.c", "parser.c", "eval.c"):
        (t / "src" / "core" / f).unlink()
    (t / "Makefile").write_text(MIXED_MAKEFILE)
    assert tak("verify", "hybrid", "--ws", root) == 0, core.receipt("integrate", "hyb.core")["errors"]
    #the agent's own tries of the layer, run by tak; an old file kept with a reason
    cfg = read_json(mixedbook.config_path(core))
    write_json(mixedbook.config_path(core), {**cfg, "checks": [{"cmd": "./test_eval", "why": "C calls the library"}]})
    assert tak("verify", "hybrid", "--ws", root) == 0
    write_json(mixedbook.config_path(core), {**cfg, "checks": [{"cmd": "false", "why": "a try that fails"}]})
    assert tak("verify", "hybrid", "--ws", root) == 1
    assert any("[hybrid.checks]" in e for e in core.receipt("integrate", "hyb.core")["errors"])
    for _ in range(core.config["max_attempts"]):          # the last try: a warning, and the rounds go on
        core.bump_attempt("integrate", "hyb.core")
    assert tak("verify", "hybrid", "--ws", root) == 0
    assert "[hybrid.checks]" in core.receipt("integrate", "hyb.core")["late"][0]
    assert any(x["unit"] == "hyb.core" and "hybrid.checks" in x["checks"] for x in trust.lines(core))
    core.reset_tries("integrate", "hyb.core")
    (t / "src" / "core" / "eval.c").write_text("/* a shim */\n")
    write_json(mixedbook.config_path(core), cfg)
    assert tak("verify", "hybrid", "--ws", root) == 1                      # an old file, no reason
    write_json(mixedbook.config_path(core), {**cfg, "kept_old": {"src/core/eval.c": "a shim the callers include"}})
    assert tak("verify", "hybrid", "--ws", root) == 0
    (t / "src" / "core" / "eval.c").unlink()
    write_json(mixedbook.config_path(core), cfg)
    assert tak("verify", "hybrid", "--ws", root) == 0
    # An old build with no readable symbols leaves the export check unmeasured.
    (core.tak / "built_nothing").mkdir()
    assert any("could not read what the old build exports" in p
               for p in exportlayer.export_problems(core, core.tak / "built_nothing"))
    # a suite the analysis keeps to run as it is, with tests in this module, must run in the mixed build
    tj = read_json(analyze.base.tests_path(ws))
    write_json(analyze.base.tests_path(ws), {**tj, "suites": [{**tj["suites"][0], "strategy": "both"}]})
    from tak.boundary.callers import kept_caller_kinds
    fresh_core = ModuleWorkspace(ws, "core")              # nothing cached: its config reads the kept suite's kind
    assert kept_caller_kinds(fresh_core) == {"c-abi"} and "core/src/ffi/**" in design.forbidden_allowed_in(fresh_core)
    cfg = read_json(mixedbook.config_path(core))
    assert hybrid.kept_suite_problems(core, cfg) == []                    # case `eval` runs tests/test_eval.c
    calc_only = {**cfg, "cases": cfg["cases"][1:]}
    assert "are run by no case: tests/test_eval.c" in hybrid.kept_suite_problems(core, calc_only)[0]
    # a test's name in a command is no proof that the command runs it: only "files" counts
    named = {**cfg, "cases": [{**c, "files": []} if c["id"] == "eval" else c for c in cfg["cases"]]}
    assert "./test_eval" in str(named["cases"]) and hybrid.kept_suite_problems(core, named)
    assert hybrid.kept_suite_problems(core, {**calc_only, "left_out": {"tests/test_eval.c": "needs a GUI"}}) == []
    assert "no kept suite and no test file" in hybrid.kept_suite_problems(
        core, {**cfg, "left_out": {"tests/nothing.c": "a reason"}})[0]
    assert "needs a reason" in hybrid.kept_suite_problems(core, {**calc_only, "left_out": {"tests/": ""}})[0]
    assert hybrid.kept_suite_problems(core, {**calc_only, "left_out": {"tests/": "needs a GUI"}}) == []
    write_json(analyze.base.tests_path(ws), tj)
    patch = mixedbook.patch_path(core, "core").read_text()
    assert "deleted file mode" in patch and "libcore.a" in patch
    a = nxt(ws)
    assert "integrate baseline" in a["cmd"]
    assert tak("integrate", "baseline", "--ws", root) == 0
    # round 0: the "target" multiplies wrong
    ev = core.target / "core" / "csrc" / "eval.c"
    ev.write_text(ev.read_text().replace("a * b", "a + b"))
    a = nxt(ws)
    assert "integrate run 0" in a["cmd"]
    assert tak("integrate", "run", "0", "--ws", root) == 0
    res = read_json(hybrid.results_path(core, 0))
    assert res["total"] == 6 and res["passed"] < 6 and not res["build_errors"]
    # the mixed build's fix loop has one agent, the master (tak/phases/common/fixloop.py): it fixes and measures again
    a = nxt(ws)
    the_master(a)
    assert phase_of(a) == "intfix"
    b = brief(core, "intfix", "master")
    assert "Here the measure is a mixed build" in b and str(t) in b and "tak verify hybrid" in b
    assert "tak integrate run <n>" in b and "tak check failing <n> --loop intfix" in b
    assert "tak integrate baseline" in b and "tak check again" not in b
    from tak.phases.common import master
    assert set(master.failing(core, INTFIX, 0)["failing"]) == {"integrate"}
    assert master_returns(ws, a, lambda: ev.write_text(ev.read_text().replace("case '*': *out = a + b",
                                                                              "case '*': *out = a * b")),
                          phase="intfix") == 1
    assert read_json(hybrid.results_path(core, 1))["passed"] == 6


def phase(w):
    w._state = None
    return w.state["phase"]


def test_modules_run_one_after_the_other(ws):
    root = str(ws.root)
    to_modules(ws)
    a = nxt(ws)
    ws._state = None
    assert ws.state["phase"] == "modules" and ws.state["module"] == "core"
    core = ModuleWorkspace(ws, "core")
    assert phase(core) == "deps" and a["module"] == "core" and "deps scan" in a["cmd"]
    assert tak("deps", "scan", "--ws", root) == 0              # --ws is the top: the command works on the module
    assert (core.tak / "deps" / "draft.json").exists() and not (ws.tak / "deps").exists()
    from tak.cli.report.status import status
    st = status(ws.current())
    assert st["phase"] == "deps" and st["module"] == "core" and st["split"]["order"] == ["core", "cli"]

    # before the plan: how cli (still in C) reaches core
    a = nxt(ws)
    assert phase(core) == "plan" and [u["id"] for u in units_of(a)] == ["core"] and "boundary" in a["label"]
    from tak.boundary import design
    assert sorted(design.callers(core)) == ["cli"]
    write_json(design.answer_path(core), {"groups": [{"callers": ["cli"], "way": "c-abi",
                                                      "notes": "core exports its C functions; cli links them"}]})
    assert tak("verify", "boundary", "--ws", root) == 0

    # plan: core's ROOT must export what cli (still in C) calls
    a = nxt(ws)
    assert phase(core) == "plan" and [u["id"] for u in units_of(a)] == ["ROOT"]
    assert design.forbidden_allowed_in(core) == ["core/src/ffi/**"]       # c-abi's export layer may use unsafe
    assert design.forbidden_allowed_in(ModuleWorkspace(ws, "cli")) == []   # no caller in the old language
    b = brief(core, "plan", "ROOT")
    assert "This is module `core`" in b and "Module `cli` stays in the old language" in b and '"exports"' in b
    assert "way `c-abi`" in b and "core exports its C functions; cli links them" in b
    assert "(3 names: eval_node, node_free, parse_expr)" in b and "2 types and macros" in b
    assert analyze.base.files_with(core, "migrate") == ["src/core/eval.c", "src/core/eval.h", "src/core/lexer.c",
                                                   "src/core/lexer.h", "src/core/parser.c", "src/core/parser.h"]
    side = {"target_module": "", "integration_files": ["Cargo.toml", "core/Cargo.toml", "core/src/lib.rs"],
            "owned_files": ["core/src/ffi.rs"]}
    plan(core, "ROOT", side)
    assert tak("verify", "plan", "ROOT", "--ws", root) == 0              # no exports: advice
    assert any('ROOT lists no "exports"' in x["text"] and "eval_node" in x["text"]
               for x in core.receipt("plan", "ROOT")["lint"])
    plan(core, "ROOT", {**side, "exports": [{"name": "parse_expr", "file": "core/src/ffi.rs"}]})
    assert tak("verify", "plan", "ROOT", "--ws", root) == 0              # which names: advice
    assert any("exports miss 2 names" in x["text"] for x in core.receipt("plan", "ROOT")["lint"])
    plan(core, "ROOT", {**side, "exports": [{"name": n, "file": "core/src/ffi.rs"}
                                            for n in ("parse_expr", "eval_node", "node_free")]})
    assert tak("verify", "plan", "ROOT", "--ws", root) == 0

    # the rest of core's phases are tests/driver/test_flow.py's: skip to its last step, the mixed build
    plan_core(core)
    core.set_phase("integrate")
    mixed_build(ws, core)
    a = nxt(ws)
    ws._state = None
    assert ws.state["modules_done"] == ["core"] and ws.state["module"] == "cli"
    cli = ModuleWorkspace(ws, "cli")
    assert a["module"] == "cli" and "deps scan" in a["cmd"]
    assert phase(core) == "done" and (core.tak / "receipts" / "plan" / "ROOT.json").exists()
    assert tak("deps", "scan", "--ws", root) == 0
    a = nxt(ws)
    b = brief(cli, "plan", "ROOT")
    assert "Modules done before it are already in the target repo: `core`" in b and "stays in the old" not in b
    assert analyze.base.files_with(cli, "migrate") == ["src/cli/main.c"] and analyze.base.files_with(cli, "test") == []
    cli.set_phase("integrate")
    a = nxt(ws)                                  # cli: no code in the old language calls it, no mixed build
    ws._state = None
    assert ws.state["phase"] == "wire" and ws.state["modules_done"] == ["core", "cli"]
    assert [(u["id"], u["agent"]) for u in units_of(a)] == [("wire.cli.core", "integrator")]
    b = brief(ws, "wire", "wire.cli.core")
    assert "`core/src/ffi.rs`" in b and "**drop**" in b
    from tak.phases.modules import wire, wireplace
    write_json(wire.decision_path(ws, "wire.cli.core"), {"action": "drop", "files": ["core/src/ffi.rs"],
                                                         "reason": "only cli called it", "confidence": "high"})
    assert tak("verify", "wire", "wire.cli.core", "--ws", root) == 1        # the layer's file is still there
    (ws.target / "core" / "src" / "ffi.rs").unlink()
    assert tak("verify", "wire", "wire.cli.core", "--ws", root) == 0
    # the final check fails once: one agent, the master, owns its fix loop (tak/phases/common/fixloop.py)
    write(ws, ".fake_tests.json", json.dumps({"test_eval": False}))
    a = nxt(ws)
    assert a["action"] == "job" and "wire check --round 0" in a["cmd"]
    assert tak("wire", "check", "--round", "0", "--ws", root) == 0
    f = read_json(mixedbook.wdir(ws) / "final.json")
    assert f["build_ok"] and f["mixed_total"] == 6 and f["mixed_passed"] == 6
    assert [i["module"] for i in f["failures"]] == [None]               # calc::eval_tests: no module's crate
    assert f["failures"][0]["unsure"] == "none"                         # no fact, no draft
    a = nxt(ws)
    the_master(a)
    assert phase_of(a) == "wirefix"
    b = brief(ws, "wirefix", "master")
    assert "tak wire check --round <n>" in b and "tak check failing <n> --loop wirefix" in b
    assert "tak verify master wirefix" in b and "tak check again" not in b and "integrate/`" in b
    from tak.phases.common import master
    key = f["failures"][0]["key"]
    got = master.failing(ws, WIREFIX, 0)
    assert got["failing"] == {"test": [key]} and got["totals"]["mixed build"] == {"passed": 6, "total": 6}
    assert tak("check", "failing", "0", "--loop", "wirefix", "--ws", root) == 0
    assert tak("check", "failing", "1", "--loop", "wirefix", "--ws", root) == 2        # not measured yet
    assert tak("wire", "check", "--round", "0", "--ws", root) == 0      # a round measured is read back, not run again
    assert read_json(wire.final_path(ws, 0))["tests_passed"] == 0
    assert master_returns(ws, a, lambda: write(ws, ".fake_tests.json", json.dumps({"test_eval": True})),
                          phase="wirefix") == 1
    assert wireplace.place(ws, {"path": "core/eval_tests", "detail": ""})["placed_by"] == "fact"   # its package
    assert wireplace.place(ws, {"kind": "build", "files": ["cli/src/main.rs"], "detail": ""})["module"] == "cli"
    assert wireplace.place(ws, {"kind": "build", "detail": "error in cli/src/main.rs"}) | {"detail": ""} == \
        {"kind": "build", "detail": "", "module": "cli", "draft": "cli", "unsure": "text", "placed_by": "draft"}
    a = nxt(ws)
    ws._state = None
    assert ws.state["phase"] == "materials"
    assert [(h["round"], h["failures"]) for h in ws.state["wire"]["history"]] == [(0, 1), (1, 0)]
    assert ws.state["wire"]["round"] == 1 and ws.state["wire"]["closed"]
    drop_materials(ws)
    nxt(ws)
    assert tak("report", "--ws", root) == 0
    assert nxt(ws)["action"] == "done"
    rep = (ws.root / "REPORT.md").read_text()
    assert "## Modules" in rep and "| `core` |" in rep and "6/6 (round 1)" in rep and "drop: only cli called it" in rep
    assert "every module's mixed-build cases 6/6" in rep
    assert "## The fix loop of the final check" in rep and "| tests | 0 / 1 | 1 / 1 |" in rep
    same_as_golden("modules", ws, ws.root.parent)     # every brief of the run, and the report, word for word


def test_a_modules_patch_keeps_the_line_ends_and_bytes_of_the_old_files(ws):
    """The patch of a done module is applied to a fresh copy of the source for the next one: files with CRLF or CR line
    ends, and lines that are not UTF-8, come out as the first module left them, deleted or changed."""
    from helpers.repo_tests import three_modules
    olds = {"crlf.c": b"int a;\r\nint b;\r\n", "cr.c": b"int a;\rint b;\r", "latin.c": b"/* caf\xe9 */\nint c;\n",
            "kept.c": b"int a;\r\nint b;\r\nint c;\r\n"}
    d = ws.source / "src/core"
    d.chmod(0o755)
    for f, b in olds.items():
        (d / f).write_bytes(b)
    three_modules(ws)
    core, cli = ModuleWorkspace(ws, "core"), ModuleWorkspace(ws, "cli")
    for m in (core, cli):
        write_json(m.tak / "state.json", {"phase": "integrate"})
    t = hybrid.prepare(core)
    for f in ("crlf.c", "cr.c", "latin.c"):
        (t / "src/core" / f).unlink()
    new = olds["kept.c"].replace(b"int b", b"long b")
    (t / "src/core/kept.c").write_bytes(new)
    hybrid.save_patch(core)
    ws.state["modules_done"] = ["core"]
    ws.save()
    t = hybrid.prepare(cli)
    assert not any((t / "src/core" / f).exists() for f in ("crlf.c", "cr.c", "latin.c"))
    assert (t / "src/core/kept.c").read_bytes() == new


def test_stop_after_a_module_phase(ws):
    root = str(ws.root)
    to_modules(ws)
    assert tak("init", str(ws.source), "--pair", "fake-rust", "--out", root, "--set", "stop_after=core:deps") == 0
    a = nxt(ws)
    assert "deps scan" in a["cmd"]
    assert tak("deps", "scan", "--ws", root) == 0
    a = nxt(ws)
    assert a["action"] == "stop" and a["kind"] == "stop_after" and "core:deps" in a["why"]
    assert not list((ws.tak / "modules" / "core" / "dispatch").glob("plan/*.json"))


def test_the_first_big_module_stops_the_run_until_a_human_has_seen_its_cost(ws):
    """The kit has not yet finished a module the size of a split repo's first: after the first module over
    module_gate_lines the run stops (yolo too) and shows what it cost; `tak modules approve` goes on."""
    from tak.cli.report.status import status
    from tak.phases.common.reviews import pending_review
    root = str(ws.root)
    to_modules(ws)
    order = modulesjson.modules(ws)["order"]
    assert order[0] == "core"
    loc = {m["id"]: m["loc"] for m in modulesjson.modules(ws)["modules"]}
    assert tak("init", str(ws.source), "--pair", "fake-rust", "--out", root, "--set", "yolo=true",
               "--set", f"module_gate_lines={loc['core'] - 1}") == 0
    core = ModuleWorkspace(ws, "core")
    core.create()
    core.state["history"] = [{"phase": "plan", "at": "2026-10-29T10:00:00+00:00"},
                             {"phase": "done", "at": "2026-10-29T12:30:00+00:00"}]
    core.state["created"] = "2026-10-29T09:30:00+00:00"
    core.state["testfix"] = {"round": 2, "history": [{"round": 1, "pass_rate": 0.5, "diff_matched": 0, "diff_total": 0},
                                                     {"round": 2, "pass_rate": 0.9, "diff_matched": 0,
                                                      "diff_total": 0}]}
    core.save()
    write_json(core.tak / "dispatch" / "plan" / "plan_1.json",
               {"label": "plan_1", "phase": "plan", "units": ["a", "b", "c"], "started": "x", "status": "done",
                "agents": {"a": {"cost_usd": 1.25}, "b": {"cost_usd": 0.75}}})
    (core.tak / "attempts" / "plan").mkdir(parents=True)
    (core.tak / "attempts" / "plan" / "a").write_text("3")
    ws._state = None
    ws.state["phase"] = "modules"
    ws.state["modules_done"] = ["core"]
    ws.state["module"] = None
    ws.save()
    a = nxt(ws)
    assert a["action"] == "review" and a["kind"] == "modules" and a["approve"] == f"tak modules approve --ws {root}"
    assert "Module core is the first over" in a["summary"] and "1 modules are left (cli)" in a["summary"]
    assert "core: " in a["summary"] and "3.0 h, agents $2.0, 3 units sent, 2 retries, 2 test rounds (last pass " \
        "rate 90.0%)" in a["summary"]
    assert pending_review(ws) == "modules"
    assert status(ws)["split"]["numbers"][0]["agent_cost_usd"] == 2.0
    assert read_json(ws.tak / "modules" / "gate.json")["left"] == ["cli"]
    assert tak("modules", "approve", "--ws", root) == 0
    ws._state = None
    assert pending_review(ws) is None
    a = nxt(ws)
    assert a.get("kind") != "modules"
    assert tak("modules", "approve", "--ws", root) == 2                     # nothing waits any more


def test_the_report_has_its_modules_table_from_a_modules_workspace_too(ws):
    """`tak report` typed while a module is at work gets that module's workspace (the run's current one). The table
    of the modules is the whole run's: which modules are done is the top's to say, whoever asks."""
    from tak.cli.report import reportmd
    to_modules(ws)
    core = ModuleWorkspace(ws, "core")
    core.create()
    core.state["testfix"] = {"round": 1, "history": [{"round": 1, "pass_rate": 0.5, "diff_matched": 1, "diff_total": 2}]}
    core.save()
    ws.state.update(phase="modules", modules_done=["core"], module="cli")
    ws.save()
    cli = ModuleWorkspace(ws, "cli")
    cli.create()
    top = reportmd._modules_section(ws)
    assert "## Modules" in top and any(x.startswith("| `core` |") and "1: 50.0%, 1/2" in x for x in top), top
    assert reportmd._modules_section(cli) == top


def test_a_report_asked_for_before_the_runs_last_step_ends_nothing(ws):
    """`tak report` is the run's last step, and also what a person types in the middle of a run to read where it
    stands. Typed while a module was at work it took that module's workspace: it tagged the target as the module's
    final state, set the module's phase to done (the module's own steps were then skipped), and unlocked the source
    for the whole run. Before the last step it now only writes REPORT.md."""
    from tak.core.git import git
    from tak.run import srclock
    root = str(ws.root)
    to_modules(ws)
    ws.state.update(phase="modules", modules_done=[], module="cli")
    ws.save()
    cli = ModuleWorkspace(ws, "cli")
    cli.create()
    srclock.lock(ws)
    was = (cli.state["phase"], read_json(srclock.path(ws)).get("locked"))
    assert was[1] and was[0] != "done"
    assert tak("report", "--ws", root) == 0 and (ws.root / "REPORT.md").is_file()
    ws._state = None
    cli = ModuleWorkspace(ws, "cli")
    assert (cli.state["phase"], read_json(srclock.path(ws)).get("locked")) == was and ws.state["phase"] == "modules"
    assert "tak/cli/final" not in git(ws.target, "tag").split() and "tak/final" not in git(ws.target, "tag").split()
    # the last step itself, and the same command typed again after it: the run is ended, the source unlocked
    ws.state.update(phase="report", modules_done=["cli"], module=None)
    ws.save()
    assert tak("report", "--ws", root) == 0
    ws._state = None
    assert ws.state["phase"] == "done" and not read_json(srclock.path(ws)).get("locked")
    assert "tak/final" in git(ws.target, "tag").split()
    assert tak("report", "--ws", root) == 0 and Workspace(ws.root).state["phase"] == "done"


def test_each_module_has_a_lead_of_its_own_that_answers_for_the_modules_code(ws):
    """The lead writes a module's code as it does a whole repo's; the files of the modules done before it are not its."""
    from tak.phases.measure import lead
    from tak.units.plan import seed_map
    to_modules(ws)
    nxt(ws)                                                      # core starts
    core, cli = ModuleWorkspace(ws, "core"), ModuleWorkspace(ws, "cli")
    plan(core, "ROOT", {"target_module": "", "integration_files": ["Cargo.toml", "core/Cargo.toml", "core/src/lib.rs"],
                        "owned_files": ["core/src/ffi.rs"]})
    plan_core(core)
    seed_map(core, moduletree.tree(core))
    core.set_phase("testfix")
    a = nxt(ws)
    the_master(a)
    assert a["module"] == "core" and phase_of(a) == "testfix"
    assert "You own the writing of it" in brief(core, "testfix", "master")
    assert "core/src/eval.rs" in lead.code_files(core)
    write(ws, "cli/src/main.rs", "fn main() {}\n")
    ws.state["modules_done"] = ["core"]
    ws.save()
    assert lead.code_files(cli) == ["cli/src/main.rs"]


def test_the_module_gate_can_be_turned_off(ws):
    root = str(ws.root)
    to_modules(ws)
    assert tak("init", str(ws.source), "--pair", "fake-rust", "--out", root, "--set", "module_gate_lines=0") == 0
    ws._state = None
    ws.state["phase"] = "modules"
    ws.state["modules_done"] = ["core"]
    ws.save()
    assert nxt(ws).get("kind") != "modules"


def test_a_modules_deliver_baseline_is_offered_where_the_runner_takes_it(ws):
    """A repo split into modules with a delivery contract: the baseline before the module's plan is offered in the
    module's own job record, the one `tak job run --ws <top>` and the runner's loop read (the top's record is not read
    while a module runs: an offer there was never taken, and the runner asked for it again and again)."""
    from tak.driver import job
    from tak.run import delivercontract
    root = str(ws.root)
    to_modules(ws)
    nxt(ws)                                                      # core starts
    core = ModuleWorkspace(ws, "core")
    c = delivercontract.contract_path(ws)
    c.parent.mkdir(parents=True, exist_ok=True)
    c.write_text('[deliver]\nplace = "rust"\ndelete = ["**/*.c"]\n\n[[deliver.build]]\nname = "new"\n'
                 'commands = ["true"]\nsource = false\ninstall = { "bin/tool" = "exec" }\n')
    core.set_phase("plan")
    a = nxt(ws)
    assert a["action"] == "job" and "deliver baseline" in a["cmd"] and a["module"] == "core"
    rec = job.status(ws.current())
    assert ws.current().module == "core" and rec["status"] == "pending" and "deliver baseline" in rec["cmd"]
    assert tak("job", "run", "--ws", root) == 0
    assert job.status(ws.current())["status"] == "ok"
    assert "deliver baseline" not in (nxt(ws).get("cmd") or "")           # the plan goes on


def test_guard_knows_modules(ws):
    import os
    import subprocess
    import sys

    from conftest import ROOT

    import tak.run.registry as mreg
    to_modules(ws)
    nxt(ws)
    mreg.register(ws)
    core = ModuleWorkspace(ws, "core")
    env = {**os.environ, "TAK_REGISTRY": str(mreg.REGISTRY)}

    def denied(path):
        call = {"tool_name": "Write", "tool_input": {"file_path": str(path), "content": "x"}}
        return "deny" in subprocess.run([sys.executable, str(ROOT / "hooks" / "guard.py")], input=json.dumps(call),
                                        capture_output=True, text=True, env=env, check=False).stdout
    assert denied(core.tak / "receipts" / "plan" / "ROOT.json") and denied(core.tak / "state.json")
    assert not denied(core.tak / "deps" / "decisions" / "x.json")          # core is in its deps phase
    write_json(core.tak / "tests" / "registered" / "t.json", {"files": ["core/tests/eval.rs"]})
    assert not denied(ws.target / "core" / "tests" / "eval.rs")
    core.set_phase("testfix")
    assert not denied(ws.target / "core" / "tests" / "eval.rs")          # the module's fix loop: its agent owns them
    assert denied(core.tak / "deps" / "decisions" / "x.json")            # the module's deps phase is over
    assert denied(core.tak / "difftest" / "corpus" / "x.json")           # an answer: from the old code only


def failing_core(ws):
    """core's mixed build measured once (round 0), with the target multiplying wrong."""
    root = str(ws.root)
    to_modules(ws)
    nxt(ws)
    core = ModuleWorkspace(ws, "core")
    plan_core(core)
    write(core, "core/Cargo.toml", "[package]\n")
    core.set_phase("integrate")
    nxt(ws)
    t = mixedbook.tree(core)
    for f in ("lexer.c", "parser.c", "eval.c"):
        (t / "src" / "core" / f).unlink()
    (t / "Makefile").write_text(MIXED_MAKEFILE)
    write_json(mixedbook.config_path(core), {"suite": "integrate", "needs": ["cc"], "source_build": "make -s tinycalc",
                                          "target_prebuild": PREBUILD, "target_build": "make -s tinycalc",
                                          "cases": [{"id": f"c{i}", "cmd": f"./tinycalc '{e}'", "check": "same"}
                                                    for i, e in enumerate(["2*3", "1+2", "7", "(1+2)*3", "1/0"])]})
    assert tak("verify", "hybrid", "--ws", root) == 0
    nxt(ws)
    assert tak("integrate", "baseline", "--ws", root) == 0
    ev = core.target / "core" / "csrc" / "eval.c"
    ev.write_text(ev.read_text().replace("a * b", "a + b"))        # still wrong when the loop's agent stops
    nxt(ws)
    assert tak("integrate", "run", "0", "--ws", root) == 0
    return core


def test_same_mixed_build_failures_every_round_end_the_module_instead_of_a_resplit(ws):
    """Finish a module with persistent failures and report which completed modules its failing cases reach."""
    from tak.run import trust
    root = str(ws.root)
    core = failing_core(ws)
    a = nxt(ws)
    left = {it["key"]: "the target multiplies wrong" for it in hybrid.failures(core, 0)}
    assert master_returns(ws, a, left=left, phase="intfix") == 1      # it measured again: the same cases fail
    a = nxt(ws)
    assert a["action"] != "stop", a
    assert phase(core) == "done" and core.state["integrate"]["finished"]
    assert [h["round"] for h in core.state["integrate"]["history"]] == [0, 1]
    [line] = [x for x in trust.lines(ws) if x["module"] == "core" and x["phase"] == hybrid.PHASE]
    assert "the same 2 mixed-build cases fail in round 1" in line["errors"][0] and "as in round 0" in line["errors"][0]
    assert tak("report", "--ws", root) == 0
    rep = (ws.root / "REPORT.md").read_text()
    assert "## The fix loop of the mixed build, module `core`" in rep and "the target multiplies wrong" in rep


def test_settings_cross_the_c_abi_and_a_missing_export_goes_to_the_export_layer(ws):
    """The tests build the C code with -D settings; the kept header forwards them to a function the plan never
    listed, so the Rust side did not export it and the hybrid-builder (who may not touch the target) failed on every
    try. Now the plan of a module with callers and settings lists the export that takes them, and a mixed build that
    only lacks a target export goes to the unit that owns the export layer."""
    from tak.phases.build.verify import verify_plan
    root = str(ws.root)
    to_modules(ws)
    write_json(analyze.base.tests_path(ws), {**read_json(analyze.base.tests_path(ws)), "options": [
        {"name": "EVAL_MAX_DEPTH", "file": "src/core/eval.c", "default": "64", "varied_by": ["Makefile"], "reason": "r"}]})
    nxt(ws)
    core = ModuleWorkspace(ws, "core")
    plan_core(core)
    side = {"target_module": "", "integration_files": ["Cargo.toml", "core/Cargo.toml", "core/src/lib.rs"],
            "owned_files": ["core/src/ffi.rs"]}
    exports = [{"name": n, "file": "core/src/ffi.rs"} for n in ("parse_expr", "eval_node", "node_free")]
    plan(core, "ROOT", {**side, "exports": exports})
    # how the settings cross is the planner's choice (no `<entry>_with_options` rule); the brief says
    # the callers' tests vary them
    assert verify_plan(core, "ROOT")["ok"], core.receipt("plan", "ROOT")["errors"]
    assert "EVAL_MAX_DEPTH" in brief(core, "plan", "ROOT") and "_with_options" not in brief(core, "plan", "ROOT")
    plan(core, "ROOT", {**side, "exports": [*exports, {"name": "eval_node_with_options", "file": "core/src/ffi.rs"}]})
    assert verify_plan(core, "ROOT")["ok"]
    # the module's package: the draft is the folder and the name of the module; ROOT's plan may say another
    # Where its manifest is, and what it names, is advice (the profile's manifest is a hint)
    from tak.phases.build.plancheck import crate_name_problems
    from tak.units.plannames import package
    good = json.loads(core.plan_json("ROOT").read_text())
    plan(core, "ROOT", {**good, "integration_files": ["Cargo.toml", "corelib/Cargo.toml", "core/src/lib.rs"]})
    rc = verify_plan(core, "ROOT")
    assert rc["ok"] and any("(`core/Cargo.toml` by the profile's hint) in ROOT's integration_files" in x["text"]
                            for x in rc["lint"])
    plan(core, "ROOT", {**good, "integration_files": ["Cargo.toml", "corelib/Cargo.toml", "corelib/src/lib.rs"],
                        "package": {"dir": "corelib/", "name": "corelib"}})
    rc = verify_plan(core, "ROOT")
    assert rc["ok"] and not any(x["check"] == "plan.package_dir" for x in rc.get("lint") or [])
    assert package(core) == {"dir": "corelib", "name": "corelib"} and exportlayer._crate_dir(core) == "corelib/"
    bw = {"build_cmd": "cargo build -p {package}", "artifact": "lib{package}.a"}   # design.build_of
    assert exportlayer.package_name(core) == "corelib" and hybrid.build_holes(core, bw)["build_cmd"] == \
        "cargo build -p corelib" and hybrid.build_holes(core, bw)["artifact"] == "$TAK_TARGET_DIR/libcorelib.a"
    write(core, "corelib/Cargo.toml", '[package]\nname = "corelib"\n')
    assert crate_name_problems(core) == []
    for bad in ({"dir": "../x", "name": "n"}, {"dir": "x"}, "corelib"):
        plan(core, "ROOT", {**good, "package": bad})
        assert any("[plan.package_shape]" in e for e in verify_plan(core, "ROOT")["errors"]), bad
    plan(core, "ROOT", good)
    assert package(core) == {"dir": "core", "name": "core"}             # no word of the plan: the draft
    write(core, "core/Cargo.toml", '[package]\nname = "corelib"\n')
    assert "names the crate ['corelib']: ROOT's plan says `core`" in crate_name_problems(core)[0]
    write(core, "core/Cargo.toml", '[package]\nname = "core"\n')
    assert crate_name_problems(core) == []
    core.set_phase("integrate")
    a = nxt(ws)
    assert [u["id"] for u in units_of(a)] == ["hyb.core"]
    t = mixedbook.tree(core)
    for f in ("lexer.c", "parser.c", "eval.c"):
        (t / "src" / "core" / f).unlink()
    (t / "Makefile").write_text(MIXED_MAKEFILE)
    m = t / "src" / "cli" / "main.c"               # the kept header's forwarding calls an export the target lacks
    m.write_text("int eval_node_with_options(void);\n" + m.read_text() +
                 "\nint use_settings(void) { return eval_node_with_options(); }\n")
    write_json(mixedbook.config_path(core), {"suite": "integrate", "needs": ["cc"], "source_build": "make -s tinycalc",
                                          "target_prebuild": PREBUILD, "target_build": "make -s tinycalc",
                                          "cases": [{"id": "c0", "cmd": "./tinycalc '2*3'", "check": "same"}]})
    assert tak("verify", "hybrid", "--ws", root) == 0
    assert core.receipt("integrate", "hyb.core")["missing_exports"] == ["eval_node_with_options"]
    nxt(ws)
    assert tak("integrate", "baseline", "--ws", root) == 0
    nxt(ws)
    assert tak("integrate", "run", "0", "--ws", root) == 0
    the_master(nxt(ws))                            # the failure names the unit of the export layer: a hint
    (f,) = hybrid.failures(core, 0)
    assert "cannot link ['eval_node_with_options']" in f["why"] and f["candidates"][0]["unit"] == "ROOT"
    brief(core, "intfix", "master")
    from tak.run import hints
    assert [d["unit"] for d in read_json(hints.path(core, "intfix", "master"))["fix.owners"]["data"]] == ["ROOT"]


def test_checking_the_analysis_again_inside_a_module_keeps_the_split(ws):
    """Verifying analysis from a module workspace preserves the repository-wide split."""
    root = str(ws.root)
    to_modules(ws)
    nxt(ws)
    assert phase(ModuleWorkspace(ws, "core")) and ws.current().module == "core"
    assert tak("verify", "analyze", "--ws", root) == 0
    assert tak("verify", "split", "--ws", root) == 0
    assert [m["id"] for m in modulesjson.modules(ws)["modules"]] == ["core", "cli"]


def test_a_failed_module_of_one_folder_is_split_again_by_its_files(ws):
    """Resplit a module containing one flat folder into file parts."""
    core = failing_core(ws)
    a = nxt(ws)                                 # the loop's agent comes back with the failures left, no round more
    master_returns(ws, a, left={it["key"]: "not found" for it in hybrid.failures(core, 0)}, measure=False,
                   phase="intfix")
    a = nxt(ws)
    assert a["action"] == "workflow" and phase(core) == "resplit", a
    assert analyze.resplit.resplit_parts(ws, "core") == ["src/core/eval.c", "src/core/eval.h", "src/core/lexer.c",
                                                       "src/core/lexer.h", "src/core/parser.c", "src/core/parser.h"]


def test_failed_module_that_cannot_be_split_goes_on_as_it_is(ws, monkeypatch):
    """Return an unreadable re-split to its failed phase and report why the module remains unsplit."""
    from tak.run import trust
    core = failing_core(ws)
    monkeypatch.setattr(analyze.resplit, "resplit_parts", lambda top, m: ["src/core/eval.c"])
    a = nxt(ws)
    master_returns(ws, a, left={it["key"]: "not found" for it in hybrid.failures(core, 0)}, measure=False,
                   phase="intfix")
    a = nxt(ws)
    assert a["action"] != "stop" and phase(core) == "done", a       # no module-splitter unit was sent
    assert "cannot be split: one file of code (src/core/eval.c)" in core.state["resplit_off"]
    [line] = [x for x in trust.lines(ws) if x["phase"] == "resplit"]
    assert line["module"] == "core" and "a re-split cannot help" in line["errors"][0]


def test_a_modules_brief_says_where_it_stands_and_the_callers_names_only_where_they_are_needed(ws, monkeypatch):
    """Every unit of a module reads where the module stands (its package, the modules done). The lines on who still
    calls it from the old language, with up to 30 names each, and the boundary-designer's notes are for the unit
    that writes or builds the layer; the others get a count and where the answer is."""
    from tak.boundary import design
    from tak.phases.common.briefing import _module_note
    to_modules(ws)
    core = ModuleWorkspace(ws, "core")
    core.create()
    edge = {"from": "cli", "to": "core", "kind": "c-abi", "surface": [{"name": "calc_eval"}]}
    monkeypatch.setattr("tak.boundary.callers.callers", lambda w: [edge])
    monkeypatch.setattr(linkage, "surface", lambda w, e, symbols=False: [{"name": "calc_eval", "kind": "function"}])
    write_json(design.answer_path(core), {"groups": [{"callers": ["cli"], "way": "c-abi", "layer_files": ["core/capi.rs"],
                                                      "notes": "Hand each value across as it is."}]})
    full, own, lean = (_module_note(core, m) for m in ("full", "own", "pointer"))
    for t in (full, own, lean):
        assert "This is module `core`" in t and "migrated module by module" in t
    assert "Module `cli` stays in the old language until later and calls this module" in full and "calc_eval" in full
    assert "Hand each value across as it is." in full
    assert "calls this module" in own and "calc_eval" in own and "Hand each value across" not in own
    assert "calc_eval" not in lean and "Hand each value across" not in lean
    assert "calls this module through a layer (1 callers:" in lean and "ROOT's plan of this module lists them (`exports`)" in lean
    assert f"the boundary-designer's answer, `{design.answer_path(core)}`" in lean and "layer files `core/capi.rs`" in lean


def test_a_file_a_done_module_moved_is_followed_and_a_later_modules_plan_is_read_as_written(ws):
    """The modules of a split repo share one target and each has its own books. A file the fix loop of a done
    module moved is that module's under the path it has now (tak/run/moved.py). A later module that plans a new
    file where the first one left a path is still planning it: until its own code is written its plan reads as
    written, not as the first module's moved file. Once both files are there, neither is on no book."""
    from tak.testing.target import tfiles
    from tak.units import plan as uplan
    to_modules(ws)
    core, cli = ModuleWorkspace(ws, "core"), ModuleWorkspace(ws, "cli")
    core.create()
    cli.create()
    plan_core(core)
    old, new = "core/src/eval.rs", "core/src/engine/eval.rs"
    write(core, old, "".join(f"pub fn eval_{i}() {{ /* a line git can compare */ }}\n" for i in range(30)))
    core.set_phase("testfix")
    tfiles.snapshot(core, "tak: core test round 0", tag=core.tag("test-round-0"))
    (ws.target / new).parent.mkdir(parents=True)
    (ws.target / old).rename(ws.target / new)
    tfiles.snapshot(core, "tak: core test round 1", tag=core.tag("test-round-1"))
    assert uplan.file_owners(core)[new] == "Evaluator" and old not in uplan.file_owners(core)
    core.set_phase("done")
    ws._state = None
    ws.state.update(phase="modules", modules_done=["core"], module="cli")
    ws.save()
    assert new in tfiles.held(cli).files and new not in tfiles.unheld(cli)
    # cli plans a file of its own at the path core left
    plan(cli, "CLI", {"target_module": old, "owned_files": [old]})
    cli.set_phase("plan")
    assert uplan.file_owners(cli)[old] == "CLI" and new not in uplan.file_owners(cli)
    assert uplan.find_unit(cli, moduletree.tree(cli), "CLI").owned_files == [old]
    # once cli's code is written the path names cli's own file, and core's file is still core's where it went
    write(cli, old, "pub fn cli() {}\n")
    cli.set_phase("testfix")
    tfiles.snapshot(cli, "tak: cli test round 0", tag=cli.tag("test-round-0"))
    assert uplan.file_owners(cli)[old] == "CLI" and uplan.file_owners(core)[new] == "Evaluator"
    assert {old, new} <= tfiles.held(cli).files and not {old, new} & set(tfiles.unheld(cli))
