"""The link surface of each module, read from the old build: the names the module's
object files define that other object files of the program need. The linker misses no function or variable, even
one reached through a table the build writes (php's main/internal_functions.c names curl_module_entry: nothing
# includes ext/curl), so a kept suite run through a program (.phpt) is a caller of every module whose own cases it has,
with this surface. Macros, inline functions and struct layouts never show up here (the layouts: tak/boundary/layout.py).

`tak kept link-surface` (a job, after the kept suites' baselines): in each suite's built source copy
(.tak/kept/<suite>/source) it finds the object files (*.o, libtool's .libs/*.o, *.obj), pairs each with the source
file it was built from (`pair`: the compiler's dependency file, else the file of the same folder and stem,
ext/curl/interface.o <-> ext/curl/interface.c, else, in a build folder, the file of that name), and runs the boundary's commands
(`link_defined`, `link_undefined`; a boundary without them: no link surface). An object paired with no file of a
module (a file the build wrote) still counts as "outside" every module, but not one built only from test files of a
suite the run translates or drops (`gone`): after the run it is no C code next to the target.

.tak/link/<module>.json   tak: {"kind", "names": [...], "objects": n, "reason"?: why there are none}
.tak/link/index.json      tak: {"key", "kind", "objects", "unmatched": [object paths], "gone"?: [objects of a
                          translated or dropped suite: no caller], "modules": {id: n},
                          "system": [names an object defines that the platform declares too: left out everywhere]}
.tak/link/native.json     tak: {group: {"objects", "defines": {module: [names the module's objects need from the
                          group]}, "needs": {module: [names the group's objects need from the module]}}}: the edges
                          between the modules and the native groups (code that stays in C or asm, tak/boundary/native.py)
.tak/link/built.json      tak: {"key", "objects", "files": [the source files an object was built from]}: what the
                          old build compiles on this machine (a grammar file through its generated .c; one CPU's
                          asm of Zend/asm), against the analysis's `unbuilt` and native groups

.tak/link/pairs.json      tak: {module A: {module B: [names A's objects need that B's objects define]}}: the edges
                          between modules as the old build links them, next to the
                          ones the analysis read in the code (modules.json): all_edges
"""

from __future__ import annotations

import fnmatch
import os
import posixpath
import shlex
import subprocess
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path, PurePosixPath

from tak.boundary import linkage, objsyms, probe
from tak.boundary.linkage import boundaries
from tak.core.util import mtime, read_json, run_proc, write_json
from tak.run import modulesjson, trust
from tak.run.recipe import run_reader
from tak.run.ws import Workspace
from tak.source import analyze
from tak.source.analyze import keptbook, oldbuild
from tak.source.analyze.base import source_tables
from tak.source.repo import repo_files


def boundary(ws: Workspace):
    """The boundary that reads the old build's link surface for the source language (the narrowest one with the
    commands: tak/boundary/linkage.py), None when none can."""
    return next((b for b in boundaries() if ws.top.profile.source.lang in b.caller_langs and b.link_defined
                 and b.link_undefined), None)


def needed(ws: Workspace) -> bool:
    """A split repo (its modules' kept-suite callers), a kept suite that calls the code through a boundary, or an
    analysis with code it says the old build does not compile, or that stays native (checked on the old build)."""
    # not at the top: tak.boundary.callers imports this file
    from tak.boundary.callers import kept_caller_kinds
    top = ws.top
    return bool(boundary(top) and keptbook.baselined(top) and (keptbook.split_repo(top) or kept_caller_kinds(top)
                                                         or analyze.base.files_with(top, "unbuilt", "boundary")))


def _key(ws: Workspace) -> list:
    top = ws.top
    ps = [modulesjson.modules_path(top)] + [top.receipt_path("tests", keptbook.baseline_uid(s)) for s in keptbook.baselined(top)]
    return [[str(p), mtime(p)] for p in ps]


def stale(ws: Workspace) -> bool:
    return needed(ws) and read_json(oldbuild.ldir(ws) / "index.json", default={}).get("key") != _key(ws)


