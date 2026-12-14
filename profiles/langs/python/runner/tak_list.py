"""The kit's pytest plugin for the source profile's test_list (tak/testing/translated/sourcelist.py): the tests pytest collects,
without running them (`pytest --collect-only -p tak_list`). Writes one JSON line per test to the file named by
TAK_LIST_OUT (else to stdout): {"file", "line", "name"}, the file and line where the test function is written (a
test a class inherits from another file is that file's) and its name without parameters (`test_x[1-2]` -> `test_x`);
and {"error": file, "text"} for a file that did not load or that pytest skipped as a whole (its cases exist all
the same). The kit's tool: never part of a translation."""

import json
import os
import sys
from pathlib import Path

_rows: list[dict] = []


def _rel(p) -> str:
    try:
        return Path(p).resolve().relative_to(Path.cwd().resolve()).as_posix()
    except ValueError:
        return str(p)


def pytest_collectreport(report):
    path = getattr(report, "fspath", None) or report.nodeid.split("::")[0]
    if report.failed:
        _rows.append({"error": _rel(path), "text": str(report.longreprtext)[-4000:]})
    elif report.skipped and "::" not in report.nodeid and str(path).endswith(".py"):
        # a whole file skipped where it is collected (a platform, a missing package: importorskip): its tests are
        # still cases of the source, pytest just does not show them here
        _rows.append({"error": _rel(path), "text": "pytest skipped the whole file when it collected it: "
                      + str(getattr(report, "longrepr", ""))[-1000:]})


def pytest_collection_finish(session):
    for item in session.items:
        try:
            path, line, _ = item.reportinfo()
        except Exception:  # noqa: BLE001  (a pytest item type with no reportinfo: fall back to its path)
            path, line = item.path, None
        name = getattr(item, "originalname", None) or item.name.split("[")[0]
        _rows.append({"file": _rel(path), "line": (line + 1) if isinstance(line, int) else 0, "name": name})
    text = "".join(json.dumps(r) + "\n" for r in _rows)
    out = os.environ.get("TAK_LIST_OUT")
    if out:
        with open(out, "a") as f:
            f.write(text)
    else:
        sys.__stdout__.write(text)
