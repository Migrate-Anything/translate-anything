"""The names an object file or a library holds, read from `nm -P`: one reader for every place tak lists
them (the old build's link surface, its exports, the target's static library, a shared library's exports and
imports, an acceptance snippet's calls).

The boundary profiles ask nm
for its POSIX format (`-P`): one symbol a line, `<name> <type> [<value> [<size>]]`, the name first, whole (a C++
name nm -C demangles has spaces). An archive's member lines (`lib.a[x.o]:`) are left out, as is a symbol version
after `@` (`malloc@GLIBC_2.2.5`: no C or C++ name holds a `@`). The prefix the platform puts before every C name
(Mach-O's `_`) is the compiler's answer, tak/boundary/probe.py, taken off once: `__x` on Mach-O is `_x`.

Why this reader is Python of the kit and no script beside a card, as the readers of other tools are: the line form
is POSIX's, not one tool's (a card's command must print it; a line of another form is an error that says so), and
the old build's link surface asks twice for every object file, so a script would start two more processes per
object of the repo.
"""

from __future__ import annotations

import re

from tak.core.util import run_proc

# non-greedy name: the first split after which the line is exactly a type letter and up to two hex numbers (nm -P
# does not pad the value: `x B a 4`)
LINE = re.compile(r"^(?P<name>.+?) (?P<type>[A-Za-z?-])(?: [0-9a-fA-F]+){0,2}\s*$")
# what a BSD-format line (`<value> <type> <name>`, `         U <name>`) leaves as a "name" when its own name is one
# letter: no symbol name starts with a blank or is a number and a type letter
BSD = re.compile(r"^\s|^[0-9a-fA-F]+ [A-Za-z?-]$")


def parse(text: str) -> tuple[list[str], list[str]]:
    """nm -P's output -> (names, lines it could not read). Archive member lines and empty lines are no symbol."""
    names, bad = [], []
    for line in text.splitlines():
        s = line.rstrip()
        if not s.strip() or s.endswith(":"):
            continue
        m = LINE.match(s)
        if m is None or BSD.search(m["name"]):
            bad.append(s)
            continue
        names.append(m["name"].split("@", 1)[0])
    return names, bad


def read(cmd: str, prefix: str = "") -> dict:
    """Run a symbol-listing command: {"names": set, "ok": exit 0, "error": its stderr or the lines it printed that
    are no symbol line ('' when none)}. `prefix` is taken off a name once."""
    r = run_proc(cmd, shell=True, errors="replace")
    names, bad = parse(r.stdout)
    if prefix:
        names = [n.removeprefix(prefix) for n in names]
    err = "" if r.returncode == 0 else (r.stderr or r.stdout).strip()[-500:]
    if bad and not err:
        err = (f"{len(bad)} lines are no `<name> <type> [<value> [<size>]]` line (is the command nm -P?): "
               + "; ".join(bad[:3]))
    return {"names": set(names) - {""}, "ok": r.returncode == 0, "error": err}
