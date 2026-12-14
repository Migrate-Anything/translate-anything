"""The machine's list of tak runs (~/.tak/workspaces.json, or $TAK_REGISTRY read when this file loads): each
workspace with its source repo. The guard (hooks/guard.py, which reads the file itself) lets an agent write only in a
run of the list, and keeps that run's source."""

from __future__ import annotations

import contextlib
import fcntl
import os
from pathlib import Path

from tak.core.util import read_json, write_json
from tak.run import trust
from tak.run.ws import Workspace

REGISTRY = Path(os.environ.get("TAK_REGISTRY", Path.home() / ".tak" / "workspaces.json"))


def register(ws: Workspace) -> None:
    """Register the workspace-to-source mapping for the guard and remove entries for deleted workspaces.
    The read, the change and the write are one step under a lock of the whole machine (`<registry>.lock`): two runs
    that register at the same second would each read the old list, and the one that wrote last would drop the other's
    name (runs started together lost 2 names of 10 that way); the guard then denies every Write and Edit inside the
    run that lost its name, and no longer keeps its source."""
    lock = REGISTRY.with_name(REGISTRY.name + ".lock")
    lock.parent.mkdir(parents=True, exist_ok=True)
    with open(lock, "a") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        try:
            try:
                reg = read_json(REGISTRY, default={})
            except Exception:  # noqa: BLE001
                reg = {}
            if not isinstance(reg, dict):
                reg = {}
            reg = {w: s for w, s in reg.items() if (Path(w) / ".tak" / "state.json").is_file()}
            reg[str(ws.root)] = ws.state["source"]
            write_json(REGISTRY, reg)
        finally:
            fcntl.flock(fh, fcntl.LOCK_UN)


def ensure_registered(ws: Workspace) -> bool:
    """The run's name is in the guard's list, or it is written again (True) with a line of the warnings ledger
    (`guard.registry_lost`): a name lost from the list leaves no other trace than the guard's denials in an agent's
    log. Asked by `tak next` and before an agent starts. Never fails the command that asks: a list that cannot be read
    or written is left as it is."""
    top = ws.top
    try:
        reg = read_json(REGISTRY, default={})
        if isinstance(reg, dict) and str(top.root) in reg:
            return False
        register(top)
    except Exception:  # noqa: BLE001
        return False
    # the name is back in the list: a ledger that cannot be written changes nothing of that, and the command that
    # asks must not fail
    with contextlib.suppress(Exception):
        trust.record(top, top.state.get("phase", ""), "registry",
                     [f"{top.root} was missing from {REGISTRY}: the guard denied its agents' writes"],
                     next="written again", kind="guard.registry_lost")
    return True
