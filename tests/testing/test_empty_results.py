"""The results of a round that ran nothing, one shape per measure: the keys, their order and the caller's own keys
after them are what results_<n>.json held when each caller wrote the dict itself."""

from tak.testing import kepttarget
from tak.testing.diff import difftest
from tak.testing.translated import junit


def test_each_measure_writes_its_empty_results_as_before():
    assert list(kepttarget.empty_results(groups={}).items()) == [
        ("total", 0), ("passed", 0), ("failures", []), ("build_errors", []), ("suites", {}), ("groups", {})]
    assert list(junit.empty_results(unread="why", returncode=None).items()) == [
        ("total", 0), ("passed", 0), ("failed", 0), ("ignored", 0), ("ignored_names", []), ("pass_rate", 0.0),
        ("tests", []), ("unread", "why"), ("returncode", None)]
    assert list(difftest.empty_results(skipped="why").items()) == [
        ("total", 0), ("matched", 0), ("mismatches", []), ("flaky", []), ("skipped", "why")]


def test_each_call_gives_lists_of_its_own():
    a, b = kepttarget.empty_results(), kepttarget.empty_results()
    a["failures"].append("x")
    assert b["failures"] == [] and a["suites"] is not b["suites"]
