"""The results of a test run as tak reads them (`empty_results`: a run that read no test), and the reader of the
JUnit XML many runners write (`parse_junit`). The readers tak has are TEST_PARSERS; a recipe names one, or a script
of its own (tak/testing/translated/testcmd.py parse_results).
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET


def empty_results(**tail) -> dict:
    """The results of a test run that read no test; `tail`: keys of the caller's own, after these."""
    return {"total": 0, "passed": 0, "failed": 0, "ignored": 0, "ignored_names": [], "pass_rate": 0.0, "tests": [],
            **tail}


NEST = " > "                    # between the names of a nested test (a describe block, a test's subtest, its case)


def parse_junit(stream: str) -> dict:
    """JUnit XML (Node's `--test-reporter=junit`, Maven Surefire, .NET's JUnit logger). A test is one <testcase>:
    its path is its `file` (else its `classname`), its name the names of the <testsuite>s around it (a describe
    block, a parent test; not the one that only repeats the class) and its own, joined by NEST. <failure> or
    <error> fails it, <skipped> (a skip, a todo) leaves it out as ignored. A file that runs no test is no test; one
    that did not load (Node: a case named after the file itself, failed) is returned as `build_error` while the other
    files' tests still count. A report cut short keeps the cases it got. A failure the cases do not show (Node counts
    a parent test whose own body failed after its subtests only in its summary) is one more failed test, so the
    round is not taken for green."""
    start = stream.find("<testsuite")
    if start < 0:
        return empty_results()
    pp = ET.XMLPullParser(events=("start", "end"))
    suites: list[str] = []
    tests, skipped, broken = [], [], []
    try:
        pp.feed(stream[start:])
        pp.close()
    except ET.ParseError:
        pass
    try:
        for ev, el in pp.read_events():
            if el.tag == "testsuite":
                if ev == "start":
                    suites.append(el.get("name") or "")
                elif suites:
                    suites.pop()
                continue
            if el.tag != "testcase" or ev != "end":
                continue
            path = el.get("file") or el.get("classname") or ""
            name = el.get("name") or ""
            fail = next((c for c in el if c.tag in ("failure", "error")), None)
            out = "\n".join(x for x in [*(f"{c.get('message') or ''}\n{(c.text or '').strip()}" for c in el
                                          if c.tag in ("failure", "error")),
                                        *((c.text or "").strip() for c in el if c.tag in ("system-out", "system-err"))]
                            if x.strip())
            base = path.rsplit("/", 1)[-1]                                    # (the file itself is no test)
            if not suites and el.get("file") and (name in (path, base) or path.endswith("/" + name)):   # the file
                if fail is not None or el.get("failure"):
                    broken.append({"path": path, "detail": out})
                continue
            full = NEST.join([*(x for x in suites if x and x != path), name])
            if any(c.tag == "skipped" for c in el):
                skipped.append(full)
                continue
            st = "fail" if fail is not None or el.get("failure") else "pass"
            tests.append({"name": full, "path": path, "status": st, "stdout": out})
    except ET.ParseError:
        pass
    # one runner's summary (Node's reporter writes it as comments); a report with no such comment is read as it is
    summary = {k: int(v) for k, v in re.findall(r"<!--\s*(fail|cancelled)\s+(\d+)\s*-->", stream)}
    shown = sum(t["status"] == "fail" for t in tests) + len(broken)
    if summary and (gone := summary.get("fail", 0) + summary.get("cancelled", 0) - shown) > 0:
        tests.append({"name": f"(failures the report does not name: {gone})", "path": "", "status": "fail",
                      "stdout": "the runner counts more failed tests than its report lists: a test that failed in "
                                "its own body after its subtests ended, or a hook. See the test output."})
    passed = sum(t["status"] == "pass" for t in tests)
    data = {"total": len(tests), "passed": passed, "failed": len(tests) - passed, "ignored": len(skipped),
            "ignored_names": skipped, "pass_rate": round(passed / len(tests), 4) if tests else 0.0, "tests": tests}
    if broken:
        data["load_errors"] = broken
        data["build_error"] = _load_error_text(broken)
    return data


def _load_error_text(broken: list[dict]) -> str:
    return "\n".join(f"{b['path']}: the test file did not load or crashed outside a test\n{b['detail']}".strip()
                     for b in broken)


# the readers of a runner's results tak has: JUnit, a format many runners write. A reader of one tool's own output
# is a script beside its profile, named cmd:<command> (profiles/targets/rust/runner/nextest.py, go/runner/gotest.py)
TEST_PARSERS = {"junit": parse_junit}
