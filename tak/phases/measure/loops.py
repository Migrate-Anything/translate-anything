"""The test-fix loop, as its master reads it (tak/phases/common/master.py Loop): the measure's command and how its rounds
are read from the disk (tak/testing/rounds.py)."""

from __future__ import annotations

from tak.phases.common.master import Loop
from tak.testing import deliver, rounds

TESTFIX = Loop("testfix", "the translated tests, the differential tests, the kept suites and the acceptance cases",
               lambda n: f"check run {n}", rounds.numbers, rounds.items, rounds.not_judged,
               lambda ws: ws.state.get("testfix") or {}, rounds.entry,
               lambda ws, n: deliver.rounds.passed_delivered(ws, n))
