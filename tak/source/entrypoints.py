"""The entries of the source's programs, as facts: the code files in which the source language's parser finds a
program's entry, and the files the profile's `entry_hints` name. Read by the acceptance cases (is the repo an app?)
and by the callers from outside (a program's main is never called)."""

from __future__ import annotations

import re

from tak.core import syntax
from tak.run.modulesjson import split_top
from tak.run.ws import Workspace
from tak.source import analyze, moduletree
from tak.source.depscan import glob_files
from tak.source.tree import component_file


# ---------------------------------------------------------------- kind
def entry_points(ws: Workspace) -> list[str]:
    """Facts only: the code files that hold a program's entry, as the source language's parser finds it (the
    profile's `@main`: what an entry is called is each language's own, C's `main`, C#'s `Main`), and the files the
    profile's `entry_hints` name (script entries in a manifest, `__main__.py`, ...)."""
    out = _mains(ws)
    for h in ws.profile.source.entry_hints:
        for p in glob_files(ws.source, h["glob"], ws.profile.source.skip_dirs):
            rel = str(p.relative_to(ws.source))
            if not h.get("regex"):
                out.append(rel)
            elif re.search(h["regex"], p.read_text(errors="replace")):
                out.append(f"{rel}: {h.get('label', 'programs')}")
    return out


def _mains(ws: Workspace) -> list[str]:
    """`<file>::main` for each code file in which the source language's parser finds a program's entry (@main).
    The code files are the docs' (the files of their components), or the files to migrate at the top of a split
    repo, which has no docs. A component's own name is not asked: what a language calls its entry is in its
    profile."""
    s = ws.profile.source
    lang = syntax.of(s.lang, s.syntax)
    if not lang.ok:
        return []
    files = analyze.base.files_with(ws, "migrate") if split_top(ws) else \
        sorted({component_file(c) for n in moduletree.tree(ws).nodes.values() for c in n.components})
    return [f"{f}::main" for f in files
            if (ws.source / f).is_file() and syntax.read_file(lang, ws.source / f, f).mains]
