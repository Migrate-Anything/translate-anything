"""The export layer: what it serves, ROOT's "exports" checked against it, and what the mixed build checks of it.

The callers still in the old language (tak/boundary/callers.py) reach the new code through an export layer. `need`
says what that layer must hold for them: the names they use (`shown`), the facade headers (`facade_headers`), the
types C code reads from memory. `advice` compares ROOT's "exports" with it (`plan.exports`). Who the callers are is
callers.py. The mixed build (tak/phases/modules/hybrid.py) checks the layer with the kit's cards: the names the module's
artifact exports (`export_problems`), the facade headers in the target (`facade_problems`, `sync_facades`), the
names a build could not link (`missing_exports`) and the unit that owns the layer (`export_unit`).
"""
from __future__ import annotations

import re
import shutil
from pathlib import Path

from tak.boundary import callers, design, layout, linkage, objsyms, probe, publicapi
from tak.boundary.linkage import covers, readable
from tak.run import sandbox
from tak.run.ws import Workspace
from tak.source import analyze, moduletree
from tak.units.plan import exports, ownership
from tak.units.plannames import package


def need(ws: Workspace, cs: list[dict] | None = None) -> tuple[dict, dict, dict]:
    """What the export layer serves: (the names the callers that reach the code through a layer use -> their way,
    the facade headers, the types C code reads from memory). `cs`: callers(ws), when the caller has it."""
    names = {}
    for e in callers.callers(ws) if cs is None else cs:
        if not design.layered(ws, e):        # `none`, `migrate_callers`: no layer, nothing to export
            continue
        for s in linkage.surface(ws, e, symbols=True):
            names[shown(s)] = design.way_of(ws, e)
    seen = layout.types(ws) if any(b.layout_dump for b in design.cards(ws)) else {}   # a card that reads layouts
    return names, facade_headers(ws), seen


def advice(ws: Workspace, sc: dict, cs: list[dict] | None = None) -> list[str]:
    """ROOT's "exports" against what the export layer serves (need): the names the callers use, the facade headers
    and the types C code reads from memory in the layer's files, each file one of ROOT's own. Advice
    (`plan.exports`), also when ROOT lists none: the steps after read the plan without it. With hints off tak drafts
    no names, so there is nothing to compare."""
    names, facades, seen = need(ws, cs)
    if not names and not facades and not seen:
        return []
    ex = sc.get("exports")
    if not isinstance(ex, list) or not all(isinstance(x, dict) and x.get("name") and x.get("file") for x in ex):
        what = [x for x in (
            f"{len(names)} names the callers still in the old language use ({', '.join(sorted(names)[:10])}"
            f"{' ...' if len(names) > 10 else ''})" if names else "",
            f"{len(facades)} facade headers ({', '.join(sorted(facades.values())[:10])})" if facades else "",
            f"{len(seen)} types C code reads straight from memory ({', '.join(sorted(seen)[:10])})" if seen else "")
            if x]
        return ['ROOT lists no "exports": [{"name", "file"}] (each item with both): the export layer serves '
                + "; ".join(what) + ". List each with the file of ROOT's own code that exports it: the mixed build "
                "and the failure rounds send a name that does not link to the unit owning that file"]
    own = set(sc.get("owned_files") or []) | {f for u in sc.get("units") or [] for f in u.get("owned_files") or []}
    errs = []
    if missing := sorted(n for n in names if not linkage.covers({x["name"] for x in ex}, n)):
        pub = sorted(set(missing) & publicapi.names(ws))
        errs.append(f"exports miss {len(missing)} names the callers use: {missing[:publicapi.SHOWN]}"
                    + (" ..." if len(missing) > publicapi.SHOWN else "")
                    + (" (a member of a class by its class and name, `Class::name`)" if any("::" in n for n in missing)
                       else "")
                    + (f"; {len(pub)} of them are the public API this run keeps (users outside the repo call them, "
                       "even when no test does)" if pub else ""))
    if miss := sorted(f for f in facades.values() if f not in {x["file"] for x in ex}):
        errs.append(f"exports name no file for {len(miss)} facade headers the callers include instead of the old "
                    f"ones (the binding card's rules): {miss[:10]}; list each with the class names it declares, as "
                    "the file of ROOT's own code that holds them")
    if missing := sorted(set(seen) - {x["name"] for x in ex}):
        errs.append(f"exports miss {len(missing)} types C code outside the module reads straight from memory (their "
                    f"fields, through -> and macros): {missing[:20]}; each is a type of the export layer with the "
                    "same name and fields as in C")
    xd = layout.layer_dir(ws)
    if seen and xd and (off := sorted(x["name"] for x in ex if x["name"] in seen
                                      and layout.package_of(x["file"], xd) is None)):
        errs.append(f"exports put types C code reads in files outside the export layer ({xd}/): {off[:10]}; "
                    f"tak checks their layout there ({layout.layout_name(ws)})")
    if seen and len({layout.package_of(x["file"], xd) for x in ex if x["name"] in seen} - {None}) > 1:
        errs.append(f"exports put the types C code reads in more than one package's {xd}/: keep them in one")
    if bad := sorted({x["file"] for x in ex} - own):
        errs.append(f"exports name files that are not ROOT's own code (owned_files or units): {bad[:10]}")
    return errs


