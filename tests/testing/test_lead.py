"""One agent owns the writing of the new code: the step that sends it, the check that says it
is done, the map of the work, its team (tak/phases/measure/lead.py, step_lead.py, tak/units/workmap.py, tak/driver/team.py)."""

import json
import os
import sys
import time

import pytest
from conftest import ROOT, configure
from helpers.fake_program import agent_plan, agent_trace
from helpers.fixloop import RIGHT, calc, form, loop
from helpers.flow import nxt, run_job, tak, write

from tak.core.util import TakError, write_json
from tak.driver import dispatch, job, swarm, task, team, wf
from tak.phases.measure import lead, measure
from tak.phases.table import brief
from tak.run import scratch, trust
from tak.run.codefiles import STUB_TAG
from tak.source import moduletree
from tak.testing import rounds
from tak.units import plan, workmap
from tak.units.plan import build_units

TAK = f"{sys.executable} -m tak"


@pytest.fixture
def led(ws, monkeypatch, tmp_path):
    """A run at the start of the lead's loop: one difftest case wrong on the target, every part of the measure in
    place. Its agent program is the fake one."""
    loop(ws, harness="fake", measure={"early": False})
    monkeypatch.setattr(measure, "parts", lambda w, phase: [])
    monkeypatch.setenv("AGENT_TRACE", str(tmp_path / "trace.jsonl"))
    monkeypatch.setenv("PYTHONPATH", str(ROOT))
    plan.seed_map(ws, moduletree.tree(ws))
    return ws


def go(ws):
    """The next action that is not a job of tak's own but the lead's; the jobs before it are run. (it, the jobs)."""
    ran = []
    for _ in range(12):
        a = nxt(ws, report=False, rows=False)
        if a["action"] != "job" or "swarm run" in a["cmd"]:
            return a, ran
        ran.append(a["cmd"].partition(" --ws")[0])
        assert run_job(a) == 0, a
    raise AssertionError(ran)


def the_lead(ws, a):
    rec = dispatch.load(ws, a["label"])
    (u,) = wf.read(rec["script"])["units"]
    assert u["id"] == "master" and u["team"] and rec["lead"] and rec["route"] == "process"
    return u


def back(ws, a, **words):
    """The lead comes back by itself."""
    dispatch.say(ws, "testfix", "master", {"summary": "x", **words})
    ws._state = None
    dispatch.close(ws, dispatch.load(ws, a["label"]))
    job.reset(ws)
    ws._state = None


def cut(ws, a):
    dispatch.close(ws, dispatch.load(ws, a["label"]), reason="killed")
    job.reset(ws)
    ws._state = None


# ---------------------------------------------------------------- the loop
def test_the_run_ends_when_tak_measured_every_case_as_passing(led):
    """The lead says it is done; tak measures the code as it left it and ends the loop on that."""
    a, ran = go(led)
    the_lead(led, a)
    assert not [c for c in ran if "check run" in c]             # no round is asked for before the lead
    calc(led, RIGHT)
    back(led, a)
    led.set_phase("testfix")
    a, ran = go(led)
    assert "tak check run 0 --here" in ran and "tak settle testfix master" in ran
    assert led.state["testfix"]["closed"] and not lead.unfinished(led)
    assert rounds.numbers(led) == [0] and not rounds.items(led, 0)


def test_a_lead_that_stops_before_the_check_passes_is_not_sent_again(led):
    """When to stop is the lead's choice: tak measures what it left and says that the code is not finished."""
    write(led, "calc/src/a.rs", f"fn a() {{ 1 }}\nfn b() {{ todo!() }} // {STUB_TAG}\n")
    a, _ = go(led)
    text = brief(led, "testfix", "master")
    assert "When to stop is your choice" in text and "go on. Hand in" not in text
    back(led, a)
    led.set_phase("testfix")
    a, ran = go(led)
    assert "tak check run 0 --here" in ran and not a.get("label", "").startswith("testfix")
    assert led.attempts("testfix", "master") == 1 and led.state["testfix"]["closed"]
    assert "stopped before its check passed" in lead.unfinished(led) and "1 stub bodies" in lead.unfinished(led)
    assert [x for x in trust.lines(led) if x["kind"] == "lead.unfinished"]
    assert "Not finished" in "\n".join(lead.report(led))


