"""The source profile's `caller_use` (what code that calls a library in the language does with its objects besides
calling them) reaches the brief of the differential test's source side as a hint, only when the profile says it and
code in the old language still calls the new code; none with hints off. Every profile of the kit loads with the key."""

from __future__ import annotations

import tomllib
from conftest import ROOT, configure
from helpers.acceptance import plan_calc

from tak.phases.table import brief
from tak.profiles import pairs
from tak.run import runcopy

USE = "A caller assigns and deletes members, subclasses a class and expects the object it stored back."
CALLER = {"from": "the kept test suite tests/", "to": "root", "kind": "unknown", "surface": [], "kept_suite": "tests/"}


def _set_use(ws, text: str) -> None:
    """The run's copy of the source profile is what the run reads (tak/run/runcopy.py)."""
    f = runcopy.copy_dir(ws) / "langs" / ws.langs[0] / "lang.toml"
    lines = [ln for ln in f.read_text().splitlines() if not ln.startswith("caller_use =")]
    at = lines.index("[source]") + 1
    f.write_text("\n".join(lines[:at] + ([f'caller_use = "{text}"'] if text else []) + lines[at:]) + "\n")


def _brief(ws) -> str:
    with runcopy.active(str(ws.root)):                 # as `tak brief` reads it
        return brief(ws, "tests", "difftest.source")


def _callers(monkeypatch, edges) -> None:
    monkeypatch.setattr("tak.boundary.callers.callers", lambda w: list(edges))


def test_every_profile_of_the_kit_loads_with_the_key_and_only_measured_languages_say_it():
    """The key is every language's; a text is there only where a run of the language showed drivers that never asked
    (the comment at the hint, tak/phases/measure/brief_tests.py). The template documents it."""
    files = [f for f in (ROOT / "profiles" / "langs").glob("*/lang.toml") if not f.parent.name.startswith("_")]
    assert len(files) >= 12
    said = [f.parent.name for f in files if pairs.Side(**tomllib.loads(f.read_text())["source"]).caller_use.strip()]
    assert said == ["python"]
    assert "caller_use" in tomllib.loads((ROOT / "profiles" / "langs" / "_template" / "lang.toml").read_text())["source"]


def test_the_source_side_of_the_harness_gets_it_when_old_code_still_calls_the_new_code(ws, monkeypatch):
    plan_calc(ws)
    _callers(monkeypatch, [CALLER])
    before = _brief(ws)
    _set_use(ws, USE)
    b = _brief(ws)
    assert "harness.caller_use" in b and USE in b and "harness.caller_use" not in before
    assert "the same object" in b                      # how to read it: do each, print what happened


def test_an_empty_key_changes_no_word_of_the_brief(ws, monkeypatch):
    plan_calc(ws)
    before = _brief(ws)                                # no caller
    _callers(monkeypatch, [CALLER])
    assert _brief(ws) == before                        # a caller, no text
    _set_use(ws, "")
    assert _brief(ws) == before


def test_no_caller_in_the_old_language_no_hint(ws, monkeypatch):
    plan_calc(ws)
    _callers(monkeypatch, [])
    before = _brief(ws)
    _set_use(ws, USE)
    assert _brief(ws) == before


def test_with_hints_off_no_hint(ws, monkeypatch):
    plan_calc(ws)
    _callers(monkeypatch, [CALLER])
    _set_use(ws, USE)
    configure(ws, hints="off")
    b = _brief(ws)
    assert "harness.caller_use" not in b and USE not in b
