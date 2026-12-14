"""What tak knows of the program a driver is a session of (Claude Code), seen from outside its adapter.

A driver, the session that asks `tak next` and runs the workflows, is always a session of Claude Code: only its
Workflow tool starts agents from a script (tak/driver/programs/ends.py `runtime`, tak/driver/programs/harness.py `DRIVER`). What is
Claude Code's own (the shape of its log and transcripts, a variable it reads, the name of its process) belongs to
its adapter (tak/driver/programs/claude_code.py) and its card (profiles/harnesses/claude-code/harness.toml). These tests hold
what the rest of the kit gets from the two, byte for byte:
- the run log of a driver run (`runlog.ingest`): the record of the run, the rows it writes into the dispatch record,
  and each trajectory, as golden files (tests/golden/ingest/; TAK_GOLDEN=1 writes them again, for a change meant);
- the two sentences about a driver's background wait (`tak next`, `tak doctor`);
- the session that drives a run, found by its process's name.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest
from conftest import ROOT, configure, profiles_at
from helpers.shell import fake_bin
from helpers.survive import to_plan_root

from tak.cli import doctor
from tak.cli.report import runlog
from tak.driver import dispatch, journal
from tak.driver.programs import ends, harness

GOLDEN = Path(__file__).resolve().parents[1] / "golden" / "ingest"
SESSION = "sess-9"
AT = "2026-11-27T10:00:00"                         # every time tak itself writes in these tests


def _usage(i, cw, cr, o, ttl="5m"):
    return {"input_tokens": i, "cache_creation_input_tokens": cw, "cache_read_input_tokens": cr, "output_tokens": o,
            "cache_creation": {f"ephemeral_{ttl}_input_tokens": cw}}


def _lines(path: Path, lines: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(json.dumps(x) for x in lines) + "\n")


def _agent_transcript(path: Path, model: str, effort: str = "low") -> None:
    """An agent's transcript as Claude Code writes it: its task, a request, a thinking block, a tool call with a long
    argument, its failed result, a compaction, an answer streamed twice, and Claude Code's own error message."""
    _lines(path, [
        {"type": "user", "timestamp": "2026-10-31T10:00:00Z", "version": "2.1.300",
         "message": {"role": "user", "content": "You are work unit `A` ... run tak brief " + "t" * 1200}},
        {"type": "api-request", "id": "r1", "timestamp": "2026-10-31T10:00:01Z"},
        {"type": "assistant", "requestRef": "r1", "timestamp": "2026-10-31T10:00:03Z", "requestedModel": model,
         "effort": effort, "message": {"id": "m1", "model": model, "usage": _usage(10, 1000, 10000, 400),
                                       "content": [{"type": "thinking", "thinking": "hmm" * 10}]}},
        {"type": "assistant", "requestRef": "r1", "timestamp": "2026-10-31T10:00:04Z", "requestedModel": model,
         "message": {"id": "m1", "model": model, "usage": _usage(10, 1000, 10000, 400), "content": [
             {"type": "tool_use", "id": "t1", "name": "Write", "input": {"file_path": "a.rs", "content": "x" * 5000}}]}},
        {"type": "user", "timestamp": "2026-10-31T10:00:05Z",
         "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t1", "is_error": True,
                                                  "content": "denied"}]}},
        {"type": "system", "subtype": "compact_boundary", "timestamp": "2026-10-31T10:00:06Z",
         "compactMetadata": {"trigger": "auto", "preTokens": 178958, "postTokens": 11294}},
        {"type": "assistant", "timestamp": "2026-10-31T10:00:09Z", "requestedModel": model,
         "message": {"id": "m2", "model": model, "stop_reason": "end_turn", "usage": _usage(10, 1000, 10000, 200),
                     "content": [{"type": "text", "text": "done"}]}},
        {"type": "assistant", "isApiErrorMessage": True, "timestamp": "2026-10-31T10:00:10Z",
         "message": {"id": "e", "model": "<synthetic>", "usage": _usage(0, 0, 0, 0),
                     "content": [{"type": "text", "text": "API Error: 529 Overloaded"}]}},
    ])


def _driver_transcript(path: Path, version: str | None = "2.1.300") -> None:
    """The driver session's own transcript: a first prompt longer than the run log keeps, one answer."""
    _lines(path, [
        {"type": "user", "timestamp": "2026-10-31T09:59:00Z", **({"version": version} if version else {}),
         "message": {"role": "user", "content": "/translate-anything:translate S --pair a-b --headless " + "p" * 5000}},
        {"type": "assistant", "timestamp": "2026-10-31T09:59:05Z", "effort": "high",
         "message": {"id": "d1", "model": "claude-opus-5-5", "usage": _usage(10, 100, 1000, 100, "1h"),
                     "content": [{"type": "text", "text": "ok"}]}},
    ])


