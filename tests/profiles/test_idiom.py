"""the plan and implement briefs say what the contract is (with hints off too), and the target
profile's `idiom` reaches them as a hint (none when the profile leaves it empty or hints are off)."""

from __future__ import annotations

import tomllib
from conftest import ROOT, configure
from helpers.flow import FILES, INT, plan

from tak.phases.common.briefing import CONTRACT_RULE
from tak.phases.table import brief
from tak.run import runcopy

IDIOM = "Owned types, enums with data, Result for errors."


def _plans(ws):
    plan(ws, "ROOT", {"target_module": "", "integration_files": INT["ROOT"]})
    plan(ws, "Evaluator", {"target_module": "calc/src/eval.rs", "owned_files": FILES["Evaluator"]})


def _set_idiom(ws, text: str) -> None:
    """The run's copy of the target profile is what the run reads (tak/run/runcopy.py)."""
    f = runcopy.copy_dir(ws) / "targets" / "rust" / "target.toml"
    lines = [ln for ln in f.read_text().splitlines() if not ln.startswith("idiom =")]
    at = lines.index("[target]") + 1
    f.write_text("\n".join(lines[:at] + ([f'idiom = "{text}"'] if text else []) + lines[at:]) + "\n")


def _briefs(ws) -> list[str]:
    with runcopy.active(str(ws.root)):                 # as `tak brief` reads them
        return [brief(ws, "plan", "ROOT"), brief(ws, "plan", "Evaluator"), brief(ws, "implement", "Evaluator")]


def test_every_profile_of_the_kit_says_its_idiom():
    """Every language says its idiom once, in its lang.toml; a target reads it from there (pairs._shared)."""
    files = [f for f in (ROOT / "profiles" / "langs").glob("*/lang.toml") if not f.parent.name.startswith("_")]
    assert len(files) >= 12
    for f in files:
        assert str(tomllib.loads(f.read_text())["source"].get("idiom") or "").strip(), f
    for f in (ROOT / "profiles" / "targets").glob("*/target.toml"):
        assert (ROOT / "profiles" / "langs" / f.parent.name / "lang.toml").is_file(), f     # every target is a language
        assert not {"idiom", "coverage", "error_kind", "lexical"} & set(tomllib.loads(f.read_text())["target"]), f


def test_the_briefs_say_the_contract_and_the_targets_idiom(ws):
    _plans(ws)
    _set_idiom(ws, IDIOM)
    with runcopy.active(str(ws.root)):
        assert ws.profile.target.idiom == IDIOM
    for b in _briefs(ws):
        assert CONTRACT_RULE.strip() in b
        assert IDIOM in b and "target.idiom" in b
        assert "faithful, complete translation" not in b
    assert "written the target's own way" in _briefs(ws)[2]


def test_an_empty_idiom_leaves_no_line_and_the_contract_stays(ws):
    _plans(ws)
    _set_idiom(ws, "")
    for b in _briefs(ws):
        assert CONTRACT_RULE.strip() in b and "target.idiom" not in b


def test_with_hints_off_the_contract_stays_and_no_idiom(ws):
    _plans(ws)
    _set_idiom(ws, IDIOM)
    configure(ws, hints="off")
    for b in _briefs(ws):
        assert CONTRACT_RULE.strip() in b and IDIOM not in b
