"""The analysis's modules.json, read: the modules of a split repo, the edges between them, their order, and the file
endings the analysis gave each language.

The analysis writes the file (tak/source/analyze/split_finish.py); the workspace reads it to know the run's
languages, and so do the books of the target's files, which sit under the analysis: the readers are here. (`ws` is
a workspace; the class is not imported: the workspace imports this file.)
"""

from __future__ import annotations

from pathlib import Path

from tak.core.util import read_json

NO_EXT = "(no extension)"                # the language key of every file with no extension (not its name)


BINARY = "(binary)"                      # the language key of every binary file (images, fonts, archives)


def modules_path(ws) -> Path:
    return ws.top.tak / "analyze" / "modules.json"


def modules(ws) -> dict:
    return read_json(modules_path(ws), default={"modules": [], "edges": [], "order": []})


def split_top(ws) -> bool:
    """The top of a repo split into modules: no CodeWiki docs here; the modules are modules.json's ids."""
    return not ws.module and len(modules(ws).get("modules", [])) > 1
