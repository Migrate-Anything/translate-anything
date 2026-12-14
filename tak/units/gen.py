"""Phase gen: the code generators that live in the source repo are rewritten
in the target language first, right after the old build is made and before any module. php-src's
build/gen_stub.php makes each extension's _arginfo.h from its .stub.php; Zend/zend_vm_gen.php makes the VM's
zend_vm_execute.h from zend_vm_def.h. A module that used those files gets the same tables from the new generator
(its build.rs), so no agent translates 55,000 lines of generated C by hand. The analyst chose this: an input entry
with "output" and its made files `generated`; translating the made files (`migrate`, the input `material`) is the
other way, and makes no unit here.

One unit per generator, `gen.<id>` (agent generator-porter), writes a crate in the target repo, gen/<id> (package
gen-<id>: a library its modules' build.rs call, and a program), and the commands that build and run it:
    .tak/commands/gen.<id>.json  {"build": "<cmd>", "old": "<cmd>", "target": "<cmd>", "target_out": "{input}.rs"}
  build       run in the target repo
  old         run in the source repo: writes into {out}, for each of {inputs}, the files the old generator makes
              from it, at the same relative paths
  target      run in the source repo: writes into {out} the same tables as target-language items, for the modules
  target_out  where `target` puts the file of one input, under {out} ({input}: its path from the repo root)
Holes: {dir} the crate, {name} its package, {target_dir} the target's build folder, {out}, {inputs} (each quoted).
The profile's tool_build, tool_run, gen_out_ext only draft these commands (a hint, `gen.commands`). tak checks, with
no LLM: the build passes, `old` makes every output the analysis maps to the inputs ("output" patterns) byte for byte
as the old generator made it (the file in git, else the old build's copy), and `target` writes a file for every
input. The commands run in the source repo, where the old files are: one that only copies them is advice
(gen.answer_named) and REPORT.md prints the `old` command.

.tak/gen/<id>/old/       tak: what `old` wrote at the last check
.tak/gen/<id>/<target>/  tak: what `target` wrote
"""

from __future__ import annotations

import shlex
from pathlib import Path

from tak.core import checks, logs
from tak.core.util import rmtree, slug
from tak.run import sandbox
from tak.run.ws import Workspace
from tak.source import analyze, deps
from tak.source.analyze import keptbook
from tak.units import toolcrate

PHASE = toolcrate.PHASE
PREFIX = toolcrate.GEN.prefix
gid, crate_dir, package, rel = toolcrate.GEN.gid, toolcrate.GEN.crate_dir, toolcrate.GEN.package, toolcrate.GEN.rel


def generators(ws: Workspace) -> dict[str, dict[str, list[str]]]:
    """In-repo generator -> its input files -> their outputs in git."""
    top = ws.top
    return {g: ins for g, ins in analyze.base.generator_inputs(top).items() if analyze.base.in_repo(top, g)}


def units(ws: Workspace) -> dict[str, str]:
    """Unit id (gen.<the generator's stem>) -> the generator."""
    out: dict[str, str] = {}
    for g in sorted(generators(ws)):
        base = slug(Path(g).name.split(".")[0]).lower().replace("-", "_").replace(".", "_") or "gen"
        uid, n = PREFIX + base, 2
        while uid in out:
            uid, n = f"{PREFIX}{base}_{n}", n + 1
        out[uid] = g
    # a unit dropped after its tries (no crate to read: tak/run/trust.py) is no member and no plan's business
    return {u: g for u, g in out.items() if ws.top.receipt_state(PHASE, u) != "unreadable"}


def gdir(ws: Workspace, uid: str) -> Path:
    return ws.top.tak / "gen" / gid(uid)


def _old_builds(ws: Workspace) -> list[Path]:
    """The kept suites' built source copies (the old build ran there)."""
    return [p for s in keptbook.baselined(ws.top) if (p := keptbook.suite_dir(ws.top, s) / "source").is_dir()]


def expected(ws: Workspace, uid: str) -> dict[str, Path]:
    """Each output the generator's inputs make -> the old generator's file: in git, else in the old build."""
    top = ws.top
    g = units(top)[uid]
    res = analyze.base.resolved(top)
    out: dict[str, Path] = {}
    builds = _old_builds(top)
    for f, outs in generators(top)[g].items():
        for x in outs:
            out[x] = top.source / x
        if not outs:
            for x in analyze.base.outputs_of(res[f], f):
                if hit := next((b / x for b in builds if (b / x).is_file()), None):
                    out[x] = hit
    return out


def out_pattern(ws: Workspace, uid: str = "") -> str:
    """Where `target` puts the file of one input ({input}): the unit's commands, else the draft, else ''."""
    for c in ((toolcrate.load_commands(ws, uid) if uid else None), toolcrate.draft_commands(ws, uid or PREFIX + "_")):
        if isinstance(c, dict) and isinstance(c.get("target_out"), str) and "{input}" in c["target_out"]:
            return c["target_out"]
    return ""


def out_name(ws: Workspace, inp: str, uid: str = "") -> str:
    """The file `target` writes for one input, under its {out}."""
    pat = out_pattern(ws, uid)
    return pat.replace("{input}", inp) if pat else f"<the file your `target` command writes for {inp}>"


def hook(ws: Workspace, gen_pkg: str = "the generator's package", uid: str = "") -> str:
    """How a module's build of this target uses the generator (the target's [target.generator] hook), holes filled for
    the brief: what a module's package `gets`/does with the inputs. A target with no table says so."""
    t = ws.top.profile.target
    if not t.generator.get("hook"):
        return ("has no declared way to use a generator in a build (the target profile has no [target.generator]): "
                "say in the plan how its build gets the file")
    return t.generator["hook"].format(unit=t.pkg_word, gen_pkg=gen_pkg, out=out_name(ws, "<input>", uid))


