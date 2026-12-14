"""The old code's copy (.tak/difftest/source_copy), its source check and its recorded answers have one writer at a
time: `tak lint` of a slow check runs nothing, a harness check holds the copy's lock, a corpus file is put in place
whole, a broken one is set aside, and a program gone from tak's copy is tak's to run again, not the case's."""

import fcntl
import gzip
import json
import os
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest
from testing.test_corpus import LOSSY, SPEC, setup

from tak.cli import main
from tak.core.util import TakError, read_json
from tak.phases import table
from tak.phases.common.record import Check
from tak.run import trust
from tak.testing.diff import corpus, difftest
from tak.testing.diff.harnesscheck import verify_harness

ROOT = Path(__file__).resolve().parents[2]


def _times(d: Path) -> dict[str, int]:
    return {str(p): p.stat().st_mtime_ns for p in d.rglob("*") if p.is_file()}


def _lint(ws, capsys, *args) -> dict:
    capsys.readouterr()
    assert main(["lint", *args, "--ws", str(ws.root)]) == 0
    return json.loads(capsys.readouterr().out)


def _answers(ws, eid: str) -> list[str]:
    with gzip.open(corpus.outputs_path(ws, eid), "rt", encoding="ascii") as f:
        return sorted(f)


# ---------------------------------------------------------------- tak lint
def test_lint_of_the_harness_runs_nothing_and_gives_the_last_verify_s_advice(ws, capsys):
    setup(ws, corpus_cfg=SPEC)
    out = _lint(ws, capsys, "harness")
    assert out["lint"] == [] and "tak verify harness" in out["note"] and "from" not in out   # never checked yet
    assert not (difftest.dt_dir(ws) / "source_copy").exists()
    assert verify_harness(ws)["ok"]
    rc = ws.receipt("tests", "difftest.harness")
    before, book = _times(ws.tak), len(trust.lines(ws))
    out = _lint(ws, capsys, "harness")
    assert out["from"] == rc["at"] and out["ok"] is True and out["lint"] == []
    assert _times(ws.tak) == before and len(trust.lines(ws)) == book     # not a file written, nor a line


def test_lint_of_a_fast_check_runs_its_settle_form_never_the_agent_s_own(ws, capsys, monkeypatch):
    ran = []
    row = Check("x", lambda w, ph, u: ran.append("check") or {"ok": True, "lint": []},
                own=lambda w, ph, u: ran.append("own") or {"ok": True})
    monkeypatch.setattr(table, "by_cli", lambda w, k, i, e: (row, "tests", "u"))
    assert _lint(ws, capsys, "tests", "u")["note"] == "no advice"
    assert ran == ["check"]


# ---------------------------------------------------------------- the lock
HOLD = ("import sys, time\nfrom pathlib import Path\nfrom tak.run.ws import Workspace\n"
        "w = Workspace(Path(sys.argv[1]))\n"
        "with w.lock('x', shared=sys.argv[2] == 'shared'):\n    print('in', flush=True)\n    time.sleep(1.5)\n")


def _holder(ws, mode: str) -> subprocess.Popen:
    p = subprocess.Popen([sys.executable, "-c", HOLD, str(ws.root), mode], stdout=subprocess.PIPE, text=True,
                         cwd=ROOT, env={**os.environ, "PYTHONPATH": str(ROOT)})
    assert p.stdout.readline().strip() == "in"
    return p


def test_the_lock_is_taken_again_by_its_thread_and_never_turned_from_shared_to_exclusive(ws):
    with ws.lock("x"), ws.lock("x"), ws.lock("x", shared=True):
        pass
    with ws.lock("x", shared=True), pytest.raises(TakError, match="held shared"), ws.lock("x"):
        pass
    with ws.lock("x"):                     # released whole after all that
        pass


def test_a_command_waits_for_the_lock_and_says_who_holds_it(ws, capsys):
    p = _holder(ws, "exclusive")
    t0 = time.monotonic()
    with ws.lock("x"):
        waited = time.monotonic() - t0
    p.wait()
    assert waited > 0.5 and "waiting for the x lock" in capsys.readouterr().err


def test_the_run_log_keeps_each_long_wait_and_hold_of_a_lock_and_no_short_one(ws):
    log = ws.tak / "runlog" / "locks.jsonl"
    with ws.lock("x"):                     # milliseconds: no line
        pass
    assert not log.exists()
    p = _holder(ws, "exclusive")
    with ws.lock("x"):
        pass
    p.wait()
    lines = [json.loads(x) for x in log.read_text().splitlines()]
    assert len(lines) == 2 and {x["lock"] for x in lines} == {"x"}
    held = next(x for x in lines if x["held"] > 1.0)        # the holder: in at once, 1.5 s inside
    waited = next(x for x in lines if x is not held)        # this command: waited for it, held it for nothing
    assert held["wait"] < 0.5 and waited["wait"] > 0.5 and waited["held"] < 0.5


