"""Checks on what the agents wrote: features, each case, coverage of the features, skips, and the keys, logins and
services cases need (needs.json, NEEDS.md)."""

from __future__ import annotations

import re
from pathlib import Path

from tak.boundary.publicapi import SHOWN
from tak.core import checks, evidence, octets
from tak.core.paths import glob_name
from tak.core.util import NotJson, TakError, read_json, run, slug, write_json
from tak.run.modulesjson import split_top
from tak.run.ws import Workspace
from tak.source import moduletree
from tak.source.analyze.base import build_file_globs
from tak.testing import normalize
from tak.testing.acceptance import secretenv
from tak.testing.acceptance.base import (
    API,
    COVERAGE,
    FEATURES,
    FIELDS,
    KINDS,
    NEEDS,
    REPO,
    REVIEW,
    _subtree,
    acc_dir,
    api_boundary,
    api_features,
    api_groups,
    api_notes_path,
    api_units,
    backends,
    backends_without_live_case,
    cfg,
    feature_unit,
    features,
    features_path,
    group_uid,
    groups,
    has_api,
    has_app,
    is_api_feature,
    load_cases,
    mined_dir,
    mining_on,
    module_names,
    modules,
    programs_path,
    programs_problems,
    read_programs,
)
from tak.testing.diff import difftest


def verify_features(ws: Workspace) -> dict:
    probs = []
    data = features(ws)
    data = data if isinstance(data, dict) else {}
    forced = cfg(ws).get("kind", "auto")
    kind = data.get("kind")
    if kind not in KINDS:
        probs.append(f"{features_path(ws)}: \"kind\" must be \"app\", \"library\" or \"both\"")
    elif forced != "auto" and kind != forced:
        probs.append(f"the config sets acceptance.kind={forced}; write \"kind\": \"{forced}\"")
    if has_api(kind):
        if not str(data.get("reason", "")).strip():
            probs.append(f"{kind}: give the \"reason\" (how users call it from their own code"
                         + (", and how they run its program" if kind == "both" else ", not run it") + ")")
        pkg = str(data.get("package") or "").strip()
        if not pkg:
            if mining_on(ws):                 # only mining downstream repos needs the name they import
                probs.append('library: give the "package": the name code that uses it includes or imports (e.g. '
                             '"cJSON", "dateutil")')
        elif not _named_in_source(ws.source, pkg, ws.drafts):
            probs.append(f'library: "package": no file, directory or build file in the source is named "{pkg}"')
        mods, leaves = data.get("modules"), modules(ws)
        names = module_names(ws)
        if not mods or not isinstance(mods, list):
            probs.append(f"library: list the API modules in \"modules\" (the plan's modules: {leaves})")
        elif bad := sorted(set(map(str, mods)) - names):
            probs.append(f"library: unknown modules {bad} (modules of the source tree; the plan's: {leaves})")
        elif off := sorted(set(map(str, mods)) - set(leaves)):
            checks.fail(ws, "acc.module_name", FEATURES, f"library: {off} are not modules the plan's units "
                        f"translate ({leaves}): a case aimed there is routed by its tree node", unit=FEATURES)
        if mods and isinstance(mods, list) and "api_groups" in data and api_groups(data, [str(m) for m in mods]) is None:
            probs.append('library: "api_groups" is a list of lists of the "modules", each module in one group')
        probs += _api_feature_problems(data, names)
        if kind == "library":
            if "backends" in data:
                probs += _backend_problems(data["backends"])
            return ws.write_receipt("tests", FEATURES, not probs,
                                    {"errors": probs, "kind": "library", "features": 0})
    fs = data.get("features")
    if not fs or not isinstance(fs, list):
        probs.append(f"{features_path(ws)} must hold {{\"kind\": \"app\", \"features\": [...]}} with at least one feature")
        fs = []
    seen: set = set()
    for i, f in enumerate(fs):
        if not isinstance(f, dict):
            probs.append(f"features[{i}] is not an object")
            continue
        if is_api_feature(f):                      # checked with the library's part (_api_feature_problems)
            seen.add(f.get("id", ""))
            continue
        fid = f.get("id", "")
        if not fid or slug(fid) != fid:
            probs.append(f"features[{i}]: id '{fid}' must be a slug ([A-Za-z0-9_.-])")
        if fid in seen:
            probs.append(f"duplicate feature id '{fid}'")
        seen.add(fid)
        if not f.get("title"):
            probs.append(f"feature '{fid}': missing title")
        if not f.get("group"):
            probs.append(f"feature '{fid}': missing group")
    probs += _backend_problems(data.get("backends"))
    probs += programs_problems(ws)
    return ws.write_receipt("tests", FEATURES, not probs, {"errors": probs, "kind": kind if kind in KINDS else
                                                                  "app", "features": len(fs),
                                                                  "groups": len({f.get('group') for f in fs if isinstance(f, dict)})})


