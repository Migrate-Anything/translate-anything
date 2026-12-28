"""Integrate: a module of a split repo is done, so the whole repo is built again with that module's new code in
place of the old one (a mixed build), and the repo's runnable tests run on it, before the next module starts. It
happens when code in the old language still calls the module, or when tests reach it: the kept suites' cases tak maps to the module (tak/boundary/casemap.py: its own cases and some of its callers',
else a fixed sample of the whole suite; plus the own cases of the done modules it calls, to catch a regression
early). tak runs those itself, with the source's outputs recorded at the repo level; integrate.json only says how to
build the mixed tree, and adds cases for tests of the old build no kept suite has.

.tak/hybrid/tree                  tak: a fresh copy of the source (git) with the done modules' patches applied; the
                                  current module's hybrid-builder changes it
.tak/modules/<id>/hybrid.patch    tak: the module's change to the old build (git diff of the tree)
.tak/modules/<id>/integrate.json  agent (hybrid-builder, unit `hyb.<id>`): the old build and its tests, in the schema of
                                  a kept suite (tak/testing/kept.py, "suite": "integrate"): source_build runs in a copy of the
                                  source, target_prebuild in the target repo, target_build in a copy of the mixed tree;
                                  every test file of a kept suite in the module is in a case's "files", or
                                  "left_out": {file or suite: why}; "cannot_run" as in a kept suite;
                                  "checks": [{"cmd", "why"}] the agent's own tries of the layer (a small program
                                  that calls through it), run by tak in the built copy, each must exit 0;
                                  "kept_old": {file: why} old files of the module the mixed tree keeps (a shim)
.tak/modules/<id>/integrate/      tak: baseline.json (the source's outputs of integrate.json's own cases),
                                  results_<r>.json (with "groups": own, indirect, callers, regression, integrate, acceptance
                                  -> [passed, total]), round_<r>/groups
"""

from __future__ import annotations

import fnmatch
import os
from pathlib import Path

from tak.boundary import callers, casemap, design, exportlayer, layout
from tak.core import checks, logs
from tak.core.util import (
    TakError,
    now,
    read_json,
    read_object,
    round_numbers,
    write_json,
)
from tak.phases.modules import donecheck
from tak.profiles.cards import build_system_names, load_build_system
from tak.run import sandbox, trust
from tak.run.ws import Workspace
from tak.source import analyze
from tak.source.analyze import keptbook
from tak.testing import acceptance, answers, kept, kepttarget, mixedbook
from tak.testing import rounds as test_rounds
from tak.testing.diff import difftest
from tak.units.plannames import package

PHASE = "integrate"
SUITE = {"path": "integrate"}
GROUPS = ("own", "indirect", "callers", "regression")     # the kept suites' cases of a module (casemap.module_cases)


def results_path(ws: Workspace, r: int) -> Path:
    return mixedbook.idir(ws) / f"results_{r}.json"


def boundaries(ws: Workspace) -> list:
    """The kit's cards of the ways callers in the old language reach this module (one Boundary per name): the
    boundary-designer's answer, else the kinds drafted for the edges and the kept suites (tak/boundary/design.py).
    A way of the agent's own has no card: nothing of a card's applies to it."""
    return design.cards(ws)


def needed(ws: Workspace) -> bool:
    """Skip mixed-build checks only when no old-language caller or test case reaches the module."""
    return bool(callers.callers(ws)) or any(kept_cases(ws).values()) or bool(acceptance.run.mixed_cases(ws, ws.module)[0])


def kept_cases(ws: Workspace) -> dict[str, list[str]]:
    """The kept suites' cases this module's mixed build runs, by group (case keys `<suite>:<case>`)."""
    if not keptbook.baselined(ws):
        return {"own": [], "indirect": [], "callers": [], "regression": []}
    return casemap.module_cases(ws, ws.module)


def prepare(ws: Workspace) -> Path:
    """The mixed tree as the done modules left it: a fresh source copy, their patches applied (one commit each)."""
    t = sandbox.copy(ws, mixedbook.tree(ws))
    mixedbook.git_in(t, "init", "-q")
    mixedbook.git_in(t, "add", "-A")
    mixedbook.git_in(t, "commit", "-qm", "source", "--allow-empty")
    for m, p in mixedbook.patches(ws):
        mixedbook.git_in(t, "apply", "--binary", str(p))
        mixedbook.git_in(t, "add", "-A")
        mixedbook.git_in(t, "commit", "-qm", f"module {m} wired in", "--allow-empty")
    ws.state.setdefault("integrate", {})["base"] = mixedbook.git_in(t, "rev-parse", "HEAD").strip()
    ws.save()
    return t


