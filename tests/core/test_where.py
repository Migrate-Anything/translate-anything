"""Give agents absolute kit-file paths in briefs so they can locate documentation directly."""
from __future__ import annotations

import re

from tak.core.util import PLUGIN_ROOT, kit_file
from tak.phases.table import brief


def test_every_brief_says_where_the_kit_is(ws):
    """The fact (the kit's path) is the brief's; the rule (where not to look) is said once, in the task every agent
    gets (tak/driver/task.py)."""
    b = brief(ws, "analyze", "analyze")
    where = b[b.index("\n## Where things are\n"):]
    assert f"`{PLUGIN_ROOT}`" in where and "Never search" not in b
    assert b.index("## Where things are") < b.index("\n## Hints\n")          # before the hints, after the work


def test_a_kit_file_is_named_by_its_whole_path():
    assert kit_file("tak/testing/kept.py") == str(PLUGIN_ROOT / "tak" / "testing" / "kept.py")
    assert (PLUGIN_ROOT / "tak" / "testing" / "kept.py").is_file()


def test_no_text_of_the_kit_points_at_a_kit_file_by_a_bare_relative_path():
    """A schema an agent must read is named with kit_file (its whole path), never as 'the docstring of tak/...'."""
    bare = re.compile(r"(docstring of|schema in|schema:)\s+(the module docstring of\s+)?tak/")
    hits = [f"{p.relative_to(PLUGIN_ROOT)}:{n}" for p in (PLUGIN_ROOT / "tak").rglob("*.py")
            for n, line in enumerate(p.read_text().splitlines(), 1) if bare.search(line)]
    assert not hits, hits


def test_the_task_names_the_kit_and_forbids_searching_the_disk():
    from tak.driver import task
    assert "Kit (read only): {kit}" in task.TEXT and "never search from /, ~ or $HOME" in task.TEXT
    assert "command -v <tool>" in task.TEXT and "per Edit" not in task.TEXT    # no tool named that some roles lack
    # each agent hands in its own words; the workflow asks for no result schema and returns no agent's words
    assert "tak say {phase} {id} --ws {ws} <<'EOF'" in task.TEXT
    js = (PLUGIN_ROOT / "workflows" / "swarm.js").read_text()
    assert "schema" not in js.split("function run(u)")[1].split("//")[0]
    assert "reports" not in js and "summary: cut(" not in js