def objects(built: Path, b) -> list[Path]:
    """The object files of a built copy: the names the boundary's object_globs match (none without one)."""
    globs = b.object_globs if b else []
    return sorted(p for p in built.rglob("*") if any(fnmatch.fnmatch(p.name, g) for g in globs) and p.is_file()
                  and not p.is_symlink())


def source_of(rel: Path, side: list[str] = ()) -> tuple[str, str]:
    """(folder, stem) of the source file an object was built from: ext/curl/.libs/interface.o -> (ext/curl,
    interface) when `.libs` is a side dir of the boundary (object_side_dirs)."""
    d = rel.parent
    if d.name in side:
        d = d.parent
    return ("" if str(d) == "." else str(d)), rel.stem


def gone(ws: Workspace, src: dict[str, list[str]]) -> set[str]:
    """The objects (keys of `pair`'s answer) built only from test files of a suite the run translates or drops
    (the analysis's tests.json): after the run they are no C code next to the target (a translated suite calls the
    target in the target's language, a dropped one is gone), so they link no name of a module and read no struct of
    one. A suite kept as it is (keep, both) still calls the code through the boundary: its objects count."""
    away = set(analyze.base.test_files(ws.top, "translate", "drop"))
    return {rel for rel, fs in src.items() if fs and all(f in away for f in fs)}


def listed_names(cmd: str, prefix: str = "") -> set[str]:
    """The names a symbol-listing command of the boundary prints (nm -P: tak/boundary/objsyms.py), the platform's
    prefix (tak/boundary/probe.py) taken off."""
    return objsyms.read(cmd, prefix)["names"]


def old_objects(top: Workspace, b) -> dict[str, tuple[Path, Path, str]]:
    """The object files of the kept suites' built source copies (the old build ran there; `b`: the boundary that
    reads them): path from the copy's root -> (the file, the copy, the suite's id). Two suites that built the same
    path: the first one's."""
    out: dict[str, tuple[Path, Path, str]] = {}
    for s in keptbook.baselined(top):
        built = keptbook.suite_dir(top, s) / "source"
        for o in objects(built, b) if built.exists() else []:
            rel = str(o.relative_to(built))
            if rel not in out:
                out[rel] = (o, built, keptbook.sid(s))
    return out


def each(fn, items) -> list:
    """`fn` of each item, run in parallel (a thread per CPU), in the items' order."""
    with ThreadPoolExecutor(max_workers=os.cpu_count() or 4) as pool:
        return list(pool.map(fn, items))


def owner_of(src: dict[str, list[str]], table: dict[str, str], objs) -> dict[str, str | None]:
    """Each object -> the module of the first of its source files (`src`, from `pair`) that `table` (file ->
    module) holds; None: no file of a module."""
    return {rel: next((table[f] for f in src[rel] if f in table), None) for rel in objs}