def save_patch(ws: Workspace) -> None:
    """The module's change to the old build. git writes the file itself: a diff read as text loses the CR of a source
    file with CRLF or CR line ends (and cannot be read at all when a line is not UTF-8), and then it does not apply
    to the next module's fresh copy of the source."""
    t = mixedbook.tree(ws)
    mixedbook.git_in(t, "add", "-A")
    mixedbook.git_in(t, "diff", "--cached", "--binary", "--no-color", "--no-ext-diff",
                     f"--output={mixedbook.patch_path(ws, ws.module).resolve()}", ws.state["integrate"]["base"])


def _kept_files(ws: Workspace, cfg: dict | None = None) -> list[str]:
    """The module's old files the mixed tree may keep: the ones integrate.json's "kept_old" names with a reason (a
    header callers include, a shim), and, for a way that is one of the kit's cards, the files its keep_globs match
    (a hint: the interface files of c-abi)."""
    globs = [g for b in boundaries(ws) for g in b.keep_globs]
    said = {f for f, why in ((cfg or {}).get("kept_old") or {}).items() if str(why or "").strip()} \
        if isinstance((cfg or {}).get("kept_old"), dict) else set()
    return [f for f in analyze.base.files_with(ws, "migrate")
            if f in said or any(fnmatch.fnmatch(Path(f).name, g) for g in globs)]


def own_checks(ws: Workspace, cfg: dict, copy: Path) -> list[str]:
    """integrate.json's "checks": the agent's own commands that try the layer, run in the built copy (env as the
    target side's); each one exits 0. An outcome: the command is the agent's, its result is tak's run."""
    out = []
    for i, c in enumerate(cfg.get("checks") or []):
        r = sandbox.sh(c["cmd"], copy, sandbox.env(ws, "target"), timeout=1800)
        if r["exit_code"] != 0:
            rec = logs.save(ws, "integrate", f"integrate:check:{i}", cmd=c["cmd"], exit=r["exit_code"],
                            stdout=r["stdout"], stderr=r["stderr"], unit=mixedbook.uid(ws))
            out.append(checks.fail(ws, "hybrid.checks", f"checks[{i}]",
                                   f"your check `{c['cmd']}` ({c.get('why', '')}) exits {r['exit_code']} on the "
                                   f"mixed build: {logs.excerpt(r['stdout'] + r['stderr'], 1500, rec, ws)}",
                                   unit=mixedbook.uid(ws)))
    return out


def config_problems(cfg: dict) -> list[str]:
    """The shape of integrate.json's own keys (the rest is a kept suite's: kept.schema)."""
    probs = []
    cs = cfg.get("checks", [])
    if not isinstance(cs, list) or not all(isinstance(c, dict) and isinstance(c.get("cmd"), str) and c["cmd"].strip()
                                           for c in cs):
        probs.append('"checks" must be a list of {"cmd": "<a command run in the built copy>", "why": "<what it tries>"}')
    ko = cfg.get("kept_old", {})
    if not isinstance(ko, dict) or not all(isinstance(k, str) and isinstance(v, str) and v.strip()
                                           for k, v in ko.items()):
        probs.append('"kept_old" must map an old file of the module the mixed tree keeps to why it stays')
    return probs


def build_holes(ws: Workspace, bw: dict) -> dict[str, str]:
    """What a layer's build words (tak/boundary/design.py build_of: the boundary-designer's answer, else the target's
    out face) say into the build systems' notes (cards.BUILD_HOLES) for this module."""
    return {"build_cmd": (bw.get("build_cmd") or "").replace("{package}", package(ws)["name"]),
            "artifact": "$TAK_TARGET_DIR/" + (bw.get("artifact") or "").replace("{package}",
                                                                                exportlayer.package_name(ws)),
            "link_flags": bw.get("link_flags") or ""}


