"""What the old build did on this machine, against the analysis's roles: the code it does not compile here
(`unbuilt`, boundary-plan.md 4.5) and the generated code it compiles as it is or makes again (`remade`, from the
files a build of the old code wrote: `old_build_writes`).

.tak/analyze/remade.json   tak: what the old build wrote (old_build_writes; remade_path)
"""

from __future__ import annotations

import posixpath
from collections import defaultdict
from pathlib import Path

from tak.core.util import mtime, read_json, write_json
from tak.run.ws import Workspace
from tak.source.analyze import keptbook
from tak.source.analyze.base import (
    PHASE,
    UID,
    adir,
    embedded_inputs,
    in_repo,
    resolved,
)
from tak.source.repo import repo_files, submodules, under_submodule


# ---------------------------------------------------------------- code not built here (boundary-plan.md 4.5)
def unbuilt_problems(ws: Workspace, res: dict[str, dict] | None = None) -> list[str]:
    """`unbuilt` files the old build does compile on this machine (.tak/link/built.json, after the kept suites'
    baselines; [] before)."""
    res = resolved(ws) if res is None else res
    if (b := built(ws)) is None:
        return []
    wrong = sorted(f for f, e in res.items() if e.get("role") == "unbuilt" and f in b)
    out = [(f"{len(wrong)} `unbuilt` files are compiled by the old build on this machine (an object file built "
           f"from them), so they are code this machine runs; `unbuilt` code is left out of the target: "
           f"{wrong[:25]}{' ...' if len(wrong) > 25 else ''}")] if wrong else []
    groups = defaultdict(list)
    for f, e in res.items():
        if e.get("role") == "boundary":
            groups[str(e.get("group") or posixpath.dirname(f) or "root")].append(f)
    if idle := [f"{k}: {sorted(fs)[:5]}" for k, fs in sorted(groups.items()) if not any(f in b for f in fs)]:
        out.append(f"{len(idle)} groups of `boundary` code have no file the old build compiles on this machine (no "
                   "object file built from one), so their package would build nothing. Files the build does not use "
                   "are `unbuilt` (probes.d with tracing off); files the build turns into code another file "
                   "includes (a generator's input emit_x86.dasc into emit_x86.h, included by emit.c) stay with that file "
                   f"in one `boundary` group: {'; '.join(idle[:10])}")
    return out


def not_built_code(ws: Workspace, res: dict[str, dict] | None = None) -> list[str]:
    """A hint, not an error: code files to migrate the old build does not compile here (a file only another OS
    builds may be `unbuilt`). Headers and files other code includes are never compiled on their own: only the
    files of an ending an object file was built from count."""
    res = resolved(ws) if res is None else res
    if (b := built(ws)) is None:
        return []
    exts = {Path(f).suffix for f in b}
    return sorted(f for f, e in res.items() if e.get("role") == "migrate" and Path(f).suffix in exts and f not in b)


# ---------------------------------------------------------------- generated code the old build uses as it is
HEAD_BYTES = 65536        # a generated file names its input near its top (#line 1 "parse.y", a "generated from" line)


def remade_path(ws: Workspace) -> Path:
    return adir(ws) / "remade.json"


def old_build_writes(ws: Workspace) -> dict | None:
    """What the old build wrote, read from the kept suites' built source copies (after their baselines; None
    before, or with no kept suite). The copy keeps each file's time to the nanosecond (shutil.copytree), so a file
    the build wrote again shows by its time even with the same bytes, and a file with the source's time and size is
    one the build left alone (its bytes are not read: a big repo's copy is not read twice): {"key", "suites": {suite: its source_build}, "rewritten": [tracked files
    the build wrote again], "new": [untracked files in the source's code endings the build wrote: CMake's
    build/src/scanners.c, php's Zend/zend_language_scanner.c]}. Cached on the baselines' receipts; while the
    analysis is open again (its receipt gone, so no kept suite is known) the last reading stands, as built.json
    does for `unbuilt`."""
    top = ws.top
    copies = {keptbook.sid(s): (s, p) for s in keptbook.baselined(top) if (p := keptbook.suite_dir(top, s) / "source").is_dir()}
    if not copies:
        return read_json(remade_path(ws)) if not top.is_done(PHASE, UID) and remade_path(ws).is_file() else None
    rs = [top.receipt_path("tests", keptbook.baseline_uid(s)) for s, _ in copies.values()]
    key = [[str(r), mtime(r)] for r in rs]
    if (old := read_json(remade_path(ws), default={})).get("key") == key:
        return old
    tracked = set(repo_files(top))
    subs = submodules(top.source)            # a submodule's files are in the copy and not tracked: not the build's
    exts = set(top.profile.source.exts)
    rewritten, new = set(), set()
    for _, copy in copies.values():
        for f in tracked:
            a, b = top.source / f, copy / f
            if not a.is_file() or a.is_symlink() or not b.is_file():
                continue
            sa, sb = a.stat(), b.stat()
            if sa.st_mtime_ns != sb.st_mtime_ns or sa.st_size != sb.st_size:    # the copy kept the time: same
                rewritten.add(f)                                                  # time and size is not written
        for p in copy.rglob("*"):
            if p.suffix in exts and p.is_file() and not p.is_symlink() \
                    and (r := str(p.relative_to(copy))) not in tracked and not under_submodule(r, subs):
                new.add(r)
    out = {"key": key, "suites": {k: read_json(keptbook.config_path(top, s), default={}).get("source_build", "")
                                  for k, (s, _) in copies.items()},
           "copies": {k: str(p) for k, (_, p) in copies.items()}, "rewritten": sorted(rewritten), "new": sorted(new)}
    write_json(remade_path(ws), out)
    return out


