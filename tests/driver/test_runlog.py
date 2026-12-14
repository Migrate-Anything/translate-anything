"""Per-repo run log: cost, tokens, time, human help, tests, red flags, stubs — the same fields every run."""

import contextlib
import json
import os
import shutil
import signal
import subprocess
import time
from pathlib import Path

import pytest
from conftest import configure, report_open
from helpers.fake_program import until
from helpers.shell import fake_bin, lib_sh
from helpers.survive import plan_root, to_plan_root

from tak.cli import main
from tak.cli.report import runlog, runreport
from tak.cli.report.status import status
from tak.cli.runloop import ended
from tak.core import proc
from tak.core.util import read_jsonl
from tak.driver import agentrows, dispatch, journal, swarm
from tak.driver.modulenumbers import module_numbers
from tak.driver.programs import claude_code, ends
from tak.source import loc

SESSION = "sess-1"


def usage(i, cw, cr, o, ttl="5m"):
    return {"input_tokens": i, "cache_creation_input_tokens": cw, "cache_read_input_tokens": cr, "output_tokens": o,
            "cache_creation": {f"ephemeral_{ttl}_input_tokens": cw}}


def transcript(path, model, effort, usages):
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = []
    for n, u in enumerate(usages):
        msg = {"id": f"msg{n}", "model": model, "usage": u}
        lines += [{"type": "assistant", "effort": effort, "message": msg}] * 2     # streamed: same id twice
    path.write_text("\n".join(json.dumps(x) for x in lines) + "\n")


def driver_log(path, label, agents, result=True):
    """agents: [(unit, agentId)] of one workflow in phase `plan`."""
    ev = [{"type": "system", "subtype": "init", "session_id": SESSION, "model": "claude-opus-5-5"},
          {"type": "system", "subtype": "task_progress", "task_id": "w1", "workflow_progress": [
              {"type": "workflow_agent", "label": f"plan:{u}", "agentId": aid, "model": "claude-sonnet-5-5",
               "state": "done", "durationMs": 60000, "tokens": 100} for u, aid in agents] +
              [{"type": "workflow_agent", "label": "plan:never", "state": "start"}]}]
    if result:
        ev.append({"type": "result", "session_id": SESSION, "total_cost_usd": 3.0, "duration_ms": 3_600_000,
                   "num_turns": 4, "modelUsage": {
                       "claude-opus-5-5": {"inputTokens": 10, "outputTokens": 100, "cacheReadInputTokens": 1000,
                                           "cacheCreationInputTokens": 100, "costUSD": 1.0},
                       "claude-sonnet-5-5": {"inputTokens": 20, "outputTokens": 1200, "cacheReadInputTokens": 20000,
                                             "cacheCreationInputTokens": 2000, "costUSD": 2.0}}})
    path.write_text("\n".join(json.dumps(e) for e in ev) + "\n")


@pytest.fixture
def claude_dir(tmp_path, monkeypatch):
    d = tmp_path / "claude"
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(d))
    proj = d / "projects" / "-x"
    transcript(proj / f"{SESSION}.jsonl", "claude-opus-5-5", "high", [usage(10, 100, 1000, 100, "1h")])
    transcript(proj / SESSION / "subagents" / "workflows" / "wf1" / "agent-a1.jsonl", "claude-sonnet-5-5", "low",
               [usage(10, 1000, 10000, 400), usage(10, 1000, 10000, 200)])
    return d


def test_ingest_splits_exact_cost_over_agents(ws, claude_dir, tmp_path):
    a = to_plan_root(ws)
    log = tmp_path / "test.log"                     # run id == log stem == TAK_DRIVER_RUN
    driver_log(log, a["label"], [("ROOT", "a1")])
    r = runlog.ingest(ws, log, "exited")
    assert r["cost_usd"] == 3.0 and not r["estimated"] and r["agents"] == 1 and r["dispatches"] == [a["label"]]
    rec = dispatch.load(ws, a["label"])
    ag = rec["agents"]["ROOT"]
    assert ag["model"] == "claude-sonnet-5-5" and ag["effort"] == "low" and ag["duration_ms"] == 60000
    assert ag["tokens"] == {"in": 20, "cw5m": 2000, "cw1h": 0, "cr": 20000, "out": 600}
    assert ag["cost_usd"] == pytest.approx(2.0)     # the only sonnet user takes all of sonnet's exact cost
    assert r["driver_cost_usd"] == pytest.approx(1.0)


def module_sent(w, tmp_path, phase="plan", units=("A",), models=None):
    """A workflow's dispatch record in workspace `w` (the top or a module of a split repo), sent by the test's driver."""
    label = dispatch.new_label(w, phase)
    dispatch.start(w, phase, label, list(units), tmp_path / f"{label}.js", models)
    return label


def test_a_modules_workflow_agents_get_their_cost_in_the_modules_record(ws, claude_dir, tmp_path):
    """A repo split in modules keeps a dispatch record per module: the driver's log is read on the top, and each
    agent's row still goes to the record of the module that sent it, so the cost per phase and the module's own
    count have it."""
    from tak.run.ws import ModuleWorkspace
    m = ModuleWorkspace(ws, "m1")
    m.create()
    label = module_sent(m, tmp_path)
    log = tmp_path / "test.log"
    driver_log(log, label, [("A", "a1")])
    r = runlog.ingest(ws, log, "exited")
    assert r["dispatches"] == [f"m1/{label}"] and r["cost_usd"] == 3.0
    assert dispatch.load(m, label)["agents"]["A"]["cost_usd"] == pytest.approx(2.0)
    c = runlog._cost(ws)
    assert c["per_phase_usd"]["plan"] == pytest.approx(2.0)
    assert [(x["phase"], x["agent_runs"]) for x in c["per_phase_agent_model"]] == [("plan", 1)]
    assert module_numbers(ws, "m1")["agent_cost_usd"] == pytest.approx(2.0)


def test_a_log_read_while_a_module_is_at_work_finds_the_tops_records(ws, claude_dir, tmp_path):
    """`tak driver ended` reads the log on the workspace at work, a module in the `modules` phase; a workflow the
    driver sent on the top (a recipe written again) is the run's all the same."""
    label = module_sent(ws, tmp_path)
    ws.state.update(phase="modules", module="m1")
    ws.save()
    at = ws.current()
    assert at.module == "m1"
    driver_log(tmp_path / "test.log", label, [("A", "a1")])
    assert runlog.ingest(at, tmp_path / "test.log", "exited")["dispatches"] == [label]
    assert dispatch.load(ws, label)["agents"]["A"]["cost_usd"] == pytest.approx(2.0)


def test_the_reports_counts_of_agents_read_every_modules_records(ws, tmp_path):
    """The API errors of the workflows' agents, the implementers' first tries and the dispatches cut short: the
    modules' records count as the top's."""
    from tak.core.util import now, write_json
    from tak.run.ws import ModuleWorkspace
    m = ModuleWorkspace(ws, "m1")
    m.create()
    plan = module_sent(m, tmp_path)
    rec = dispatch.load(m, plan) | {"status": "interrupted", "reason": "stuck", "interrupted_units": ["A"],
                                    "agents": {"A": {"model": "x", "api_error_kind": "rate_limit"}}}
    write_json(dispatch.path(m, "plan", plan), rec)
    module_sent(m, tmp_path, "implement", ["B"], {"B": {"agent": "implementer", "size": 10, "model": "x"}})
    assert runlog._calls(ws)["api_errors"] == {"agent rate_limit": 1}
    assert [(g["model"], g["units"]) for g in runlog.first_try(ws)] == [("x", 1)]
    cut = runlog._wall(ws, now())["interruptions"]
    assert [(i["module"], i["reason"], i["units"]) for i in cut] == [("m1", "stuck", 1)]