def scan(ws: Workspace, then: Callable[[Workspace], None] | None = None) -> dict:
    """Every module's link surface from the kept suites' built source copies. `then`: called with the top
    workspace when the surface of a repo with modules was read (tak/phases/analyze/analysismd.py link_surface
    writes ANALYSIS.md again with it: the edges the old build adds)."""
    top = ws.top
    b = boundary(top)
    out = oldbuild.ldir(top)
    out.mkdir(parents=True, exist_ok=True)
    md = modulesjson.modules(top)
    mods = md.get("modules", [])
    owner = {}
    for m in mods + [{**g, "id": f"native:{g['id']}"} for g in md.get("native", [])]:
        for f in m.get("paths") or []:
            owner[f] = m["id"]
    objs = {rel: o for rel, (o, _, _) in old_objects(top, b).items()}
    how: dict[str, dict] = {}
    src = pair(top, objs, how=how)
    idx = {"key": _key(top), "kind": b.kind if b else None, "objects": len(objs), "unmatched": [], "modules": {},
           "paired_by": {k: sum(1 for h in how.values() if h["by"] == k) for k in sorted({h["by"] for h in how.values()})}}
    write_json(out / "built.json", {"key": idx["key"], "objects": len(objs),
                                    "files": sorted({f for fs in src.values() for f in fs})})
    if b is None:
        write_json(out / "index.json", idx)
        return idx

    pre = probe.prefix(top)

    def nm(o: Path) -> tuple[set[str], set[str]]:
        q = shlex.quote(str(o))
        return listed_names(b.link_defined.format(obj=q), pre), listed_names(b.link_undefined.format(obj=q), pre)
    got = dict(zip(objs, each(nm, objs.values()), strict=True))
    # the platform's own names (a module's copy_file_range for a libc without it) link no two modules: the same
    # rule as the code's reading (analyze.names.system_names)
    nr = analyze.names.name_rules(top)
    sysn = frozenset().union(*(analyze.names.system_names(nr, x)[0]
                               for x in {top.profile.source.lang, *(s.lang for s in top.profile.also)}))
    idx["system"] = sorted({n for d, _ in got.values() for n in d & sysn})
    got = {rel: (d - sysn, u - sysn) for rel, (d, u) in got.items()}
    of = owner_of(src, owner, objs)
    idx["unmatched"] = sorted(rel for rel, m in of.items() if m is None)
    if left := gone(top, src):
        idx["gone"] = sorted(left)          # a translated or dropped suite's: no caller after the run
    defs: dict[str | None, set[str]] = {}
    undefs: dict[str | None, set[str]] = {}
    for rel, (d, u) in got.items():
        defs.setdefault(of[rel], set()).update(d)
        undefs.setdefault(of[rel], set()).update(u)
    nat = {}
    for g in md.get("native", []):
        k = f"native:{g['id']}"
        nat[g["id"]] = {"objects": sum(1 for rel in objs if of[rel] == k),
                        "defines": {m["id"]: sorted(defs.get(k, set()) & undefs.get(m["id"], set())) for m in mods
                                    if defs.get(k, set()) & undefs.get(m["id"], set())},
                        "needs": {m["id"]: sorted(undefs.get(k, set()) & defs.get(m["id"], set())) for m in mods
                                  if undefs.get(k, set()) & defs.get(m["id"], set())}}
    write_json(out / "native.json", nat)
    ids = [m["id"] for m in mods]
    pairs: dict[str, dict[str, list[str]]] = {}
    for a in ids:
        need = undefs.get(a, set()) - defs.get(a, set())
        for x in ids:
            if x != a and (hit := need & defs.get(x, set())):
                pairs.setdefault(a, {})[x] = sorted(hit)
    write_json(out / "pairs.json", pairs)
    idx["built"] = {}
    for m in mods:
        mid = m["id"]
        defined = {n for rel, (d, _) in got.items() if of[rel] == mid for n in d}
        used = {n for rel, (_, u) in got.items() if of[rel] != mid and rel not in left for n in u}
        names = sorted(defined & used)
        n_obj = sum(1 for rel in objs if of[rel] == mid)
        idx["built"][mid] = n_obj
        res = {"kind": b.kind, "names": names, "objects": n_obj}
        if not n_obj:
            res["reason"] = ("the old build made no object file of this module (not built on this machine, e.g. "
                             "another platform's code, or built under another name)")
        write_json(out / f"{mid}.json", res)
        idx["modules"][mid] = len(names)
    idx["guesses"] = check_guesses(top, objs)
    write_json(out / "index.json", idx)
    if mods and then:
        then(top)
    return idx


