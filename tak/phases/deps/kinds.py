"""The kinds of unit of the deps phase: the decisions checked together, the list of packages, one package (its check
builds its spike and runs its probes)."""

from __future__ import annotations

from tak.core.util import TakError
from tak.phases.common.record import Check, Kind, is_, starts
from tak.phases.deps.brief_deps import _dep, _deps_consolidate, _deps_list
from tak.run.ws import Workspace
from tak.source import deps


def _dep_check(ws: Workspace, phase: str, uid: str) -> dict:
    return deps.verify_dep(ws, uid[len(deps.uid("")):])


def _deps_args(ws, id_, extra):
    if id_ not in (deps.CONSOLIDATE, deps.LIST_UID):
        raise TakError("usage: tak verify deps consolidate | tak verify deps list")
    return "deps", id_


SLOW = True
CONSOLIDATE = Kind("deps.consolidate", "deps", is_(deps.CONSOLIDATE), lambda ws, tree, uid, r: _deps_consolidate(ws),
                   Check("deps", lambda ws, ph, u: deps.verify_consolidate(ws), SLOW, args=_deps_args),
                   (("dep", "dep-architect"),))
LIST = Kind("deps.list", "deps", is_(deps.LIST_UID), lambda ws, tree, uid, r: _deps_list(ws),
            Check("deps", lambda ws, ph, u: deps.verify_list(ws), args=_deps_args), (("dep", "dep-lister"),))
DEP = Kind("deps.dep", "deps", starts(deps.uid("")), _dep,
           Check("dep", _dep_check, SLOW, args=lambda ws, i, x: ("deps", deps.uid(i or ""))),
           (("dep", "dep-resolver"),))
# Kept as it was before the two tables became one: `tak brief deps <an id that is no package's>` prints a
# package's brief, and no check takes that id.
DEP_OTHER = Kind("deps.other", "deps", None, _dep)

KINDS = (CONSOLIDATE, LIST, DEP, DEP_OTHER)
