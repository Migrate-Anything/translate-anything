"""Running a unit's check (tak/phases/common/record.py Check): the check itself, the workspace its receipt is waited
for on, and the checks of many units whose agents returned without one.

A check that meets a file that is there and is no JSON (util.NotJson: an answer cut short, a folder where the file
goes) does not end its command: `run` fails the unit's receipt with the sentence that names the file, so the agent
is told and the unit is sent again within its tries. Every check goes through `run`. Only that error: any other is
a fault of the kit or of the call and stays loud.

A check that tak runs first, before any agent (the scaffold gate, the tests gate, the reach measure) is offered by
its phase as a `tak verify ...` job: it is no settle.
"""

from __future__ import annotations

from collections.abc import Callable

from tak.core.util import NotJson
from tak.driver import dispatch
from tak.phases.common.record import Check
from tak.run.ws import Workspace


def _home(ws: Workspace, phase: str, uid: str) -> Workspace:
    """The workspace the unit's receipt is waited for on. A check writes on the one it knows is right (a unit of the
    whole repo: the top, also when a module is at work); `run` must find the same one from outside: where the unit
    is out with no receipt (what a settle is asked to end), else where its dispatch is (as `tak say` finds it), else
    the command's (a check by hand)."""
    for w in ws.both():
        if w.tries(phase, uid) > 0 and w.receipt(phase, uid) is None:
            return w
    return dispatch.home(ws, phase, uid) or ws


def run(ws: Workspace, check: Callable[..., dict], phase: str, uid: str, home: Workspace | None = None) -> dict:
    """The unit's check, run: its receipt. A file it could not read as JSON fails the receipt with the reader's
    sentence, which names the file (on `home`, or the workspace `_home` finds)."""
    try:
        return check(ws, phase, uid)
    except NotJson as e:
        return (home or _home(ws, phase, uid)).write_receipt(phase, uid, False, {"errors": [str(e)]})


def settle(ws: Workspace, phase: str, checks: dict[str, Check]) -> dict[str, dict]:
    """The checks of units whose agents returned without one: {uid: receipt}. `checks`: each unit's check, found
    before any runs (a unit with none is an error of the caller's lookup, never a build that checks nothing). The
    units of one check go together: one run for them all when it has a `batch`."""
    uids = list(checks)
    out: dict[str, dict] = {}
    for check in dict.fromkeys(checks.values()):
        mine = [u for u in uids if checks[u] is check]
        if check.batch:
            try:
                out.update(check.batch(ws, phase, mine))
                continue
            except NotJson:     # a file of one unit: each is checked on its own, so only that one fails
                pass
        out.update({u: run(ws, check.run, phase, u) for u in mine})
    return out
