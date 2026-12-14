"""Every check is in one layer: `protocol` (the next step can read the answer) and
`outcome` (a measure against the old code) fail an answer; `lint` (a rule of the kit that can be wrong for a repo)
is advice: the receipt's `lint`, one line of the warnings book, never `ok` false. `tak lint` prints the advice on an
answer as it is now and writes nothing (no LLM)."""

import json

from helpers.deps import write_list

from tak.cli import main
from tak.cli.report import reportmd
from tak.core import checks, checks_table, evidence
from tak.run import trust
from tak.source import deps


def test_every_check_has_a_layer():
    assert checks_table.CHECKS and all(c.layer in checks_table.LAYERS for c in checks_table.CHECKS.values())
    assert {c.layer for c in checks_table.CHECKS.values()} == set(checks_table.LAYERS)
    # the checks that once could be disputed guess what a file is: advice now, as are the drafts to match
    for cid in ("stub", "tests.support_has_tests",
                "kept.skip", "deps.draft_answered", "tests.map_draft", "cite.name", "forbidden",
                # the profile's layout file and package place are drafts
                "layout.draft", "layout.owned", "plan.package_dir", "scaffold.package_name"):
        assert checks_table.CHECKS[cid].layer == "lint", cid
    for cid in ("build", "kept.can_run", "tests.map_extra", "implement.tests"):
        assert checks_table.CHECKS[cid].layer == "outcome", cid
    for cid in ("files", "deps.lock", "deps.list_shape", "plan.package_shape",
                # what the steps after a plan cannot read or act on
                "plan.shape", "plan.paths", "plan.skip", "plan.owned_once", "plan.stage_owned",
                # a facade that writes nothing leaves its contract with no writer
                "plan.leaf_files",
                # the user's word (std_only) fails, as deps.lock does in a run that allows packages
                "std_only", "boundary.std_only"):
        assert checks_table.CHECKS[cid].layer == "protocol", cid
    # the rest of a plan is advice
    for cid in ("plan.api", "plan.place", "plan.root_wiring",
                "plan.delivery", "plan.skip_form",
                # the two-thread case of an export layer is advice
                "acc.threads"):
        assert checks_table.CHECKS[cid].layer == "lint", cid


# ids built from parts at their raise site (tak/testing/answers.py `f"{prefix}.{check}"`, the loop of
# tak/source/analyze/check.py old_build_advice, tak/phases/analyze/examples.py CHECK)
COMPOSED = {f"{p}.{c}" for p in ("kept", "diff", "acc") for c in ("can_run", "sign", "unanswered")} \
    | {"kept.cannot_run", "diff.cannot_run", "analyze.old_build", "analyze.remade", "bridge.example"}


def test_every_check_is_raised_somewhere():
    """A check is declared only while some code raises it (lint checks no run ever heard were deleted; a check
    whose last raise site goes must go with it). Read from the code: a string argument of `fail`, `add`, `_fail`,
    `_named` or `advice`, or of the helpers that call `fail` with the ids they are given (tak/core/itemcheck.py
    `ItemCheck` and `cited`, tak/phases/common/master.py `handin`, in a tuple there); a plain text search would also find hint
    names such as `plan.base`."""
    import ast
    from pathlib import Path
    found = set()
    for p in (Path(__file__).parents[2] / "tak").rglob("*.py"):
        for n in ast.walk(ast.parse(p.read_text())):
            if isinstance(n, ast.Call) and (n.func.attr if isinstance(n.func, ast.Attribute)
                                            else getattr(n.func, "id", "")) in ("fail", "add", "_fail", "_named", "advice",
                                                                                "ItemCheck", "cited", "handin"):
                args = [x for a in n.args for x in (a.elts if isinstance(a, ast.Tuple) else [a])]
                found |= {a.value for a in args if isinstance(a, ast.Constant) and a.value in checks_table.CHECKS}
    assert set(checks_table.CHECKS) - found == COMPOSED


