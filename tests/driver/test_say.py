"""Collect agent summaries through `tak say` and close dispatches from persisted results."""

import io
import json
import time
from pathlib import Path

from conftest import hand_in
from helpers.survive import nxt, to_plan_root
from test_survive import progress_line, units

from tak.cli import main
from tak.driver import dispatch
from tak.run import hints, trust
from tak.run.ws import ModuleWorkspace


def say(ws, monkeypatch, phase, unit, words) -> int:
    """`tak say <phase> <unit>` with `words` on stdin (a dict is passed as JSON, a string as it is)."""
    monkeypatch.setattr("sys.stdin", io.StringIO(words if isinstance(words, str) else json.dumps(words)))
    return main(["say", phase, unit, "--ws", str(ws.root)])


def missing(ws) -> list[str]:
    return [x["unit"] for x in trust.lines(ws) if x.get("kind") == "dispatch.reports_missing"]


def test_an_agent_that_handed_in_its_words_returned(ws, monkeypatch):
    """The driver passes nothing: the agent said, the driver's next `tak next` closes the dispatch, a try is counted
    and the words are in the record."""
    a = to_plan_root(ws)
    assert "done_cmd" not in a
    assert say(ws, monkeypatch, "plan", "ROOT", {"summary": "planned", "blockers": ["no docs for CLI"]}) == 0
    nxt(ws)
    rec = dispatch.load(ws, a["label"])
    assert rec["status"] == "finished" and "interrupted_units" not in rec
    assert rec["results"]["ROOT"] == {"ok": False, "by": "said", "summary": "planned", "blockers": ["no docs for CLI"]}
    assert ws.attempts("plan", "ROOT") == 1 and ws.interrupts("plan", "ROOT") == 0
    assert dispatch.last_words(ws, "plan", "ROOT") == "planned" and not missing(ws)


def test_the_drivers_log_says_an_agent_ended_by_itself(ws, tmp_path, monkeypatch):
    """An agent that returned and said nothing: the log's last entry for it is `done` with no error, so it is a try
    (not an interruption), and one line of the warnings book names it. An entry with no agent id counts too (33 of
    the 8,441 that ended in the old runs' logs had none); one of an earlier send of the same unit does not."""
    a = to_plan_root(ws)
    log = tmp_path / "driver.log"
    monkeypatch.setenv("TAK_DRIVER_LOG", str(log))
    log.write_text(progress_line([{"label": "plan:ROOT", "state": "done"}]) + "\n")
    b = nxt(ws)
    rec = dispatch.load(ws, a["label"])
    assert rec["results"]["ROOT"] == {"ok": False, "by": "log"} and "interrupted_units" not in rec
    assert ws.attempts("plan", "ROOT") == 1 and ws.interrupts("plan", "ROOT") == 0
    assert missing(ws) == [a["label"]]
    assert units(b) == ["ROOT"]                         # sent again: the same line of the log is the try before's
    old = (time.time() - 3600) * 1000
    log.write_text(progress_line([{"label": "plan:ROOT", "state": "done", "agentId": "a1", "startedAt": old}]) + "\n")
    nxt(ws)
    rec = dispatch.load(ws, b["label"])
    assert rec["results"]["ROOT"] == {"interrupted": True} and rec["interrupted_units"] == ["ROOT"]
    assert ws.attempts("plan", "ROOT") == 1 and ws.interrupts("plan", "ROOT") == 1


def test_an_entry_of_an_earlier_send_that_only_waited_is_not_this_dispatchs(ws, tmp_path, monkeypatch):
    """An agent of a workflow that was queued and never started has no start time in the driver's log, only the time
    it was queued. The reader of the log gives that time as its start, so the entry of a send an hour ago is not read
    as the end of the agent sent now."""
    a = to_plan_root(ws)
    log = tmp_path / "driver.log"
    monkeypatch.setenv("TAK_DRIVER_LOG", str(log))
    old = (time.time() - 3600) * 1000
    log.write_text(progress_line([{"label": "plan:ROOT", "state": "done", "queuedAt": old}]) + "\n")
    assert dispatch.driver_agents()["plan:ROOT"]["startedAt"] == old
    nxt(ws)
    rec = dispatch.load(ws, a["label"])
    assert rec["results"]["ROOT"] == {"interrupted": True} and ws.attempts("plan", "ROOT") == 0
    both = {"label": "plan:ROOT", "state": "done", "queuedAt": old, "startedAt": old + 5}
    log.write_text(progress_line([both]) + "\n")
    assert dispatch.driver_agents()["plan:ROOT"]["startedAt"] == old + 5      # a start time of its own stays


