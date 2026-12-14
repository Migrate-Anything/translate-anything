"""Files of a CMake build (Makefiles generator) that two targets each have a rule for, while nothing orders the two.

Usage: python3 -I parallel.py <build folder>. One finding a line: `<file> (built by <target dir> and <target dir>)`.

Why: a target that names another target's custom command OUTPUT in its own DEPENDS or SOURCES does not wait for that
target. CMake copies the command's rule into the second target's makefile (<dir>/CMakeFiles/<t>.dir/build.make), so
`make -j` may run the command twice at once, into the same files. add_dependencies(<t> <owner>) orders the two
(CMakeFiles/Makefile2 then says `<t>.dir/all: <owner>.dir/all`) and the copy is never run.
Read here: the order between targets in Makefile2, followed through (A needs B, B needs C: A and C are ordered), and
every rule with a recipe of each target's build.make. No Makefile2 (Ninja and the other generators): nothing to say.
Read by tak/testing/deliver/install.py through profiles/builds/cmake/build.toml.
"""

import re
import sys
from pathlib import Path

# a rule line: its targets (a backslash escapes a space or a colon in a path), then `:` or `::`
RULE = re.compile(r"^((?:[^:\\\s]|\\.)(?:[^:\\]|\\.)*?)\s*::?(?:\s|$)")


def _heads(line: str) -> list[str]:
    m = RULE.match(line)
    if not m:
        return []
    return [h.replace("\\ ", " ").replace("\\:", ":").replace("$$", "$")
            for h in re.split(r"(?<!\\)\s+", m.group(1).strip()) if h]


def recipes(build_make: Path) -> set[str]:
    """The files build.make has a rule with a recipe for: a rule line followed (blank and comment lines aside) by a
    line that starts with a tab. Pattern rules, special targets (.PHONY ...) and make variables left out."""
    lines = build_make.read_text(encoding="utf-8", errors="replace").splitlines()
    out = set()
    for i, line in enumerate(lines):
        if not line or line[0] in "\t#" or line.startswith((".", "$(")):
            continue
        heads = [h for h in _heads(line) if "%" not in h and not h.startswith(".")]
        if not heads:
            continue
        for nxt in lines[i + 1:]:
            if nxt.startswith("\t"):
                out.update(heads)
                break
            if nxt.strip() and not nxt.lstrip().startswith("#"):
                break
    return out


def order(makefile2: Path) -> dict[str, set[str]]:
    """Target dir -> the target dirs it waits for, directly or through others (`<a>.dir/all: <b>.dir/all`)."""
    direct: dict[str, set[str]] = {}
    for line in makefile2.read_text(encoding="utf-8", errors="replace").splitlines():
        if line.startswith("\t") or "/all" not in line:
            continue
        heads = _heads(line)
        if len(heads) != 1 or not heads[0].endswith(".dir/all"):
            continue
        rest = line[RULE.match(line).end():].split()
        a = heads[0][:-len("/all")]
        direct.setdefault(a, set()).update(d[:-len("/all")] for d in rest if d.endswith(".dir/all"))
    closed: dict[str, set[str]] = {}
    for a, deps in direct.items():
        seen, todo = set(), list(deps)
        while todo:
            b = todo.pop()
            if b not in seen:
                seen.add(b)
                todo += direct.get(b, ())
        closed[a] = seen
    return closed


def clashes(folder: Path) -> list[str]:
    mk2 = folder / "CMakeFiles" / "Makefile2"
    if not mk2.is_file():
        return []
    waits = order(mk2)
    owners: dict[str, list[str]] = {}
    for bm in sorted(folder.rglob("CMakeFiles/*.dir/build.make")):
        owner = bm.parent.relative_to(folder).as_posix()
        for f in recipes(bm):
            owners.setdefault(f, []).append(owner)
    out = []
    for f, dirs in sorted(owners.items()):
        for i, a in enumerate(dirs):
            for b in dirs[i + 1:]:
                if b not in waits.get(a, ()) and a not in waits.get(b, ()):
                    out.append(f"{f} (built by {a} and {b})")
    return out


if __name__ == "__main__":
    if len(sys.argv) != 2 or not Path(sys.argv[1]).is_dir():
        sys.exit("usage: parallel.py <build folder>")
    for x in clashes(Path(sys.argv[1])):
        print(x)