def test_a_lint_check_is_advice_and_its_line_clears_when_the_answer_has_none(ws):
    assert checks.fail(ws, "tests.map_draft", "t", "the map does not have 1 case") is None
    rec = ws.write_receipt("tests", "t", True, {"errors": []})
    assert rec["ok"] and rec["state"] == "ok" and [x["check"] for x in rec["lint"]] == ["tests.map_draft"]
    assert rec["lint"][0]["text"].startswith("[tests.map_draft] ")
    [line] = trust.lines(ws)
    assert line["action"] == "lint" and line["checks"] == ["tests.map_draft"] and line["unit"] == "t"
    assert not any("map" in n["msg"] for n in ws.state.get("notes", []))       # no [warn] note: not a fault
    assert trust.counts(ws) == {"lint": 1}
    assert "with advice of a lint check left at submit" in "\n".join(reportmd.trust_section(ws))
    rec = ws.write_receipt("tests", "t", True, {"errors": []})                 # the answer has no advice now
    assert "lint" not in rec and trust.lines(ws) == []


def test_a_protocol_or_outcome_check_is_an_error(ws):
    p = checks.fail(ws, "files", "a.rs", "missing file a.rs")
    assert isinstance(p, checks.Problem) and p == "[files] missing file a.rs" and checks_table.CHECKS[p.check].layer == "protocol"
    rec = ws.write_receipt("implement", "u", False, {"errors": [p, checks.fail(ws, "build", "u", "it does not build")]})
    assert not rec["ok"] and rec["checks"] == [{"check": "files", "case": "a.rs"}, {"check": "build", "case": "u"}]
    assert "lint" not in rec


def test_advice_found_outside_a_check_is_not_the_next_receipts(ws):
    """A reader of what is left to do (unfinished, the kit's check of a target profile) sees the advice as named errors; the receipt
    written next does not get it."""
    from tak.phases.build.verify import with_advice

    def find():
        checks.fail(ws, "stub", "a.rs", "a.rs still contains stub marker 'todo!(' (1x)")
        return ["[files] missing file b.rs"]
    got = with_advice(find)
    assert got[0] == "[files] missing file b.rs" and got[1] == "[stub] a.rs still contains stub marker 'todo!(' (1x)"
    assert checks_table.CHECKS[got[1].check].layer == "lint"
    assert "lint" not in ws.write_receipt("tests", "t", True, {"errors": []})


def test_a_cited_line_that_does_not_hold_the_name_is_advice_a_line_not_there_an_error(ws):
    f = next(p for p in sorted(ws.source.rglob("*.c")) if p.is_file())
    rel = f.relative_to(ws.source).as_posix()
    n = len(f.read_text().splitlines())
    assert "has" in evidence.cited(ws, f"{rel}:{n + 5}", "case", where=("source",), contains="zz_nowhere")
    assert "no such file" in evidence.cited(ws, "nowhere.c:1", "case", where=("source",), contains="x")
    assert evidence.cited(ws, f"{rel}:1", "case", where=("source",), contains="zz_nowhere") is None
    [x] = checks.take_advice()
    assert x["check"] == "cite.name" and x["case"] == "case" and "`zz_nowhere` is not on line 1" in x["text"]


def test_tak_lint_prints_the_advice_and_writes_nothing(pyws, capsys):
    root = str(pyws.root)
    assert main(["deps", "scan", "--ws", root]) == 0
    test_only = next(p["name"] for p in deps.draft(pyws)["packages"] if p["draft_action"] == "drop")
    write_list(pyws, {test_only: {"action": "drop", "why": "short"}})     # a reason under the rule's length
    capsys.readouterr()
    assert main(["lint", "deps", "list", "--ws", root]) == 0
    out = json.loads(capsys.readouterr().out)
    assert any(x["check"] == "deps.list_form" for x in out["lint"]) and "advice only" in out["note"]
    assert not pyws.receipt_path("deps", deps.LIST_UID).exists() and trust.lines(pyws) == []
    assert main(["verify", "deps", "list", "--ws", root]) == 0                  # advice never fails an answer
    rc = pyws.receipt("deps", deps.LIST_UID)
    assert rc["ok"] and any(x["check"] == "deps.list_form" for x in rc["lint"])
    assert any(x["action"] == "lint" and "deps.list_form" in x["checks"] for x in trust.lines(pyws))
    before = pyws.receipt_path("deps", deps.LIST_UID).stat().st_mtime_ns
    assert main(["lint", "deps", "list", "--ws", root]) == 0
    assert pyws.receipt_path("deps", deps.LIST_UID).stat().st_mtime_ns == before

