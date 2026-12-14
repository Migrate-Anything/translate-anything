"""Briefs of the gen phase: a code generator of the source repo rewritten in the target, and a native group that stays
in its language."""

from __future__ import annotations

from tak.boundary import linksurface, native
from tak.phases.common.briefing import (
    _common,
    _pair_prompt,
    last_failed,
)
from tak.run import hints as H
from tak.source import analyze, deps
from tak.source.analyze import keptbook
from tak.units import gen, toolcrate


def _commands_part(ws, uid: str, what: str) -> str:
    """How a gen or native unit gives the commands of its package (tak/units/toolcrate.py), the profile's draft as a
    hint."""
    pk = ws.profile.target.pkg_word
    if d := toolcrate.draft_commands(ws, uid):
        H.offer(ws, "gen.commands", d, "the target profile's tool_build, tool_run, gen_out_ext, tool_archive",
                f"commands that worked for other {ws.profile.target.lang} {pk}s; write your own when they do not fit")
    return (f"\nWrite the commands of the {pk} to `{toolcrate.commands_path(ws, uid)}`, a JSON object of strings: "
            + what + " Holes tak fills: `{dir}` its folder, `{name}` its package name, `{target_dir}` the target's build "
            "folder" + (", `{out}` the folder to write into, `{inputs}` the inputs (each quoted)"
                        if uid.startswith(gen.PREFIX) else "") + ". tak runs them as you wrote them.\n")


def _native(ws, uid) -> str:
    """The package of a native group: the code that stays in its language, built next to the target (tak/boundary/native.py)."""
    g = native.units(ws)[uid]
    built, skipped, told = native.built_split(ws, g)
    want = sorted({n for names in native.link(ws).get(native.gid(uid), {}).get("defines", {}).values()
                   for n in names})
    d = native.crate_dir(ws, uid)
    last = ws.receipt(native.PHASE, uid)
    olds = [str(keptbook.suite_dir(ws.top, s) / "source") for s in keptbook.baselined(ws.top)]
    return "".join([
        f"# Build the native group `{native.gid(uid)}` next to the target\n", _common(ws),
        f"\nThese files stay in {', '.join(g['langs'])} for good (role `boundary`): the target links them as they are, "
        f"built by a {ws.profile.target.pkg_word} of their own. Do not change or translate them.\n\n"
        f"1. Copy these files of the group as they are into `{d / 'c'}`, each at its path in the source (tak checks "
        "the bytes): " + ", ".join(f"`{f}`" for f in built) + "\n"
        + (f"   Do not compile the ones the old build does not compile here (another CPU or OS): "
           f"{', '.join(f'`{f}`' for f in skipped)}\n" if skipped else "")
        + ("" if told else "   (No old build was made, so every file of the group is listed: build what this "
                           "machine can.)\n") +
        f"2. Write the {ws.profile.target.pkg_word} `{d}` (package `{native.package(uid)}`, a member of the target workspace later): a "
        f"library whose build script compiles those files with the flags the old build used ({ws.profile.target.lang}: "
        + (ws.profile.target.std_only_native if deps.std_only(ws) and ws.profile.target.std_only_native else
           "the target's usual way to compile native code in a build") + "; the headers they include copied next to them; read the flags in the old build's files"
        + (f": {', '.join(f'`{o}`' for o in olds[:2])}" if olds else "") + "). When the old build makes a file "
        "from one of them first (a small tool of the repo turns a template into a header they include), the build "
        f"script does the same, with the tool's files from the repo copied into the {ws.profile.target.pkg_word}.\n"
        + (f"3. Its library must define the {len(want)} names the modules call: "
           f"{', '.join(f'`{n}`' for n in want[:30])}{' ...' if len(want) > 30 else ''}.\n" if want else ""),
        last_failed(last),
        _commands_part(ws, uid, f"`build` builds the {ws.profile.target.pkg_word} (run in the target repo); `archive` is a glob of the "
                       "library files the build makes (tak reads the names they define)."),
        (f"\nFinish: `tak verify gen {uid} --ws {ws.root}` must print \"ok\": true (the copies, the build, "
        f"`{linksurface.boundary(ws).export_check if linksurface.boundary(ws) else 'the library'}`).\n")])


