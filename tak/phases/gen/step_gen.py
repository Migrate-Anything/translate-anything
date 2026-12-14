"""The gen step of `tak next`: the code generators of the source repo and the native groups, each a unit, before the
docs."""

from __future__ import annotations

from tak.boundary import native
from tak.core.util import TakError, write_json
from tak.phases.common.send import _send, _unit
from tak.phases.gen import kinds as K
from tak.run import modulesjson, trust
from tak.units import gen, toolcrate


def _gen(ws):
    """The repo's own code generators are rewritten in the target first (tak/units/gen.py): each must make the old
    generator's files byte for byte before any module uses it."""
    ids = list(gen.units(ws)) + list(native.units(ws))
    def why(pending):
        n_g = len([i for i in pending if i.startswith(gen.PREFIX)])
        return " + ".join(([(f"rewrite {n_g} code generators of the source repo in {ws.langs[1]} before any "
                             "module uses their output")] if n_g else [])
                          + ([(f"build {len(pending) - n_g} groups of code that stays in its language next "
                               "to the target")] if len(pending) > n_g else []))
    if act := _send(ws, gen.PHASE, ids,
                    lambda i: _unit(i, K.GEN if i.startswith(gen.PREFIX) else K.NATIVE), why, kinds=K.KINDS,
                    check="build the rewritten code generators and the native groups' packages and check them (the "
                          "old generator's files byte for byte; the names the modules call)"):
        return act
    for i in [i for i in ids if not ws.is_done(gen.PHASE, i)]:
        # out of tries: a crate on disk is taken (its build is the agents' to fix); no crate: the unit is dropped
        d = toolcrate.crate_dir(ws, i)
        if d.is_dir() and toolcrate.load_commands(ws, i) is None and (dr := toolcrate.draft_commands(ws, i)):
            write_json(toolcrate.commands_path(ws, i), dr)      # no commands of the agent's: the profile's draft
            trust.record(ws, gen.PHASE, f"{i}:commands", [f"{toolcrate.commands_path(ws, i)} was not written: the profile's draft is used"],
                         action="draft", kind="gen.commands_draft")
        trust.settle(ws, gen.PHASE, i, lambda d=d: _crate_there(d),
                     next="the modules use the package as it is" if d.is_dir() else
                     "no package: what it makes or links is missing, and the code that uses it will not build")
    ws.set_phase("modules" if len(modulesjson.modules(ws).get("modules", [])) > 1 else "docs")
    return None


def _crate_there(d) -> None:
    if not d.is_dir():
        raise TakError(f"no package at {d}")
