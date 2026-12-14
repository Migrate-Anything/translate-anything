"""Every fix loop of a run, by the phase its master is sent in: for a command, a check or a brief that is given the
phase as a word (`tak check failing --loop intfix`, `tak verify master wirefix`). A step holds its own loop
(tak/phases/measure/loops.py, tak/phases/modules/loops.py) and needs no table."""

from __future__ import annotations

from tak.core.util import TakError
from tak.phases.common.master import Loop
from tak.phases.measure.loops import TESTFIX
from tak.phases.modules.loops import INTFIX, WIREFIX

LOOPS: dict[str, Loop] = {lp.phase: lp for lp in (TESTFIX, INTFIX, WIREFIX)}


def loop(phase: str) -> Loop:
    """The fix loop whose master is sent in `phase`."""
    if phase not in LOOPS:
        raise TakError(f"no fix loop has the phase `{phase}` (known: {', '.join(LOOPS)})")
    return LOOPS[phase]


def phases() -> tuple[str, ...]:
    return tuple(LOOPS)