def test_a_module_of_a_clone_counts_from_the_clone(ws):
    from tak.run.ws import ModuleWorkspace
    ws.state["cloned"] = {"from": "x", "at": "2026-11-23T00:00:00"}
    ws.save()
    assert journal.cloned_at(ModuleWorkspace(ws, "m1")) == "2026-11-23T00:00:00"


def test_a_drivers_cache_writes_keep_their_kind(ws, claude_dir, tmp_path):
    """A result's `modelUsage` gives the cache writes of the 5-minute and of the 1-hour kind apart (a driver writes
    its own for an hour, its agents theirs for 5 minutes). All of them were booked as the 5-minute kind: a real run's
    5% of the 1-hour kind carried the wrong name. The cost is Claude Code's own and does not change."""
    a = to_plan_root(ws)
    log = tmp_path / "test.log"
    driver_log(log, a["label"], [("ROOT", "a1")])
    ev = [json.loads(x) for x in log.read_text().splitlines()]
    ev[-1]["modelUsage"]["claude-opus-5-5"] |= {"cacheCreationEphemeral5mInputTokens": 30,
                                                "cacheCreationEphemeral1hInputTokens": 70}
    log.write_text("\n".join(json.dumps(e) for e in ev) + "\n")
    r = runlog.ingest(ws, log, "exited")
    assert r["models"]["claude-opus-5-5"]["tokens"] == {"in": 10, "cw5m": 30, "cw1h": 70, "cr": 1000, "out": 100}
    assert r["models"]["claude-sonnet-5-5"]["tokens"]["cw5m"] == 2000       # a result that does not say: as before
    assert r["cost_usd"] == 3.0 and r["models"]["claude-opus-5-5"]["cost_usd"] == 1.0
    assert runlog._cost(ws)["tokens_per_model"]["claude-opus-5-5"]["cw1h"] == 70


def test_an_agent_that_died_keeps_its_error_and_its_model(ws, claude_dir, tmp_path):
    """A dead agent's transcript ends with Claude Code's own error message (model `<synthetic>`, no tokens): the
    run log showed it as model <synthetic> at $0, and dropped the error that said why it died."""
    a = to_plan_root(ws)
    p = claude_dir / "projects" / "-x" / SESSION / "subagents" / "workflows" / "wf1" / "agent-a1.jsonl"
    p.write_text(p.read_text() + json.dumps({"type": "assistant", "isApiErrorMessage": True, "message": {
        "id": "err", "model": "<synthetic>", "usage": usage(0, 0, 0, 0)}}) + "\n")
    log = tmp_path / "test.log"
    driver_log(log, a["label"], [("ROOT", "a1")])
    ev = [json.loads(x) for x in log.read_text().splitlines()]
    ev[1]["workflow_progress"][0].update(state="error", error="API Error: ... output token maximum ...")
    log.write_text("\n".join(json.dumps(e) for e in ev) + "\n")
    runlog.ingest(ws, log, "exited")
    ag = dispatch.load(ws, a["label"])["agents"]["ROOT"]
    assert ag["model"] == "claude-sonnet-5-5" and ag["cost_usd"] == pytest.approx(2.0)
    assert ag["state"] == "error" and "output token maximum" in ag["error"]


def test_killed_run_is_estimated_from_earlier_runs(ws, claude_dir, tmp_path):
    a = to_plan_root(ws)
    driver_log(tmp_path / "test.log", a["label"], [("ROOT", "a1")])
    runlog.ingest(ws, tmp_path / "test.log")
    driver_log(tmp_path / "run2.log", a["label"], [("ROOT", "a1")], result=False)
    r = runlog.ingest(ws, tmp_path / "run2.log", "stuck")
    assert r["estimated"] and r["cost_usd"] == pytest.approx(3.0, rel=0.01)


RUN = "run1123-101500"            # a driver run's log name after the workspace's, as scripts/translate.sh gives it


def test_the_logs_of_a_runs_driver_runs_are_found_by_their_name(ws, tmp_path):
    """`<OUT>.run<MMDD-HHMMSS>-<n>.log` next to the workspace, and nothing else: not another run's whose name starts
    the same, not the watchdog's file. Found next to a link to the workspace too (the runner names its logs after the
    path it was given)."""
    for name in (f"out.{RUN}-1.log", f"out.{RUN}-2.log", f"out2.{RUN}-1.log", f"out.runner.{RUN}-1.log",
                 f"out.{RUN}-1.log.watch.json", "out.log", "out.doctor.json"):
        (tmp_path / name).write_text("")
    assert [p.name for p in runlog.driver_logs(ws)] == [f"out.{RUN}-1.log", f"out.{RUN}-2.log"]
    (tmp_path / "links").mkdir()
    (tmp_path / "links" / "run").symlink_to(ws.root)
    (tmp_path / "links" / f"run.{RUN}-3.log").write_text("")
    assert [p.name for p in runlog.driver_logs(ws, tmp_path / "links" / "run")] == [
        f"out.{RUN}-1.log", f"out.{RUN}-2.log", f"run.{RUN}-3.log"]


def test_a_driver_run_the_runner_never_read_is_read_once(ws, claude_dir, tmp_path):
    """A runner killed outright (SIGKILL, the machine turned off) left its driver run's log unread, and with it the
    cost of the run and its agents: the next runner reads it when it starts, estimated (the run has no `result`, as
    Claude Code writes its cost when its process ends), with the agents' rows in the record that sent them. A log
    already read is not read again."""
    a = to_plan_root(ws)
    rec = dispatch.load(ws, a["label"]) | {"driver": f"out.{RUN}-2"}      # sent by the driver run that was cut
    runlog.write_json(dispatch.path(ws, rec["phase"], a["label"]), rec)
    first = tmp_path / f"out.{RUN}-1.log"                 # an earlier run, read when it ended, of another session
    driver_log(first, a["label"], [])
    first.write_text(first.read_text().replace(SESSION, "sess-0"))
    assert runlog.ingest(ws, first, "exited")["cost_usd"] == 3.0
    cut = tmp_path / f"out.{RUN}-2.log"
    driver_log(cut, a["label"], [("ROOT", "a1")], result=False)
    (tmp_path / f"out.{RUN}-3.log").write_text("claude: command not found\n")         # died before it started
    out = runlog.ingest_unread(ws)
    assert [(x["run"], x.get("estimated"), x.get("skipped")) for x in out] == [
        (f"out.{RUN}-2", True, None), (f"out.{RUN}-3", None, "no session")]
    rec = runlog.read_json(ws.tak / "runlog" / "runs" / f"out.{RUN}-2.json")
    assert rec["why"] == "stopped" and rec["estimated"] and rec["cost_usd"] > 0
    assert dispatch.load(ws, a["label"])["agents"]["ROOT"]["cost_usd"] > 0
    assert runlog.read_json(ws.tak / "runlog" / "runs" / f"out.{RUN}-1.json")["why"] == "exited"
    assert [x for x in runlog.ingest_unread(ws) if "skipped" not in x] == []


def test_a_renamed_workspaces_logs_are_not_read_again(ws, claude_dir, tmp_path):
    """A workspace renamed with its logs (`out` to `out.r1`, seen on 295 saved logs) keeps its records under
    the old names: a record of the same session is that log's, and reading it again would count its cost twice."""
    a = to_plan_root(ws)
    old = tmp_path / "test.log"
    driver_log(old, a["label"], [("ROOT", "a1")])
    runlog.ingest(ws, old, "exited")
    shutil.copy(old, tmp_path / f"out.{RUN}-1.log")
    assert runlog.ingest_unread(ws) == []
    assert runlog.build(ws)["cost"]["total_usd"] == 3.0


