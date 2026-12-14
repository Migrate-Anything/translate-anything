"""The target half of a kept suite: the source's own tests built against the new code, run, and counted.

tak/testing/kept.py holds the suite and its source half (the config, its cases and how one runs, the baseline: the
old code's answers). This file is what is done with them on the target side: the check of the target half
(target.json: its shape, `not_built`, and that its build does not depend on the folder it runs in), the build
(target_prebuild in the target repo, target_build in a fresh copy), the cases run there and held to the baseline's
answers (`run_on`), a split command that stopped before its end, a test round's results (results_<n>.json) and its
failures, routed to units. A module's mixed build (tak/phases/modules/hybrid.py) and the final wire (tak/phases/modules/wire.py)
build and run the same way with their own tree, folder and key prefix (`log`).
"""

from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path

from tak.boundary.callers import kept_caller_kinds
from tak.boundary.exportlayer import export_unit, sync_facades
from tak.core import logs, octets
from tak.core.util import TakError, now, one_line, read_json, write_json
from tak.run import sandbox
from tak.run.ws import Workspace
from tak.source import moduletree
from tak.source.analyze import keptbook
from tak.testing import answers, kept, leftout
from tak.testing.translated import writers
from tak.units.route import Router, quoted_names

# The cases whose test files the target build leaves out: a list in the target half, read by
# run_on. A case it names that did not run is counted, as not passed, and sent to no one; one that ran is read as
# any other case (a pass, or a failure that goes to a fixer), so the list cannot hide a case that fails for real.
NOT_BUILT = "not_built"


def results_path(ws: Workspace, n: int) -> Path:
    return keptbook.kdir(ws) / f"results_{n}.json"


def empty_results(**tail) -> dict:
    """The results of a kept run before its first case (the same shape for the mixed build and the final check);
    `tail`: keys of the caller's own, after these."""
    return {"total": 0, "passed": 0, "failures": [], "build_errors": [], "suites": {}, **tail}


def _logctx(log: dict | None) -> dict:
    """Where a target-side run saves the whole output of what fails: the log kind, the failure keys' prefix (kept,
    integrate, mixed), the round and the unit (tak/core/logs.py)."""
    return {"kind": "kept", "prefix": "kept", "round": None, "unit": None, **(log or {})}


def verify_unit(ws: Workspace, uid: str) -> dict:
    """The check of a kept suite's unit: of its target half (`kept.<suite>.target`), else of its source half."""
    s = keptbook.suite_of_uid(ws, uid)
    return verify_target(ws, s) if uid == keptbook.target_uid(s) else kept.verify_source(ws, s)


def verify_target(ws: Workspace, s: dict) -> dict:
    """The target half's check: its shape, and that its build does not depend on the folder it runs in
    (place_problems). Whether the target builds is not its business (the target may not build yet; each test round
    builds it, and its errors go to the code's owners)."""
    src = keptbook.config_path(ws, s)
    if not src.exists():        # the source half was never written (its unit ran out of tries): its own check's words
        return ws.write_receipt("tests", keptbook.target_uid(s), False, {"errors": [f"missing {src}"]})
    probs = target_problems(ws, s)
    if not probs:
        probs = place_problems(ws, s)
    return ws.write_receipt("tests", keptbook.target_uid(s), not probs, {"errors": probs})


