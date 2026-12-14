"""Apply only declared normalization rules, require reasons, and flag rules that erase meaningful source output."""

import os
import stat

from helpers.acceptance import back_cases, plan_calc
from helpers.flow import last_try, tak, write
from helpers.kept import config, write_config
from testing.test_kept import to_tests

from tak.core.util import read_json, write_json
from tak.phases.table import brief
from tak.testing import acceptance, normalize
from tak.testing.diff import difftest

WHY = "the time of day changes at each run"
NO_CORPUS = "this test is about the hand-written cases"


def test_rules_apply_as_written_and_nothing_else():
    assert normalize.apply("a\r\nb\r\n", None) == "a\r\nb\r\n"                     # Keep line endings unchanged without an explicit normalization rule.
    assert normalize.apply("a\r\nb", [["\r\n", "\n", "Windows and Unix line ends"]]) == "a\nb"
    assert normalize.apply("at 0x7ffd", [["0x[0-9a-f]+", "0xADDR"]]) == "at 0xADDR"   # an older run's rule
    assert normalize.apply(3, [["3", "4", WHY]]) == 3


def test_rule_shapes_and_reasons():
    assert normalize.rule_problems([["[0-9]+", "N", WHY]], "c") == []
    assert "has no `why`" in normalize.rule_problems([["[0-9]+", "N"]], "c")[0]
    assert normalize.rule_problems([["[0-9]+", "N"]], "c", need_why=False) == []
    assert "is not a regex" in normalize.rule_problems([["(", "N", WHY]], "c")[0]
    assert "bad normalize rule" in normalize.rule_problems([["a"]], "c")[0]
    assert normalize.why_problems([["(", "N"]], "c") == []                          # its shape: checked elsewhere


def test_a_rule_set_that_erases_the_output():
    assert normalize.erased({"stdout": "abc\n"}, [["(?s).*", "", WHY]], ["stdout"]) == ["stdout"]
    assert normalize.erased({"stdout": "42\n"}, [["[0-9]+", "N", WHY]], ["stdout", "exit_code"]) == ["stdout"]
    assert normalize.erased({"stdout": "took 42 ms\n"}, [["[0-9]+", "N", WHY]], ["stdout"]) == []
    assert normalize.erased({"stdout": "at 0x7ffd\n"}, [["0x[0-9a-f]+", "0xADDR", WHY]], ["stdout"]) == []
    assert normalize.erased({"stdout": ""}, [["(?s).*", "", WHY]], ["stdout"]) == []          # nothing to erase
    assert normalize.erased({"stdout": "{}\n"}, [["x", "y", WHY]], ["stdout"]) == []          # no letter, no digit
    assert normalize.erased({"files": {"a": "1", "b": ""}}, [["[0-9]", "", WHY]], ["files"]) == ["files"]
    assert normalize.erased({"stdout": "abc"}, None, ["stdout"]) == []


# ---------------------------------------------------------------- difftest
def _difftest(ws, src: str, tgt: str, **case):
    plan_calc(ws)
    ws.set_phase("tests")
    dt = ws.tak / "difftest"
    (ws.source / "prog.sh").write_text(src)
    write_json(dt / "config.json", {"corpus_none_reason": NO_CORPUS, "target_build": "",
                                    "source_build": "chmod +x prog.sh",
                                    "programs": {"p": {"source": "prog.sh", "target": "bin/p"}}})
    write(ws, "bin/p", tgt)
    os.chmod(ws.target / "bin/p", stat.S_IRWXU)
    for i in range(5):
        write_json(dt / "cases" / f"c{i}.json", {"id": f"c{i}", "args": [str(i)], **case})
    return dt


def test_a_line_ending_is_behaviour_unless_a_rule_says_why_not(ws):
    root = str(ws.root)
    dt = _difftest(ws, "#!/bin/sh\nprintf 'v:%s\\r\\n' \"$1\"\n", "#!/bin/sh\nprintf 'v:%s\\n' \"$1\"\n")
    assert tak("verify", "harness", "--ws", root) == 0
    d = difftest.run_cases(ws, 0)
    assert d["matched"] == 0 and len(d["mismatches"]) == 5             # Differences in line endings fail comparison.
    for i in range(5):
        write_json(dt / "cases" / f"c{i}.json", {"id": f"c{i}", "args": [str(i)], "normalize": [["\r\n", "\n"]]})
    assert tak("verify", "harness", "--ws", root) == 1
    assert any("has no `why`" in e for e in ws.receipt("tests", "difftest.harness")["errors"])
    for i in range(5):
        write_json(dt / "cases" / f"c{i}.json", {"id": f"c{i}", "args": [str(i)],
                                                 "normalize": [["\r\n", "\n", ("the old program wrote Windows line "
                                                                                 "ends; the spec allows either")]]})
    assert tak("verify", "harness", "--ws", root) == 0
    assert difftest.run_cases(ws, 1)["matched"] == 5


