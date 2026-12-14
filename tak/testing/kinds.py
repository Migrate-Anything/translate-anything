"""The measures of a run, in one table: each kind of proof that the new code does what the old code did.

A row names the modules that hold a measure's parts; a part a measure does not have is None, said in its row. The
steps that go through every measure read this table, so that a new measure is in each of them or says why not.
  kinds    the kinds of a round's failures (an item's "kind") that the measure's total counts.
  total    (its name in a round's totals, the key of what passed, the key of what ran) in a round's history entry
           (tak/testing/rounds.py `totals`, `uncounted`). The rows are in the order the totals are named: `tak check
           failing` prints them and REPORT.md's table of a fix loop lists them.
  book     the module that reads the measure's own book of what is left out of its count (`exclusions(ws)`, rows of
           tak/testing/leftout.py, which lists them in REPORT.md's "Left out on purpose" under the row's name).
  engine   the answer of a case was recorded once on the old code, and this module runs the case on the old code once
           more (`source_recheck`, and optionally `late_items`: tak/testing/recheck.py, `tak check again`). A round's
           failure is an item {"key", "kind": <the row's name>, ...}.
A row has no default: a new measure states each part, and tests/testing/test_kinds.py holds the table against the
steps that read it.

Not covered: the steps where each measure has words or keys of its own name every measure by hand, and a new measure
is added to each: what a round runs and prints, which parts it has and what failed in them, and its history entry
(tak/testing/rounds.py `run`, `_parts`, `measured`, `items`, `entry`: a round runs the parts in one order and lists
their failures in another, and both are text; the public API check is a part of a round with no total, no book and
no engine, so it has no row); the final check of a split repo (tak/phases/modules/wire.py); the coverage table
(tak/testing/modcoverage.py, with groups of its own); who wrote a case (tak/testing/translated/writers.py `measure_of`); the
words of the briefs, of REPORT.md and of the run log; and tak's own files of each measure (tak/core/owned.py, which
the guard loads without this package).

Modules are named, not imported: they import this package's helpers, so they are loaded when asked for, and their
functions are looked up when called.
"""

from __future__ import annotations

import importlib
from types import ModuleType
from typing import NamedTuple


class Measure(NamedTuple):
    name: str
    kinds: tuple[str, ...]
    total: tuple[str, str, str] | None
    book: str | None
    engine: str | None


TABLE = (
    # a translated test has no recorded answer
    Measure("tests", ("test",), ("tests", "tests_passed", "tests_total"), "tak.testing.translated.tests", None),
    Measure("difftest", ("difftest",), ("difftest", "diff_matched", "diff_total"),
            "tak.testing.diff.difftest", "tak.testing.diff.difftest"),
    Measure("corpus", ("corpus",), ("corpus", "corpus_matched", "corpus_runs"),
            "tak.testing.diff.corpus", "tak.testing.diff.corpus"),
    Measure("kept", ("kept", "kept_stopped"), ("kept", "kept_passed", "kept_total"),
            "tak.testing.kept", "tak.testing.kept"),
    # the mixed-build cases of a split repo's final check (tak/phases/modules/wire.py): each module's book is its own
    Measure("mixed", ("mixed", "mixed_stopped"), ("mixed build", "mixed_passed", "mixed_total"), None, None),
    # a module's mixed build (tak/phases/modules/hybrid.py), the one measure of its rounds: in no round `check again` asks
    Measure("integrate", ("integrate", "integrate_stopped"), ("mixed build", "passed", "total"),
            "tak.testing.mixedbook", None),
    Measure("acceptance", ("acceptance",), ("acceptance", "acc_passed", "acc_total"),
            "tak.testing.acceptance.run", "tak.testing.acceptance.run"),
    # the delivery contract (tak/testing/deliver/rounds.py): its commands pass or fail, none is left out or recorded
    Measure("deliver", ("deliver",), ("delivery contract", "deliver_passed", "deliver_total"), None, None),
)


def books() -> dict[str, ModuleType]:
    """The measures that leave cases out: name -> the module that reads its book."""
    return {m.name: importlib.import_module(m.book) for m in TABLE if m.book}


def engines() -> dict[str, ModuleType]:
    """The measures with a recorded answer: name -> its engine."""
    return {m.name: importlib.import_module(m.engine) for m in TABLE if m.engine}