def test_an_ok_receipt_says_it_too_and_a_failed_one_says_nothing(ws):
    a = to_plan_root(ws)
    ws.write_receipt("plan", "ROOT", False, {"errors": ["half done"]})       # written mid-work
    rec = dispatch.close(ws, dispatch.load(ws, a["label"]))
    assert rec["results"]["ROOT"] == {"interrupted": True} and ws.receipt("plan", "ROOT") is None
    assert ws.attempts("plan", "ROOT") == 0 and ws.interrupts("plan", "ROOT") == 1
    b = nxt(ws)
    ws.write_receipt("plan", "ROOT", True, {})
    rec = dispatch.close(ws, dispatch.load(ws, b["label"]))
    assert rec["results"]["ROOT"] == {"ok": True, "by": "receipt"} and ws.is_done("plan", "ROOT")
    assert ws.attempts("plan", "ROOT") == 1 and ws.interrupts("plan", "ROOT") == 1
    assert missing(ws) == [b["label"]]


def test_said_twice_the_last_one_stays_and_its_hints_are_booked_once(ws, monkeypatch):
    a = to_plan_root(ws)
    for why in ("first", "second"):
        assert say(ws, monkeypatch, "plan", "ROOT",
                   {"summary": why, "hints_ignored": [{"hint": "rules.files", "why": why}]}) == 0
    assert hints.rows(ws) == []                          # booked when the dispatch is closed, not when it is said
    hand_in(ws, a["label"], lost=["ROOT"])               # (nothing more said: the file on the disk is read)
    assert dispatch.load(ws, a["label"])["results"]["ROOT"]["summary"] == "second"
    assert [(r["unit"], r["hint"], r["why"]) for r in hints.rows(ws)] == [("ROOT", "rules.files", "second")]


def test_an_agent_that_handed_in_before_its_driver_ended_returned(ws, tmp_path, monkeypatch, capsys):
    """The driver run ends with the workflow still open (a crash, a limit): the runner closes it with the reason
    (scripts/lib.sh). The unit that said returned (a try, its words kept); the one that did not was cut short. The
    runner passes the driver's log, which says the agents that ended by themselves and said nothing."""
    s = ws.tak / "wf" / "x.js"
    dispatch.start(ws, "implement", "L1", ["Lexer", "Parser", "CLI"], s)
    assert say(ws, monkeypatch, "implement", "Lexer", {"summary": "done"}) == 0
    log = tmp_path / "driver.log"
    log.write_text(progress_line([{"label": "implement:CLI", "agentId": "a3", "state": "done"}]) + "\n")
    capsys.readouterr()
    recs = dispatch.interrupt(ws, "crash", agents=dispatch.driver_agents(log))
    assert [(r["label"], r["interrupted_units"]) for r in recs if r.get("interrupted_units")] == [("L1", ["Parser"])]
    rec = dispatch.load(ws, "L1")
    assert rec["status"] == "interrupted" and rec["reason"] == "crash" and rec["interrupted_units"] == ["Parser"]
    assert rec["results"] == {"Lexer": {"ok": False, "by": "said", "summary": "done"}, "CLI": {"ok": False, "by": "log"},
                              "Parser": {"interrupted": True}}
    assert [ws.attempts("implement", u) for u in ("Lexer", "Parser", "CLI")] == [1, 0, 1]
    assert [ws.interrupts("implement", u) for u in ("Lexer", "Parser", "CLI")] == [0, 1, 0]
    assert [(i["reason"], i["units"]) for i in dispatch.interruptions(ws)] == [("crash", ["Parser"])]
    dispatch.start(ws, "implement", "L2", ["Lexer"], s)                      # every unit returned: no interruption
    assert say(ws, monkeypatch, "implement", "Lexer", {"summary": "again"}) == 0
    [rec] = dispatch.interrupt(ws, "session_limit")
    assert rec["status"] == "finished" and rec["interrupted_units"] == [] and len(dispatch.interruptions(ws)) == 1


