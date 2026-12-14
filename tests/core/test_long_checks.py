"""Include long-command instructions and process-liveness checks in every brief, including with hints disabled.
Derive harness verification time estimates from the corpus budget."""

import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest
from conftest import configure
from helpers.acceptance import plan_calc

from tak.core.util import write_json
from tak.phases.common.briefing import LONG_RULE
from tak.phases.table import brief
from tak.testing.diff import difftest

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize("hints", ["on", "off"])
def test_every_brief_says_how_to_run_a_long_check(ws, hints):
    plan_calc(ws)
    configure(ws, hints=hints)
    b = brief(ws, "tests", "difftest.source")
    assert LONG_RULE.strip() in b and "kill -0 <pid>" in b and "| head -c 1000000" in b


def test_the_harness_briefs_say_how_long_the_check_can_take_from_the_runs_budget(ws):
    plan_calc(ws)
    for unit in ("difftest.source", "difftest.harness"):
        assert "for up to 10 minutes (twice `corpus_budget.seconds`, 300 now)" in brief(ws, "tests", unit)
    cfg = difftest.dt_dir(ws) / "config.json"
    write_json(cfg, {"programs": {}, "corpus_budget": {"runs": 12000, "seconds": 900}})
    assert "for up to 30 minutes (twice `corpus_budget.seconds`, 900 now)" in brief(ws, "tests", "difftest.source")
    write_json(cfg, {"programs": {}, "corpus_budget": {"seconds": "a lot"}})      # being written: the default
    assert "for up to 10 minutes" in brief(ws, "tests", "difftest.source")


def _stopped(tmp_path, same_file: bool) -> tuple[str, str]:
    code = ("import signal, time; from tak.cli import _on_signal\n"
            "signal.signal(signal.SIGTERM, _on_signal)\n"
            "open('ready', 'w').write('1')\n"
            "time.sleep(300)\n")
    out, err = tmp_path / "out.log", tmp_path / "err.log"
    with open(out, "w") as fo, open(err, "w") as fe:
        p = subprocess.Popen([sys.executable, "-c", code], cwd=tmp_path, stdout=fo,
                             stderr=fo if same_file else fe, env={**os.environ, "PYTHONPATH": str(ROOT)})
        end = time.time() + 20
        while not (tmp_path / "ready").exists() and time.time() < end:
            time.sleep(0.05)
        p.send_signal(signal.SIGTERM)
        assert p.wait(timeout=20) == 128 + signal.SIGTERM
    return out.read_text(), err.read_text()


def test_a_stopped_tak_says_so_on_its_output(tmp_path):
    out, err = _stopped(tmp_path, same_file=False)
    for text in (out, err):
        assert '"stopped": "tak was stopped by SIGTERM before it ended' in text and "run it again" in text
    (tmp_path / "ready").unlink()
    out, _ = _stopped(tmp_path, same_file=True)          # `> log 2>&1`: said once
    assert out.count('"stopped"') == 1
