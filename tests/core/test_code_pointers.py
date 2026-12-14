"""A comment, a docstring or a help text that names a file of the kit names one that is there.

Code moves: a function goes to another module, a file becomes a package. The words that pointed at the old place are
not code, so nothing fails, and a reader of `tak init -h` or of a profile's comment looks for a file that is gone
(26 comments in `profiles/` and a dozen in `tak/` did, after a month of moves). A pointer has two forms here:
`tak/<path>.py`, which must be a file, and `tak/<path>.py <name>` (or with the name in brackets or backquotes), where
the name must be made in that file (a `def`, a `class`, or a value given a name) when it looks like a name of
code (it has a `_`, or is all capitals).
"""

import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WHERE = ("tak", "hooks", "workflows", "profiles", "scripts", "skills", "agents", "bin")

FILE = re.compile(r"(?<![\w./-])tak/[\w/]+\.py\b")
# the name after a file: ` name`, ` (name)`, ` `name``; only a name of code is checked (prose follows many a file)
NAME = re.compile(r"[ \n#]*[(`]?([A-Za-z_][A-Za-z0-9_]*)(?!\w|\.\w)")


def code_name(word: str) -> bool:
    return ("_" in word.strip("_") or (word.isupper() and len(word) > 2)) and not word.startswith("__")


def broken(text: str, root: Path = ROOT) -> list[str]:
    out = []
    for m in FILE.finditer(text):
        f = root / m.group(0)
        if not f.is_file():
            out.append(f"{m.group(0)}: no such file")
        elif (n := NAME.match(text, m.end())) and code_name(n.group(1)) and not re.search(
                rf"^\s*(?:(?:def|class)\s+{n.group(1)}\b|{n.group(1)}\s*(?::[^=\n]*)?=)", f.read_text(encoding="utf-8"), re.MULTILINE):
            out.append(f"{m.group(0)} {n.group(1)}: the file makes no such name")
    return out


def test_the_reader_finds_a_file_that_is_gone_and_a_name_that_moved(tmp_path):
    (tmp_path / "tak" / "core").mkdir(parents=True)
    (tmp_path / "tak" / "core" / "git.py").write_text("IDENT = []\ndef kit_mark():\n    pass\n")
    for s in ("see tak/core/gone.py", "(tak/core/git.py lost_name)", "tak/core/git.py (lost_name)",
              "tak/core/git.py `NOPE`", "in\n# tak/core/git.py lost_name"):
        assert broken(s, tmp_path), s
    for s in ("see tak/core/git.py", "tak/core/git.py kit_mark", "tak/core/git.py (IDENT)", "tak/core/git.py reads it",
              "tak/core/git.py: a commit", "tak/core/git.py). A run", "tests/tak/core/gone.py",
              "tak/core/git.py lost_name.json"):
        assert not broken(s, tmp_path), s


def test_every_file_of_the_kit_a_comment_names_is_there():
    files = subprocess.run(["git", "ls-files", "--", *WHERE], cwd=ROOT, capture_output=True, text=True,
                           check=True).stdout.split()
    found = []
    for rel in files:
        if not (ROOT / rel).is_file():
            continue
        try:
            text = (ROOT / rel).read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        found += [f"{rel}: {b}" for b in broken(text)]
    assert not found, "these words point at a place of the kit that is not there (name where it is now):\n" + \
        "\n".join(found)
