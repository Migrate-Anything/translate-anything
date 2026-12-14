"""The measures that cannot run on this target say so.

Many checks of the delivered code read a field of the target's profile (a regex, a tool, a table) or a command of
its recipe. When that is empty (a target the kit has no profile for, a profile that leaves the field out, every
target with hints=off) the check cannot run. This module defines one
table of those measures: what each needs, and when it would run in this run. `note` writes one `not_measured` line of
the warnings ledger for each one that would run but cannot (tak/run/trust.py `unmeasured`), and REPORT.md's "How
far to trust" lists them. It is called when the target's recipe is frozen, when the deps lock is frozen, and before
REPORT.md is written; the ledger keeps one line per measure, so a second call adds nothing.

The checks themselves are not changed: one that cannot read still passes (a name is "defined" when nothing can tell
where names are defined). Making them run on every target is the profiles' work  or the test rounds'
(a test that fails), not this table's.
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from tak.boundary import layout
from tak.core.util import TakError
from tak.profiles import cards
from tak.run import hints, targetpkgs, trust
from tak.run.ws import Workspace
from tak.source import deps
from tak.testing.target.symbols import def_reader
from tak.testing.translated import testmap


@dataclass(frozen=True)
class Measure:
    check: str                                  # the check (tak/core/checks.py) or measure it is about
    kind: str                                   # the ledger's kind: `measures.<what>`, the same in every run
    what: str                                   # what it checks, for the reader of REPORT.md
    missing: Callable[[Workspace], str]         # why it cannot run here ("" when it can, or would not run anyway)


def _who(ws) -> str:
    """The profile the field would come from, as the reader should hear it."""
    t = ws.profile.target
    return f"the {t.lang} profile (not read: hints=off)" if hints.off(ws) else f"the {t.lang} profile"


def _lock(ws):
    return deps.load_lock(ws) or {}


def _packages(ws) -> str:
    if not (deps.load_lock(ws) or deps.std_only(ws)) or targetpkgs.package_cmd(ws):
        return ""
    return "the target's recipe has no `packages` command"


def _package_use(ws) -> str:
    t = ws.profile.target
    if t.crate_use_regex:
        return ""
    if _lock(ws).get("facade_packages"):
        return f"{_who(ws)} has no `crate_use_regex` (how code names a package)"
    if deps.std_only(ws) and any(cards.load_boundary(k, ws.langs[1]).crates for k in cards.boundary_kinds()):
        return f"{_who(ws)} has no `crate_use_regex` (how code names a package)"
    return ""


def _field(name: str, what: str) -> Callable[[Workspace], str]:
    def missing(ws) -> str:
        t = ws.profile.target
        return "" if getattr(t, name, None) else f"{_who(ws)} has no `{name}` ({what})"
    return missing


def _defs(ws) -> str:
    if def_reader(ws):
        return ""
    return f"{_who(ws)} has no `symbols` tool and no parser here (where a name is defined)"


def _test_list(ws) -> str:
    if testmap.runner_checked(ws):
        return ""
    return ("the target's recipe has no `list_tests` (its runner lists the tests it sees): a map's target names are "
            "checked by name in the unit's files, and a test the map does not name is not seen")


def _layout(ws) -> str:
    if layout.cfg(ws) or not layout.needed(ws):
        return ""
    return f"{_who(ws)} has no `[target.layout]` (how the export layer checks a type's memory layout)"


MEASURES = (
    Measure("deps.lock", "measures.packages_unmeasured",
            "the code uses only the packages the run chose (none, in a std_only run)", _packages),
    Measure("deps.facade_use", "measures.package_use_unmeasured",
            "a facade-only package is used only in its facade; std_only code uses no export layer's package",
            _package_use),
    Measure("stub", "measures.stub_unmeasured", "no stub is left in a unit's code",
            _field("stub_markers", "what a stub looks like")),
    Measure("forbidden", "measures.forbidden_unmeasured", "the code uses none of the target's forbidden patterns",
            _field("forbidden", "the patterns the target's code must not use")),
    Measure("definitions", "measures.definitions_unmeasured",
            "a review's item exists, a library gap is still open, a test map's name is in the unit's files", _defs),
    Measure("tests.map_extra", "measures.test_list_unmeasured",
            "the runner sees each test a translator's map names, and no test the map does not name", _test_list),
    Measure("scaffold.package_name", "measures.manifest_unmeasured",
            "each module's package folder and name (a mixed build links them by name)",
            _field("manifest", "the file that makes a folder a package")),
    Measure("layout.draft", "measures.layout_unmeasured",
            "the export layer's structs have the memory layout C code reads", _layout),
)


def missing(ws: Workspace) -> list[tuple[Measure, str]]:
    """The measures that would run in this run but cannot, each with why."""
    out = []
    for m in MEASURES:
        try:
            why = m.missing(ws)
        except (TakError, OSError, KeyError, ValueError):    # a question the run cannot answer yet (no plan, no lock)
            why = ""
        if why:
            out.append((m, why))
    return out


def note(ws: Workspace) -> list[str]:
    """One `not_measured` line of the ledger for each measure that would run but cannot; the checks named."""
    found = missing(ws)
    for m, why in found:
        trust.unmeasured(ws, m.check, f"`{m.check}` ({m.what}) does not run: {why}", kind=m.kind)
    return [m.check for m, _ in found]
