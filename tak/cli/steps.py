"""The steps of the phases: the analysis, dependencies, docs, the measures (tests, kept suites, acceptance, rounds),
the mixed build, the materials, the delivery, the gates of a split repo."""

from __future__ import annotations

import json
import sys
from pathlib import Path

from tak.boundary import layout
from tak.cli import done, measurewait
from tak.core.util import TakError, emit, read_json
from tak.driver import docs, team
from tak.phases import loops
from tak.phases.analyze import analysismd
from tak.phases.common import master
from tak.phases.common.reviews import gated_module
from tak.phases.deps import depsmd
from tak.phases.finish import matcheck
from tak.phases.modules import donecheck, hybrid, wire
from tak.run import delivercontract, srclock
from tak.source import analyze, deps
from tak.testing import acceptance, deliver, kept, recheck, rounds
from tak.testing.diff.difftest import dt_dir
from tak.testing.stub import StubServer
from tak.testing.translated import sourcelist, testmap, tests, testunits


def cmd_materials(a, ws):
    if a.action == "baseline":
        emit(matcheck.baseline(ws))


def cmd_source(a, ws):
    fn = {"unlock": srclock.unlock, "accept": srclock.accept}
    emit(fn[a.action](ws))


def cmd_deliver(a, ws):
    if not delivercontract.active(ws):
        raise TakError(f"{ws.root} has no delivery contract (`tak init ... --deliver contract.toml`)")
    if a.action == "baseline":
        emit(deliver.install.baseline(ws))
        return 0
    if a.action == "code-bug":            # the deliverer: a failure of the contract whose cause is the target's code
        if not a.dir or not a.command or not a.why:
            raise TakError("usage: tak deliver code-bug <file> --command \"<the failing command or check, as the "
                           "contract writes it, or its label: command2, check0>\" --why \"<a line of its output that "
                           "shows the cause in that file>\" [--build <name>]")
        emit(deliver.rounds.report_bug(ws, a.dir, a.command, a.why, a.build or None))
        return 0
    if not a.dir:
        raise TakError("usage: tak deliver export <dir>")
    r = deliver.check.export(ws, Path(a.dir), force=a.force)
    if r.get("warning"):
        print(f"warning: {r['warning']}", file=sys.stderr)
    emit(r)
    return 0


def cmd_docs(a, ws):
    emit(docs.docs_source(ws))


def cmd_analyze(a, ws):
    if a.action == "facts":
        emit({"ok": True, **analyze.facts.facts(ws), "tree": str(analyze.base.tree_path(ws))})
    elif a.action == "approve":
        r = analysismd.approve(ws)
        return done(r)
    elif a.action == "tree":
        print(analyze.facts.tree_of(ws, a.dir or "", depth=a.depth))
    elif a.action == "scan-links":
        emit({"ok": True, **analyze.links.scan_links(ws), "file": str(analyze.links.links_path(ws))})
    elif a.action == "links":
        print(analyze.links.links_of(ws, a.dir or ""))
    elif a.action == "join-kept":
        emit(analyze.check.join_kept(ws))


def cmd_deps(a, ws):
    if a.action == "scan":
        inv = deps.scan(ws)
        emit({"ok": True, "packages": len(inv["packages"]), "scanner": inv["scanner"],
              "files_scanned": inv["files_scanned"], "errors": inv["errors"][:20],
              "draft": str(deps.draft_path(ws)),
              "top": [(p["name"], p["n_sites"]) for p in inv["packages"][:15]]})
    elif a.action == "env":
        r = deps.setup_env(ws)
        emit(r)
    elif a.action == "approve":
        r = depsmd.approve(ws)
        return done(r)


