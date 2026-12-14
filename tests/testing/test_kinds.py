"""The measures share one table (tak/testing/kinds.py), and the four that compare with a recorded answer of the old
code (kept suites, difftest, corpus, acceptance) one copy of what they all do the same way: the log of a case that
gives no answer on the source, the rules of `cannot_run`, the stand-in loop, the source copy."""

import os
import stat
from types import SimpleNamespace

from helpers.flow import write

from tak.boundary import publicapi
from tak.cli.report import reportmd
from tak.core import logs
from tak.core.util import write_json
from tak.source import deps
from tak.testing import (
    acceptance,
    answers,
    apiround,
    deliver,
    kept,
    kepttarget,
    kinds,
    leftout,
    mixedbook,
    recheck,
    rounds,
    standin,
)
from tak.testing.diff import corpus, difftest
from tak.testing.translated import sourcelist, tests

# The kind of a failure -> the key of the total that counts it, in a round's history entry.
COUNTED_BY = {"test": "tests_total", "difftest": "diff_total", "corpus": "corpus_runs", "acceptance": "acc_total",
              "kept": "kept_total", "kept_stopped": "kept_total", "deliver": "deliver_total",
              "mixed": "mixed_total", "mixed_stopped": "mixed_total", "integrate": "total",
              "integrate_stopped": "total"}


def test_a_measure_states_each_of_its_parts():
    """A row has no default: a new measure says which total counts it, where its book is and whether the old code
    can be asked again, or says None."""
    assert kinds.Measure._field_defaults == {}
    names = [m.name for m in kinds.TABLE]
    counted = [k for m in kinds.TABLE for k in m.kinds]
    assert len(set(names)) == len(names) and len(set(counted)) == len(counted)
    assert {k: m.total[2] for m in kinds.TABLE if m.total for k in m.kinds} == COUNTED_BY
    assert [m.name for m in kinds.TABLE if not m.book] == ["mixed", "deliver"]
    assert [m.name for m in kinds.TABLE if not m.engine] == ["tests", "mixed", "integrate", "deliver"]


def test_every_measure_with_a_book_has_its_block_in_report_md(ws, monkeypatch):
    books = kinds.books()
    assert set(books) == set(leftout.HEADS)
    for name, mod in books.items():
        monkeypatch.setattr(mod, "exclusions", lambda w, name=name: [leftout.row(f"{name}-1", name, "weak", "w", "tak")])
    rows = leftout.rows(ws)
    assert {r["origin"] for r in rows} == set(books)
    for name in books:
        assert leftout.HEADS[name] in leftout.lines(rows) and leftout.HEADS[name] in reportmd._left_out_section(ws)


def test_every_measure_with_an_engine_is_asked_again(ws, monkeypatch):
    engines, asked = kinds.engines(), []
    assert set(engines) == {"kept", "difftest", "corpus", "acceptance"}
    for name, mod in engines.items():
        assert callable(mod.source_recheck), name
        monkeypatch.setattr(mod, "source_recheck", lambda w, its, seen=None, name=name: asked.append(name) or {})
    its = [{"key": f"{m.name}:{k}", "kind": k} for m in kinds.TABLE for k in m.kinds]
    got = recheck.again(ws, 0, its)                     # a failure is its engine's by its kind, the measure's name:
    assert sorted(asked) == sorted(engines) and got["asked"] == len(engines)    # a stopped command is no case


def test_recheck_asks_the_engine_of_the_items_kind(ws, monkeypatch):
    asked = []
    monkeypatch.setattr(difftest, "source_recheck",
                        lambda w, its, seen=None: asked.append([i["key"] for i in its]) or {})
    its = [{"key": "diff:c1", "kind": "difftest", "expected": {"stdout": "a"}}, {"key": "test:x$y", "kind": "test"}]
    got = recheck.again(ws, 0, its)                     # a translated test has no recorded answer: not asked
    assert asked == [["diff:c1"]] and (got["asked"], got["same"], got["answers_otherwise"]) == (1, 1, {})


def test_setup_is_an_answer_only_where_the_case_is_recorded_again_when_the_env_changes():
    e = {"cases": ["a"], "kind": "setup", "sign": "No module named x", "why": "the env did not load the module x",
         "evidence": ["cmd:L1:1-2"]}
    assert any('"kind" must be one of' in p for p in answers.shape_problems([e]))       # kept, difftest config
    own = {k: v for k, v in e.items() if k != "cases"}
    assert not answers.entry_problems(own, "c: cannot_run", named=False, setup=True)    # an acceptance case
    assert "`setup`" not in answers.rules(named=True) and "`setup`" in answers.rules(setup=True)
    assert "`\"skipped\"`" in answers.rules(skipped=True) and "skipped" not in answers.rules()


def test_a_kept_case_log_shows_bytes_that_are_not_utf8_as_tak_show_prints_them(ws):
    o = {"stdout": "bad \udcff byte", "stderr": "", "exit_code": 1}
    rec = kept._unsettled(ws, "s", None, {"id": "c", "cmd": "./prog"}, "c", "flaky", o, {**o, "exit_code": 2}, "sha")
    text = logs.text_of(logs.find(ws, rec["log"])[-1])
    assert "bad \\xff byte" in text and "\udcff" not in text       # Escape non-UTF-8 bytes in the report.
    assert rec["state"] == "flaky" and rec["log"] in rec["why"]


def test_standin_first_tries_each_stand_in_in_order():
    seen = []
    assert standin.first(lambda p: seen.append(p.name) or p.name.endswith("quiet1")) == "quiet1"
    assert seen == ["standin-quiet0", "standin-quiet1"] and standin.first(lambda p: False) is None


