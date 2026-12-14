"""Final wire: every module of a split repo is in the target language. Each edge's export layer (the C ABI the
callers in the old language used while they were not migrated yet) is dropped or kept, a deferred edge is wired now,
and one final check builds the whole target and runs every module's tests and the kept suites on it.

The kept suites (the source's own tests, run as they are) were recorded on the old code at the repo level, right after
the analysis (their source half and baseline, tak/testing/kept.py). Here each gets its target half for the whole target:

.tak/wire/kept/<suite>.json  agent (harness-builder, unit `wire.kept.<suite>`): {"target_prebuild", "target_build"}:
                             builds the suite against the whole target in a fresh copy of the source, the target's
                             programs and libraries put where the suite's cases run them
.tak/wire/kept_results_<r>.json  tak: round r's kept-suite cases on the whole target
.tak/wire/acceptance.json    agent (harness-builder, unit `wire.acc.build`; a repo whose acceptance programs have their
                             own build, no kept suite): {"target_prebuild", "target_build"} that put the programs
                             of acceptance/programs.json in a fresh copy of the source (tak: wire/acceptance/target)
unit `wire.snip.<unit>`      agent (acceptance-builder): the target side of the snippet cases builder unit <unit>
                             wrote (a library split into modules), in acceptance/target_snippets.json
.tak/wire/<from>.<to>.json   agent (integrator, unit `wire.<from>.<to>`):
                             {"action": "drop" | "keep" | "wired", "files": [the export layer's files], "reason",
                              "confidence"}  (`wired`: a deferred edge, the caller now calls the module directly)
.tak/wire/final_<r>.json     tak (`tak wire check --round r`): the final build, tests and kept suites of round r
                             (final.json: the last round's)
.tak/wire/round_<r>/deliver.json  tak: round r's run of the delivery contract on the mixed tree with the target in
                             it (tak/testing/deliver/rounds.py check_round), a failure per file or folder it names, to
                             the module whose folder holds it
.tak/fix/wirefix/            what the agent that owns the final check's fix loop handed in (tak/phases/common/master.py)
"""

from __future__ import annotations

import hashlib
import os
from pathlib import Path

from tak.boundary import casemap, layout, linksurface, native, publicapi
from tak.core import logs
from tak.core.util import now, read_json, read_object, round_numbers, slug, write_json
from tak.phases.modules import hybrid, wireplace
from tak.run import modulesjson, sandbox, targetpkgs
from tak.run.ws import ModuleWorkspace, Workspace
from tak.source import deps
from tak.source.analyze import keptbook
from tak.testing import acceptance, deliver, kept, kepttarget, mixedbook
from tak.testing import rounds as test_rounds
from tak.testing.target import fmt
from tak.testing.target.targetbuild import build
from tak.testing.translated import tests
from tak.units.plan import exports

PHASE = "wire"
ACTIONS = ("drop", "keep", "wired")
CONFIDENCE = ("high", "medium", "low")


def edges(ws: Workspace) -> list[dict]:
    """The edges between modules, the code's and the old build's (linksurface.all_edges)."""
    return linksurface.all_edges(ws)


def uid(e: dict) -> str:
    return f"wire.{e['from']}.{e['to']}"


KEPT = "wire.kept."


def kept_uid(s: dict) -> str:
    return KEPT + keptbook.sid(s)


def kept_units(ws: Workspace) -> list[str]:
    return [kept_uid(s) for s in keptbook.baselined(ws)]


def kept_path(ws: Workspace, s: dict) -> Path:
    return mixedbook.wdir(ws) / "kept" / f"{keptbook.sid(s)}.json"


def suite_of(ws: Workspace, unit: str) -> dict:
    return next(s for s in keptbook.baselined(ws) if kept_uid(s) == unit)


def kept_config(ws: Workspace, s: dict) -> dict:
    """The suite's source half with its target half for the whole target."""
    return read_object(keptbook.config_path(ws, s)) | read_object(kept_path(ws, s), default={})