def _generator(ws, tree, uid, _r) -> str:
    """A code generator of the source repo, rewritten in the target before any module (tak/units/gen.py)."""
    g = gen.units(ws)[uid]
    ins = gen.generators(ws)[g]
    want = gen.expected(ws, uid)
    res = analyze.base.resolved(ws.top)
    last = ws.receipt(gen.PHASE, uid)
    tgt = ws.profile.target.lang
    pk = ws.profile.target.pkg_word
    hook = gen.hook(ws, f"`{gen.package(uid)}`", uid)
    roles = sorted({res[f]["role"] for f in ins})
    pats = sorted({p for f in ins for p in analyze.base._patterns(res[f].get("output"))})
    text = "".join([
        f"# Rewrite the code generator `{g}` in {tgt}\n", _common(ws, rules=True),
        f"\nThe source repo makes {len(want)} files with its own generator `{g}` from {len(ins)} input files "
        f"({', '.join(roles)}; outputs {', '.join(f'`{p}`' for p in pats)}). The target cannot run the old generator, "
        f"so it is rewritten in {tgt} first, before any module: a module that used its files (they are `generated`, "
        "nobody translates them) gets the same tables from your generator, in its build.\n\n"
        f"1. Read `{ws.source / g}`: the parts that make these outputs. Read a few inputs and their outputs:\n"
        + "".join(f"   - `{f}` -> {', '.join(f'`{x}`' for x in outs) or '(made by the old build only)'}\n"
                  for f, outs in sorted(ins.items())[:12])
        + (f"   - ... {len(ins) - 12} more inputs: `tak verify gen {uid}` lists the ones that come out differently\n"
           if len(ins) > 12 else "") +
        f"2. Write the {pk} `{gen.crate_dir(ws, uid)}` (package `{gen.package(uid)}`, no workspace of its own: the "
        "target workspace lists it as a member later): a library that reads an input and makes its outputs, and a "
        "program around it with two ways to run it, on any number of inputs (paths from the source repo's root; "
        "it runs in the source repo):\n"
        "   - `old` writes, for each input, the files the old generator makes from it, at the same relative paths "
        "under the folder it is given, byte for byte the same (headers, hashes and blank lines the old one "
        "computes too).\n"
        f"   - `target` writes, for each input, one file of the same tables as {tgt} items, for the modules (each "
        f"one's {pk} {hook}). Make them what the module {pk}s need in place of the generated header (the bridge "
        "rules say how records a generated interface file fills are written).\n"
        "   Both read the inputs with the same code: `old` proves that reading is right. Choose the command line.\n"
        + _commands_part(ws, uid, f"`build` builds the {pk} (run in the target repo); `old` and `target` run the "
                         "program in the two ways above (run in the source repo); `target_out` is where `target` "
                         "puts the file of one input under `{out}`, with `{input}` for its path (`{input}.<ending>`). "
                         "`old` must make the files from the inputs: a command that copies the old files is no "
                         "rewrite.") +
        f"3. Write only what this repo uses: the old generator may do more (docs, other targets). The check below "
        f"tells you when something is missing. Keep the {pk} small and its dependencies few.\n",
        (f"\n`tak verify gen {uid} --ws {ws.root}` runs `build`, then `old` and `target` on all {len(ins)} inputs, "
        "and compares each file `old` wrote with the old generator's; it lists where each differs.\n"),
        last_failed(last),
        (f"\nThe source repo is `{ws.source}`: read it, never change it.\n"
        f"Finish: `tak verify gen {uid} --ws {ws.root}` must print \"ok\": true.\n")])
    _pair_prompt(ws, "gen")
    return text
