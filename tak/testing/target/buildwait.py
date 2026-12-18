"""A unit whose tests cannot be built because another unit's file does not build waits: it is not failed.

Many agents write one target at once. A unit's build check already tells its own files from the rest
(tak/run/build.py `scope_view`): an error in another unit's file fails that unit, not this one. The check of the tests
a unit declares could not tell them apart. Where a test needs the whole build (one crate, one package, one binary
that links every file), an error anywhere means no test of any unit runs, and "did not run" read as a failure of
the unit that declared it. In one run two units ended with errors in their own files and a third changed a function
other files call; from then on every unit that came back failed its check, 31 in a row over four hours, 36 of 44
failures for files that were not the unit's. Each had lost a try and would have been sent to an agent again, to fix
what it may not touch.

So a declared test that does not run while the whole build fails outside the unit's files is the check
`build.elsewhere`, and a receipt that fails on nothing else waits (tak/driver/dispatch.py `waiting`: its return is no
try). Its `waits_for` names the units whose files hold the errors, as the build's reader places them
(tak/run/build.py `owner_of`); none when no unit's file is named (the failure is then the whole-build check's,
tak/testing/target/buildplace.py).

Who ends the wait is the implement step (tak/phases/build/step_build.py `_build_waits`): after each dispatch the
units that wait are checked again with no agent, the units named go out first, and a unit whose wait nobody can end
any more is done on its own files, with a line in the warnings book.

A job that starts agents itself (tak/driver/swarm.py) looks at each unit that comes back waiting for a unit that
is not at work and can still be sent (`idle`). One that is in the job's line starts next. For one that is not
(it ended before), the job hands out no more units (`hold`): the agents at work end, the dispatch closes with the
units it started, and the step sends the named units first. One hold per send of a named unit
(`.tak/build/held.json`), so a file nobody fixes does not close a dispatch after every unit.

The test command may do what the build check does not (it links the program, it compiles the test folder), so the
tests can fail to build while the build check passes. In one run a unit called a function it declared and no file
defined: every file compiled, and from then on no test program linked; 8 of the 8 units with tests that came back
failed, 7 of them for a file that was not theirs. So when the build passes and a declared test does not run, the
test command's output is read by the same reader as the build's (`load_errors`): errors in other units' files and
none in the unit's own is `build.elsewhere` too (the receipt says `waits_on: tests`). The unit that owns the file
may have passed its own check (it declares no test, so nothing built one): when the waiting units are checked
again, a unit named whose receipt is ok fails the check `build.test_load` with the error's words
(tak/phases/build/verify.py), and from then on its own check runs the tests that showed it.

No language and no tool is named: where a test runs without the whole build, a declared test runs or fails as
before and nothing here is reached. A target whose test command says its build errors in another shape than its
build check does makes them readable in its runner (a linker names an object, not a source file). Not covered: a
test that cannot be loaded for an error the profile's reader does not read (a stack trace of a language that loads
its tests when they run, a linker's error that names no object) still reads "did not run"; a line of that shape
printed by a test that ran is read as an error of the file it names; a test that stops in the stub of a unit not
written yet fails as before; an error in the file of a caller when the unit that was called changed its signature
or dropped a definition names the caller's unit; a unit with no test whose file breaks the tests is seen only once
another unit waits for it; the Workflow route has no hold (its units are checked again, and sent in the same order,
after the dispatch).
"""

from __future__ import annotations

from tak.core.util import read_json, write_json
from tak.run import dispatched
from tak.run.build import canon, owner_of, read_errors
from tak.run.ws import Workspace
from tak.units import plan as uplan

CHECK = "build.elsewhere"
FILES_MAX = 5           # files named per unit in a receipt and in a check's words
TEXT_MAX = 600          # characters kept of an error of a test command
LOAD_CHECK = "build.test_load"


def elsewhere(ws: Workspace, res: dict, files: list[str]) -> dict[str, list[str]]:
    """The units whose files hold errors of the build `res` outside `files`: unit -> its files, as a reader of the
    tool's format places them (the text reader's guesses and errors with no file name no unit)."""
    mine = {canon(f) for f in files}
    owner = uplan.file_owners(ws) or {}
    out: dict[str, list[str]] = {}
    for e in res.get("error_index") or []:
        f = e.get("file")
        if not f or e.get("by") == "text" or f in mine:
            continue
        for uid in sorted(owner_of(owner, f)):
            got = out.setdefault(uid, [])
            if f not in got and len(got) < FILES_MAX:
                got.append(f)
    return out