def _agent(label: str, aid: str | None, **more) -> dict:
    return {"type": "workflow_agent", "label": label, **({"agentId": aid} if aid else {}),
            "model": "claude-sonnet-5-5", "state": "done", "durationMs": 60000, "tokens": 100, **more}


def _log(path: Path, flows: dict[str, list[dict]], results: list[dict], version: str | None = None) -> None:
    """A driver's log: its init line, a line with a time, each workflow's agents, a later time, its result lines."""
    ev = [{"type": "system", "subtype": "init", "session_id": SESSION, "model": "claude-opus-5-5",
           **({"claude_code_version": version} if version else {})},
          {"type": "user", "timestamp": "2026-10-31T10:00:00Z"}]
    ev += [{"type": "system", "subtype": "task_progress", "task_id": wf, "workflow_progress": ags}
           for wf, ags in flows.items()]
    ev.append({"type": "assistant", "timestamp": "2026-10-31T12:00:00Z"})
    _lines(path, ev + [{"type": "result", "session_id": SESSION, **r} for r in results])


@pytest.fixture
def home(tmp_path, monkeypatch):
    """Claude Code's folder, the test's own; and one time for all tak writes."""
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "claude"))
    monkeypatch.setattr(dispatch, "now", lambda: AT)
    monkeypatch.setattr(runlog, "now", lambda: AT)
    return tmp_path / "claude" / "projects" / "-x"


def _sent(ws, tmp_path, units) -> str:
    label = dispatch.new_label(ws, "plan")
    dispatch.start(ws, "plan", label, list(units), tmp_path / f"{label}.js")
    return label


def _same_as_golden(name: str, ws, run: str, label: str, tmp_path: Path) -> None:
    """All `runlog.ingest` wrote for the driver run `run`, as it is on the disk: the run's record, the dispatch record
    with its agents' rows, each trajectory. The test's folder is a fixed word; the dispatch record's own two fields
    that the machine decides (the pid of the session the tests run in, whether the target's history could be locked)
    are left out."""
    d = journal.folder(ws)
    parts = [(f"runs/{run}.json", (d / "runs" / f"{run}.json").read_text()),
             ("dispatch", dispatch.path(ws, "plan", label).read_text())]
    traj = d / "trajectories" / run
    parts += [(f"trajectories/{p.name}", p.read_text()) for p in sorted(traj.iterdir())] if traj.is_dir() else []
    got = "".join(f"== {k}\n{v.rstrip()}\n" for k, v in parts)
    for folder in {str(tmp_path), str(tmp_path.resolve())}:
        got = got.replace(folder, "<tmp>")
    got = re.sub(r'^\s*"(driver_pid|git_lock)": [^\n]*\n', "", got, flags=re.MULTILINE)
    f = GOLDEN / f"{name}.txt"
    if os.environ.get("TAK_GOLDEN"):
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(got)
    assert got == f.read_text(), f"the run log of {name} changed (TAK_GOLDEN=1 writes it again, for a change meant)"


TWO_MODELS = {"claude-opus-5-5": {"inputTokens": 10, "outputTokens": 100, "cacheReadInputTokens": 1000,
                                  "cacheCreationInputTokens": 100, "cacheCreationEphemeral5mInputTokens": 30,
                                  "cacheCreationEphemeral1hInputTokens": 70, "costUSD": 1.0,
                                  "contextWindow": 200000, "maxOutputTokens": 32000},
              "claude-sonnet-5-5": {"inputTokens": 20, "outputTokens": 1200, "cacheReadInputTokens": 20000,
                                    "cacheCreationInputTokens": 2000, "costUSD": 2}}


def test_the_run_log_of_a_driver_run_that_ended(ws, home, tmp_path):
    """A run with its result line: three agents of a workflow tak sent (one with a transcript, one with none, one
    that ended on an error), one agent that never started (left out), a workflow no dispatch record matches; two
    turns, the first ended on an error Claude Code names a usage limit with no status of its own."""
    label = _sent(ws, tmp_path, ["A", "B", "C"])
    _driver_transcript(home / f"{SESSION}.jsonl")
    sub = home / SESSION / "subagents" / "workflows"
    _agent_transcript(sub / "wf1" / "agent-a1.jsonl", "claude-sonnet-5-5")
    _agent_transcript(sub / "wf1" / "agent-a3.jsonl", "claude-sonnet-5-5", "max")
    _agent_transcript(sub / "wf2" / "agent-a4.jsonl", "claude-haiku-5-5")
    log = tmp_path / "test.log"                     # the run's id is the log's name: TAK_DRIVER_RUN of the tests
    _log(log, {"w1": [_agent("plan:A", "a1", startedAt=1793440800000, lastProgressAt=1793448900000),
                      _agent("plan:B", "a2", model="claude-haiku-5-5", tokens=250),
                      _agent("plan:C", "a3", state="error", error="API Error: 529 Overloaded"),
                      _agent("plan:never", None, state="start")],
               "w2": [_agent("scaffold:X", "a4")]},
         [{"subtype": "success", "is_error": True, "result": "something odd", "api_error": "usage_limit_reached",
           "num_turns": 2, "duration_ms": 1000, "stop_reason": "end_turn"},
          {"subtype": "success", "is_error": False, "result": "done", "total_cost_usd": 3.0, "duration_ms": 3_600_000,
           "duration_api_ms": 7_200_000, "num_turns": 4, "modelUsage": TWO_MODELS}], version="2.1.316")
    r = runlog.ingest(ws, log, "exited")
    assert (r["agents"], r["agents_without_transcript"], r["estimated"]) == (4, 1, False)
    _same_as_golden("ended", ws, "test", label, tmp_path)


