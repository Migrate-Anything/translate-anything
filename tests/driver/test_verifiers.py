"""One table of unit kinds (tak/phases/table.py) for a unit's own check, the lint, and the settle after an agent
returns."""

import re

import pytest
from conftest import ROOT
from helpers.acceptance import plan_calc
from helpers.flow import run_job, tak

from tak.cli import build_parser
from tak.core.util import TakError, read_json, write_json
from tak.driver import job
from tak.phases import table
from tak.phases.analyze import kinds as analyze_kinds
from tak.phases.build import kinds as build_kinds
from tak.phases.common.record import Check, Kind
from tak.phases.common.send import _settle
from tak.run.ws import ModuleWorkspace


def verify_kinds() -> set[str]:
    sub = next(a for a in build_parser()._actions if getattr(a, "choices", None) and "verify" in a.choices)
    return set(next(a for a in sub.choices["verify"]._actions if a.dest == "kind").choices)


def test_every_kind_of_tak_verify_has_a_row():
    """`target` and `bridge-examples` try a profile of the kit and write no receipt: they are no unit's check."""
    assert verify_kinds() - {"target", "bridge-examples"} == table.verbs()
    named = {m for p in (ROOT / "tak").rglob("*.py") for m in re.findall(r"tak verify ([a-z][a-z-]*)\b", p.read_text())}
    assert named <= verify_kinds(), named - verify_kinds()       # no text of the kit names a kind that is none


def test_a_unit_with_no_row_is_an_error_before_anything_runs(ws, capsys):
    with pytest.raises(TakError):
        table.check_of("nosuchphase", "x")
    assert table.check_of("testfix", "master").check.verb == "master"            # a fix loop's one agent
    assert table.check_of("review", "Lexer").check.verb == "review"
    assert tak("settle", "nosuchphase", "x", "--ws", str(ws.root)) == 2
    assert tak("settle", "plan", "--ws", str(ws.root)) == 2                      # no unit named
    assert "no check is known" in capsys.readouterr().out


def test_the_agents_own_check_and_the_settle_are_the_same_row(ws):
    """The places the tables disagreed: an implement batch is one build (`batch`), and the unit `tak verify` names
    is the one settle checks."""
    row, phase, uid = table.by_cli(ws, "master", "testfix", [])
    assert (phase, uid) == ("testfix", "master") and row is table.check_of("testfix", "master").check and not row.slow
    row, phase, uid = table.by_cli(ws, "implement", "Lexer", [])
    assert row is table.check_of("implement", "Lexer").check and row.batch is not None and row.slow
    assert table.by_cli(ws, "harness", "source", [])[1:] == ("tests", "difftest.source")
    assert table.by_cli(ws, "harness", "", [])[1:] == ("tests", "difftest.harness")
    assert table.by_cli(ws, "kept", "kept.tests", [])[0] is table.check_of("tests", "kept.tests").check
    assert table.by_cli(ws, "dep", "PyYAML", [])[1:] == ("deps", "dep.PyYAML")
    assert table.check_of("tests", "t.tests_test_eval.c").check.verb == "tests"
    assert table.check_of("tests", "acc.features").check.verb == "acceptance"
    with pytest.raises(TakError):
        table.by_cli(ws, "master", "", [])                                   # usage: a phase


def test_fast_checks_run_in_place_and_the_slow_ones_of_a_batch_go_in_one_job(ws):
    """A scaffold unit's check reads its files; the gate builds the skeleton. Both returned without a receipt: the
    first is checked inside `tak next`, the second is the job's, named in its command."""
    plan_calc(ws)
    for u in ("Lexer", "Parser", "gate"):
        ws.bump_attempt("scaffold", u)
    assert not table.slow("scaffold", "Lexer") and table.slow("scaffold", "gate")
    a = _settle(ws, "scaffold", ["Lexer", "Parser", "Evaluator", "gate"], build_kinds.SCAFFOLD)
    assert ws.receipt("scaffold", "Lexer") is not None and ws.receipt("scaffold", "Parser") is not None
    assert ws.receipt("scaffold", "Evaluator") is None                           # never sent: nothing to settle
    assert a["action"] == "job" and a["cmd"] == f"tak settle scaffold gate --ws {ws.root}"
    assert ws.receipt("scaffold", "gate") is None
    assert run_job(a) == 0 and ws.receipt("scaffold", "gate") is not None        # a failed check is no failed job
    assert _settle(ws, "scaffold", ["Lexer", "Parser", "Evaluator", "gate"], build_kinds.SCAFFOLD) is None