def test_tak_runlog_ingest_reads_the_unread_logs(ws, claude_dir, tmp_path, capsys):
    a = to_plan_root(ws)
    driver_log(tmp_path / f"out.{RUN}-1.log", a["label"], [("ROOT", "a1")], result=False)
    capsys.readouterr()
    assert main(["runlog", "ingest", "--unread", "--ws", str(ws.root)]) == 0
    got = json.loads(capsys.readouterr().out)["ingested"]
    assert [(x["run"], x["estimated"]) for x in got] == [(f"out.{RUN}-1", True)]
    assert runlog.read_json(ws.tak / "runlog" / "runs" / f"out.{RUN}-1.json")["why"] == "stopped"
    assert main(["runlog", "ingest", "--ws", str(ws.root)]) != 0           # no --log, no --unread: the usage


def stopped_runner(tmp_path, script):
    """Runs `script` in bash with scripts/lib.sh sourced, a `tak` that writes down each command it is given (its
    watchdog waits like one) and a `claude` that starts its log and works on; SIGTERM once the script says `go`.
    Gives the exit code and tak's commands."""
    calls = tmp_path / "tak-calls"
    bin_ = fake_bin(tmp_path, {"tak": f"""#!/usr/bin/env bash
echo "$*" >> {calls}
case "$1" in
  watch|run) exec sleep 60 ;;
  procs) echo '{{"killed": [], "marks_read": true}}' ;;
esac
""", "claude": """#!/usr/bin/env bash
echo '{"type": "system", "subtype": "init", "session_id": "s"}'
exec sleep 60
"""})
    env = {"PATH": f"{bin_}:/usr/bin:/bin", "TAK": str(bin_ / "tak"), "HOME": str(tmp_path)}
    p = subprocess.Popen(lib_sh(script), env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                         cwd=tmp_path)
    for _ in range(200):
        if (tmp_path / "go").exists():
            break
        time.sleep(0.05)
    p.send_signal(signal.SIGTERM)
    out, _ = p.communicate(timeout=30)
    return p.returncode, (calls.read_text().splitlines() if calls.exists() else []), out


def test_a_runner_stopped_in_a_driver_run_reads_its_cost(tmp_path):
    """`kill <pid>` of the runner (what scripts/translate.sh says to do to stop a run) or a benchmark's timer, in the
    middle of a driver run: the trap stops the driver, then reads its log into the run log. `tak driver ended` was
    never called, and nothing else read the cost of the run and its agents."""
    ws = tmp_path / "out"
    ws.mkdir()
    rl = tmp_path / f"out.{RUN}-1.log"
    rc, calls, out = stopped_runner(tmp_path, f"(until [[ -s {rl} ]]; do sleep 0.05; done; touch {tmp_path}/go) & "
                                              f"run_driver {ws} {rl} {tmp_path}")
    assert rc == 130, out
    ing = [c for c in calls if c.startswith("runlog ingest")]
    assert ing == [f"runlog ingest --ws {ws} --log {rl} --why stopped"], (calls, out)
    assert calls.index(ing[0]) > max(i for i, c in enumerate(calls) if c.startswith("procs sweep"))
    assert "cut driver run's cost is in the run log" in out


def test_a_runner_stopped_in_a_job_lets_tak_stop_it_then_sweeps_the_runs_mark(tmp_path):
    """The runner is stopped while `tak run job` runs the job: the trap stops it (its group: it stops the job and what
    the job left itself, tak/cli/runloop.py run_job), waits for it, then looks for what carries the run's mark."""
    ws = tmp_path / "out"
    ws.mkdir()
    calls_file = tmp_path / "tak-calls"
    rc, calls, out = stopped_runner(tmp_path, f"(until grep -q '^run job' {calls_file} 2>/dev/null; do sleep 0.05; "
                                              f"done; touch {tmp_path}/go) & run_job {ws}")
    assert rc == 130, out
    assert calls == [f"run job --ws {ws}", f"procs sweep --marker {os.path.realpath(ws)}/.tak/"], (calls, out)


@pytest.mark.parametrize("what", ["driver", "job"])
def test_a_stop_between_the_start_of_a_process_and_the_note_of_its_pid_still_stops_it(tmp_path, what):
    """Bash runs a trap between two commands. The runner starts its driver (or its job) with `cmd &` and notes the
    pid in the next command: a stop that came between the two found no pid, the runner ended (exit 130), and the
    process lived on in a session of its own, with no runner above it. The test sends the stop at that very place
    (a DEBUG trap sees the next command). The process, when it got as far as starting, writes its pid."""
    ws = tmp_path / "out"
    ws.mkdir()
    pidf = tmp_path / "pid"
    started = f"echo $$ > {pidf}\nexec sleep 60\n"
    bin_ = fake_bin(tmp_path, {
        "tak": "#!/usr/bin/env bash\ncase \"$1\" in\n  run) " + started.replace("\n", "; ").rstrip("; ") + " ;;\n"
               "  watch) exec sleep 60 ;;\n  procs) echo '{\"killed\": [], \"marks_read\": true}' ;;\nesac\n",
        "claude": "#!/usr/bin/env bash\n" + started})
    env = {"PATH": f"{bin_}:/usr/bin:/bin", "TAK": str(bin_ / "tak"), "HOME": str(tmp_path)}
    at, run = (("DRIVER_PID=", f"run_driver {ws} {tmp_path}/out.{RUN}-1.log {tmp_path}") if what == "driver" else
               ("RUN_PID=", f"run_job {ws}"))
    script = f"set -T; trap '[[ $BASH_COMMAND != {at}* ]] || kill -TERM $$' DEBUG; {run}"
    r = subprocess.run(lib_sh(script), env=env, capture_output=True, text=True, cwd=tmp_path, timeout=60, check=False)
    assert r.returncode == 130, r.stdout + r.stderr
    try:
        until(pidf.exists, 2)                                  # stopped before it started: no pid is ever written
        assert not pidf.exists() or until(lambda: not proc.alive(int(pidf.read_text())), 10), "it lives on"
    finally:
        if pidf.exists():
            with contextlib.suppress(OSError, ValueError):
                os.kill(int(pidf.read_text()), signal.SIGKILL)


def test_a_runner_stopped_outside_a_driver_run_reads_nothing(tmp_path):
    rc, calls, _ = stopped_runner(tmp_path, f"sleep 60 > /dev/null 2>&1 & touch {tmp_path}/go; wait $!")
    assert rc == 130 and not any(c.startswith("runlog") for c in calls)


