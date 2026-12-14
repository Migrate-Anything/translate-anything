"""The kit's files say why in their own words; they do not point at a plan's task.

The kit's development plans are not part of the kit (they are not in this repo and not in the plugin a user
installs), and a plan deletes a task once it is done. So a comment that says "agent-first task 31" or "(simplify plan
S22)" points at nothing for everyone but its writer, and soon at nothing for the writer too. The story of a change is
in its commit: `git blame` on the line finds it. A comment above a sentence of a brief keeps the error in plain words
and its two counts (how often agents decided wrong without the sentence and with it), without a plan's task number.
"""

import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WHERE = ("tak", "hooks", "workflows", "profiles", "scripts", "skills", "agents", "bin", "tests", "docs", "README.md")

# a plan's task: "S12", "S25a", "K2", "KC" right before ":" or ")" or "'s", or right after "(" (an AWS "S3, ...)" is
# neither); "O6", "O16" as a word of its own wherever it stands (a compiler's "-O2" and "/O2" are flags, "O_RDONLY"
# and "CO2" are other words); "task 31"; the plans' own names and folder
TASK = r"(?:S\d{1,2}[a-e]?|K[1-4]|KC)"
OTASK = r"O\d{1,3}[a-e]?"
POINTER = re.compile(rf"developments/|(?i:agent-first|simplify plan|codex-support|\btask \d+\b)|(?<![\w/.-]){TASK}(?=[:)]|'s\b)"
                     rf"|\({TASK}[,:)]|(?<![\w/.-]){OTASK}(?![\w.-])")


def pointers(text: str) -> list[str]:
    return [m.group(0) for m in POINTER.finditer(text)]


def test_the_pattern_finds_the_pointers_it_is_for():
    for s in ("(agent-first plan, task 12)", "# S26: was a blocking error", "advice (S10b)", "(simplify plan S22)",
              "after S17's cuts", "see developments/layout-plan.md", "(K2: the probe test", "a crash before task 5",
              "a module per program (codex-support.md C2 picks it)", "the O6 snapshot", "(task O16: written on",
              "(O7)", "O12's change", "(O32 #17)"):
        assert pointers(s), s
    for s in ("Postgres, S3, ...)", "vs SQLite, S3 vs local disk", "a task of the plan", "tasks: 3",
              'CFLAGS="-g -O2"', "-O1 -o", "cl /O2", '"-O2"', "O(n)", "ISO8601", "O_RDONLY", "H2O2", "CO2"):
        assert not pointers(s), s


def test_no_kit_file_points_at_a_plan():
    files = subprocess.run(["git", "ls-files", "--", *WHERE], cwd=ROOT, capture_output=True, text=True,
                           check=True).stdout.split()
    me = Path(__file__).resolve().relative_to(ROOT).as_posix()
    found = []
    for rel in files:
        if rel == me or not (ROOT / rel).is_file():
            continue
        try:
            text = (ROOT / rel).read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        found += [f"{rel}:{text.count(chr(10), 0, m.start()) + 1}: {m.group(0)}" for m in POINTER.finditer(text)]
    assert not found, "say why in plain words, not which plan task (git blame finds the commit):\n" + "\n".join(found)


# What stays with the kit's own developers: the dates of their runs, their notes and the tools in dev/ (left out of
# the published copy, as tests/dev/ is). A published file that names one points at nothing for its reader.
PRIVATE = re.compile(r"\b\d{1,2}/(?:1[0-2]|0?[1-9])/20\d\d\b|CLAUDE\.md|developments/|brief_trial|runlog_merge"
                     r"|smoke\.sh|scripts/snapshot\.py|fixtures/mini-wiki")
NOT_PUBLISHED = ("dev/", "tests/dev/")
# README.md is written for the release on its own; the release's own check reads it too
NOT_HERE = ("README.md", "LICENSE")


def test_the_pattern_of_private_words():
    for s in ("a run of 28/11/2026", "(CLAUDE.md, 'Changing')", "scripts/brief_trial.py", "dev/smoke.sh --cheap",
              "see developments/plan.md", "on 1/2/2027"):
        assert PRIVATE.search(s), s
    for s in ("a ratio of 3/4", "version 1.2/2026", "a 12/13/2026 date that is no day/month", "smoke test", "trial"):
        assert not PRIVATE.search(s), s


def test_no_published_file_names_what_stays_private():
    files = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True).stdout.split()
    me = Path(__file__).resolve().relative_to(ROOT).as_posix()
    found = []
    for rel in files:
        if rel == me or rel in NOT_HERE or rel.startswith(NOT_PUBLISHED) or not (ROOT / rel).is_file():
            continue
        try:
            text = (ROOT / rel).read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        found += [f"{rel}:{text.count(chr(10), 0, m.start()) + 1}: {m.group(0)}" for m in PRIVATE.finditer(text)]
    assert not found, "a published file names what is not published:\n" + "\n".join(found)