def place_problems(ws: Workspace, s: dict) -> list[str]:
    """The suite's target build run where a fixer's check runs it (a copy in a folder that holds nothing else), and,
    when it fails there, once more where a test round runs it: failing in one place and passing in the other, the
    command reaches out of its copy. A prebuild that fails, or a build that fails in both places, is the
    target's state, not the bridge's: no problem here, as before."""
    cfg, k, sdir = kept.full_config(ws, s), keptbook.sid(s), keptbook.suite_dir(ws, s)
    odd, pre = kept.elsewhere(ws, s), cfg.get("target_prebuild") or ""
    pre_done: dict[str, dict] = {}
    data = empty_results()
    lc = {"kind": "kept", "prefix": "kept-elsewhere", "unit": keptbook.target_uid(s)}
    try:
        if target_build(ws, k, odd, cfg, ws.source, data, pre_done, log=lc, sdir=sdir) is not None:
            return []
        if pre and pre_done.get(pre, {}).get("exit_code"):
            return []
        there = empty_results()
        if target_build(ws, k, keptbook.suite_dir(ws, s), cfg, ws.source, there, pre_done, log={**lc, "prefix": "kept"},
                        sdir=sdir) is None:
            return []
    finally:
        sandbox.drop(odd)
    err = data["build_errors"][0]
    why = (f"target_build passes in the copy a test round builds (`{keptbook.suite_dir(ws, s) / 'target'}`) and fails "
           f"in a copy in another folder (`{odd / 'target'}`, exit {err['exit_code']}): it reaches out of its copy by a "
           f"relative path, and tak builds the suite in other places too (a fixer's check, the final wire): "
           f"{kept.files_note(sdir)}. The error there: {err['tail']}")
    return [why]


def target_problems(ws: Workspace, s: dict, p: Path | None = None) -> list[str]:
    """What is wrong in the shape of the suite's target half (`p`: target.json, or the final wire's half of a split
    repo, tak/phases/modules/wire.py): the unit's check, and the final wire's.
    A `not_built` entry is checked against the suite's baseline when there is one."""
    p = p or keptbook.target_path(ws, s)
    if not p.exists():
        return [f"missing {p}"]
    try:
        cfg = json.loads(p.read_text())
    except (OSError, ValueError) as e:
        return [f"{p} is not JSON: {e}"]
    if not isinstance(cfg, dict):
        return [f"{p} is a JSON object of {', '.join(kept.TARGET_KEYS)} (and {NOT_BUILT})"]
    probs = [f'"{k}" must be a shell command (or "")' for k in kept.TARGET_KEYS if not isinstance(cfg.get(k, ""), str)]
    probs += [f'"{k}" does not belong here: {p} holds only {", ".join(kept.TARGET_KEYS)} and {NOT_BUILT} (the source '
              f'half is in {keptbook.config_path(ws, s)})' for k in cfg if k not in (*kept.TARGET_KEYS, NOT_BUILT)]
    if not probs and not any(cfg.get(k) for k in kept.TARGET_KEYS):
        probs.append(f"give {' or '.join(kept.TARGET_KEYS)}: how the suite is built against the target")
    return probs + not_built_problems(cfg.get(NOT_BUILT),
                                      read_json(keptbook.baseline_path(ws.top, s), default={}).get("cases"))


def not_built_problems(entries, base: dict | None) -> list[str]:
    """The shape of `not_built`, and, with the suite's baseline cases (`base`), that each entry names some."""
    if entries is None:
        return []
    if not isinstance(entries, list) or not all(isinstance(e, dict) for e in entries):
        return [f'"{NOT_BUILT}" must be a list of entries ({{"cases" or "match", "files", "why"}})']
    probs = []
    for k, e in enumerate(entries):
        at = f"{NOT_BUILT}[{k}]"
        bad = answers.names_problems(e, at)
        if "files" in e and not (isinstance(e["files"], list) and all(isinstance(x, str) for x in e["files"])):
            bad.append(f'{at}: "files" lists the test files the target build leaves out')
        if len(str(e.get("why") or "").strip()) < answers.WHY_MIN:
            bad.append(f'{at}: "why" says in a sentence why the target build cannot build those test files (at '
                       f"least {answers.WHY_MIN} characters)")
        if not bad and base and not answers.named_ids(e, base):
            bad.append(f"{at}: it names no case of the suite's baseline ("
                       + (f'"match" `{e["match"]}`' if "match" in e else ", ".join(map(str, e["cases"][:5])))
                       + "): give the ids as the baseline has them, `<command id>:<test>` for a split command")
        probs += bad
    return probs


def not_built_ids(cfg: dict, base) -> dict[str, int]:
    """The cases of `base` (ids) the target half's `not_built` names: {id: its entry}. A malformed entry names none
    (the unit's check says so); one that names no case any more, after the baseline was recorded again, is
    harmless here."""
    entries = cfg.get(NOT_BUILT)
    if not isinstance(entries, list):
        return {}
    out: dict[str, int] = {}
    for k, e in enumerate(entries):
        if isinstance(e, dict) and not answers.names_problems(e, ""):
            for i in answers.named_ids(e, base):
                out.setdefault(i, k)
    return out