def test_the_run_log_of_a_driver_run_that_was_cut(ws, home, tmp_path):
    """A run killed before Claude Code wrote a result line: its cost is estimated from the tokens of its transcripts
    at config `prices` (a model with no price there: 0), and its version is the one its transcript names."""
    configure(ws, prices={"claude-sonnet-5-5": {"in": 3, "out": 15}})
    ws._state = None
    label = _sent(ws, tmp_path, ["A"])
    _driver_transcript(home / f"{SESSION}.jsonl")
    _agent_transcript(home / SESSION / "subagents" / "workflows" / "wf1" / "agent-a1.jsonl", "claude-sonnet-5-5")
    log = tmp_path / "test.log"
    _log(log, {"w1": [_agent("plan:A", "a1")]}, [])
    r = runlog.ingest(ws, log, "stuck")
    assert r["estimated"] and r["claude_code_version"] == "2.1.300"
    _same_as_golden("cut", ws, "test", label, tmp_path)


def test_the_run_log_of_a_driver_run_on_models_claude_code_has_no_price_for(ws, home, tmp_path):
    """Two models behind a gateway (`costBasis: unknown`), one with a price in config `prices` and one without; the
    agent's transcript names its model without the gateway's provider part."""
    configure(ws, prices={"fai/Small": {"in": 1, "out": 2, "cache_read": 0.1}})
    ws._state = None
    label = _sent(ws, tmp_path, ["A"])
    _driver_transcript(home / f"{SESSION}.jsonl", version=None)
    _agent_transcript(home / SESSION / "subagents" / "workflows" / "wf1" / "agent-a1.jsonl", "Small")
    log = tmp_path / "test.log"
    small = {**TWO_MODELS["claude-sonnet-5-5"], "costBasis": "unknown"}
    _log(log, {"w1": [_agent("plan:A", "a1", model="fai/Small")]},
         [{"subtype": "success", "is_error": False, "result": "done", "total_cost_usd": 3.0, "duration_ms": 60_000,
           "num_turns": 1, "modelUsage": {"claude-opus-5-5": TWO_MODELS["claude-opus-5-5"], "fai/Small": small,
                                          "fai/Other": {**small, "costUSD": 0.5}}}])
    r = runlog.ingest(ws, log, "exited")
    assert r["models"]["fai/Small"]["priced_by"] == "config" and r["models"]["fai/Other"]["unpriced"]
    assert r["claude_code_version"] is None
    _same_as_golden("gateway", ws, "test", label, tmp_path)


# ---------------------------------------------------------------- the two sentences about a driver's background wait
BG = "CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS"
WARNING = ("CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS is not 0: a headless `claude -p` driver stops workflows 10 minutes "
           "after its last turn")
HINT = ("export CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS=0 before a headless `claude -p` driver run: otherwise it stops "
        "running workflows 10 minutes after its last turn")
NESTED = "note: nested subagents disabled; tak does not need them"


@pytest.mark.parametrize("value, warned", [(None, True), ("600000", True), ("0", False)])
def test_tak_next_warns_a_driver_whose_workflows_would_be_stopped(ws, monkeypatch, value, warned):
    """The answer that hands a workflow to the driver says so when Claude Code would stop it 10 minutes after the
    driver's last turn; with the variable at 0 it has no `warning` at all."""
    monkeypatch.delenv(BG, raising=False)
    if value is not None:
        monkeypatch.setenv(BG, value)
    a = to_plan_root(ws)
    assert a.get("warning") == (WARNING if warned else None) and ("warning" in a) == warned