def test_the_delivery_does_not_send_a_lead_that_stopped_again(led, monkeypatch):
    from tak.phases.finish import step_finish
    from tak.testing import deliver
    monkeypatch.setattr(deliver.rounds, "measured", lambda w: True)
    monkeypatch.setattr(deliver.rounds, "mark_bugs", lambda *a: pytest.fail("the loop was opened again"))
    led.state["testfix"]["history"] = [{"round": 0}]
    assert step_finish.reopen_fix(led) is False


def test_a_later_number_counts_only_when_no_earlier_one_is_worse():
    assert lead.key([0, 3, 0, 9]) < lead.key([0, 4, 0, 1]) < lead.key([1, 0, 0, 0])
    assert lead.key([0, 0, 0, 5]) < lead.key([0, 0, 0, None])     # no round measured is worse than any


def test_a_cut_is_no_return_and_the_lead_goes_on_in_its_session(led):
    a, _ = go(led)
    log = swarm.log_dir(led, a["label"]) / "master.jsonl"
    log.parent.mkdir(parents=True, exist_ok=True)
    log.write_text("{}\n")
    cut(led, a)
    a, ran = go(led)
    u = the_lead(led, a)
    assert u["resume"] == str(log) and u["compact"] is False and "tak fix build testfix" in ran
    assert not lead.state(led).get("returns")
    for _ in range(led.config["max_interrupts"] - 2):
        cut(led, a)
        a, _ = go(led)
        the_lead(led, a)
    cut(led, a)
    go(led)
    assert "cut 5 times in a row" in lead.unfinished(led)


def test_the_check_names_what_is_left(led, capsys):
    root = str(led.root)

    def verify():
        capsys.readouterr()
        tak("verify", "master", "testfix", "--ws", root)
        rc = json.loads(capsys.readouterr().out)
        return rc, {c["check"] for c in rc.get("checks") or []}
    write(led, "calc/src/a.rs", f"fn a() {{ todo!() }} // {STUB_TAG}\n")
    assert verify()[1] == {"lead.stubs", "lead.round"}
    write(led, "calc/src/a.rs", "fn a() {}\n")
    assert tak("check", "run", "0", "--here", "--ws", root) == 0
    assert verify()[1] == {"master.left"}                        # a case fails and nothing is said of it
    form(led, "testfix", {"diff:c4": "not written yet"}, "code")
    assert verify()[1] == {"master.left_own"}
    write(led, "calc/src/a.rs", "COMPILE_ERROR\n")
    rc, names = verify()
    assert {"lead.build", "lead.round"} <= names and rc["score"][0] >= 1
    write(led, "calc/src/a.rs", "fn a() {}\n")
    form(led, "testfix", {"diff:c4": "the old program is wrong there"}, "old_code")
    assert verify()[0]["ok"]                                     # what nothing can make pass is left, with its reason


def test_a_part_of_the_measure_that_is_missing_must_be_built_or_explained(led, monkeypatch, capsys):
    part = measure.Part("difftest.harness", "the target side", False, False)
    monkeypatch.setattr(measure, "parts", lambda w, phase: [part])
    calc(led, RIGHT)
    root = str(led.root)
    assert tak("check", "run", "0", "--here", "--ws", root) == 0
    capsys.readouterr()
    assert tak("verify", "master", "testfix", "--ws", root) == 1
    assert "1 parts of the measure not in place" in capsys.readouterr().out
    form(led, "testfix", {"part:difftest.harness": "the machine has no such service"}, "platform")
    assert tak("verify", "master", "testfix", "--ws", root) == 0
    text = brief(led, "testfix", "master")
    assert "tak brief tests difftest.harness" in text and "tak team give" in text


