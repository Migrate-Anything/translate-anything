"""Kept suites: a case that does not pass on the source is answered by the harness-builder (`cannot_run`), checked
against the old code's two runs; no share of cases decides (tak/testing/kept.py). The source side really builds tiny-c with cc."""

import json
import re

from helpers.flow import nxt, tak, write
from helpers.kept import (
    ANSWERS,
    SUITE,
    config,
    source_half,
    target_programs,
    write_config,
)
from testing.test_kept import to_tests

from tak.core import logs
from tak.core.util import read_json
from tak.phases.table import brief
from tak.source.analyze import keptbook
from tak.testing import kept, kepttarget, leftout

NET = "connect: Network is unreachable"


def counted(path, cid, check="exit", body="echo ok"):
    """A case that writes a line to `path` each time it runs (to see what runs again)."""
    return {"id": cid, "cmd": f"echo run >> {path}; {body}", "check": check, "files": ["tests/test_eval.c"]}


def net(i):
    return {"id": f"net{i}", "cmd": f"echo '{NET} (port {1000 + i})' >&2; exit 1", "check": "exit",
            "files": ["tests/test_eval.c"]}


def said(rows):
    """The REPORT.md lines of these rows (tak/testing/leftout.py), without the headings."""
    return [x for x in leftout.lines(rows) if x.startswith("- ")]


def runs(path):
    return len(path.read_text().splitlines()) if path.exists() else 0


def to_baseline(ws, cfg):
    root = str(ws.root)
    a = to_tests(ws)
    write_config(ws, cfg)
    assert tak("verify", "kept", "kept.tests", "--ws", root) == 0     # the first 5 cases pass
    return a                    # the baseline is the next thing the agent runs (`tak kept baseline tests`)


def line_of(ws, log_id, words):
    text = logs.text_of(logs.find(ws, log_id)[-1])
    return next(n for n, ln in enumerate(text.splitlines(), 1) if words in ln)


def test_cases_that_cannot_run_are_answered_not_capped(ws, tmp_path):
    """6 of 16 cases need the network (the old rule: more than 20%, the baseline fails and nothing can answer it)."""
    root = str(ws.root)
    mark = tmp_path / "runs"
    a = to_baseline(ws, config([counted(mark, "count"), *(net(i) for i in range(6))]))
    assert tak("kept", "baseline", "tests", "--ws", root) == 1
    rc = ws.receipt("tests", "kept.tests.baseline")
    assert {"check": "kept.unanswered", "case": "tests"} in rc["checks"]
    assert f"6 fails `{NET} (port N)` (net0, net1, net2 ..." in rc["errors"][0]
    base = read_json(keptbook.baseline_path(ws, SUITE))
    assert len(base["cases"]) == 10 and {e["state"] for e in base["excluded"]} == {"fails"}
    log = base["excluded"][0]["log"]
    text = logs.text_of(logs.find(ws, "source:tests:net0")[-1])     # both runs, whole
    assert "--- run 1: exit 1 ---" in text and "--- run 2: exit 1 ---" in text and NET in text
    b = brief(ws, "tests", "kept.tests")                 # the suite's page says what the baseline found
    assert "IMPOSSIBLE" in b and "never one that is HARD" in b and "6 fails" in b
    # the agent answers from the log: one entry for the group
    n = line_of(ws, log, NET)
    cfg = config([counted(mark, "count"), *(net(i) for i in range(6))])
    cfg["cannot_run"] = [{"match": "net[0-9]+", "kind": "needs", "needs": "network", "sign": NET,
                          "evidence": [f"cmd:{log}:{n}"], "why": "each case opens a connection to a server outside"}]
    write_config(ws, cfg)
    before = runs(mark)
    assert tak("verify", "kept", "kept.tests", "--ws", root) == 0
    assert tak("kept", "baseline", "tests", "--ws", root) == 0
    rc = ws.receipt("tests", "kept.tests.baseline")
    assert rc["left_out"] == {"needs network": 6} and rc["reused"] == 16 and rc["cases"] == 10
    assert runs(mark) == before                          # only cannot_run changed: no case ran again, no build
    # one case changed: only it runs again (twice, then once with each of the two stand-ins)
    cfg["cases"][-7] = counted(mark, "count", body="echo ok again")
    write_config(ws, cfg)
    assert tak("kept", "baseline", "tests", "--ws", root) == 0
    assert runs(mark) == before + 4 and ws.receipt("tests", "kept.tests.baseline")["reused"] == 15
    # the rounds and the report
    target_programs(ws, ANSWERS)
    write(ws, ".fake_tests.json", json.dumps({}))
    assert tak("check", "run", "0", "--ws", root) == 0
    assert read_json(kepttarget.results_path(ws, 0))["total"] == 10
    from helpers.fixloop import master_returns
    master_returns(ws, a, measure=False)
    nxt(ws)                                              # the round goes in the history
    assert tak("report", "--ws", root) == 0
    rep = (ws.root / "REPORT.md").read_text()
    assert "6 of 16 cases cannot run on the source (6 needs network; see Left out on purpose)" in rep
    assert ("- `tests/`: 6 needs network (`net0`, `net1`, `net2` ...): each case opens a connection to a server "
            "outside") in rep


