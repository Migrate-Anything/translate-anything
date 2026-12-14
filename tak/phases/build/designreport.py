"""The boundary-designer's answer as REPORT.md says it (tak/boundary/design.py is the answer and its check): how big
the layer is next to the code it calls, what checked the way callers reach each module, the line of each module in
"How far to trust this delivery", and a way that needs a package a std_only run allows none of (Contracts)."""

from __future__ import annotations

import re
from pathlib import PurePosixPath

from tak.boundary import design
from tak.core import lexical
from tak.core.util import read_json
from tak.run.codefiles import production_files
from tak.run.ws import ModuleWorkspace, Workspace
from tak.source import moduletree
from tak.testing.target import review


def _words(ws: Workspace, f: str) -> int:
    """The words of one target-repo file's code (comments out, by the profile of the language its ending says: the
    layer may be in the callers' language; raw text when none is known)."""

    p = ws.target / f
    if not p.is_file():
        return 0
    text = p.read_text(errors="replace")
    side = next((x for x in (ws.profile.target, *ws.profile.sides) if PurePosixPath(f).suffix in (x.exts or [])), None)
    if side is not None and side.lexical:
        text = lexical.uncomment(text, side.lexical)
    return len(re.findall(r"\w+", text))


def layer_size(ws: Workspace) -> dict:
    """How big the layer is next to the code it calls: {"files", "words"} of the layer files
    there now, and "code_words" of the target's other code files. A plain count, the same in every language; no
    threshold: REPORT shows it, the layer review judges (tak/testing/target/review.py)."""
    layer = [f for f in design.layer_files(ws) if (ws.target / f).is_file()]
    if not layer:
        return {}
    core = [x for f in production_files(ws) if (x := f.relative_to(ws.target).as_posix()) not in set(layer)]
    return {"files": len(layer), "words": sum(_words(ws, f) for f in layer),
            "code_words": sum(_words(ws, f) for f in core)}


def _layer_line(w: Workspace) -> str:
    """REPORT: the layer's size and what the layer review said (items forwarding, items doing work)."""
    try:
        n = layer_size(w)
    except Exception:  # noqa: BLE001  (a module not built yet, no profile)
        return ""
    if not n:
        return ""
    out = f"; layer: {n['files']} files, {n['words']:,} words, against {n['code_words']:,} words of translated code"
    got = {"forwards": 0, "works": 0}
    try:
        bs = review.layer_batches(w, moduletree.tree(w))
    except Exception:  # noqa: BLE001
        bs = []
    for b in bs:
        for k, v in ((w.receipt(review.PHASE, b["id"]) or {}).get("counts") or {}).items():
            if k in got:
                got[k] += v
    if any(got.values()):
        out += f" (review: {got['forwards']} items forward, {got['works']} do work the new code should)"
    elif bs:
        out += " (not reviewed)"
    return out


def checked(top: Workspace, m: str) -> str:
    """What checked the way callers reach module m (`root`: the repo): the kept suites' last round (a repo of one
    module), the mixed build's cases through the layer, "not checked" with why, or only the agents' own commands. The
    same words for every language: a boundary card adds checks of its own, it is not what this line counts."""
    if m == "root":
        h = ((top.state.get("testfix") or {}).get("history") or [{}])[-1]
        return (f"kept suites {h['kept_passed']}/{h['kept_total']} cases pass" if h.get("kept_total")
                else "only the agents' own commands: the layer is not tested by a kept suite")
    mw = ModuleWorkspace(top, m)
    if not mw.state_path.exists():
        return "not built yet"
    st = mw.state.get("integrate") or {}
    h = (st.get("history") or [{}])[-1]
    return (f"not checked ({st['unchecked']}): the mixed build's patch is set aside" if st.get("unchecked")
            else f"mixed build {h['passed']}/{h['total']} cases pass (round {h['round']})" if h.get("total")
            else "only the agents' own commands: no case of the old tests runs through the layer")


def report_lines(top: Workspace) -> list[str]:
    """REPORT.md, "How far to trust this delivery": one line per module (or the repo) whose callers still in the old
    language reach the new code: the way of each group, and what checked it: the mixed build's rounds (the kept
    suites' cases through the layer, passed of all), the kept suites' last round (a repo of one module), or nothing
    ("the layer is not tested"). A module done after one whose mixed build was not checked says so: its callers ran
    through code nobody measured."""
    d = top.tak / "boundary"
    files = sorted(d.glob("*.json")) if d.is_dir() else []
    if not files:
        return []
    out = ["", "How the code still in the old language reaches the new code (the boundary-designer's ways):", ""]
    unchecked: list[str] = []
    done = top.modules_done
    order = {m: i for i, m in enumerate(done)}
    for f in sorted(files, key=lambda f: order.get(f.stem, len(order))):
        m = f.stem
        try:
            gs = read_json(f, default={}).get("groups") or []
        except (OSError, ValueError):
            gs = []
        ways = "; ".join(f"`{g.get('way')}` for {len(g.get('callers') or [])} caller"
                         f"{'s' if len(g.get('callers') or []) != 1 else ''}" for g in gs if isinstance(g, dict))
        how = checked(top, m)
        if m == "root":
            how += _layer_line(top)
        else:
            st = ModuleWorkspace(top, m).state.get("integrate") or {}
            if unchecked and m in order:
                how += f"; built after {', '.join(unchecked)}, whose mixed build was not checked"
            if st.get("unchecked"):
                unchecked.append(m)
            how += _layer_line(ModuleWorkspace(top, m))
        out.append(f"- {'the repo' if m == 'root' else f'module `{m}`'}: {ways or 'no way said'}; {how}.")
    return out


def contract_lines(top: Workspace) -> list[str]:
    """REPORT.md's Contracts: a way chosen that needs a package a std_only run allows none of (the errors
    `boundary.std_only` of each boundary unit's receipt, left when the answer was taken after its tries)."""
    d = top.tak / "boundary"
    out = []
    for f in sorted(d.glob("*.json")) if d.is_dir() else []:
        w = top if f.stem == "root" else ModuleWorkspace(top, f.stem)
        for x in (w.receipt(design.PHASE, f.stem) or {}).get("errors") or []:
            if str(x).startswith("[boundary.std_only] "):
                out.append(f"- boundary `{f.stem}`: {str(x).split('] ', 1)[-1][:300]}")
    return out