def _api_feature_problems(data: dict, names: set[str]) -> list[str]:
    """A library lists the behaviours of its API that the docs, the README or the spec name:
    each a feature with "surface": "api" and the module it belongs to; or why there is none."""
    fs = [f for f in data.get("features") or [] if is_api_feature(f)]
    if not fs:
        if str(data.get("api_features_none_reason") or "").strip():
            return []
        return [('library: list the API\'s behaviours the docs, the README and the spec name (each documented '
                 'function and each option or mode of it a user can call), each a feature in "features" with '
                 '"surface": "api", its "module" (one of "modules") and "evidence"; each gets a case. Or say why there '
                 'is none in "api_features_none_reason"')]
    out, seen = [], set()
    for f in fs:
        fid = str(f.get("id") or "")
        if not fid or slug(fid) != fid:
            out.append(f"api feature '{fid}': id must be a slug")
        if fid in seen:
            out.append(f"duplicate feature id '{fid}'")
        seen.add(fid)
        if not f.get("title"):
            out.append(f"api feature '{fid}': missing title")
        if str(f.get("module") or "") not in names:
            out.append(f"api feature '{fid}': \"module\" '{f.get('module')}' is not a module of the source tree")
    return out


def _api_features_left(ws: Workspace, cs: list[dict], uid: str | None = None) -> tuple[list[str], list[str]]:
    """(API features of acc.api units with no case, no no_case_reason and no note; those no acc.api unit writes)."""
    covered = {f for c in cs for f in (c.get("covers") or {}).get("features", [])}
    units = api_units(ws)
    left, unowned = [], []
    for f in api_features(ws):
        if f["id"] in covered or str(f.get("no_case_reason") or "").strip():
            continue
        u = feature_unit(ws, f, units)
        if u is None:
            unowned.append(f["id"])
            continue
        if uid is not None and u != uid:
            continue
        notes = read_json(api_notes_path(ws, u), default={})
        if not (isinstance(notes, dict) and str(notes.get(f["id"]) or "").strip()):
            left.append(f"API feature '{f['id']}' ({f.get('title', '')}) has no case: write one with \"covers\": "
                        f"{{\"features\": [\"{f['id']}\"]}}, or why it cannot be tested in {api_notes_path(ws, u)} as "
                        f"{{\"{f['id']}\": \"<why>\"}}")
    return left, unowned


def _backend_problems(bs) -> list[str]:
    if not isinstance(bs, list):
        return [("features.json: list \"backends\", the kinds of outside service the program can work with "
                "(e.g. an LLM API by key and an LLM CLI by subscription login; Postgres and SQLite), "
                "[] when it uses none")]
    out = []
    for i, b in enumerate(bs):
        if not (isinstance(b, dict) and b.get("id") and slug(str(b["id"])) == b["id"] and b.get("title")):
            out.append(f"backends[{i}]: needs a slug id and a title")
    return out


