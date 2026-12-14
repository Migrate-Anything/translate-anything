"""The whole output of what tak ran is kept (tak/core/logs.py); records keep its head and tail and say where the rest
is; `tak show` prints it, numbered."""

import json
import subprocess

from tak.cli import main
from tak.core import logs

FIRST = "FAILED: the first cause, at the top of the output"


def _long_build() -> str:
    """A build whose first error is on line 10, followed by 5000 lines (cc and make print it so: the cause first,
    then each file that fails because of it). No line has the word error: no diagnostic is read from it."""
    lines = [f"compiling unit {i}" for i in range(1, 10)] + [FIRST]
    lines += [f"  follow-up {i}: cannot go on" for i in range(5000)]
    return "\n".join(lines) + "\n"


def _shown(capsys, *args) -> str:
    capsys.readouterr()
    assert main(["show", *args]) == 0
    return capsys.readouterr().out


def test_a_long_build_keeps_its_first_error_and_tak_show_prints_it(ws, monkeypatch, capsys):
    """Preserve complete build output and expose its head and tail in the record."""
    from tak.testing.target import targetbuild
    (ws.target / "Cargo.toml").write_text("[package]\nname = \"calc\"\n")
    out = _long_build()
    monkeypatch.setattr(targetbuild, "run", lambda *a, **k: subprocess.CompletedProcess(a[0], 1, out, ""))
    b = targetbuild.build(ws)
    assert not b["ok"] and FIRST in b["raw_tail"] and "follow-up 4999" in b["raw_tail"]
    assert len(b["raw_tail"]) <= 4000 and f"tak show {b['log']} --ws {ws.root}" in b["raw_tail"]
    root = str(ws.root)
    got = _shown(capsys, "build:all", "--ws", root)
    assert "cmd:" + b["log"] in got.splitlines()[0] and got.splitlines()[1].endswith("| $ " + str(b["cmd"]))
    n = next(int(x.split("|")[0]) for x in got.splitlines()[1:] if x.endswith(FIRST))    # after the 4 header lines
    assert n == 14
    assert _shown(capsys, b["log"], "--lines", "13-15", "--ws", root).splitlines()[1:] == [
        "    13| compiling unit 9", f"    14| {FIRST}", "    15|   follow-up 0: cannot go on"]
    g = _shown(capsys, "build:all", "--grep", "the first cause", "--context", "0", "--ws", root)
    assert g.splitlines()[1:] == [f"    14| {FIRST}"]
    assert _shown(capsys, "build:all", "--tail", "1", "--ws", root).splitlines()[1:] == [
        "  5016| --- stderr ---"]
    listed = json.loads(_shown(capsys, "build:all", "--list", "--ws", root))
    assert [e["id"] for e in listed] == [b["log"]] and listed[0]["exit"] == 1
    assert main(["show", "tests:build", "--ws", root]) == 2          # nothing saved for it: said so


def _nextest(name: str, ok: bool, stdout: str) -> str:
    return "\n".join(json.dumps(o) for o in [
        {"type": "suite", "event": "started", "test_count": 1},
        {"type": "test", "event": "started", "name": f"calc::eval_tests${name}"},
        {"type": "test", "event": "ok" if ok else "failed", "name": f"calc::eval_tests${name}", "stdout": stdout},
        {"type": "suite", "event": "ok" if ok else "failed"}]) + "\n"


def test_a_failing_tests_whole_output_is_kept_for_its_fixer(ws, monkeypatch, capsys):
    """A failing test's output was cut to its last 3000 characters by the parser; the panic message at its top was
    lost. Now the round's results and the fixer's failure keep head and tail, and `tak show test:...` the whole."""
    from tak.testing.translated import tests
    body = "thread panicked at the first cause: left 1, right 2\n" + "".join(f"trace {i}\n" for i in range(10000))
    monkeypatch.setattr(tests, "no_tests_why", lambda w: None)
    monkeypatch.setattr(tests, "run", lambda *a, **k: subprocess.CompletedProcess(a[0], 100, _nextest("t_one", False,
                                                                                                       body), ""))
    data = tests.run_tests(ws, 0)
    (t,) = data["tests"]
    assert t["status"] == "fail" and "first cause" in t["stdout"] and "trace 9999" in t["stdout"]
    assert len(t["stdout"]) <= tests.OUT_KEPT and "tak show" in t["stdout"]
    (f,) = tests.failures(ws, 0)
    assert "first cause" in f["detail"]
    got = _shown(capsys, f["key"], "--grep", "trace 5000$", "--context", "0", "--ws", str(ws.root))
    assert "| trace 5000" in got
    assert "trace 9999" in _shown(capsys, "tests:run", "--round", "0", "--ws", str(ws.root))     # the round's run


