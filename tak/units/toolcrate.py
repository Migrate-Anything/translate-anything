"""The package of a unit of phase gen: a code generator rewritten in the target (tak/units/gen.py) or a native group
built as it is (tak/boundary/native.py). Both are a crate of the target repo, written by one agent, with a commands
file tak fills and runs. This file holds what the two share: where the crate is and what it is named, the commands
file, and the first checks of `tak verify gen <unit>` (the manifest, std_only, the build). The checks before and
after them are each kind's own.

.tak/commands/<unit>.json  the agent's commands (a generator's: KEYS; a native group's: NATIVE_KEYS)
Holes: {dir} the crate, {name} its package, {target_dir} the target's build folder; a generator's commands also get
{out} and {inputs} (tak/units/gen.py).
"""

from __future__ import annotations

import json
import shlex
from dataclasses import dataclass
from pathlib import Path

from tak.core import checks, logs
from tak.core.util import NotJson, read_json
from tak.run import hints, sandbox, targetpkgs
from tak.run.ws import Workspace

PHASE = "gen"
KEYS = ("build", "old", "target", "target_out")       # a generator's commands
NATIVE_KEYS = ("build", "archive")                    # a native group's
HOLES = ("dir", "name", "target_dir", "out", "inputs")


@dataclass(frozen=True)
class Crate:
    """Where a kind's crates are: target/<folder>/<id>, package <folder>-<id>, unit <prefix><id>."""
    folder: str
    prefix: str

    def gid(self, uid: str) -> str:
        return uid.removeprefix(self.prefix)

    def crate_dir(self, ws: Workspace, uid: str) -> Path:
        return ws.top.target / self.folder / self.gid(uid)

    def package(self, uid: str) -> str:
        # the kit's own name for the package ({name} in the target's tool_build, tool_run, tool_archive); only a
        # target that has those commands builds such a package
        return f"{self.folder}-" + self.gid(uid).replace("_", "-")

    def rel(self, uid: str) -> str:
        """The crate's folder from the target repo's root, as the briefs and REPORT.md name it."""
        return f"{self.folder}/{self.gid(uid)}"


GEN = Crate("gen", "gen.")
NATIVE = Crate("native", "native.")


def crate(uid: str) -> Crate:
    return NATIVE if uid.startswith(NATIVE.prefix) else GEN


def crate_dir(ws: Workspace, uid: str) -> Path:
    return crate(uid).crate_dir(ws, uid)


def commands_path(ws: Workspace, uid: str) -> Path:
    """The commands the unit's agent gives for its crate (a generator's or a native group's)."""
    return ws.top.tak / "commands" / f"{uid}.json"


def keys_of(uid: str) -> tuple[str, ...]:
    return KEYS if uid.startswith(GEN.prefix) else NATIVE_KEYS


NO_OBJECT = ""      # what a commands file that is no JSON reads as: no dict (commands_problems), and not "no file"


def load_commands(ws: Workspace, uid: str):
    """The agent's commands (as written: a dict when it reads), or None when there is no file. A file that is no
    JSON reads as NO_OBJECT: the unit's check then says "is not a JSON object of commands", with the form and the
    draft, and the step of `tak next` that reads it for a unit out of tries goes on."""
    p = commands_path(ws, uid)
    if not p.is_file():
        return None
    try:
        return read_json(p, default=None)
    except NotJson:
        return NO_OBJECT


def commands_problems(uid: str, c) -> list[str]:
    """What the step that runs the commands cannot read (protocol)."""
    if not isinstance(c, dict):
        return ["is not a JSON object of commands"]
    out = [f"`{k}` is missing or empty" for k in keys_of(uid) if not (isinstance(c.get(k), str) and c[k].strip())]
    if isinstance(c.get("target_out"), str) and c["target_out"].strip() and "{input}" not in c["target_out"]:
        out.append("`target_out` names the file of one input: it holds {input} (`{input}.rs`)")
    return out


def target_mode(ws: Workspace) -> str:
    """The name of the target's language (rust, go): the folder of what a generator's `target` writes, and the
    draft's --emit."""
    return ws.top.profile.target.lang


