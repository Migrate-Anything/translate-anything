"""tak/driver/programs/claude_code.py: the four readers of Claude Code's messages (`usage`, `calls`, `actions` of an agent's
log, `transcript_usage` of a transcript) on one log that holds each case they read differently. The numbers are
pinned: they are what runlog.json and the trajectories hold, and the readers share one walk over the lines."""
import json

import pytest

from tak.driver.programs import claude_code

LINES = [
    {"type": "system", "subtype": "init", "session_id": "s-1", "model": "claude-x", "claude_code_version": "9.9.9"},
    {"type": "user", "timestamp": "2026-01-01T00:00:00Z", "message": {"role": "user", "content": "do the unit"}},
    {"type": "api-request", "id": "r1", "timestamp": "2026-01-01T00:00:01Z"},
    # a message streamed twice: the last line of its id counts
    {"type": "assistant", "timestamp": "2026-01-01T00:00:02Z", "requestRef": "r1", "effort": "high", "version": "9.9.9",
     "message": {"id": "m1", "model": "claude-x", "usage": {"input_tokens": 3, "output_tokens": 1},
                 "content": [{"type": "thinking", "thinking": "hmm"}]}},
    {"type": "assistant", "timestamp": "2026-01-01T00:00:03Z", "requestRef": "r1",
     "message": {"id": "m1", "model": "claude-x", "stop_reason": "tool_use",
                 "usage": {"input_tokens": 3, "cache_creation_input_tokens": 7, "cache_read_input_tokens": 11,
                           "output_tokens": 5, "cache_creation": {"ephemeral_1h_input_tokens": 2}},
                 "content": [{"type": "text", "text": "ok"},
                             {"type": "tool_use", "id": "t1", "name": "Bash", "input": {"command": "ls"}},
                             {"type": "tool_use", "id": "t1", "name": "Bash", "input": {"command": "ls"}},
                             {"type": "tool_use", "name": "Write",
                              "input": {"file_path": "a.py", "content": "x" * 5000}},
                             {"type": "tool_use", "name": "Edit", "input": {"file_path": "b.py"}},
                             "not a block"]}},
    {"type": "user", "timestamp": "2026-01-01T00:00:04Z",
     "message": {"role": "user", "content": [
         {"type": "tool_result", "tool_use_id": "t1", "is_error": True, "content": "no such file"},
         {"type": "tool_result", "tool_use_id": "t1", "is_error": True, "content": [{"type": "text", "text": "again"}]},
         {"type": "tool_result", "is_error": True, "content": "no id"},
         {"type": "tool_result", "tool_use_id": "t2", "content": "fine"}]}},
    {"type": "user", "timestamp": "2026-01-01T00:00:05Z", "isMeta": True,
     "message": {"role": "user", "content": [{"type": "text", "text": "a note"}]}},
    {"type": "system", "subtype": "compact_boundary", "timestamp": "2026-01-01T00:00:06Z",
     "compactMetadata": {"trigger": "auto", "preTokens": 900, "postTokens": 90}},
    {"type": "user", "timestamp": "2026-01-01T00:00:07Z", "isCompactSummary": True,
     "message": {"role": "user", "content": "summary"}},
    # Claude Code's own error message: its usage is kept by transcript_usage, left out by the others
    {"type": "assistant", "timestamp": "2026-01-01T00:00:08Z", "isApiErrorMessage": True,
     "message": {"id": "m2", "model": "<synthetic>", "usage": {"input_tokens": 100, "output_tokens": 100},
                 "content": [{"type": "text", "text": "API Error: 529 overloaded"}]}},
    {"type": "assistant", "timestamp": "2026-01-01T00:00:09Z", "requestedModel": "claude-x", "uuid": "u3",
     "message": {"model": "gw/other", "usage": {"input_tokens": 1, "output_tokens": 2},
                 "content": [{"type": "redacted_thinking", "data": "zz"},
                             {"type": "tool_use", "id": "t3", "name": "MultiEdit", "input": {"file_path": "c.py"}},
                             {"type": "tool_use", "id": "t4", "name": "NotebookEdit",
                              "input": {"notebook_path": "d.ipynb"}},
                             {"type": "tool_use", "id": "t5", "name": "Bash", "input": {"command": 3}}]}},
    {"type": "assistant", "message": "not a dict"},
    {"type": "result", "subtype": "success", "num_turns": 2, "duration_api_ms": 77, "total_cost_usd": 0.5},
]


@pytest.fixture
def log(tmp_path, monkeypatch):
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "claude"))      # no transcript of the session: the log's own
    p = tmp_path / "agent.log"
    p.write_text("".join(json.dumps(d) + "\n" for d in LINES))
    return p


def test_an_agents_tokens_are_the_last_line_of_each_message_and_claude_codes_own_error_is_left_out(log):
    assert claude_code.usage(log) == {
        "models": {"claude-x": {"tokens": {"in": 3, "cw5m": 5, "cw1h": 2, "cr": 11, "out": 5}, "cost_usd": None,
                                "basis": None},
                   "gw/other": {"tokens": {"in": 1, "cw5m": 0, "cw1h": 0, "cr": 0, "out": 2}, "cost_usd": None,
                                "basis": None}},
        "cost_usd": 0.5, "version": "9.9.9", "turns": 2, "api_ms": 77, "ended": True}


