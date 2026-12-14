"""Judging: a judge's score of a case that cannot be compared letter by letter, each case's final status, and the
failing cases as items of a round. The judge is an agent the fix loop's owner starts (tak/phases/common/brief_master.py)."""

from __future__ import annotations

import json
from pathlib import Path

from tak.boundary.exportlayer import export_unit
from tak.core import logs
from tak.core.util import TakError, now, read_json, round_numbers, slug, write_json
from tak.run.ws import Workspace
from tak.source import moduletree
from tak.testing.acceptance import run, secretenv
from tak.testing.acceptance.base import (
    acc_dir,
    cases_dir,
    cfg,
    expected_path,
    load_cases,
    results_path,
)
from tak.units.plan import build_units
from tak.units.route import Router


# ---------------------------------------------------------------- judging
def judge_dir(ws: Workspace, r: int) -> Path:
    return acc_dir(ws) / f"round_{r}" / "judge"


def verdict_path(ws: Workspace, r: int, cid: str) -> Path:
    return judge_dir(ws, r) / f"{slug(cid)}.json"


def carry(ws: Workspace, r: int) -> list[str]:
    """Round r just ran: a case that waits for a judge and whose output is the very one a judge scored in an earlier
    round (the same hash) keeps that score, so the same output is never judged twice. The newest earlier round that
    has one wins. The cases that kept a score."""
    res = read_json(results_path(ws, r), default={}).get("cases", {})
    earlier = [n for n in reversed(round_numbers(acc_dir(ws), "results")) if n != r]
    kept = []
    for cid, x in sorted(res.items()):
        if x.get("status") != "needs_judge" or verdict_path(ws, r, cid).exists():
            continue
        for k in earlier:
            if v := output_verdict(ws, k, cid, x.get("out_hash")):
                write_json(verdict_path(ws, r, cid), {**v, "cached_from": k})
                kept.append(cid)
                break
    return kept


def verdict(ws: Workspace, r: int, cid: str, score: float, reason: str) -> dict:
    res = read_json(results_path(ws, r), default={}).get("cases", {})
    if res.get(cid, {}).get("status") != "needs_judge":
        raise TakError(f"case {cid} does not wait for a judge in round {r}")
    if not 0.0 <= score <= 1.0:
        raise TakError("score must be between 0 and 1")
    if len(reason.strip()) < 10:
        raise TakError("give a reason (what matches, what is missing or wrong)")
    rec = {"case": cid, "round": r, "score": score, "reason": secretenv.redact(reason.strip(), secretenv.values(ws)),
           "at": now()}
    write_json(verdict_path(ws, r, cid), rec)
    return {"ok": True, **rec}


def output_verdict(ws: Workspace, r: int, cid: str, h: str) -> dict | None:
    """A verdict on this very output of the case in round r (the same output hash), or None."""
    x = read_json(results_path(ws, r), default={}).get("cases", {}).get(cid) or {}
    if x.get("out_hash") == h and (vp := verdict_path(ws, r, cid)).exists():
        return read_json(vp)
    return None


def final(ws: Workspace, r: int) -> dict[str, dict]:
    """Round r per case, with llm verdicts applied: pass | fail | not_judged | skipped | flaky | ..."""
    data = read_json(results_path(ws, r), default={"cases": {}})
    th = float(cfg(ws).get("judge_threshold", 0.7))
    out = {}
    for cid, x in data["cases"].items():
        x = dict(x)
        if x["status"] == "needs_judge":
            vp = verdict_path(ws, r, cid)
            if vp.exists():
                v = read_json(vp)
                x.update(status="pass" if v["score"] >= th else "fail", score=v["score"], judge_reason=v["reason"])
                if v["score"] < th:
                    x.update(step=2, reason=f"judge score {v['score']:.2f} < {th}: {v['reason']}")
            else:
                x["status"] = "not_judged"
        out[cid] = x
    return out


def summary(ws: Workspace, r: int) -> dict:
    f = final(ws, r)
    counted = [x for x in f.values() if x["status"] in ("pass", "fail")]
    passed = sum(x["status"] == "pass" for x in counted)
    return {"total": len(counted), "passed": passed, "pass_rate": round(passed / len(counted), 4) if counted else None,
            "skipped": sum(x["status"] == "skipped" for x in f.values()),
            "not_checked": sum(x["status"] not in ("pass", "fail") for x in f.values())}