def test_readers_share_the_lock(ws, capsys):
    p = _holder(ws, "shared")
    t0 = time.monotonic()
    with ws.lock("x", shared=True):
        waited = time.monotonic() - t0
    p.wait()
    assert waited < 1.0 and "waiting" not in capsys.readouterr().err


# ---------------------------------------------------------------- the build lock: asked for in turn, and its places
# argv: the workspace, shared|exclusive|place, seconds inside; prints "in <time>" once inside
HOLD_BUILD = ("import sys, time\nfrom pathlib import Path\nfrom tak.run.ws import Workspace\n"
              "w = Workspace(Path(sys.argv[1]))\n"
              "cm = w.place('build', 1) if sys.argv[2] == 'place' else w.lock('build', shared=sys.argv[2] == 'shared')\n"
              "with cm:\n    print('in', time.time(), flush=True)\n    time.sleep(float(sys.argv[3]))\n")


def _build(ws, mode: str, seconds: float) -> subprocess.Popen:
    return subprocess.Popen([sys.executable, "-c", HOLD_BUILD, str(ws.root), mode, str(seconds)],
                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, cwd=ROOT,
                            env={**os.environ, "PYTHONPATH": str(ROOT)})


def _in(p: subprocess.Popen) -> float:
    word, at = p.stdout.readline().split()
    assert word == "in"
    return float(at)


def _held(f: Path) -> bool:
    """Another process holds a lock on `f` (asked without waiting)."""
    with open(f, "a") as fh:
        try:
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return True
        fcntl.flock(fh, fcntl.LOCK_UN)
        return False


def test_a_writer_that_waits_for_the_build_lock_goes_before_the_readers_that_come_after_it(ws):
    """Lists of the target's tests hold the build lock shared, one after the other without a gap: flock alone lets
    each new reader in, and a build that waits would wait for ever."""
    r1 = _build(ws, "shared", 1.5)
    _in(r1)
    w = _build(ws, "exclusive", 0.3)
    gate = ws.tak / "locks" / "build.gate"
    end = time.monotonic() + 10
    while not (gate.exists() and _held(gate)):          # the writer is at the gate, waiting for the reader
        assert time.monotonic() < end
        time.sleep(0.02)
    with ws.lock("build", shared=True):                 # a reader that comes after the writer
        r2 = time.time()
    assert _in(w) < r2                                  # without the gate it is in at once, beside the first reader
    assert [r1.wait(), w.wait()] == [0, 0]


def test_only_the_build_lock_has_a_gate(ws):
    with ws.lock("x"), ws.lock("build"):
        pass
    assert sorted(f.name for f in (ws.tak / "locks").glob("*.gate")) == ["build.gate"]
    with ws.lock("build", shared=True):
        assert ws.holding("build") and not ws.holding("x")
    assert not ws.holding("build")


