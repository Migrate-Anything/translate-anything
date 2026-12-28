"""The memory layout of the C structs that code outside a module reads straight from memory. C code does not only call a module's functions: it reads its structs' fields
(`item->valuedouble`, `Z_LVAL(zv)`, `EG(v)`), at byte offsets the header fixed when it was compiled. The link
surface (tak/boundary/linksurface.py) only sees names, so a Rust `#[repr(C)]` struct with its fields in another order would
build and link, and break only when it runs.

The answer is the old build's debug info. `tak kept layouts` (a job, after the link surface) runs the boundary's
`layout_dump` (c-abi: `llvm-dwarfdump --debug-info --show-children {obj}`) on every object file of the kept suites'
built source copies, reads its text with the boundary's `layout_reader` (c-abi: profiles/boundaries/c-abi/dwarf.py,
a script beside the card), and keeps each struct, union and enum that a module's files define and that some object outside
the module (another module's, a kept test's, a file the build wrote; not a test of a suite the run translates or
drops, which is no C code after the run: linksurface.gone) sees whole, declared in an interface file the
mixed build keeps (the boundary's keep_globs: *.h): its size, alignment, field offsets and
enumerator values. A type that only crosses as a pointer (`typedef struct X X;` with no body) is never seen whole,
so it needs no check. An object built with no debug info is listed: the old build must have `-g` (the step re-sends
the kept suite's unit, then goes on with "layout: not checked").

From the module's part tak drafts a file of compile-time checks for the target (its profile's `layout` table, a
hint: Rust `<crate>/src/ffi/layout.rs`, `const _: () = assert!(offset_of!(cJSON, r#type) == 24, ...)`), so the
build fails, naming the type and field, as soon as the export layer's struct differs from what C reads. tak writes
nothing in the target: the draft is the hint `layout.draft` of the scaffolder that owns the
file, and the advice `layout.draft` of the lead's check says when the file differs from it. An error in the file counts
as an error of the file that declares the type (the plan's `exports`), so that unit's build check fails.

.tak/analyze/layouts.json    tak: {"key", "kind", "build_flags": [...], "objects", "gone"?: [objects of a
                             translated or dropped suite, not read], "with_debug_info",
                             "missing_debug_info": {suite: [objects]}, "not_checked"?: why,
                             "align_not_checked"?: why no type (or some) has its alignment (tak/boundary/probe.py),
                             "types": {name: {"kind", "size", "align"?, "header", "line", "module", "fields":
                                              [{"name", "offset", "size"}], "enumerators"?: {name: value},
                                              "trailing_array"?, "packed"?, "seen_by": [objects], "seen_count"}},
                             "vars": {name: {"type", "module"}}, "warnings": [{"type", "field"?, "why"}]}
.tak/modules/<id>/layouts.json  tak: the module's part ({"key", "build_flags", "types", "vars", "warnings",
                                "not_checked"?}), written when it is first read
"""

from __future__ import annotations

import difflib
import fnmatch
import json
import os
import re
import shlex
from pathlib import Path

from tak.boundary import design, linksurface
from tak.boundary import probe as cprobe
from tak.boundary.callers import kept_caller_kinds
from tak.core.util import read_json, run_proc, write_json
from tak.run import hints, modulesjson
from tak.run.build import _norm
from tak.run.recipe import run_reader
from tak.run.ws import Workspace
from tak.source.analyze import keptbook
from tak.units import plan

SEEN_KEEP = 10                                  # objects kept per type in seen_by (seen_count has them all)


def path(ws: Workspace) -> Path:
    return ws.top.tak / "analyze" / "layouts.json"


def boundary(ws: Workspace):
    """The link-surface boundary when it can also read layouts (None otherwise: no check at all)."""
    b = linksurface.boundary(ws)
    return b if b and b.layout_dump else None


def wanted(ws: Workspace) -> bool:
    """C code will stay next to the code to migrate (a split repo's modules, or a kept suite in a caller language),
    and the boundary reads layouts: the old build must have debug info (before its baseline too)."""
    top = ws.top
    return bool(boundary(top)) and bool(keptbook.split_repo(top) or kept_caller_kinds(top))


def needed(ws: Workspace) -> bool:
    """Wherever there is a link surface (C code next to the module) and the boundary reads layouts."""
    return bool(boundary(ws)) and linksurface.needed(ws)


