"""The packages the target's code uses from outside the repo: what the recipe's `packages` command lists.

One form for every package system, read by a reader named in the recipe (tak/run/recipe.py). The checks of the
packages a run chose (tak/phases/build/verify.py, the spike: tak/source/depspike.py), the delivery, the generated crates
and the report ask here; nothing here knows the dependency decisions of a run (tak/source/deps.py).
"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

from tak.core.util import run
from tak.profiles.readernames import PACKAGE_READERS
from tak.run import recipe
from tak.run.ws import Workspace


def norm_name(n: str) -> str:
    """A package name of the target side, as two of them are compared. Never compared with a name of the source
    side: those go through tak/source/depscan.py norm_pkg, which also folds `.` (a `.` is part of a target name:
    npm's `lodash.merge`, a Go module path)."""
    return n.replace("_", "-").lower()


# ---------------------------------------------------------------- the target's packages
# What the target's code depends on from outside the repo is what the recipe's `packages` command lists
# (tak/run/recipe.py), in one form for every package system:
#   {"packages": [{"name", "version"?, "file"?, "direct"?, "source"?, "note"?}]}
# `file`: the file of the target that names it; `direct` (default true): the code's own manifest names it; false:
# only pinned, installed or vendored (a lockfile's entry, a vendor folder); `note`: a line said instead of the name.
# The repo's own packages (a path or workspace member) are left out. `cmd` runs in the folder to read; a reader the
# kit ships for a package system sits beside its target profile (profiles/targets/<t>/packages/), named in the
# profile's [target.packages]; `files` (the manifest's name first, then the lockfile's) are the files it reads.
def package_cmd(ws: Workspace) -> dict:
    """The run's `packages` command: the frozen target recipe's (a recipe without one: the packages are not
    measured); before the recipe is frozen, the profile's draft."""
    t = ws.profile.target
    if recipe.path(ws, "target").is_file():
        return t.packages if isinstance(t.packages, dict) else {}
    return recipe.package_draft(t)


def common_packages(obj) -> list[dict] | None:
    """The common form, as tak reads it (None: not that form)."""
    rows = obj.get("packages") if isinstance(obj, dict) else obj if isinstance(obj, list) else None
    if not isinstance(rows, list):
        return None
    out = []
    for x in rows:
        if isinstance(x, str) and x.strip():
            x = {"name": x}
        if not isinstance(x, dict) or not isinstance(x.get("name"), str) or not x["name"].strip():
            continue
        e = {"name": x["name"].strip(), "direct": x.get("direct", True) is not False}
        for k in ("version", "file", "source", "note"):
            if isinstance(x.get(k), str) and x[k].strip():
                e[k] = x[k].strip()
        out.append(e)
    return out


def list_packages(ws: Workspace, root: Path, cmd: dict | None = None) -> tuple[list[dict] | None, str]:
    """(the packages the `packages` command lists for the code under `root`; None when it does not run, and why)."""
    cmd = package_cmd(ws) if cmd is None else cmd
    if not cmd:
        return None, "the target's recipe has no `packages` command (which packages the code uses is not measured)"
    if not root.is_dir():
        return [], ""
    reader = cmd.get("reader") or "json"
    out = err = ""
    if cmd.get("cmd"):
        try:
            r = run(cmd["cmd"], cwd=root, shell=True, timeout=600, env=ws.profile.target.run_env or None)
        except (subprocess.SubprocessError, OSError) as e:
            return None, f"`{cmd['cmd']}` did not run: {e}"
        if r.returncode != 0:
            return None, f"`{cmd['cmd']}` failed (exit {r.returncode}): {(r.stderr or r.stdout)[-800:]}"
        out, err = r.stdout, r.stderr
    if isinstance(reader, dict) and isinstance(reader.get("cmd"), str):
        got, why = recipe.run_reader(reader["cmd"], out, err, cwd=root)
        if got is None:
            return None, why
    elif reader == "json":
        try:
            got = json.loads(out)
        except ValueError as e:
            return None, f"`{cmd.get('cmd')}` printed no JSON ({e}): {out[:300]!r}"
    else:
        return None, f"no packages reader `{reader}` (tak has {', '.join(PACKAGE_READERS)}, or {{\"cmd\"}})"
    rows = common_packages(got)
    if rows is None:
        return None, f'the packages reader printed no {{"packages": [...]}}: {str(got)[:300]}'
    return rows, ""


def describe(e: dict) -> str:
    """One package as a line of a check or REPORT.md."""
    where = e.get("file") or "the target"
    if e.get("note"):
        return f"{where} {e['note']}"
    if e.get("direct", True):
        return f"{where} depends on `{e['name']}`"
    return (f"{where} pins `{e['name']}`" + (f" {e['version']}" if e.get("version") else "")
            + (f" from {e['source']}" if e.get("source") else ""))


def foreign_packages(ws: Workspace, root: Path) -> list[str] | None:
    """Every package from outside the workspace under `root` (a std_only run allows none), one line each; None when
    the `packages` command does not run (not measured: `list_packages` says why)."""
    got, _ = list_packages(ws, root)
    return None if got is None else [describe(e) for e in got]
