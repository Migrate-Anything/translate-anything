"""Scale: a synthetic 1.5k-leaf tree with a long dependency chain stays fast and bounded."""

import json
import time

from tak.core.util import write_json
from tak.source.tree import ModuleTree
from tak.units.plan import build_units, topo


def test_large_tree_units_and_batching(ws):
    groups, per = 30, 50
    tree, graph = {}, {}
    prev = None
    for g in range(groups):
        kids = {}
        for i in range(per):
            name = f"G{g}_M{i}"
            cid = f"src/g{g}/m{i}.c::f{i}"
            kids[name] = {"components": [cid], "children": {}}
            graph[cid] = {"relative_path": cid.split("::")[0], "source_code": "x" * 400,
                          "depends_on": json.dumps([prev] if prev else [])}
            prev = cid                                  # one long chain across the whole repo
        tree[f"G{g}"] = {"components": [], "children": kids}
    sd = ws.source_docs
    write_json(sd / "module_tree.json", tree)
    for f in (sd / "temp" / "dependency_graphs").glob("*.json"):
        f.unlink()
    write_json(sd / "temp" / "dependency_graphs" / "big.json", graph)
    t = ModuleTree(sd)
    write_json(ws.plan_json("ROOT"), {"node": "ROOT", "integration_files": ["Cargo.toml"]})
    for g in range(groups):
        write_json(ws.plan_json(f"G{g}"), {"node": f"G{g}", "target_module": f"g{g}",
                                           "integration_files": [f"g{g}/mod.rs"]})
        for i in range(per):
            n = f"G{g}_M{i}"
            write_json(ws.plan_json(n), {"node": n, "target_module": f"g{g}/m{i}.rs", "owned_files": [f"g{g}/m{i}.rs"]})
    t0 = time.time()
    us = topo(build_units(ws, t))
    assert len(us) == groups * per + groups + 1
    pos = {u.id: k for k, u in enumerate(us)}
    assert all(pos[d] < pos[u.id] for u in us for d in u.deps)
    assert time.time() - t0 < 20

    # the driver batches into bounded workflows
    for n in ["ROOT", *[f"G{g}" for g in range(groups)], *[f"G{g}_M{i}" for g in range(groups) for i in range(per)]]:
        ws.write_receipt("plan", n, True, {})
    for u in us:
        ws.write_receipt("scaffold", u.id, True, {})
    ws.write_receipt("scaffold", "gate", True, {})
    ws.state["phase"] = "implement"
    ws.save()
    from tak.phases.machine import next_action
    ws._state = None
    a = next_action(ws)
    assert a["action"] == "workflow" and a["units"] == ws.config["max_units_per_workflow"]
    assert "more units queued" in a["why"]