def stale(ws: Workspace) -> bool:
    return needed(ws) and read_json(path(ws), default={}).get("key") != linksurface._key(ws)


def index(ws: Workspace) -> dict:
    return read_json(path(ws), default={}) or {}


# ---- reading the dump (the card's layout_reader: a script beside the card, profiles/boundaries/c-abi/dwarf.py) ----

def read(b, text: str, probe: dict | None = None, never: frozenset = frozenset()) -> dict:
    """One object's dump read by the boundary's layout_reader: {"debug_info": bool, "format", "aligned": the probe's
    answers were used, "types": {(header, line, kind): layout}, "vars": {name: type}, "error"?: why the reader read
    nothing}. `probe`: tak/boundary/probe.py's answers, used by the reader only for an object of the probe's own file
    format (an old build with -m32 lays out otherwise than the probe); `never`: field names the target cannot write."""

    got, why = run_reader(b.layout_reader.removeprefix("cmd:"), text,
                          env={"TAK_PROBE": json.dumps({k: probe[k] for k in ("format", "align") if k in probe}
                                                       if probe else {}),
                               "TAK_NEVER": json.dumps(sorted(never))})
    if not isinstance(got, dict):
        return {"debug_info": False, "format": "", "aligned": False, "types": {}, "vars": {}, "error": why}
    return {**got, "types": {(t["header"], t["line"], t["kind"]): t for t in got.get("types") or []}}


def unusable(ws: Workspace) -> frozenset:
    """Field names the target cannot write: raw_never, and every reserved word when it has no way to quote one."""
    c = cfg(ws)
    return frozenset(c.get("raw_never") or ()) | (frozenset() if c.get("raw_ident") else frozenset(c.get("reserved") or ()))


def _dump(b, o: Path, probe: dict | None = None, never: frozenset = frozenset()) -> dict:
    r = run_proc(b.layout_dump.format(obj=shlex.quote(str(o))), shell=True, errors="replace")
    return read(b, r.stdout, probe, never)


def _same(a: dict, b: dict) -> bool:
    keys = ("size", "align", "fields", "enumerators")
    return all(a.get(k) == b.get(k) for k in keys)


def _diff(new: dict, old: dict) -> list[str]:
    """What differs between two layouts of a type, in words (new first, the other in brackets)."""
    out = [f"{new['size']} bytes ({old['size']})"] if new["size"] != old["size"] else []
    if new.get("align") != old.get("align"):
        out.append(f"aligned to {new.get('align')} ({old.get('align')})")
    of = {f["name"]: f["offset"] for f in old.get("fields") or []}
    nf = {f["name"]: f["offset"] for f in new.get("fields") or []}
    out += [f"{n} at byte {o} ({of[n]})" for n, o in nf.items() if n in of and of[n] != o]
    if set(nf) != set(of):
        out.append(f"fields {sorted(set(nf) ^ set(of))[:4]} in one only")
    oe, ne = old.get("enumerators") or {}, new.get("enumerators") or {}
    out += [f"{n} = {v} ({oe[n]})" for n, v in ne.items() if n in oe and oe[n] != v]
    if set(ne) != set(oe):
        out.append(f"values {sorted(set(ne) ^ set(oe))[:4]} in one only")
    return out


# ---- the repo-level scan ------------------------------------------------------------------------------------------

