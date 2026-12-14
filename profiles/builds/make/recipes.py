"""Files of a make build that one rule makes with one recipe run once per file: under `make -j`, the same command
runs several times at once.

Usage: python3 -I recipes.py <folder>. One finding a line: `<file> and <file> (one recipe, <makefile>:<line>)`.

Why: `a b: deps` with a recipe is not one rule making two files, it is two rules with the same recipe. A parallel make
that needs both runs the recipe twice, at once (a build tool writing both files into one folder, twice). A recipe
that names its target ($@, $*) makes a different file each time, which is fine; grouped targets (`a b &: deps`) and a
stamp file run it once.
Read here: make's own database of the folder's makefile (`make -p`, nothing built: -n -q), so every include and
variable is resolved as make sees it (the makefile's own `$(shell ...)` calls run, as with any make call). Two targets are one finding when their recipe comes from the same line of the
same makefile, their prerequisites are the same, the recipe does not name its target, they are not grouped, not
.PHONY, and neither waits for the other. Read by tak/testing/deliver/install.py through profiles/builds/make/build.toml (and
the makefiles autotools and CMake write, which are make's too).
"""

import os
import re
import subprocess
import sys
from pathlib import Path

ORIGIN = re.compile(r"^#\s+recipe to execute \(from '(.*)', line (\d+)\):")
NAMES_TARGET = re.compile(r"\$(?:[@*]|[({][@*][DF]?[)}])")


def database(folder: Path) -> str:
    """make's database of the folder's makefile, with no built-in rules; nothing is built or remade (-n -q, and
    MAKEFLAGS cleared so the parent's flags do not leak in)."""
    env = {k: v for k, v in os.environ.items() if k not in ("MAKEFLAGS", "MFLAGS", "MAKELEVEL")}
    r = subprocess.run(["make", "-p", "-n", "-q", "-r", "--no-print-directory"], cwd=folder, env=env,
                       capture_output=True, text=True, errors="replace", timeout=600, check=False)
    if "# Make data base" not in r.stdout:
        sys.exit(f"make printed no database in {folder} (exit {r.returncode}): {r.stderr[-1000:]}")
    return r.stdout


def entries(db: str):
    """(target, prerequisites, origin, recipe lines, the entry's lines) of each target of the `# Files` section; an
    empty recipe (`a b: c ;`, the old way to make several files with one run) has no recipe lines."""
    files = db.split("\n# Files\n", 1)[-1].split("\n# files hash-table stats", 1)[0]
    for block in files.split("\n\n"):
        lines = block.strip("\n").splitlines()
        if not lines or lines[0].startswith("# Not a target"):
            continue
        head = next((x for x in lines if x and not x.startswith("#")), None)
        m = re.match(r"^(.+?)::?(?:\s(.*))?$", head or "")
        if not m:
            continue
        origin, recipe = None, []
        for i, x in enumerate(lines):
            o = ORIGIN.match(x)
            if o:
                origin = (o.group(1), int(o.group(2)))
                recipe = [y for y in lines[i + 1:] if y.startswith("\t") and y.strip()]
                break
        yield m.group(1).strip(), (m.group(2) or "").split(), origin, recipe, lines


def findings(folder: Path) -> list[str]:
    db = database(folder)
    phony = set()
    by_origin: dict[tuple, list] = {}
    for target, prereqs, origin, recipe, notes in entries(db):
        if target == ".PHONY":
            phony.update(prereqs)
        if origin is None or not recipe or target.startswith(".") or "%" in target:
            continue
        if any(x.lstrip("# ").startswith("Also makes:") for x in notes):
            continue                                    # grouped targets: the recipe runs once for all
        if any(NAMES_TARGET.search(x) for x in recipe):
            continue                                    # it makes its own target: not the same work twice
        by_origin.setdefault(origin, []).append((target, prereqs))
    out = []
    for (mk, line), ts in sorted(by_origin.items()):
        ts = [t for t in ts if t[0] not in phony]
        for i, (a, pa) in enumerate(ts):
            for b, pb in ts[i + 1:]:
                if sorted(pa) == sorted(pb) and a not in pb and b not in pa:
                    out.append(f"{a} and {b} (one recipe, {mk}:{line})")
    return out


if __name__ == "__main__":
    if len(sys.argv) != 2 or not Path(sys.argv[1]).is_dir():
        sys.exit("usage: recipes.py <folder>")
    for x in findings(Path(sys.argv[1])):
        print(x)