def build_systems(ws: Workspace) -> list:
    """The build systems the source repo is built with: those with one of their `in_repo` files in the repo's files."""
    names = {Path(f).name for f in analyze.base.resolved(ws)}
    return [s for s in map(load_build_system, build_system_names()) if names & set(s.in_repo)]


def old_build(ws: Workspace, cfg: dict) -> Path:
    """Where the old build ran: integrate.json's source_build, else a kept suite's at the repo level."""
    if cfg.get("source_build") or not (ss := keptbook.baselined(ws)):
        return mixedbook.idir(ws) / "source"
    return keptbook.suite_dir(ws, ss[0]) / "source"


def kept_suite_problems(ws: Workspace, cfg: dict) -> list[str]:
    """Each test file of a suite the analysis keeps to run as it is, and that is in this module, is run by a case of
    the mixed build (the file is in the case's "files"), or "left_out" says why not (keyed by the file, or by its
    suite's path for all of them). A suite with a baseline at the repo level needs neither: tak runs its cases
    itself. A test's name in a command is no proof that the command runs it."""
    tak_runs = {str(s["path"]) for s in keptbook.baselined(ws)}
    out = cfg.get("left_out") or {}
    if not isinstance(out, dict):
        return [('"left_out" must map a kept suite\'s path (or one of its test files) to the reason the mixed build '
                "does not run it")]
    probs = [f'left_out: `{k}` needs a reason' for k, why in out.items() if not str(why or "").strip()]
    mine = analyze.base.files_with(ws, "test")
    run = {str(f) for c in kept.cases(cfg, ws.source) for f in c.get("files") or []}
    kept_suites = [st for st in analyze.base.suites(ws) if st.get("strategy") in analyze.base.KEPT_STRATEGIES]
    known = {str(st.get("path", "")) for st in kept_suites} | {f for st in kept_suites for f in mine
                                                               if analyze.base.suite_covers(st, f)}
    probs += [f"left_out: `{k}` is no kept suite and no test file of one in this module" for k in out if k not in known]
    for st in kept_suites:
        path = str(st.get("path", ""))
        if path in out or path in tak_runs:
            continue
        tests = [f for f in mine if analyze.base.suite_covers(st, f)]
        if miss := [f for f in tests if f not in run and f not in out]:
            probs.append(checks.fail(
                ws, "hybrid.kept_tests", path,
                f"the analysis keeps the suite `{path}` to run as it is, and {len(miss)} of its {len(tests)} test "
                f"files in this module are run by no case: {', '.join(miss[:20])}{' ...' if len(miss) > 20 else ''}. "
                'Add cases that run them (each file in a case\'s "files"), or say why the mixed build cannot run '
                f'one in "left_out": {{"{miss[0]}": "<why>"}} (or {{"{path}": "<why>"}} for the whole suite)'))
    return probs


