"""A workspace at the start of the fix loop, for the tests of the loop and of what reads its rounds."""

import json
import os
import stat

from conftest import hand_in

from helpers.acceptance import plan_calc
from helpers.flow import units_of, write
from tak.core.util import write_json
from tak.phases import loops

RIGHT = "error: division by zero"
IMPL = "#!/bin/sh\ncase \"$1\" in *'/0'*) echo '{div}'; exit 1;; esac\necho 7\n"


def calc(ws, div="error: div by zero"):
    write(ws, "bin/tinycalc", IMPL.format(div=div))
    os.chmod(ws.target / "bin/tinycalc", stat.S_IRWXU)


def loop(ws, **config):
    """A workspace at the start of the test-fix loop: a difftest harness of 5 cases (the source really built), one
    case wrong on the target (`1/0`), translated tests all passing."""
    plan_calc(ws)
    ws.state["config"]["acceptance"] = {"kind": "off"}
    ws.state["config"].update(config)
    ws.save()
    dt = ws.tak / "difftest"
    write_json(dt / "config.json", {"corpus_none_reason": "a calculator of one expression", "source_build":
                                    "make -s tinycalc", "target_build": "",
                                    "programs": {"calc": {"source": "tinycalc", "target": "bin/tinycalc"}}})
    for i, expr in enumerate(["1+2*3", "7", "3+4", "14/2", "1/0"]):
        write_json(dt / "cases" / f"c{i}.json", {"id": f"c{i}", "args": [expr]})
    calc(ws)                                                         # the source says "division by zero"
    write(ws, ".fake_tests.json", json.dumps({"test_precedence": True}))
    ws.set_phase("testfix")
    return str(ws.root)


def without_lead(monkeypatch) -> None:
    """The loop `testfix` runs in the frame of the other fix loops (tak/phases/common/fixloop.py), whose master is sent
    after a round tak ran. For the tests of that frame, and of what reads a loop's rounds: here it needs no module."""
    from tak.phases.common import fixloop, master
    from tak.phases.measure import kinds, lead, step_lead
    from tak.phases.measure.loops import TESTFIX
    monkeypatch.setattr(step_lead, "step", lambda ws: fixloop.step(ws, TESTFIX, kinds.TESTFIX_MASTER))
    monkeypatch.setattr(step_lead, "book", lambda ws, n, its: fixloop.book(ws, TESTFIX, n, its))
    monkeypatch.setattr(lead, "verify", lambda ws: master.verify(ws, TESTFIX))


def the_master(a) -> dict:
    """The action that sends the fix loop's master: one unit, a process of its own on every route (a job of the
    process route, read as the workflow it replaces). Its unit."""
    assert a["action"] == "workflow" and a.get("swarm_job"), a
    (u,) = units_of(a)
    assert (u["id"], u["agent"], u["agent_type"]) == ("master", "master-fixer", "unit-master"), u
    return u


def form(ws, phase: str, left: dict, kind: str = "old_code", **more) -> None:
    """The master's form in its scratch folder: one group per case of `left` (key -> why), each of `kind`."""
    from tak.phases.common import master
    from tak.run import scratch
    d = scratch.start(ws, phase, master.UID)
    write_json(d / master.FORM, {"groups": [{"kind": kind, "why": why, "keys": [k], **more}
                                            for k, why in left.items()]})


def master_returns(ws, a, fix=None, left: dict | None = None, measure: bool = True, summary: str = "done",
                   phase: str = "testfix", kind: str = "old_code", ok: bool = True) -> int:
    """What a master does with the dispatch `a`: its change (`fix()`), a round of its own after the one it started
    from (`measure`), the form of the cases it leaves (`left`: key -> why, each a group of `kind`: one that lets a
    case stay, unless the test says otherwise), its check (`ok`: what it says), and its words handed in. The round
    it measured (the one it started from when it measured none). `phase`: the fix loop it owns."""
    from helpers.flow import tak, ws_of
    from tak.phases.common import master
    the_master(a)
    w = ws_of(a)
    root = str(w.top.root)
    n = master.base(w, loops.loop(phase))
    if fix:
        fix()
    if measure:
        n += 1
        assert tak(*loops.loop(phase).measure(n).split(), "--ws", root) == 0
    if left:
        form(w, phase, left, kind)
    assert tak("verify", "master", phase, "--ws", root) == (0 if ok else 1)
    hand_in(w, a["label"], words={master.UID: {"summary": summary}})
    return n