def scan(ws: Workspace) -> dict:
    """Every module's visible types from the kept suites' built source copies."""
    top = ws.top
    b = boundary(top)
    mods = modulesjson.modules(top).get("modules", [])
    files = {}
    for m in mods:
        for f in m.get("paths") or []:
            files[str(Path(f))] = m["id"]
    old = linksurface.old_objects(top, b)
    objs = {rel: (o, built) for rel, (o, built, _) in old.items()}
    suite_of = {rel: sid for rel, (_, _, sid) in old.items()}
    flags = [read_json(keptbook.config_path(top, s), default={}).get("source_build", "") for s in keptbook.baselined(top)]
    src = linksurface.pair(top, {rel: o for rel, (o, _) in objs.items()})
    left = linksurface.gone(top, src)        # a translated or dropped suite's objects: no C reader after the run
    objs = {rel: x for rel, x in objs.items() if rel not in left}
    out = {"key": linksurface._key(top), "kind": b.kind if b else None, "build_flags": [f for f in flags if f],
           "objects": len(objs), "with_debug_info": 0, "missing_debug_info": {}, "types": {}, "vars": {},
           "warnings": []}
    if left:
        out["gone"] = sorted(left)
    if b is None:
        write_json(path(top), out)
        return out
    pr, dumped = _dumps(top, b, [o for o, _ in objs.values()])
    got = dict(zip(objs, dumped, strict=True))
    other = sorted({g["format"] for g in got.values() if g["debug_info"] and not g["aligned"]})
    if bad := [f"{rel}: {g['error']}" for rel, g in sorted(got.items()) if g.get("error")]:
        out["reader_failed"] = {"count": len(bad), "first": bad[0][:1500]}
    if not pr:
        out["align_not_checked"] = f"the boundary {b.kind} has no probe: the alignment of a basic type is not known"
    elif pr.get("error"):
        out["align_not_checked"] = f"the C compiler's probe gave no answer: {pr['error']}"
    elif other:
        out["align_not_checked"] = (f"objects of the file format {', '.join(f or '?' for f in other)} (the probe's: "
                                    f"{pr.get('format')}): the old build compiles for another machine than the "
                                    "probe, so their types' alignment is not checked")
    of = linksurface.owner_of(src, files, objs)
    for rel, g in got.items():
        if g["debug_info"]:
            out["with_debug_info"] += 1
        elif linksurface.listed_names(b.link_defined.format(obj=shlex.quote(str(objs[rel][0])))):
            out["missing_debug_info"].setdefault(suite_of[rel], []).append(rel)
        # else: an empty object (another platform's file, gdb scripts): -g gives it no debug info either
    if not out["with_debug_info"] and objs:
        out["not_checked"] = (f"the old build made {len(objs)} object files and none has debug info: its "
                              f"source_build must keep it ({b.debug_hint or 'the compiler flag for debug info'})")
    types: dict[tuple, dict] = {}
    seen: dict[tuple, list[str]] = {}
    for rel, g in sorted(got.items()):
        built = objs[rel][1].resolve()
        for key, t in g["types"].items():
            try:
                hdr = str(Path(t["header"]).resolve().relative_to(built))
            except ValueError:
                continue                         # libc's, an outside library's
            mod = files.get(hdr)
            if mod is None or not any(fnmatch.fnmatch(Path(hdr).name, g) for g in b.keep_globs):
                continue                         # a file of no module (written by the build, generated, vendored),
                # or not an interface file: a type of a .c file reaches another object only when it #includes that
                # .c file (cJSON's tests), and then it has its own copy of the code
            k = (hdr, key[1], key[2])
            t = {**t, "header": hdr, "module": mod}
            if k not in types:
                types[k] = t
            elif not _same(types[k], t):
                out["warnings"].append({"type": t["name"], "why": f"two layouts (other -D flags?): {rel} sees "
                                        f"{', '.join(_diff(t, types[k])[:4])} (another object's in brackets); "
                                        "the caller's is kept"})
                if of[rel] != mod:
                    types[k] = t
            elif t["name"] != t["tag"] and types[k]["name"] == types[k]["tag"]:
                types[k]["name"] = t["name"]     # a typedef name seen in this object: C code uses it
            if of[rel] != mod:
                seen.setdefault(k, []).append(rel)
        for v, tname in g["vars"].items():
            if of[rel]:
                out["vars"][v] = {"type": tname, "module": of[rel]}
    used = {}
    for m in mods:
        surf = linksurface.surface(top, m["id"]) or {}
        used[m["id"]] = set(surf.get("names") or [])
    named = {t["tag"]: t["name"] for t in types.values() if t["tag"]}      # a variable's struct tag -> typedef
    out["vars"] = {v: {**x, "type": named.get(x["type"], x["type"])} for v, x in sorted(out["vars"].items())
                   if v in used.get(x["module"], set())}
    by_name: dict[str, tuple] = {}
    for k, t in sorted(types.items()):
        n = t["name"]
        if n in by_name:
            out["warnings"].append({"type": n, "why": f"two types of this name ({types[by_name[n]]['header']}, "
                                                      f"{t['header']}): the first is kept"})
            continue
        by_name[n] = k
        warns = t.pop("warnings", [])
        objs_seen = seen.get(k, [])
        out["types"][n] = {**t, "seen_by": objs_seen[:SEEN_KEEP], "seen_count": len(objs_seen)}
        if objs_seen or any(x["type"] == n for x in out["vars"].values()):
            out["warnings"] += warns
    write_json(path(top), out)
    return out