def verify_kept(ws: Workspace, unit: str) -> dict:
    """The target half's check: its shape, the build against the whole target, and the first cases can start
    (a case that fails for real is the final check's business)."""
    s = suite_of(ws, unit)
    p = kept_path(ws, s)
    if not p.exists():
        return ws.write_receipt(PHASE, unit, False, {"errors": [f"missing {p}"]})
    probs = kepttarget.target_problems(ws, s, p)          # the same shape as a one-module repo's target.json
    if not probs:
        cfg = kept_config(ws, s)
        data = kepttarget.empty_results()
        sdir = keptbook.suite_dir(ws.top, s)
        copy = kepttarget.target_build(ws.top, keptbook.sid(s), mixedbook.wdir(ws) / "kept" / keptbook.sid(s), cfg, ws.source, data,
                                 log={"kind": "wire", "unit": unit}, sdir=sdir)
        if copy is None:
            probs.append("the suite does not build against the target: "
                         f"{logs.excerpt(data['build_errors'][0]['tail'], 2000)}")
        else:
            base = read_json(keptbook.baseline_path(ws, s)).get("cases", {})
            known = kepttarget.not_built_ids(cfg, base)         # their test files are left out of the build on purpose
            first = [c for c in kept.cases(cfg, copy) if c["id"] in base and c["id"] not in known][:kept.VERIFY_CASES]
            for c, r in zip(first, kept.run_all(ws, first, copy, sandbox.env(ws.top, "target", sdir)), strict=True):
                probs += hybrid.no_start(r, lambda i, o, c=c, s=s: (
                    f"case {i} cannot start (exit {o['exit_code']}: `{c['cmd']}`: "
                    f"{logs.keep(ws.top, 'wire', f'kept:{keptbook.sid(s)}:{i}', o['stderr'], 300, unit=unit)}): "
                    "target_build must put what the cases run where they run it"))
    return ws.write_receipt(PHASE, unit, not probs, {"errors": probs})


ACC_BUILD = "wire.acc.build"
SNIP = "wire.snip."


def acc_build_path(ws: Workspace) -> Path:
    return mixedbook.wdir(ws) / "acceptance.json"


def acc_units(ws: Workspace) -> list[str]:
    """A split repo's acceptance work at the wire: the programs' target build, the snippets' target side."""
    top = ws.top
    if not modulesjson.split_top(top) or not acceptance.base.active(top):
        return []
    return ([ACC_BUILD] if acceptance.base.own_build(top).get("source_build") else []) + \
        [SNIP + slug(u) for u in sorted(acceptance.run.snippet_units(top))]


def snip_cases(ws: Workspace, unit: str) -> list[str]:
    return next((ids for u, ids in acceptance.run.snippet_units(ws.top).items() if SNIP + slug(u) == unit), [])


def build_acc(top: Workspace, data: dict) -> Path | None:
    """The acceptance programs built against the whole target (wire/acceptance/target), or None (error in data)."""
    return kepttarget.target_build(top, "acceptance", mixedbook.wdir(top) / "acceptance", read_json(acc_build_path(top)),
                             top.source, data, log={"kind": "wire", "prefix": "acc"})


def verify_acc(ws: Workspace, unit: str) -> dict:
    """wire.acc.build: the programs build against the target; wire.snip.*: every snippet case has its target side."""
    top = ws.top
    probs = []
    if unit == ACC_BUILD:
        p = acc_build_path(top)
        half = read_json(p, default=None)
        if not isinstance(half, dict) or set(half) - set(kept.TARGET_KEYS) or not half.get("target_build"):
            probs.append(f"{p} must hold {{\"target_prebuild\", \"target_build\"}} (target_build: how the programs "
                         "build against the whole target)")
        else:
            data = kepttarget.empty_results()
            copy = build_acc(top, data)
            if copy is None:
                probs.append("the programs do not build against the target: "
                             f"{logs.excerpt(data['build_errors'][0]['tail'], 2000)}")
            else:
                probs += [f"target_build does not make `{pr['path']}` (program {n})"
                          for n, pr in acceptance.base.read_programs(top).items()
                          if not pr.get("suite") and not os.access(copy / pr["path"], os.X_OK)]
    else:
        have = acceptance.base.target_snippets(top)
        miss = [c for c in snip_cases(top, unit) if not have.get(c) or not (top.target / have[c]).is_file()]
        if miss:
            probs.append(f"no target side for {miss} in {acceptance.base.target_snippets_path(top)} (case id -> its file, "
                         "relative to the target repo)")
    return ws.write_receipt(PHASE, unit, not probs, {"errors": probs})