def cmd_stub_server(a, ws):
    srv = StubServer(dt_dir(ws) / "stubs", a.port)
    print(json.dumps({"ok": True, "port": srv.port, "stubs": str(dt_dir(ws) / "stubs")}), flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


def cmd_tests(a, ws):
    if a.action == "inventory":
        d = testunits.inventory(ws)
        emit({"files": d["total_files"]})
    elif a.action == "register":
        testunits.check_unit(ws, a.args[0])
        emit(testunits.register(ws, a.args[0], a.args[1:]))
    elif a.action == "verdict":
        if len(a.args) != 2:
            raise TakError("usage: tak tests verdict <test name> agree|disagree --reason TEXT")
        emit(tests.na_verdict(ws, a.args[0], a.args[1], a.reason))
    elif a.action in ("map", "list"):
        if len(a.args) != (2 if a.action == "map" else 1):
            raise TakError("usage: tak tests map <unit> <map.json> | tak tests list <unit>")
        emit(testmap.submit(ws, *a.args) if a.action == "map" else testmap.show(ws, a.args[0]))
    elif a.action in ("source-list", "rule"):
        if a.action == "source-list":
            emit(sourcelist.run_list(ws))
        else:
            if len(a.args) != 1:
                raise TakError("usage: tak tests rule <answer.json>")
            emit(sourcelist.submit_rule(ws, a.args[0]))


def cmd_kept(a, ws):
    if a.action == "baseline":
        r = kept.baseline(ws, a.suite)
        return done(r)
    if a.action == "link-surface":
        r = analysismd.link_surface(ws)
        emit({k: v for k, v in r.items() if k != "unmatched"} | {"unmatched": len(r["unmatched"]),
                                                                 "unmatched_first": r["unmatched"][:20]})
        return 0
    if a.action == "layouts":
        r = layout.scan(ws)
        emit({k: v for k, v in r.items() if k not in ("types", "vars", "missing_debug_info", "warnings")}
             | {"types": len(r["types"]), "visible": sum(1 for t in r["types"].values() if t["seen_count"]),
                "vars": len(r["vars"]), "warnings": len(r["warnings"]),
                "missing_debug_info": {k: len(v) for k, v in r["missing_debug_info"].items()}})
        return 0


def cmd_integrate(a, ws):
    if not ws.module:
        raise TakError("integrate: only in a module of a repo split into modules")
    if a.action == "baseline":
        r = hybrid.baseline(ws)
        return done(r)

    def here() -> dict:
        d = hybrid.run_round(ws, a.n)
        return {"round": a.n, "total": d["total"], "passed": d["passed"], "build_errors": len(d["build_errors"]),
                **({"done_modules_changed": {m: {k: x[k] for k in ("tests", "difftest")}
                                               | {"files": len(x["files"]), "broken": len(x["broken"])}
                                            for m, x in rc.items()}} if (rc := donecheck.recheck(ws, a.n)) else {})}
    return measurewait.run(ws, a, "integrate", a.n, f"integrate run {a.n}", ["integrate", "run", str(a.n)], here,
                           measured=a.n in hybrid.rounds(ws))


def cmd_resplit(a, ws):
    if ws.state["phase"] != "resplit":
        raise TakError("no module is waiting for a re-split")
    ws.state["resplit_approved"] = True
    ws.save()
    emit({"ok": True, "module": ws.module})


def cmd_modules(a, ws):
    top = ws.top
    mid = gated_module(top)
    if not mid:
        raise TakError("no module is waiting at the gate (config module_gate_lines)")
    top.state["module_gate_approved"] = mid
    top.save()
    emit({"ok": True, "module": mid})


def cmd_wire(a, ws):
    """`tak wire check --round <n>`: the final check of a split repo, round n. A round that was measured is read
    back, not run again: a round's numbers are those of the code as it was then (the agent that owns the fix loop
    measures a new round each time: tak/phases/common/master.py)."""
    if a.round in wire.rounds(ws):
        emit(read_json(wire.final_path(ws, a.round)) | {"read_back": True})
        return 0
    return measurewait.run(ws, a, "wire", a.round, f"wire check --round {a.round}",
                           ["wire", "check", "--round", str(a.round)], lambda: wire.final_check(ws, a.round))


def cmd_check(a, ws):
    """Test round (tak/testing/rounds.py `run`). `failing`: what a round left, read (tak/testing/rounds.py). `again`:
    the round's failing cases run on the old code once more (tak/testing/recheck.py `again`)."""

    n = a.n
    if a.action == "failing":       # what a round left on the disk, read: nothing runs
        emit(master.failing(ws, loops.loop(a.loop), n))
        return 0
    if a.loop != "testfix":
        raise TakError(f"check {a.action}: only the test-fix loop has it (--loop is for `failing`)")
    if a.action == "again":         # the round's failing cases on the old code once more: nothing else runs
        if not rounds.measured(ws, n):
            raise TakError(f"round {n} was not measured: `tak check run {n} --ws {ws.root}` first")
        emit(recheck.again(ws, n, rounds.items(ws, n)))
        return 0
    if not (a.here or a.worker or rounds.measured(ws, n)) and (why := team.busy(ws)):
        raise TakError(why)
    return measurewait.run(ws, a, "check", n, f"check run {n}", ["check", "run", str(n)], lambda: rounds.run(ws, n),
                           measured=rounds.measured(ws, n), progress=lambda: {"parts_done": rounds.parts_done(ws, n)})


def cmd_fix(a, ws):
    """`tak fix build <phase>`: the target built as it is, before the master of that fix loop is sent again
    (tak/phases/common/master.py build_now). The job always ends well: a build that fails is its answer, not its failure."""
    emit(master.build_now(ws, a.phase))


def cmd_acceptance(a, ws):
    if a.action == "record":
        emit(acceptance.run.record(ws, refresh=a.args or None))
    elif a.action == "needs":
        emit({"unmet": acceptance.checks.unmet(ws), "waiting_for_human": acceptance.checks.waiting_for_human(ws)})
    elif a.action == "skip":
        if len(a.args) != 1:
            raise TakError("usage: tak acceptance skip <case|feature|module|unmet|mining|all> --reason \"...\"")
        emit(acceptance.checks.skip(ws, a.args[0], a.reason))
    elif a.action == "verdict":
        if len(a.args) != 2 or a.score is None:
            raise TakError("usage: tak acceptance verdict <round> <case> --score 0..1 --reason \"...\"")
        emit(acceptance.judge.verdict(ws, int(a.args[0]), a.args[1], a.score, a.reason))
    elif a.action == "mine":
        # the search, once; then, each time, the next repos to write cases from (none when every module has enough
        # cases or no repo is left): the agent that builds the measure asks until it names none
        r = read_json(acceptance.base.mined_dir(ws) / "status.json", default={})
        if not r.get("ok"):
            r = acceptance.mining.mine(ws)
        if r["ok"]:
            r = {**r, "next_repos": acceptance.mining.pick_repos(ws)}
        else:
            r = {**r, "to_go_on_without": f"tak acceptance skip mining --reason \"<why>\" --ws {ws.root} (the API "
                                          "cases then come from the source repo itself: its headers, docs, examples)"}
        return done(r)