def view(ws: Workspace) -> dict:
    """The module's part: the types it defines that C code outside it sees whole (or a variable of it it exports).
    A split repo keeps it in .tak/modules/<id>/layouts.json; a repo of one module reads the repo-level file."""
    idx = index(ws)
    if not idx:
        return {}
    mid = ws.module or (modulesjson.modules(ws.top).get("order") or ["root"])[0]
    cache = ws.tak / "layouts.json" if ws.module else None
    if cache and (c := read_json(cache, default={})) and c.get("key") == idx.get("key"):
        return c
    var_types = {x["type"] for x in idx.get("vars", {}).values() if x["module"] == mid}
    ts = {n: t for n, t in idx.get("types", {}).items()
          if t["module"] == mid and (t.get("seen_count") or n in var_types)}
    v = {"key": idx.get("key"), "build_flags": idx.get("build_flags", []), "types": ts,
         "vars": {n: x for n, x in idx.get("vars", {}).items() if x["module"] == mid},
         "warnings": [w for w in idx.get("warnings", []) if w["type"] in ts]}
    if idx.get("not_checked"):
        v["not_checked"] = idx["not_checked"]
    if cache:
        write_json(cache, v)
    return v


def types(ws: Workspace) -> dict:
    return view(ws).get("types", {}) if index(ws) else {}


# ---- the layout file (the target's layout table: Rust writes src/ffi/layout.rs) ---------------------------------

def cfg(ws: Workspace) -> dict:
    """The target profile's `layout` table ({} when the target has no export layer for C code yet)."""
    return ws.profile.target.layout or {}


def layout_name(ws: Workspace) -> str:
    """The layout file's path from a crate folder (src/ffi/layout.rs); "" when the target has none."""
    c = cfg(ws)
    return f"{c['export_dir'].strip('/')}/{c['file']}" if c else ""


def _exports(ws: Workspace) -> dict[str, str]:
    return {x["name"]: x["file"] for x in plan.exports(ws, strict=True) if x.get("file")}


def _ident(c: dict, n: str) -> str:
    return c["raw_ident"].format(name=n) if c.get("raw_ident") and n in (c.get("reserved") or ()) else n


def package_of(f: str, export_dir: str) -> str | None:
    """The package folder of a file of its export layer: mylib/src/ffi/types.rs -> mylib/ ("" at the repo root).
    None when the file is not in the layer or the target has none (export_dir "")."""
    if not export_dir:
        return None
    d = "/" + export_dir.strip("/") + "/"
    i = ("/" + f).find(d)
    return None if i < 0 else f[:i]


def most_common(crates: list[str]) -> str:
    """The package folder most of `crates` name (package_of of each file); a tie goes to the one `set` puts first."""
    return max(set(crates), key=crates.count)


def layer_dir(ws: Workspace) -> str:
    return cfg(ws).get("export_dir", "")


def layout_path(ws: Workspace) -> str | None:
    """Where the layout file goes: the crate of the export layer that declares the visible types (ROOT's
    `exports`), else the crate of the layer files the boundary-designer named (exports is advice)."""
    if not cfg(ws):
        return None
    ex, d = _exports(ws), layer_dir(ws)
    crates = [c for n in types(ws) if (f := ex.get(n)) and (c := package_of(f, d)) is not None] \
        or [c for f in design.layer_files(ws) if (c := package_of(f, d)) is not None]
    if not crates:
        return None
    return most_common(crates) + layout_name(ws)


def _type_path(ws: Workspace, name: str, crate: str) -> str:
    c = cfg(ws)
    sep, pre = c["path_sep"], c.get("path_prefix", "")
    f = _exports(ws).get(name, "")
    if package_of(f, c["export_dir"]) != crate:
        return sep.join([x for x in (pre, _ident(c, name)) if x])
    rel = f[len(crate + c["export_dir"].strip("/") + "/"):]
    rel = rel[:-len(Path(rel).suffix)] if Path(rel).suffix else rel
    parts = [p for p in rel.split("/") if p and p not in (c.get("path_skip") or ())]
    return sep.join([x for x in (pre, *parts, _ident(c, name)) if x])


