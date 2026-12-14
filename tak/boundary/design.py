"""How the code still in the old language reaches the new code: the boundary-designer's answer.

When only part of a repo moves, what stays in the old language still calls what moved: a module done later, a kept
test suite (run as it is on the new code), a native group (code that stays in C or asm for good), programs outside
the repo through the public API. These are the callers (tak/boundary/callers.py). Before the plan, one agent says,
for each group of callers, how they reach the new code: the `way` (free words: `c-abi`, `cgo-export`, `pyo3`,
`subprocess`...; `migrate_callers`: move the callers too; `none`: no layer, with `why`), the files of the layer in the
target repo, the packages it needs, how the layer is built (the command, the file the callers load or link, the link
line's libraries), and notes for the planner and the implementers. When no way of the callers' language fits, the
brief's protocol part (kept with hints off) gives one that always does: a program of the target that the callers run,
one JSON line in and one out; "no layer can be built" is never a reason to drop a kept suite.

The kit's boundary cards (profiles/boundaries/<kind>) and the languages' faces (the source's in faces, the target's
out faces: tak/profiles/cards.py) are hints: the kind `edge_kind` drafts for each caller, and a card's rules and checks
when a `way` is the card's name, its target half from the target's out face of that way. tak checks only that the
answer can be read, that every caller is in exactly one group (protocol), and, in a std_only run (the user's word),
that no way needs a package; what a card says against the answer is advice (lint). The answer's build words come first: the mixed build, the kept suites' build and the export checks read
them (build_of), the target's out face of the way only when the answer says none. The new code is measured by the
mixed build and the kept suites, which run the agents' own commands against the old code's results.

The answer: `.tak/boundary/<module|root>.json`
    {"groups": [{"callers": ["<a caller's `from`>", ...], "way": "<words>", "why": "<for none>",
                 "layer_files": ["<path in the target repo>"], "needs": ["<package>"], "notes": "<how>",
                 "build_cmd": "<builds what the callers use>", "artifact": "<that file, under the build dir>",
                 "link_flags": "<libraries the link line adds>"}]}
"""
from __future__ import annotations

import json
import weakref
from pathlib import Path, PurePosixPath

from tak.boundary import callers as callers_
from tak.boundary import linkage, linksurface
from tak.core import checks
from tak.core.paths import glob_path
from tak.core.util import NotJson, TakError, json_sha, mtime, read_json, write_json
from tak.profiles import cards as profile_cards
from tak.profiles.cards import target_face
from tak.run.ws import Workspace
from tak.source import deps
from tak.units.plannames import package

PHASE = "boundary"
MIGRATE = "migrate_callers"
NONE = "none"
BUILD_KEYS = ("build_cmd", "artifact", "link_flags")    # a group's build words; {package}: the module's
                                                         # package name
FACE_BUILD = {"build_cmd": "build_cmd", "artifact": "artifact", "link_flags": "link_libs"}   # -> the out face's key


def uid(ws: Workspace) -> str:
    return ws.module or "root"


def answer_path(ws: Workspace) -> Path:
    return ws.top.tak / "boundary" / f"{uid(ws)}.json"


# ---------------------------------------------------------------- the callers
def callers(ws: Workspace) -> dict[str, list[dict]]:
    """Each caller (its `from`, the id the answer names it by) -> its edges into this module."""
    out: dict[str, list[dict]] = {}
    for e in callers_.callers(ws):                   # (through its module: tests replace it)
        out.setdefault(e["from"], []).append(e)
    return out


def needed(ws: Workspace) -> bool:
    return bool(callers(ws))


# ---------------------------------------------------------------- reading the answer
def shape_problems(a) -> list[str]:
    """What the steps after cannot read."""
    if not isinstance(a, dict) or not isinstance(a.get("groups"), list):
        return ['the answer is {"groups": [...]}']
    probs = []
    for i, g in enumerate(a["groups"]):
        if not isinstance(g, dict):
            probs.append(f"groups[{i}] is not an object")
            continue
        if not isinstance(g.get("callers"), list) or not all(isinstance(c, str) for c in g["callers"]):
            probs.append(f'groups[{i}]: "callers" is a list of the callers\' names (their `from`)')
        if not isinstance(g.get("way"), str) or not g["way"].strip():
            probs.append(f'groups[{i}]: "way" names how these callers reach the new code (words: c-abi, '
                         f'cgo-export, pyo3, subprocess, ...; {MIGRATE}; {NONE})')
        elif g["way"] == NONE and not (isinstance(g.get("why"), str) and g["why"].strip()):
            probs.append(f'groups[{i}]: way "{NONE}" says "why" no layer is needed')
        for k in ("layer_files", "needs"):
            if k in g and not (isinstance(g[k], list) and all(isinstance(x, str) and x for x in g[k])):
                probs.append(f'groups[{i}]: "{k}" is a list of strings')
        if "notes" in g and not isinstance(g["notes"], str):
            probs.append(f'groups[{i}]: "notes" is text')
        for k in BUILD_KEYS:
            if k in g and not isinstance(g[k], str):
                probs.append(f'groups[{i}]: "{k}" is text')
    return probs