def test_the_places_of_a_lock_hold_k_commands_each_with_a_number_of_its_own(ws):
    inside, seen, most, guard = set(), [], [0], threading.Lock()

    def one() -> None:
        with ws.place("build", 2) as n:
            with guard:
                assert n not in inside
                inside.add(n)
                seen.append(n)
                most[0] = max(most[0], len(inside))
            time.sleep(0.15)
            with guard:
                inside.discard(n)

    ts = [threading.Thread(target=one) for _ in range(6)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert len(seen) == 6 and set(seen) == {1, 2} and most[0] == 2
    assert sorted(f.name for f in (ws.tak / "locks").glob("build.place*")) == [
        "build.place.gate", "build.place1.lock", "build.place2.lock"]


def test_a_command_that_waits_for_a_place_gets_it_before_one_that_asks_again(ws):
    """An agent lists its tests, then checks them at once: the second command must not take the place back from
    under a command that has been waiting (it looks for a free place only now and then)."""
    order, guard = [], threading.Lock()

    def first() -> None:
        for word in ("a1", "a2"):               # the second ask comes the moment the first place is let go
            with ws.place("build", 1):
                with guard:
                    order.append(word)
                time.sleep(0.5)

    def waiter() -> None:
        time.sleep(0.2)                         # asks while a1 is inside
        with ws.place("build", 1), guard:
            order.append("b")

    ts = [threading.Thread(target=first), threading.Thread(target=waiter)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert order == ["a1", "b", "a2"]


def test_a_command_waits_for_a_place_says_so_and_the_run_log_keeps_it(ws, capsys):
    p = _build(ws, "place", 1.5)
    _in(p)
    t0 = time.monotonic()
    with ws.place("build", 1) as n:
        waited = time.monotonic() - t0
    assert p.wait() == 0
    assert n == 1 and waited > 0.5 and "waiting for the build lock" in capsys.readouterr().err
    lines = [json.loads(x) for x in (ws.tak / "runlog" / "locks.jsonl").read_text().splitlines()]
    assert [x["lock"] for x in lines] == ["build.place", "build.place"]
    assert max(x["held"] for x in lines) > 1.0 and max(x["wait"] for x in lines) > 0.5


def test_a_killed_command_gives_its_place_back(ws):
    p = _build(ws, "place", 60)
    _in(p)
    p.send_signal(signal.SIGKILL)
    p.wait()
    t0 = time.monotonic()
    with ws.place("build", 1) as n:
        assert n == 1 and time.monotonic() - t0 < 1.0


def test_two_harness_checks_at_once_give_what_one_gives(ws):
    setup(ws, corpus_cfg=SPEC)
    cmd = [sys.executable, "-m", "tak", "verify", "harness", "--ws", str(ws.root)]
    env = {**os.environ, "PYTHONPATH": str(ROOT)}
    ps = [subprocess.Popen(cmd, cwd=ROOT, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE) for _ in range(2)]
    assert [p.wait(timeout=600) for p in ps] == [0, 0]
    got = _answers(ws, "samples")
    cases = read_json(difftest.check_path(ws))["cases"]
    corpus.expected_path(ws).unlink()
    difftest.check_path(ws).unlink()
    difftest.forget_kept(ws)                                             # nothing kept: every run is made again
    r = verify_harness(ws)                                               # once more, alone
    assert r["ok"] and r["did"]["cases"]["kept"] == 0 and r["did"]["corpus"]["kept"] == 0
    assert _answers(ws, "samples") == got and read_json(difftest.check_path(ws))["cases"] == cases
    assert not list(corpus.corpus_dir(ws).rglob("*.tmp"))


# ---------------------------------------------------------------- a broken answers file
def test_a_broken_answers_file_is_set_aside_and_recorded_again_without_crashing_the_round(ws):
    setup(ws, new=LOSSY, corpus_cfg=SPEC)
    assert verify_harness(ws)["ok"]
    p = corpus.outputs_path(ws, "samples")
    other = gzip.compress(b"".join(json.dumps({"id": f"z{i}", "out": {"stdout": "y" * 50}}).encode() + b"\n"
                                   for i in range(400)))
    p.write_bytes(gzip.compress(b'{"id": "z", "out": {}}\n') + other[len(other) // 2:])   # two writers' bytes
    data = difftest.run_cases(ws, 0)
    kinds = {k for g in data["corpus"]["groups"] for k in g["kinds"]}
    assert "the old answer is not kept (record the corpus again)" in kinds
    assert not p.exists() and p.with_name(p.name + ".unreadable").exists()
    assert [x for x in trust.lines(ws) if x.get("kind") == "testfix.corpus_unreadable"]
    r = verify_harness(ws)                         # recorded again: the file is made from the kept raw answers
    assert r["ok"] and p.exists() and _answers(ws, "samples")
    planned = read_json(corpus.expected_path(ws))["planned"]
    assert r["did"]["corpus"] == {"run": 0, "kept": planned, "cut": 0}


# ---------------------------------------------------------------- a program gone from tak's copy
def _losing(monkeypatch, times: int):
    """exec_case that deletes the old program from tak's copy after its 3rd run, `times` times in all."""
    real, n, lost = difftest.exec_case, [0], [0]

    def run(prog, case, *a, **k):
        out = real(prog, case, *a, **k)
        n[0] += 1
        if n[0] >= 3 and lost[0] < times and "source_copy" in str(prog):
            Path(prog).unlink(missing_ok=True)
            lost[0] += 1
        return out
    monkeypatch.setattr(difftest, "exec_case", run)


def test_a_program_gone_from_tak_s_copy_once_is_checked_again_on_a_new_copy(ws, monkeypatch):
    setup(ws, corpus_cfg=[], corpus_none_reason="cases only here")
    _losing(monkeypatch, 1)
    r = verify_harness(ws)
    assert r["ok"], r["errors"]
    assert not difftest.left_out(ws)


def test_a_program_gone_every_time_fails_the_check_by_name_and_leaves_no_case_out(ws, monkeypatch):
    setup(ws, corpus_cfg=[], corpus_none_reason="cases only here")
    _losing(monkeypatch, 99)
    r = verify_harness(ws)
    assert not r["ok"] and [c["check"] for c in r["checks"]] == ["diff.copy_gone"]
    assert not difftest.check_path(ws).exists() and not difftest.rows_path(ws).exists()
    assert not difftest.left_out(ws)