def verify_unit(ws: Workspace) -> dict:
    """The hybrid-builder's check: integrate.json can be read, the patch takes the module's old code out (but what
    "kept_old" names), the mixed build builds, the first cases run the same on the source, and the agent's own
    "checks" pass. On its last try what is left of the module's own test files and old code, and of its checks, is
    a warning, not a failure: the rounds of the kept suites' cases are the measure. What the kit's cards check (the
    exports nm lists, the facades, the struct layouts) is advice."""
    p = mixedbook.config_path(ws)
    if not p.exists():
        return ws.write_receipt(PHASE, mixedbook.uid(ws), False, {"errors": [f"missing {p}"]})
    cfg = read_object(p)
    last = answers.out_of_tries(ws, PHASE, mixedbook.uid(ws))      # no try left after this one
    mine = kept_cases(ws)
    probs = kept.schema(ws, SUITE, cfg, need_cases=not any(mine.values())) + config_problems(cfg)
    late = []                                # the last try: what would send it back, booked as warnings
    found = kept_suite_problems(ws, cfg)
    named = [x for x in found if getattr(x, "check", "") == "hybrid.kept_tests"]
    probs += [x for x in found if x not in named]
    (late if last else probs).extend(named)
    save_patch(ws)
    kept_ok = _kept_files(ws, cfg) if not probs else []
    left = [f for f in analyze.base.files_with(ws, "migrate") if f not in kept_ok and (mixedbook.tree(ws) / f).exists()]
    if left and not probs:
        x = checks.fail(ws, "hybrid.old_code", mixedbook.uid(ws),
                        f"the module's old code is still in the mixed tree: {left[:20]}. Delete it and take it out "
                        "of the build, or keep a file you need (a header callers include, a shim) and say why in "
                        '"kept_old": {"<file>": "<why>"}'
                        + (f" (the files {', '.join(g for b in boundaries(ws) for g in b.keep_globs)} stay "
                           "without a word: the kit's card of this way)" if boundaries(ws) else ""), unit=mixedbook.uid(ws))
        (late if last else probs).append(x)
    if not probs and cfg.get("target_prebuild"):
        with ws.lock("build"):
            r = sandbox.sh(cfg["target_prebuild"], ws.target, sandbox.env(ws, "target"))
        if r["exit_code"] != 0:
            rec = logs.save(ws, "integrate", "integrate:target_prebuild", cmd=cfg["target_prebuild"],
                            exit=r["exit_code"], stdout=r["stdout"], stderr=r["stderr"], unit=mixedbook.uid(ws))
            probs.append(f"target_prebuild failed: {logs.excerpt(r['stdout'] + r['stderr'], 1500, rec, ws)}")
    if not probs:
        probs += kept.first_cases(ws, mixedbook.idir(ws), cfg, mixedbook.idir(ws) / "baseline.json", "integrate", log_name(ws), mixedbook.uid(ws),
                                  last=last)
    if not probs:                            # the cards' checks: advice
        for t in exportlayer.facade_problems(ws):
            checks.fail(ws, "hybrid.facade", mixedbook.uid(ws), t, unit=mixedbook.uid(ws))
        for t in exportlayer.export_problems(ws, old_build(ws, cfg)):
            checks.fail(ws, "hybrid.exports", mixedbook.uid(ws), t, unit=mixedbook.uid(ws))
    extra: dict = {}
    if not probs:
        copy = sandbox.copy(ws, mixedbook.idir(ws) / "target", src=mixedbook.tree(ws))
        exportlayer.sync_facades(ws, copy)
        r = sandbox.sh(cfg.get("target_build") or "true", copy, sandbox.env(ws, "target"))
        out = r["stdout"] + r["stderr"]
        if r["exit_code"] != 0 and (miss := exportlayer.missing_exports(ws, out)) and exportlayer.export_unit(ws):
            # the mixed tree is right, the target lacks an export (inih: the kept header forwards the -D settings
            # to ini_parse_with_options, which the plan never listed): the first round sends it to the export layer
            extra = {"missing_exports": miss, "note": f"the target does not export {miss} yet: the mixed build's "
                                                      f"first round sends it to {exportlayer.export_unit(ws)}"}
        elif r["exit_code"] != 0:
            rec = logs.save(ws, "integrate", "integrate:integrate:build", cmd=cfg.get("target_build"),
                            exit=r["exit_code"], stdout=r["stdout"], stderr=r["stderr"], unit=mixedbook.uid(ws))
            probs.append("the mixed build (target_build in a copy of the mixed tree) failed: "
                         f"{logs.excerpt(out, 2000, rec, ws)}")
        else:
            probs += _cannot_start(ws, copy, mine) + _no_programs(ws, copy)
            for t in layout.mixed_problems(ws, copy):
                checks.fail(ws, "hybrid.layout", mixedbook.uid(ws), t, unit=mixedbook.uid(ws))
            (late if last else probs).extend(own_checks(ws, cfg, copy))
    late = [x for x in late if x]
    if late and not probs and not getattr(ws, "dry", False):
        trust.record(ws, PHASE, mixedbook.uid(ws), [str(x) for x in late], checks=[getattr(x, "check", "") for x in late],
                     next="the mixed build goes on to its rounds (the kept suites' cases are the measure)",
                     kind="integrate.late_checks")
    return ws.write_receipt(PHASE, mixedbook.uid(ws), not probs, {"errors": probs, **extra,
                                                         **({"late": [str(x) for x in late]} if late else {})})


def acc_programs(ws: Workspace) -> dict[str, str]:
    """The programs this module's acceptance cases run in the mixed build: name -> path in the copy."""
    progs = acceptance.base.read_programs(ws.top)
    return {n: progs[n]["path"] for c in acceptance.run.mixed_cases(ws, ws.module)[0]
            if (n := difftest.program_of(c, progs)) in progs}