def _rows(ws: Workspace) -> list[tuple[str, str]] | None:
    """The layout file's draft, piece by piece: (text, the type its check is about; "" for a comment, a header
    line, a blank line). None when the module has no visible type or the plan names no crate for them."""
    v = view(ws)
    where = layout_path(ws)
    if not v.get("types") or where is None:
        return None
    c = cfg(ws)
    cm = c["comment"]
    crate = where[:-len(layout_name(ws))]
    flags = "; ".join(v.get("build_flags") or []) or "the old build"
    rows = [(x, "") for x in (
        f"{cm} Drafted by tak from the old build's debug info ({flags}): the memory layout C code outside this",
        f"{cm} package reads straight from memory. When a check fails, fix the",
        f"{cm} C-compatible type in the export layer (same type and field names as C), not the check.",
        *(c.get("header") or []), "")]
    for n, t in sorted(v["types"].items()):
        p = _type_path(ws, n, crate)
        seen = t.get("seen_by") or []
        more = t.get("seen_count", len(seen)) - len(seen[:3])
        rows.append((f"{cm} {n} ({t['kind']} in {t['header']}): read by "
                     f"{', '.join(seen[:3]) or 'an exported variable'}" + (f" and {more} more" if more > 0 else ""),
                     ""))
        if t["kind"] == "enum":
            rows.append((c["enum_size"].format(path=p, size=t["size"], type=n), n))
            pre = p.rsplit(c["path_sep"], 1)[0]
            for e, val in sorted((t.get("enumerators") or {}).items(), key=lambda x: (x[1] is None, x[1] or 0)):
                if e and isinstance(val, int):
                    rows.append((c["enumerator"].format(prefix=pre, ident=_ident(c, e), value=val, type=n, name=e),
                                 n))
            rows.append(("", ""))
            continue
        for f in t.get("fields") or []:
            fp = ".".join(_ident(c, x) for x in f["name"].split("."))
            rows.append((c["field"].format(path=p, field=fp, offset=f["offset"], type=n, name=f["name"]), n))
        if not t.get("trailing_array"):
            rows.append((c["size"].format(path=p, size=t["size"], type=n), n))
        if "align" in t:
            rows.append((c["align"].format(path=p, align=t["align"], type=n), n))
        for w in v.get("warnings") or []:
            if w["type"] == n:
                rows.append((f"{cm} not checked: {w.get('field', n)}: {w['why']}", ""))
        rows.append(("", ""))
    return rows


def render(ws: Workspace) -> str | None:
    """The layout file's draft text (None when the module has no visible type or the plan names no crate for
    them)."""
    rows = _rows(ws)
    return None if rows is None else "\n".join(text for text, _ in rows)


def _checked_type(ws: Workspace) -> dict[str, str]:
    """A line of a check, as the draft writes it (no blanks around) -> the type it checks. tak wrote the checks, so
    it knows; nothing is read out of the target's own words. A line two types share (the closing line of a check
    written on several lines) names none."""
    out: dict[str, str] = {}
    for text, n in _rows(ws) or []:
        for line in text.split("\n") if n else ():
            if key := line.strip():
                out[key] = n if out.get(key, n) == n else ""
    return out


def draft(ws: Workspace) -> dict | None:
    """The hint `layout.draft`: where the layout file goes, its text and the line that declares it in the export
    layer (None when there is nothing to check, or the target has no `layout` table: hints=off too)."""
    if hints.off(ws):
        return None
    txt, where = render(ws), layout_path(ws)
    if txt is None or where is None:
        return None
    c = cfg(ws)
    ffi = where[:-len(c["file"])]
    return {"path": where, "text": txt, "declare": c["mod_decl"],
            "declare_in": [os.path.normpath(ffi + f) for f in c["mod_files"]]}


def draft_file(ws: Workspace, d: dict) -> Path:
    """The draft as a plain file in .tak (tak's, the guard locks it), to copy whole: a brief cuts a long hint."""
    return ws.tak / "drafts" / d["path"]


