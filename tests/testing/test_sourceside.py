"""The source side of the difftest harness: built and checked on the old code alone, then held by tak; a change of
it after that is taken and said; a source side that says nothing on an input."""


from helpers.acceptance import guard_says, plan_calc
from helpers.flow import tak, write_exe

from tak.core.util import write_json
from tak.phases.table import brief
from tak.run import trust
from tak.testing.diff import difftest, sourceside
from tak.testing.diff.harnesscheck import verify_harness

OLD = "#!/bin/sh\nprintf 'in:'\ncat\n"
# The fixture changes a None result into a real value's name and decodes input before the source sees it.
TWIN = """import sys, lib

def ttype_name(node):
    if node.ttype is None:
        return "Token"
    return str(node.ttype)

text = sys.stdin.buffer.read().decode("latin-1")
for node in lib.parse(text):
    print(type(node).__name__, ttype_name(node))
"""
PIPE = TWIN.replace('        return "Token"', '        return "None"').replace('.decode("latin-1")', "")
HIDES_OUT = {"dir": "out", "what": "a group's ttype None is printed as Token", "verdict": "hides",
             "why": "the root type also prints Token: None and the root type cannot be told apart in the output",
             "lines": [".tak/difftest/twins/dump/dump.py:4-5"]}
HIDES_IN = {"dir": "in", "what": "stdin is decoded as Latin-1 before parse()", "verdict": "hides",
            "why": "parse() takes bytes and decodes them itself: its own handling of bytes that are not UTF-8 never runs",
            "lines": [".tak/difftest/twins/dump/dump.py:8"]}
LOSSLESS = {"dir": "out", "what": "a type is printed by str()", "verdict": "lossless",
            "why": "each type has its own name: two different types print two different texts",
            "lines": [".tak/difftest/twins/dump/dump.py:6"]}


def source_side(ws, twin=TWIN):
    """The harness as the source side's builder leaves it: the repo's own program `p`, a program `dump` whose source
    side is a twin written for the measure; no key of the target."""
    plan_calc(ws)
    ws.set_phase("tests")
    write_exe(ws.source / "tools" / "old", OLD)
    dt = difftest.dt_dir(ws)
    write_exe(dt / "twins" / "dump" / "dump.sh", OLD)
    (dt / "twins" / "dump" / "dump.py").write_text(twin)
    (ws.source / "inputs").mkdir(exist_ok=True)
    (ws.source / "inputs" / "a.txt").write_text("select 1\n")
    entry = {"inputs": {"glob": "inputs/*.txt"}, "variants": False, "variants_off_reason": "test"}
    write_json(dt / "config.json", {
        "source_build": "", "api_dump_none_reason": "test",
        "programs": {"p": {"source": "tools/old", "no_errors_reason": "test"},
                     "dump": {"source": ".twins/dump/dump.sh", "no_errors_reason": "test"}},
        "corpus": [{"id": "plain", "program": "p", **entry}, {"id": "dump", "program": "dump", **entry}]})
    for i in range(5):
        write_json(dt / "cases" / f"c{i}.json", {"id": f"c{i}", "program": "p", "stdin": f"x{i}\n"})


def target_side(ws, **more):
    """What the builder of the target side adds: how the target builds, each program's target."""
    write_exe(ws.target / "bin" / "new", OLD)
    cfg = difftest.config(ws)
    write_json(difftest.dt_dir(ws) / "config.json", {
        **cfg, "target_build": "", "programs": {n: {**p, "target": "bin/new"} for n, p in cfg["programs"].items()},
        **more})


def test_the_source_side_is_checked_on_the_old_code_alone_and_then_held(ws):
    source_side(ws)
    r = verify_harness(ws, "source")                     # no target key, no target program: none is asked for
    assert r["ok"] and r["unit"] == "difftest.source", r["errors"]
    assert ws.receipt("tests", "difftest.harness") is None
    held = sourceside.held(ws)
    assert sorted(held["files"]) == [*(f"cases/c{i}.json" for i in range(5)), "twins/dump/dump.py",
                                     "twins/dump/dump.sh"]
    assert held["config"]["programs"]["dump"] == {"source": ".twins/dump/dump.sh", "no_errors_reason": "test"}
    assert guard_says(ws, sourceside.held_dir(ws) / "files" / "twins" / "dump" / "dump.py") == "deny"
    b = brief(ws, "tests", "difftest.source")
    assert "THE SOURCE SIDE IS A PIPE" in b and "tak verify harness source" in b
    assert "never under the name of a real value of that kind" in b and "do not decode" in b
    # a source side that does not run is its own failure, and nothing is held
    write_json(difftest.dt_dir(ws) / "cases" / "c9.json", {"id": "c9", "program": "p", "stdin": {"b64": "!"}})
    assert not verify_harness(ws, "source")["ok"]
    assert tak("verify", "harness", "nope", "--ws", str(ws.root)) == 2