def run_kept(top: Workspace, r: int) -> dict:
    """Round r: every case of every kept suite on the whole target (the source's outputs recorded at the start)."""
    out = mixedbook.wdir(top) / f"kept_results_{r}.json"
    if out.exists():
        return read_json(out)
    data = kepttarget.empty_results()
    pre: dict = {}
    for s in keptbook.baselined(top):
        if kept_path(top, s).exists():
            kepttarget.target_run(top, keptbook.sid(s), mixedbook.wdir(top) / "kept" / keptbook.sid(s), kept_config(top, s),
                            read_json(keptbook.baseline_path(top, s))["cases"], top.source, data, pre,
                            log={"kind": "wire", "round": r}, sdir=keptbook.suite_dir(top, s))
    write_json(out, data)
    return data


def edge_of(ws: Workspace, unit: str) -> dict:
    return next(e for e in edges(ws) if uid(e) == unit)


def decision_path(ws: Workspace, unit: str) -> Path:
    return mixedbook.wdir(ws) / f"{unit[len('wire.'):]}.json"


def verify_unit(ws: Workspace, unit: str) -> dict:
    """An edge's unit (its export layer dropped or kept); a kept suite's unit is verify_kept, an acceptance
    program's verify_acc (each a row of tak/phases/table.py)."""
    e = edge_of(ws, unit)
    d = read_json(decision_path(ws, unit), default=None)
    probs = []
    if not isinstance(d, dict) or d.get("action") not in ACTIONS:
        probs.append(f'{decision_path(ws, unit)} must hold {{"action": {"|".join(ACTIONS)}, "files", "reason", '
                     '"confidence"}')
        d = {}
    if not str(d.get("reason", "")).strip() or d.get("confidence") not in CONFIDENCE:
        probs.append(f'give the "reason" and a "confidence" ({", ".join(CONFIDENCE)})')
    if d.get("action") == "wired" and not e.get("deferred"):
        probs.append("`wired` is for a deferred edge; this edge was wired in the mixed build: drop or keep its layer")
    if d.get("action") == "drop" and (nat := native.callers_of(ws, e["to"])):
        probs.append(f"the export layer of {e['to']} cannot be dropped: code that stays in its language for good calls "
                     f"it ({', '.join(x['native'] for x in nat)}: {nat[0]['surface'][:5]}); keep it")
    if d.get("action") == "drop" and (pub := publicapi.entries(ModuleWorkspace(ws.top, e["to"]))):
        probs.append(f"the export layer of {e['to']} cannot be dropped: it carries the public API this run keeps "
                     f"(programs outside the repo call it: {[x['name'] for x in pub[:5]]}); keep it")
    layer = sorted({x["file"] for x in exports(ws, e["to"], strict=True)})
    # the layout checks file (the hint layout.draft) goes with the layer
    if read_json(ws.top.tak / "modules" / e["to"] / "layouts.json", default={}).get("types"):
        rs = {c + layout.layout_name(ws.top) for f in layer if (c := layout.package_of(f, layout.layer_dir(ws.top))) is not None} \
            if layout.layout_name(ws.top) else set()
        layer = sorted(set(layer) | rs)
    if d.get("action") == "drop" and (left := [f for f in layer if (ws.target / f).exists()]):
        probs.append(f"the export layer is dropped but its files are still in the target: {left[:10]}")
    if d.get("action") == "keep" and (gone := [f for f in layer if not (ws.target / f).exists()]):
        probs.append(f"the export layer is kept but files are gone: {gone[:10]}")
    b = build(ws)
    if not b["ok"]:
        probs.append("the target does not build: "
                     f"{b.get('errors_in_scope', [])[:5] or logs.excerpt(b.get('raw_tail', ''), 1500)}")
    return ws.write_receipt(PHASE, unit, not probs, {"errors": probs, "action": d.get("action")})