def offer(ws: Workspace, owned: list[str] | None) -> None:
    """Give the draft to the brief of the unit that owns the layout file (or the gate's repair: owned None)."""
    d = draft(ws)
    if not d or (owned is not None and d["path"] not in owned) or hints.off(ws):
        return
    f = draft_file(ws, d)
    if not f.is_file() or f.read_text() != d["text"]:
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(d["text"])
    hints.offer(ws, "layout.draft", f"File `{d['path']}`:\n\n```\n{d['text'].rstrip()}\n```",
                source=f"profiles/targets/{ws.profile.target.lang}/target.toml [layout], .tak/analyze/layouts.json",
                note=f"Write `{d['path']}` with this text (all of it is in `{f}`: copy that file) and declare it "
                     f"(`{d['declare']}`) in the first of {d['declare_in']} that is there. Its numbers come from the "
                     "old build: when a check fails, fix the type, not the number.")


def _mods(ws: Workspace, where: str) -> list[Path]:
    ffi = ws.target / where[:-len(cfg(ws)["file"])]
    return [m for f in cfg(ws)["mod_files"] if (m := Path(os.path.normpath(ffi / f))).exists()]


def rs_problems(ws: Workspace) -> list[str]:
    """Advice of the lead's check (`layout.draft`): the layout file is the draft, and the export layer declares it.
    A file changed by hand, or dropped, leaves a struct C code reads unchecked at build time."""
    d = draft(ws)
    if d is None:
        return []
    c, where = cfg(ws), d["path"]
    p = ws.target / where
    if not p.exists():
        return [(f"{where} is not there: no build-time check of the {len(view(ws).get('types') or {})} struct "
                 "layouts C code reads (the hint layout.draft has its text)")]
    probs = []

    def code(t: str) -> list[str]:              # the checks: comments and blank lines may differ
        return [x.strip() for x in t.splitlines() if x.strip() and not x.strip().startswith(c["comment"])]
    if (have := code(p.read_text())) != (want := code(d["text"])):
        diff = [x for x in difflib.unified_diff(want, have, "draft", where, n=0, lineterm="")
                if x[:1] in "+-" and x[:3] not in ("+++", "---")]
        probs.append(f"{where} differs from the draft in {len(diff)} lines of code (- draft, + file): "
                     + " | ".join(diff[:6]) + (" ..." if len(diff) > 6 else ""))
    mods = _mods(ws, where)
    rx = re.compile(c["mod_regex"], re.MULTILINE)
    if not mods:
        probs.append(f"the export layer has none of {c['mod_files']} (in {c['export_dir']}) to declare "
                     f"`{c['mod_decl']}` in")
    elif not any(rx.search(m.read_text()) for m in mods):
        probs.append(f"{mods[0].relative_to(ws.target)} does not declare the layout file (`{c['mod_decl']}`): its "
                     "checks are not built")
    return probs


def owned_problems(ws: Workspace, owned: set[str]) -> list[str]:
    """Advice of ROOT's plan (`layout.owned`): a unit owns the layout file, so a scaffolder writes it."""
    d = draft(ws)
    if d is None or d["path"] in owned:
        return []
    return [(f"no unit owns `{d['path']}`, the build-time checks of the struct layouts C code reads (the hint "
             "layout.draft): list it in ROOT's owned files")]


def remap(ws: Workspace, diags: list[dict]) -> None:
    """An error in the layout file is an error of the file that declares the type it checks (the plan's exports):
    the unit owning that file must fix its struct. Which type a line checks is what the draft says of that line
    (_checked_type); a line changed by hand is its owner's."""
    name = layout_name(ws)
    rs = [d for d in diags if name and d.get("file", "").endswith(name) and d.get("line")]
    if not rs:
        return
    ex, checked = _exports(ws), _checked_type(ws)
    cache: dict[str, list[str]] = {}
    for d in rs:
        p = ws.target / d["file"]
        lines = cache.setdefault(d["file"], p.read_text().splitlines() if p.exists() else [])
        line = lines[d["line"] - 1] if 0 < d["line"] <= len(lines) else ""
        if f := ex.get(checked.get(line.strip(), "")):
            d["file"] = _norm(ws, str(ws.target / f))


# ---- the mixed build ----------------------------------------------------------------------------------------------