def ready(ws: Workspace) -> list[dict]:
    """Suites whose baseline passed and that have their target half: the ones a new test round runs. Whether a round
    that ran counts the suites is `in_round`: a baseline's receipt can change after the round."""
    return [s for s in keptbook.suites(ws)
            if ws.is_done("tests", keptbook.baseline_uid(s)) and ws.is_done("tests", keptbook.target_uid(s))]


def in_round(ws: Workspace, n: int) -> bool:
    """Does test round n measure the kept suites? A round that ran them does, by its results file, whatever the
    receipts say since: what a round measures is what it ran. A round still to run does when a suite is `ready`.
    Asked of the receipts alone, a round lost its suite in the middle: a case the old code answered otherwise went
    back to its unit (`send_back` takes the baseline's receipt away), the next `tak next` found no suite ready,
    dropped every kept failure of the round, the case sent back with them, so that no one got it, and the loop
    ended on "all tests pass" with no kept case counted. Never a module's (it has no suite of its own: `suites`),
    though the results file is the top's."""
    return bool(keptbook.suites(ws)) and (results_path(ws, n).exists() or bool(ready(ws)))


def run_cases(ws: Workspace, n: int) -> dict:
    """Test round n: every ready suite's baseline cases on the target side."""
    out = results_path(ws, n)
    if out.exists():
        return read_json(out)
    data = empty_results(at=now())
    pre_done: dict[str, dict] = {}
    for s in ready(ws):
        target_run(ws, keptbook.sid(s), keptbook.suite_dir(ws, s), kept.full_config(ws, s),
                   read_json(keptbook.baseline_path(ws, s))["cases"], ws.source, data, pre_done, log={"round": n},
                   sdir=keptbook.suite_dir(ws, s))
    write_json(out, data)
    return data


def target_run(ws: Workspace, k: str, where: Path, cfg: dict, base: dict, tree: Path, data: dict,
               pre_done: dict | None = None, log: dict | None = None, sdir: Path | None = None) -> None:
    """The baseline cases on the target side: target_prebuild in the target repo, then target_build and the cases in
    a fresh copy of `tree` (the source, or the mixed tree of a split repo). Adds to `data`. `sdir`: a kept suite's
    folder ($TAK_SUITE_DIR), the same wherever `where` is (a round, a fixer's check, the wire)."""
    data["suites"].setdefault(k, {"total": 0, "passed": 0})
    copy = target_build(ws, k, where, cfg, tree, data, pre_done, log=log, sdir=sdir)
    if copy is None:
        data["suites"][k]["total"] += len(base)
        data["total"] += len(base)
        return
    run_on(ws, copy, cfg, base, data, k, log=log, sdir=sdir)


def target_build(ws: Workspace, k: str, where: Path, cfg: dict, tree: Path, data: dict,
                 pre_done: dict | None = None, log: dict | None = None, sdir: Path | None = None) -> Path | None:
    """target_prebuild in the target repo (once per command: `pre_done`), then target_build in a fresh copy of
    `tree`: the copy, or None after adding the build error to `data`. `sdir`: a kept suite's folder
    ($TAK_SUITE_DIR)."""
    pre_done = {} if pre_done is None else pre_done
    pre = cfg.get("target_prebuild") or ""
    if pre and pre not in pre_done:
        with ws.lock("build"):
            pre_done[pre] = sandbox.sh(pre, ws.target, sandbox.env(ws, "target", sdir))
    b = pre_done.get(pre) or {"exit_code": 0}
    copy = sandbox.copy(ws, where / "target", src=tree)
    sync_facades(ws, copy)               # a facade header stands for the old one (binding: tak/boundary/exportlayer.py)
    if b["exit_code"] == 0 and cfg.get("target_build"):
        b = sandbox.sh(cfg["target_build"], copy, sandbox.env(ws, "target", sdir))
    if b["exit_code"] != 0:
        lc = _logctx(log)
        rec = logs.save(ws, lc["kind"], f"{lc['prefix']}:{k}:build", exit=b["exit_code"], stdout=b["stdout"],
                        stderr=b["stderr"], round=lc["round"], unit=lc["unit"],
                        cmd=pre if pre and pre_done.get(pre, {}).get("exit_code") else cfg.get("target_build"))
        data["build_errors"].append({"suite": k, "exit_code": b["exit_code"],
                                     "tail": logs.excerpt(b["stdout"] + b["stderr"], 4000, rec, ws),
                                     **({"log": rec["id"]} if rec.get("id") else {})})
        return None
    return copy