def _stopped_items(data: dict, prefix: str, owner: dict | None = None) -> list[dict]:
    """Return one failure for a split command that did not run all cases.
    Keep its unrun cases out of individual failures (final_check unrun, not_run)."""
    out, seen = [], set()
    for s in data.get("stopped") or []:
        if (s["suite"], s["case"]) in seen:
            continue
        seen.add((s["suite"], s["case"]))
        mod = s["suite"] if prefix == "mixed" else next(
            (m for i in s["not_run"] if (m := (owner or {}).get(f"{s['suite']}:{i}"))), None)
        out.append({"key": f"{prefix}:{s['suite']}:{s['case']}", "kind": f"{prefix}_{kepttarget.STOPPED}",
                    "detail": f"{kepttarget.stopped_why(s, prefix)}\n{s['tail']}", **({"module": mod} if mod else {})})
    return out


def final_path(ws: Workspace, r: int) -> Path:
    return mixedbook.wdir(ws) / f"final_{r}.json"


def final_counts(f: dict, mixed: str) -> list[str]:
    """A final check's counts in words (final.json, or one round's), for a sentence to join with its own separator:
    the build, the tests, the mixed build's cases (called `mixed`) and the kept suites when the check ran them, and
    the kept suites that did not build after the last part."""
    out = [f"build {'ok' if f.get('build_ok') else 'FAILED'}", f"tests {f.get('tests_passed')}/{f.get('tests_total')}"]
    if "mixed_total" in f:
        out.append(f"{mixed} {f['mixed_passed']}/{f['mixed_total']}")
    if "kept_total" in f:
        out.append(f"kept suites {f['kept_passed']}/{f['kept_total']}")
    if f.get("kept_not_built"):
        out[-1] += f" ({f['kept_not_built']} not built)"
    return out