def test_wrong_answers_are_refused(ws, tmp_path):
    root = str(ws.root)
    flaky = {"id": "clock", "cmd": "echo now $(date +%s%N)", "check": "same", "files": ["tests/test_eval.c"]}
    cs = [net(0), net(1), {"id": "slow", "cmd": "echo 'needs a disk' >&2; exit 1", "check": "exit",
                           "files": ["tests/test_eval.c"]}, flaky]
    to_baseline(ws, config(cs))
    assert tak("kept", "baseline", "tests", "--ws", root) == 1
    base = read_json(keptbook.baseline_path(ws, SUITE))
    log = {e["id"]: e["log"] for e in base["excluded"]}
    n0 = line_of(ws, log["net0"], NET)

    def errors(entries):
        cfg = {**config(cs), "cannot_run": entries}
        write_config(ws, cfg)
        probs = kept.schema(ws, SUITE, source_half(cfg))
        if probs:
            return probs
        assert tak("kept", "baseline", "tests", "--ws", root) in (0, 1)
        return ws.receipt("tests", "kept.tests.baseline")["errors"]

    good = {"cases": ["net0", "net1"], "kind": "needs", "needs": "network", "sign": NET,
            "evidence": [f"cmd:{log['net0']}:{n0}"], "why": "the cases connect to a server outside"}
    slow = {"cases": ["slow"], "kind": "fails_on_source", "sign": "needs a disk",
            "evidence": [f"cmd:{log['slow']}:{line_of(ws, log['slow'], 'needs a disk')}"],
            "why": "it writes to a disk this machine does not have"}
    # a case that passes on the source can run: it is kept, whatever an entry says
    assert any(e.startswith("[kept.can_run]") and "calc0" in e
               for e in errors([{**good, "cases": ["net0", "net1", "calc0"]}]))
    # the sign must be in every case's log
    assert any(e.startswith("[kept.sign]") and "net1" not in e and "slow" in e
               for e in errors([{**good, "cases": ["net0", "net1", "slow"]}]))
    # the cited log must be one of the entry's cases'
    assert any("not one of this entry's cases' logs" in e
               for e in errors([{**slow, "evidence": [f"cmd:{log['net0']}:{n0}"]}]))
    # changes_each_run is for a case whose two runs differ
    assert any("changes_each_run is for a case whose two runs differ" in e
               for e in errors([{**slow, "kind": "changes_each_run"}]))
    # no reason, no citation of a log, no sign: refused by the shape, before anything runs
    shape = errors([{**good, "why": "net"}, {**good, "evidence": ["tests/test_eval.c:1"]}, {**good, "sign": ""}])
    assert any('"why" says' in e for e in shape) and any("needs one `cmd:" in e for e in shape)
    assert any('"sign" gives' in e for e in shape)
    # a flaky time: normalized, it passes; answered all: the baseline holds
    cs[3] = {**flaky, "normalize": [["[0-9]+", "N", "the clock's nanoseconds change at each run"]]}
    assert errors([good, slow]) == []
    base = read_json(keptbook.baseline_path(ws, SUITE))
    assert "clock" in base["cases"] and {e["id"]: e["left_out"]["kind"] for e in base["excluded"]} == {
        "net0": "needs", "net1": "needs", "slow": "fails_on_source"}