def package_name(ws: Workspace) -> str:
    """The module's package name (ROOT's plan: `package`) as the target's build writes it into a file name (Rust:
    `-` becomes `_`)."""
    return ws.profile.target.fold(package(ws)["name"])


def artifact(ws: Workspace, b) -> Path:
    return sandbox.target_dir(ws) / b.artifact.format(package=package_name(ws))


def _export_check(b, path: Path, ws: Workspace | None = None) -> tuple[set[str], str]:
    """The names the boundary's export check lists for one file, readable (`INIReader::Get`: tak/boundary/
    linkage.py), and its error ('' when the command worked). nm -P's lines (tak/boundary/objsyms.py): the name as it
    is, only the platform's prefix taken off."""
    r = objsyms.read(b.export_check.format(artifact=path), probe.prefix(ws))
    return {readable(n) for n in r["names"]}, r["error"]


def _exported(b, path: Path, ws: Workspace | None = None) -> set[str]:
    return _export_check(b, path, ws)[0]


def _old_exports(ws: Workspace, b, built: Path) -> set[str]:
    """What the old build exported: the boundary's export check over the files its build made in the source copy
    (types and macros cross the edge in the interface files, not as exports, so they never show up here)."""
    names: set[str] = set()
    for p in built.rglob("*"):
        if p.is_file() and not p.is_symlink() and not (ws.source / p.relative_to(built)).exists():
            names |= _exported(b, p, ws)
    return names


def export_problems(ws: Workspace, built: Path) -> list[str]:
    """Every name that crosses an edge into this module, and that the old build exported, the module's artifact
    exports too. `built`: the source copy the old build ran in."""
    probs = []
    cs = [{**e, "kind": design.way_of(ws, e)} for e in callers.callers(ws)]
    for b in design.cards(ws):
        if not b.export_check:
            continue
        a = artifact(ws, b)
        if not a.exists():
            probs.append(f"{b.kind}: no {a} (build the module's {ws.profile.target.pkg_word} as {', '.join(b.build_types)}; see {b.rules})")
            continue
        surface = {shown(s) for e in cs if e["kind"] == b.kind for s in linkage.surface(ws, e, symbols=True)}
        if not surface:
            continue
        old = _old_exports(ws, b, built)
        if not old:                       # nothing to compare with: say so, never pass quietly
            probs.append(f"{b.kind}: could not read what the old build exports (`{b.export_check}` lists no names in "
                         f"any file source_build made in {built}), so the exports the callers use cannot be checked: "
                         "source_build must build the old library or objects the callers link")
            continue
        have, err = _export_check(b, a, ws)
        if err:
            probs.append(f"{b.kind}: `{b.export_check.format(artifact=a)}` failed: {err}")
            continue
        if missing := sorted(n for n in surface if covers(old, n) and not covers(have, n)):
            probs.append(f"{b.kind}: {a.name} does not export {len(missing)} names the callers use: {missing[:20]}")
    return probs