def validate_case(ws: Workspace, c: dict, tree=None, feats: set | None = None, progs: dict | None = None,
                  bids: set | None = None) -> list[str]:
    cid = c.get("id", "?")
    if c.get("_bad_json"):
        return [f"{cid}: not valid JSON"]
    e = []
    if c.get("_file") and c["_file"] != cid:
        e.append(f"{cid}: id must match the file name ({c['_file']}.json)")
    if slug(str(cid)) != cid:
        e.append(f"{cid}: id must be a slug")
    if "expected" in c:
        e.append(f"{cid}: do not write expected output; tak records it by running the source")
    if not isinstance(c.get("task"), str) or not c["task"].strip():
        e.append(f"{cid}: missing task (what the user does, in one sentence)")
    kind = c.get("kind")
    if kind == "cli":
        progs = read_programs(ws) if progs is None else progs
        if difftest.program_of(c, progs) not in progs:
            e.append(f"{cid}: program '{c.get('program')}' is not in "
                     f"{programs_path(ws) if split_top(ws) else '.tak/difftest/config.json'} programs {sorted(progs)}")
        if not isinstance(c.get("args", []), list) or not all(isinstance(a, str) for a in c.get("args", [])):
            e.append(f"{cid}: args must be a list of strings")
    elif kind == "snippet":
        for k, base in (("source_snippet", acc_dir(ws)), ("target_snippet", ws.target)):
            if k == "target_snippet" and split_top(ws) and not c.get(k):
                continue                     # the target API is written module by module: the wire writes it
            if k == "target_snippet" and "target_flags" in c:
                if not isinstance(c["target_flags"], str):
                    e.append(f"{cid}: target_flags must be a string (the flags that build source_snippet on the "
                             "target's library)")
                elif api_boundary(ws) is None:
                    e.append(f"{cid}: target_flags needs an export layer the snippet links against unchanged (the "
                             "plan has none here): write target_snippet in the target language instead")
                continue                     # the target side is the source snippet itself, on the export layer
            if not isinstance(c.get(k), str) or not (base / c[k]).is_file():
                e.append(f"{cid}: {k} '{c.get(k)}' does not exist (relative to {base})")
    else:
        e.append(f"{cid}: kind must be 'cli' or 'snippet'")
    if "threads" in c and not isinstance(c["threads"], bool):
        e.append(f"{cid}: threads must be true or false (true: the program makes an object in one thread and uses "
                 "and frees it in another)")
    if "fixture" in c and not (isinstance(c["fixture"], str) and (acc_dir(ws) / c["fixture"]).exists()):
        e.append(f"{cid}: fixture '{c.get('fixture')}' does not exist under {acc_dir(ws)}")
    if "files" in c and not (isinstance(c["files"], dict) and not any(octets.bad_input(v) or v is None
                                                                      for v in c["files"].values())):
        e.append(f"{cid}: files must map relative paths to text, or to bytes as {{\"b64\": ...}} or {{\"hex\": ...}}")
    if why := octets.bad_input(c.get("stdin")):
        e.append(f"{cid}: stdin: {why}")
    cov = c.get("covers") or {}
    if not isinstance(cov, dict) or not (cov.get("features") or cov.get("modules")):
        e.append(f"{cid}: covers must name at least one feature or module")
    else:
        names = module_names(ws, tree)
        bad = [m for m in cov.get("modules", []) if m not in names]
        if bad:
            e.append(f"{cid}: unknown modules {bad} (use names from "
                     f"{'modules.json: ' + ', '.join(sorted(names)[:40]) if split_top(ws) else 'module_tree.json'})")
        feats = {f["id"] for f in features(ws).get("features", []) if isinstance(f, dict)} if feats is None else feats
        bad = [f for f in cov.get("features", []) if f not in feats]
        if bad:
            e.append(f"{cid}: unknown features {bad} (see features.json)")
        bids = {b["id"] for b in backends(ws)} if bids is None else bids
        bad = [b for b in cov.get("backends", []) if b not in bids]
        if bad:
            e.append(f"{cid}: unknown backends {bad} (see \"backends\" in features.json)")
    needs = c.get("needs") or {}
    if not isinstance(needs, dict) or not all(isinstance(x, str) for x in needs.get("env", [])) or \
            not all(isinstance(x, dict) and x.get("name") and x.get("cmd") for x in needs.get("checks", [])):
        e.append(f"{cid}: needs must be {{\"env\": [names], \"checks\": [{{name, cmd}}]}}")
    for s in c.get("services") or []:
        if not (isinstance(s, dict) and s.get("env") and re.match(r"^https?://", str(s.get("upstream", "")))):
            e.append(f"{cid}: each service needs env and an http(s) upstream")
    j = c.get("judge") or {}
    if j.get("mode") not in ("exact", "llm"):
        e.append(f"{cid}: judge.mode must be 'exact' or 'llm'")
    if j.get("mode") == "llm" and not j.get("intent"):
        e.append(f"{cid}: an llm-judged case needs judge.intent (what a good output must show)")
    if not set(j.get("compare", [])) <= set(FIELDS):
        e.append(f"{cid}: judge.compare must be among {FIELDS}")
    e += normalize.rule_problems(j.get("normalize"), cid)
    # a path in the case's folder, as difftest's
    e += difftest.expect_files_problems({"expect_files": j.get("expect_files")}, f"{cid}: judge")
    return e


