"""a unit is done when its files build and the tests it declares pass. A stub marker, a name the
profile does not see defined, an empty body are advice (the code-reviewer reads it, REPORT.md counts it); what the
profile gives no way to look for is said, not passed over."""

import dataclasses
import json

from helpers.acceptance import plan_calc
from helpers.flow import FILES, tak, write

from tak.cli.report.status import status
from tak.core.util import read_json, run, write_json
from tak.phases.build import verify
from tak.phases.build.verify import code_advice, verify_implement
from tak.run import trust
from tak.source import moduletree


def implemented(ws):
    plan_calc(ws)
    for n, fs in FILES.items():
        for f in fs:
            write(ws, f, f"// {n}\npub fn run() {{}}\n")
    return str(ws.root)


def test_a_stub_in_a_helper_is_advice_not_a_failure(ws):
    root = implemented(ws)
    write(ws, FILES["Lexer"][0], "pub fn lex() -> u32 { helper() }\nfn helper() -> u32 { todo!() }\n")
    assert tak("verify", "implement", "Lexer", "--ws", root) == 0
    rc = ws.receipt("implement", "Lexer")
    assert rc["ok"] and rc["errors"] == [] and [x["check"] for x in rc["lint"]] == ["stub"]
    assert [(x["unit"], x["action"], x["checks"]) for x in trust.lines(ws)] == [("Lexer", "lint", ["stub"])]
    assert "stub marker 'todo!('" in code_advice(ws)["Lexer"][0]
    # the code-reviewer of the unit reads it (the review is off in this fixture: its brief is built anyway)
    from tak.phases.build.brief_implement import _advice_note
    from tak.units.plan import build_units
    u = next(x for x in build_units(ws, moduletree.tree(ws)) if x.id == "Lexer")
    assert "### tak's advice on this unit's code" in _advice_note(ws, u) and "todo!(" in _advice_note(ws, u)


def test_status_scans_the_advice_only_when_asked(ws, monkeypatch, capsys):
    """Read expensive code advice only for tak status --advice and REPORT.md."""
    from tak.cli.report import reportmd
    root = implemented(ws)
    write(ws, FILES["Lexer"][0], "pub fn lex() { todo!() }\n")
    s = status(ws)
    assert "advice" not in s and "units_error" not in s and s["units"]
    assert "Lexer" in status(ws, advice=True)["advice"]
    assert tak("status", "--text", "--advice", "--ws", root) == 0 and "have advice" in capsys.readouterr().out
    assert "todo!(" in reportmd.write_report(ws)                     # REPORT.md scans it itself
    monkeypatch.setattr(verify, "code_advice", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("never")))
    assert "advice" not in status(ws)                      # not called at all
    reportmd.write_report(ws)                                       # a scan that fails leaves the section empty


def test_report_says_what_the_profile_cannot_look_for(ws, monkeypatch):
    from tak.cli.report.reportmd import advice_section
    implemented(ws)
    sec = "\n".join(advice_section(ws, code_advice(ws)))
    assert "No stub marker to look for" not in sec and "Definitions not read" not in sec
    prof = ws.profile
    bare = dataclasses.replace(prof, target=dataclasses.replace(prof.target, stub_markers=[], symbols={},
                                                                 syntax={}))
    monkeypatch.setattr(type(ws), "profile", property(lambda self: bare))
    write(ws, FILES["Lexer"][0], "pub fn lex() { todo!() }\n")
    adv = code_advice(ws)
    assert adv == {}                                    # nothing to look with: no advice, and REPORT.md says why
    sec = "\n".join(advice_section(ws, adv))
    assert "No stub marker to look for: the rust profile has no `stub_markers`." in sec
    assert "Definitions not read: the rust profile has no way to read where a name is defined" in sec