STOPPED = "stopped"        # the kind of a split command's own failure: `<prefix>_stopped` (kept, integrate, mixed)
STOPPED_SHOWN = 5          # ids of the cases a stopped command did not run, shown in its failure (all: the results)


def _stopped(ws: Workspace, base: dict, got: dict, ends: dict, data: dict, k: str, group: str | None,
             log: dict | None, known: dict | None = None) -> set[str]:
    """The cases of `base` a split command did not run: its output has no line for them (it
    crashed part way, or never printed them). One entry per such command goes to data["stopped"], with its exit code
    and the end of its output (the whole of it saved: `tak show <prefix>:<suite>:<command id>`); its unrun cases are
    no failures of their own: they say nothing about the code until the command runs to its end. Returns their ids.
    `known`: the cases the target half names in `not_built` (not_built_ids): their test files were left out of the
    build, so no line for them is no stop."""
    by: dict[str, list[str]] = defaultdict(list)
    ran: dict[str, int] = defaultdict(int)
    for i, src in base.items():
        if (cid := src.get("case")) in ends:
            if i in got:
                ran[cid] += 1
            elif i not in (known or {}):
                by[cid].append(i)
    lc = _logctx(log)
    for cid, ids in by.items():
        e = ends[cid]
        text = (f"--- stdout ---\n{octets.show(e['stdout'] or '')}\n--- stderr ---\n{octets.show(e['stderr'] or '')}\n")
        rec = logs.save(ws, lc["kind"], f"{lc['prefix']}:{k}:{cid}", cmd=e["cmd"], exit=e["exit_code"],
                        round=lc["round"], unit=lc["unit"], text=text)
        data.setdefault("stopped", []).append({
            "suite": k, "case": cid, "cmd": e["cmd"], "exit_code": e["exit_code"], "ran": ran[cid],
            "of": ran[cid] + len(ids), "not_run": ids, **({"group": group} if group else {}),
            "tail": logs.excerpt(text, 4000, rec, ws), **({"log": rec["id"]} if rec.get("id") else {})})
    return {i for ids in by.values() for i in ids}


def stopped_why(s: dict, prefix: str) -> str:
    """tak's words for a split command that did not run all its cases."""
    return (f"the command `{s['cmd']}` printed {s['ran']} of its {s['of']} cases and ended with exit {s['exit_code']}: "
            f"the {s['of'] - s['ran']} others did not run ({prefix}:{s['suite']}:{s['case']}). Make it run to its end: "
            "a crash, an uncaught error or a hang part way stops every case after it")


def unrun(data: dict | None, prefix: str) -> dict[str, str]:
    """key -> why, for the cases of a target-side run (`data`: its results) whose split command stopped before them,
    and the ones whose test file the target build leaves out (`not_built`, as run_on read them in that run): no answer
    on them (a fix tried on one is not known to have worked)."""
    out = {}
    for s in (data or {}).get("stopped") or []:
        why = f"its command `{s['cmd']}` stopped before it ({prefix}:{s['suite']}:{s['case']})"
        out |= {f"{prefix}:{s['suite']}:{i}": why for i in s["not_run"]}
    for x in (data or {}).get(NOT_BUILT) or []:
        why = f"the suite's target build leaves its test file out (`{NOT_BUILT}`: {x['why'][:200]})"
        out |= {f"{prefix}:{x['suite']}:{i}": why for i in x["ids"]}
    return out


