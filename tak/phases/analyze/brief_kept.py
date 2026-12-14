"""The brief of a kept test suite (unit `kept.<suite>`, sent right after the analysis): the source's own tests, built
and run as they are, first against the old code and then against the new."""

from __future__ import annotations

from tak.boundary import design, layout
from tak.boundary.callers import kept_callers
from tak.boundary.exportlayer import facade_headers
from tak.phases.common.briefing import _common
from tak.run import hints, sandbox
from tak.source.analyze import keptbook
from tak.testing import (
    kept,
    keptskip,
    schemas,
)

# The compatibility layer must provide the names used by a kept suite.
# "names their cases in target.json's `not_built`": the cases of a file left out had no place to be named, so they
# came back to a fixer each round as a command that stopped part way. A change of the protocol (where the agent
# writes), not of a judgment; not measured: no old run has a suite with such a file among its cases.
PUBLIC_NAMES_NOTE = ("The old tests use the old code's public classes, types and functions: they build them, check "
                     "the type or class of what they return, replace a method with a test double (a stub, a mock). "
                     "The layer gives those same names in the old language around the new code; an empty class or a "
                     "stub in their place makes those tests fail without measuring the new code. A test file that "
                     "uses what the old code hides from its users (members marked internal or private, reached "
                     "through a friend or InternalsVisibleTo-like opening) cannot build against the layer: where one "
                     "such file stops the whole test build, the suite's target build leaves that file out and target.json "
                     "names its cases in `not_built` ([{\"cases\": [ids] or \"match\": \"<regex of ids>\", "
                     "\"files\": [...], \"why\": ...}]); those cases count as not passed, no fixer gets them, and "
                     "the rest of the suite runs. Never leave the whole suite unbuilt for a few such files.\n")


def suite_files_note(ws, s: dict) -> str:
    """Describe where kept-suite files live and how commands resolve paths to them."""
    return (f"A file you write for this suite (a runner script, a wrapper the tests call) goes in "
            f"`{keptbook.suite_dir(ws, s)}`. Every command of the suite gets that folder as `$TAK_SUITE_DIR`: reach "
            "the file as `\"$TAK_SUITE_DIR/<file>\"`, never by a path out of the copy the command runs in "
            "(`../<file>`). tak builds each side in a fresh copy, and the copy's place changes (a test round, a "
            "fixer's check, the final wire); the check of your work builds it in a folder that holds nothing else. "
            f"The folders every command of the suite gets: {sandbox.ENV_WORDS}.\n")


