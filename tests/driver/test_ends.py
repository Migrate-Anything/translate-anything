"""How a driver run ended, read once (tak/driver/programs/ends.py run_end, `tak driver ended`), and the Claude Code reader
behind it (tak/driver/programs/claude_code.py)."""

import json

import pytest
from conftest import configure
from helpers.survive import to_plan_root

from tak.cli import main
from tak.driver import dispatch, journal
from tak.driver.programs import claude_code, ends, harness

SESSION = "sess-1"
# Representative driver-log endings, abbreviated.
ANSWER = {"type": "result", "subtype": "success", "is_error": False, "result": "done", "session_id": SESSION}
TUNNEL = {"type": "result", "subtype": "success", "is_error": True, "api_error_status": 530, "session_id": SESSION,
          "result": "API Error: 530 litellm.APIError: APIError: OpenAIException - Error code: 530 - {'title': 'Error "
                    "1033: Cloudflare Tunnel error', 'status': 530}"}
# A gateway's 400 for a prompt over the context window (DeepSeek V4 Flash behind a LiteLLM gateway), cut short.
OVERFLOW = ("API Error: 400 litellm.ContextWindowExceededError: litellm.BadRequestError: ContextWindowExceededError: "
            "Hosted_vllmException - {\"error\":{\"message\":\"This model's maximum context length is 278528 tokens. "
            "However, you requested 32000 output tokens and your prompt contains at least 246529 input tokens\"}}")
LIMIT_EVENT = {"type": "rate_limit_event", "rate_limit_info": {"status": "rejected", "resetsAt": 1790000000}}


def retry(n, status=530, error="server_error"):
    return {"type": "system", "subtype": "api_retry", "attempt": n, "max_retries": 10, "error_status": status,
            "error": error, "session_id": SESSION}


def err(status, text):
    return {**TUNNEL, "api_error_status": status, "result": text}


def write(path, lines):
    path.write_text("\n".join(x if isinstance(x, str) else json.dumps(x) for x in lines) + "\n")
    return path


@pytest.mark.parametrize("lines, why, status, wait", [
    ([ANSWER], "exited", None, None),
    ([retry(1), retry(2), ANSWER], "exited", None, None),           # Claude Code's own retries got through
    ([retry(10), TUNNEL], "gateway_down", 530, "gateway_down"),     # it gave up: the driver run ended on the error
    ([retry(6), retry(7)], "gateway_down", 530, "gateway_down"),    # cut while it was still retrying
    ([retry(3, None, "connection_error")], "gateway_down", None, "gateway_down"),       # no answer at all
    ([retry(3, 429, "rate_limit")], "session_limit", 429, "session_limit"),            # cut while a limit held
    ([retry(3, 400, "invalid_request")], "exited", 400, None),       # asked again on no outage: the run was cut
    ([err(None, "API Error: Connection error.")], "gateway_down", None, "gateway_down"),
    ([err(403, "Failed to authenticate. API Error: 403 litellm.APIError: The requested model 'claude-haiku-5' is not "
               "allowed")], "gateway_config", 403, None),
    ([err(403, "Failed to authenticate. API Error: 403 Attention Required! | Cloudflare")], "gateway_down", 403,
     "gateway_down"),                                               # a firewall's page: it passes
    ([err(429, "API Error: Request rejected (429) · weekly usage quota")], "session_limit", 429, "session_limit"),
    ([err(400, "API Error: 400 This API key reached its weekly usage quota (100%).")], "session_limit", 400,
     "session_limit"),                                              # a limit said in words: once a crash
    ([err(None, "Bash failed")], "exited", None, None),
    ([err(400, OVERFLOW)], "context_overflow", 400, None),
    ([err(400, "API Error: 400 litellm.BadRequestError: OpenAIException - Input exceeds maximum input tokens for "
               "x/Model: estimated 500783 input tokens, max input 500000")], "context_overflow", 400, None),
    ([err(400, "API Error: 400 litellm.BadRequestError: unknown parameter 'thinking'")], "bad_request", 400, None),
    ([err(418, "API Error: 418 the gateway is a teapot")], "api_error", 418, None),
    ([ANSWER, "Error: Background tasks still running"], "bg_ceiling", None, None),
])
def test_the_end_of_a_driver_run_is_read_once(tmp_path, lines, why, status, wait):
    """Classify API failures as retryable waits, permanent stops, or explanatory notes for the runner."""
    e = ends.run_end(None, write(tmp_path / "run.log", lines))
    assert (e["why"], e["status"], e["wait"]) == (why, status, wait)
    assert ("stop" in e) == (why == "gateway_config")
    assert ("note" in e) == (why in ("context_overflow", "bad_request", "api_error"))


