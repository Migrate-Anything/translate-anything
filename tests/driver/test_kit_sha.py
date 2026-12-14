"""Record the kit commit and working-tree changes at initialization and every resume; report changes between starts."""

import shutil
import subprocess

from conftest import FIX

from tak.cli import main
from tak.cli.report import runlog, runreport
from tak.core.util import read_jsonl
from tak.driver import journal


def git(d, *args):
    subprocess.run(["git", "-C", str(d), "-c", "user.name=t", "-c", "user.email=t@t", *args], check=True,
                   capture_output=True)


def init(tmp_path):
    return main(["init", str(tmp_path / "tiny-c"), "--pair", "fake-rust", "--out", str(tmp_path / "out")])


def setup(tmp_path, monkeypatch):
    import tak.run.ws as mws
    shutil.copytree(FIX / "tiny-c", tmp_path / "tiny-c")
    kit = tmp_path / "kit"                      # a small stand-in for the kit's checkout
    kit.mkdir()
    (kit / "rule.py").write_text("LIMIT = 3\n")
    git(kit, "init", "-q")
    git(kit, "add", "-A")
    git(kit, "commit", "-qm", "kit")
    monkeypatch.setenv("TAK_PLUGIN_ROOT", str(kit))
    return kit, mws.Workspace(tmp_path / "out")


def test_the_same_kit_at_every_start_says_nothing(tmp_path, monkeypatch):
    _, ws = setup(tmp_path, monkeypatch)
    assert init(tmp_path) == 0 and init(tmp_path) == 0
    k = journal.kit_summary(ws)
    assert [m["kind"] for m in read_jsonl(ws.tak / "runlog" / "kit.jsonl")] == ["start", "resume"]
    assert not k["changed"] and k["start"]["sha"] and not k["start"]["dirty"]
    assert runreport.kit_section(ws) == []


def test_a_kit_changed_between_resumes_is_said_in_the_report(tmp_path, monkeypatch):
    kit, ws = setup(tmp_path, monkeypatch)
    assert init(tmp_path) == 0
    (kit / "rule.py").write_text("LIMIT = 4\n")              # a change in progress
    assert init(tmp_path) == 0
    (kit / "rule.py").write_text("LIMIT = 5\n")              # another one: a different mark
    assert init(tmp_path) == 0
    git(kit, "commit", "-qam", "limit 5")                    # committed: a new commit, nothing in progress
    assert init(tmp_path) == 0
    k = journal.kit_summary(ws)
    assert k["changed"] and len(k["marks"]) == 4
    assert [m["dirty"] for m in k["marks"]] == [False, True, True, False]
    sec = "\n".join(runreport.kit_section(ws))
    assert "## The kit changed during this run" in sec and "do not compare" in sec
    from conftest import skip_analyze
    shutil.copytree(FIX / "tiny-c-docs", ws.source_docs)
    ws._state = None
    skip_analyze(ws)
    ws.set_phase("done")
    from tak.cli.report.reportmd import write_report
    assert "## The kit changed during this run" in write_report(ws, runlog.build(ws))
    assert runlog.build(ws)["meta"]["kit"]["changed"]


def test_a_kit_that_is_no_git_checkout_keeps_its_version(tmp_path, monkeypatch):
    from tak.core.git import kit_mark
    monkeypatch.setenv("TAK_PLUGIN_ROOT", str(tmp_path))
    m = kit_mark()
    assert m["sha"] is None and m["version"] and not m["dirty"]


