"""Lines of code of the source and the target, counted by tokei: the run log's measure of a run's size
(tak/cli/report/runlog.py `build`, and `tak init`, which counts the source once)."""

from __future__ import annotations

import json
import shutil
import subprocess
from collections import defaultdict
from pathlib import Path

from tak.core.paths import glob_disk
from tak.core.util import now
from tak.run.codefiles import code_files, target_top_dirs
from tak.run.ws import Workspace
from tak.source import analyze
from tak.source.repo import submodules, under_submodule

# the roles of the source's files its line count holds: the project's code the run moves or wires to (not its
# tests, copies of other projects, generated code, code never built, data, build scripts); in jsonnet's analysis
# 104 files of third_party/ were `unbuilt`, and counting them made its count 65,218 lines for 38,867 of these
LOC_IN = ("migrate", "boundary", "interface")


def loc(ws: Workspace, side: str) -> dict | None:
    """Code lines (tokei) of the source or target: files with the side's extensions, minus tests and
    the profile's `loc_exclude` globs, and minus the source's git submodules (dependencies checked out in it,
    tak/source/repo.py: on the disk this count walks, no code of the repo). None if tokei is missing.
    Once the source's analysis is verified, its roles decide for each file they cover: a file of the `LOC_IN`
    roles is in, any other is out, whatever the profile's globs say (the analysis is a checked judgment of this
    repo, the globs a guess for every repo); the globs still leave out the files no role covers (files git does not
    track, a build folder on the disk)."""
    tokei = shutil.which("tokei")
    if not tokei:
        return None
    s = ws.profile.side(side)
    root = ws.source if side == "source" else ws.target
    top, anywhere = ((".git",), ()) if side == "source" else target_top_dirs(ws.profile.target)
    subs = submodules(root) if side == "source" else []
    roles = analyze.base.resolved(ws) if side == "source" else {}
    if roles:
        globbed = set(glob_disk(root, [g.lstrip("/") for g in s.loc_exclude]))
        files = [f for f in code_files(root, s, [], top, anywhere)
                 if ((e := roles.get(f.relative_to(root).as_posix())) and e["role"] in LOC_IN)
                 or (not e and f not in globbed)]
    else:
        files = code_files(root, s, [*(s.tests if side == "source" else s.test_globs), *s.loc_exclude], top, anywhere)
    keep = {f.resolve() for f in files if not under_submodule(f.relative_to(root).as_posix(), subs)}
    r = subprocess.run([tokei, str(root), "--output", "json"], capture_output=True, text=True, check=False)
    if r.returncode != 0:
        return {"error": r.stderr.strip()[-300:]}
    by_lang, files = defaultdict(lambda: {"code": 0, "comments": 0, "blanks": 0, "files": 0}), 0
    for lang, d in json.loads(r.stdout).items():
        for rep in (d.get("reports") or []) if lang != "Total" else []:
            f = Path(rep["name"])
            if (f if f.is_absolute() else root / f).resolve() not in keep:
                continue
            files += 1
            row = by_lang[lang]
            row["files"] += 1
            for k in ("code", "comments", "blanks"):
                row[k] += rep["stats"].get(k, 0)
    ver = subprocess.run([tokei, "--version"], capture_output=True, text=True, check=False).stdout.split()
    return {"code": sum(v["code"] for v in by_lang.values()), "files": files, "by_lang": dict(by_lang),
            "tool": f"tokei {ver[1] if len(ver) > 1 else '?'}", "at": now()}