def test_what_its_builder_changes_in_the_source_side_after_it_passed_is_taken_and_said(ws):
    """One agent owns both sides of the harness (the one that builds the measure, then the one that owns the fix
    loop): a change of the source side after its check passed is its own to make. tak's copy follows it, the answers
    are recorded again from the old code, and one line of the warnings book says it, in every phase."""
    source_side(ws, PIPE)
    assert verify_harness(ws, "source")["ok"]
    dt = difftest.dt_dir(ws)
    (dt / "cases" / "c0.json").unlink()                                    # a case it no longer wants
    target_side(ws)
    r = verify_harness(ws)
    assert r["ok"], r["errors"]
    assert not (dt / "cases" / "c0.json").exists() and "source_side_put_back" not in r
    [line] = [x for x in trust.lines(ws) if x.get("kind") == "testfix.answer_side_changed"]
    assert "cases/c0.json" in line["errors"][0] and line["phase"] == ws.state["phase"]
    assert sourceside.hold(ws) == {}                       # tak holds it as it is now
    r = verify_harness(ws)                                 # nothing changed since: nothing to say
    assert r["ok"] and len([x for x in trust.lines(ws) if x.get("kind") == "testfix.answer_side_changed"]) == 1


def test_a_re_check_in_the_fix_rounds_may_change_the_source_side_and_it_is_said(ws):
    source_side(ws)
    assert verify_harness(ws, "source")["ok"]
    target_side(ws)
    assert verify_harness(ws)["ok"]
    ws.set_phase("testfix")
    (difftest.dt_dir(ws) / "twins" / "dump" / "dump.py").write_text(PIPE)     # a re-check, with its reason
    r = verify_harness(ws)
    assert r["ok"] and "source_side_put_back" not in r
    assert (difftest.dt_dir(ws) / "twins" / "dump" / "dump.py").read_text() == PIPE
    [line] = [x for x in trust.lines(ws) if x.get("kind") == "testfix.answer_side_changed"]
    assert "twins/dump/dump.py" in line["errors"][0]
    assert sourceside.hold(ws) == {}                       # tak holds it as it is now

DROPS = "#!/bin/sh\nwhile IFS= read -r line; do case \"$line\" in '{'*) printf 'ok:%s\\n' \"$line\";; esac; done\n"


def _drops(ws):
    """Both programs answer `{...}` lines only: `dump` is a twin written for the measure, `p` the old code itself."""
    from tak.testing.diff import corpus
    source_side(ws)
    dt = difftest.dt_dir(ws)
    (ws.source / "inputs" / "b.txt").write_text('{"id": 1}\n')
    write_exe(dt / "twins" / "dump" / "dump.sh", DROPS)
    write_exe(ws.source / "tools" / "old", DROPS)
    for i in range(5):
        write_json(dt / "cases" / f"c{i}.json", {"id": f"c{i}", "program": "p", "stdin": f'{{"n": {i}}}\n'})
    return corpus


def test_a_source_side_that_says_nothing_on_an_input_goes_back_and_the_old_program_does_not(ws):
    corpus = _drops(ws)
    r = verify_harness(ws, "source")
    said = [e for e in r["errors"] if "printed nothing and exited 0" in e]
    assert len(said) == 1 and len(r["errors"]) == 1, r["errors"]
    assert said[0].startswith("program `dump`: on 1 of its 2 corpus runs") and "inputs/a.txt" in said[0]
    assert '"silent_reason": {"dump": "<why>"}' in said[0]
    rec = corpus.recorded(ws, difftest.config(ws))
    assert rec["silent"] == {"p": 1, "dump": 1}            # counted for both; only the hand-written one is asked
    assert list(corpus.silent(ws, rec)) == ["dump"]
    write_json(difftest.dt_dir(ws) / "config.json", {**difftest.config(ws),
                                                     "silent_reason": {"dump": "the old code prints nothing there"}})
    r = verify_harness(ws, "source")
    assert r["ok"], r["errors"]
    assert corpus.silent(ws, corpus.recorded(ws, difftest.config(ws)))["dump"]["answered"]
    assert not [x for x in trust.lines(ws) if x.get("kind") == "tests.source_side_silent"]


def test_a_silent_source_side_out_of_tries_is_taken_with_a_warning(ws):
    _drops(ws)
    for _ in range(ws.config["max_attempts"]):
        ws.bump_attempt("tests", "difftest.source")
    r = verify_harness(ws, "source")
    assert r["ok"], r["errors"]
    left = [x for x in trust.lines(ws) if x.get("kind") == "tests.source_side_silent"]
    assert [x["unit"] for x in left] == ["difftest.source.silent"] and "program `dump`" in left[0]["errors"][0]


def test_a_source_side_that_answers_every_input_has_no_silent_run(ws):
    from tak.testing.diff import corpus
    source_side(ws)
    r = verify_harness(ws, "source")
    assert r["ok"], r["errors"]
    rec = corpus.recorded(ws, difftest.config(ws))
    assert rec["silent"] == {"p": 0, "dump": 0} and corpus.silent(ws, rec) == {}