def test_tak_doctor_says_how_to_keep_a_drivers_workflows_running(monkeypatch):
    """The doctor's last hints, in this order: the variable to set before a headless driver run, then the note on
    nested subagents; each only when its variable says so, and only for a run that has a driver (the Workflow
    route): a run of the process route starts every agent itself, and a hint about a driver's program is not about
    it."""
    def hints():
        return doctor.doctor(None, {"harness": "fake"}, None, None, None, False)["hints"]
    monkeypatch.delenv(BG, raising=False)
    monkeypatch.setenv("CLAUDE_CODE_MAX_SUBAGENT_SPAWN_DEPTH", "1")
    assert HINT not in hints() and NESTED not in hints()        # the card `fake`: the process route
    monkeypatch.setattr(doctor.swarm, "route_of", lambda cfg: "workflow")
    monkeypatch.setenv("CLAUDE_CODE_MAX_SUBAGENT_SPAWN_DEPTH", "1")
    assert hints()[-2:] == [HINT, NESTED]
    monkeypatch.setenv(BG, "0")
    monkeypatch.setenv("CLAUDE_CODE_MAX_SUBAGENT_SPAWN_DEPTH", "2")
    assert HINT not in hints() and NESTED not in hints()
    monkeypatch.setenv(BG, "1")
    assert hints()[-1] == HINT


# ---------------------------------------------------------------- the session that drives a run
SESSION_SH = '#!/bin/sh\necho $$ > "$SESSION_PID"\n"$@"\nexit $?\n'


def driven_by(tmp_path: Path, name: str, profiles: Path | None = None) -> tuple[str, int]:
    """(what `dispatch.driver_id()` says, the pid of the session) for a tak command a session started: a program
    whose process is named `name` (a script: the kernel names a script's process after its file when its first line
    gives the interpreter's whole path), which runs the command as a child and waits for it. No runner started it
    (TAK_DRIVER_RUN is not set). `profiles`: the kit's profiles folder for the command."""
    session = fake_bin(tmp_path, {name: SESSION_SH}) / name
    env = {k: v for k, v in os.environ.items() if k != "TAK_DRIVER_RUN"}
    env |= {"SESSION_PID": str(tmp_path / "session.pid"), "PYTHONPATH": str(ROOT)}
    if profiles:
        env["TAK_PROFILES_DIR"] = str(profiles)
    r = subprocess.run([str(session), sys.executable, "-c",
                        "from tak.driver import dispatch; print(dispatch.driver_id())"],
                       capture_output=True, text=True, timeout=60, check=False, env=env)
    assert r.returncode == 0, r.stdout + r.stderr
    return r.stdout.strip(), int((tmp_path / "session.pid").read_text())


needs_proc = pytest.mark.skipif(not Path("/proc/self/comm").exists(), reason="no /proc: no process has a name here")


@needs_proc
def test_a_session_of_claude_code_is_the_driver_of_the_commands_it_runs(tmp_path):
    """A person's session of Claude Code runs `tak next`: the nearest process above the command that is named as
    Claude Code's is the driver, and the dispatch records it sends carry its pid."""
    said, pid = driven_by(tmp_path, "claude")
    assert said == f"pid:{pid}"


@needs_proc
def test_the_name_of_a_drivers_process_is_its_cards(tmp_path):
    """The name tak looks for is the driver's card's (`process`), not a word in the kit's code: a kit whose card of
    Claude Code names another process takes a session of that name for the driver. (The kit looked for a process
    named `claude` wherever it ran: a session of any other name was no driver, and its commands were "manual" or,
    as here under a session of Claude Code, some session further up.)"""
    assert harness.load(harness.DRIVER).process == "claude"
    assert harness.load("codex").process is None and harness.load("fake").process is None
    card = (ROOT / "profiles" / "harnesses" / harness.DRIVER / harness.FILE).read_text()
    mine = tmp_path / "profiles" / "harnesses" / harness.DRIVER
    mine.mkdir(parents=True)
    (mine / harness.FILE).write_text(card.replace('process = "claude"', 'process = "fakeagent"'))
    said, pid = driven_by(tmp_path, "fakeagent", tmp_path / "profiles")
    assert said == f"pid:{pid}"
    said, pid = driven_by(tmp_path, "fakeagent")                # the kit's own card: no session of Claude Code
    assert said != f"pid:{pid}"


def test_a_kit_with_no_card_of_the_driver_finds_no_driver_session(tmp_path, monkeypatch):
    """The driver's card cannot be read (a folder of profiles with no cards): no process is looked for, and a
    command no runner started is a person's."""
    profiles_at(tmp_path)
    monkeypatch.delenv("TAK_DRIVER_RUN")
    assert harness.driver_process() is None
    assert dispatch.driver_pid() is None and dispatch.driver_id() == "manual"


def test_the_drivers_reader_is_the_reader_of_the_drivers_card():
    """Which program a driver is a session of is said in two places, and they agree: the reader of a driver's log
    (ends.runtime) is the reader the driver's card names."""
    assert ends.runtime() is harness.reader(harness.load(harness.DRIVER))
