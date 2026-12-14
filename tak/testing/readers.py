"""Every reader tak has, in one table.

A reader is how tak reads what a command printed (tak/run/recipe.py): a test reader reads a test runner's output into
test results, a list reader reads a list command's output into the tests the runner sees, a build reader reads a
build's output into its errors. Each kind lives next to the code that uses it (tak/testing/translated/junit.py TEST_PARSERS,
tak/testing/translated/testmap.py and sourcelist.py PARSERS, tak/run/build.py BUILD_READERS); this table is read from those
dicts, so `tak parse`, the recipe-writer's brief and the recipe's check know the same names, and a reader added to
one of the dicts is in all of them. (The check of a profile's table runs under all of them and has the names typed
once more, tak/profiles/readernames.py; a test holds them equal to this table.)

A list reader may read a second command besides its own (`list_tests.targets`: the targets of a cargo build, the
packages of a Go module, the test files node loads): the NEEDS dict next to the readers says which and what it
prints. The brief shows it with the name, and `tak verify recipe` sends back a recipe that names such a reader without
it (`missing`), the same in every mode: a profile's draft is not the only place the writer learns it.
"""
from __future__ import annotations

from tak.profiles import readernames
from tak.run import build
from tak.run.build import BUILD_READERS
from tak.testing.translated import sourcelist, testmap
from tak.testing.translated.junit import TEST_PARSERS

KINDS = {"test": ("test.reader", "a test runner's output, read as test results"),
         "list": ("list_tests.reader", "a list command's output, read as the tests the runner sees, none run"),
         "build": ("build.reader", "a build's output, read as its errors [{file, line, level, text}]"),
         "packages": ("packages.reader", ("a package list's output, read as the packages the code uses "
                                          "{packages: [{name, version?, file?, direct?}]}"))}


def _needs(kind: str, side: str) -> dict:
    """{reader: {key next to it: what that command prints}}: what a reader of this kind and side reads besides its
    command's output (testmap.NEEDS, sourcelist.NEEDS)."""
    if kind != "list":
        return {}
    return getattr(testmap if side == "target" else sourcelist, "NEEDS", {})


def table() -> list[dict]:
    """[{name, kind, sides, needs?}]: every reader tak has; `needs`: {side: {key: what it prints}}, the commands next
    to the reader that it reads too."""
    rows: dict[tuple, dict] = {}

    def add(names, kind, side):
        for n in names:
            row = rows.setdefault((n, kind), {"name": n, "kind": kind, "sides": []})
            row["sides"].append(side)
            if need := _needs(kind, side).get(n):
                row.setdefault("needs", {})[side] = need

    add(TEST_PARSERS, "test", "target")
    add(TEST_PARSERS, "test", "source")
    add(testmap.PARSERS, "list", "target")
    add(sourcelist.PARSERS, "list", "source")
    add(BUILD_READERS, "build", "target")
    add(readernames.PACKAGE_READERS, "packages", "target")
    return list(rows.values())


def find(name: str) -> dict | None:
    return next((r for r in table() if r["name"] == name), None)


def names(kind: str, side: str | None = None) -> list[str]:
    return [r["name"] for r in table() if r["kind"] == kind and (side is None or side in r["sides"])]


def help_text(side: str) -> str:
    """The readers of a side, by kind, for the recipe-writer's brief."""
    def word(n: str, need: dict, parent: str) -> str:
        if n == "regex":
            return '`{"regex": "<(?P<file>) (?P<line>) (?P<text>)>", "levels"?}`'
        return f"`{n}`" + "".join(f" (with `{parent}.{k}`: a command that prints {v})" for k, v in need.items())

    out = []
    for kind, (field, what) in KINDS.items():
        if ns := names(kind, side):
            needs = _needs(kind, side)
            out.append(f"- `{field}` ({what}): " + ", ".join(
                word(n, needs.get(n) or {}, field.rsplit(".", 1)[0]) for n in ns))
    return "\n".join(out)


def missing(side: str, rec: dict) -> list[str]:
    """A reader the recipe names that reads a second command (`needs`) the recipe does not give: the next step cannot
    run it. Each one, with what the command prints; a {"cmd"} reader needs none."""
    out = []
    for kind, (field, _) in KINDS.items():
        parent = field.rsplit(".", 1)[0]
        obj = rec
        for k in parent.split("."):
            obj = obj.get(k) if isinstance(obj, dict) else None
        r = obj.get("reader") if isinstance(obj, dict) else None
        if not isinstance(r, str):
            continue
        for k, what in (_needs(kind, side).get(r) or {}).items():
            if not (isinstance(obj.get(k), str) and obj[k].strip()):
                out.append(f"`{field}` is `{r}`, which also reads `{parent}.{k}`: a command that prints {what}. Give "
                           f"`{parent}.{k}`, or another reader (a {{\"cmd\": \"<your reader>\"}} needs none)")
    return out


def unknown(side: str, rec: dict) -> list[str]:
    """The readers a recipe names (not a {"cmd"}, not a {"regex"}) that tak does not have, with the names it has."""
    out = []
    for kind, (field, _) in KINDS.items():
        r = rec
        for k in field.split("."):
            r = r.get(k) if isinstance(r, dict) else None
        if isinstance(r, str) and r and r not in (have := names(kind, side)):
            out.append(f"`{field}` is `{r}`, a reader tak does not have for the {side}: it has "
                       + (", ".join(have) or "none") + "; or give {\"cmd\": \"<your reader>\"}")
    return out


def read_list(ws, name: str, text: str) -> dict:
    """A list reader on a list command's output, with no file of the repo known yet: the common form, the status
    left out (a test's `file` when the reader gives it without the repo's files)."""
    if name in testmap.PARSERS:
        got = testmap.PARSERS[name][2](ws, {}, text)
        tests = [{"name": t["name"], **({"file": t["file"]} if t.get("file") else {})}
                 for t in got.get("tests") or [] if not t.get("ignored")]
    else:
        got = sourcelist.PARSERS[name][1](ws, {"src": str(ws.source), "env": ""}, [], text)
        tests = [{"name": t["name"], **({"file": t["file"]} if t.get("file") else {}),
                  **({"line": t["line"]} if t.get("line") else {})} for t in got.get("tests") or []]
    return {"tests": tests}


def read_build(ws, name: str, text: str, regex: str = "") -> list[dict]:
    """A build reader on a build's output: [{file, line, level, text}]."""
    if name == "regex":
        return build.parse_regex(ws, regex, text)
    if name.startswith(build.CMD):
        return build.parse_by_command(ws, name[len(build.CMD):], text, "")
    return build.parse_text(ws, text)
