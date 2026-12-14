"""Lists of the target's tests side by side (tak/testing/translated/testmap.py `beside`): a list command that names $TAK_SLOT
runs beside others in a place of its own with the build lock shared, and alone when that call did not end with exit
0; a command that does not name it runs alone behind the build lock, as every list did before."""

import dataclasses
import json
import sys
import threading

import pytest

from tak.testing.translated import testmap

# A list command for the tests: it writes "<slot or ->" lines to calls.log at its start and its end, naps, and
# prints one test of tests/a.rs. With a file REFUSE in the target a call that has a slot exits 75 (as a build step
# that will not build beside others); with BROKEN it says tests/a.rs did not load, exit 0.
LISTER = r"""import os, pathlib, sys, time
slot = os.environ.get("TAK_SLOT", "") or "-"
def say(word):
    with open("calls.log", "a") as f:
        f.write(f"{word} {slot} {time.time()}\n")
say("start")
if slot != "-" and pathlib.Path("REFUSE").exists():
    say("end")
    sys.exit(75)
time.sleep(float(os.environ.get("NAP", "0")))
case = '<testsuite name="tests/a.rs" tests="1"><testcase name="t_a" file="tests/a.rs" classname="tests/a.rs"/></testsuite>'
if pathlib.Path("BROKEN").exists():
    case = '<testcase name="tests/a.rs" file="tests/a.rs"><failure message="no">tests/a.rs:1: error</failure></testcase>'
say("end")
print(f"<testsuites>{case}</testsuites>")
"""


@pytest.fixture
def lws(ws, monkeypatch):
    """The fake workspace with a list command of the test's own: `use(cmd_tail)` sets what follows the script."""
    script = ws.root / "lister.py"
    script.write_text(LISTER)
    (ws.target / "tests").mkdir(parents=True, exist_ok=True)
    (ws.target / "tests" / "a.rs").write_text("#[test]\nfn t_a() {}\n")
    monkeypatch.delenv("TAK_LIST_JOBS", raising=False)

    def use(tail: str, targets: str = "") -> None:
        prof = ws.profile
        tl = {"cmd": f"{sys.executable} {script} {tail}", "targets": targets, "parser": "junit_list"}
        new = dataclasses.replace(prof, target=dataclasses.replace(prof.target, test_list=tl))
        monkeypatch.setattr(type(ws), "profile", property(lambda self: new))

    ws.use = use
    return ws


SLOTTED = "{scope} --out .tak-test/list.${TAK_SLOT:-0}"


def _calls(ws) -> list[tuple[str, str, float]]:
    p = ws.target / "calls.log"
    return [(w, s, float(t)) for w, s, t in (x.split() for x in p.read_text().splitlines())] if p.exists() else []