def test_the_lead_is_not_told_to_stop_after_three_tries(led):
    u = {"id": "master", "kind": "master", "agent": "master-fixer"}
    assert task.THREE_TRIES in task.text(led, "testfix", u)
    t = task.text(led, "testfix", {**u, "team": True})
    assert task.THREE_TRIES not in t and task.WHILE_BETTER in t


# ---------------------------------------------------------------- the map
def test_the_map_takes_the_place_of_the_plans_units_and_loses_no_source_file(led):
    was = {u.id: list(u.owned_files) for u in build_units(led, moduletree.tree(led))}
    m = workmap.load(led)
    assert {k: p["files"] for k, p in m["parts"].items()} == was
    nodes = set(moduletree.tree(led).nodes)
    uid = next(k for k, p in m["parts"].items() if p["sources"])
    srcs = m["parts"][uid]["sources"]
    with pytest.raises(TakError, match="would be in no part"):
        workmap.change(led, {"parts": {uid: None}}, nodes)
    with pytest.raises(TakError, match="say why"):
        workmap.change(led, {"parts": {uid: None}, "dropped": dict.fromkeys(srcs, "")}, nodes)
    assert workmap.load(led) == m                                # refused whole
    workmap.change(led, {"parts": {uid: None, "new": {"sources": srcs, "files": ["calc/src/new.rs"]}}}, nodes)
    units = {u.id: u for u in build_units(led, moduletree.tree(led))}
    assert uid not in units and units["new"].owned_files == ["calc/src/new.rs"]
    assert plan.uncovered(led, moduletree.tree(led)) == []
    with pytest.raises(TakError, match="is not done"):
        workmap.change(led, {"parts": {"new": {"state": "done"}}}, nodes)
    write(led, "calc/src/new.rs", f"fn a() {{ todo!() }} // {STUB_TAG}\n")
    assert workmap.show(led, ["new"])["parts"]["new"]["stub_bodies"] == 1
    write(led, "calc/src/new.rs", "fn a() {}\n")
    workmap.change(led, {"parts": {"new": {"state": "done"}}}, nodes)


# ---------------------------------------------------------------- the team
DONE = json.dumps({"type": "result", "subtype": "success", "is_error": False, "result": "done"})


def limit(secs):
    t = int(time.time()) + secs
    return "\n".join([json.dumps({"type": "rate_limit_event", "rate_limit_info": {
        "status": "rejected", "resetsAt": t, "rateLimitType": "five_hour"}}),
        json.dumps({"type": "result", "subtype": "success", "is_error": True, "api_error_status": 429,
                    "terminal_reason": "api_error", "result": "You've hit your limit"})])


def say(ws, uid, text="ok"):
    return f"echo '{{\"summary\": \"{text}\"}}' | {TAK} say testfix {uid} --ws {ws.root}"


def give(ws, name, *more):
    return f"echo 'write it' | {TAK} team give {name} {' '.join(more)} --ws {ws.root}"


def wait_all(ws):
    return f"while {TAK} team wait --ws {ws.root} | tee -a {ws.root}/waits | grep -q not_ended.*[a-z]; do :; done"


def run_lead(ws, tmp_path, monkeypatch, plan_, **how):
    a, _ = go(ws)
    agent_plan(tmp_path, monkeypatch, {"*": {"out": DONE}, **plan_})
    rc = swarm.run(ws, a["label"], poll=0.02, look=0.1, **how)
    return rc, dispatch.load(ws, a["label"])


