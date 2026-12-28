"""The brief of a unit of the skeleton."""

from __future__ import annotations

from tak.boundary import layout
from tak.phases.common.briefing import (
    _common,
    _layer_mode,
    _pair_prompt,
    _paths,
    _unit,
    _writes_target,
)
from tak.source.tree import ROOT


def _scaffold_unit(ws, tree, uid, _r) -> str:
    """One unit's scaffold: its owned files as compilable stubs, or its wiring."""
    u = _unit(ws, tree, uid)
    s = [f"# Scaffold unit `{uid}` ({u.kind}) for node `{u.node}`\n",
         _common(ws, rules=_writes_target(ws, u.owned_files), layer=_layer_mode(ws, uid, u.owned_files))]
    s.append(_paths("Read", [ws.plan_md(ROOT), ws.plan_md(u.node), ws.contract_md(u.node) if ws.contract_md(u.node).exists() else "",
                             ws.plan_json(u.node)]))
    s.append(_paths("Files you own (create ALL of them)", u.owned_files))
    layout.offer(ws, u.owned_files)
    if u.kind == "impl":
        s.append("\nCreate each owned file as a COMPILABLE STUB: every item of the contract with the exact public\n"
                 "signature, the imports the signatures need, bodies replaced by the pair's stub marker. No logic, "
                 "no tests.\n")
    else:
        kids = tree.get(u.node).children
        s.append(f"\nCreate the integration files wiring this node's children ({', '.join(kids) or 'none'}) and own files:\n"
                 "module declarations, re-exports, package manifests. Read children's sidecars for their locations.\n")
    s.append(f"To try a build, use `tak build --unit {uid} --ws {ws.root}`, never the toolchain's own build command "
             "(files of other units may not be there yet). "
             f"Finish: `tak verify scaffold {uid} --ws {ws.root}` must print \"ok\": true.\n")
    _pair_prompt(ws, "scaffold")
    return "".join(s)