def _first_stem(name: str) -> str:
    return name.split(".")[0]


def _names_input(ws: Workspace, w: dict, f: str, x: str) -> bool:
    """File f the build wrote (a path in a built copy) names input x near its top (#line 1 "src/parse.y")."""
    for p in w["copies"].values():
        q = Path(p) / f
        if q.is_file():
            return Path(x).name.encode() in q.open("rb").read(HEAD_BYTES)
    return False


def remade(ws: Workspace, res: dict[str, dict] | None = None) -> dict | None:
    """What the old build does with each input file of an outside code generator (the facts' embedded inputs:
    scanners.re) and each `generated` file of an outside tool; None when no old build was read. {"inputs": {X: {"made": [tracked files of X's folder
    and name (up to the first dot) in the source's code endings: scanners.c], "writes": [files the build wrote for
    it: a made file again, or a new code file of X's name or naming X]}}, "generated": {F: [the build wrote it again,
    or a file of its name elsewhere]}}. No write: the build compiles the files in git as they are (cmark builds
    src/scanners.c; re2c is only in a target run by hand)."""
    w = old_build_writes(ws)
    if w is None:
        return None
    res = resolved(ws) if res is None else res
    exts = set(ws.top.profile.source.exts)
    rewritten, new = set(w["rewritten"]), w["new"]
    by_dir: dict[tuple[str, str], list[str]] = defaultdict(list)
    for f in res:
        if Path(f).suffix in exts:
            by_dir[(posixpath.dirname(f), _first_stem(Path(f).name))].append(f)
    inputs = {}
    for x in embedded_inputs(ws):
        if x not in res:
            continue
        made = sorted(f for f in by_dir.get((posixpath.dirname(x), _first_stem(Path(x).name)), []) if f != x)
        writes = [f for f in made if f in rewritten]
        writes += [f for f in new if _first_stem(Path(f).name) == _first_stem(Path(x).name) or _names_input(ws, w, f, x)]
        inputs[x] = {"made": made, "writes": sorted(set(writes))}
    gen = {}
    for f, e in res.items():
        g = e.get("generator")
        if e.get("role") == "generated" and isinstance(g, str) and g and g != "unknown" and not in_repo(ws, g):
            gen[f] = sorted({f} & rewritten | {n for n in new if Path(n).name == Path(f).name})
    return {"suites": w["suites"], "inputs": inputs, "generated": gen}


def remade_problems(ws: Workspace, res: dict[str, dict] | None = None) -> list[str]:
    """The analysis against what the old build does with generated code (`remade`; [] before the kept suites'
    baselines). A build that writes nothing for a generator's input compiles its made files from git as they are:
    the made files are code to migrate, the input is `material`, and the target's build runs no generator the old
    one does not (an image with only the target's toolchain has none). A build that writes them keeps the old way
    (the input `migrate` with its "generator", the made files `generated`)."""
    res = resolved(ws) if res is None else res
    if (r := remade(ws, res)) is None:
        return []
    how = "; ".join(f"kept suite {k}: `{v}`" for k, v in r["suites"].items())
    used, written = [], []
    for x, d in sorted(r["inputs"].items()):
        e = res[x]
        if not d["writes"] and d["made"]:
            gen_made = [f for f in d["made"] if res[f].get("role") == "generated"]
            if (e.get("role") == "migrate" and e.get("generator")) or gen_made:
                used.append(f"`{x}` ({e.get('role')}; made files in git: "
                            + ", ".join(f"`{f}` ({res[f].get('role')})" for f in d["made"]) + ")")
        elif d["writes"]:
            back = [f for f in d["made"] if f in d["writes"] and res[f].get("role") == "migrate"]
            if e.get("role") == "material" or back:
                written.append(f"`{x}` ({e.get('role')}; the build wrote {', '.join(f'`{f}`' for f in d['writes'][:4])}"
                               + (f"; `migrate`: {', '.join(f'`{f}`' for f in back)}" if back else "") + ")")
    loose = [f for f, wr in sorted(r["generated"].items()) if not wr
             and not any(f in d["made"] for d in r["inputs"].values())]
    out = []
    if used:
        out.append(f"{len(used)} input files of an outside code generator: the old build ({how}) wrote nothing for "
                   "them (their made files in git came out of the build with the same bytes and time, and no other "
                   "file of their name or naming them appeared), so it looks like it compiles the made files from "
                   "git as they are and never runs the tool. Then the made files are code to translate (`migrate`) "
                   "and the input `material`, and the target's build needs no generator (the made files are matched "
                   f"to an input by folder and name: a guess): {'; '.join(used[:15])}")
    if written:
        out.append(f"{len(written)} input files of an outside code generator: the old build ({how}) wrote their "
                   "code, so it runs the tool on them. Then the input is `migrate` with its \"generator\" and the "
                   f"files the build writes are `generated`: {'; '.join(written[:15])}")
    if loose:
        out.append(f"{len(loose)} `generated` files of an outside tool: the old build ({how}) used them as they are "
                   "(same bytes and time after it, no other file of their name), so they look like code to migrate "
                   f"(`migrate`), not made again: {loose[:15]}")
    return out


def ldir(ws: Workspace) -> Path:
    return ws.top.tak / "link"


def built(ws: Workspace) -> set[str] | None:
    """The source files the old build compiles on this machine; None when there is no old build to read."""
    d = read_json(ldir(ws) / "built.json", default={})
    return set(d["files"]) if d.get("objects") else None
