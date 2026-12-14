"""The two fix loops of a repo split into modules, as their master reads them (tak/phases/common/master.py Loop): a
module's mixed build, and the final check of the whole target."""

from __future__ import annotations

from tak.phases.common.master import Loop
from tak.phases.modules import hybrid, wire
from tak.testing import deliver

# A module's mixed build in a split repo (tak/phases/modules/hybrid.py): the old build of the whole repo with the
# module's new code in it.
INTFIX = Loop("intfix", "the mixed build: the old build of the whole repo with the module's new code in it, and "
                        "its tests",
              lambda n: f"integrate run {n}", hybrid.rounds, hybrid.failures, lambda ws, n: [],
              lambda ws: ws.state.get("integrate") or {}, hybrid.entry)
# A split repo's final check (tak/phases/modules/wire.py): the whole target, every module in it.
WIREFIX = Loop("wirefix", "the whole target built once more, with every module's tests, mixed-build cases, kept "
                          "suites and acceptance cases",
               lambda n: f"wire check --round {n}", wire.rounds, wire.items, wire.waiting,
               lambda ws: ws.top.state.get("wire") or {}, wire.entry,
               lambda ws, n: deliver.rounds.passed_delivered(ws.top, n, deliver.rounds.wire_path(ws.top, n)))