def _no_programs(ws: Workspace, copy: Path) -> list[str]:
    return [f"the acceptance cases of this module run `{p}` (program {n}), and the mixed build does not make it: "
            "target_build must build it where the old build does" for n, p in acc_programs(ws).items()
            if not os.access(copy / p, os.X_OK)]


def _picks(ws: Workspace, mine: dict[str, list[str]]) -> list[tuple[dict, str]]:
    """The first kept-suite cases of the module, (suite, case id): the check runs these on the mixed build."""
    by = {keptbook.sid(s): s for s in keptbook.baselined(ws)}
    keys = [k for g in GROUPS for k in mine.get(g, [])][:kept.VERIFY_CASES]
    return [(by[k.split(":", 1)[0]], k.split(":", 1)[1]) for k in keys if k.split(":", 1)[0] in by]


def no_start(results: dict, say) -> list[str]:
    """`say(i, o)` of each run `i` of a kept case whose command the shell could not start (exit 126/127: not found,
    not executable), in the runs' order; `say` is called for those runs only (it may keep a log)."""
    return [say(i, o) for i, o in results.items() if o["exit_code"] in answers.SHELL_NO_RUN]


def _cannot_start(ws: Workspace, copy: Path, mine: dict[str, list[str]]) -> list[str]:
    """A kept-suite case whose command cannot start on the mixed build (exit 126/127: not found, not executable)
    means target_build did not build what the suite runs; a case that fails for real is the rounds' business."""
    probs = []
    for s, cid in _picks(ws, mine):
        cfg, env = read_json(keptbook.config_path(ws, s)), sandbox.env(ws, "target", keptbook.suite_dir(ws, s))
        for c in kept.cases(cfg, copy):
            if c["id"] == cid or (c["check"] == "split" and cid.startswith(c["id"] + ":")):
                probs += no_start(kept.run_entry(c, copy, env), lambda i, o, c=c, s=s, cfg=cfg: (
                    f"the kept suite {s['path']}'s case {i} cannot start on the mixed build (exit {o['exit_code']}: "
                    f"`{c['cmd']}`: {logs.keep(ws, 'integrate', f'{keptbook.sid(s)}:{i}', o['stderr'], 300)}): "
                    "target_build must build what the suite runs, as its source_build does on the source "
                    f"(`{cfg.get('source_build', '')}`)"))
                break
    return probs


def baseline(ws: Workspace) -> dict:
    """integrate.json's own cases on the source (the kept suites' were recorded at the repo level)."""
    cfg = read_json(mixedbook.config_path(ws))
    if not kept.cases(cfg, ws.source):
        (mixedbook.idir(ws) / "baseline.json").unlink(missing_ok=True)
        return ws.write_receipt(PHASE, mixedbook.uid(ws) + ".baseline", True, {"errors": [], "cases": 0, "excluded": 0,
                                                                     "note": "no case of its own: the kept suites' "
                                                                             "cases run"})
    last = answers.out_of_tries(ws, PHASE, mixedbook.uid(ws))
    probs, n_keep, n_excl = kept.run_baseline(ws, mixedbook.idir(ws), cfg, mixedbook.idir(ws) / "baseline.json", "integrate", last=last,
                                              name=log_name(ws), unit=mixedbook.uid(ws))
    return ws.write_receipt(PHASE, mixedbook.uid(ws) + ".baseline", not probs,
                            {"errors": probs, "cases": n_keep, "excluded": n_excl,
                             **kept.receipt_counts(read_json(mixedbook.idir(ws) / "baseline.json", default={}))})


def log_name(ws: Workspace) -> str:
    """The suite part of the log key of integrate.json's cases on the source (`tak show source:<it>:<case>`)."""
    return f"integrate.{ws.module}"


