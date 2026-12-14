"""The target's code formatted by its language's own formatter, once at the start of each test round.

A delivery contract, a reviewer or a user may ask that the code be formatted the language's way (`gofmt -l`,
`cargo fmt --check`, `prettier --check`). Formatting is
mechanical and does not change what the code does, so tak runs it itself, on every code file of the target (test
files too, which no fixer may edit), before the round's code is committed: every round measures formatted code, and
the delivery copies it.

The command is the target recipe's `format.cmd` (tak runs only the recipe's commands:
this one writes into the code it delivers); the profile's `fmt_fix` (`gofmt -w {files}`) is its draft, and the
command itself while no recipe is frozen. A recipe with none, or a run with hints off and no recipe, formats nothing,
and a failure of a contract's formatting check still goes back to the unit that owns the file, through the round's
measure of the contract (tak/testing/deliver/rounds.py). A command that fails (its tool not installed, a file it cannot
read) is a note with the command's own words, never a stop; tak does not read the command for its tool's name.
"""

from __future__ import annotations

import shlex

from tak.core.util import run
from tak.run.ws import Workspace
from tak.testing.target import tfiles

BATCH = 200            # files per call, so a big target's command line stays short


def command(ws: Workspace) -> str:
    return (getattr(ws.profile.target, "fmt_fix", "") or "").strip()


def code_files(ws: Workspace) -> list[str]:
    """The target's code files (its files as tak reads them, tak/testing/target/tfiles.py `listed`, with a code file ending)."""
    exts = tuple(ws.profile.target.exts or ())
    if not exts:
        return []
    return [f for f in tfiles.listed(ws) if f.endswith(exts) and (ws.target / f).is_file()]


def fix(ws: Workspace) -> dict:
    """Format the target's code files with the recipe's `format.cmd`. {ran, files, errors}; ran false (with why)
    when there is no command or no file."""
    cmd = command(ws)
    if not cmd:
        return {"ran": False, "why": "the target's recipe has no format command"}
    files = code_files(ws)
    if not files:
        return {"ran": False, "why": "no code file"}
    errors = []
    for i in range(0, len(files), BATCH):
        part = files[i:i + BATCH]
        line = cmd.replace("{files}", " ".join(shlex.quote(f) for f in part))
        r = run(["sh", "-c", line], cwd=ws.target, timeout=600)
        if r.returncode != 0:
            errors.append(f"`{line[:200]}` exits {r.returncode}: {(r.stderr or r.stdout)[-600:]}")
    if errors:
        msg = ("the format command could not format every file (its tool not installed, or a file that does not "
               "parse, left as it is): " + errors[0][:800])
        ws.note(msg, once=True)
    return {"ran": True, "files": len(files), **({"errors": len(errors)} if errors else {})}