def test_the_unit_ids_go_in_the_jobs_command_whatever_they_are(ws, monkeypatch):
    """Ids with a blank or a quote come back whole, and a batch of hundreds still has a log whose name fits a file
    name (the command names every unit; the log's name takes its start)."""
    seen = []
    zz = Kind("zz", "zz", check=Check("zz", lambda w, ph, u: seen.append(u) or w.write_receipt(ph, u, True, {}), slow=True))
    monkeypatch.setattr(table, "KINDS", (*table.KINDS, zz))
    ids = ["a b", "c'd", "e\"f", *[f"unit-{i:03d}-with-a-long-name" for i in range(400)]]
    for i in ids:
        ws.bump_attempt("zz", i)
    a = _settle(ws, "zz", ids, zz)
    assert a["action"] == "job" and len(job.load(ws)["log"].rsplit("/", 1)[1]) < 120
    assert run_job(a) == 0
    assert seen == ids and all(ws.is_done("zz", i) for i in ids)
    assert _settle(ws, "zz", ids, zz) is None


# ---------------------------------------------------------------- a check that meets a broken file
def _answer(w, uid: str):
    return w.top.tak / "zz" / f"{uid}.json"


def _reads(w, ph, u) -> dict:
    """A check as most are written: it reads its agent's answer bare, then says what it found."""
    d = read_json(_answer(w, u))
    return w.top.write_receipt(ph, u, d["ok"], {"errors": []})


def _zz(monkeypatch, ws, ids, **row) -> Kind:
    """A kind of unit `zz` whose check is `_reads`, each unit of `ids` sent once and back with no receipt."""
    zz = Kind("zz", "zz", check=Check("zz", _reads, **row))
    monkeypatch.setattr(table, "KINDS", (*table.KINDS, zz))
    for i in ids:
        ws.bump_attempt("zz", i)
        write_json(_answer(ws, i), {"ok": True})
    return zz


@pytest.mark.parametrize("slow", [False, True])
def test_a_check_that_cannot_read_a_json_file_fails_the_unit_and_names_the_file(ws, monkeypatch, slow):
    """The reader's error went out of the check: `tak next` itself stopped on a fast check (the run with it), a
    settle job failed twice and stopped the run, and the agent's own `tak verify` showed a traceback. No receipt, so
    nothing told the agent which file to write again."""
    zz = _zz(monkeypatch, ws, ["a", "b"], slow=slow)
    _answer(ws, "a").write_text("{cut")
    a = _settle(ws, "zz", ["a", "b"], zz)
    assert (run_job(a) == 0) if slow else (a is None)
    rc = ws.receipt("zz", "a")
    assert not rc["ok"] and rc["state"] == "failed" and rc["errors"] == [
        f"{_answer(ws, 'a')} is not JSON: Expecting property name enclosed in double quotes: line 1 column 2 (char 1)"]
    assert ws.is_done("zz", "b") and _settle(ws, "zz", ["a", "b"], zz) is None    # settled: not offered again
    # the agent's own check says the same, as a failed check, not as an error of the command
    assert table.verify_cli(ws, "zz", "a", [])["errors"] == rc["errors"]
    _answer(ws, "a").unlink()
    _answer(ws, "a").mkdir()                                                       # a folder where the file goes
    assert table.verify_cli(ws, "zz", "a", [])["errors"][0].startswith(f"{_answer(ws, 'a')} is not JSON: ")