def test_declared_tests_must_run_and_pass(ws):
    root = implemented(ws)
    write(ws, ".fake_tests.json", json.dumps({"test_lex": True, "test_lex_bad": False}))
    from tak.testing.translated.testcmd import parse_results, test_command, test_env
    prof = ws.profile.target
    r = run(test_command(prof, ws.profile.target_dir, ""), cwd=ws.target, shell=True, env=test_env(prof))
    got = {t["name"]: t["path"] for t in parse_results(prof, r.stdout, ws.target, r.stderr)["tests"]}
    good = next(k for k in got if k.endswith("test_lex"))
    bad = next(k for k in got if k.endswith("test_lex_bad"))
    # the implementer's own list: a passing test is done, a failing one or one that does not run is not
    write_json(verify.tests_path(ws, "Lexer"), [{"path": got[good], "name": good}])
    assert tak("verify", "implement", "Lexer", "--ws", root) == 0
    write_json(verify.tests_path(ws, "Lexer"), [{"path": got[good], "name": good}, {"path": got[bad], "name": bad}])
    assert tak("verify", "implement", "Lexer", "--ws", root) == 1
    (e,) = ws.receipt("implement", "Lexer")["errors"]
    assert e.startswith("[implement.tests] declared test") and "failed" in e
    write_json(verify.tests_path(ws, "Lexer"), [{"path": got[good], "name": "no_such_test"}])
    assert tak("verify", "implement", "Lexer", "--ws", root) == 1
    assert "did not run" in ws.receipt("implement", "Lexer")["errors"][0]
    write_json(verify.tests_path(ws, "Lexer"), [{"name": good}])            # protocol: the shape tak reads
    assert tak("verify", "implement", "Lexer", "--ws", root) == 1
    assert '"tests" must be a list of {"path", "name"}' in ws.receipt("implement", "Lexer")["errors"][0]
    # the plan's tests: the same check
    verify.tests_path(ws, "Lexer").unlink()
    sc = read_json(ws.plan_json("Lexer"))
    write_json(ws.plan_json("Lexer"), {**sc, "tests": [{"path": got[bad], "name": bad}]})
    assert tak("verify", "plan", "Lexer", "--ws", root) == 0
    assert tak("verify", "implement", "Lexer", "--ws", root) == 1
    write_json(ws.plan_json("Lexer"), {**sc, "tests": [{"name": bad}]})
    assert tak("verify", "plan", "Lexer", "--ws", root) == 1
    assert "[plan.units_shape]" in ws.receipt("plan", "Lexer")["errors"][0]


LEX = FILES["Lexer"][0]
BIN = "calc/eval_tests"                     # how the fake runner's reader names every test: a binary, not a file


def _by_file(ws, monkeypatch, spec: dict, listing: list[tuple], filtered: bool = False) -> list[str]:
    """A unit whose declared tests are given by file while the reader names them by binary and full name: the fake
    runner's results (`spec`: {full name: passes}), the runner's list (`listing`: (path, name, file, ignored?)),
    and, `filtered`, a name filter the fake honours. Returns the test commands run."""
    import shlex

    from tak.core import util
    from tak.testing.translated import testmap
    implemented(ws)
    write(ws, ".fake_tests.json", json.dumps(spec))
    monkeypatch.setattr(testmap, "runner_checked", lambda _ws: True)
    monkeypatch.setattr(testmap, "listed", lambda _ws, files, unit=None: {
        "ok": True, "failed_files": {},
        "tests": [{"path": p, "name": n, "file": f, "ignored": bool(i and i[0])} for p, n, f, *i in listing
                  if f in files]})
    ran, real = [], util.run

    def run(cmd, **kw):
        r = real(cmd, **kw)
        if "faketest.py" not in cmd or "--list" in cmd:
            return r
        ran.append(cmd)
        if filtered and "--only" in cmd:            # the filter: only the tests it names print
            only = shlex.split(cmd.split("--only", 1)[1])[0].split(",")
            r.stdout = "\n".join(ln for ln in r.stdout.splitlines()
                                 if '"type": "test"' not in ln or json.loads(ln)["name"].split("$")[1] in only)
        return r

    monkeypatch.setattr(util, "run", run)
    if filtered:
        prof = ws.profile
        f = dataclasses.replace(prof, target=dataclasses.replace(
            prof.target, test_filter={"one": "{name}", "join": ",", "arg": "--only {qexpr}"}))
        monkeypatch.setattr(type(ws), "profile", property(lambda self: f))
    return ran


def _errors(ws, decl: list[dict]) -> list[str]:
    write_json(verify.tests_path(ws, "Lexer"), decl)
    return verify_implement(ws, "Lexer")["errors"]