def test_the_difftest_source_copy_is_writable_like_a_kept_suites(ws):
    """The source's files are read-only while tak locks it: a source_build that writes into a tracked file failed in
    the difftest copy only (shutil.copytree keeps the mode)."""
    (ws.source / "gen.txt").write_text("a\n")
    os.chmod(ws.source / "gen.txt", stat.S_IRUSR)
    write(ws, "bin/calc", "#!/bin/sh\n")
    write_json(difftest.dt_dir(ws) / "config.json", {"source_build": "echo b >> gen.txt", "target_build": "",
                                                     "programs": {"calc": {"source": "gen.txt", "target": "bin/calc"}}})
    try:
        r = difftest.build(ws, ("source",))
        assert r["ok"], r
        assert (difftest.dt_dir(ws) / "source_copy" / "gen.txt").read_text() == "a\nb\n"
    finally:
        os.chmod(ws.source / "gen.txt", stat.S_IRUSR | stat.S_IWUSR)


def test_the_source_copy_the_packages_are_installed_in_is_writable(ws):
    """The same copy rule for the copy `env_setup` runs in: an install that rewrites a tracked file (a lock file) failed
    there with "Permission denied" while the source is locked."""
    (ws.source / "gen.txt").write_text("a\n")
    os.chmod(ws.source / "gen.txt", stat.S_IRUSR)
    try:
        prof = SimpleNamespace(env_setup="echo b >> {src}/gen.txt", run_env={}, installed=[])
        rec = deps.setup_env(ws, prof=prof)
        assert rec["ok"], rec
        assert (deps.deps_dir(ws) / "source_env" / "src" / "gen.txt").read_text() == "a\nb\n"
    finally:
        os.chmod(ws.source / "gen.txt", stat.S_IRUSR | stat.S_IWUSR)


def test_the_source_copy_a_test_runner_lists_in_is_writable(ws):
    """And for the copy the source's own runner lists its tests in, when no `env_setup` made one: a file of the locked
    source is writable there (the mode bit, so a run as root tells the same)."""
    (ws.source / "gen.txt").write_text("a\n")
    os.chmod(ws.source / "gen.txt", stat.S_IRUSR)
    try:
        env = sourcelist._env(ws)
        assert env["ok"] and os.stat(f"{env['src']}/gen.txt").st_mode & stat.S_IWUSR
    finally:
        os.chmod(ws.source / "gen.txt", stat.S_IRUSR | stat.S_IWUSR)


def test_a_rounds_totals_name_its_parts_in_one_order():
    """`tak check failing` prints them and REPORT.md's fix-loop table lists them: the order is text."""
    e = {"deliver_total": 2, "acc_total": 3, "mixed_total": 4, "kept_total": 5, "corpus_runs": 6, "diff_total": 7,
         "tests_total": 8, "tests_passed": 8}
    assert list(rounds.totals(e)) == ["tests", "difftest", "corpus", "kept", "mixed build", "acceptance",
                                      "delivery contract"]
    assert rounds.totals(e)["tests"] == {"passed": 8, "total": 8} and rounds.totals(e)["kept"]["passed"] == 0
    assert rounds.totals({"total": 6, "passed": 6}) == {"mixed build": {"passed": 6, "total": 6}}   # a module's own
    assert rounds.totals({"mixed_total": 3, "total": 6, "passed": 6})["mixed build"]["total"] == 6
    assert rounds.totals({"tests_total": 0}) == {"tests": {"passed": 0, "total": 0}}     # a part that ran none is named


def test_a_failure_is_counted_by_the_total_of_its_measure_or_by_none():
    for kind, total in COUNTED_BY.items():
        assert rounds.uncounted([{"kind": kind}], {total: 1}) == 0, kind
        assert rounds.uncounted([{"kind": kind}], {total: 0}) == 1, kind         # the measure ran no case
        assert rounds.uncounted([{"kind": kind}], {}) == 1, kind
    full = {t: 1 for t in COUNTED_BY.values()}
    its = [{"kind": "exports"}, {"kind": "build"}, {}, {"kind": "test_build"}, {"kind": "deps", "blocked": "build"}]
    assert rounds.uncounted(its, full) == 3             # a failed build and a blocked case are `blind`, not these


def test_the_books_are_read_in_the_order_report_md_lists_them(ws, monkeypatch):
    order = ["kept", "integrate", "difftest", "corpus", "acceptance", "tests"]
    for name, mod in zip(order, (kept, mixedbook, difftest, corpus, acceptance.run, tests)):
        monkeypatch.setattr(mod, "exclusions", lambda w, name=name: [leftout.row(f"{name}-1", name, "weak", "w", "tak")])
    rows = leftout.rows(ws)
    assert [r["origin"] for r in rows] == order and list(leftout.counts(rows)) == order
    assert [r["key"] for r in leftout.rows(ws, owners=[tests, kept])] == ["tests-1", "kept-1"]


def test_a_rounds_failures_come_part_by_part_in_one_order(ws, monkeypatch):
    """`tak check again` asks them in this order and a round's `builds_failed` lists them in it."""
    monkeypatch.setattr(acceptance.base, "active", lambda w: True)
    monkeypatch.setattr(kepttarget, "in_round", lambda w, n: True)
    monkeypatch.setattr(publicapi, "entries", lambda w: [{}])
    monkeypatch.setattr(deliver.rounds, "round_active", lambda w: True)
    parts = {"tests": tests, "difftest": difftest, "acceptance": acceptance.judge, "kept": kepttarget,
             "public_api": apiround, "deliver": deliver.rounds}
    for name, mod in parts.items():
        monkeypatch.setattr(mod, "failures", lambda w, n, *a, name=name, **k: [{"key": name}])
    assert [i["key"] for i in rounds.items(ws, 0)] == list(parts)