def test_the_lead_gives_work_waits_for_it_and_sends_more_to_the_same_agent(led, tmp_path, monkeypatch):
    part = next(iter(workmap.load(led)["parts"]))
    w, two = led.root, scratch.folder(led, "testfix", "team.two")
    rc, rec = run_lead(led, tmp_path, monkeypatch, {
        "master": {"run": " && ".join([
            give(led, "one", "--part", part), give(led, "two", "--after", "one"),
            f"! {TAK} check run 0 --ws {w}",                       # a measure would put back what they write
            f"for i in 1 2 3 4 5 6 7 8; do {TAK} team wait --ws {w} | grep -q '\"not_ended\": \\[\\]' && break; done",
            f"test -e {two}/notes.md && ! test -e {two}/build",    # its build cache goes, its notes stay
            give(led, "one"),
            f"for i in 1 2 3 4 5 6 7 8; do {TAK} team wait --ws {w} | grep -q '\"not_ended\": \\[\\]' && break; done",
            say(led, "master")]), "out": DONE},
        "team.one": {"run": "sleep 8; " + say(led, "team.one", "wrote one"), "out": DONE},    # at work when it is tried
        "team.two": {"run": f"mkdir -p {two}/build/x && touch {two}/build/CACHEDIR.TAG {two}/build/x/big {two}/notes.md; "
                            + say(led, "team.two"), "out": DONE},
        "team.one.2": {"run": say(led, "team.one.2"), "out": DONE}})
    tr = agent_trace(tmp_path)
    ends = [x for x in tr if x["unit"] == "master" and x["event"] == "end"]
    assert rc == 0 and ends and ends[0]["run_exit"] == 0, ends
    assert rec["units"] == ["master", "team.one", "team.two", "team.one.2"] and rec["status"] == "finished"
    at = {(x["unit"], x["event"]): x["at"] for x in tr}
    assert at["team.one", "end"] <= at["team.two", "start"]
    assert workmap.load(led)["parts"][part]["who"] == "one"
    rows = {r["unit"]: r for r in team.show(led)["team"]}
    assert rows["team.one"]["summary"] == "wrote one" and all(r["state"] == "ended" for r in rows.values())
    assert "write it" in brief(led, "testfix", "team.one")


@pytest.mark.parametrize("end,words", [("success", "Its last words: the parser is not written"), ("killed", "was cut")])
def test_the_lead_reads_why_an_agent_handed_in_nothing(led, tmp_path, end, words):
    configure(led, harness="codex")
    log = tmp_path / "one.jsonl"
    log.write_text(json.dumps({"type": "item.completed", "item": {"type": "agent_message", "text": "I look"}}) + "\n"
                   + json.dumps({"type": "item.completed", "item": {"type": "agent_message",
                                                                    "text": "the parser is not written"}}) + "\n")
    assert words in team._unsaid(led, {"started": 1, "log": str(log), "end": {"end": end}})


def test_an_agent_the_lead_stopped_is_not_called_cut(led):
    go(led)
    team.give(led, "one", "x")
    team.stop(led, "one")
    w, d = team.lead_dispatch(led)
    (r,) = team.requests(w, d["label"])
    assert r["stopped"] and r["text"] == "x"
    led._state = None
    dispatch.close(led, dispatch.load(led, r["label"]), reason="killed")
    assert "you stopped it" in team.show(led)["team"][0]["said"]


def test_an_api_limit_while_the_lead_waits_for_its_agent_does_not_hold_the_run_for_ever(led, tmp_path, monkeypatch):
    configure(led, harness="fake-claude")
    rc, _ = run_lead(led, tmp_path, monkeypatch, {
        "master": {"run": " && ".join([
            give(led, "one"),
            f"for i in 1 2 3 4 5 6 7 8; do {TAK} team wait --ws {led.root} | grep -q '\"not_ended\": \\[\\]' && break; done",
            say(led, "master")]), "out": DONE},
        "team.one": [{"out": limit(3600), "exit": 1}, {"run": say(led, "team.one"), "out": DONE}]},
        sleep=lambda s: None)
    starts = [x["unit"] for x in agent_trace(tmp_path) if x["event"] == "start"]
    assert rc == 0 and starts.count("team.one") == 2 and starts.count("master") == 1
    assert led.attempts("testfix", "master") == 1 and led.interrupts("testfix", "team.one") == 0


def test_the_team_ends_with_its_lead(led, tmp_path, monkeypatch):
    configure(led, swarm_agents=1)
    t0 = time.time()
    rc, rec = run_lead(led, tmp_path, monkeypatch, {
        "master": {"run": " && ".join([give(led, "slow"), give(led, "later"), "sleep 1", say(led, "master")]), "out": DONE},
        "team.slow": {"sleep": 60}})
    assert rc == 0 and time.time() - t0 < 40
    assert "team.later" not in rec["units"] and "team.slow" in rec["units"]
    starts = [x["unit"] for x in agent_trace(tmp_path) if x["event"] == "start"]
    assert "team.slow" in starts and "team.later" not in starts    # the lead takes no place of the ones at once
    assert {r["name"]: r["state"] for r in team.show(led)["team"]} == {"slow": "ended", "later": "ended"}