def read(ws: Workspace) -> dict | None:
    """The answer as written, None when there is none; TakError when its shape cannot be read."""
    p = answer_path(ws)
    if not p.exists():
        return None
    try:
        a = read_json(p)
    except NotJson as e:
        raise TakError(str(e)) from e
    if probs := shape_problems(a):
        raise TakError(f"{p}: {'; '.join(probs[:5])}")
    return a


def _answer(ws: Workspace) -> dict:
    """The answer when it can be read, else {} (the readers below fall back to the drafts)."""
    try:
        return read(ws) or {}
    except TakError:
        return {}


def groups(ws: Workspace) -> list[dict]:
    return _answer(ws).get("groups") or []


def group_of(ws: Workspace, e: dict) -> dict | None:
    return next((g for g in groups(ws) if e["from"] in g["callers"]), None)


def way_into(top: Workspace, module: str, e: dict) -> str:
    """The way an edge into another module reaches it (the final wire reads it at the repo level): that module's
    answer, else the drafted kind (linkage.draft_kind)."""
    try:
        a = read_json(top.tak / "boundary" / f"{module}.json", default=None)
        g = next((g for g in a["groups"] if e["from"] in g["callers"]), None)
        if g:
            return g["way"]
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return e.get("kind") or linkage.draft_kind(top, e)


def way_of(ws: Workspace, e: dict) -> str:
    """How a caller reaches the new code: the answer's way, else the kind the kit drafted for it (edge_kind)."""
    g = group_of(ws, e)
    return g["way"] if g else e.get("kind", "")


def layered(ws: Workspace, e: dict) -> bool:
    """The caller reaches the new code through a layer the target builds (not `none`, not `migrate_callers`)."""
    return way_of(ws, e) not in (NONE, MIGRATE)


def build_of(ws: Workspace, g: dict | None) -> dict[str, str]:
    """How a group's layer is built: the answer's build words, each one the answer leaves out from the kit's card of
    the way (its target half: the target's out face of that way, or what an old copy's card held itself), else from
    the target's out face of the way; all hints, none with hints off. {} for no layer. {package}: the package's name."""
    if not g or g.get("way") in (NONE, MIGRATE):
        return {}
    b = card(ws, g["way"])
    face = target_face(ws.langs[1], g["way"])
    out = {}
    for k in BUILD_KEYS:
        v = g.get(k) or (getattr(b, FACE_BUILD[k], "") if b else "") or face.get(FACE_BUILD[k]) or ""
        if isinstance(v, str) and v:
            out[k] = v
    return out


def builds(ws: Workspace) -> list[tuple[dict, dict[str, str]]]:
    """Each group with a layer the target builds into a file the callers load or link (its artifact), with its build.
    With no answer yet (or a run made before the boundary-designer): a group per card of the drafted kinds (cards)."""
    gs = groups(ws) or [{"callers": [], "way": b.kind} for b in cards(ws)]
    return [(g, b) for g in gs if (b := build_of(ws, g)).get("artifact")]


def card(ws: Workspace, way: str):
    """The kit's card of that name (a Boundary, for this target: the target half from its out face of the way), or
    None: a way of the agent's own, or hints off (the run's copy of the profiles has no boundaries then). The
    answer's build words for that way stand in for the face's (build_of)."""
    if way not in profile_cards.boundary_kinds():
        return None
    b = profile_cards.load_boundary(way, ws.langs[1])
    g = next((g for g in groups(ws) if g["way"] == way and any(g.get(k) for k in BUILD_KEYS)), None)
    for k in BUILD_KEYS if g else ():
        if g.get(k):
            setattr(b, FACE_BUILD[k], g[k])
    return b


def card_of(ws: Workspace, e: dict):
    return card(ws, way_of(ws, e))


