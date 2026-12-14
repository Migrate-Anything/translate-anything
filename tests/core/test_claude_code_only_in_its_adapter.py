"""What is Claude Code's own stays in its adapter (no LLM).

The kit runs under more than one agent program. What is particular to one of them lives in its card
(profiles/harnesses/<name>/harness.toml) and its adapter (tak/driver/programs/claude_code.py for Claude Code); the rest of the
kit asks the adapter, through tak/driver/programs/ends.py `runtime` (the driver's reader) or tak/driver/programs/harness.py `reader`
(the reader a card names). A word of Claude Code written anywhere else is only seen to be wrong when a run of another
program walks over it. The kit once read the keys of Claude Code's log in its run log, looked for a process named
`claude` to find the driver, and tested one of Claude Code's variables in two places with two sentences.

This test reads the code (Python's `ast`) of every file of tak/ but the adapter, and holds three things:
- only tak/driver/programs/ends.py imports the adapter;
- a variable of Claude Code's (`CLAUDE_...`, `ANTHROPIC_DEFAULT_...`) is named in no string at all: the ones tak sets
  for a run's models are named by the card (`nicknames`, `compact_window`, `map_unset`; tak/driver/programs/harness.py
  `models_env`). `tak models env` once wrote three of them for the agents of every program;
- a key of Claude Code's log or transcripts (KEYS) is named in no string at all.

Not covered:
- docstrings and comments: they may say what the adapter does;
- the word `claude` in a sentence or a name: the card's name (`claude-code`), a model's (`claude-opus-...`), help
  texts, and `shutil.which("claude")` in tak/cli/doctor.py, which asks for the program CodeWiki's own provider
  calls, not the run's;
- names the kit took over as its own and writes to disk: `claude_code_version` in a run's record, and `startedAt` /
  `lastProgressAt`, the shape of an agent's end on both routes (tak/driver/programs/harness.py `end`). `queuedAt`, the time
  an agent of a workflow waits from, is not one of them: the adapter gives it as `startedAt` (`agents`);
- a reader loaded by its card's name (`importlib.import_module`): that is the way in for an agent's program;
- hooks/ and scripts/: a hook loads with the standard library alone and reads its program's own variables, and
  scripts/lib.sh starts the driver with a second copy of the card's flags
  (tests/driver/test_harness.py test_the_driver_is_started_as_the_card_starts_an_agent keeps it equal to the card).
"""
from __future__ import annotations

import ast
import functools
import re

from conftest import ROOT

ADAPTER = "tak/driver/programs/claude_code.py"
MODULE = "tak.driver.programs.claude_code"
IMPORTERS = {"tak/driver/programs/ends.py"}         # `runtime`: the one place that names the driver's reader
VARIABLE = re.compile(r"\b(?:CLAUDE|ANTHROPIC_DEFAULT)_[A-Z0-9_]+")
# keys Claude Code alone writes: of a driver's log (a workflow's agents, a result line) and of a `modelUsage` entry
KEYS = ("agentId", "durationMs", "workflow_progress", "modelUsage", "costUSD", "costBasis", "contextWindow",
        "maxOutputTokens", "total_cost_usd", "queuedAt")
KEY = re.compile(r"\b(?:" + "|".join(KEYS) + r")\b")


@functools.cache
def _files() -> dict:
    return {str(f.relative_to(ROOT)): ast.parse(f.read_text()) for f in sorted((ROOT / "tak").rglob("*.py"))
            if str(f.relative_to(ROOT)) != ADAPTER}


def _docstrings(tree: ast.AST) -> set[int]:
    out = set()
    for n in ast.walk(tree):
        if isinstance(n, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and n.body \
                and isinstance(n.body[0], ast.Expr) and isinstance(n.body[0].value, ast.Constant) \
                and isinstance(n.body[0].value.value, str):
            out.add(id(n.body[0].value))
    return out


def _strings(tree: ast.AST):
    """(line, text) of every string of the code that is not a docstring; the fixed parts of an f-string too."""
    doc = _docstrings(tree)
    for n in ast.walk(tree):
        if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in doc:
            yield n.lineno, n.value


def _imports_adapter(tree: ast.AST) -> bool:
    for n in ast.walk(tree):
        if isinstance(n, ast.Import) and any(a.name == MODULE for a in n.names):
            return True
        if isinstance(n, ast.ImportFrom) and (n.module == MODULE or (
                n.module == MODULE.rpartition(".")[0] and any(a.name == MODULE.rpartition(".")[2] for a in n.names))):
            return True
    return False


def test_only_the_drivers_reader_imports_claude_codes_adapter():
    assert (ROOT / ADAPTER).is_file()
    assert {f for f, tree in _files().items() if _imports_adapter(tree)} == IMPORTERS, (
        "a file imports tak.driver.programs.claude_code: ask the driver's reader (ends.runtime()) or the reader the run's card "
        "names (harness.reader(card))")


def test_claude_codes_variables_are_named_in_its_adapter():
    found = sorted({(f, line, m[0]) for f, tree in _files().items() for line, text in _strings(tree)
                    for m in VARIABLE.finditer(text)})
    assert not found, (f"a variable of Claude Code's named outside {ADAPTER}: {found} (move it there, or to its card: "
                       "profiles/harnesses/claude-code/harness.toml)")


def test_no_key_of_claude_codes_log_is_read_outside_its_adapter():
    found = sorted({(f, line, m[0]) for f, tree in _files().items() for line, text in _strings(tree)
                    for m in KEY.finditer(text)})
    assert not found, (f"a key of Claude Code's log or transcripts outside {ADAPTER}: {found} (the adapter gives it "
                       "under the kit's own name: `driver_run`, `agents`, `usage`)")


def test_the_three_checks_see_what_they_look_for():
    """Each reader of this file finds its thing in a made-up file, and leaves a docstring alone."""
    tree = ast.parse('"""CLAUDE_CODE_X and agentId in a docstring."""\n'
                     'from tak.driver.programs import claude_code\n'
                     'def f(a, env):\n'
                     '    """modelUsage"""\n'
                     '    return a.get("agentId"), env.get("CLAUDE_CODE_X"), f"cost {a[\'costUSD\']} of modelUsage"\n'
                     'LINE = "export ANTHROPIC_DEFAULT_OPUS_MODEL=m; ANTHROPIC_API_KEY is not Claude Code\'s"\n')
    texts = [t for _, t in _strings(tree)]
    assert _imports_adapter(tree) and not _imports_adapter(ast.parse("from tak.driver.programs import ends, codex\n"))
    assert _imports_adapter(ast.parse("def f():\n    from tak.driver.programs.claude_code import parse_log\n"))
    assert sorted(m[0] for t in texts for m in VARIABLE.finditer(t)) == ["ANTHROPIC_DEFAULT_OPUS_MODEL", "CLAUDE_CODE_X"]
    assert sorted(m[0] for t in texts for m in KEY.finditer(t)) == ["agentId", "costUSD", "modelUsage"]