def run_on(ws: Workspace, copy: Path, cfg: dict, base: dict, data: dict, k: str, group: str | None = None,
           extra: dict | None = None, log: dict | None = None, sdir: Path | None = None) -> None:
    """The cases of `base` (the source's outputs by case id) that `cfg` runs, in the built copy. Adds to `data`
    (totals, per suite `k`, per `group` when given); each failure carries `extra` ({case id: fields}). `sdir`: a
    kept suite's folder ($TAK_SUITE_DIR)."""
    data["suites"].setdefault(k, {"total": 0, "passed": 0})
    data["suites"][k]["total"] += len(base)
    data["total"] += len(base)
    if group:
        data.setdefault("groups", {}).setdefault(group, [0, 0])[1] += len(base)
    got: dict[str, dict] = {}
    ends: dict[str, dict] = {}
    for r in kept.run_all(ws, [c for c in kept.cases(cfg, copy) if c["check"] == "split" or c["id"] in base], copy,
                     sandbox.env(ws, "target", sdir), ends=ends):
        got |= r
    known = not_built_ids(cfg, base)
    unrun = _stopped(ws, base, got, ends, data, k, group, log, known)
    left: dict[int, list[str]] = defaultdict(list)
    for i, src in base.items():
        if i in unrun:                  # its command stopped before it: one failure of that command, not of each case
            continue
        t = got.get(i, {"stdout": "", "exit_code": "missing", "stderr": "the case did not run"})
        if kept.passes(src["check"], src, t):
            data["passed"] += 1
            data["suites"][k]["passed"] += 1
            if group:
                data["groups"][group][0] += 1
        elif i in known and answers.no_run(t, shell=True, more=kept.NO_RUN_TOO):
            left[known[i]].append(i)    # its test file is not built: counted, not passed, sent to no one
        else:
            exp = {"stdout": octets.show(src["stdout"]), **({"stderr": octets.show(src["stderr_n"])}
                                                            if "stderr_n" in src else {})}
            act = {"stdout": octets.show(t["stdout"]), "stderr": octets.show(t.get("stderr", ""))}
            lc = _logctx(log)
            cut, act, rec = answers.cut_outputs(ws, lc["kind"], f"{lc['prefix']}:{k}:{i}", exp, act, cmd=src["cmd"],
                                                round=lc["round"], unit=lc["unit"])
            data["failures"].append({"suite": k, "id": i, "cmd": src["cmd"], "files": src["files"],
                                     "check": src["check"], **({"group": group} if group else {}),
                                     "src_h": kept.answer_sha(src["check"], src),        # the answer (recheck.py)
                                     **((extra or {}).get(i) or {}),
                                     "expected": {"stdout": cut["stdout"], "exit_code": src["exit_code"],
                                                  **({"stderr": cut["stderr"]} if "stderr" in cut else {})},
                                     "actual": {"stdout": act["stdout"], "exit_code": t["exit_code"],
                                                "stderr": act["stderr"]},
                                     **({"log": rec["id"]} if rec and rec.get("id") else {})})
    entries = cfg.get(NOT_BUILT) or []
    for e, ids in sorted(left.items()):
        en = entries[e]
        data.setdefault(NOT_BUILT, []).append({"suite": k, "entry": e, "why": str(en.get("why", "")).strip(),
                                               "files": list(en.get("files") or []), "ids": ids,
                                               **({"group": group} if group else {})})


def not_built_section(ws: Workspace) -> list[str]:
    """REPORT.md: the kept suites' cases whose test files the target build leaves out, read from the round the run
    delivers (else the last one), one line per `not_built` entry. They are in the totals above, as not passed."""
    r = leftout.round_of(ws, keptbook.kdir(ws))
    data = read_json(results_path(ws, r), default={}) if r is not None else {}
    rows = data.get(NOT_BUILT) or []
    if not rows:
        return []
    seen: dict[tuple, dict] = {}
    for x in rows:                     # a mixed build runs a suite once per group: one line per entry still
        y = seen.setdefault((x["suite"], x["entry"]), {**x, "ids": []})
        y["ids"] += x["ids"]
    out = ["## Kept-suite cases not built", "",
           (f"Round {r} counted these cases of the kept source test suites as not passed: their test files use what "
            "the old code hides from its users, so the suite's target build leaves them out (target.json "
            f"`{NOT_BUILT}`); no fixer was sent them."), ""]
    out += [f"- `{x['suite']}` ({len(x['ids'])} cases, e.g. {', '.join(x['ids'][:3])}"
            + (f"; files {', '.join(x['files'][:5])}" if x.get("files") else "") + f"): {one_line(x['why'], 300)}"
            for x in seen.values()]
    return out + [""]