def _kept(ws, tree, uid) -> str:
    s = keptbook.suite_of_uid(ws, uid)
    if uid == keptbook.target_uid(s):
        return _kept_target(ws, s, uid)
    cfg = keptbook.config_path(ws, s)
    base = ws.receipt("tests", keptbook.baseline_uid(s))
    if rx := keptskip.skip_regex(ws):
        hints.offer(ws, "kept.skip_words", rx.pattern, "the source profile's skip_words (else the kit's list)",
                    "words a runner often prints for a test it skipped (a skipped test is no pass): how THIS runner "
                    "says it is your config's `\"skipped\"` regex; tak only advises (kept.skip) on lines with these "
                    "words that many cases print")
    where = ("each module's mixed build (the old build with the module's new code in it) and the final check, when "
             "every module is in the target language" if keptbook.split_repo(ws) else
             "the tests phase, once the target code is written (another unit writes it)")
    return "".join([
        f"# Kept test suite `{s['path']}`\n", _common(ws),
        (f"\nThe source analysis keeps this suite of the source's own tests ({s.get('strategy')}; it drives the code "
        f"through: {s.get('drives')}; runner: {', '.join(s.get('runner') or [])}): it runs AS IT IS against the target "
        f"build, so the same tests check the old and the new code. Its reason: {s.get('reason')}\n\n"
        "This unit writes the suite's SOURCE half: how to build and run it on the old code. tak runs every case "
        "twice on the old code once (the expected outputs), and works out which module each case tests from its "
        f"`files`. No target code exists yet: how the suite is built against the target is written later, in {where}.\n\n"),
        (f"Its tests are in {len(s['paths'])} folders and files (the analysis joined suites that run the same "
         "way on one build: one `source_build` and the cases of all of them): "
         + ", ".join(f"`{x}`" for x in s["paths"][:40]) + (" ..." if len(s["paths"]) > 40 else "") + ".\n\n"
         if s.get("paths") else ""),
        # the format by a command, not by the kit's code file (the story and the counts: tak/testing/schemas.py)
        (f"Write `{cfg}` (its format: `{schemas.cmd('kept')}`). In short:\n"
         f"- `suite`: `{s['path']}`; `needs`: the commands it uses (on PATH).\n"
         "- `source_build`: builds the suite against the SOURCE, in a fresh copy of the source repo tak makes "
         "(never in the source repo itself). Leave `target_prebuild` and `target_build` out.\n"
         "  " + suite_files_note(ws, s) +
         "- `programs`: the files of that built copy which the target replaces, the program under test (the "
         "interpreter or tool the cases run, e.g. `[\"lua\"]`); `[]` only when the cases run test programs built "
         "from the old tests against the library. tak runs every case once more with each of them replaced by a "
         "program that does nothing (prints nothing, exits 0; then exits 1): a case that still passes is weak, "
         "its check cannot tell a right program from a wrong one, and it must be made strong.\n"),
        _kept_debug_note(ws, s),
        ("- `cases`, `expand`, `split`: how to run the suite and what passing means (`exit`: exits 0; `same`: the "
        "same stdout and exit code as the source). One case per test the suite has, so a failure points at one "
        "test; give each case the source test `files` it runs (tak routes a failure, and maps the case to a "
        "module, by them). A command runs in the root of its side's built copy, so the same command runs on the "
        "new build later.\n"
        "Read the suite's own runner (Makefile rules, scripts, CI config) and follow it: same inputs, same checks. "
        "Normalize what differs between runs (addresses, times, temp paths). `exit` is enough only when the command "
        "itself checks the output (a runner that compares it with the expected one); a script the program runs and "
        "that only asserts inside passes too when the program ignores it, so compare the output (`same`) there. A "
        "runner of the old repo must not run on the program under test (if it does nothing, the runner never runs "
        "and the case passes): run it with a copy of the source's build and hand it the program under test. A case "
        "whose output is only an error message on stderr: `same` with `\"stderr\": true`.\n"),
        kept.answer_note(ws, keptbook.baseline_path(ws, s)),
        f"\nThe last baseline on the source failed: {base['errors']}\n" if base and not base.get("ok") else "",
        (f"\nFinish: `tak verify kept {uid} --ws {ws.root}` must print \"ok\": true (the source side builds, the first "
        f"{kept.VERIFY_CASES} cases pass and are stable, or are answered in `cannot_run`). Then tak runs every case "
        "twice on the source (a case it ran before, with the same build and the same definition, is not run "
        "again).\n")])


def _kept_debug_note(ws, s: dict) -> str:
    """C code stays next to the migrated code: tak reads the struct layouts it uses from the old build's debug
    info."""
    if not layout.wanted(ws):
        return ""
    miss = layout.index(ws).get("missing_debug_info", {}).get(keptbook.sid(s))
    hint = layout.boundary(ws).debug_hint
    return ("- The old build must keep debug info" + (f": {hint}" if hint else "") + ". Code that stays reads the "
            "migrated code's structs straight from memory, and tak reads their sizes and field offsets from that "
            "debug info.\n"
            + (f"  The last build made {len(miss)} object files with no debug info, e.g. {miss[:3]}.\n"
               if miss else ""))


