"""The format texts an agent reads through `tak schema <name>` (tak/testing/schemas.py).

A brief once sent its reader to the kit's own code for a format ("see the module docstring of <kit file>"), and the
agent read the code with it. These tests keep the three things that ended it: every text is there and is printed by
the command; no text names a file or a private function of the kit; no brief and no check message points at a
code file of the kit for a format.
"""
import ast
import re
from pathlib import Path

import pytest

from tak.cli import main
from tak.testing import schemas

KIT = Path(__file__).resolve().parents[2]
# a code file of the kit, as a text would name it (an example file of the user's repo, `src/app.py`, is no such path)
KIT_FILE = re.compile(r"\btak/[\w/]+\.py\b")
# a private name of the kit's code: `_run_all`, `_broken_before`
PRIVATE = re.compile(r"`_[a-z]\w*`|\(_[a-z]\w*\)")
# ceilings in bytes: each text as measured plus 15%, as a brief has one (tests/phases/test_brief_size.py). A text
# that needs more room first loses an older sentence.
MEASURED = {"difftest": 5108, "corpus": 7005, "reach": 3411, "stub": 1341, "acceptance": 12278, "kept": 5969,
            "materials": 3139, "left": 1583}


@pytest.mark.parametrize("name", list(schemas.TEXTS))
def test_a_format_text_names_no_code_of_the_kit(name):
    text = schemas.text(name)
    assert text.strip() and text.endswith("\n") and not text.startswith("\n")
    assert not KIT_FILE.findall(text), KIT_FILE.findall(text)
    assert not PRIVATE.findall(text), PRIVATE.findall(text)
    assert "docstring" not in text


def test_no_format_text_grows_past_its_ceiling():
    assert set(MEASURED) == set(schemas.TEXTS)
    got = {n: len(t.encode()) for n, t in schemas.TEXTS.items()}
    over = {n: (got[n], round(m * 1.15)) for n, m in MEASURED.items() if got[n] > round(m * 1.15)}
    assert not over, f"format texts over their ceiling (measured, ceiling): {over}; all of them now: {got}"


def test_the_command_prints_a_text_and_lists_the_names(capsys):
    assert main(["schema", "kept"]) in (0, None)
    assert capsys.readouterr().out == schemas.text("kept")
    assert main(["schema"]) in (0, None)
    assert capsys.readouterr().out.split() == list(schemas.TEXTS)
    assert main(["schema", "nope"]) == 2
    assert "difftest" in capsys.readouterr().out            # the error says which names there are


def test_a_text_that_names_another_names_one_that_is_there():
    for name, text in schemas.TEXTS.items():
        for other in re.findall(r"`tak schema\s+(\w+)`", text):
            assert other in schemas.TEXTS and other != name, (name, other)


def _texts(src: str) -> list[str]:
    """Every text of a file's code that is not a docstring (the parts of an f-string too)."""
    tree = ast.parse(src)
    docs = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and node.body:
            first = node.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant):
                docs.add(id(first.value))
    return [n.value for n in ast.walk(tree)
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docs]


def test_no_word_an_agent_reads_sends_it_to_the_kits_code_for_a_format():
    """No brief (tak/phases/**/brief_*.py) builds a path into the kit; a file of the kit that writes
    `tak schema <name>` in a message names a text that is there; and no message says "the docstring of". Not
    covered: a hint still says which file of the kit it comes from (its `source`), for a person who reads the
    book of hints."""
    for p in sorted((KIT / "tak").rglob("*.py")):
        src = p.read_text()
        texts = _texts(src)
        for t in texts:
            if t in schemas.TEXTS.values():
                continue
            for other in re.findall(r"tak schema (\w+)", t):
                assert other in schemas.TEXTS, (p, other)
            assert "docstring of" not in t, (p, t[:120])
        if p.name.startswith("brief_"):
            assert "kit_file(" not in src, p
