"""Helpers of test_repo_tests.py that other test files use too."""

from conftest import analysis

from helpers.kept import ROLES
from tak.core.util import write_json
from tak.run import modulesjson
from tak.source import analyze
from tak.source.analyze import keptbook

SUITE = {"path": "tests/", "lang": "c", "drives": "api", "strategy": "keep", "runner": ["cc"],
         "reason": "the repo's own tests", "confidence": "high"}


def three_modules(ws):
    """tiny-c with folders as three modules: core (called, with tests), cli (calls core), util (no test)."""
    analysis(ws, ROLES, [SUITE])
    write_json(modulesjson.modules_path(ws), {
        "modules": [{"id": "core", "paths": ["src/core/eval.c", "src/core/eval.h", "src/core/lexer.c",
                                             "src/core/lexer.h", "src/core/parser.c", "src/core/parser.h"], "loc": 300},
                    {"id": "cli", "paths": ["src/cli/main.c"], "loc": 40},
                    {"id": "util", "paths": ["src/util/x.c"], "loc": 10}],
        "edges": [{"from": "cli", "to": "core", "kind": "c-abi"}, {"from": "core", "to": "util", "kind": "c-abi"}],
        "order": ["util", "core", "cli"]})
    owners_table(ws, {"tests/test_eval.c": "core"})


def files_of_the_repo(monkeypatch, *files: str) -> None:
    """Files a test wrote into the built copy only and names as a module's: the repo's own list holds them too, as it
    does in a run (a module's files come from the analysis, which reads that list; tak/boundary/linksurface.py pairs
    an object with a file of the list)."""
    from tak.boundary import linksurface
    listed = linksurface.repo_files
    monkeypatch.setattr(linksurface, "repo_files", lambda w: [*listed(w), *files])


def owners_table(ws, placed: dict[str, str | None]):
    """The split's table of test files' modules (tak/source/analyze/owners.py), as the test-placer answered: file ->
    module."""
    analyze.owners.write_table(ws, {f: {"module": m, "by": "agent", "kind": "keep"} for f, m in placed.items()})


def baseline(ws, cases: dict[str, list[str]]):
    """The kept suite `tests/`, its baseline passed on the source: case id -> its files."""
    s = keptbook.suites(ws)[0]
    write_json(keptbook.config_path(ws, s), {"suite": "tests/", "needs": ["sh"], "cases": []})
    write_json(keptbook.baseline_path(ws, s), {"suite": "tests/", "cases": {
        i: {"check": "exit", "files": fs, "cmd": "true", "case": i, "stdout": "", "exit_code": 0}
        for i, fs in cases.items()}})
    ws.write_receipt("tests", keptbook.baseline_uid(s), True, {})