def verify_unit(ws: Workspace, uid: str) -> dict:
    """Receipt for an acceptance builder unit: its cases are valid; app groups cover each feature."""
    if uid == FEATURES:
        return verify_features(ws)
    if uid == COVERAGE:
        return verify_coverage(ws)
    if uid == NEEDS:
        return verify_needs(ws)
    tree = None if split_top(ws) else moduletree.tree(ws)
    progs = read_programs(ws)
    bids = {b["id"] for b in backends(ws)}
    mine = [c for c in load_cases(ws) if c.get("unit") == uid]
    probs = [p for c in mine for p in validate_case(ws, c, tree, progs=progs, bids=bids)]
    if uid.startswith(REPO):
        # not at the top: tak.testing.acceptance.mining imports this file
        from tak.testing.acceptance import mining
        probs += mining.repo_problems(ws, uid, mine)
    elif uid.startswith(API):
        probs += _api_unit_problems(ws, uid, mine, tree)
    elif uid.startswith(REVIEW):
        probs += review_case_problems(ws, uid, mine)
    else:
        g = next((fs for name, fs in groups(ws).items() if group_uid(name) == uid), None)
        if g is None:
            probs.append(f"unknown acceptance unit {uid}")
        else:
            covered = {f for c in mine for f in (c.get("covers") or {}).get("features", [])}
            probs += [f"feature '{f['id']}' has no case and no no_case_reason in features.json"
                      for f in g if f["id"] not in covered and not f.get("no_case_reason")]
    if mine and not probs:            # its answers on the cases recorded already (tak/testing/acceptance/run.py)
        # not at the top: tak.testing.acceptance.run imports this file
        from tak.testing.acceptance import run
        probs += run.settle(ws, mine, uid, verify=True)[1]
    return ws.write_receipt("tests", uid, not probs, {"errors": probs, "cases": len(mine)})


def review_case_problems(ws: Workspace, uid: str, mine: list[dict]) -> list[str]:
    """An `acc.review.<unit>` unit: each finding of the review on the unit that names an input has a case that
    runs its input, or the reason it has none in notes/<unit>.json. A case says which finding it comes from in
    `review: {"function": "<file>::<name>"}`, and cites in `from` lines of the source that hold the function's name
    (the same check as a downstream repo's cases)."""
    # not at the top: tak.testing.target.review reaches this file through tak.testing.acceptance
    from tak.testing.target import review
    fs = review.case_findings(ws).get(uid)
    if fs is None:
        return [f"unknown acceptance unit {uid}"]
    by_fn = {f["function"]: f for f in fs}
    probs, got = [], set()
    for c in mine:
        r = c.get("review")
        fn = r.get("function") if isinstance(r, dict) else None
        if fn not in by_fn:
            probs.append(f"{c['id']}: give \"review\": {{\"function\": \"<file>::<name>\"}} naming one of "
                         f"{', '.join(sorted(by_fn)[:8])}")
            continue
        got.add(fn)
        name = fn.partition("::")[2].rpartition("::")[2].rpartition(".")[2]
        refs = c.get("from")
        if not (isinstance(refs, list) and refs and all(isinstance(x, str) for x in refs)):
            probs.append(f"{c['id']}: give \"from\": [\"<file>:<line>\", ...], the lines of the source where "
                         f"`{name}` is defined or called on the path the input takes")
        else:
            probs += [f"{c['id']}: `from`: {p}" for x in refs if (p := evidence.problem(ws, x, root=ws.source,
                                                                                         contains=[name]))][:5]
    notes = read_json(api_notes_path(ws, uid), default={})
    notes = notes if isinstance(notes, dict) else {}
    probs += [f"{fn}: no case with \"review\": {{\"function\": \"{fn}\"}}: write one that runs this input: "
              f"{f['input']!r}, or why it cannot be run in {api_notes_path(ws, uid)} as {{\"{fn}\": \"<why>\"}}"
              for fn, f in by_fn.items() if fn not in got and len(str(notes.get(fn) or "").strip()) < 20]
    return probs


