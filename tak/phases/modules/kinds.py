"""The kinds of unit of a repo split into modules: a module's mixed build and its fix loop's master, the final
wiring (a kept suite on the whole target, the acceptance cases' build and snippets, an edge) and its fix loop's
master. Each check builds."""

from __future__ import annotations

from tak.phases.common import master
from tak.phases.common.brief_master import brief as _master
from tak.phases.common.record import NO_DOCS, Check, Kind, is_, starts
from tak.phases.modules import hybrid, wire
from tak.phases.modules.brief_mixed import (
    _hybrid,
    _wire_acc_build,
    _wire_edge,
    _wire_kept,
    _wire_snippets,
)
from tak.phases.modules.loops import INTFIX, WIREFIX
from tak.testing import mixedbook

SLOW = True
INTEGRATE = Kind("integrate", "integrate", None, _hybrid,
                 Check("hybrid", lambda ws, ph, u: hybrid.verify_unit(ws), SLOW,
                       args=lambda ws, i, x: ("integrate", mixedbook.uid(ws))),
                 (("int", "hybrid-builder"),))
INTFIX_MASTER = Kind("intfix.master", "intfix", is_(master.UID),
                     lambda ws, tree, uid, r: _master(ws, tree, uid, r, INTFIX),
                     Check("master", lambda ws, ph, u: master.verify(ws, INTFIX, u), args=master.verb_args),
                     ((master.KIND, "master-fixer"),))
WIRE_KEPT = Kind("wire.kept", "wire", starts(wire.KEPT), lambda ws, tree, uid, r: _wire_kept(ws, uid),
                 Check("wire", lambda ws, ph, u: wire.verify_kept(ws, u), SLOW), (("int", "harness-builder"),), NO_DOCS)
_WIRE_ACC = Check("wire", lambda ws, ph, u: wire.verify_acc(ws, u), SLOW)
WIRE_ACC_BUILD = Kind("wire.acc.build", "wire", is_(wire.ACC_BUILD),
                      lambda ws, tree, uid, r: _wire_acc_build(ws, uid), _WIRE_ACC, (("int", "harness-builder"),),
                      NO_DOCS)
WIRE_SNIPPETS = Kind("wire.snippets", "wire", starts(wire.SNIP), lambda ws, tree, uid, r: _wire_snippets(ws, uid),
                     _WIRE_ACC, (("int", "acceptance-builder"),), NO_DOCS)
WIRE_EDGE = Kind("wire", "wire", None, _wire_edge, Check("wire", lambda ws, ph, u: wire.verify_unit(ws, u), SLOW),
                 (("int", "integrator"),), NO_DOCS)                # an edge
WIRE = (WIRE_KEPT, WIRE_ACC_BUILD, WIRE_SNIPPETS, WIRE_EDGE)
WIREFIX_MASTER = Kind("wirefix.master", "wirefix", is_(master.UID),
                      lambda ws, tree, uid, r: _master(ws, tree, uid, r, WIREFIX),
                      Check("master", lambda ws, ph, u: master.verify(ws, WIREFIX, u), args=master.verb_args),
                      ((master.KIND, "master-fixer"),), NO_DOCS)

KINDS = (INTEGRATE, INTFIX_MASTER, *WIRE, WIREFIX_MASTER)