def failures(ws: Workspace, r: int, router: Router | None = None) -> list[dict]:
    """Failing cases as fix items; routed to the units that own the modules they cover, TF-IDF otherwise."""
    f = final(ws, r)
    cases = {c["id"]: c for c in load_cases(ws)}
    bad = {cid: x for cid, x in f.items() if x["status"] == "fail"}
    if not bad:
        return []
    if router is None:
        router = Router(ws, moduletree.tree(ws))
    tree = router.tree
    units = [u for u in build_units(ws, tree) if u.kind == "impl"]
    items = []
    found: dict[str, str] | None = None     # a function the review found -> its unit: read once, at the first case
    for cid, x in sorted(bad.items()):
        key = f"acc:{cid}"
        out = read_json(acc_dir(ws) / f"round_{r}" / "out" / f"{slug(cid)}.json", default={})
        detail = (f"acceptance case {cid}: {x.get('task', '')}\nwhy it fails (step {x.get('step')}): {x.get('reason', '')}\n"
                  f"case: {cases_dir(ws) / (cid + '.json')}\nsource output: {expected_path(ws, cid)}\n"
                  f"target output: {acc_dir(ws) / f'round_{r}' / 'out' / (slug(cid) + '.json')}\n"
                  f"target stderr: {logs.excerpt(str(out.get('stderr', '')), 1500, where='the target output file')}")
        if x.get("expected"):
            detail += (f"\nexpected: {logs.excerpt(json.dumps(x['expected']), 2000, where='the source output file')}"
                       f"\nactual: {logs.excerpt(json.dumps(x.get('actual')), 2000, where='the target output file')}")
        cands = []
        rev = cases.get(cid, {}).get("review")
        if isinstance(rev, dict) and rev.get("function"):
            detail += (f"\na reviewer found `{rev['function']}` hollow or missing in the target (this case runs the "
                       "input it named): the function's work is not done, fix it there")
        miss = run.unexported(ws, str(out.get("stderr", ""))) if "target_flags" in cases.get(cid, {}) else []
        if miss:
            detail += (f"\nthe target's export layer does not export {', '.join(miss[:20])}: the snippet is the "
                       "program that ran on the old library, unchanged, so export these names")
        if isinstance(rev, dict) and rev.get("function") and not (miss or router.hinted(key)):
            # not at the top: tak.testing.target.review reaches this file through tak.testing.acceptance
            from tak.testing.target import review
            if found is None:
                found = {}
                for fs in review.case_findings(ws, tree).values():
                    for f in fs:
                        found.setdefault(f["function"], f["unit"])
            own = found.get(rev["function"])
            if own in {u.id for u in units}:
                cands.append({"unit": own, "score": 1.0, "review": rev["function"]})
        mem = x.get("step") == "memory"
        if mem:
            detail += (f"\nthe target's run under the memory checker: "
                       f"{acc_dir(ws) / f'round_{r}' / 'out' / (slug(cid) + '.memory.json')}")
        if hint := router.hinted(key):
            cands = hint
        elif miss and (eu := export_unit(ws)):
            cands = [{"unit": eu, "score": 1.0, "exports": miss}]
        else:
            if mem and (eu := export_unit(ws)):  # the layer hands memory to C and turns C's pointers back
                cands.append({"unit": eu, "score": 1.0, "memory": True})
            for m in (x.get("covers") or {}).get("modules", []):
                if m not in tree.nodes:
                    continue
                sub = set(tree.subtree(m))
                for u in units:
                    if u.node in sub and u.id not in {c["unit"] for c in cands}:
                        cands.append({"unit": u.id, "score": 1.0, "covers": m})
            cands = cands[:3] or router.rank(f"{x.get('task', '')} {' '.join((x.get('covers') or {}).get('features', []))} "
                                             f"{x.get('reason', '')}", key=key)
        exp = read_json(expected_path(ws, cid), default=None)        # the answer it was judged against (recheck.py)
        src_h = run.answer_hash(exp) if exp else ""
        items.append({"key": key, "kind": "acceptance", "case": cid, "detail": detail, "candidates": cands,
                      **({"src_h": src_h} if src_h else {}),
                      **({"out_hash": x["out_hash"]} if x.get("out_hash") else {}),
                      **({"blocked": x["blocked"]} if x.get("blocked") else {})})
    return items
