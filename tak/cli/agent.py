"""A unit's work: its brief, the files of its plan (own, who), the map and the team of an agent that leads, and the checks of its answer (verify, lint, build),
with what tak reads of the code (symbols, parse)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

from tak.cli import PROFILE_KINDS, done, targetcheck, who, ws_of
from tak.core.util import TakError, emit
from tak.driver import team
from tak.phases import table
from tak.run import recipe, runcopy, scratch, targetpkgs
from tak.source import moduletree
from tak.testing import readers, schemas
from tak.testing.target import symbols
from tak.testing.target.targetbuild import build
from tak.testing.translated.junit import TEST_PARSERS
from tak.units import workmap
from tak.units.plan import find_unit


def cmd_symbols(a, ws):
    """The items tak sees in a target file (tak/testing/target/symbols.py): what the review, the tests' maps
    and the library gaps read."""
    f = a.file
    p = Path(f)
    if p.is_absolute():
        try:
            f = p.resolve().relative_to(ws.target.resolve()).as_posix()
        except ValueError:
            raise TakError(f"{a.file} is not in the target tree {ws.target}") from None
    emit(symbols.file_items(ws, f))


def cmd_parse(a):
    """A reader tak has (tak/testing/readers.py), on a command's output (a file, or stdin): a test reader prints the
    common form of test results (tak/run/recipe.py), a list reader the tests it lists (no status; the repo's files
    not known yet), a build reader the errors. `--list`: every reader tak has. For a recipe-writer trying a reader."""
    if a.list:
        emit(readers.table())
        return
    row = readers.find(a.reader or "")
    if row is None:
        raise TakError(f"tak has no reader `{a.reader or ''}`; it has:\n" + "\n".join(
            f"{r['name']} ({r['kind']} reader, {'/'.join(r['sides'])})" for r in readers.table()))
    if row["kind"] == "packages":
        text = Path(a.file).read_text(errors="replace") if a.file else sys.stdin.read()
        try:
            rows = targetpkgs.common_packages(json.loads(text))
        except ValueError as e:
            raise TakError(f"not JSON: {e}") from e
        if rows is None:
            raise TakError('not the common form {"packages": [{"name", ...}]}')
        emit({"packages": rows})
        return
    text = Path(a.file).read_text(errors="replace") if a.file else sys.stdin.read()
    if row["kind"] == "test":
        emit(recipe.to_common(TEST_PARSERS[a.reader](text)))
    elif row["kind"] == "list":
        emit(readers.read_list(ws_of(a), a.reader, text))
    else:
        emit(readers.read_build(ws_of(a), a.reader, text, a.regex or ""))


def cmd_brief(a, ws):
    print(table.shown(ws, a.phase, a.id))


def cmd_schema(a):
    """A format text (tak/testing/schemas.py). It needs no run: the text is the kit's."""
    if not a.name:
        print("\n".join(schemas.TEXTS))
        return
    print(schemas.text(a.name), end="")


def cmd_build(a, ws):
    files = a.files or None
    if a.unit:
        if (u := find_unit(ws, moduletree.tree(ws), a.unit)) is None:
            raise TakError(f"unknown unit {a.unit}")
        files = u.owned_files
    res = build(ws, files=files, scope=a.scope)
    res.pop("error_index", None)
    emit(res)
    return 0 if (res["scope_ok"] if files else res["ok"]) else 1


# The kit's checks of its own profiles (PROFILE_KINDS): kind -> (its usage, the check of (name, the profiles' folder,
# the run)). They write no receipt.
PROFILE_CHECKS = {
    "target": (("usage: tak verify target <name> [--ws <run>] (the kit's check of a target profile, on its [sample]: "
                "targets/<name>/target.toml)"),
               lambda name, d, w: targetcheck.verify_target(name, d, ws=w)),
    "bridge-examples": (("usage: tak verify bridge-examples <pair, e.g. c-rust> [--ws <run>] (runs the examples of "
                         "profiles/bridges/<pair>/examples.toml)"),
                        lambda name, d, w: {k: v for k, v in targetcheck.verify_pair(name, d, w).items()
                                            if k != "issues"}),
}


def cmd_verify(a):
    if a.kind in PROFILE_KINDS:
        usage, check = PROFILE_CHECKS[a.kind]
        if not a.id:
            raise TakError(usage)
        w = ws_of(a) if a.ws else None
        return done(check(a.id, runcopy.copy_dir(w) if w else None, w))
    ws = ws_of(a)
    r = table.verify_cli(ws, a.kind, a.id, a.extra)
    # Resolve the unit from its receipt, falling back to the command arguments, to close its scratch folder.
    unit = (r.get("unit") if isinstance(r, dict) else None) or table.by_cli(ws, a.kind, a.id, a.extra)[2]
    r = scratch.after_verify(ws, unit, r)     # files it left outside its scratch folder fail it
    return done(r)


def cmd_lint(a, ws):
    """`tak lint <kind> <unit>`: read only, the advice of the lint checks (tak/phases/table.py `lint`)."""
    emit(table.lint(ws, a.kind, a.id, a.extra))
    return 0


def cmd_who(a, ws):
    """Report the unit that owns each target file, or none, without changing ownership (tak/cli/who.py
    owners_of)."""
    emit(who.owners_of(ws, a.files))


def cmd_map(a, ws):
    """`tak map show|set` (tak/units/workmap.py)."""
    if a.action == "show":
        emit(workmap.show(ws, a.parts))
        return
    try:
        new = json.loads(sys.stdin.read() or "null")
    except ValueError as e:
        raise TakError(f"the change on stdin is not JSON: {e}") from e
    emit(workmap.change(ws, new, set(moduletree.tree(ws).nodes)))


def cmd_team(a, ws):
    """`tak team give|list|wait|stop` (tak/driver/team.py)."""
    if a.action in ("give", "stop") and not a.name:
        raise TakError(f"usage: tak team {a.action} <name>")
    if a.action == "give":
        emit(team.give(ws, a.name, sys.stdin.read(), a.part, a.after))
    elif a.action == "list":
        emit(team.show(ws))
    elif a.action == "wait":
        emit(team.wait(ws))
    else:
        emit(team.stop(ws, a.name))