def test_a_test_build_that_fails_keeps_its_head_and_is_shown_by_its_key(ws, monkeypatch, capsys):
    from tak.testing.translated import tests
    out = _long_build()
    monkeypatch.setattr(tests, "no_tests_why", lambda w: None)
    monkeypatch.setattr(tests, "run", lambda *a, **k: subprocess.CompletedProcess(a[0], 101, "", out))
    data = tests.run_tests(ws, 0)
    assert FIRST in data["build_error"] and len(data["build_error"]) <= 6000
    (f,) = tests.failures(ws, 0)
    assert f["key"] == "tests:build" and FIRST in f["detail"]
    assert f"| {FIRST}" in _shown(capsys, "tests:build", "--lines", "1-20", "--ws", str(ws.root))


def test_a_kept_case_with_a_long_output_keeps_both_whole(ws, monkeypatch, capsys):
    """A failing kept-suite case kept the last 1500 characters of each output; now head and tail, and the whole
    expected and actual outputs under the failure's key."""
    from tak.testing import answers, kept, kepttarget
    exp = "same start\n" + "".join(f"line {i}\n" for i in range(400)) + "the old end\n"
    act = "same start\n" + "".join(f"line {i}\n" for i in range(400)) + "the new end\n"
    monkeypatch.setattr(kept, "cases", lambda cfg, copy: [{"id": "c1", "check": "same", "cmd": "./t c1"}])
    monkeypatch.setattr(kept, "run_all", lambda *a, **k: [{"c1": {"stdout": act, "exit_code": 0, "stderr": ""}}])
    data = {"total": 0, "passed": 0, "failures": [], "build_errors": [], "suites": {}}
    base = {"c1": {"check": "same", "cmd": "./t c1", "files": [], "stdout": exp, "exit_code": 0}}
    kepttarget.run_on(ws, ws.target, {}, base, data, "suite", log={"round": 2})
    (f,) = data["failures"]
    assert "the old end" in f["expected"]["stdout"] and "tak show" in f["expected"]["stdout"]
    assert len(f["actual"]["stdout"]) <= answers.CASE_KEPT
    whole = _shown(capsys, "kept:suite:c1", "--ws", str(ws.root))
    assert "line 399" in whole and "the new end" in whole and "--- expected stdout ---" in whole


def test_logs_stay_under_the_cap_and_big_ones_are_compressed(ws, monkeypatch, capsys):
    monkeypatch.setattr(logs, "GZIP_AT", 100)
    rec = logs.save(ws, "x", "x:big", text="a line\n" * 200)
    assert rec["log"].endswith(".log.gz") and "a line" in _shown(capsys, "x:big", "--ws", str(ws.root))
    (e,) = logs.find(ws, "x:big")
    assert logs.intact(e)
    monkeypatch.setenv("TAK_LOG_CAP_MB", "0.001")                  # about 1 KB, already used
    text = "b line\n" * 1000
    cut = logs.keep(ws, "x", "x:over", text, 300)
    assert logs.find(ws, "x:over") == [] and "not kept" in cut and "TAK_LOG_CAP_MB" in cut and len(cut) <= 300


def test_an_excerpt_cut_again_still_says_where_the_whole_is():
    """A record's excerpt is cut again when it is shown (a verify message, the ledger): the pointer stays."""
    text = "\n".join(f"row {i}" for i in range(2000))
    first = logs.excerpt(text, 4000, {"id": "tests/0/x-1"})
    again = logs.excerpt(first, 1500)
    assert again.count("tak show tests/0/x-1") == 1 and "row 0" in again and "row 1999" in again
    assert len(again) <= 1500 and logs.excerpt("short", 10) == "short"


def test_agents_cannot_write_the_logs(tmp_path):
    import sys

    from conftest import ROOT
    reg = tmp_path / "reg.json"
    w = tmp_path / "out"
    (w / ".tak").mkdir(parents=True)
    (w / ".tak" / "state.json").write_text(json.dumps({"phase": "testfix", "source_lang": "c", "target_lang": "rust"}))
    reg.write_text(json.dumps({str(w): str(tmp_path / "src")}))
    payload = {"tool_name": "Write", "tool_input": {"file_path": str(w / ".tak" / "logs" / "build" / "-" / "a.log")},
               "cwd": str(tmp_path)}
    r = subprocess.run([sys.executable, str(ROOT / "hooks" / "guard.py")], input=json.dumps(payload),
                       capture_output=True, text=True,
                       env={"TAK_REGISTRY": str(reg), "CLAUDE_PLUGIN_ROOT": str(ROOT), "PATH": "/usr/bin:/bin"}, check=False)
    assert json.loads(r.stdout)["hookSpecificOutput"]["permissionDecision"] == "deny"
