"""The code files of a side, and the target's production code: which files they are, and what a scan finds in them.

Read by the checks of a unit's files (tak/phases/build/verify.py), the design's and the
target profile's checks, the symbols table and the run log's counts. Nothing here knows a language: the extensions,
the test globs and the folders to skip are the profile's, the forbidden patterns' exceptions the caller's.
"""
from __future__ import annotations

import os
import re
from pathlib import Path

from tak.core import lexical
from tak.core.paths import glob_disk, glob_path
from tak.run.ws import Workspace


def code_files(root, side, skip: list[str], top_dirs: tuple = (".git",), any_dirs: tuple = ()) -> list:
    """Code files of one side (by extension), minus the `skip` globs, the `top_dirs` (VCS, build output) and the
    folders named `any_dirs` at any depth (installed packages: node_modules)."""
    out_ = set(glob_disk(root, [g.lstrip("/") for g in skip]))
    files = []
    for dp, dns, fns in os.walk(root):
        rel = Path(dp).relative_to(root).parts
        dns[:] = sorted(d for d in dns if d not in any_dirs and not (not rel and d in top_dirs))
        files += [Path(dp) / f for f in fns if any(f.endswith(e) for e in side.exts)]
    return sorted(f for f in files if f.is_file() and f not in out_)


def target_top_dirs(prof) -> tuple:
    """The target's folders that hold no code to check: at the root (VCS, the build folder), at any depth."""
    return (".git", prof.out_dir), tuple(prof.skip_dirs)


def production_files(ws: Workspace) -> list:
    """Target code files outside tests and the build dir."""
    prof = ws.profile.target
    return code_files(ws.target, prof, prof.test_globs, *target_top_dirs(prof))


def scan_markers(ws: Workspace, literals: list[str] = (), regexes: dict | None = None,
                 code_only: bool = True, allowed_in: list[str] = ()) -> dict[str, int]:
    """Count literal markers and named regexes in production target code (`code_only`: comments skipped;
    `allowed_in`: globs of the files where the regexes are not counted, as the run allows forbidden patterns:
    tak/boundary/design.py forbidden_allowed_in)."""
    counts = {**{m: 0 for m in literals}, **{n: 0 for n in regexes or {}}}
    for f in production_files(ws):
        skip_rx = any(glob_path(f.relative_to(ws.target).as_posix(), g) for g in allowed_in)
        txt = f.read_text(errors="replace")
        if code_only:
            txt = lexical.strip(txt, ws.profile.target)
        for m in literals:
            counts[m] += txt.count(m)
        for n, rx in {} if skip_rx else (regexes or {}).items():
            counts[n] += len(re.findall(rx, txt))
    return counts


STUB_TAG = "tak: todo"          # the comment every scaffold's stub body ends with (the profiles' prompts/scaffold.md)


def tagged_stubs(text: str, markers) -> int:
    """The stub bodies of a scaffold still in a file's text: the lines that hold a stub marker of the target and the
    scaffold's own tag. The marker alone can be code of the repo (an abstract method raises the same error); with
    the tag it is a body the scaffold wrote and nobody replaced."""
    if STUB_TAG not in text:
        return 0
    return sum(1 for line in text.splitlines() if STUB_TAG in line and any(m in line for m in markers))