def final_check(ws: Workspace, r: int = 0) -> dict:
    """The whole target, built once more, with every module's translated tests and the kept suites (round r: the
    first check, then once after each fix round); its code formatted first (the target profile's fmt_fix), and the
    run's delivery contract run on the mixed tree with the target in it."""
    top = ws.top
    formatted = fmt.fix(top)
    b = build(top)
    t = tests.run_tests(top, r)
    out = {"at": now(), "round": r, "build_ok": b["ok"], "tests_total": t["total"], "tests_passed": t["passed"],
           "failed": [x["name"] for x in t.get("tests", []) if x.get("status") not in ("pass", "passed", "ok")][:200]}
    efiles = _error_files(b)
    items = [{"key": build_key(efiles), "kind": "build", "detail": logs.excerpt("\n".join(b.get("errors_in_scope") or [])
                                                                     or b.get("raw_tail") or b.get("fatal") or "",
                                                                     4000, {"id": b["log"]} if b.get("log") else None,
                                                                     top),
              "files": efiles,
              **({"log": b["log"]} if b.get("log") else {})}] if not b["ok"] else []
    if t.get("build_error"):
        items.append({"key": "tests:build", "kind": "test_build", "detail": logs.excerpt(t["build_error"], 4000)})
    if deps.std_only(top) and (foreign := targetpkgs.foreign_packages(top, top.target)):
        out["foreign_packages"] = foreign                  # a std_only run: none may come from outside the workspace
        items += [{"key": f"deps:{x}", "kind": "deps", "path": x.split(" ", 1)[0],
                   "detail": f"{x}: this run allows no package from outside the workspace (std_only)"} for x in foreign]
    items += [{"key": f"test:{x['path']}${x['name']}", "kind": "test", "name": x["name"], "path": x["path"],
               "detail": logs.excerpt(x.get("stdout") or "", 4000)} for x in t.get("tests", [])
              if x.get("status") == "fail"]
    if any(kept_path(top, s).exists() for s in keptbook.baselined(top)):
        k = run_kept(top, r)
        owner = {key: c["module"] for key, c in casemap.case_map(top)["cases"].items()}
        out |= {"kept_total": k["total"], "kept_passed": k["passed"], "kept_build_errors": len(k["build_errors"]),
                **({"kept_not_built": nb} if (nb := sum(len(x["ids"]) for x in k.get(kepttarget.NOT_BUILT) or [])) else {})}
        items += [{"key": f"kept:{e['suite']}:build", "kind": "kept_build", "detail": e["tail"]} for e in k["build_errors"]]
        items += _stopped_items(k, "kept", owner)       # a split command that did not run all its cases
        out.setdefault("unrun", {}).update(kepttarget.unrun(k, "kept"))
        items += [{"key": f"kept:{f['suite']}:{f['id']}", "kind": "kept", "detail": f,
                   "module": owner.get(f"{f['suite']}:{f['id']}")} for f in k["failures"]]
    if (acceptance.base.active(top) and acc_build_path(top).exists()
            and not acceptance.base.results_path(top, r).exists()):
        ab = kepttarget.empty_results()
        if build_acc(top, ab) is None:
            items.append({"key": "acc:build", "kind": "acc_build", "detail": ab["build_errors"][0]["tail"]})
    if acceptance.base.active(top):
        a = acceptance.run.run_cases(top, r)            # a case a judge scores waits for its score (`waiting`)
        acceptance.judge.carry(top, r)                  # an output a judge scored in an earlier round keeps it
        out |= {"acc_run": len(a["cases"])}
    mixed = _mixed_again(top)
    if mixed["total"] or mixed["build_errors"]:
        out |= {"mixed_total": mixed["total"], "mixed_passed": mixed["passed"],
                "mixed_build_errors": [b["suite"] for b in mixed["build_errors"]],
                "mixed_failed": [f"{f['suite']}:{f['id']}" for f in mixed["failures"]][:200]}
        items += [{"key": f"mixed:{e['suite']}:build", "kind": "mixed_build", "module": e["suite"],
                   "detail": e["tail"]} for e in mixed["build_errors"]]
        items += _stopped_items(mixed, "mixed")
        out.setdefault("unrun", {}).update(kepttarget.unrun(mixed, "mixed"))
        items += [{"key": f"mixed:{f['suite']}:{f['id']}", "kind": "mixed", "module": f["suite"], "detail": f}
                  for f in mixed["failures"]]
    if deliver.rounds.wire_active(top):
        path = deliver.rounds.wire_path(top, r)
        out["delivery_contract"] = deliver.rounds.check_round(top, r, path=path, start=mixedbook.final_tree(top))
        for it in deliver.rounds.failures(top, r, path=path):  # the module whose folder holds a file the deliverer named
            it.pop("candidates", None)
            items.append(it | {"files": list(it.get("files") or [])})
    if formatted.get("ran"):
        out["formatted"] = {k: v for k, v in formatted.items() if k != "ran"}
    out["failures"] = [wireplace.place(top, i) for i in items]
    write_json(final_path(ws, r), out)
    write_json(mixedbook.wdir(ws) / "final.json", out)
    return out


def rounds(ws: Workspace) -> list[int]:
    """The rounds of the final check measured to their end (each wrote its `final_<n>.json` last), in order."""
    return round_numbers(mixedbook.wdir(ws), "final")


def items(ws: Workspace, r: int) -> list[dict]:
    """Round r's failing cases: the check's own and the acceptance cases that failed (one a judge scores, once it
    has its score)."""
    return read_json(final_path(ws, r)).get("failures", []) + acc_items(ws, r)


def waiting(ws: Workspace, r: int) -> list[str]:
    """Round r's acceptance cases that wait for a judge's score."""
    return test_rounds.not_judged(ws.top, r)