def test_a_difftest_case_whose_rules_erase_the_output_goes_back_then_is_left_out(ws):
    root = str(ws.root)
    erase = [["[0-9]+", "N", "the number is a time on the old program"]]
    _difftest(ws, "#!/bin/sh\necho \"$1\"\n", "#!/bin/sh\necho 0\n", normalize=erase)
    assert tak("verify", "harness", "--ws", root) == 1
    errs = ws.receipt("tests", "difftest.harness")["errors"]
    assert sum(e.startswith("[diff.normalize] case c") for e in errs) == 5       # Flag normalization that erases numeric output.
    last_try(ws, "tests", "difftest.harness")          # the builder's last try
    assert tak("verify", "harness", "--ws", root) == 0
    d = difftest.run_cases(ws, 0)
    assert sorted(d["weak"]) == [f"c{i}" for i in range(5)] and d["total"] == 0  # left out, never a pass


# ---------------------------------------------------------------- kept
def test_a_kept_case_whose_rules_erase_the_output_is_weak_with_no_stand_in(ws):
    root = str(ws.root)
    cfg = config()
    cfg["programs"] = []                     # cases that run test programs: no stand-in can see it
    cfg["cases"][1] = {**cfg["cases"][1], "normalize": [["[A-Za-z0-9]+", "W"]]}
    to_tests(ws)
    write_config(ws, cfg)
    assert tak("verify", "kept", "kept.tests", "--ws", root) == 1
    assert any("has no `why`" in e for e in ws.receipt("tests", "kept.tests")["errors"])
    cfg["cases"][1]["normalize"] = [["[A-Za-z0-9]+", "W", "the words are the build's own names"]]
    write_config(ws, cfg)
    assert tak("verify", "kept", "kept.tests", "--ws", root) == 1
    errs = ws.receipt("tests", "kept.tests")["errors"]
    cid = cfg["cases"][1]["id"]
    assert any(e.startswith(f"[kept.normalize] case {cid}: weak: its `normalize` rules erase") for e in errs)


# ---------------------------------------------------------------- acceptance
def test_an_acceptance_case_of_any_kind_whose_rules_erase_the_output_goes_back(ws):
    root = str(ws.root)
    plan_calc(ws)
    ws.set_phase("tests")
    write_json(ws.tak / "difftest" / "config.json", {"source_build": "make -s tinycalc", "target_build": "",
                                                     "programs": {"calc": {"source": "tinycalc",
                                                                           "target": "bin/tinycalc"}}})
    write_json(acceptance.base.features_path(ws), {"kind": "app", "backends": [], "features": [
        {"id": "eval", "title": "evaluate", "group": "calc"}]})
    base = {"unit": "acc.calc", "kind": "cli", "program": "calc", "args": ["1+2*3"],
            "covers": {"features": ["eval"], "modules": ["CLI"]}}
    rules = [["[0-9]+", "N", "numbers differ between runs here"]]
    for cid, judge in (("exact", {"mode": "exact", "normalize": rules}),
                       ("judged", {"mode": "llm", "intent": "prints the value", "normalize": rules}),
                       ("plain", {"mode": "exact"})):
        write_json(acceptance.base.cases_dir(ws) / f"{cid}.json", {"id": cid, "task": f"run {cid}", **base,
                                                                   "judge": judge})
    assert tak("acceptance", "record", "--ws", root) == 0
    exps = {c: read_json(acceptance.base.expected_path(ws, c)) for c in ("exact", "judged", "plain")}
    assert exps["exact"]["weak"] == "erased" and exps["judged"]["weak"] == "erased"   # an llm case: no stand-in
    assert not exps["plain"].get("weak")
    assert back_cases(ws) == {"acc.calc": ["exact", "judged"]}
    b = brief(ws, "tests", "acc.calc")
    assert "[acc.normalize] `judged`: its `normalize` rules erase the source's stdout" in b
    res = acceptance.run.run_cases(ws, 0)["cases"]
    assert res["exact"]["status"] == "weak" and "normalize" in res["exact"]["reason"]
    assert "has no `why`" in acceptance.checks.validate_case(ws, {**read_json(
        acceptance.base.cases_dir(ws) / "plain.json"), "judge": {"mode": "exact", "normalize": [["a", "b"]]}},
        None)[0]