def pair(ws: Workspace, objs: dict[str, Path], how: dict[str, dict] | None = None) -> dict[str, list[str]]:
    """Each object of a built source copy (path from the copy's root -> the file) -> the tracked source files it was
    built from ([]: none found; the files are the repo's list, which holds every file of a module and of a native
    group), interface files (the boundary's keep_globs: ext/curl/interface.h next to interface.o) left out. What the
    compiler says decides:
    a. the object's debug info (the boundary's object_info: its compile unit's file): that file when it is tracked
       (lz4's tests/lz4.o is lib/lz4.c's: the tests' makefile builds it there);
    b. else the build's compile_commands.json (CMake, Meson), the entry whose output is the object.
    A file the build wrote (Zend/zend_language_parser.c) is the generator's input its line table names (a grammar
    file through #line), else its tracked input of the same folder and stem (zend_language_parser.y), else what the old
    rules say (ext/json/json_parser.tab.c, made with no #line: the object's own stem, json_parser.y).
    An object with neither (no -g, no such file) is paired by the old rules, drafts that guess from names, the first
    that finds one:
    1. the compiler's dependency file next to the object (CMake's scanners.c.o.d, -MD's x.d, automake's
       .deps/x.Po): its first prerequisite, when it is a tracked file;
    2. the file of the same folder and stem (`.libs/` is its folder's); an object named after its source
       (CMake's scanners.c.o) takes that file only;
    3. in a folder the repo does not have (a build folder: build/src/CMakeFiles/cmark.dir/scanners.c.o), the tracked
       files of that name: the one whose folders the object's path names most; a tie pairs none.
    When a code file (an ending of a profile's exts: .c, .S) has that name, it is the one: Zend/zend_dtrace.o is
    zend_dtrace.c's, not the dtrace script zend_dtrace.d's; a grammar file counts when no code file has its name
    (zend_language_parser.y: bison makes the .c in the build).
    `how` (when given) gets, per object, {"by": "debug_info" | "compile_commands" | "rules", "rules": what the old
    rules say, when the compiler decided}."""

    b = boundary(ws)
    keep = b.keep_globs if b else []
    side = b.object_side_dirs if b else []
    info = object_info(ws, objs)
    ccs = compile_commands(objs, b.compile_db if b else [])
    code = {e for src in source_tables(ws.drafts) for e in src.get("exts", [])}
    every = repo_files(ws)
    dirs = {posixpath.dirname(f) for f in every}
    tracked = {f for f in every if not any(fnmatch.fnmatch(Path(f).name, g) for g in keep)}
    by: dict[tuple[str, str], list[str]] = {}
    named: dict[str, list[str]] = {}
    for f in sorted(tracked):
        p = Path(f)
        by.setdefault(("" if str(p.parent) == "." else str(p.parent), p.stem), []).append(f)
        named.setdefault(p.stem, []).append(f)
        named.setdefault(p.name, []).append(f)

    def best(fs: list[str]) -> list[str]:
        return [f for f in fs if Path(f).suffix in code] or fs

    def rules(rel: str, o: Path, root: Path) -> list[str]:
        if (f := _from_depfile(o, root, tracked, b)) is not None:
            return [f]
        d, stem = source_of(Path(rel), side)
        own = Path(stem).suffix in code             # scanners.c.o: built from scanners.c
        fs = [x for x in by.get((d, Path(stem).stem if own else stem), []) if not own or Path(x).name == stem]
        if not fs and d not in dirs:
            parts = set(PurePosixPath(d).parts)
            score: dict[str, list[str]] = {}
            for x in best(named.get(stem, [])):
                score.setdefault(posixpath.dirname(x), []).append(x)
            ranked = sorted(score.items(), key=lambda kv: -len(parts & set(PurePosixPath(kv[0]).parts)))
            hits = [len(parts & set(PurePosixPath(k).parts)) for k, _ in ranked]
            fs = ranked[0][1] if ranked and (len(ranked) == 1 or hits[0] > hits[1]) else []
        return best(fs)

    def made(src: str, files: list[str]) -> list[str]:
        """A source file: itself when tracked; a file the build wrote: the generator's input its line table names
        (a tracked file that is not code nor an interface file: a grammar's #line), else its tracked input of that
        folder and stem ([]: the old rules decide). A tracked code file it #includes is not what it was built from
        (a wrapper of a test that includes ../src/core/eval.c has its own copy of that code)."""
        if src in tracked:
            return [src]
        if fs := sorted(f for f in files if f in tracked and f != src and Path(f).suffix not in code):
            return fs
        p = PurePosixPath(src)
        return [x for x in by.get(("" if str(p.parent) == "." else str(p.parent), p.stem), [])
                if Path(x).suffix not in code]

    out: dict[str, list[str]] = {}
    for rel, o in objs.items():
        root = o.parents[len(Path(rel).parts) - 1]
        old = rules(rel, o, root)
        src, by_ = (info.get(rel) or {}).get("source"), "debug_info"
        if not src:
            src, by_ = ccs.get(rel), "compile_commands"
        if src and (got := made(src, (info.get(rel) or {}).get("files") or [])):
            out[rel] = got
            if how is not None:
                how[rel] = {"by": by_, "rules": old}
        else:
            out[rel] = old
            if how is not None:
                how[rel] = {"by": "rules"}
    return out