def test_say_takes_what_it_can_and_names_what_it_left_out(ws, monkeypatch, capsys):
    a = to_plan_root(ws)
    capsys.readouterr()
    assert say(ws, monkeypatch, "plan", "ROOT", "{not json") != 0
    assert say(ws, monkeypatch, "plan", "ROOT", '["a list"]') != 0
    assert say(ws, monkeypatch, "plan", "NOSUCH", {"summary": "x"}) != 0     # a wrong id would be lost without a word
    assert say(ws, monkeypatch, "nophase", "ROOT", {"summary": "x"}) != 0
    said = capsys.readouterr()
    assert "not JSON" in said.out + said.err and "no workflow sent a unit `NOSUCH`" in said.out + said.err
    assert not ws.said_path("plan", "ROOT").exists()
    words = {"summary": "s" * 5000, "blockers": [f"b{i}" for i in range(12)] + ["x" * 2000], "ok": True,
             "hints_ignored": [{"hint": "rules.files", "why": "w"}, {"why": "no id"}, "x"]}
    assert say(ws, monkeypatch, "plan", "ROOT", words) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["kept"] == {"summary": dispatch.SUMMARY_MAX + 4, "blockers": 10, "hints_ignored": 1}
    assert len(out["dropped"]) == 4 and "key `ok`" in out["dropped"][0]
    got = dispatch.said(ws, "plan", "ROOT")
    assert got["summary"].endswith(" ...") and got["blockers"][-1] == "b9"
    assert say(ws, monkeypatch, "plan", "ROOT", {"blockers": "one thing"}) == 0      # no summary: taken, with a note
    assert "no summary" in json.loads(capsys.readouterr().out)["note"]
    hand_in(ws, a["label"], lost=["ROOT"])
    assert dispatch.load(ws, a["label"])["results"]["ROOT"] == {"ok": False, "by": "said", "blockers": ["one thing"]}
    assert missing(ws) == [a["label"]]                   # it returned, with no summary: one line, never a refusal


def test_what_a_try_said_goes_when_the_unit_is_sent_again(ws, monkeypatch):
    to_plan_root(ws)
    assert say(ws, monkeypatch, "plan", "ROOT", {"summary": "half"}) == 0
    b = nxt(ws)                                          # closed (a try), no plan there: ROOT is sent again
    assert units(b) == ["ROOT"] and not ws.said_path("plan", "ROOT").exists()
    nxt(ws)                                              # this try said nothing: the words before are not its own
    assert dispatch.load(ws, b["label"])["results"]["ROOT"] == {"interrupted": True}


def test_a_return_that_counts_no_try_is_marked_and_the_fifth_is_said(ws, monkeypatch):
    """A unit that waits for another agent returns with no try counted: its result in the dispatch record says so
    (`waits`), and the max_interrupts-th such return of the unit in the phase is one line of the warnings book. No
    try is counted then either, and nothing is stopped."""
    a = to_plan_root(ws)
    monkeypatch.setattr(dispatch, "waiting", lambda ws, phase, uid: True)
    labels = []
    for i in range(ws.config["max_interrupts"] + 1):
        labels.append(a["label"])
        assert say(ws, monkeypatch, "plan", "ROOT", {"summary": "waits on another agent"}) == 0
        a = nxt(ws)
        assert units(a) == ["ROOT"]
        said = [x for x in trust.lines(ws) if x.get("kind") == "dispatch.returns_no_try"]
        assert len(said) == (i + 1 >= ws.config["max_interrupts"]), (i, said)
    assert all(dispatch.load(ws, x)["results"]["ROOT"]["waits"] is True for x in labels)
    assert ws.attempts("plan", "ROOT") == 0 and said[0]["unit"] == "ROOT" and "5 times in plan" in said[0]["errors"][0]


def test_words_go_to_the_workspace_whose_dispatch_holds_the_unit(mws, monkeypatch):
    """In a split repo a module's units live in the module's records, and a unit of the whole repo (a recipe written
    again) is sent on the top while a module is at work: `tak say` finds the dispatch, and the driver's next
    `tak next` closes both."""
    from helpers.analyze import nxt as next_step
    from helpers.modules import to_modules
    ws = mws
    to_modules(ws)
    next_step(ws)                                        # the first module is at work
    m = ModuleWorkspace(ws, "core")
    s = Path("swarm.js")
    dispatch.start(ws, "analyze", "T1", ["recipe.target.1"], s)
    dispatch.start(m, "implement", "M1", ["Lexer"], s)
    assert dispatch.home(m, "analyze", "recipe.target.1").module is None
    assert dispatch.home(m, "implement", "Lexer").module == "core" and dispatch.home(m, "implement", "Parser") is None
    dispatch.say(m, "analyze", "recipe.target.1", {"summary": "the recipe builds"})
    dispatch.say(m, "implement", "Lexer", {"summary": "lexed"})
    assert ws.said_path("analyze", "recipe.target.1").exists() and m.said_path("implement", "Lexer").exists()
    assert not ws.said_path("implement", "Lexer").exists()
    assert say(ws, monkeypatch, "implement", "Lexer", {"summary": "lexed, at last"}) == 0     # --ws is the top
    assert dispatch.recover(m) is None
    assert dispatch.load(ws, "T1")["results"]["recipe.target.1"]["summary"] == "the recipe builds"
    assert dispatch.load(m, "M1")["results"]["Lexer"]["summary"] == "lexed, at last"
    assert ws.attempts("analyze", "recipe.target.1") == 1 and m.attempts("implement", "Lexer") == 1