def test_a_usage_limit_says_when_it_resets_even_when_the_run_was_stuck(tmp_path):
    log = write(tmp_path / "run.log", [LIMIT_EVENT, {**err(None, "You've hit your limit"),
                                                     "api_error": "usage_limit_reached"}])
    e = ends.run_end(None, log)
    assert (e["why"], e["wait"], e["reset_at"]) == ("session_limit", "session_limit", 1790000000)
    e = ends.run_end(None, log, watched="stuck")
    assert (e["why"], e["wait"], e["reset_at"]) == ("stuck", "session_limit", 1790000000)
    e = ends.run_end(None, write(tmp_path / "b.log", [LIMIT_EVENT, ANSWER]))
    assert (e["why"], e["wait"], e["reset_at"]) == ("exited", None, 0)          # a limit seen, but the run went on


def test_a_driver_that_exits_non_zero_crashed_and_its_last_words_are_kept(tmp_path):
    e = ends.run_end(None, write(tmp_path / "run.log", [{**ANSWER, "result": "x" * 900 + "the end"}]), rc=1)
    assert e["why"] == "crash" and e["said"].endswith("the end") and len(e["said"]) == 800
    assert ends.run_end(None, tmp_path / "missing.log", rc=0)["why"] == "exited"


def test_the_notes_say_what_to_do(tmp_path):
    e = ends.run_end(None, write(tmp_path / "run.log", [err(400, OVERFLOW)]))
    assert "outgrew the model's context window" in e["note"] and "models.compact_window" in e["note"]
    assert "CLAUDE_CODE_AUTO_COMPACT_WINDOW" in e["note"] and "MAX_CONTEXT_TOKENS" not in e["note"]
    e = ends.run_end(None, write(tmp_path / "b.log", [err(418, "API Error: 418 the gateway is a teapot")]))
    assert "provider.toml" in e["note"] and "teapot" in e["note"]


def test_the_runs_config_words_place_a_driver_runs_end(ws, tmp_path):
    configure(ws, api_errors={"down": ["teapot"]})
    log = write(tmp_path / "run.log", [err(418, "API Error: 418 the gateway is a teapot")])
    assert ends.run_end(ws, log)["why"] == "gateway_down"
    assert ends.run_end(None, log)["why"] == "api_error"