def test_a_runner_that_starts_again_books_the_time_it_was_stopped(tmp_path, monkeypatch):
    """Exclude idle periods from phase hours; only runner or session initialization records idle_from."""
    import os
    _, ws = setup(tmp_path, monkeypatch)
    assert init(tmp_path) == 0                               # TAK_DRIVER_RUN=test (tests/conftest.py _driver)
    old = 1_000_000_000                                      # 2001: everything of the run last moved then
    for p in (ws.root).rglob("*"):
        os.utime(p, (old, old), follow_symlinks=False)
    monkeypatch.delenv("TAK_DRIVER_RUN")
    assert init(tmp_path) == 0
    monkeypatch.setenv("TAK_DRIVER_RUN", "out.run1-1")
    assert init(tmp_path) == 0
    lines = read_jsonl(ws.tak / "runlog" / "kit.jsonl")
    assert [("idle_from" in k, k.get("driver")) for k in lines] == [(False, "test"), (True, None),
                                                                     (False, "out.run1-1")]
    assert lines[1]["idle_from"] == "2001-09-09T01:46:40"


def test_wall_hours_per_phase_leave_out_the_stopped_time(ws):
    """A phase from 10:00 to 20:00 with the runner stopped from 12:00 to 18:00 (and a stop after the run's end, cut)
    counts 4 hours; the whole run's hours stay wall time."""
    st = ws.state
    st["created"] = "2026-01-01T10:00:00"
    st["history"] = [{"phase": "analyze", "at": "2026-01-01T10:00:00"}, {"phase": "plan", "at": "2026-01-01T20:00:00"}]
    ws.save()
    for k in ({"at": "2026-01-01T10:00:00", "kind": "start"},
              {"at": "2026-01-01T18:00:00", "kind": "resume", "idle_from": "2026-01-01T12:00:00"},
              {"at": "2026-01-01T19:00:00", "kind": "resume", "driver": "r1"},
              {"at": "2026-01-01T23:00:00", "kind": "resume", "idle_from": "2026-01-01T21:00:00"}):
        journal.append(ws.tak / "runlog" / "kit.jsonl", k)
    w = runlog._wall(ws, "2026-01-01T22:00:00")
    assert w["per_phase_hours"] == {"analyze": 4.0, "plan": 1.0}
    assert w["stopped_hours"] == 7.0 and w["total_hours"] == 12.0


def test_stopped_spans_that_overlap_count_once(ws):
    """The runner starts again at 18:00 (nothing moved since 12:00), then runs again, at 18:30, the job that held the
    run since 12:00: one stop of 6.5 hours, not 12.5. A later stop apart from it (a job run by hand) adds its own."""
    st = ws.state
    st["created"] = "2026-01-01T10:00:00"
    st["history"] = [{"phase": "analyze", "at": "2026-01-01T10:00:00"}, {"phase": "plan", "at": "2026-01-01T20:00:00"}]
    ws.save()
    journal.append(ws.tak / "runlog" / "kit.jsonl",
                   {"at": "2026-01-01T18:00:00", "kind": "resume", "idle_from": "2026-01-01T12:00:00"})
    for k in ({"at": "2026-01-01T18:30:00", "from": "2026-01-01T12:00:00", "why": "job `tak a` held the run"},
              {"at": "2026-01-01T19:30:00", "from": "2026-01-01T19:00:00", "why": "job `tak b` held the run"}):
        journal.append(ws.tak / "runlog" / "stopped.jsonl", k)
    assert journal.stopped_spans(ws, "2026-01-01T10:00:00", "2026-01-01T22:00:00") == [
        ("2026-01-01T12:00:00", "2026-01-01T18:30:00"), ("2026-01-01T19:00:00", "2026-01-01T19:30:00")]
    w = runlog._wall(ws, "2026-01-01T22:00:00")
    assert w["stopped_hours"] == 7.0 and w["per_phase_hours"] == {"analyze": 3.0, "plan": 2.0}


def test_a_stop_of_seconds_is_not_printed_as_zero_hours(ws):
    """A runner that starts again seconds after the last move stood still 0.009 h: the cell says nothing, not
    "runner stopped 0.0 h"; a real stop is said."""
    r = runlog.build(ws)
    r["wall"]["stopped_hours"] = 0.009
    assert "runner stopped" not in "\n".join(runreport.markdown(r))
    r["wall"]["stopped_hours"] = 5.279
    assert "runner stopped 5.3 h (not in the phases)" in "\n".join(runreport.markdown(r))
