"""The module of a failure of the final check (tak/phases/modules/wire.py): each failure is given its module where a fact
or its text says one (`place`). A place to start reading for the agent that owns the fix loop (tak/phases/common/master.py),
not a rule of who fixes what.
"""

from __future__ import annotations

import re
from pathlib import Path

from tak.core.paths import under
from tak.run import modulesjson
from tak.run.ws import Workspace
from tak.units.plannames import package


def _dirs(top: Workspace) -> dict[str, str]:
    """Each done module -> its package folder in the target (ROOT's plan: `package`; draft: the module's id)."""
    return {m: package(top, m)["dir"] for m in top.modules_done}


def module_of_file(top: Workspace, rel: str) -> str | None:
    """The module whose package folder holds a file of the target (a path relative to the target)."""
    r = rel.replace("\\", "/").removeprefix("./")
    hit = [m for m, d in _dirs(top).items() if under(r, d)]
    return max(hit, key=lambda m: len(_dirs(top)[m])) if hit else None


def _package_of(top: Workspace, item: dict) -> str | None:
    """A fact: a test's package, named by the first part of its path (a runner's `package/binary`, its folder or
    name as the target's build folds it), or the one module whose files hold every error of a build."""
    mods = top.modules_done
    fold = top.profile.target.fold
    norm = {fold(k): m for m in mods for k in (m, package(top, m)["name"], package(top, m)["dir"])}
    if item.get("path") and (m := fold(item["path"].split("/")[0])) in norm:
        return norm[m]
    if item.get("path") and (m := module_of_file(top, item["path"])):
        return m
    if item.get("files"):
        owners = {module_of_file(top, f) for f in item["files"]}
        if len(owners) == 1 and None not in owners:
            return owners.pop()
    return None


def place(top: Workspace, item: dict) -> dict:
    """The failure with its module: a fact's ("placed_by": "fact"), or the text's draft ("placed_by": "draft",
    "unsure": "text" | "none")."""
    item = {k: v for k, v in item.items() if k not in ("unsure", "draft", "placed_by")}
    if m := item.get("module") or _package_of(top, item):
        return item | {"module": m, "placed_by": "fact"}
    d = _owner(top, item)
    return item | {"module": d, "draft": d, "unsure": "text" if d else "none", "placed_by": "draft"}


def _owner(top: Workspace, item: dict) -> str | None:
    """The draft: the one module whose folder a failure's text names: its crate folder in the target
    (`curl/src/...`) or a folder of its source files (`ext/curl/...`)."""
    mods = top.modules_done
    text = str(item.get("detail", ""))
    dirs = {m["id"]: {str(Path(f).parent) + "/" for f in m.get("paths") or [] if "/" in f}
            for m in modulesjson.modules(top).get("modules", [])}
    def names(d: str) -> bool:                # a whole folder name: "main/" is not in "domain/x"
        return re.search(r"(?<![\w.-])" + re.escape(d), text) is not None
    pkg = _dirs(top)
    named = [m for m in mods if names(f"{pkg.get(m, m)}/") or any(names(d) for d in dirs.get(m, ()))]
    return named[0] if len(named) == 1 else None