def draft_commands(ws: Workspace, uid: str) -> dict:
    """The commands the kit's target profile drafts (tool_build, tool_run with the --emit command line, gen_out_ext;
    tool_archive for a native group): a hint, {} when the profile has no such field (or hints are off)."""
    if hints.off(ws):
        return {}
    t = ws.top.profile_hints.target
    if uid.startswith(GEN.prefix):
        run = (t.tool_run or "").strip()
        out = {"build": t.tool_build or "",
               "old": f"{run} --emit old --out {{out}} {{inputs}}" if run else "",
               "target": f"{run} --emit {target_mode(ws)} --out {{out}} {{inputs}}" if run else "",
               "target_out": f"{{input}}.{t.gen_out_ext}" if t.gen_out_ext else ""}
    else:
        out = {"build": t.tool_build or "", "archive": t.tool_archive or ""}
    return out if all(str(out.get(k) or "").strip() for k in keys_of(uid)) else {}


def fill(cmd: str, values: dict[str, str]) -> str:
    """A command with its holes filled; any other brace (a shell's ${X}, awk's {print}) stays."""
    for k in HOLES:
        if k in values:
            cmd = cmd.replace("{" + k + "}", values[k])
    return cmd


def values(ws: Workspace, uid: str, quote: bool = True) -> dict[str, str]:
    """The holes of a unit's commands; `quote`: for a shell command (a glob is read unquoted)."""
    q = shlex.quote if quote else str
    c = crate(uid)
    return {"dir": q(str(c.crate_dir(ws, uid))), "name": c.package(uid),
            "target_dir": q(str(sandbox.target_dir(ws.top)))}


def commands_error(ws: Workspace, uid: str, c) -> str | None:
    """The protocol error of a unit's commands file (gen.commands_shape), with the draft to start from; None: readable."""
    p = commands_path(ws, uid)
    probs = ["there is no such file"] if c is None else commands_problems(uid, c)
    if not probs:
        return None
    d = draft_commands(ws, uid)
    return checks.fail(ws, "gen.commands_shape", uid,
                       f"{p}: " + "; ".join(probs) + f". It is a JSON object of {', '.join(keys_of(uid))} (the brief "
                       "says what each one is)" + (f"; the kit's profile drafts {json.dumps(d)}" if d else ""))


def manifest(top: Workspace, uid: str, d: Path) -> None:
    """Advice when the crate has no manifest of the target's packages."""
    t = top.profile.target
    if t.manifest and not (d / t.manifest).is_file():
        checks.fail(top, "gen.manifest", uid, f"no {t.manifest} in {d}: the target's {t.pkg_word}s have one")


def foreign(top: Workspace, uid: str, d: Path, tail: str = "") -> list:
    """std_only (the user's word: it fails the unit): an error for each package the crate depends on."""
    return [checks.fail(top, "std_only", x, f"{x}: this run allows no package (std_only){tail}", unit=uid)
            for x in targetpkgs.foreign_packages(top, d) or []]   # not measured: unmeasured.py says so


def build(top: Workspace, uid: str, c: dict, vals: dict[str, str], env: dict) -> dict | None:
    """Runs the crate's `build` command in the target repo: the failed receipt when it fails, else None."""
    cmd = fill(c["build"], vals)
    r = sandbox.sh(cmd, top.target, env)
    if r["exit_code"] == 0:
        return None
    kind = crate(uid).folder
    return top.write_receipt(PHASE, uid, False, {"errors": [checks.fail(
        top, "gen.build", uid, f"`{cmd}` failed: "
        f"{logs.keep(top, kind, f'{kind}:build', r['stderr'] or r['stdout'], 3000, unit=uid)}")]})


def state(ws: Workspace, uid: str) -> tuple[dict, str]:
    """(the unit's receipt, {} for none; its state in REPORT.md)."""
    r = ws.top.receipt(PHASE, uid) or {}
    return r, "ok" if r.get("ok") else "not checked" if not r else "failed"