def _api_unit_problems(ws: Workspace, uid: str, mine: list[dict], tree) -> list[str]:
    """An acc.api unit: each module it aims at has a case (a case on a parent counts for its leaves) or a reason
    in its notes file; each case whose target side is the source snippet itself builds on the target, but for the
    names the export layer does not export yet (the fix rounds add them)."""
    aim = api_units(ws).get(uid)
    if aim is None:
        return [f"unknown acceptance unit {uid}"]
    got = {leaf for c in mine for m in (c.get("covers") or {}).get("modules", []) if m in module_names(ws, tree)
           for leaf in _subtree(ws, m, tree)} | {m for c in mine for m in (c.get("covers") or {}).get("modules", [])}
    notes = read_json(api_notes_path(ws, uid), default={})
    notes = notes if isinstance(notes, dict) else {}
    probs = [checks.fail(ws, "acc.api_cover", m, f"module '{m}' has no case: write one (a snippet with \"covers\": "
                         f"{{\"modules\": [\"{m}\"]}}), or the reason it has none in {api_notes_path(ws, uid)} as "
                         f"{{\"{m}\": \"<why>\"}}", unit=uid)
             for m in aim if m not in got and not str(notes.get(m) or "").strip()]
    probs += _api_features_left(ws, mine, uid)[0]
    _thread_advice(ws, uid, mine, notes)
    probs += _call_problems(ws, uid, notes)
    if any("target_flags" in c for c in mine):
        # not at the top: tak.testing.acceptance.run imports this file
        from tak.testing.acceptance import run as accrun
        probs += accrun.target_link_problems(ws, [c for c in mine if isinstance(c.get("target_flags"), str)])
    return probs


THREADS_NOTE = "#threads"


def _thread_advice(ws: Workspace, uid: str, mine: list[dict], notes: dict) -> None:
    """Where the old API is kept through an export layer, each acc.api unit has a case marked "threads" (an object
    made in one thread, used and freed in another, as on the old library) or the reason it has none in its notes.
    Each marked case starts a thread (the boundary's thread_start, in its source file). Advice only (lint
    acc.threads): what it finds goes in the receipt, never fails it."""
    b = api_boundary(ws)
    if b is None or not b.thread_start:
        return
    marked = [c for c in mine if c.get("threads") is True]
    for c in marked:
        f = acc_dir(ws) / str(c.get("source_snippet") or "")
        if f.is_file() and not re.search(b.thread_start, f.read_text(errors="replace")):
            checks.fail(ws, "acc.threads", c["id"], f"{c['id']}: marked \"threads\" but its source snippet starts no "
                        f"thread (nothing matches `{b.thread_start}`)", unit=uid)
    if not marked and not str(notes.get(THREADS_NOTE) or "").strip():
        checks.fail(ws, "acc.threads", uid, "no two-thread case: write one case with \"threads\": true (make an "
                    "object of these modules in one thread, then use and free it in another, printing what it reads), "
                    "or, when the repo's docs say its objects must stay in the thread that made them, that reason in "
                    f"{api_notes_path(ws, uid)} as {{\"{THREADS_NOTE}\": \"<why, with the doc>\"}}", unit=uid)


def _call_problems(ws: Workspace, uid: str, notes: dict) -> list[str]:
    """Each name of the public API this unit owns is called by a linked case (any unit's) or a kept suite, or its
    reason is in the unit's notes under the name (tak/testing/acceptance/calls.py)."""
    # not at the top: tak.testing.acceptance.calls imports this file
    from tak.testing.acceptance import calls
    if not calls.active(ws):
        return []
    got = calls.called(ws)
    mine = sorted(n for n, u in calls.owners(ws).items() if u == uid)
    miss = [n for n in mine if not got["names"].get(n) and not str(notes.get(n) or "").strip()]
    if not miss:
        return []
    b = api_boundary(ws)
    own = {c["id"] for c in load_cases(ws) if c.get("unit") == uid}
    errs = {c: e for c, e in got["errors"].items() if c in own}
    return [f"{len(miss)} function{'s' if len(miss) > 1 else ''} of the public API (users call them through the "
            f"export layer) {'are' if len(miss) > 1 else 'is'} called by no case: {miss[:SHOWN]}{' ...' if len(miss) > SHOWN else ''}. Call each from a case linked to the layer "
            "(`target_flags`; one case may call several: set a value, read it back and print it), or write why it "
            f"cannot be called on its own in {api_notes_path(ws, uid)} as {{\"<name>\": \"<why>\"}}. tak reads the "
            f"calls from each case's object file (`{b.snippet_compile}`, then `{b.link_undefined}`): a name in a "
            "comment or a string does not count"
            + (". These cases of yours did not compile, so their calls were not read: "
               + "; ".join(f"{c}: {e[:300]}" for c, e in sorted(errs.items())[:5]) if errs else "")]


