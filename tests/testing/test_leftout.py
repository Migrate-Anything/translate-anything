"""Read omitted cases across modules, match runner-qualified names, and protect test-map skip records from direct edits."""

from helpers.acceptance import guard_says

from tak.cli.report import reportmd
from tak.cli.report.status import status
from tak.core.util import write_json
from tak.run.ws import ModuleWorkspace
from tak.testing import leftout
from tak.testing.translated import testmap, tests


def _skip(w, unit: str, name: str, src: str, reason: str):
    """A test map whose one case the source skips: its test `name` skips itself."""
    write_json(testmap.map_path(w, unit), {"unit": unit, "cases": [{"source": f"{src}:1", "name": name,
                                                                    "target": [name], "skip": reason}]})


def _module(ws, m="m1"):
    mws = ModuleWorkspace(ws, m)
    mws.create()                # as the run makes a module: its folder with its state
    return mws


def test_the_books_of_the_top_and_of_each_module_are_one_list(ws):
    mws = _module(ws)
    _skip(ws, "t.top", "top_skip", "tests/a.c", "the source skips it on Windows")
    _skip(mws, "t.m1", "mod_skip", "tests/b.c", "the source skips it too")
    write_json(tests.na_path(mws), {
        "agreed": {"source": "tests/b.c", "reason": "a NULL reference", "verdict": "agree"},
        "open": {"source": "tests/b.c", "reason": "a run-time missing method", "verdict": None, "unit": "t.m1"},
        "refused": {"source": "tests/b.c", "reason": "it applies", "verdict": "disagree"}})
    rows = {r["key"]: r for r in leftout.rows(ws)}
    assert set(rows) == {"top_skip", "mod_skip", "agreed", "open"}            # a refused record is no exclusion
    assert rows["top_skip"]["module"] == "" and rows["mod_skip"]["module"] == "m1"
    assert (rows["agreed"]["kind"], rows["agreed"]["who"]) == ("not_applicable", "judge")
    assert (rows["open"]["kind"], rows["open"]["who"]) == ("not_ruled_on", "agent:t.m1")
    assert {r["key"] for r in leftout.rows(mws)} == {"mod_skip", "agreed", "open"}   # a module reads its own
    assert leftout.counts(leftout.rows(ws)) == {"tests": {"skipped_by_source": 2, "not_applicable": 1,
                                                          "not_ruled_on": 1}}
    lines = leftout.lines(leftout.rows(ws))
    assert "- `mod_skip` (`tests/b.c:1`) [m1] skipped_by_source: the source skips it too" in lines
    assert "- [warn] `open` (`tests/b.c`) [m1] not_ruled_on: a run-time missing method" in lines
    assert "## Left out on purpose" in reportmd._left_out_section(ws)


def test_the_count_at_the_top_honours_a_modules_skip_and_the_runners_long_name(ws):
    mws = _module(ws)
    _skip(mws, "t.m1", "slow", "tests/b.c", "the source skips it too")
    d = tests.count_ignored(ws, {"total": 3, "passed": 2, "ignored_names": ["m1::slow", "other"], "tests": []})
    assert d["skipped_by_source"] == ["m1::slow"] and d["ignored_unexplained"] == ["other"]
    assert d["total"] == 4 and d["pass_rate"] == 0.5                       # Exclude skipped cases from the denominator.


def test_a_repo_that_leaves_nothing_out_has_no_rows_and_no_report_section(ws):
    assert leftout.rows(ws) == [] and leftout.lines([]) == []
    assert reportmd._left_out_section(ws) == []


def test_the_skip_book_is_tak_s(ws):
    assert guard_says(ws, testmap.map_path(ws, "t.x")) == "deny"          # Test maps are protected from direct edits.


def test_tak_s_own_rule_is_said_apart(ws):
    rows = [leftout.row("c1", "difftest", "flaky", "its two runs on the source differed in round 2", "tak",
                        rule=True),
            leftout.row("c2", "difftest", "weak", "weak: passes on a program that does nothing", "tak")]
    lines = leftout.lines(rows)
    assert lines.index(leftout.RULE_HEAD) > lines.index(leftout.HEADS["difftest"])
    assert "- `difftest`: 1 flaky (`c1`): its two runs on the source differed in round 2" in lines


def test_tak_status_says_what_the_delivered_round_leaves_out(ws):
    ex = {"tests": {"skipped_by_source": 2}}
    ws.state["testfix"] = {"round": 1, "history": [
        {"round": 0, "pass_rate": 0.5, "diff_matched": 0, "diff_total": 0, "excluded": {"tests": {"x": 9}}},
        {"round": 1, "pass_rate": 0.9, "diff_matched": 0, "diff_total": 0, "excluded": ex}]}
    ws.save()
    assert status(ws)["testfix"]["excluded"] == ex