def test_tak_driver_ended_books_the_run_and_closes_the_workflow(ws, tmp_path, capsys):
    """The runner's one call: the run's cost and why go into the run log, and the workflow the driver left is closed;
    its units count no interruption when the end was outside the run."""
    a = to_plan_root(ws)
    log = write(tmp_path / "run1-1.log", [
        {"type": "system", "subtype": "init", "session_id": SESSION, "model": "claude-opus-5-5"},
        {"type": "system", "subtype": "task_progress", "task_id": "w1", "workflow_progress": [
            {"type": "workflow_agent", "label": "plan:ROOT", "agentId": "a1", "state": "running"}]},
        retry(10), {**TUNNEL, "total_cost_usd": 0.5, "duration_ms": 1000, "num_turns": 3}])
    capsys.readouterr()
    assert main(["driver", "ended", "--ws", str(ws.root), "--log", str(log), "--exit", "1"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert "ingest_error" not in out, out["ingest_error"]
    assert (out["why"], out["wait"]) == ("gateway_down", "gateway_down")
    assert out["interrupted"] == [{"label": a["label"], "units": ["ROOT"]}]
    assert ws.interrupts("plan", "ROOT") == 0 and dispatch.load(ws, a["label"])["reason"] == "gateway_down"
    assert [r["why"] for r in journal.runs(ws)] == ["gateway_down"]


def test_the_last_entry_of_each_agent_is_read_from_the_whole_log(tmp_path):
    def prog(*agents):
        return {"type": "system", "subtype": "task_progress", "task_id": "w1", "workflow_progress": list(agents)}
    log = write(tmp_path / "run.log", [
        prog({"type": "workflow_agent", "label": "plan:A", "agentId": "a1", "state": "running"},
             {"type": "workflow_agent", "label": "plan:B", "state": "start"}),
        prog({"type": "workflow_agent", "label": "plan:A", "agentId": "a1", "state": "done"}),
        "not json", ANSWER])
    got = claude_code.agents(log)
    assert got["plan:A"]["state"] == "done" and got["plan:B"]["state"] == "start"      # no agent id: kept
    assert claude_code.live_agents(log) == {"plan:A": got["plan:A"]}                   # the last progress line only
    assert claude_code.agents(tmp_path / "none.log") == {} and claude_code.live_agents(tmp_path / "none.log") == {}


def test_the_probe_is_true_when_the_model_answers(tmp_path, monkeypatch):
    fake = tmp_path / "claude"
    fake.write_text("#!/usr/bin/env python3\nimport json, os, sys\n"
                    "json.dump(sys.argv[1:], open(os.environ['FAKE_REC'], 'w'))\nprint(os.environ['FAKE_ANSWER'])\n")
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}:/usr/bin:/bin")
    monkeypatch.setenv("FAKE_REC", str(tmp_path / "argv.json"))
    for answer, ok in (('{"is_error": false, "result": "ok"}', True), ('{"is_error": true}', False), ("", False)):
        monkeypatch.setenv("FAKE_ANSWER", answer)
        assert harness.probe(harness.load("claude-code"), "haiku") is ok
    # the whole question, argument by argument: no tools, no session kept, one short sentence
    assert json.loads((tmp_path / "argv.json").read_text()) == [
        "-p", "Reply with the word ok.", "--output-format", "json", "--tools", "", "--no-session-persistence",
        "--model", "haiku"]


# ---------------------------------------------------------------- the one wait (runner and CodeWiki)
def waits(ws):
    p = ws.tak / "runlog" / "waits.jsonl"
    return [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []


def run_wait(ws, incident, outcomes, now=1000.0, label="driver"):
    """wait_out with `again` answering `outcomes` in turn (None: the API answers), a fake clock and sleep."""
    slept, said, left = [], [], list(outcomes)
    out = ends.wait_out(ws, incident, lambda: left.pop(0), label=label, say=said.append, sleep=slept.append,
                        clock=lambda: now + sum(slept))
    return out, slept, said


def test_the_wait_asks_again_with_longer_steps_until_the_api_answers(ws, monkeypatch):
    monkeypatch.setenv("GATEWAY_STEP", "10")
    monkeypatch.setenv("GATEWAY_STEP_MAX", "25")
    down = {"why": "gateway_down", "detail": "API Error: 530 tunnel"}
    out, slept, said = run_wait(ws, down, [down, down, down, None])
    assert out == {"ok": True, "waited_s": 80} and slept == [10, 20, 25, 25]
    assert [w["reason"] for w in waits(ws)] == ["driver: gateway_down"] * len(slept)
    assert "530 tunnel" in said[0] and "going on" in said[-1]


def test_the_wait_gives_up_past_the_limit(ws, monkeypatch):
    monkeypatch.setenv("GATEWAY_STEP", "10")
    monkeypatch.setenv("GATEWAY_WAIT_MAX", "30")
    down = {"why": "gateway_down", "detail": "no answer"}
    out, slept, _ = run_wait(ws, down, [down] * 9)
    assert slept == [10, 20] and not out["ok"] and "has not answered for 0 h 0 min" in out["stop"]


def test_a_limit_waits_until_its_reset_time(ws):
    """Two minutes past the time the limit resets, then asked again; a reset in the past is asked with steps."""
    limit = {"why": "session_limit", "detail": "You've hit your limit", "reset_at": 1500}
    out, slept, _ = run_wait(ws, limit, [None], now=1000.0, label="")
    assert out == {"ok": True, "waited_s": 620} and slept == [620]
    assert [w["reason"] for w in waits(ws)] == ["session_limit"]


def test_a_reset_time_past_the_limit_stops_at_once(ws):
    """Stop immediately when an API reset exceeds the wait limit and report the reset time."""
    limit = {"why": "session_limit", "detail": "weekly quota", "reset_at": 1000 + 3 * 86400}
    out, slept, said = run_wait(ws, limit, [], now=1000.0)
    assert slept == [] and not out["ok"] and "answers again in 72 h 2 min, past the wait limit" in out["stop"]
    assert "weekly quota" in said[0] and waits(ws) == []


def test_tak_wait_ends_at_once_on_sigterm(ws):
    """Stopping the runner stops its wait: the runner `wait`s on `tak wait` in the background and its trap sends
    SIGTERM (a sleep in the foreground of bash let a runner killed during a usage limit sleep on for hours)."""
    import os
    import signal
    import subprocess
    import sys
    import time

    from conftest import ROOT
    p = subprocess.Popen([str(ROOT / "bin" / "tak"), "wait", "--ws", str(ws.root), "--why", "gateway_down"],
                         env={**os.environ, "GATEWAY_STEP": "600", "TAK_PYTHON": sys.executable},
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    deadline = time.time() + 30
    while time.time() < deadline and not waits(ws):
        time.sleep(0.1)
    assert waits(ws), p.stderr.read() if p.poll() is not None else "tak wait never slept"
    t = time.time()
    p.send_signal(signal.SIGTERM)
    assert p.wait(timeout=10) == 128 + signal.SIGTERM and time.time() - t < 5
    assert "again in 0 h 10 min" in p.stderr.read()


def test_the_runner_waits_or_stops_as_the_end_says(tmp_path):
    """scripts/lib.sh outside_wait reads DRIVER_END: nothing to wait for (false), a wait (`tak wait`, then true), a
    refusal (the run stops with the API's words)."""
    import shlex
    import subprocess

    from helpers.shell import lib_sh
    tak = tmp_path / "tak"
    tak.write_text(f"#!/usr/bin/env bash\necho \"$@\" >> {tmp_path}/calls\necho '{{\"ok\": true, \"waited_s\": 5}}'\n")
    tak.chmod(0o755)

    def run(end):
        script = (f"TAK={tak}; DRIVER_END={shlex.quote(json.dumps(end))}; "
                  f"if outside_wait {tmp_path}/ws haiku; then echo WAITED; else echo NO_WAIT; fi")
        return subprocess.run(lib_sh(script, log="LOG: ", die=True), capture_output=True, text=True, timeout=60,
                              check=False).stdout
    assert run({"why": "exited", "wait": None}).strip() == "NO_WAIT"
    got = run({"why": "session_limit", "wait": "session_limit", "reset_at": 1790000000, "detail": "limit"})
    assert "WAITED" in got and "answers again" in got
    assert "wait --ws" in (calls := (tmp_path / "calls").read_text()) and "--reset-at 1790000000" in calls
    assert "--model haiku" in calls and not (tmp_path / "ws.wait.json").exists()
    got = run({"why": "gateway_config", "wait": None, "stop": "the model's API refuses the requests (403)"})
    assert "DIE: the model's API refuses the requests (403)" in got and "WAITED" not in got