_ICACHE: dict[tuple[str, int], dict] = {}


def object_info(ws: Workspace, objs: dict[str, Path]) -> dict[str, dict]:
    """Each object (path from the copy's root) -> {"source": the file its compile unit names, "files": every file
    its line tables name (its source, the headers it took code or types from)}, paths from the copy's root, files
    outside it left out; {} for an object with no debug info (built without -g), or when the boundary has no
    object_info command. Read in parallel, cached per object and time."""
    b = boundary(ws)
    if not b or not b.object_info:
        return {}

    def one(item: tuple[str, Path]) -> tuple[str, dict]:
        rel, o = item
        key = (str(o), o.stat().st_mtime_ns)
        if key not in _ICACHE:
            root = o.parents[len(Path(rel).parts) - 1]
            try:
                r = run_proc(b.object_info.format(obj=shlex.quote(str(o))), shell=True, errors="replace",
                             timeout=120)
                got = run_reader(b.object_info_reader.removeprefix("cmd:"), r.stdout, cwd=root)[0] \
                    if r.returncode == 0 else None
                _ICACHE[key] = got if isinstance(got, dict) else {}
            except (subprocess.TimeoutExpired, OSError):
                _ICACHE[key] = {}
        return rel, _ICACHE[key]
    return {rel: d for rel, d in each(one, objs.items()) if d}


def check_guesses(ws: Workspace, objs: dict[str, Path]) -> dict:
    """links.json "guessed" (an include the code's reading resolved only as the one file of that name anywhere,
    analyze.imports.Resolver.resolve) against the files the old build's compile units took code or types from (their
    line tables): a compile unit that holds the including file and a file of that name, but not the guessed one, says
    the guess was wrong. No such file in any compile unit (the
    header gave none code or types, an #ifdef branch not built): not known. -> {"guessed", "checked", "wrong":
    [{"file", "ref", "target", "built"}]}"""
    gs = [g for g in read_json(analyze.links.links_path(ws.top), default={}).get("guessed") or [] if isinstance(g, dict)]
    if not gs:
        return {"guessed": 0, "checked": 0, "wrong": []}
    info = object_info(ws, objs)
    holding: dict[str, list[set[str]]] = {}         # a file -> the files of each compile unit that holds it
    for d in info.values():
        fs = set(d.get("files") or [])
        for f in fs:
            holding.setdefault(f, []).append(fs)
    checked, wrong = 0, []
    for g in gs:
        name = posixpath.basename(str(g.get("ref", "")))
        same = {f for fs in holding.get(str(g.get("file")), []) for f in fs if posixpath.basename(f) == name}
        if not same:
            continue
        checked += 1
        if g.get("target") not in same:
            wrong.append({**g, "built": sorted(same)})
    return {"guessed": len(gs), "checked": checked, "wrong": wrong[:50], "n_wrong": len(wrong)}


