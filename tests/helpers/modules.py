"""Helpers of test_modules.py that other test files use too."""

import shutil

from conftest import configure

from helpers.analyze import ROLES, SPLIT, SUITES, answer, fresh, nxt, units_of
from helpers.flow import tak
from tak.core.util import read_json, write_json
from tak.source import analyze


def module_docs(ws, mid, keep):
    """CodeWiki's docs of one module: the fixture's tree with only these top-level modules."""
    d = ws.tak / "modules" / mid / "source_docs"
    shutil.copytree(ws.source_docs, d)
    tree = read_json(d / "module_tree.json")
    write_json(d / "module_tree.json", {k: v for k, v in tree.items() if k in keep})


def to_modules(ws):
    root = str(ws.root)
    fresh(ws)
    configure(ws, analyze={"module_budget": 125}, acceptance={"kind": "off"})
    tak("analyze", "facts", "--ws", root)
    nxt(ws)
    assert answer(ws, ROLES, SUITES) == 0
    assert "analyze scan-links" in nxt(ws)["cmd"]
    assert tak("analyze", "scan-links", "--ws", root) == 0
    a = nxt(ws)
    assert [u["id"] for u in units_of(a)] == ["split.root"]
    write_json(analyze.split.answer_path(ws, "root"), SPLIT)
    assert tak("verify", "split", "root", "--ws", root) == 0
    assert nxt(ws)["action"] == "review"           # the test-placer (a fake one) placed the test files
    assert tak("analyze", "approve", "--ws", root) == 0
    module_docs(ws, "core", {"Expression_Frontend", "Evaluator"})
    module_docs(ws, "cli", {"CLI"})