def _dumps(ws: Workspace, b, objs: list[Path]) -> tuple[dict, list[dict]]:
    """(the C compiler's probe, each object's types read from its debug info, in the objects' order)."""
    pr = cprobe.get(ws)
    never = unusable(ws)
    return pr, linksurface.each(lambda o: _dump(b, o, pr, never), objs)


def mixed_problems(ws: Workspace, copy: Path) -> list[str]:
    """A module's mixed build: the objects that saw its types in the old build, built again in the mixed copy, must
    see the same layouts (other flags there, e.g. a -D the build changed, would move fields). Objects with no debug
    info are skipped."""
    b, ts = boundary(ws), types(ws)
    if b is None or not ts:
        return []
    rels = sorted({o for t in ts.values() for o in t.get("seen_by") or []})
    objs = [copy / r for r in rels if (copy / r).is_file()]
    if not objs:
        return []
    _, got = _dumps(ws, b, objs)
    probs = []
    for o, g in zip(objs, got, strict=True):
        for t in g["types"].values():
            want = ts.get(t["name"])
            if not want or want["kind"] != t["kind"] or _same(want, t):
                continue
            probs.append(f"the mixed build's flags change the layout of {t['name']} that "
                         f"{o.relative_to(copy)} reads: {', '.join(_diff(t, want)[:5])} (the old build's in "
                         "brackets); build it with the "
                         "old build's flags (" + ("; ".join(view(ws).get('build_flags') or []) or "see the kept "
                                                  "suites' source_build") + ")")
    return sorted(set(probs))[:20]


# ---- REPORT.md ----------------------------------------------------------------------------------------------------

def per_module(ws: Workspace) -> dict[str, str]:
    """The coverage table's layout cell of each module: its visible types checked, or why none were."""
    idx = index(ws)
    if not idx or not needed(ws):
        return {}
    n: dict[str, int] = {}
    for t in idx.get("types", {}).values():
        if t.get("seen_count"):
            n[t["module"]] = n.get(t["module"], 0) + 1
    return {m["id"]: ("not checked" if idx.get("not_checked") else f"{n[m['id']]} types" if n.get(m["id"]) else "—")
            for m in modulesjson.modules(ws.top).get("modules", [])}


def section(ws: Workspace) -> list[str]:
    """REPORT.md, in Tests: the struct layouts C code reads that the export layers were checked against."""
    idx = index(ws)
    if not idx or not needed(ws):
        return []
    out = ["### Struct layout", ""]
    if idx.get("not_checked"):
        return out + [f"Layout: not checked ({idx['not_checked']}).", ""]
    if not cfg(ws):
        return out + [(f"Layout: not checked (the {ws.profile.target.lang} profile has no `[target.layout]`: tak "
                       "writes no layout check for this target, and the export layer's structs are not compared with "
                       "what C code reads from memory)."), ""]
    vis = {n: t for n, t in idx.get("types", {}).items() if t.get("seen_count")}
    flags = "; ".join(idx.get("build_flags") or []) or "the old build"
    out.append(f"{len(vis)} types that C code outside their module reads straight from memory were checked at "
               f"compile time ({layout_path(ws) or layout_name(ws)}) against the old build's debug info ({flags}): "
               + (", ".join(f"`{n}`" for n in sorted(vis)[:30]) + (" ..." if len(vis) > 30 else "") if vis else
                  "none") + ".")
    if gone := idx.get("gone"):
        out.append(f"{len(gone)} object files of a test suite the run translates or drops were not counted as C "
                   "readers: after the run they are no C code (e.g. " + ", ".join(f"`{g}`" for g in gone[:3]) + ").")
    if miss := idx.get("missing_debug_info"):
        out.append(f"{sum(map(len, miss.values()))} object files of the old build had no debug info: the types only "
                   "they see were not checked.")
    if ws_ := [w for w in idx.get("warnings", []) if w["type"] in vis]:
        out += ["", "Not checked, or checked in part:", ""]
        out += [f"- `{w['type']}{'.' + w['field'] if w.get('field') else ''}`: {w['why']}" for w in ws_[:40]]
        if len(ws_) > 40:
            out.append(f"- ... and {len(ws_) - 40} more (`.tak/analyze/layouts.json`)")
    return out + [""]