def _kept_target(ws, s: dict, uid: str) -> str:
    """A repo of one module: the kept suite's target half, once the target code exists."""
    return "".join([
        f"# Kept test suite `{s['path']}`: build it against the target\n", _common(ws),
        (f"\nThe source analysis keeps this suite of the source's own tests ({s.get('strategy')}; it drives the code "
        f"through: {s.get('drives')}): it runs AS IT IS against the target build, so the same tests check the old and "
        f"the new code. How it builds and runs on the source is in `{keptbook.config_path(ws, s)}` (do not change it: "
        "its cases ran on the source already, their outputs are the expected ones).\n\n"
        f"Write `{keptbook.target_path(ws, s)}`, with only these keys:\n"
        "- `target_prebuild`: runs in the target repo (e.g. a release build of the library or program); \"\" when "
        "not needed.\n"
        "- `target_build`: builds the SAME suite in another fresh copy of the source, against the target instead of "
        "the source code: link the target's library (from its build folder `$TAK_TARGET_DIR`), put its program where the "
        "suite's cases look for it, ... Do not compile the source code being migrated into the target side: the "
        "suite must test the target. The cases' commands then run in that copy, as they are.\n"
        + PUBLIC_NAMES_NOTE + suite_files_note(ws, s) +
        "If the target does not build yet in files you did not write, do not fix them: tak builds the target side in "
        "each test round, and its errors go to the units that own the code.\n"),
        _kept_link_note(ws, s),
        (f"\nFinish: `tak verify kept {uid} --ws {ws.root}` must print \"ok\": true (the file's shape, and, when "
         "the target builds, that target_build gives the same result in a copy in another folder).\n")])


def _kept_link_note(ws, s: dict) -> str:
    """A suite that calls the code through a layer reaches the new code the way the boundary-designer chose
    (tak/boundary/design.py); the kit's card of that way, when it is one, says how its library links (a hint)."""
    e = next((e for e in kept_callers(ws) if e["kept_suite"] == s["path"]), None)
    if not e:
        return ""
    g = design.group_of(ws, e)
    b = design.card_of(ws, e)
    said = ""
    if g:
        said = (f"\nThis suite reaches the new code by way `{g['way']}` (the boundary-designer's answer, "
                f"`{design.answer_path(ws)}`)" + (f": {g.get('why', '')}" if g["way"] == design.NONE else "")
                + (f". {g['notes'].strip()}" if (g.get("notes") or "").strip() else "")
                + (f" The layer's files: {', '.join(f'`{f}`' for f in g.get('layer_files') or [])}."
                   if g.get("layer_files") else "") + " Build target_build that way.\n")
    if b is None or not b.artifact:
        bw = design.build_of(ws, g)          # a way with no card: the answer's build words (or the target's face)
        if bw.get("artifact"):
            said += (f"The layer is built by `{bw.get('build_cmd') or 'the target build'}` into "
                     f"`$TAK_TARGET_DIR/{bw['artifact'].replace('{package}', '<package>')}`"
                     + (f" (link lines add `{bw['link_flags']}`)" if bw.get("link_flags") else "")
                     + ": use that file in target_build.\n")
        return said
    hints.offer(ws, "kept.card", f"{b.kind}: {b.summary}; the library to link: $TAK_TARGET_DIR/{b.artifact}; "
                f"build types {', '.join(b.build_types)}; rules `{b.rules}`", f"profiles/boundaries/{b.kind}",
                "How the kit's card of this way links a kept suite against the target.")
    return said + (f"\nThis suite calls the code through {b.kind} ({b.summary}). The target's plan exports what it calls "
            f"(ROOT's \"exports\"; the {ws.profile.target.pkg_word} builds as {', '.join(b.build_types)}): link that library "
            f"(`$TAK_TARGET_DIR/{b.artifact.replace('{package}', '<package>')}`) in target_build. If the target does not "
            "export it yet, still write the real build: the build error goes to the unit that owns the export layer.\n"
            + (f"Its C++ code includes headers a facade replaces ({', '.join(f'`{h}`' for h in fs)}): tak copies the "
               "facades over them in the copy target_build runs in; link the C++ standard library too.\n"
               if b.facade_dir and (fs := facade_headers(ws)) else ""))