def hook_file(ws: Workspace) -> str:
    """The build file that holds the call (the target's generator hook_file), empty: none."""
    return ws.top.profile.target.generator.get("hook_file", "")


def _diff(want: bytes, got: bytes) -> str:
    """Where two files first differ, in a line a fixer can act on."""
    a, b = want.split(b"\n"), got.split(b"\n")
    for i, (x, y) in enumerate(zip(a, b), 1):
        if x != y:
            return f"line {i}: the old generator wrote {x[:160]!r}, yours {y[:160]!r}"
    return f"{len(a)} lines in the old file, {len(b)} in yours"


def _names_answer(cmd: str, want: dict[str, Path], olds: list[Path]) -> list[str]:
    """The old generator's files (or the old build's folders) a command names: it may only copy the answer."""
    return sorted({x for x in want if x in cmd} | {str(b) for b in olds if str(b) in cmd})


def verify_unit(ws: Workspace, uid: str) -> dict:
    top = ws.top
    g = units(top).get(uid)
    if g is None:
        return top.write_receipt(PHASE, uid, False, {"errors": [f"no in-repo generator for unit {uid}"]})
    d = crate_dir(top, uid)
    inputs = sorted(generators(top)[g])
    want = expected(top, uid)
    c = toolcrate.load_commands(top, uid)
    if err := toolcrate.commands_error(top, uid, c):
        return top.write_receipt(PHASE, uid, False, {"errors": [err]})
    if not d.is_dir() or not any(d.iterdir()):
        return top.write_receipt(PHASE, uid, False, {"errors": [f"no package at {d}"]})
    toolcrate.manifest(top, uid, d)
    if deps.std_only(top) and (foreign := toolcrate.foreign(top, uid, d)):
        return top.write_receipt(PHASE, uid, False, {"errors": foreign})
    olds = _old_builds(top)
    for k in ("old", "target"):
        if named := _names_answer(c[k], want, olds):
            checks.fail(top, "gen.answer_named", uid,
                        f"the `{k}` command names the old generator's files or the old build: {named[:5]}; it must "
                        "make them from the inputs, not copy them")
    vals = toolcrate.values(top, uid)
    env = sandbox.env(top, "target")
    if failed := toolcrate.build(top, uid, c, vals, env):
        return failed
    probs: list[str] = []
    runs = {}
    tm = toolcrate.target_mode(top)
    quoted = " ".join(shlex.quote(i) for i in inputs)
    for mode, k in (("old", "old"), (tm, "target")):
        out = gdir(top, uid) / mode
        rmtree(out, ignore_errors=True)
        out.mkdir(parents=True)
        cmd = toolcrate.fill(c[k], {**vals, "out": shlex.quote(str(out)), "inputs": quoted})
        r = runs[mode] = sandbox.sh(cmd, top.source, env)
        if r["exit_code"] != 0:
            probs.append(checks.fail(top, "gen.run", uid, f"`{k}` (`{cmd}`) exited {r['exit_code']}: "
                         f"{logs.keep(top, 'gen', f'gen:emit:{mode}', r['stderr'] or r['stdout'], 2000, unit=uid)}"))
    bad, same = [], 0
    if runs["old"]["exit_code"] == 0:
        for x, ans in sorted(want.items()):
            got = gdir(top, uid) / "old" / x
            if not got.is_file():
                bad.append(f"{x}: not written")
            elif (gb := got.read_bytes()) != (ab := ans.read_bytes()):
                bad.append(f"{x}: {_diff(ab, gb)}")
            else:
                same += 1
    if bad:
        probs.append(checks.fail(top, "gen.same", uid,
                                 f"`old` makes {len(bad)} of {len(want)} files differently from the old generator: "
                                 + "; ".join(bad[:25]) + (" ..." if len(bad) > 25 else "")))
    pat = c["target_out"]
    if runs[tm]["exit_code"] == 0 and (miss := [i for i in inputs
                                                if not (gdir(top, uid) / tm / pat.replace("{input}", i)).is_file()]):
        probs.append(checks.fail(top, "gen.target_out", uid,
                                 f"`target` wrote no <out>/{pat} for {len(miss)} inputs: {miss[:10]}"))
    no_answer = [i for i in inputs if not any(x in want for x in analyze.base.outputs_of(analyze.base.resolved(top)[i], i))]
    return top.write_receipt(PHASE, uid, not probs, {
        "errors": probs, "generator": g, "inputs": len(inputs), "outputs": len(want), "same": same,
        "commands": {k: c[k] for k in toolcrate.KEYS},
        **({"inputs_with_no_answer": no_answer[:50]} if no_answer else {})})


def section(ws: Workspace) -> list[str]:
    """REPORT.md: each generator rewritten in the target, and how many of the old outputs it makes the same."""
    us = units(ws)
    if not us:
        return []
    rows = ["## Code generators rewritten in the target", "",
            "| generator | package | inputs | outputs made the same | state |", "|---|---|---|---|---|"]
    olds = []
    for uid, g in sorted(us.items()):
        r, state = toolcrate.state(ws, uid)
        rows.append(f"| `{g}` | `{rel(uid)}` | {r.get('inputs', '?')} | {r.get('same', '?')}/"
                    f"{r.get('outputs', '?')} | {state} |")
        if cmd := (r.get("commands") or {}).get("old"):
            olds.append(f"- `{gid(uid)}`: `{cmd}`")
    if olds:        # the agent's own command made the old files: a reader sees whether it ran the new generator
        rows += ["", "The commands that made the old generator's files (run in the source repo):", ""] + olds
    return rows + [""]