def test_an_agents_calls_count_a_tool_call_and_a_failure_once_per_id(log):
    assert claude_code.calls(log) == {
        "answered": {"claude-x": 1, "gw/other": 1},
        "tools": {"Bash": 2, "Write": 1, "Edit": 1, "MultiEdit": 1, "NotebookEdit": 1},
        "tool_errors": 2, "compactions": 1}


def test_an_agents_actions_are_its_commands_and_the_files_of_its_edit_tools_once_per_id(log):
    # a second call with no id is taken for the first one (b.py)
    assert claude_code.actions(log) == {"commands": ["ls"], "writes": ["a.py", "c.py", "d.ipynb"]}


def test_a_transcript_counts_every_block_keeps_claude_codes_own_tokens_and_tells_its_steps(log):
    u = claude_code.transcript_usage(log, lambda err: (529, "overloaded"))
    events = u.pop("events")
    assert u == {
        "tokens": {"in": 104, "cw5m": 5, "cw1h": 2, "cr": 11, "out": 107}, "weight": 650.35, "model": "gw/other",
        "effort": "high", "version": "9.9.9", "answered": {"claude-x": 1, "gw/other": 1}, "requested": {"claude-x": 1},
        "compactions": 1, "compact": [{"at": "2026-01-01T00:00:06Z", "trigger": "auto", "pre": 900, "post": 90}],
        "api_ms": 2000, "prompt": "do the unit",
        "tools": {"Bash": 3, "Write": 1, "Edit": 1, "MultiEdit": 1, "NotebookEdit": 1}, "tool_errors": 3}
    t = "2026-01-01T00:00:0"
    assert events == [
        {"at": t + "0Z", "kind": "user", "chars": 11},
        {"at": t + "2Z", "kind": "thinking", "chars": 3},
        {"at": t + "3Z", "kind": "assistant", "chars": 2, "model": "claude-x", "stop_reason": "tool_use"},
        {"at": t + "3Z", "kind": "tool", "name": "Bash", "id": "t1", "args": {"command": "ls"}},
        {"at": t + "3Z", "kind": "tool", "name": "Bash", "id": "t1", "args": {"command": "ls"}},
        {"at": t + "3Z", "kind": "tool", "name": "Write", "id": None,
         "args": {"file_path": "a.py", "content": "x" * claude_code.CAP, "content_len": 5000}},
        {"at": t + "3Z", "kind": "tool", "name": "Edit", "id": None, "args": {"file_path": "b.py"}},
        {"at": t + "4Z", "kind": "tool_result", "id": "t1", "is_error": True, "chars": 12},
        {"at": t + "4Z", "kind": "tool_result", "id": "t1", "is_error": True, "chars": 5},
        {"at": t + "4Z", "kind": "tool_result", "id": None, "is_error": True, "chars": 5},
        {"at": t + "4Z", "kind": "tool_result", "id": "t2", "is_error": False, "chars": 4},
        {"at": t + "5Z", "kind": "user", "chars": 6},
        {"at": t + "6Z", "kind": "compact", "trigger": "auto", "pre": 900, "post": 90},
        {"at": t + "7Z", "kind": "user", "chars": 7},
        {"at": t + "8Z", "kind": "api_error", "status": 529, "api_kind": "overloaded",
         "error": "API Error: 529 overloaded"},
        {"at": t + "9Z", "kind": "thinking", "chars": 2},
        {"at": t + "9Z", "kind": "tool", "name": "MultiEdit", "id": "t3", "args": {"file_path": "c.py"}},
        {"at": t + "9Z", "kind": "tool", "name": "NotebookEdit", "id": "t4", "args": {"notebook_path": "d.ipynb"}},
        {"at": t + "9Z", "kind": "tool", "name": "Bash", "id": "t5", "args": {"command": 3}}]
    assert list(events[-5]) == ["at", "kind", "status", "api_kind", "error"]      # the trajectory's key order


@pytest.mark.parametrize("content", [None, {"type": "text", "text": "not a list"}, 7])
def test_a_user_message_with_no_blocks_and_no_text_stops_no_reader(tmp_path, content):
    """A `user` message whose content is neither a text nor a list of blocks (null, an object) holds no block for any
    of the four readers: the transcript's reader does not stop on it, and the lines around it still count."""
    p = tmp_path / "t.jsonl"
    odd = {"type": "user", "timestamp": "2026-01-01T00:00:01Z", "message": {"role": "user", "content": content}}
    p.write_text("".join(json.dumps(d) + "\n" for d in (LINES[1], odd, *LINES[2:])))
    u = claude_code.transcript_usage(p, lambda err: (529, "overloaded"))
    whole = tmp_path / "whole.jsonl"
    whole.write_text("".join(json.dumps(d) + "\n" for d in LINES))
    assert u == claude_code.transcript_usage(whole, lambda err: (529, "overloaded"))
    assert claude_code.calls(p) == claude_code.calls(whole) and claude_code.actions(p) == claude_code.actions(whole)