def test_only_a_broken_file_is_turned_into_a_receipt(ws, monkeypatch):
    """Any other error of a check is a fault of the kit, or of how the command was called: it stays loud. A receipt
    would spend the agent's tries on what it cannot mend."""
    zz = _zz(monkeypatch, ws, ["a"])
    write_json(_answer(ws, "a"), {})                    # the fake check reads d["ok"]: a KeyError
    with pytest.raises(KeyError):
        _settle(ws, "zz", ["a"], zz)
    _answer(ws, "a").unlink()
    with pytest.raises(TakError, match="missing file"):
        _settle(ws, "zz", ["a"], zz)
    assert ws.receipt("zz", "a") is None


def test_a_batch_that_meets_a_broken_file_fails_that_unit_alone(ws, monkeypatch):
    """One run checks a whole batch (implement: one build). When it stops on one unit's file, each unit is checked
    on its own: the broken one fails, the others get the receipt they would have had."""
    calls = []

    def batch(w, ph, uids) -> dict:
        calls.append(list(uids))
        got = {u: read_json(_answer(w, u)) for u in uids}
        return {u: w.write_receipt(ph, u, got[u]["ok"], {"errors": []}) for u in uids}
    _zz(monkeypatch, ws, ["a", "b", "c"], slow=True, batch=batch)
    _answer(ws, "b").write_text("")
    out = table.settle(ws, "zz", ["a", "b", "c"])
    assert calls == [["a", "b", "c"]] and [out[u]["ok"] for u in "abc"] == [True, False, True]
    assert out["b"]["errors"][0].startswith(f"{_answer(ws, 'b')} is not JSON: ") and ws.is_done("zz", "c")


def test_a_lint_that_meets_a_broken_file_still_writes_nothing(ws, monkeypatch):
    _zz(monkeypatch, ws, ["a"])
    _answer(ws, "a").write_text("{cut")
    r = table.lint(ws, "zz", "a", [])
    assert r["lint"] == [] and ws.receipt("zz", "a") is None


def test_the_receipt_of_a_broken_file_goes_where_the_unit_is_waited_for(ws, monkeypatch):
    """A unit of the whole repo is sent out on the top while a module is the one at work, and its check is run from
    the module's workspace. A receipt left on the module's would leave the top's unit with none: `tak next` would
    offer the same settle again, for good."""
    _zz(monkeypatch, ws, ["a"], slow=True)
    m = ModuleWorkspace(ws, "m")
    m.create()
    _answer(ws, "a").write_text("{cut")
    out = table.settle(m, "zz", ["a"])
    assert not out["a"]["ok"] and not ws.receipt("zz", "a")["ok"] and m.receipt("zz", "a") is None
    # sent on the module itself: the receipt is the module's
    m.bump_attempt("zz", "b")
    _answer(ws, "b").write_text("{cut")
    assert not table.settle(m, "zz", ["b"])["b"]["ok"] and m.receipt("zz", "b") and ws.receipt("zz", "b") is None


def test_the_check_of_the_whole_split_has_the_phase_and_unit_of_its_receipt(ws):
    """`tak verify split` (no round) named the phase "": a receipt written for it from outside the check would have
    been `.tak/receipts/split.json`, a file no step reads."""
    row, phase, uid = table.by_cli(ws, "split", None, [])
    assert (phase, uid) == ("analyze", "split") and row is analyze_kinds.SPLIT_WHOLE.check    # the same as before
    assert table.by_cli(ws, "split", "b1", [])[1:] == ("analyze", "split.b1")


def test_no_step_runs_a_check_but_through_the_runner():
    """`run` of tak/phases/common/checks.py is what turns a broken file into a failed receipt: a step that called a
    check's `run`, `own` or `batch` itself would be back to the traceback."""
    found = [f"{p.relative_to(ROOT)}:{i}" for p in sorted((ROOT / "tak").rglob("*.py"))
             for i, line in enumerate(p.read_text().splitlines(), 1)
             if re.search(r"\.(run|own|batch)\(ws, phase", line) and p.name != "checks.py"]
    assert not found, found