def test_a_lead_that_waits_for_a_living_agent_does_not_stand_still(led, tmp_path, monkeypatch):
    configure(led, stall_minutes=4 / 60)
    rc, rec = run_lead(led, tmp_path, monkeypatch, {
        "master": {"run": " && ".join([give(led, "one"), "sleep 9", say(led, "master")]), "out": DONE},
        "team.one": {"ticks": 80}})
    assert rc == 0 and not rec.get("stalled") and led.attempts("testfix", "master") == 1


def test_a_member_gives_no_work_and_runs_no_measure(led, monkeypatch):
    a, _ = go(led)
    monkeypatch.setenv("TAK_AGENT_LOG", str(swarm.log_dir(led, a["label"]) / "team.one.jsonl"))
    with pytest.raises(TakError, match="gives no work"):
        team.give(led, "two", "x")
    assert "agent of a team" in team.busy(led)
    assert os.environ["TAK_AGENT_LOG"]


def test_no_member_starts_while_a_measure_runs(led):
    assert not team.measuring(led)
    write_json(led.tak / "measure" / "check_0.json", {"name": "check", "round": 0, "started": "2000-01-01T00:00:00",
                                                      "pid": os.getpid()})
    assert team.measuring(led)
    write_json(led.tak / "measure" / "check_0.json", {"name": "check", "round": 0, "started": "2000-01-01T00:00:00",
                                                      "pid": os.getpid(), "ended": "x"})
    assert not team.measuring(led)


# ---------------------------------------------------------------- the whole way, from the skeleton to the report
def test_the_lead_is_sent_right_after_the_skeleton_and_the_run_reaches_its_report(ws, monkeypatch):
    """No agent for each part, no review, no second send of the measure's agent: the phases between are not run."""
    from helpers.fixloop import loop as at_the_loop
    at_the_loop(ws, harness="fake", measure={"early": False}, materials={"group_chars": 1})
    monkeypatch.setattr(measure, "parts", lambda w, phase: [])
    for u in build_units(ws, moduletree.tree(ws)):
        ws.write_receipt("scaffold", u.id, True, {"errors": []})
    ws.set_phase("scaffold")
    a, _ = go(ws)
    assert ws.state["phase"] == "testfix" and workmap.load(ws)
    the_lead(ws, a)
    text = brief(ws, "testfix", "master")
    assert "tak map show" in text and "a stub in place of each body" in text
    back(ws, a)                                                  # it stops with the case still failing
    a, _ = go(ws)
    assert ws.state["phase"] != "testfix" and "stopped before its check passed" in lead.unfinished(ws)
    from tak.cli.report.reportmd import write_report
    from tak.phases.finish.step_finish import _done
    write_report(ws)
    text = (ws.root / "REPORT.md").read_text()
    assert text.index("## Not finished") < text.index("## Structure") and "diff:c4" in text
    assert "stopped before its check passed" in _done(ws)["not_finished"]
    from tak.cli import runwait
    ws.set_phase("done")
    assert "NOT FINISHED" in runwait.text(runwait.where(ws.root))


# ---------------------------------------------------------------- what its check reads of the code
def test_a_package_outside_the_runs_rules_fails_the_leads_check(led, monkeypatch):
    monkeypatch.setattr(lead, "dep_problems", lambda w, u: ["package `left-pad` is not allowed"] if u.id == "CLI" else [])
    calc(led, RIGHT)
    assert tak("check", "run", "0", "--ws", str(led.root)) == 0
    assert tak("verify", "master", "testfix", "--ws", str(led.root)) == 1
    assert led.receipt("testfix", "master")["errors"] == ["package `left-pad` is not allowed"]