def _locks(ws) -> list[dict]:
    p = ws.tak / "runlog" / "locks.jsonl"
    return [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []


def _together(ws, n: int) -> list[dict]:
    out, guard = [], threading.Lock()

    def one() -> None:
        r = testmap.listed(ws, ["tests/a.rs"])
        with guard:
            out.append(r)

    ts = [threading.Thread(target=one) for _ in range(n)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    return out


def _most_at_once(calls) -> int:
    most = now = 0
    for w, _, _ in sorted(calls, key=lambda c: (c[2], c[0] == "start")):
        now += 1 if w == "start" else -1
        most = max(most, now)
    return most


def test_a_list_command_that_does_not_name_the_slot_runs_alone_as_before(lws, monkeypatch):
    monkeypatch.setenv("TAK_LIST_JOBS", "3")
    monkeypatch.setenv("NAP", "0.3")
    monkeypatch.setenv("TAK_SLOT", "9")                 # a slot left in the shell tak was started in: not passed on
    lws.use("{scope}")
    got = _together(lws, 3)
    assert all(r["ok"] and [t["name"] for t in r["tests"]] == ["t_a"] for r in got)
    calls = _calls(lws)
    assert {s for _, s, _ in calls} == {"-"} and _most_at_once(calls) == 1
    assert not list((lws.tak / "locks").glob("build.place*"))
    assert {x["lock"] for x in _locks(lws)} <= {"build"} and not any(x["shared"] for x in _locks(lws))


def test_lists_that_name_the_slot_run_side_by_side_each_in_a_place_of_its_own(lws, monkeypatch):
    monkeypatch.setenv("TAK_LIST_JOBS", "3")
    monkeypatch.setenv("NAP", "1.2")
    lws.use(SLOTTED)
    got = _together(lws, 3)
    assert all(r["ok"] and [t["name"] for t in r["tests"]] == ["t_a"] for r in got)
    calls = _calls(lws)
    assert sorted(s for w, s, _ in calls if w == "start") == ["1", "2", "3"] and _most_at_once(calls) == 3
    held = [x for x in _locks(lws) if x["lock"] == "build"]
    assert len(held) == 3 and all(x["shared"] for x in held)


def test_no_more_lists_at_once_than_places(lws, monkeypatch):
    monkeypatch.setenv("TAK_LIST_JOBS", "2")
    monkeypatch.setenv("NAP", "0.4")
    lws.use(SLOTTED)
    assert all(r["ok"] for r in _together(lws, 5))
    calls = _calls(lws)
    assert {s for _, s, _ in calls} == {"1", "2"} and _most_at_once(calls) == 2


def test_a_call_that_will_not_build_beside_others_is_run_again_alone_and_only_that_run_is_told(lws, monkeypatch):
    monkeypatch.setenv("TAK_LIST_JOBS", "3")
    lws.use(SLOTTED)
    (lws.target / "REFUSE").write_text("")
    r = testmap.listed(lws, ["tests/a.rs"])
    assert r["ok"] and [t["name"] for t in r["tests"]] == ["t_a"] and "error" not in r
    assert [s for w, s, _ in _calls(lws) if w == "start"][-1] == "-" and len(_calls(lws)) == 4      # a slot, then alone
    assert not list((lws.tak / "logs").rglob("tests_list*"))            # the refused try left no failure log


def test_a_call_beside_others_that_ends_with_exit_0_is_taken_even_when_a_file_did_not_load(lws, monkeypatch):
    monkeypatch.setenv("TAK_LIST_JOBS", "3")
    lws.use(SLOTTED)
    (lws.target / "BROKEN").write_text("")
    r = testmap.listed(lws, ["tests/a.rs"])
    assert r["ok"] and list(r["failed_files"]) == ["tests/a.rs"] and r["tests"] == []
    assert [s for w, s, _ in _calls(lws) if w == "start"] != ["-"] and len(_calls(lws)) == 2       # one run, beside


def test_a_list_asked_inside_the_build_lock_runs_alone_and_does_not_wait_on_itself(lws, monkeypatch):
    monkeypatch.setenv("TAK_LIST_JOBS", "3")
    lws.use(SLOTTED)
    with lws.lock("build"):
        assert testmap.listed(lws, ["tests/a.rs"])["ok"]
    assert [s for w, s, _ in _calls(lws) if w == "start"] == ["-"]


def test_one_list_job_or_a_second_command_keeps_every_list_alone(lws, monkeypatch):
    monkeypatch.setenv("TAK_LIST_JOBS", "1")
    lws.use(SLOTTED)
    assert testmap.listed(lws, ["tests/a.rs"])["ok"]
    monkeypatch.setenv("TAK_LIST_JOBS", "3")
    lws.use(SLOTTED, targets="true")                    # a list with a build of its own before the command
    assert testmap.listed(lws, ["tests/a.rs"])["ok"]
    assert [s for w, s, _ in _calls(lws) if w == "start"] == ["-", "-"]


def test_the_number_of_lists_at_once_is_the_env_then_the_config_then_by_the_cpus(lws, monkeypatch):
    import os
    monkeypatch.setattr(os, "sched_getaffinity", lambda pid: set(range(12)))
    assert testmap.list_jobs(lws) == 3
    monkeypatch.setattr(os, "sched_getaffinity", lambda pid: set(range(3)))
    assert testmap.list_jobs(lws) == 1                  # no CPU to spare: one at a time, as before
    monkeypatch.setattr(os, "sched_getaffinity", lambda pid: set(range(64)))
    assert testmap.list_jobs(lws) == 4
    monkeypatch.setenv("TAK_LIST_JOBS", "2")
    assert testmap.list_jobs(lws) == 2
    assert testmap.names_slot("x --out a.$TAK_SLOT") and testmap.names_slot("x ${TAK_SLOT:-0}")
    assert not testmap.names_slot("x $TAK_SLOTS") and not testmap.names_slot("x {scope}")