def cards(ws: Workspace) -> list:
    """The cards of the ways chosen for this module (one per name): their rules, checks and globs apply. Cheap (the
    config reads it): the answer's ways; with no answer yet, the kinds drafted for the edges and the kept suites."""
    if gs := groups(ws):
        ways = {g["way"] for g in gs}
    else:
        ways = callers_.kept_caller_kinds(ws)
        if ws.module:                        # (the edges between modules: a module only)
            ways |= {linkage.draft_kind(ws, e) for e in linksurface.all_edges(ws)
                     if e["to"] == ws.module and not e.get("deferred")}
    return [card(ws, k) for k in sorted(ways & set(profile_cards.boundary_kinds()))]


def layer_files(ws: Workspace) -> list[str]:
    return sorted({f for g in groups(ws) if g["way"] not in (NONE, MIGRATE) for f in g.get("layer_files") or []})


# workspace -> (what the answer was read from, the globs): one reading per workspace object and state of the files
_ALLOWED: weakref.WeakKeyDictionary = weakref.WeakKeyDictionary()


def _kept_export_globs(top: Workspace) -> list[str]:
    """A kept test suite that calls the code through a layer, or a public API the run keeps
    (tak/boundary/publicapi.py), needs that layer, which may hold what the target forbids elsewhere (unsafe):
    the layer files the boundary-designer named, and, for a way that is one of the kit's
    cards, the card's folders in any crate. Cached on tests.json, the delivery contract and its baseline,
    `public_api`, the boundary answer."""
    p = top.tak / "analyze" / "tests.json"
    ans = top.tak / "boundary" / "root.json"
    key = (str(p), mtime(p), mtime(top.tak / "rules" / "DELIVER.toml"), mtime(top.tak / "deliver" / "baseline"),
           json.dumps((top.state.get("config") or {}).get("public_api")), mtime(ans))
    if _ALLOWED.get(top, (None, []))[0] != key:
        _ALLOWED[top] = (key, [])          # (no loop: a call from inside `cards` that comes back here sees the
                                           # key already set and gets this empty list)
        _ALLOWED[top] = (key, [*layer_files(top), *(f"**/{g}" for b in cards(top) for g in b.unsafe_allowed_in)])
    return _ALLOWED[top][1]


def forbidden_allowed_in(ws: Workspace) -> list[str]:
    """The globs of the target's files where the target's forbidden patterns are allowed: the run's config
    (`forbidden_allowed_in`), the export layer of the whole run (`_kept_export_globs`), and, for a module of a
    split repo, its own export layer, which callers in the old language use (c-abi: unsafe)."""
    top = ws.top
    out = top.config["forbidden_allowed_in"]
    if extra := _kept_export_globs(top):
        out = [*out, *(g for g in extra if g not in out)]
    if ws.module:
        extra = [*layer_files(ws), *(f"{package(ws)['dir']}/{g}" for b in cards(ws) for g in b.unsafe_allowed_in)]
        out = [*out, *(g for g in extra if g not in out)]
    return out


def forbidden_ok(ws: Workspace, f: str) -> bool:
    """The run allows the target's forbidden patterns in this file (`forbidden_allowed_in`)."""
    return any(glob_path(f, g) for g in forbidden_allowed_in(ws))


def needs(ws: Workspace) -> list[str]:
    return sorted({n for g in groups(ws) if g["way"] not in (NONE, MIGRATE) for n in g.get("needs") or []})


def notes_text(ws: Workspace) -> str:
    """The answer for the briefs of the plan and the code: each group's way, layer files, packages and notes, and the
    card's rules when the way is one of the kit's cards."""
    out = []
    for g in groups(ws):
        b = card(ws, g["way"])
        who = ", ".join(f"`{c}`" for c in g["callers"][:8]) + (" ..." if len(g["callers"]) > 8 else "")
        if g["way"] == NONE:
            out.append(f"- {who}: no layer ({g.get('why', '')}).\n")
            continue
        if g["way"] == MIGRATE:
            out.append(f"- {who}: no layer; the callers are to be migrated too (the analysis says how).\n")
            continue
        out.append(f"- {who}: way `{g['way']}`"
                   + (f"; layer files {', '.join(f'`{f}`' for f in g.get('layer_files') or [])}"
                      if g.get("layer_files") else "")
                   + (f"; packages it needs: {', '.join(g['needs'])} (ROOT's plan lists them in extra_packages)"
                      if g.get("needs") else "")
                   + (f". {g['notes'].strip()}" if (g.get("notes") or "").strip() else "")
                   + (f" Built by `{bw['build_cmd']}`" if (bw := build_of(ws, g)).get("build_cmd") else "")
                   + (f"{'; it' if bw.get('build_cmd') else ' It'} makes `$TAK_TARGET_DIR/{bw['artifact']}`"
                      if bw.get("artifact") else "")
                   + (f"; link lines add `{bw['link_flags']}`" if bw.get("link_flags") else "")
                   + ("." if bw else "")
                   + (f" The kit has a card of this way: {b.summary}; its rules (a hint): `{b.rules}`." if b else "")
                   + "\n")
    if not out:
        return ""
    return ("How the code still in the old language reaches this code (the boundary-designer's answer, "
            f"`{answer_path(ws)}`):\n" + "".join(out))


