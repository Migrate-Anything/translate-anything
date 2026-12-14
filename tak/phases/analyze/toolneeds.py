"""The tools a run needs on this machine, and those it lacks: what each side's commands run, the code generators
the old build runs, CodeWiki, the runners of the kept suites, what a profile suggests, what agents asked for.

The run's own book of installed tools is tak/run/env.py. Who needs which tool is asked here, of the analysis, the
recipes and the docs, which sit above that book.
"""

from __future__ import annotations

from tak.core.util import find_tool
from tak.driver.docs import finished
from tak.phases.analyze import gaps
from tak.run import env
from tak.source import analyze


def _side(ws, side: str) -> list[dict]:
    prof = ws.profile
    if side == "source" and prof.pending:
        return []
    s = prof.side(side)
    return [{"tool": t, "why": f"the {s.lang} side's commands run it"} for t in env.run_tools(ws, side) or []]


def _source(ws) -> list[dict]:
    return _side(ws, "source")


def _hint(ws) -> list[dict]:
    """The profiles' `tools`, while the side's own word is not there yet: worth having (the recipe-writer tries the
    profile's draft with them), not a reason to stop."""
    prof, out = ws.profile, []
    for side in ("source", "target"):
        if (side == "source" and prof.pending) or env.run_tools(ws, side) is not None:
            continue
        s = prof.side(side)
        out += [{"tool": t, "why": f"the {s.lang} profile suggests it for the {side} side (a hint: the recipe may "
                                   "run other tools)"} for t in s.tools]
    return out


def _gen(ws) -> list[dict]:
    if not analyze.base.state(ws).get("approved"):
        return []
    return [{"tool": t, "why": "the old build runs it on files the analysis migrates"}
            for t in gaps.needed_tools(ws)]


def _docs(ws) -> list[dict]:
    if ws.top.config.get("codewiki_bin") or find_tool("codewiki", "TAK_CODEWIKI"):
        return []
    if getattr(ws, "source_docs", None) is not None and finished(ws.source_docs):
        return []                     # the docs are written: the run needs CodeWiki no more
    return [{"tool": "codewiki", "why": "writes the source's docs and module tree (CodeWiki, "
                                        "https://github.com/FSoft-AI4Code/CodeWiki, its main branch)"}]


def _target(ws) -> list[dict]:
    return _side(ws, "target")


def _kept(ws) -> list[dict]:
    if not analyze.base.state(ws).get("approved"):
        return []
    return [{"tool": c, "why": f"runs the {s.get('strategy')} suite {s.get('path')}"}
            for s in analyze.base.suites(ws) if s.get("strategy") in analyze.base.KEPT_STRATEGIES
            for c in s.get("runner") or []]


_FINDERS = {"source": _source, "gen": _gen, "docs": _docs, "target": _target, "kept": _kept, "hint": _hint,
            "wanted": env.wanted}


def needed(ws, groups=env.GROUPS) -> list[dict]:
    """The tools the run needs: [{tool, group, why, found}], one per tool (its first group). What a profile says is a
    hint (with hints off it says nothing); the analysis, the recipes and the agents' asks are the run's own word.
    `found`: on PATH (the book applied), or in the book (it passed its check there). `tak doctor` lists them;
    `missing_tools` keeps those not found."""
    seen, out = set(), []
    for g in groups:
        try:
            items = _FINDERS[g](ws)
        except Exception:  # noqa: BLE001 - a record not there yet (no analysis, no profile) asks for nothing
            items = []
        for it in items:
            if it["tool"] in seen:
                continue
            seen.add(it["tool"])
            out.append({**it, "group": g})
    gone = set(env.absent(ws, [it["tool"] for it in out]))
    return [{**it, "found": it["tool"] not in gone} for it in out]


def missing_tools(ws, groups=env.GROUPS) -> list[dict]:
    """The tools the run needs that are neither on PATH (the book applied) nor in the book: [{tool, group, why}]."""
    return [{k: v for k, v in it.items() if k != "found"} for it in needed(ws, groups) if not it["found"]]