def compile_commands(objs: dict[str, Path], globs: list[str]) -> dict[str, str]:
    """The build's compilation database (the boundary's compile_db, globs from the copy's root; the form of
    compile_commands.json): object (path from the copy's root) -> its source file, both from that root."""
    roots = {o.parents[len(Path(rel).parts) - 1] for rel, o in objs.items()}
    out: dict[str, str] = {}
    for root in roots:
        base = os.path.realpath(root)
        for cc in [p for g in globs for p in sorted(root.glob(g))]:
            for e in read_json(cc, default=[]) if cc.is_file() else []:
                if not isinstance(e, dict) or not e.get("file") or not e.get("output"):
                    continue
                d = e.get("directory") or str(root)
                o, f = (os.path.relpath(os.path.realpath(os.path.join(d, e[k])), base) for k in ("output", "file"))
                if not o.startswith("..") and not f.startswith(".."):
                    out.setdefault(o.replace(os.sep, "/"), f.replace(os.sep, "/"))
    return out


def _from_depfile(o: Path, root: Path, tracked: set[str], b=None) -> str | None:
    """The tracked source file the compiler's dependency file of object o (the boundary's depfiles) names first
    (make syntax: `obj: src headers...`); None when there is no such file, or it names an untracked one (a file the
    build wrote). A file of the repo is never one (a DTrace script probes.d next to probes.o)."""
    d = o.parent.parent if b and o.parent.name in b.object_side_dirs else o.parent
    for c in (Path(p.format(obj=o, objdir=o.parent, srcdir=d, stem=o.stem)) for p in (b.depfiles if b else [])):
        if posixpath.normpath(os.path.relpath(c, root)) in tracked:
            continue
        try:
            text = c.read_text(errors="replace")
        except OSError:
            continue
        _, colon, rest = text.replace("\\\n", " ").partition(": ")
        first = rest.split()[0] if colon and rest.split() else ""
        for p in ([Path(first)] if Path(first).is_absolute() else [root / first, o.parent / first]) if first else []:
            try:
                rel = posixpath.normpath(os.path.relpath(p, root))
            except ValueError:
                continue
            if rel in tracked:
                return rel
    return None


def pairs(ws: Workspace) -> dict[str, dict[str, list[str]]] | None:
    """pairs.json; None when the old build was not read for it (no kept suite's baseline, no boundary that reads
    objects, or a run from before it was written)."""
    p = oldbuild.ldir(ws) / "pairs.json"
    return read_json(p, default=None)


def all_edges(ws: Workspace) -> list[dict]:
    """modules.json's edges (read in the code: analyze.split_finish.finish_split) and what the old build adds to them (pairs):
    - an edge's names the old build links that its surface lacks: "link_names" (analyze.split.surface counts them; the
      text misses names a build-made file uses, or a name declared by a header it does not reach);
    - a pair the old build links with no edge: an edge of its own, "link_pair" (tak cannot change the order any
      more: when the caller comes first, it called the other module's old code, as over a deferred edge, so the
      edge is deferred and "late": the final wire joins them).
    modules.json itself is never written here: its time is part of the link surface's key."""
    md = modulesjson.modules(ws.top)
    edges = [dict(e) for e in md.get("edges", [])]
    got = pairs(ws)
    if got is None:
        return edges
    have = {(e["from"], e["to"]): e for e in edges}
    built = read_json(oldbuild.ldir(ws) / "index.json", default={}).get("built") or {}
    for e in edges:                # the code's names no object of the caller needs from the called (both built)
        if built.get(e["from"]) and built.get(e["to"]):
            linked = got.get(e["from"], {}).get(e["to"], [])
            read0 = linkage.pretty(ws, linked)
            names = set(linked) | {read0[n] for n in linked} | {linkage.bare(read0[n]) for n in linked}
            if odd := [s["name"] for s in linkage.surface(ws, e) if s.get("kind") != "type"
                       and not any(linkage.covers(names, q) for q in s.get("qualified") or [s["name"]])]:
                e["unlinked"] = odd
    pos = {m: i for i, m in enumerate(md.get("order", []))}
    read = linkage.pretty(ws, sorted({n for bs in got.values() for ns in bs.values() for n in ns}))
    for a, bs in sorted(got.items()):
        for b, names in sorted(bs.items()):
            if (a, b) in have:
                e = have[(a, b)]
                text = {s["name"] for s in linkage.surface(ws, e)}
                if extra := [n for n in names if n not in text and linkage.bare(read[n]) not in text]:
                    e["link_names"] = extra          # (their linkage reaches the drafted kind: linkage.draft_kind)
                continue
            late = pos.get(a, -1) < pos.get(b, -1)
            e = {"from": a, "to": b, "links": 0, "surface": [], "link_names": names, "link_pair": True,
                 "confidence": "high",
                 "reason": f"found only by the old build{', against the order' if late else ''}: {a}'s objects "
                           f"need {len(names)} names {b}'s define, with no include line between them"}
            if late:
                e.update(deferred=True, late=True)
                _late_line(ws, e)
            edges.append(e)
    return edges