def test_a_test_declared_by_its_file_is_found_where_the_runner_names_it(ws, monkeypatch):
    """The brief asks for a test's file; the reader names it by binary and module path (Rust's nextest, Go's
    package). The runner's list of that file gives the name the round uses."""
    ran = _by_file(ws, monkeypatch, {"tests::lexes": True}, [(BIN, "tests::lexes", LEX)])
    assert _errors(ws, [{"path": LEX, "name": "tests::lexes"}]) == [] and len(ran) == 1   # the first run had it
    assert _errors(ws, [{"path": LEX, "name": "lexes"}]) == [] and len(ran) == 2          # its last part: found too
    write(ws, ".fake_tests.json", json.dumps({"tests::lexes": False}))
    (e,) = _errors(ws, [{"path": LEX, "name": "lexes"}])
    assert e.startswith("[implement.tests] declared test `lexes`") and f"`{BIN}$tests::lexes`" in e and " fail" in e


def test_a_short_name_the_filter_missed_runs_again_by_its_full_name(ws, monkeypatch):
    ran = _by_file(ws, monkeypatch, {"tests::lexes": True, "other": True}, [(BIN, "tests::lexes", LEX)],
                   filtered=True)
    assert _errors(ws, [{"path": LEX, "name": "lexes"}]) == []
    assert len(ran) == 2 and ran[0].endswith("--only lexes") and ran[1].endswith("--only tests::lexes")


def test_a_name_the_runner_does_not_list_in_the_file_says_what_it_sees(ws, monkeypatch):
    _by_file(ws, monkeypatch, {"a::lexes": True, "b::lexes": True},
             [(BIN, "a::lexes", LEX), (BIN, "b::lexes", LEX), (BIN, "skipped", LEX, True)])
    (e,) = _errors(ws, [{"path": LEX, "name": "parses"}])
    assert "did not run" in e and "no one test named `parses`" in e and "'a::lexes', 'b::lexes'" in e
    (e,) = _errors(ws, [{"path": LEX, "name": "lexes"}])                    # two tests end with it: neither picked
    assert "did not run" in e and "'a::lexes', 'b::lexes'" in e
    (e,) = _errors(ws, [{"path": LEX, "name": "skipped"}])
    assert "did not run" in e and "the runner lists it as ignored" in e


def test_the_same_test_in_two_binaries_must_pass_in_both(ws, monkeypatch):
    _by_file(ws, monkeypatch, {"lexes": False}, [(BIN, "lexes", LEX), ("calc/other", "lexes", LEX)])
    (e,) = _errors(ws, [{"path": LEX, "name": "lexes"}])
    assert f"`{BIN}$lexes`, `calc/other$lexes`" in e and "did not run" in e      # one failed, one never ran


def test_a_list_that_fails_or_a_path_that_is_no_file(ws, monkeypatch):
    from tak.testing.translated import testmap
    _by_file(ws, monkeypatch, {"tests::lexes": True}, [])
    monkeypatch.setattr(testmap, "listed", lambda *a, **k: {"ok": False, "tests": [], "failed_files": {},
                                                            "error": "error[E0425]: cannot find value"})
    (e,) = _errors(ws, [{"path": LEX, "name": "lexes"}])
    assert "did not run" in e and "listing the tests of" in e and "E0425" in e
    monkeypatch.setattr(testmap, "listed", lambda *a, **k: (_ for _ in ()).throw(AssertionError("never")))
    assert _errors(ws, [{"path": BIN, "name": "tests::lexes"}]) == []           # the reader's own name: as before
    (e,) = _errors(ws, [{"path": "calc/nowhere", "name": "lexes"}])             # no file: not looked up
    assert "did not run" in e and "the runner names it" not in e


def test_no_test_command_is_not_run_never_a_pass(ws, monkeypatch):
    root = implemented(ws)
    write_json(verify.tests_path(ws, "Lexer"), [{"path": "calc/src/frontend/lexer.rs", "name": "lexes"}])
    prof = ws.profile
    bare = dataclasses.replace(prof, target=dataclasses.replace(prof.target, test=""))
    monkeypatch.setattr(type(ws), "profile", property(lambda self: bare))
    rc = verify_implement(ws, "Lexer")
    assert rc["ok"]                                     # done when its files build: the warnings book says the rest
    (line,) = [x for x in trust.lines(ws) if x.get("not_run")]
    assert line["unit"] == "Lexer" and "1 declared tests" in line["errors"][0]
    assert root