def verify_coverage(ws: Workspace) -> dict:
    """Every case is valid; app: every feature has a case or a reason; library: coverage table (not a failure)."""
    probs, details = coverage_problems(ws)
    return ws.write_receipt("tests", COVERAGE, not probs, {"errors": probs, **details})


def coverage_problems(ws: Workspace) -> tuple[list[str], dict]:
    """What verify_coverage checks, without a receipt (the repair brief reads it while the unit runs)."""
    tree = None if split_top(ws) else moduletree.tree(ws)
    progs = read_programs(ws)
    bids = {b["id"] for b in backends(ws)}
    cs = load_cases(ws)
    probs = [p for c in cs for p in validate_case(ws, c, tree, progs=progs, bids=bids)]
    ids = [c["id"] for c in cs]
    probs += [f"duplicate case id {i}" for i in sorted({i for i in ids if ids.count(i) > 1})]
    details: dict = {"cases": len(cs)}
    kind = features(ws).get("kind")
    if has_api(kind):
        cov = coverage(ws)
        details["uncovered_modules"] = sorted(m for m, v in cov.items() if not v)
        details["backends_without_live_case"] = backends_without_live_case(ws, cs)
        left, unowned = _api_features_left(ws, cs)
        probs += left
        if unowned:
            details["api_features_without_unit"] = unowned
        details["api_features"] = len(api_features(ws))
    if has_app(kind) or kind not in KINDS:
        covered = {f for c in cs for f in (c.get("covers") or {}).get("features", [])}
        probs += [f"feature '{f['id']}' has no case and no no_case_reason"
                  for f in features(ws).get("features", []) if f["id"] not in covered and not f.get("no_case_reason")
                  and not is_api_feature(f)]
        probs += _backend_problems(features(ws).get("backends"))
        probs += [f"backend '{b}' has no live case: write at least one end-to-end case on it with "
                  "`covers.backends` and its `needs` (keys, a login check) or `services`; needing a key or a login "
                  "is not a no_case_reason" for b in backends_without_live_case(ws, cs)]
    return probs, details


def coverage(ws: Workspace) -> dict[str, list[str]]:
    """Library: module -> ids of valid cases aimed at it (a case on a parent counts for its leaves)."""
    tree = None if split_top(ws) else moduletree.tree(ws)
    names = module_names(ws, tree)
    mods = features(ws).get("modules") or modules(ws)
    out: dict[str, list[str]] = {m: [] for m in mods}
    for c in load_cases(ws):
        for m in (c.get("covers") or {}).get("modules", []):
            if m in names:
                for leaf in _subtree(ws, m, tree):
                    if leaf in out:
                        out[leaf].append(c["id"])
    write_json(acc_dir(ws) / "coverage.json", out)
    return out


# ---------------------------------------------------------------- skips + needs
def skips(ws: Workspace) -> dict:
    return read_json(acc_dir(ws) / "skips.json", default={"cases": {}, "features": {}, "modules": {}})


def skip(ws: Workspace, what: str, reason: str) -> dict:
    """what: all | unmet | mining | <case id> | <feature id> | <module>."""
    if not reason.strip():
        raise TakError("a skip needs --reason")
    s = skips(ws)
    if what in ("all", "mining"):
        s[what] = reason
        added = [what]
    elif what == "unmet":
        added = sorted({c for n in unmet(ws).values() for c in n["cases"]})
        for c in added:
            s["cases"][c] = reason
    else:
        cids = {c["id"] for c in load_cases(ws)}
        fids = {f["id"] for f in features(ws).get("features", [])}
        kind = "cases" if what in cids else "features" if what in fids else "modules" if what in module_names(ws) \
            else None
        if not kind:
            raise TakError(f"'{what}' is not a case, feature or module (or all | unmet | mining)")
        s[kind][what] = reason
        added = [what]
    write_json(acc_dir(ws) / "skips.json", s)
    return {"ok": True, "skipped": added, "reason": reason}


def skip_reason(ws: Workspace, c: dict, s: dict | None = None) -> str | None:
    s = s or skips(ws)
    if s.get("all"):
        return s["all"]
    if c["id"] in s["cases"]:
        return s["cases"][c["id"]]
    cov = c.get("covers") or {}
    for f in cov.get("features", []):
        if f in s["features"]:
            return s["features"][f]
    for m in cov.get("modules", []):
        if m in s["modules"]:
            return s["modules"][m]
    return None


