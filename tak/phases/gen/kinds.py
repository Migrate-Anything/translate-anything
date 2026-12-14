"""The kinds of unit of the gen phase: a native group, a code generator. Each check builds the generator or the
native group and compares what it makes."""

from __future__ import annotations

from tak.boundary import native
from tak.phases.common.record import NO_DOCS, Check, Kind, starts
from tak.phases.gen.brief_gen import _generator, _native
from tak.units import gen

SLOW = True
NATIVE = Kind("gen.native", "gen", starts(native.PREFIX), lambda ws, tree, uid, r: _native(ws, uid),
              Check("gen", lambda ws, ph, u: native.verify_unit(ws, u), SLOW), (("gen", "integrator"),), NO_DOCS)
GEN = Kind("gen", "gen", None, _generator, Check("gen", lambda ws, ph, u: gen.verify_unit(ws, u), SLOW),
           (("gen", "generator-porter"),), NO_DOCS)

KINDS = (NATIVE, GEN)
