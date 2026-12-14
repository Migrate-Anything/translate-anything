"""The kept suites' book: which test suites of the source a run keeps (the analysis's answer), each one's id, units
and folder under .tak/kept/, and which have a baseline that passed on the source.

The suites themselves are built and run by tak/testing/kept.py. What is here is read long before a suite runs, by
the old build's readers (the link surface, the struct layouts, the callers from outside): the paths and the
analysis's list, nothing that runs a command.
"""

from __future__ import annotations

from pathlib import Path

from tak.core.util import TakError, slug
from tak.run import modulesjson
from tak.run.ws import Workspace
from tak.source.analyze import base

PREFIX = "kept."


TARGET = ".target"


STRATEGIES = ("keep", "both")


def kdir(ws: Workspace) -> Path:
    return ws.top.tak / "kept"


def suites(ws: Workspace) -> list[dict]:
    """The analysis' suites run as they are against the target (none in a module: the module's part of a kept suite
    runs in its mixed build, from the top's config and baseline)."""
    if ws.module or not base.resolved(ws):
        return []
    return [s for s in base.suites(ws) if s.get("strategy") in STRATEGIES]


def split_repo(ws: Workspace) -> bool:
    return len(modulesjson.modules(ws.top).get("modules", [])) > 1


def sid(suite: dict | str) -> str:
    """The suite's id: its path as a slug; the repo's root (`""`, `./`) is `root`."""
    p = str(suite["path"] if isinstance(suite, dict) else suite).rstrip("/")
    return "root" if p in ("", ".") else slug(p)


def uid_of(suite: dict) -> str:
    return PREFIX + sid(suite)


def unit_ids(ws: Workspace) -> list[str]:
    return [uid_of(s) for s in suites(ws)]


def target_uid(s: dict) -> str:
    return uid_of(s) + TARGET


def suite_of_uid(ws: Workspace, uid: str) -> dict:
    for s in suites(ws):
        if uid in (uid_of(s), target_uid(s)):
            return s
    raise TakError(f"no kept suite for unit {uid} (suites: {unit_ids(ws)})")


def suite_dir(ws: Workspace, s: dict) -> Path:
    """A kept suite's folder: its config, baseline and the copies it builds in."""
    return kdir(ws) / sid(s)


def config_path(ws: Workspace, s: dict) -> Path:
    return suite_dir(ws, s) / "config.json"


def target_path(ws: Workspace, s: dict) -> Path:
    return suite_dir(ws, s) / "target.json"


def baseline_path(ws: Workspace, s: dict) -> Path:
    return suite_dir(ws, s) / "baseline.json"


def baseline_uid(s: dict) -> str:
    return uid_of(s) + ".baseline"


def baselined(ws: Workspace) -> list[dict]:
    """Suites whose baseline passed on the source (at the repo level: a module's mixed build and the final wire
    run their cases)."""
    top = ws.top
    return [s for s in suites(top) if top.is_done("tests", baseline_uid(s))]
