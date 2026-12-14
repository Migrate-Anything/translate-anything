"""Three names the plans give, read with nothing else of the kit: the id of a node's integration unit, the name an
api entry's item is defined under, and where a module's package is in the target repo.

They are apart from tak/units/plan.py so that the files below it can ask them without loading the plans' model:
tak/run/ws.py and tak/source/analyze/resplit.py (a module's package), the `.tak/owners` book (tak/units/ownbook.py).
This file imports tak/core/util.py and tak/source/tree.py, and must import nothing more of the kit (no workspace:
`ws` has no type here), or those files could not import it at their top."""

from __future__ import annotations

import re

from tak.core.util import read_json, slug
from tak.source.tree import ROOT


def int_id(node: str) -> str:
    return f"int.{slug(node)}"


def item_name(target: str) -> str:
    """The name an api entry's target item is defined under: its last word (Type::method -> method)."""
    words = re.findall(r"\w+", target or "")
    return words[-1] if words else ""


def package(ws, module: str | None = None) -> dict:
    """Where a module's package is in the target repo and its name: {"dir": "<folder>", "name": "<name>"} ("dir" with
    no trailing /). ROOT's plan of that module says it ("package"); without it, the draft: the folder and the name are
    the module's id. The mixed build builds and links the package there, by that name (tak/phases/modules/hybrid.py)."""
    top = ws.top
    m = module or ws.module
    if not m:
        return {}
    sc = read_json(top.tak / "modules" / m / "plan" / f"{slug(ROOT)}.json", default={}) or {}
    p = sc.get("package") if isinstance(sc, dict) else None
    d = p.get("dir") if isinstance(p, dict) else None
    n = p.get("name") if isinstance(p, dict) else None
    return {"dir": d.strip().strip("/") if isinstance(d, str) and d.strip().strip("/") else m,
            "name": n.strip() if isinstance(n, str) and n.strip() else m}