def entry(ws: Workspace, r: int, its: list[dict] | None = None) -> dict:
    """Round r's totals, one record: an entry of the final check's history in the state (the report, the run log and
    the trust lines read it)."""
    top = ws.top
    f = read_json(final_path(ws, r))
    its = items(ws, r) if its is None else its
    dc = deliver.rounds.summary(top, r, path=deliver.rounds.wire_path(top, r)) if deliver.rounds.wire_active(top) else {}
    e = {"round": r, "build_ok": f["build_ok"], "tests_total": f["tests_total"], "tests_passed": f["tests_passed"],
         "failures": len(its), "at": f.get("at") or now(),
         **({"blind": True} if not f["build_ok"] else {}),
         **({"mixed_total": f["mixed_total"], "mixed_passed": f["mixed_passed"]} if "mixed_total" in f else {}),
         **({"kept_total": f["kept_total"], "kept_passed": f["kept_passed"],
             **({"kept_not_built": f["kept_not_built"]} if f.get("kept_not_built") else {})}
            if "kept_total" in f else {}),
         **({"acc_total": (a := acceptance.judge.summary(top, r))["total"], "acc_passed": a["passed"]}
            if acceptance.base.active(top) else {}),
         **({"deliver_total": dc["total"], "deliver_passed": dc["passed"]} if dc else {})}
    e["uncounted"] = test_rounds.uncounted(its, e)
    return e


def build_key(files: list[str] | None) -> str:
    """The key of a failed target build: `build` when its errors name no file, else `build:<hash of the files>`. One
    key for every build failure would make the ledger count a fixer's progress (errors that moved to other files) as
    the same failure; the set of files the errors are in is what tells two failures apart."""
    return "build:" + hashlib.sha1("\n".join(files).encode()).hexdigest()[:8] if files else "build"


def acc_items(ws: Workspace, r: int) -> list[dict]:
    """Round r's failed acceptance cases (llm ones once judged), each to the one module it covers."""
    top = ws.top
    if not acceptance.base.active(top) or not acceptance.base.results_path(top, r).exists():
        return []
    cs = {c["id"]: c for c in acceptance.base.load_cases(top)}
    done = top.modules_done
    out = []
    for cid, x in sorted(acceptance.judge.final(top, r).items()):
        if x["status"] != "fail":
            continue
        c = cs.get(cid, {})
        detail = (f"acceptance case {cid}: {x.get('task', '')}\nwhy it fails (step {x.get('step')}): "
                  f"{x.get('reason', '')}\ncase: {acceptance.base.cases_dir(top) / (cid + '.json')}\nsource output: "
                  f"{acceptance.base.expected_path(top, cid)}\ntarget output: "
                  f"{acceptance.base.acc_dir(top) / f'round_{r}' / 'out' / (slug(cid) + '.json')}")
        out.append(wireplace.place(top, {"key": f"acc:{cid}", "kind": "acceptance", "detail": detail,
                                         "module": acceptance.run.module_of(top, c, done)}))
    return out


def _error_files(b: dict) -> list[str] | None:
    """The files a failed build's errors are in, as the tool's own reader puts them (cargo's JSON, the profile's
    diag_regex); None when one error is only the text reader's guess or names no file."""
    idx = b.get("error_index") or []
    if not idx or any(e.get("by") == "text" or not e.get("file") for e in idx):
        return None
    return sorted({e["file"] for e in idx})


def _mixed_again(top: Workspace) -> dict:
    """Every module's mixed-build cases once more, on the old build with all the modules' new code in it (a later
    module may have broken an earlier one)."""
    data = kepttarget.empty_results()
    done = [m for m in top.done_spaces() if mixedbook.config_path(m).exists() and (mixedbook.idir(m) / "baseline.json").exists()]
    if not done:
        return data
    tree = mixedbook.final_tree(top)
    for m in done:
        kepttarget.target_run(m, m.module, mixedbook.idir(m) / "final", read_json(mixedbook.config_path(m)),
                        read_json(mixedbook.idir(m) / "baseline.json")["cases"], tree, data,
                        log={"kind": "wire", "prefix": "mixed"})
    return data