def summary(ws: Workspace, n: int) -> dict:
    d = read_json(results_path(ws, n), default={})
    st = d.get("stopped") or []
    return {"total": d.get("total", 0), "passed": d.get("passed", 0), "build_errors": len(d.get("build_errors", [])),
            "stopped": len(st), "not_run": sum(len(x["not_run"]) for x in st),
            NOT_BUILT: sum(len(x["ids"]) for x in d.get(NOT_BUILT) or [])}


def failures(ws: Workspace, n: int, router: Router | None = None) -> list[dict]:
    p = results_path(ws, n)
    if not p.exists():
        raise TakError(f"no kept-suite results for round {n}")
    unit = export_unit(ws) if kept_caller_kinds(ws) else None   # it links the export layer (cJSON: no libcjson.a)
    return fail_items(ws, read_json(p), "kept", build_unit=unit, router=router)


def _build_words(ws: Workspace, key: str, b: dict) -> dict:
    """Describe a kept-suite build failure with its output, command files, and owning builder for failure routing."""
    out = {"reason": f"the suite's build failed (exit {b.get('exit_code')}): {b.get('tail', '')}"}
    if (m := writers.measure_of(ws, key)) is not None:
        out |= {"suite_files": m["files"], "writer": m["unit"]}
        out["reason"] += (f" (errors in the suite's own test files that name what the old code hides from its users, "
                          f"members the layer does not give, are fixed in the suite's target build by {m['unit']}: "
                          f"it leaves those test files out, names their cases in target.json's `{NOT_BUILT}`, and "
                          "the rest runs)")       # a few test files using hidden members stopped the whole build; not measured
    return out


def fail_items(ws: Workspace, data: dict, prefix: str, build_unit: str | None = None,
               router: Router | None = None) -> list[dict]:
    """Failures of a target-side run, routed: a build error by the names it quotes (or to `build_unit`), a case by
    its command, files and output."""
    if router is None:
        router = Router(ws, moduletree.tree(ws))
    items = []
    for b in data.get("build_errors", []):
        key = f"{prefix}:{b['suite']}:build"
        text = " ".join(quoted_names(b["tail"])) or b["tail"]
        cands = [{"unit": build_unit, "score": 1.0}] if build_unit else router.build(b["tail"], key, rank_text=text)
        items.append({"key": key, "kind": f"{prefix}_build", **b, **_build_words(ws, key, b), "candidates": cands})
    stops: dict[str, dict] = {}             # a split command that did not run all its cases: one failure;
    for s in data.get("stopped") or []:     # a mixed build runs it once per group of cases: one failure still
        key = f"{prefix}:{s['suite']}:{s['case']}"
        if key in stops:
            stops[key]["not_run"] += len(s["not_run"])
            continue
        text = " ".join(quoted_names(s["tail"])) or s["tail"]
        stops[key] = {"key": key, "kind": f"{prefix}_{STOPPED}", **{x: v for x, v in s.items() if x != "not_run"},
                      "not_run": len(s["not_run"]), "examples": s["not_run"][:STOPPED_SHOWN],
                      "reason": stopped_why(s, prefix), "candidates": router.build(s["tail"], key, rank_text=text)}
    items += stops.values()
    for f in data.get("failures", []):
        key = f"{prefix}:{f['suite']}:{f['id']}"
        text = " ".join([f["cmd"], *f["files"], str(f["expected"]["stdout"])[:500], f["actual"].get("stderr", "")])
        items.append({"key": key, "kind": prefix, **f, "candidates": router.rank(text, key=key)})
    return items