def test_a_case_that_did_not_run_is_no_answer(ws):
    """A `same` case whose command is not found exits 127 twice: the old rule kept "not found" as the answer."""
    root = str(ws.root)
    gone = {"id": "gone", "cmd": "no-such-program-here x", "check": "same", "files": ["tests/test_eval.c"]}
    to_baseline(ws, config([gone]))
    assert tak("kept", "baseline", "tests", "--ws", root) == 1
    base = read_json(keptbook.baseline_path(ws, SUITE))
    assert "gone" not in base["cases"] and base["excluded"][0]["state"] == "did_not_run"
    assert "did not run on the source (exit 127" in base["excluded"][0]["why"]


def test_out_of_tries_the_unanswered_are_left_out_and_said(ws):
    root = str(ws.root)
    to_baseline(ws, config([net(0)]))
    for _ in range(ws.config["max_attempts"]):
        ws.bump_attempt("tests", "kept.tests")
    assert tak("kept", "baseline", "tests", "--ws", root) == 0          # the suite runs without the case
    rc = ws.receipt("tests", "kept.tests.baseline")
    assert rc["left_out"] == {"unanswered": 1} and rc["cases"] == 9
    assert said(kept.exclusions(ws)) == ["- `tests/`: 1 unanswered (`net0`): not answered in the unit's tries"]


def test_case_files_are_files_of_the_source(ws):
    to_tests(ws)
    cfg = source_half(config([{"id": "x", "cmd": "true", "check": "exit", "files": ["tests/no_such_test.c"]}]))
    probs = kept.schema(ws, SUITE, cfg)
    assert len(probs) == 1 and probs[0].startswith("[kept.files] 1 ") and "`tests/no_such_test.c`" in probs[0]


def test_a_normalize_that_erases_the_output_makes_a_weak_case(ws):
    root = str(ws.root)
    cfg = config()
    cfg["cases"][1] = {**cfg["cases"][1], "normalize": [["(?s).*", "", "every byte changes at each run here"]]}
    to_tests(ws)
    write_config(ws, cfg)
    assert tak("verify", "kept", "kept.tests", "--ws", root) == 1
    errs = ws.receipt("tests", "kept.tests")["errors"]
    assert any(re.match(r"\[kept.normalize\] case calc0: weak: its `normalize` rules erase", e) for e in errs)


def test_a_test_the_runner_skipped_is_no_pass(ws):
    """Read skipped-case status from the configured runner output even when its exit code is zero."""
    root = str(ws.root)
    sk = {"id": "mb", "cmd": "echo 'SKIP mb.phpt reason: Required extension missing: mbstring'", "check": "exit",
          "files": ["tests/test_eval.c"]}
    to_baseline(ws, {**config([sk]), "skipped": "^SKIP "})
    assert tak("kept", "baseline", "tests", "--ws", root) == 1
    base = read_json(keptbook.baseline_path(ws, SUITE))
    assert "mb" not in base["cases"] and base["excluded"][0]["state"] == "skipped"
    assert "1 skipped `SKIP mb.phpt reason: Required extension missing: mbstring` (mb" in \
        ws.receipt("tests", "kept.tests.baseline")["errors"][0]
    assert '"skipped" does not compile' in kept.schema(ws, SUITE, {**source_half(config()), "skipped": "("})[0]