def pointer_text(ws: Workspace) -> str:
    """One line in place of notes_text, for a brief whose unit owns no layer file: that there is an answer, where it
    is, its ways and the layer's files. "" when there is no answer."""
    gs = groups(ws)
    if not gs:
        return ""
    ways = sorted({g["way"] for g in gs if g["way"] not in (NONE, MIGRATE)})
    fs = layer_files(ws)
    return ("How the code still in the old language reaches this code: the boundary-designer's answer, "
            f"`{answer_path(ws)}` ({len(gs)} groups of callers"
            + (f"; ways {', '.join(f'`{w}`' for w in ways)}" if ways else "; no layer")
            + (f"; layer files {', '.join(f'`{f}`' for f in fs[:10])}{' ...' if len(fs) > 10 else ''}" if fs else "")
            + "). Read it when your work comes near a layer file or a name those callers use.\n")


# ---------------------------------------------------------------- the check
def _fail(probs: list, ws: Workspace, check: str, text: str) -> None:
    checks.add(probs, ws, check, uid(ws), text)


def verify(ws: Workspace) -> dict:
    """Check the boundary-designer's answer: it can be read and names every caller once (protocol), and no way needs
    a package when the run allows none (std_only, the user's word); what the kit's cards say against it is advice."""
    probs: list = []
    cs = callers(ws)
    try:
        a = read(ws)
    except TakError as e:
        _fail(probs, ws, "boundary.shape", str(e))
        return ws.write_receipt(PHASE, uid(ws), False, {"errors": probs})
    if a is None:
        _fail(probs, ws, "boundary.shape", f"no answer at {answer_path(ws)}")
        return ws.write_receipt(PHASE, uid(ws), False, {"errors": probs})
    seen: dict[str, int] = {}
    for g in a["groups"]:
        for c in g["callers"]:
            seen[c] = seen.get(c, 0) + 1
    if miss := sorted(set(cs) - set(seen)):
        _fail(probs, ws, "boundary.callers", f"{len(miss)} callers are in no group: {miss[:10]}")
    if twice := sorted(c for c, n in seen.items() if n > 1):
        _fail(probs, ws, "boundary.callers", f"callers in more than one group: {twice[:10]}")
    if odd := sorted(set(seen) - set(cs)):
        _fail(probs, ws, "boundary.callers", f"no such caller (the brief lists each by its name): {odd[:10]}")
    for g in a["groups"]:
        for f in g.get("layer_files") or []:
            pp = PurePosixPath(f)
            if pp.is_absolute() or ".." in pp.parts:
                _fail(probs, ws, "boundary.files", f"layer file `{f}`: a path inside the target repo, relative")
    _std_only(probs, ws, a)
    _advice(ws, a, cs)
    h = json_sha(a, 12)
    return ws.write_receipt(PHASE, uid(ws), not probs, {"errors": probs, "hash": h,
                                                         "ways": sorted({g["way"] for g in a["groups"]})})


def _std_only(probs: list, ws: Workspace, a: dict) -> None:
    """A std_only run allows no package from outside the workspace: no way of the answer needs one, by its `needs` or
    by the kit's card of that way (a card with a std_only form has a way without its packages)."""
    if not deps.std_only(ws):
        return
    for g in a["groups"]:
        w = g["way"]
        if g.get("needs") and w not in (NONE, MIGRATE):
            _fail(probs, ws, "boundary.std_only",
                  f"this run allows no package from outside the workspace (std_only), and way `{w}` needs "
                  f"{g['needs']}: pick a way that needs none, or leave `needs` empty and say how in `notes`")
        b = card(ws, w)
        if b is not None and b.crates and not b.std_only:
            _fail(probs, ws, "boundary.std_only",
                  f"the kit's card of way `{w}` needs {b.crates} and this run allows none (std_only): pick a way "
                  "that needs none")