def test_build_has_every_field(ws, claude_dir, tmp_path):
    a = to_plan_root(ws)
    driver_log(tmp_path / "test.log", a["label"], [("ROOT", "a1")])
    plan_root(ws)
    report_open(ws)
    from tak.phases.build.verify import verify_plan
    assert verify_plan(ws, "ROOT")["ok"]
    runlog.ingest(ws, tmp_path / "test.log")
    assert main(["log", "human", "30", "reviewed", "deps", "--ws", str(ws.root)]) == 0
    assert main(["log", "human", "15", "restart", "--ws", str(ws.root)]) == 0
    journal.log_wait(ws, 7200.0, "session_limit")                   # the runner's sleep on a usage limit
    (ws.target / "calc" / "src").mkdir(parents=True)
    (ws.target / "calc" / "src" / "lib.rs").write_text("fn a() { x.unwrap(); todo!() }\nunsafe fn b() {}\n// not counted: .unwrap() todo!( unsafe\n")
    (ws.target / "calc" / "tests").mkdir()
    (ws.target / "calc" / "tests" / "t.rs").write_text("fn t() { y.unwrap(); }\n")     # tests do not count
    for wait in (5400, 1800):              # two commands that waited for the build lock (Workspace.lock's records)
        ws._log_lock("build", False, wait, 60)
    r = runlog.build(ws)
    assert set(r) == {"schema", "meta", "loc", "cost", "wall", "calls", "human", "tests", "difftest", "acceptance", "first_try", "red_flags", "stubs"}
    assert r["wall"]["lock_wait_hours"] == {"build": 2.0} and r["wall"]["lock_held_hours"] == {"build": 0.033}
    assert r["cost"]["total_usd"] == 3.0
    row = r["cost"]["per_phase_agent_model"][0]
    assert (row["phase"], row["agent"], row["model"], row["units_ok"]) == ("plan", "planner", "claude-sonnet-5-5", 1)
    assert r["human"]["total_hours"] == 0.75
    assert r["wall"]["waits_hours"] == {"session_limit": 2.0} and r["wall"]["driver_hours"] == 1.0
    assert r["red_flags"] == {"unsafe": 1, "unwrap": 1}
    assert r["stubs"]["markers"] == {"todo!(": 1}
    assert runlog.path(ws).exists()
    md = "\n".join(runreport.markdown(r))
    assert "commands waited 2.0 h for the build lock" in md
    assert "| Cost | $3.00" in md and "| plan | planner | claude-sonnet-5-5 | low | 1/1 |" in md


def _ms(iso):
    import datetime as dt
    return round(dt.datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp() * 1000)


def timed_log(path, agents, said_at, progress_at, results=3):
    """A driver run that waited on its workflow: its lines `said_at` (assistant, with Claude Code's timestamp), its
    agent's last progress at `progress_at`, and `results` turns of 5 seconds each (it was woken each time)."""
    ev = [{"type": "system", "subtype": "init", "session_id": SESSION, "model": "claude-opus-5-5"}]
    ev += [{"type": "assistant", "timestamp": t, "message": {"id": f"m{n}", "content": []}} for n, t in enumerate(said_at)]
    ev.append({"type": "system", "subtype": "task_progress", "task_id": "w1", "workflow_progress": [
        {"type": "workflow_agent", "label": f"plan:{u}", "agentId": aid, "state": "done",
         "startedAt": _ms(said_at[0]) + 1000, "lastProgressAt": _ms(progress_at)} for u, aid in agents]})
    ev += [{"type": "result", "session_id": SESSION, "total_cost_usd": 1.0, "duration_ms": 5000, "num_turns": 1}
           for _ in range(results)]
    path.write_text("\n".join(json.dumps(e) for e in ev) + "\n")


def test_a_driver_run_lasts_from_its_first_to_its_last_time(ws, claude_dir, tmp_path):
    """A driver ends a turn (a `result`, a few seconds) each time its workflow wakes it: the REPORT counted only the
    last turn, and said 0.0 h in driver runs that lasted hours."""
    to_plan_root(ws)
    log = tmp_path / "test.log"
    timed_log(log, [("ROOT", "a1")], ["2026-11-17T10:00:00Z", "2026-11-17T11:59:00Z"], "2026-11-17T12:00:00Z")
    r = runlog.ingest(ws, log)
    assert r["wall_ms"] == 2 * 3_600_000 and r["duration_ms"] == 5000 and len(r["ends"]) == 3
    assert (r["started_at"], r["ended_at"]) == ("2026-11-17T10:00:00+00:00", "2026-11-17T12:00:00+00:00")
    assert runlog.build(ws)["wall"]["driver_hours"] == 2.0


def test_a_driver_killed_while_it_waits_ends_with_its_agents_last_move(tmp_path):
    from tak.driver.programs.claude_code import parse_log
    log = tmp_path / "x.log"
    timed_log(log, [("ROOT", "a1")], ["2026-11-17T10:00:00Z"], "2026-11-17T11:30:00Z", results=0)
    info = parse_log(log)
    assert info["last_at"] - info["first_at"] == 5400


def test_a_run_read_before_its_clock_was_kept_counts_its_turns(ws, tmp_path):
    """A runs/<run>.json written with no `wall_ms` (read before it was kept, or a log with no time): its turns."""
    runs = ws.top.tak / "runlog" / "runs"
    runs.mkdir(parents=True)
    old = {"run": "old", "at": "2099-01-01T00:00:00", "duration_ms": 1000, "ends": [{"duration_ms": 1000}]}
    (runs / "old.json").write_text(json.dumps(old))
    (runs / "older.json").write_text(json.dumps({"run": "older", "at": "2099-01-01T00:00:01", "duration_ms": 3600}))
    assert runlog._wall(ws, "2099-01-02T00:00:00")["driver_hours"] == round(4600 / 3.6e6, 3)


@pytest.mark.skipif(not shutil.which("tokei"), reason="tokei not installed")
def test_loc_counts_code_without_tests(ws):
    l = loc.loc(ws, "source")
    assert l["tool"].startswith("tokei") and l["code"] > 0
    assert not any("test" in k.lower() for k in l["by_lang"])
    files = {f.name for f in (ws.source / "tests").rglob("*.c")}
    assert files and l["files"] == len(list(ws.source.glob("src/*.[ch]")))


@pytest.mark.skipif(not shutil.which("tokei"), reason="tokei not installed")
def test_loc_leaves_out_the_code_of_a_git_submodule(ws):
    """The count walks the disk, where a submodule's files are; they are a dependency's, no code of the repo."""
    from helpers.submodules import with_submodules

    from tak.run import srclock
    before = loc.loc(ws, "source")
    srclock.unlock(ws)
    with_submodules(ws.source, {}, {"ext/zz": {"zz.c": "int zz(void) { return 1; }\n", "zz.h": "int zz(void);\n"}})
    after = loc.loc(ws, "source")
    assert (after["code"], after["files"]) == (before["code"], before["files"])


def _excluding(ws, monkeypatch, globs):
    """The run's source profile with these `loc_exclude` globs (the fake pair's has none)."""
    import dataclasses
    prof = ws.profile
    prof = dataclasses.replace(prof, source=dataclasses.replace(prof.source, loc_exclude=globs))
    monkeypatch.setattr(type(ws), "profile", property(lambda self: prof))


def _add(ws, files):
    from tak.run import srclock
    srclock.unlock(ws)
    for f in files:
        (ws.source / f).parent.mkdir(parents=True, exist_ok=True)
        (ws.source / f).write_text(f"int {Path(f).stem}(void) {{ return 1; }}\n")


@pytest.mark.skipif(not shutil.which("tokei"), reason="tokei not installed")
def test_loc_leaves_out_the_folders_the_profile_names(ws, monkeypatch):
    """A `loc_exclude` glob ending in `/**` (all of the kit's profiles') leaves the files under it out of the count."""
    _excluding(ws, monkeypatch, ["**/third_party/**", "**/vendor/**"])
    before = loc.loc(ws, "source")
    _add(ws, ["third_party/lib/x.c", "sub/vendor/y.c"])
    after = loc.loc(ws, "source")
    assert (after["code"], after["files"]) == (before["code"], before["files"])