def unmet(ws: Workspace) -> dict[str, dict]:
    """need -> {kind, detail, cases, features}: what non-skipped cases need and this machine lacks."""
    s = skips(ws)
    out: dict[str, dict] = {}
    checked: dict[str, tuple[bool, str]] = {}
    for c in load_cases(ws):
        if skip_reason(ws, c, s):
            continue
        needs = c.get("needs") or {}
        missing = []
        for k in needs.get("env", []):
            if not secretenv.lookup(ws, k):
                missing.append((f"env:{k}", "env", f"set {k} in {secretenv.path(ws)} (or the environment)"))
        for chk in needs.get("checks", []):
            if chk["cmd"] not in checked:
                try:
                    r = run(chk["cmd"], shell=True, timeout=60)
                    checked[chk["cmd"]] = (r.returncode == 0, (r.stdout + r.stderr)[-300:])
                except Exception as e:  # noqa: BLE001
                    checked[chk["cmd"]] = (False, str(e))
            ok, tail = checked[chk["cmd"]]
            if not ok:
                missing.append((f"check:{chk['name']}", "check", f"`{chk['cmd']}` failed: {tail.strip()}"))
        for key, kind, detail in missing:
            n = out.setdefault(key, {"kind": kind, "detail": detail, "cases": [], "features": []})
            n["cases"].append(c["id"])
            n["features"] = sorted(set(n["features"]) | set((c.get("covers") or {}).get("features", [])))
    return out


def waiting_for_human(ws: Workspace) -> bool:
    """The tests phase stops for a human: needs not met, or mining downstream repos failed (and neither skipped)."""
    s = skips(ws)
    if s.get("all"):
        return False
    mining = read_json(mined_dir(ws) / "status.json", default={})
    return bool(unmet(ws)) or (bool(mining) and not mining.get("ok") and not s.get("mining") and mining_on(ws))


def need_index(ws: Workspace) -> dict[str, dict]:
    """need key -> {cases, services {env: upstream}, env {name: case default}} over every case that has needs."""
    out: dict[str, dict] = {}
    for c in load_cases(ws):
        n = c.get("needs") or {}
        keys = [f"env:{k}" for k in n.get("env", [])] + [f"check:{x['name']}" for x in n.get("checks", [])
                                                          if isinstance(x, dict) and x.get("name")]
        for key in keys:
            d = out.setdefault(key, {"cases": [], "services": {}, "env": {}, "checks": {}})
            d["cases"].append(c["id"])
            d["services"].update({s["env"]: s["upstream"] for s in c.get("services") or [] if isinstance(s, dict) and s.get("env")})
            d["env"].update({k: v for k, v in (c.get("env") or {}).items() if k not in d["env"]})
            d["checks"].update({x["name"]: x["cmd"] for x in n.get("checks", []) if isinstance(x, dict) and x.get("name")})
    return out


def needs_guide_path(ws: Workspace) -> Path:
    return acc_dir(ws) / "needs.json"


def needs_guide(ws: Workspace) -> dict:
    """The how-to of the needs, by need; {} when there is none, or the file is no JSON or no object: NEEDS.md is then
    written without its steps, and the check (needs_problems) says what is wrong with the file."""
    try:
        g = read_json(needs_guide_path(ws), default={})
    except NotJson:
        return {}
    return g if isinstance(g, dict) else {}


def verify_needs(ws: Workspace) -> dict:
    """Receipt for `acc.needs`: every need has a how-to; an env need lists its key and its cases' service URLs."""
    probs = needs_problems(ws)
    return ws.write_receipt("tests", NEEDS, not probs, {"errors": probs, "needs": len(need_index(ws))})


def needs_problems(ws: Workspace) -> list[str]:
    try:        # said here, not left to the checks' runner: `tak next` runs this check itself (next/measuring.py)
        read_json(needs_guide_path(ws), default={})
    except NotJson as e:
        return [str(e)]
    g = needs_guide(ws)
    probs = []
    for key, d in sorted(need_index(ws).items()):
        e = g.get(key)
        if not isinstance(e, dict) or not e.get("title") or not e.get("steps") or not isinstance(e.get("steps"), list):
            probs.append(f"{key}: write an entry with a title and the steps a human follows to meet it")
            continue
        if key.startswith("env:"):
            names = {x.get("name") for x in e.get("settings") or [] if isinstance(x, dict)}
            if miss := sorted(({key[4:]} | set(d["services"])) - names):
                probs.append(f"{key}: settings must list {miss} (with what each means; a service URL's default "
                             f"is the case's upstream)")
    return probs