def _advice(ws: Workspace, a: dict, cs: dict[str, list[dict]]) -> None:
    """What the kit's cards say against the answer: advice, never an error."""
    tgt = ws.langs[1]
    for g in a["groups"]:
        w = g["way"]
        if w == MIGRATE and ws.module:
            checks.fail(ws, "boundary.migrate_split", uid(ws),
                        f"`{MIGRATE}` in a repo split into modules: the callers {g['callers'][:6]} are other parts of "
                        "the repo, which the module order already places; nothing reaches them now (taken as "
                        f"`{NONE}`, the warnings book says so)")
        b = card(ws, w)
        if b is None:
            continue
        if not profile_cards.serves(b, tgt):
            checks.fail(ws, "boundary.card_target", uid(ws),
                        f"way `{w}` is the kit's card, and {tgt} has no out face of it (its target.toml "
                        "[[target.out_faces]]): its rules may not fit; your notes say how it works here")
        ents = [x for c in g["callers"] for e in cs.get(c, []) for x in linkage.surface(ws, e)]
        lks = linkage.of_names(ws, ents)
        if ents and not linkage.carries(b, lks):
            odd = [linkage.qualified(ws, x)[:1] or [x["name"]] for x in ents if linkage.of_entry(ws, x) - set(b.linkages)]
            checks.fail(ws, "boundary.kind", uid(ws),
                        f"the kit's card of way `{w}` carries {', '.join(b.linkages)} names only, and these callers "
                        f"use {', '.join(sorted(lks))} names ({', '.join(o[0] for o in odd[:6])})")


def accept(ws: Workspace) -> None:
    """Out of tries: an answer that can be read is taken; callers it leaves out reach nothing (`none`), names it
    does not know are left out. Raises when it cannot be read."""
    a = read(ws)
    if a is None:
        raise TakError("no answer")
    cs = callers(ws)
    named = set()
    for g in a["groups"]:
        g["callers"] = [c for c in g["callers"] if c in cs and c not in named]
        named |= set(g["callers"])
    a["groups"] = [g for g in a["groups"] if g["callers"]]
    if miss := sorted(set(cs) - named):
        a["groups"].append({"callers": miss, "way": NONE, "why": "the boundary-designer gave no way for them"})
    write_json(answer_path(ws), a)


def draft(ws: Workspace) -> None:
    """No answer to read: the kit's draft, a group per drafted kind that has a card (the kit's card says how, its
    build words from the target's out face of that way), the rest `none`."""
    by: dict[str, list[str]] = {}
    for c, es in callers(ws).items():
        k = es[0].get("kind", "")
        by.setdefault(k if k in profile_cards.boundary_kinds() else NONE, []).append(c)
    gs = [{"callers": cs, "way": k, **({"why": "no answer, and the kit has no card that carries these callers"}
                                       if k == NONE else {"notes": "the kit's draft (no answer was given)",
                                                          **build_of(ws, {"way": k})})}
          for k, cs in sorted(by.items())]
    write_json(answer_path(ws), {"groups": gs})


def migrating(ws: Workspace) -> list[str]:
    """The callers a one-module repo's answer says to migrate too (a split repo: none, the module order holds)."""
    if ws.module:
        return []
    return sorted({c for g in groups(ws) if g["way"] == MIGRATE for c in g["callers"]})


def migrate_files(ws: Workspace, who: list[str]) -> list[str]:
    """What the analyst changes for those callers: their files (a kept suite's path, a native group's files)."""
    out = []
    cs = callers(ws)
    for c in who:
        for e in cs.get(c, []):
            if e.get("kept_suite"):
                out.append(f"the kept test suite `{e['kept_suite']}`: its strategy (translate it, or drop it)")
            elif e.get("native"):
                out.append(f"the native group `{e['native']}`: its files' role (migrate them)")
            elif e.get("public_api"):
                out.append("the public API the run keeps: the config `public_api`, or the delivery contract's keep")
            else:
                out.append(f"`{c}`")
    return sorted(set(out))


def key(ws: Workspace) -> str:
    return json_sha(migrating(ws), 16, alg="sha1", sort_keys=False)