@pytest.mark.skipif(not shutil.which("tokei"), reason="tokei not installed")
def test_once_the_analysis_is_verified_its_roles_decide_what_the_line_count_leaves_out(ws, monkeypatch):
    """Only the project's code to move counts: a folder copied in under a name no glob knows is left out when the
    analysis calls it vendored, a code file of the build too; a file the analysis calls the project's own is counted
    though a glob of the profile names its folder. The REPORT counts again then: `tak init` counted before the
    analysis."""
    from helpers.analyze import ROLES, answer, fresh
    _excluding(ws, monkeypatch, ["**/third_party/**"])
    _add(ws, ["lib/copied/z.c", "lib/copied/deep/w.c", "src/copy.c", "third_party/keep.c", "tools/gen.c"])
    at_init = loc.loc(ws, "source")
    ws.state["loc"] = {"source": at_init}
    ws.save()
    entries = [*ROLES["entries"], *({"path": p, "role": r, "reason": "x", "confidence": "high"} for p, r in (
        ("lib/", "vendored"), ("src/copy.c", "vendored"), ("third_party/", "migrate"), ("tools/", "build")))]
    aws = fresh(ws)
    assert answer(aws, {"entries": entries}) == 0
    after = loc.loc(aws, "source")
    # lib/copied/ (2), src/copy.c and tools/gen.c out; third_party/keep.c in
    assert after["files"] == at_init["files"] - 4 + 1
    r = runlog.build(aws)
    assert r["loc"]["source"]["files"] == after["files"] and aws.state["loc"]["source"]["files"] == after["files"]


@pytest.mark.skipif(not shutil.which("tokei"), reason="tokei not installed")
def test_with_no_analysis_the_report_keeps_the_count_of_tak_init(ws):
    ws.state["loc"] = {"source": {**loc.loc(ws, "source"), "code": 12345}}
    ws.save()
    assert runlog.build(ws)["loc"]["source"]["code"] == 12345


def test_command_red_flags(ws, monkeypatch):
    ws.target.mkdir(parents=True, exist_ok=True)
    prof = ws.profile
    monkeypatch.setattr(type(ws), "profile", property(lambda self: prof))
    monkeypatch.setattr(prof.target, "red_flag_cmds", {
        "race": {"cmd": "printf 'WARNING: DATA RACE\\nok\\nWARNING: DATA RACE\\n'", "count": "^WARNING: DATA RACE"},
        "vet": "exit 3", "clean": "true", "slow": {"cmd": "sleep 5", "timeout": 1}})
    flags = runlog.command_flags(ws)
    assert flags == {"race": 2, "vet": 1, "clean": 0, "slow": None}
    assert "DATA RACE" in (ws.tak / "logs" / "red_flag_race.log").read_text()
    r = runlog.build(ws)
    assert r["red_flags"]["race"] == 2 and r["red_flags"]["unsafe"] == 0
    assert "`slow` error (see .tak/logs)" in "\n".join(runreport.markdown(r))


def test_the_report_gets_the_last_driver_run_s_cost_when_the_runner_reads_its_log(ws, claude_dir, tmp_path):
    a = to_plan_root(ws)
    ws.set_phase("done")
    from tak.cli.report.reportmd import write_report
    write_report(ws, runlog.build(ws))                               # written inside the driver run
    assert "Cost | not measured" in (ws.root / "REPORT.md").read_text()
    driver_log(tmp_path / "test.log", a["label"], [("ROOT", "a1")])
    ended(ws, tmp_path / "test.log", 0)                                # the runner's call after the run reads its log
    md = (ws.root / "REPORT.md").read_text()
    assert "Cost | not measured" not in md and "$3.00" in md
    assert "CodeWiki not measured for 1 of its runs" in md       # the fixture's docs: a CodeWiki with no `usage`
    assert ws.state["phase"] == "done"


def test_gateway_model_is_priced_from_config(ws, claude_dir, tmp_path):
    """Claude Code has no price for a model behind a gateway (costBasis unknown): config `prices` prices it;
    without one, the report says the cost is Claude Code's guess."""
    a = to_plan_root(ws)
    log = tmp_path / "gw.log"
    driver_log(log, a["label"], [("ROOT", "a1")])
    ev = [json.loads(x) for x in log.read_text().splitlines()]
    mu = ev[-1]["modelUsage"]
    mu["fai/Small"] = {**mu.pop("claude-sonnet-5-5"), "costBasis": "unknown"}
    log.write_text("\n".join(json.dumps(e) for e in ev) + "\n")
    r = runlog.ingest(ws, log, "exited")
    assert r["models"]["fai/Small"]["unpriced"] and r["cost_usd"] == 3.0
    assert "no price for fai/Small" in "\n".join(runreport.markdown(runlog.build(ws)))
    configure(ws, prices={"fai/Small": {"in": 1, "out": 2, "cache_read": 0.1}})
    ws._state = None
    r = runlog.ingest(ws, log, "exited")
    want = (20 * 1 + 2000 * 1 + 20000 * 0.1 + 1200 * 2) / 1e6
    assert r["models"]["fai/Small"]["cost_usd"] == pytest.approx(want)
    assert r["cost_usd"] == pytest.approx(1.0 + want)


def test_gateway_agents_get_their_share_when_transcripts_drop_the_provider(ws, claude_dir, tmp_path):
    """Transcripts name a gateway model without its provider part (Small), modelUsage with it (fai/Small): the
    agent still takes its model's cost, not the driver."""
    a = to_plan_root(ws)
    proj = claude_dir / "projects" / "-x"
    transcript(proj / SESSION / "subagents" / "workflows" / "wf1" / "agent-a1.jsonl", "Small", "low",
               [usage(10, 1000, 10000, 400), usage(10, 1000, 10000, 200)])
    log = tmp_path / "test.log"                     # run id == TAK_DRIVER_RUN
    driver_log(log, a["label"], [("ROOT", "a1")])
    ev = [json.loads(x) for x in log.read_text().splitlines()]
    mu = ev[-1]["modelUsage"]
    mu["fai/Small"] = mu.pop("claude-sonnet-5-5")
    log.write_text("\n".join(json.dumps(e) for e in ev) + "\n")
    r = runlog.ingest(ws, log, "exited")
    ag = dispatch.load(ws, a["label"])["agents"]["ROOT"]
    assert ag["model"] == "fai/Small" and ag["cost_usd"] == pytest.approx(2.0)
    assert r["driver_cost_usd"] == pytest.approx(1.0)


# A gateway's 400 for a prompt over the context window (DeepSeek V4 Flash behind a LiteLLM gateway), cut short.
OVERFLOW = ("API Error: 400 litellm.ContextWindowExceededError: litellm.BadRequestError: ContextWindowExceededError: "
            "Hosted_vllmException - {\"error\":{\"message\":\"This model's maximum context length is 278528 tokens. "
            "However, you requested 32000 output tokens and your prompt contains at least 246529 input tokens\"}}")
# Another gateway's words for the same overflow (another LiteLLM gateway), cut short.
INPUT_CAP = ("API Error: 400 litellm.BadRequestError: OpenAIException - Input exceeds maximum input tokens for "
             "openai-compatible-chat/Model: estimated 500783 input tokens, max input 500000. Reduce the prompt or "
             "route to a model with a larger input limit.")


def runner(tmp_path, script, claude_fails, **env):
    """Runs `script` in bash with scripts/lib.sh sourced, a `claude` that fails `claude_fails` times then answers,
    and a `tak` that does nothing."""
    bin_ = fake_bin(tmp_path, {"claude": f"""#!/usr/bin/env bash
n=$(cat {tmp_path}/calls 2>/dev/null || echo 0); echo $((n + 1)) > {tmp_path}/calls
(( n < {claude_fails} )) && {{ echo '{{"is_error": true}}'; exit 1; }}
echo '{{"is_error": false, "result": "ok"}}'
"""})
    env = {"PATH": f"{bin_}:/usr/bin:/bin", "TAK": "true", "GATEWAY_STEP": "1", "GATEWAY_STEP_MAX": "1", **env}
    r = subprocess.run(lib_sh(script), env=env, capture_output=True, text=True, timeout=60, check=False)
    calls = int((tmp_path / "calls").read_text()) if (tmp_path / "calls").exists() else 0
    return r, calls


