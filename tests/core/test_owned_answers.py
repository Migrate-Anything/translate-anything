"""Every file the two master briefs call an answer (tak/phases/common/brief_master.py and tak/phases/measure/brief_measure.py `_answers`) is one only
tak writes (tak/core/owned.py): the brief says "never write an answer by hand", and the guard is what holds it."""

import re
from types import SimpleNamespace

from tak.core import owned
from tak.phases import loops
from tak.phases.common import brief_master as master_brief
from tak.phases.measure import brief_measure as measure_brief
from tak.source.analyze import keptbook
from tak.testing import acceptance, kepttarget


def _rel(ws, shown: str) -> str:
    """A path the brief shows, relative to the top's .tak/ as hooks/guard.py check_path reads it (a module's
    records under modules/<id>/ follow the top's rules); a folder stands for a file in it."""
    p = shown.replace("<suite>", "s").replace("<module>", "core")
    rel = p[len(str(ws.top.tak)) + 1:]
    assert p.startswith(f"{ws.top.tak}/"), shown
    if rel.startswith("modules/") and rel.count("/") >= 2:
        rel = rel.split("/", 2)[2]
    return rel + "f.json" if rel.endswith("/") else rel


def _all_on(ws, monkeypatch):
    """Every part a run's measure can have: so each `_answers` lists all its files."""
    monkeypatch.setattr(keptbook, "baselined", lambda w: ["s"])
    monkeypatch.setattr(keptbook, "suites", lambda w: ["s"])
    monkeypatch.setattr(kepttarget, "ready", lambda w: True)
    monkeypatch.setattr(acceptance.base, "active", lambda w: True)
    monkeypatch.setattr(acceptance.base, "detect_kind", lambda w: "app")
    monkeypatch.setattr(master_brief, "_mixed", lambda w: [SimpleNamespace(tak=ws.tak / "modules" / "core")])


def _paths(files: list[str]) -> list[str]:
    return [re.fullmatch(r"`([^`]+)`", f).group(1) for f in files]


def test_every_answer_file_of_a_fix_loop_master_is_owned_by_tak(ws, monkeypatch):
    _all_on(ws, monkeypatch)
    sizes = {}
    for phase in loops.phases():
        files, _ = master_brief._answers(ws, loops.loop(phase))
        sizes[phase] = len(files)
        for p in _paths(files):
            assert owned.protected(_rel(ws, p)), (phase, p)
    assert sizes == {"testfix": 8, "intfix": 2, "wirefix": 5}


def test_every_answer_file_of_the_measure_master_is_owned_by_tak(ws, monkeypatch):
    _all_on(ws, monkeypatch)
    files, _ = measure_brief._answers(ws)
    assert len(files) == 6
    for p in _paths(files):
        assert owned.protected(_rel(ws, p)), p