def _need_md(ws: Workspace, key: str, n: dict, idx: dict, guide: dict) -> list[str]:
    sec = secretenv.path(ws)
    e = guide.get(key) if isinstance(guide.get(key), dict) else {}
    d = idx.get(key, {"services": {}, "env": {}, "checks": {}})
    out = [f"## {e.get('title') or key}", "", f"Need `{key}`." + (f" {e['why']}" if e.get("why") else ""), ""]
    if key.startswith("env:"):
        sets = [x for x in e.get("settings") or [] if isinstance(x, dict) and x.get("name")]
        if not sets:          # no guide: what tak itself knows from the cases
            sets = [{"name": key[4:], "required": True}] + \
                   [{"name": k, "default": v, "meaning": "base URL of the service"} for k, v in d["services"].items()]
        req = [x for x in sets if x.get("required")]
        opt = [x for x in sets if not x.get("required")]
        also = [x["name"] for x in req if x["name"] != key[4:]]
        out += [f"**Is `{key[4:]}` alone enough?** " +
                (f"No: also set {', '.join(f'`{a}`' for a in also)}." if also else
                 "Yes, if the defaults below fit your key. Change them when your key is for another endpoint, "
                 "provider or model." if opt else "Yes."), "",
                (f"Put these lines in `{sec}` (lines that start with `#` keep the default; remove the `#` to set "
                "your own value):"), "", "```"]
        for x in req:
            out += ([f"# {x['meaning']}"] if x.get("meaning") else []) + [f"{x['name']}=<your value>"]
        for x in opt:
            out += ([f"# {x['meaning']}"] if x.get("meaning") else []) + [f"# {x['name']}={x.get('default', '')}"]
        out += ["```", ""]
    steps = [str(s) for s in e.get("steps") or []] or [n["detail"]]
    out += ["Steps:", ""] + [f"{i}. {s}" for i, s in enumerate(steps, 1)] + [""]
    if key.startswith("check:"):
        out += [f"tak checks it with `{d['checks'].get(key[6:], '?')}`. Last result: {n['detail']}", ""]
    return out + [f"- cases ({len(n['cases'])}): " + ", ".join(f"`{c}`" for c in n["cases"][:30])
                  + (" ..." if len(n["cases"]) > 30 else ""),
                  f"- features: {', '.join(n['features']) or '—'}", ""]


def write_needs_md(ws: Workspace, need: dict[str, dict], mining_error: str = "") -> Path:
    p = acc_dir(ws) / "NEEDS.md"
    lines = ["# Acceptance tests: needs not met", "",
             "Some acceptance cases need a key, a login or a service this machine lacks. For each need below, either:",
             (f"- fill it: follow its steps (add the lines to `{secretenv.path(ws)}`, or log in), then re-run. "
             "The file is never committed or printed, and agents cannot read it. Any setting you put there "
             "beats the case's own default (e.g. your endpoint or model); or"),
             (f"- skip it: `tak acceptance skip <case|feature|unmet|all> --reason \"...\" --ws {ws.root}`. "
             "Skipped cases are reported as \"not checked\", never as passed."), ""]
    if mining_error:
        lines += ["## Mining downstream repos", "", mining_error, "",
                  (f"Fix it and run `tak acceptance mine --ws {ws.root}`, or "
                  f"`tak acceptance skip mining --reason \"...\" --ws {ws.root}`: then the library's API cases are "
                  "written from the source repo itself (its headers, docs and examples), as with "
                  "the default `acceptance.mining=false`."), ""]
    idx, guide = need_index(ws), needs_guide(ws)
    for key, n in sorted(need.items()):
        lines += _need_md(ws, key, n, idx, guide)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("\n".join(lines))
    return p


def _named_in_source(src: Path, name: str, drafts: Path | None = None) -> bool:
    """A file or directory of the source has this name (any extension), or a top-level build file names it. `drafts`:
    the run's drafted profiles; their build files count like the kit's."""
    globs = build_file_globs(drafts)
    low = name.lower()
    for p in src.rglob("*"):
        if ".git" in p.parts:
            continue
        if p.stem.lower() == low or p.name.lower() == low:
            return True
    for f in sorted(src.iterdir()):
        if glob_name(f.name, globs) and f.is_file() and re.search(rf"(?i)\b{re.escape(name)}\b", f.read_text(errors="replace")):
            return True
    return False