@pytest.mark.parametrize("err, kind", [
    (OVERFLOW, "context_overflow"),
    ("API Error: 400 prompt is too long: 210000 tokens > 200000 maximum", "context_overflow"),
    (INPUT_CAP, "context_overflow"),
    ("API Error: 429 rate limit: over the maximum input tokens per minute", "session_limit"),    # a rate, no cap
    ("API Error: 400 litellm.BadRequestError: unknown parameter 'thinking'", "bad_request"),
    ("API Error: 403 the requested model is not allowed", "refused"),
    ("Failed to authenticate. API Error: 403 Attention Required! | Cloudflare", "gateway_down"),
    ("API Error: 403 <!DOCTYPE html><html><head><title>Just a moment...</title>", "gateway_down"),
    ("API Error: 400 This API key reached its weekly usage quota (100%). Resets in unknown.", "session_limit"),
    ("API Error: Request rejected (429) · weekly usage quota", "session_limit"),
    ("API Error: 530 litellm.APIError: tunnel error", "gateway_down"),
    ("API Error: 418 the gateway is a teapot", "other"),
    ("API Error: 422 unprocessable", "other"),
    ("Bash failed: the context window of this shell", None),       # not an API error: no kind
    ("Response exceeded the 32000 output token maximum", "own_fault"),
    ("You've hit your 5-hour limit · resets 1:30am (Asia/Bangkok)", "session_limit"),   # a limit said in words
    ("You've hit your weekly limit · resets Nov 24, 5pm (Asia/Bangkok)", "session_limit"),
])
def test_an_error_is_sorted_by_the_cards(err, kind):
    assert ends.kind(err) == kind


def test_a_status_given_apart_sorts_words_with_no_status():
    """A stream-json result gives its HTTP status apart (api_error_status); CodeWiki gives "Error code: NNN"."""
    assert ends.kind("upstream connect error", 503) == "gateway_down"
    assert ends.kind("No active credentials for provider: x", 401) == "gateway_down"
    assert ends.kind("Invalid API key", 401) == "refused"
    assert ends.api_status("API Error: Request rejected (429) · quota") == (True, 429)
    assert ends.api_status("API Error: Connection error.") == (True, None)
    assert ends.api_status("Bash failed") == (False, None)


def test_every_try_of_an_agent_of_the_process_route_is_sorted_with_its_status(ws):
    """A unit a usage limit cut, started again in the job, ends well: its row still says the try that hit the limit.
    The limit's words are ones no card knows; its HTTP status, kept with the try, sorts it."""
    rec = {"units": ["A", "B"], "models": {}}
    cut = {"state": "failed", "error": "You have used all of it, come back later", "status": 429, "end": "error",
           "startedAt": 1000, "lastProgressAt": 2000}
    done = {"state": "done", "error": None, "status": None, "end": "success", "startedAt": 3000, "lastProgressAt": 4000}
    rows = agentrows.process_rows(ws, rec, {"units": {"A": {"tries": 3, "spent": [cut, cut], "end": done},
                                                   "B": {"tries": 1, "end": done}}})
    assert rows["A"]["api_errors"] == {"session_limit": 2} and rows["A"]["state"] == "done"
    assert "api_error_kind" not in rows["A"] and "api_errors" not in rows["B"]
    last = agentrows.process_rows(ws, rec, {"units": {"A": {"tries": 1, "end": cut}}})["A"]     # the last try's too
    assert (last["api_error_kind"], last["api_error_status"], last["api_errors"]) == (
        "session_limit", 429, {"session_limit": 1})


def test_an_agent_whose_conversation_outgrew_the_window_died_of_its_own_doing(ws, claude_dir, tmp_path):
    """A 400 "context length" is the agent's own conversation grown too long: it counts a try (a new agent starts a
    new conversation), and the run log keeps the HTTP status and the kind. Another 400 stays an interruption."""
    assert dispatch.death({"error": OVERFLOW}) == OVERFLOW
    assert dispatch.death({"error": "API Error: 400 unknown parameter 'thinking'"}) is None
    a = to_plan_root(ws)
    log = tmp_path / "test.log"
    driver_log(log, a["label"], [("ROOT", "a1")])
    ev = [json.loads(x) for x in log.read_text().splitlines()]
    ev[1]["workflow_progress"][0].update(state="error", error=OVERFLOW)
    ev[-1] |= {"subtype": "success", "stop_reason": "stop_sequence", "terminal_reason": "completed",
               "is_error": False, "api_error_status": None}
    ev.append({**ev[-1], "is_error": True, "terminal_reason": "api_error", "api_error_status": 400, "result": OVERFLOW})
    log.write_text("\n".join(json.dumps(e) for e in ev) + "\n")
    r = runlog.ingest(ws, log, "context_overflow")
    ag = dispatch.load(ws, a["label"])["agents"]["ROOT"]
    assert (ag["api_error_status"], ag["api_error_kind"]) == (400, "context_overflow")
    assert [e["terminal_reason"] for e in r["ends"]] == ["completed", "api_error"]
    assert r["ends"][1]["kind"] == "context_overflow" and "maximum context length" in r["ends"][1]["error"]
    assert "kind" not in r["ends"][0]


def test_the_runner_says_a_stop_came_from_the_models_api(tmp_path):
    r, _ = runner(tmp_path, 'DRIVER_END=\'{"why": "context_overflow", "note": "it outgrew the model\'"\'"\'s context '
                            'window; set models.compact_window"}\'; echo "x$(api_note)"; '
                            'DRIVER_END=\'{"why": "crash"}\'; echo "y$(api_note)"', 0)
    assert "outgrew the model's context window" in r.stdout and "models.compact_window" in r.stdout
    assert "\ny\n" in r.stdout or r.stdout.endswith("y\n"), r.stdout


# ---------------------------------------------------------------- CodeWiki's tokens and cost
def cw_usage(model, inp, read, out, cost, unpriced=False):
    """CodeWiki's metadata.json `usage` (its schema 2): input tokens include the cache reads (OpenAI's way)."""
    m = {"calls": 3, "input_tokens": inp, "output_tokens": out, "cache_read_tokens": read, "cache_write_tokens": 0,
         "cost_usd": 0.0 if unpriced else cost, **({"unpriced_calls": 3} if unpriced else {})}
    return {"schema_version": 2, "cost_status": "unknown" if unpriced else "complete", "n_calls": 3,
            "totals": dict(m), "by_model": {model: m}, "unpriced_models": [model] if unpriced else []}


def codewiki_run(ws, monkeypatch, usage):
    """docs.generate with a CodeWiki that writes its docs and a metadata.json with this `usage` (None: no usage)."""
    from tak.driver import docs

    def fake(cmd, cwd, log):
        out = Path(cmd[cmd.index("-o") + 1])
        out.mkdir(parents=True, exist_ok=True)
        (out / "module_tree.json").write_text("{}")
        (out / "metadata.json").write_text(json.dumps({"usage": usage} if usage else {"generated": "x"}))
        return 0
    monkeypatch.setattr(docs, "_stream", fake)
    monkeypatch.setattr(docs, "codewiki_bin", lambda w: "codewiki")
    return docs.generate(ws, ws.source, ws.source_docs, update=True)