def run_round(ws: Workspace, r: int) -> dict:
    """Round r of the mixed build: the target's prebuild, the patched tree built once, then integrate.json's own
    cases and the kept suites' cases of the module (own and callers, else indirect; and regression), each against the
    source's outputs. A round that was measured is read back. A round measured after files of a module done before
    changed (the loop's agent may change them) runs that module's own tests again first (`recheck`): what passed
    in its delivered round and fails now is a failure of this round."""
    out = results_path(ws, r)
    if out.exists():
        return read_json(out)
    donecheck.keep_done_files(ws)           # the first round: the done modules' files as they are before any fix
    donecheck.recheck(ws, r)                # a later one: the done modules changed since run their own tests again
    data = kepttarget.empty_results(groups={})
    cfg = read_json(mixedbook.config_path(ws))
    lc = {"kind": "integrate", "prefix": "integrate", "round": r}       # where the whole outputs go (tak show)
    copy = kepttarget.target_build(ws, "integrate", mixedbook.idir(ws), cfg, mixedbook.tree(ws), data, log=lc)
    own = read_json(mixedbook.idir(ws) / "baseline.json", default={}).get("cases", {})
    mine = kept_cases(ws)
    if copy is None:
        data["total"] = len(own) + sum(len(v) for v in mine.values())
    else:
        if lp := layout.mixed_problems(ws, copy):     # the C side sees other struct layouts than the old build
            data["build_errors"].append({"suite": "integrate", "exit_code": 0, "tail": "\n".join(lp)})
        if own:
            kepttarget.run_on(ws, copy, cfg, own, data, "integrate", group="integrate", log=lc)
        _run_kept(ws, copy, mine, data, lc)
        acceptance.run.run_mixed(ws, copy, data)
    write_json(out, data)
    return data


def _run_kept(ws: Workspace, copy: Path, mine: dict[str, list[str]], data: dict, lc: dict | None = None) -> None:
    owner = {k: c["module"] for k, c in casemap.case_map(ws)["cases"].items()}
    ran: set[str] = set()
    for s in keptbook.baselined(ws):
        k = keptbook.sid(s)
        cfg = read_json(keptbook.config_path(ws, s))
        base = read_json(keptbook.baseline_path(ws, s)).get("cases", {})
        for group in GROUPS:
            ids = [x.split(":", 1)[1] for x in mine.get(group, []) if x.split(":", 1)[0] == k]
            pick = {i: base[i] for i in ids if i in base and f"{k}:{i}" not in ran}
            if not pick:
                continue
            ran |= {f"{k}:{i}" for i in pick}
            extra = {i: {"case_module": owner.get(f"{k}:{i}")} for i in pick} if group in ("callers", "regression") \
                else None
            kepttarget.run_on(ws, copy, cfg, pick, data, k, group=group, extra=extra, log=lc, sdir=keptbook.suite_dir(ws, s))


def failures(ws: Workspace, r: int) -> list[dict]:
    p = results_path(ws, r)
    if not p.exists():
        raise TakError(f"no mixed-build results for round {r}")
    items = kepttarget.fail_items(ws, read_json(p), "integrate", build_unit=mixedbook.uid(ws))
    owner = exportlayer.export_unit(ws)
    for i in items:
        if i.get("group") == "regression":
            i["why"] = (f"this case is module {i.get('case_module')}'s: it passed before module {ws.module} came into "
                        f"the mixed build, so {ws.module}'s new code most likely broke it")
        elif i.get("group") == "callers":
            i["why"] = (f"this case is module {i.get('case_module')}'s, which calls module {ws.module} and is still "
                        f"the old code: it passes on the source, so {ws.module}'s new code most likely gives the old "
                        "code something else than the old module did")
        if owner and i["kind"] == "integrate_build" and (miss := exportlayer.missing_exports(ws, i.get("tail", ""))):
            i["candidates"] = [{"unit": owner, "score": 1.0}]
            i["why"] = (f"the mixed build cannot link {miss}: the old code (its kept interface files) calls them, so "
                        "the export layer must export them, as the edge kind's rules say")
    return items + donecheck.recheck_items(ws, r)


def rounds(ws: Workspace) -> list[int]:
    """The rounds of the mixed build measured to their end, in order."""
    return round_numbers(mixedbook.idir(ws), "results")


def entry(ws: Workspace, r: int, its: list[dict] | None = None) -> dict:
    """Round r's totals, one record: an entry of the mixed build's history in the module's state (the report and
    the run log read it)."""
    res = read_json(results_path(ws, r))
    its = failures(ws, r) if its is None else its
    e = {"round": r, "total": res["total"], "passed": res["passed"], "failures": len(its),
         "build_errors": len(res["build_errors"]), "at": now(),
         **({"blind": True} if res["build_errors"] else {}),
         **({"groups": res["groups"]} if res.get("groups") else {})}
    e["uncounted"] = test_rounds.uncounted(its, e)
    return e
