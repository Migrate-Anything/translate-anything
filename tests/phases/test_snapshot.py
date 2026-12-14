"""The snapshot of a run's words (tak/cli/report/snapshot.py): every brief its dispatch records name, REPORT.md, and
ANALYSIS.md and DEPS.md made again, word for word, so a change that only moves code shows any byte it changes. Three
fake runs are held as golden files (tests/golden/snapshot/): `briefs_run` here (the run of
tests/phases/test_brief_size.py: ten briefs, the plan, the code, its review, the masters), `full_flow`
(tests/driver/test_flow.py, every unit of a whole run) and `modules` (tests/boundary/test_modules.py, a repo split into
modules). A tool of the kit's developers compares two kits on copies of old runs.

Which kinds of brief (a kind with a brief of tak/phases/table.py KINDS) the golden files hold, and which they do not:
tests/phases/test_brief_kinds.py `NOT_COVERED`, checked against the files. A kind that has more than one form by
the run's data is held in one of them only (the review of a unit's code, not of a layer file; a kept suite's unit,
not its target build). A comparison of two kits on copies of old runs reaches the kinds its runs dispatched.
"""
import shutil

import pytest
from helpers.briefs import size_run
from helpers.snapshot import files, same_as_golden

from tak.cli.report import snapshot
from tak.cli.workspaces import clone_workspace
from tak.core.util import write_json

PHASES = [("plan", "ROOT"), ("plan", "Lexer"), ("scaffold", "Lexer"), ("implement", "Lexer"),
          ("decide", "decisions.review"), ("review", "Lexer"), ("materials", "plan"), ("testfix", "master"),
          ("measure", "master"), ("tests", "master")]


@pytest.fixture
def run(tmp_path, monkeypatch):
    return size_run(tmp_path, monkeypatch)


def test_the_briefs_and_the_report_of_the_fake_run_are_the_golden_ones(run, tmp_path):
    same_as_golden("briefs_run", run, tmp_path, units=PHASES)


def test_two_copies_at_paths_of_any_length_give_the_same_bytes(run, tmp_path):
    """The run's own paths are fixed words, and nothing else of a copy shows: a cut made at a count of characters
    (a hint's, a died agent's words) would show a longer path here. (The copies' report names the run they were
    copied from: the test's folder is a fixed word too.)"""
    got = []
    for name in ("a", "a-folder-with-a-much-longer-name"):
        c = clone_workspace(run, tmp_path / name / "out")
        snapshot.take(c.root, tmp_path / f"snap-{name}", extra={str(tmp_path): "<tmp>"}, units=PHASES)
        got.append(files(tmp_path / f"snap-{name}"))
    assert got[0] == got[1]
    assert len(got[0]) == len(PHASES) + 1
    assert not any(str(tmp_path) in t for t in got[0].values())
    assert "<ws>" in got[0]["top/plan/ROOT.md"] and "<kit>" in got[0]["top/plan/ROOT.md"]


def test_the_units_are_those_of_the_dispatch_records_and_a_brief_that_fails_is_written_as_an_error(run, tmp_path):
    from tak.driver import dispatch
    dispatch.start(run, "implement", "implement_1", ["Lexer", "Parser"], tmp_path / "swarm.js")
    dispatch.start(run, "implement", "implement_2", ["Lexer"], tmp_path / "swarm.js")
    dispatch.start(run, "nophase", "nophase_1", ["x/y"], tmp_path / "swarm.js")
    assert [(p, u) for _, p, u in snapshot.pairs_of(run)] == [("implement", "Lexer"), ("implement", "Parser"),
                                                              ("nophase", "x/y")]
    out = tmp_path / "snap"
    snapshot.take(run.root, out)
    assert sorted(files(out)) == ["REPORT.md", "top/implement/Lexer.md", "top/implement/Parser.md",
                                  "top/nophase/x_y.md"]
    assert (out / "top/nophase/x_y.md").read_text() == "ERROR: TakError: unknown phase nophase\n"


def test_a_modules_units_are_in_its_own_folder(run, tmp_path):
    """A repo split into modules: each module's workspace has its own dispatch records."""
    from tak.driver import dispatch
    from tak.run.ws import ModuleWorkspace
    d = run.tak / "modules" / "core"
    d.mkdir(parents=True)
    shutil.copy(run.tak / "state.json", d / "state.json")
    write_json(d / "dispatch" / "plan" / "plan_1.json", {"label": "plan_1", "phase": "plan", "units": ["ROOT"],
                                                         "started": "2026-01-01T00:00:00", "status": "finished"})
    dispatch.start(run, "plan", "plan_1", ["ROOT"], tmp_path / "swarm.js")
    got = [(w.module, p, u) for w, p, u in snapshot.pairs_of(run)]
    assert got == [(None, "plan", "ROOT"), ("core", "plan", "ROOT")]
    assert isinstance(snapshot.pairs_of(run)[1][0], ModuleWorkspace)


def test_the_report_masks_only_what_the_clock_or_the_machine_writes():
    text = ("- Generated: 2026-11-26T10:00:00\n| Wall time | 1.5 h total, 0.2 h in 3 driver runs |\n"
            "| Lines of code (source → target) | 120 → 140 (tokei 12.1.2; no tests) |\n"
            "| implement | 2026-11-26T10:00:00 | killed | `Lexer` | — |\n| Tests | 5/5 |\n")
    assert snapshot.report_masks(text) == (
        "- Generated: <t>\n| Wall time | <n> h total, <n> h in 3 driver runs |\n"
        "| Lines of code (source → target) | <loc> |\n| implement | <t> | killed | `Lexer` | — |\n| Tests | 5/5 |\n")
    assert snapshot.fixed("/a/b/c and /a/b", {"/a/b": "<ws>", "/a/b/c": "<x>"}) == "<x> and <ws>"