def test_codewiki_cost_is_kept_per_run_and_added_in(ws, monkeypatch):
    """Record CodeWiki usage after each invocation so resumes and updates preserve earlier costs."""
    assert codewiki_run(ws, monkeypatch, cw_usage("DeepSeek-V4-Flash", 1000, 800, 100, 0.25))["ok"]
    assert codewiki_run(ws, monkeypatch, cw_usage("DeepSeek-V4-Flash", 500, 0, 50, 0.5))["ok"]
    c = runlog._cost(ws)
    cw = c["codewiki"]
    assert (cw["runs"], cw["calls"], cw["cost_usd"]) == (2, 6, 0.75)
    assert cw["tokens"] == {"in": 700, "cw5m": 0, "cw1h": 0, "cr": 800, "out": 150}   # cache reads not twice
    assert c["total_usd"] == 0.75 and c["per_phase_usd"]["codewiki"] == 0.75
    assert c["per_model_usd"] == {"DeepSeek-V4-Flash": 0.75}
    assert status(ws)["cost_usd"] == 0.75


def test_codewiki_model_without_a_price_is_priced_from_config(ws, monkeypatch):
    """A model CodeWiki has no price for: config `prices` (its key may carry the gateway's provider part, the model
    answers without it), else the model is listed as unpriced and the report says so."""
    codewiki_run(ws, monkeypatch, cw_usage("DeepSeek-V4-Flash", 1_000_000, 600_000, 100_000, 0, unpriced=True))
    c = runlog._cost(ws)
    # every call of it had no price: CodeWiki's own "0.0" is no cost at all, and no cell reads $0.00
    assert c["unpriced"] == ["DeepSeek-V4-Flash"] and c["codewiki"]["cost_usd"] is None
    assert c["total_usd"] is None and c["per_model_usd"] == {"DeepSeek-V4-Flash": None}
    md = "\n".join(runreport.markdown(runlog.build(ws)))
    assert "| Cost | not known (CodeWiki's 3 calls have no price) (no price for DeepSeek-V4-Flash" in md
    assert "| Cost per model | DeepSeek-V4-Flash unpriced |" in md and "codewiki unpriced" in md and "$0.00" not in md
    assert "cost_usd" not in status(ws)
    configure(ws, prices={"fai/DeepSeek-V4-Flash": {"in": 0.14, "out": 0.28, "cache_read": 0.0028}})
    ws._state = None
    c = runlog._cost(ws)
    want = (400_000 * 0.14 + 600_000 * 0.0028 + 100_000 * 0.28) / 1e6
    assert c["unpriced"] == [] and c["codewiki"]["cost_usd"] == pytest.approx(want)
    assert c["codewiki"]["by_model"]["DeepSeek-V4-Flash"]["priced_by"] == "config"


def test_codewiki_run_without_usage_is_not_measured_not_free(ws, monkeypatch):
    """An older CodeWiki writes no `usage`; a run cut short writes no metadata.json, and the one left on disk is the
    run before's: neither counts as $0 nor counts the old run twice."""
    codewiki_run(ws, monkeypatch, None)
    rec = read_jsonl(journal.folder(ws) / "codewiki.jsonl")[-1]
    assert rec["usage"] is None and "older CodeWiki" in rec["why"]
    import time
    journal.log_codewiki(ws, ws.source_docs, "source", time.time() + 60, False)    # metadata.json older than the run
    rec = read_jsonl(journal.folder(ws) / "codewiki.jsonl")[-1]
    assert rec["usage"] is None and "before writing" in rec["why"]
    c = runlog._cost(ws)
    assert c["codewiki"]["not_measured"] == 2 and c["codewiki"]["runs"] == 0
    r = {"cost": c, "wall": {"driver_runs": 0, "total_hours": 0, "driver_hours": 0, "waits_hours": {},
                             "per_phase_hours": {}, "interruptions": []},
         "loc": {"source": None, "target": None, "usd_per_1k_source_lines": None}, "tests": {}, "difftest": {},
         "human": {"total_hours": 0, "entries": []}, "red_flags": {}, "stubs": {"markers": {}, "unfinished_units": 0}}
    assert "not measured (no driver run log" in "\n".join(runreport.markdown(r))


def test_a_workspace_from_before_reads_codewikis_metadata(ws):
    """A workspace made before tak kept CodeWiki's runs: what its metadata.json says of its last run."""
    ws.source_docs.mkdir(parents=True, exist_ok=True)
    (ws.source_docs / "metadata.json").write_text(json.dumps({"usage": cw_usage("gpt-x", 300, 100, 10, 0, True)}))
    cw = runlog._cost(ws)["codewiki"]
    assert (cw["runs"], cw["unpriced"], cw["tokens"]["in"]) == (1, ["gpt-x"], 200)


# ---------------------------------------------------------------- what a run's calls to the model looked like
def rich_transcript(path):
    """An agent's transcript as Claude Code writes it: requests, a thinking block, a tool call with a long argument,
    a failed tool result, a compaction, a reply from another model than the one asked."""
    big = "x" * 10_000
    lines = [
        {"type": "user", "timestamp": "2026-10-31T10:00:00Z", "version": "2.1.316",
         "message": {"role": "user", "content": "You are work unit `ROOT` ... run tak brief"}},
        {"type": "api-request", "id": "r1", "timestamp": "2026-10-31T10:00:01Z"},
        {"type": "assistant", "requestRef": "r1", "timestamp": "2026-10-31T10:00:03Z", "requestedModel": "fai/M",
         "effort": "max", "message": {"id": "m1", "model": "fai/M", "usage": usage(10, 0, 100, 5),
                                      "content": [{"type": "thinking", "thinking": "hmm" * 100}]}},
        {"type": "assistant", "requestRef": "r1", "timestamp": "2026-10-31T10:00:04Z", "requestedModel": "fai/M",
         "message": {"id": "m1", "model": "fai/M", "usage": usage(10, 0, 100, 5), "content": [
             {"type": "tool_use", "id": "t1", "name": "Write", "input": {"file_path": "a.rs", "content": big}}]}},
        {"type": "user", "timestamp": "2026-10-31T10:00:05Z",
         "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t1", "is_error": True,
                                                  "content": "denied"}]}},
        {"type": "system", "subtype": "compact_boundary", "timestamp": "2026-10-31T10:00:06Z",
         "compactMetadata": {"trigger": "auto", "preTokens": 178958, "postTokens": 11294}},
        {"type": "api-request", "id": "r2", "timestamp": "2026-10-31T10:00:07Z"},
        {"type": "assistant", "requestRef": "r2", "timestamp": "2026-10-31T10:00:09Z", "requestedModel": "fai/M",
         "message": {"id": "m2", "model": "fai/Other", "stop_reason": "end_turn", "usage": usage(10, 0, 100, 5),
                     "content": [{"type": "text", "text": "done"}]}},
        {"type": "assistant", "isApiErrorMessage": True, "timestamp": "2026-10-31T10:00:10Z",
         "message": {"id": "e", "model": "<synthetic>", "usage": usage(0, 0, 0, 0),
                     "content": [{"type": "text", "text": OVERFLOW}]}},
    ]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(json.dumps(x) for x in lines) + "\n")