def _late_line(ws: Workspace, e: dict) -> None:
    """Defer build-linked pairs that contradict the split order and record each deferral in the warnings ledger."""
    trust.record(ws.top, "analyze", f"late.{e['from']}__{e['to']}",
                 [f"{e['from']} -> {e['to']}: {e['reason']}"],
                 next="the link waits to the final wire (deferred by tak); the order of the split stays",
                 kind="analyze.link_deferred")


def edges_check(ws: Workspace, edges: list[dict] | None = None) -> str:
    """One line on the edges against the old build: the names and pairs it links that the code's reading missed
    (how much the text rules still miss on this repo), or that no old build was read."""
    if pairs(ws) is None:
        return ("No old-build check of the edges: no kept test suite built the source, or no boundary reads object "
                "files, so the edges are only what the code's include / import lines show.")
    edges = all_edges(ws) if edges is None else edges
    more = [e for e in edges if e.get("link_names") and not e.get("link_pair")]
    new = [e for e in edges if e.get("link_pair")]
    late = [e for e in new if e.get("late")]
    odd = [e for e in edges if e.get("unlinked")]
    idx = read_json(oldbuild.ldir(ws) / "index.json", default={})
    built = idx.get("built") or {}
    text = [e for e in edges if not e.get("link_pair") and not (built.get(e["from"]) and built.get(e["to"]))]
    g = idx.get("guesses") or {}
    return (f"Checked against the old build's objects: {sum(len(e['link_names']) for e in more)} names on {len(more)} "
            f"edges that the code's reading missed, {len(new)} pairs of modules linked with no edge"
            + (f", {len(late)} of them against the order (deferred to the final wire: "
               + ", ".join(f"`{e['from']}` → `{e['to']}`" for e in late[:10]) + (" ..." if len(late) > 10 else "")
               + ")" if late else "")
            + f"; {sum(len(e['unlinked']) for e in odd)} functions and variables on {len(odd)} edges that the "
              "reading gave and the old build does not link (left out of what the called module exports: "
            + (", ".join(f"`{e['from']}` → `{e['to']}` {len(e['unlinked'])} ({', '.join(e['unlinked'][:3])})"
                         for e in sorted(odd, key=lambda x: -len(x["unlinked"]))[:5]) or "none") + ")"
            + (f"; {len(text)} edges keep the reading's names (the old build made no object of one of their modules)"
               if text and built else "")
            + (f"; {g.get('n_wrong', 0)} of {g.get('checked', 0)} includes the reading resolved as the one file of "
               f"that name anywhere ({g.get('guessed', 0)} such) are another file in the old build"
               + (" (" + ", ".join(f"`{w['file']}`: `{w['ref']}` is `{w['built'][0]}`, not `{w['target']}`"
                                   for w in g.get("wrong", [])[:3]) + ")" if g.get("wrong") else "")
               if g.get("guessed") else "") + ".")


def surface(ws: Workspace, module: str) -> dict | None:
    """A module's link surface ({"kind", "names", ...}), None when there is none to read."""
    p = oldbuild.ldir(ws) / f"{module}.json"
    return read_json(p, default=None)
