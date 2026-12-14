"""The module tree of a run: CodeWiki's tree of the source (tak/source/tree.py), with the facade nodes of the frozen
dependency decisions (tak/source/deps.py tree_extra), and only the files the analysis says to migrate."""

from __future__ import annotations

from tak.run.ws import Workspace
from tak.source import deps
from tak.source.analyze import base
from tak.source.tree import ModuleTree


def tree(ws: Workspace) -> ModuleTree:
    """Source module tree plus the synthetic dependency-facade nodes from the frozen lock."""
    return ModuleTree(ws.source_docs, extra=deps.tree_extra(ws), migrate=set(base.files_with(ws, "migrate")))