def test_a_run_keeps_what_its_calls_to_the_model_looked_like(ws, claude_dir, tmp_path):
    """A benchmark's trajectories keep each step of a run (Claude Code version, the time waiting on the model, the
    model that answered, compactions, each tool call); tak kept cost and tokens only, and the transcripts it read
    live in Claude Code's config dir, outside the workspace, where they can be deleted."""
    a = to_plan_root(ws)
    rich_transcript(claude_dir / "projects" / "-x" / SESSION / "subagents" / "workflows" / "wf1" / "agent-a1.jsonl")
    log = tmp_path / "test.log"
    driver_log(log, a["label"], [("ROOT", "a1")])
    ev = [json.loads(x) for x in log.read_text().splitlines()]
    ev[0]["claude_code_version"] = "2.1.316"
    ev[-1] |= {"duration_api_ms": 7_200_000}
    ev[-1]["modelUsage"]["claude-sonnet-5-5"] |= {"contextWindow": 200000, "maxOutputTokens": 32000}
    log.write_text("\n".join(json.dumps(e) for e in ev) + "\n")
    r = runlog.ingest(ws, log, "exited")
    assert r["claude_code_version"] == "2.1.316" and r["duration_api_ms"] == 7_200_000
    assert r["models"]["claude-sonnet-5-5"]["context_window"] == 200000
    assert r["answered"]["fai/Other"] == 1 and r["requested"] == {"fai/M": 2}
    assert (r["compactions"], r["compacted_transcripts"], r["tools"], r["tool_errors"]) == (1, 1, {"Write": 1}, 1)
    assert r["driver_effort"] == "high" and r["trajectories"]
    ag = dispatch.load(ws, a["label"])["agents"]["ROOT"]
    assert ag["api_ms"] == 5000                     # r1: 3 s to the end of its answer, r2: 2 s
    assert (ag["version"], ag["compactions"], ag["tool_errors"]) == ("2.1.316", 1, 1)
    assert ag["prompt"].startswith("You are work unit") and ag["prompt_chars"] == len(ag["prompt"])
    steps = [json.loads(x) for x in (ws.tak / ag["trajectory"]).read_text().splitlines()]
    kinds = [s["kind"] for s in steps]
    assert kinds == ["user", "thinking", "tool", "tool_result", "compact", "assistant", "api_error"]
    tool = steps[2]
    assert len(tool["args"]["content"]) == claude_code.CAP and tool["args"]["content_len"] == 10_000
    assert tool["args"]["file_path"] == "a.rs" and "hmm" not in json.dumps(steps[1])      # thinking: length only
    assert steps[-1]["api_kind"] == "context_overflow" and steps[-1]["status"] == 400
    assert (ws.tak / r["trajectories"] / "driver.jsonl").is_file()
    runlog.ingest(ws, log, "exited")                # again: the same files, not more
    assert len(list((ws.tak / r["trajectories"]).iterdir())) == 2
    k = runlog._calls(ws)
    assert k["api_hours"] == 2.0 and k["claude_code_versions"] == ["2.1.316"]
    assert k["api_errors"] == {}                    # the agent's overflow was retried in its transcript; it ended done
    md = "\n".join(runreport.markdown(runlog.build(ws)))
    assert "| Time waiting on the model | 2.0 h" in md and "| Context compactions | 1 in 1 transcripts |" in md
    assert "not the model asked (fai/M): fai/Other" in md and "| Tool calls | 1 (1 failed) |" in md
    assert "| Agent program | claude-code 2.1.316 (driver, with its workflows' agents) |" in md and "Input read from the cache" in md


def test_the_runner_says_which_model_a_tier_runs_on(tmp_path):
    """An env file points Claude Code's tiers at a gateway model (ANTHROPIC_DEFAULT_HAIKU_MODEL) that config
    models.map does not name: the run log's cost names the real model, the Models table the tier: the runner warns."""
    fake = tmp_path / "faketak"
    fake.write_text('#!/usr/bin/env bash\n[[ -f ' + str(tmp_path) + '/mapped ]] && '
                    'echo "export ANTHROPIC_DEFAULT_HAIKU_MODEL=fai/M"\nexit 0\n')
    fake.chmod(0o755)
    r, _ = runner(tmp_path, "MODEL=haiku; say_models ws", 0, TAK=str(fake), ANTHROPIC_DEFAULT_HAIKU_MODEL="fai/M")
    assert "driver: tier haiku runs on fai/M" in r.stdout and "models.map does not say so" in r.stdout, r.stderr
    (tmp_path / "mapped").write_text("")
    r, _ = runner(tmp_path, "MODEL=haiku; say_models ws", 0, TAK=str(fake), ANTHROPIC_DEFAULT_HAIKU_MODEL="fai/M")
    assert "runs on fai/M" in r.stdout and "warning" not in r.stdout, r.stdout


def test_a_round_that_ran_no_test_has_no_pass_rate_in_the_reports(ws):
    """The translated tests of a real run did not build, so none ran, and REPORT read "Test pass rate 0/0 (0.0%,
    round 1)" and "0.00%" in its table of rounds: a share of nothing, read as a measure of the code. A round with no
    test run says why instead; one where some tests ran keeps its rate."""
    from tak.cli.report import reportmd
    rounds = [{"round": 0, "tests_total": 4, "tests_passed": 3, "pass_rate": 0.75, "diff_total": 2, "diff_matched": 2,
               "failures": 1},
              {"round": 1, "tests_total": 0, "tests_passed": 0, "pass_rate": 0.0, "diff_total": 2, "diff_matched": 2,
               "failures": 1, "blind": True, "builds_failed": ["tests:build"]}]
    ws.state["testfix"] = {"round": 1, "history": rounds}
    ws.save()
    r = runlog.build(ws)
    assert r["tests"]["pass_rate"] is None and r["tests"]["not_run"] == "translated tests did not build (none ran)"
    md = "\n".join(runreport.markdown(r))
    assert "| Test pass rate | translated tests did not build (none ran) (round 1) |" in md and "0.0%" not in md
    text = reportmd.write_report(ws, r)
    assert "| 0 | 75.00% | 2/2 |" in text and "| 1 | tests did not build (none ran) | 2/2 |" in text
    assert "0.00%" not in text
    ws.state["testfix"]["history"] = rounds[:1]                # the round that ran its tests keeps its rate
    ws.save()
    r = runlog.build(ws)
    assert r["tests"]["pass_rate"] == 0.75 and "not_run" not in r["tests"]
    assert "| Test pass rate | 3/4 (75.0%, round 0) |" in "\n".join(runreport.markdown(r))


def test_a_workflows_agents_are_never_booked_to_a_dispatch_a_job_ran(ws, monkeypatch):
    """A driver run sent two dispatches of the same phase and unit: one whose agents a job started (the process
    route: the job books them itself, tak/driver/swarm.py), then a workflow. The workflow's agents go to the
    workflow's record, as the watchdog and `tak next` already leave a job's dispatch to its job."""
    monkeypatch.setenv("TAK_DRIVER_RUN", "run-7")
    dispatch.start(ws, "plan", "plan_a_job", ["ROOT"], Path("units.json"), route=swarm.PROCESS)
    dispatch.start(ws, "plan", "plan_b_workflow", ["ROOT"], Path("wf.js"))
    got = runlog._match_dispatches(ws, "run-7", [[{"label": "plan:ROOT", "id": "a1"}]])
    assert {label: [a["id"] for a in ags] for (_, label), ags in got.items()} == {"plan_b_workflow": ["a1"]}


def test_a_repo_with_no_commit_has_no_commit_id(tmp_path):
    """`git rev-parse HEAD` in a repo with no commit prints the word HEAD and fails: that is no commit id, and
    neither is the answer in a folder that is no repo."""
    repo = tmp_path / "empty"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    assert runlog._git_sha(repo) is None
    assert runlog._git_sha(tmp_path / "none") is None
    env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@l", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@l")
    subprocess.run(["git", "-C", str(repo), "commit", "-q", "--allow-empty", "-m", "one"], check=True, env=env)
    sha = runlog._git_sha(repo)
    assert sha and len(sha) == 40 and set(sha) <= set("0123456789abcdef")

