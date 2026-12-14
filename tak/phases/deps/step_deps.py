"""The deps step of `tak next`: the list of third-party packages, a decision for each, the decisions checked together,
the review and the freeze."""

from __future__ import annotations

from tak.core.util import now
from tak.phases.common.send import _errors, _job, _out, _send, _settle
from tak.phases.deps import depsmd
from tak.phases.deps import kinds as K
from tak.run import trust
from tak.source import deps


def _deps_list(ws):
    """The rules' draft of the third-party packages, then the dep-lister's full list (every package of the draft
    answered, the ones the rules missed added with their lines), checked; then tak writes the final list. Asked even
    when the draft is empty: a package no rule reads (a library only a build file names) is missed silently."""
    if not deps.draft_path(ws).exists():
        return _job(ws, "deps scan", "draft the third-party packages the source uses and what it uses from them")
    if act := _send(ws, "deps", [deps.LIST_UID], K.LIST,
                    "check the draft of third-party packages: answer each one, add the ones the rules missed"):
        return act
    if not ws.is_done("deps", deps.LIST_UID):
        # out of tries: the list is taken when finalize (its reader) reads it; else the rules' draft alone
        if trust.settle(ws, "deps", deps.LIST_UID, lambda: deps.finalize(ws),
                        draft=lambda: deps.finalize(ws, draft_only=True),
                        next="the final list is made from the lister's answer as it is, or from the draft alone"):
            return None                      # finalize wrote inventory.json
        errs = (ws.receipt("deps", deps.LIST_UID) or {}).get("errors", [])
        return {"action": "stop", "why": f"neither the list of third-party packages nor the rules' draft can be "
                                         f"read: {errs[:5]}",
                "fix": f"fix {deps.list_path(ws)} by hand, run `tak verify deps list --ws {ws.root}`, then go on"}
    r = deps.finalize(ws)
    if r["added"] or r["not_packages"] or r["dropped"]:
        ws.note(f"third-party packages: {len(r['added'])} added by the lister {r['added'][:5]}, "
                f"{len(r['not_packages'])} not packages, {len(r['dropped'])} dropped at listing")
    return None


def _deps(ws):
    if deps.lock_path(ws).exists():
        ws.set_phase("plan")
        return None
    if not deps.inventory_path(ws).exists() and (act := _deps_list(ws)):
        return act
    pk = deps.packages(ws)
    if not pk:
        depsmd.freeze(ws)
        ws.note("no third-party packages: dependency phase skipped")
        ws.set_phase("plan")
        return None
    if deps.env_info(ws) is None:
        return _job(ws, "deps env", "install the source's packages in a scratch env (for probes)")
    ids = [deps.uid(n) for n in pk]
    # one settle for the packages' units and the one that makes their versions agree, which goes out after them
    if act := _settle(ws, "deps", ids + [deps.CONSOLIDATE], K.KINDS,
                      "verify dependency decisions whose agents did not report a receipt") \
            or _out(ws, "deps", ids, K.DEP,
                    lambda p: f"resolve {len(p)} third-party packages: strategy, packages, spike, probes"):
        return act
    failed = [n for n in pk if ws.is_failed("deps", deps.uid(n))]
    for n in failed:
        deps.write_fallback(ws, n)
        trust.record(ws, "deps", deps.uid(n), _errors(ws, "deps", deps.uid(n), "no valid decision"),
                     next="the package falls back to a hand rewrite", action="draft", kind="deps.hand_rewrite")
    if act := _out(ws, "deps", [deps.CONSOLIDATE], K.CONSOLIDATE,
                   "unify package versions, async runtime and framework conventions"):
        return act
    if not ws.is_done("deps", deps.CONSOLIDATE):
        trust.record(ws, "deps", deps.CONSOLIDATE, _errors(ws, "deps", deps.CONSOLIDATE, "not verified"),
                     next="the packages' versions are not made to agree; they may clash",
                     kind="deps.versions_not_agreed")
    if not ws.config.get("yolo") and not deps.state(ws).get("approved"):
        if not deps.state(ws).get("review_at"):
            deps.state(ws)["review_at"] = now()      # the run log counts the review wait
            ws.save()
        return depsmd.review(ws)
    depsmd.freeze(ws)
    ws.set_phase("plan")