def shown(x: dict) -> str:
    """A surface entry's name as a linker and the export check see it: a member's class and name
    (`INIReader::Get`), else the name."""
    return (x.get("qualified") or [x["name"]])[0]


def missing_exports(ws: Workspace, text: str) -> list[str]:
    """Names a build could not link, or members a compile did not find, that the target must export (each
    boundary's missing_symbol_regex: group 1, or the groups cls and name)."""
    out = set()
    for b in design.cards(ws):
        for rx in [b.missing_symbol_regex] if isinstance(b.missing_symbol_regex, str) else b.missing_symbol_regex:
            for m in re.finditer(rx, text or "") if rx else ():
                g = m.groupdict()
                out.add(readable(f"{g['cls']}::{g['name']}" if g.get("cls") and g.get("name") else m.group(1)))
    return sorted(out)


def facade_headers(ws: Workspace) -> dict[str, str]:
    """The module's headers its callers need a facade of (a boundary with a facade_dir: binding), each -> the
    facade's path in the target repo (`<crate>/<facade_dir>/<the header's path>`): the headers that declare a name
    of a caller's surface that only such a kind carries (a C++ class's member, a mangled function)."""
    plain = {lk for b in linkage.boundaries() if not b.facade_dir for lk in b.linkages}
    nr = analyze.names.name_rules(ws)
    out: dict[str, str] = {}
    for e in callers.callers(ws):
        if (b := design.card_of(ws, e)) is None or not b.facade_dir:
            continue
        for x in linkage.surface(ws, e):
            f = x.get("file") or ""
            if f.endswith(analyze.names.rule_of(nr, f)["ifx"]) and (x.get("qualified") or linkage.of_entry(ws, x) - plain):
                out[f] = f"{_crate_dir(ws)}{b.facade_dir}/{f}"
    return dict(sorted(out.items()))


def _crate_dir(ws: Workspace) -> str:
    """The folder of the crate whose layer serves the callers (`<module>/`; one module: the crate of ROOT's
    exports, "" at the repo root)."""
    if ws.module:
        return f"{package(ws)['dir']}/"
    files = [x.get("file") for x in exports(ws)]
    crates = [c for f in files if isinstance(f, str) and (c := layout.package_of(f, layout.layer_dir(ws))) is not None]
    c = layout.most_common(crates) if crates else ""
    return f"{c}/" if c else ""


def facade_problems(ws: Workspace) -> list[str]:
    """Every facade header the callers need is in the target repo."""
    if miss := {h: f for h, f in facade_headers(ws).items() if not (ws.target / f).is_file()}:
        return [f"no facade header for {len(miss)} headers the callers still in the old language include: "
                + ", ".join(f"{h} (write {f})" for h, f in list(miss.items())[:10])
                + " — the edge kind's rules say what a facade holds"]
    return []


def sync_facades(ws: Workspace, copy: Path) -> list[str]:
    """Before a build of the callers: each facade header of this module and of the done modules, copied over the
    old header at the same path in `copy` (the callers compile against it unchanged). -> the headers copied."""
    top = ws.top
    wss = [ws] + [w for w in top.done_spaces() if w.module != ws.module]
    done = []
    for w in wss:
        for h, f in facade_headers(w).items():
            if (top.target / f).is_file() and (copy / h).parent.is_dir():
                shutil.copyfile(top.target / f, copy / h)
                done.append(h)
    return done


def export_unit(ws: Workspace) -> str | None:
    """The unit that owns the module's export layer: the files of ROOT's plan's "exports", else the layer files the
    boundary-designer named (a way that exports no name ROOT lists: a program, a module the callers import)."""
    files = [x.get("file") for x in exports(ws)]
    owners, _ = ownership(ws, moduletree.tree(ws), strict=False)
    return next((owners[f] for f in [*files, *design.layer_files(ws)] if f in owners), None)