def load_errors(ws: Workspace, stdout: str, stderr: str, files: list[str]) -> tuple[dict[str, str], dict[str, list[str]], dict[str, str]]:
    """A test command's output, read as the build's is, for a unit whose files are `files`: (the errors in those
    files: file -> its first error, the units whose files hold the others: unit -> its files, those files' first
    errors). An error with no file, or in a file no unit owns and not of `files`, is in none of them."""
    mine_files = {canon(f) for f in files}
    owner = uplan.file_owners(ws) or {}
    mine: dict[str, str] = {}
    out: dict[str, list[str]] = {}
    texts: dict[str, str] = {}
    for e in read_errors(ws, ws.profile.target, stdout, stderr):
        f = e.get("file")
        if not f or e.get("level") != "error":
            continue
        if f in mine_files:
            mine.setdefault(f, e["text"][:TEXT_MAX])
            continue
        for uid in sorted(owner_of(owner, f)):
            got = out.setdefault(uid, [])
            if f not in got and len(got) < FILES_MAX:
                got.append(f)
                texts.setdefault(f, e["text"][:TEXT_MAX])
    return mine, out, texts


def waits(rc: dict | None) -> bool:
    """The receipt failed only on tests that could not be built for errors outside the unit's files."""
    if not rc or rc.get("ok"):
        return False
    named, errors = rc.get("checks") or [], rc.get("errors") or []
    return bool(named) and len(named) == len(errors) and all(x["check"] == CHECK for x in named)


def named(rc: dict | None) -> list[str]:
    """The units a waiting receipt names: the ones whose files held the errors at its check."""
    return list((rc or {}).get("waits_for") or []) if waits(rc) else []


def idle(ws: Workspace, phase: str, uid: str, at_work: set[str]) -> list[str]:
    """For a job that starts the agents itself, when `uid`'s agent ended: the units its receipt waits for that are
    not at work and can still be sent (not out of tries)."""
    return [b for b in named(ws.receipt(phase, uid)) if b not in at_work and b != uid and not ws.is_failed(phase, b)]


def _load_path(ws: Workspace):
    return ws.tak / "build" / "test_load.json"


def load_held(ws: Workspace, phase: str, uid: str) -> dict:
    """The tests of other units the test command could not build for errors in `uid`'s files, as last seen:
    {"tests": [{path, name}], "units": [the units that waited]}; {} when none. Kept beside the receipts: a unit's
    receipt goes when the unit is sent again, and its check must still run those tests."""
    return ((read_json(_load_path(ws), default={}) or {}).get(phase) or {}).get(uid) or {}


def set_load_held(ws: Workspace, phase: str, uid: str, held: dict | None) -> None:
    """Book (or, with None, forget) the tests `uid`'s check runs for other units."""
    book = read_json(_load_path(ws), default={}) or {}
    had = (book.get(phase) or {}).get(uid)
    if held:
        book.setdefault(phase, {})[uid] = held
    elif had:
        del book[phase][uid]
    if held or had:
        write_json(_load_path(ws), book)


def _held_path(ws: Workspace):
    return ws.tak / "build" / "held.json"


def hold(ws: Workspace, phase: str, who: list[str]) -> list[str]:
    """The units of `who` no dispatch was closed early for since they were last sent: not empty, and the job hands
    out no more units. Each is booked with the dispatch that last sent it, so the next hold for it needs one more
    send: a file its unit does not fix closes a dispatch once per try of that unit, not once per unit that waits."""
    last = {b: (dispatched.newest_of(ws, (phase,), b, finished=False) or {}).get("label", "") for b in who}
    book = read_json(_held_path(ws), default={}) or {}
    seen = book.setdefault(phase, {})
    new = [b for b in who if seen.get(b) != last[b]]
    if new:
        seen.update({b: last[b] for b in new})
        write_json(_held_path(ws), book)
    return new
