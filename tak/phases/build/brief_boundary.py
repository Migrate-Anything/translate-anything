"""The brief of a boundary-designer unit (phase `boundary`, one per module of a split repo, `root` otherwise): how
the code still in the old language reaches the new code (tak/boundary/design.py)."""

from __future__ import annotations

import json

from tak.boundary import design, linkage, publicapi
from tak.boundary.exportlayer import shown
from tak.phases.common.briefing import _common, last_said
from tak.profiles import cards
from tak.run import hints, sandbox
from tak.source import deps

SHAPE = """{"groups": [
  {"callers": ["<a caller's name, as listed below>", "..."],
   "way": "<how they reach the new code: c-abi, cgo-export, pyo3, jni, subprocess, ... | migrate_callers | none>",
   "why": "<only for none: why no layer is needed>",
   "layer_files": ["<a file of the layer, path in the target repo>"],
   "needs": ["<a package the layer needs, e.g. pyo3>"],
   "notes": "<how the layer works, for the planner and the implementers>",
   "build_cmd": "<the command, run in the target repo, that builds what the callers load, link or run>",
   "artifact": "<that file, relative to the target's build folder $TAK_TARGET_DIR; {package}: the package's name>",
   "link_flags": "<what a link line of the callers adds besides it, e.g. -lpthread>"}
]}"""

PROCESS = """
## When no way of the callers' language fits: run a program of the target

This way works for every pair of languages, with no card and no package: use it when nothing above fits, rather than
giving up the callers. The layer is two parts, both in `layer_files`:

1. A small program in the target language, built by the target build (`build_cmd`, `artifact`: its path under
   `$TAK_TARGET_DIR`, which every kept suite and mixed build command gets; a kept suite's command also gets its
   suite's folder as `$TAK_SUITE_DIR`). It reads one JSON object per line on
   stdin, `{"call": "<the old name>", "args": [...]}`, calls the new code, and writes one JSON object per line on
   stdout: `{"ok": <the result>}`, or `{"error": {"kind": "<the error's kind, as the old code named it>",
   "message": "<its text>"}}`. It runs until stdin ends, so the callers start it once, not once a call.
2. A thin shim in the callers' language that keeps the old names and signatures: each call writes one request line
   to the program and reads one reply, turns `ok` into the old return value and `error` into the old exception or
   error code.

The shim only converts and forwards; the work is the new code's. Values JSON cannot carry (a callback, a pointer the
caller keeps, a handle) need their own convention in your notes (e.g. a handle id the program keeps in a table).
"No layer can be built for this pair" is never a reason for `none` or `migrate_callers`.
"""


def _who(e: dict) -> str:
    if e.get("kept_suite"):
        return (f"the kept test suite `{e['kept_suite']}` (it runs as it is against the new code; its cases must pass "
                "as they did on the old code)")
    if e.get("native"):
        return f"the native group `{e['native']}` (code that stays in its language for good)"
    if e.get("public_api"):
        return ("programs outside the repo, through the public API the run keeps ("
                + ", ".join(e.get("headers", [])[:4] + e.get("libraries", [])[:2]) + ")")
    return (f"module `{e['from']}`, still in the old language until it is migrated later"
            + (" (found by the old build: its objects link these names)" if e.get("link_pair") else ""))


