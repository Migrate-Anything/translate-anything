"""Resolve kept-suite helper files through TAK_SUITE_DIR in both test rounds and isolated fixer builds.
The fixture builds with cc and uses shell scripts as target programs."""

import os

import pytest
from conftest import analysis
from helpers.acceptance import plan_calc
from helpers.kept import ANSWERS, ROLES, SUITE, config, target_programs

from tak.core.util import write_json
from tak.phases import table
from tak.source.analyze import keptbook
from tak.testing import kept, kepttarget

WRAP = '#!/bin/sh\nexec ./tinycalc "$@"\n'          # a helper the harness-builder writes in the suite's folder
FROM_VAR = 'cp "$TAK_SUITE_DIR/wrap.sh" ./wrap.sh'
FROM_UP = "cp ../wrap.sh ./wrap.sh"


def _setup(ws, source_cp: str = FROM_VAR):
    ws.state["config"]["acceptance"] = {"kind": "off"}
    analysis(ws, ROLES, [SUITE])
    plan_calc(ws)
    ws.set_phase("testfix")
    d = keptbook.suite_dir(ws, SUITE)
    d.mkdir(parents=True, exist_ok=True)
    (d / "wrap.sh").write_text(WRAP)
    os.chmod(d / "wrap.sh", 0o755)
    cfg = {k: v for k, v in config().items() if k not in kept.TARGET_KEYS}   # the source half only
    cfg["source_build"] += f" && {source_cp}"
    cfg["cases"].append({"id": "wrapped", "cmd": "./wrap.sh '1+2*3'", "check": "same", "files": ["src/main.c"]})
    write_json(keptbook.config_path(ws, SUITE), cfg)
    return cfg


def _target(ws, cp: str, pre: str = ""):
    tb = config()["target_build"]
    write_json(keptbook.target_path(ws, SUITE), {"target_prebuild": pre, "target_build": f"{tb} && {cp}"})


def test_a_bridge_that_reaches_out_of_its_copy_is_sent_back_with_its_error(ws):
    _setup(ws)
    target_programs(ws, ANSWERS)
    _target(ws, FROM_UP)
    r = kepttarget.verify_unit(ws, keptbook.target_uid(SUITE))
    assert not r["ok"]
    err = r["errors"][0]
    assert "wrap.sh" in err and "$TAK_SUITE_DIR" in err and str(kept.elsewhere(ws, SUITE)) in err
    assert "passes in the copy a test round builds" in err
    assert not kept.elsewhere(ws, SUITE).exists()          # the check's copy is removed

    _target(ws, FROM_VAR)
    assert kepttarget.verify_unit(ws, keptbook.target_uid(SUITE))["ok"]
    assert not kept.elsewhere(ws, SUITE).exists()


@pytest.mark.parametrize("text, said", [("{cut", "is not JSON: "), ("[1]", "must hold one JSON object"),
                                        ('"x"', "must hold one JSON object")])
def test_a_suite_config_that_does_not_read_as_an_object_fails_the_receipt_of_either_half(ws, text, said):
    """Both halves read the source half's config.json. A list there raised in the schema check (`.get` on a list)
    and in the join of the two halves (`list | dict`); a file cut short raised in the reader. Neither left a receipt."""
    _setup(ws)
    target_programs(ws, ANSWERS)
    _target(ws, FROM_VAR)
    p = keptbook.config_path(ws, SUITE)
    p.write_text(text)
    for uid in (keptbook.uid_of(SUITE), keptbook.target_uid(SUITE)):
        r = table.verify_cli(ws, "kept", uid, [])
        assert not r["ok"] and r["errors"] == [e for e in r["errors"] if e.startswith(f"{p} {said}")], (uid, r)
        assert ws.receipt("tests", uid)["errors"] == r["errors"]


def test_a_target_half_whose_source_half_was_never_written_fails_its_receipt(ws):
    """The source half's unit ran out of tries without its config.json; the agent that builds the measure at the
    end has both halves to do, and checked the target half first: "missing file", no receipt."""
    _setup(ws)
    target_programs(ws, ANSWERS)
    _target(ws, FROM_VAR)
    p = keptbook.config_path(ws, SUITE)
    p.unlink()
    r = kepttarget.verify_unit(ws, keptbook.target_uid(SUITE))
    assert not r["ok"] and r["errors"] == [f"missing {p}"]
    assert kept.verify_source(ws, SUITE)["errors"] == r["errors"]        # the source half's own words for it


def test_a_target_that_does_not_build_yet_is_not_the_bridges_problem(ws):
    _setup(ws)
    target_programs(ws, ANSWERS)
    _target(ws, FROM_UP, pre="exit 1")                    # When the target build fails, validate only command shape.
    assert kepttarget.verify_unit(ws, keptbook.target_uid(SUITE))["ok"]
    _target(ws, f"{FROM_VAR} && false")                   # fails in both places: the target's state, not the place
    assert kepttarget.verify_unit(ws, keptbook.target_uid(SUITE))["ok"]
    assert not kept.elsewhere(ws, SUITE).exists()


def test_a_source_half_that_reaches_out_of_its_copy_is_sent_back(ws):
    _setup(ws, source_cp=FROM_UP)
    r = kepttarget.verify_unit(ws, keptbook.uid_of(SUITE))
    assert not r["ok"]
    assert "source_build failed" in r["errors"][0] and "$TAK_SUITE_DIR" in r["errors"][0]
    assert not kept.elsewhere(ws, SUITE).exists()