def _boundary_brief(ws, tree, uid, _r) -> str:
    cs = design.callers(ws)
    tgt, src = ws.langs[1], ws.langs[0]
    rows, draft, no_card = [], {}, []
    for c, es in cs.items():
        rows.append(f"- `{c}`: {_who(es[0])}\n")
        ents = [x for e in es for x in linkage.surface(ws, e)]
        lks = sorted(linkage.of_names(ws, ents))
        kinds = sorted({e.get("kind", "") for e in es})
        draft[c] = {"kind": kinds, "linkages": lks, "names": [shown(x) for x in ents[:60]],
                    **({"more_names": len(ents) - 60} if len(ents) > 60 else {})}
        if any(k not in cards.boundary_kinds() for k in kinds):
            no_card.append(f"`{c}`: no card of the kit carries its names ({', '.join(lks) or 'no linkage read'})")
    hints.offer(ws, "boundary.draft", draft, "tak/boundary/callers.py callers, tak/boundary/linkage.py edge_kind",
                "For each caller: the kind of the kit's cards that the draft gives it (the narrowest card whose "
                "callers' languages and linkages fit), the linkage of the names it uses (`c`: a C symbol; `cpp`: a "
                "mangled C++ name), and the names, read from the code's graph, the old build's objects and the public "
                "API. The names can miss some (a macro, a table the build writes) or hold a few too many.")
    offered = []
    for k in cards.boundary_kinds():
        b = cards.load_boundary(k, tgt)
        offered.append({"way": k, "summary": b.summary, "callers_in": b.caller_langs, "carries": b.linkages or "any",
                        "builds_for_this_target": cards.serves(b, tgt), "rules": str(b.rules),
                        "mixed_build": str(b.hybrid), **({"packages": b.crates} if b.crates else {}),
                        **({"with_no_package": b.std_only} if b.std_only else {})})
        if not cards.serves(b, tgt):
            no_card.append(f"the card `{k}` has no out face of {tgt} (its target.toml [[target.out_faces]])")
        if deps.std_only(ws) and b.crates and not b.std_only:
            no_card.append(f"the card `{k}` needs {b.crates}, and this run allows no package (std_only)")
    hints.offer(ws, "boundary.cards", offered, "profiles/boundaries/*/boundary.toml, the target's out face of the way",
                "The ways the kit has checks for. Naming one as your `way` gives the planner and the implementers its "
                "rules and the mixed build its checks (export lists, struct layouts), as advice. A way of your own is "
                "as good: your notes are then all they have.")
    ins = {s.lang: s.in_faces for s in ws.profile.sides if s.in_faces}
    shown_keys = ("way", "summary", "build_cmd", "artifact", "link_libs", "crates", "rules")   # not the runtime lists
    outs = [{k: f[k] for k in shown_keys if f.get(k)} for f in cards.target_faces(tgt)]
    if ins or outs:
        both = sorted({f["way"] for fs in ins.values() for f in fs} & {f["way"] for f in outs})
        hints.offer(ws, "boundary.faces",
                    {"how_the_callers_language_calls_out": ins, "how_the_target_is_called": outs, "matching": both},
                    "profiles/langs/<lang>/lang.toml [[source.in_faces]], profiles/targets/<target>/target.toml "
                    "[[target.out_faces]]",
                    "How code of the callers' language usually calls another language, and how code of the target is "
                    "usually called. A way in both lists is a layer the two can share; its build words are a draft of "
                    "yours. None matching: a way of your own, or the program of the section below.")
    if no_card:
        hints.offer(ws, "boundary.no_card", no_card, "what the kit's cards cannot do here (once, three stops of the "
                    "run before the plan)", "Where the kit's cards do not fit: a way of your own is needed there, or "
                    "the callers move too.")
    if pub := sorted(publicapi.names(ws)):
        hints.offer(ws, "boundary.public_api", pub[:400], "tak/boundary/publicapi.py (kept headers, the old shared "
                    "libraries)", "The public API names the run keeps: programs outside the repo call them.")
    rc = ws.receipt(design.PHASE, uid) or {}
    where = f"module `{ws.module}`" if ws.module else "the code being migrated"
    return "".join([
        f"# How the code still in {src} reaches {where} once it is in {tgt}\n\n", _common(ws),
        (f"\nOnly part of the repo moves to {tgt}; what stays in {src} still calls the code that moves. Before the "
         "plan, you decide, for each caller below, how it reaches the new code. The planner then puts the layer you "
         "describe in a unit, the implementers write it, and the mixed build (the old build with the new code in "
         "place of the old) runs the repo's own tests through it: their cases must pass as they did on the old "
         "code. That run is the measure of your choice, not this answer.\n"),
        "\n## The callers\n\n", "".join(rows),
        ("\nRead each caller's code in the source repo: what it calls, how it is built and run. Group callers that "
         "reach the new code the same way.\n"),
        ("\n## What to decide\n\n"
         "- `way`: how the group reaches the new code. Examples: the target exports the same C functions (`c-abi`: "
         "a C test suite links them as before), cgo `//export`, a C++ bridge, JNI, a Python extension module (PyO3), "
         "the callers run a program of the target and talk to it on stdin and stdout (`subprocess`, below). Pick "
         "what the target can really build on this machine and what keeps the callers unchanged.\n"
         f"- `{design.MIGRATE}`: no layer; the callers should move to {tgt} too (a small test suite cheaper to "
         "translate than to bridge). A kept test suite moved this way no longer runs as it is: the run loses its "
         "strongest measure (the old code's own answers), so pick it for one only when most of its tests cannot run "
         "through any layer; some tests reading private state fail through the layer and are reported, they are no "
         "reason to move the whole suite. "
         + ("In a repo split into modules the module order already places the other parts: this is taken as "
            f"`{design.NONE}`.\n" if ws.module else "The analysis is then opened again once, for its analyst to "
            "change their role or strategy.\n")
         + f"- `{design.NONE}`: these callers need no layer (they run the program the target build makes anyway, "
         "not its functions; they only include a header of constants), with `why`. Never because no layer seems "
         "possible: the program way below always is.\n"
         "- `layer_files`: the layer's files in the target repo; ROOT's plan gives them to a unit, and they are the "
         "only place the target's forbidden patterns are allowed for the layer.\n"
         "- `needs`: packages the layer needs (ROOT's plan lists them in its extra_packages)"
         + (": this run allows none (std_only), so say how the layer works without them" if deps.std_only(ws)
            else "") + ".\n"
         "- `notes`: how the layer works and how the old build uses it, in plain words: the planner, the "
         "implementers and the mixed build's agent read them.\n"
         "- `build_cmd`, `artifact`, `link_flags`: how the layer is built, when it is built into a file the callers "
         "load, link or run (a library, a module, a program): the command, run in the target repo; the file, under "
         "the target's build folder `$TAK_TARGET_DIR`; what a link line adds. The mixed build, the kept suites' "
         "build and the export checks use these words. Their commands get " + sandbox.ENV_WORDS + ".\n"),
        PROCESS,
        (f"\n## What to write\n\n`{design.answer_path(ws)}` (JSON):\n\n```json\n{SHAPE}\n```\n\n"
         "Every caller above is in exactly one group, by its name as written above.\n"),
        last_said(rc),
        (f"\nFinish: `tak verify boundary --ws {ws.root}` must print \"ok\": true. You write only the answer file: "
         "never change the target or the source.\n"),
        (f"\nYour last answer: `{json.dumps(design.groups(ws))[:600]}`\n" if rc and design.groups(ws) else "")])
