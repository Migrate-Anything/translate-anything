"""Where the kit's import statements sit: at the top of the file, and never in a circle.

An import at the top of a file tells a reader what the file needs, and a wrong name in it fails the moment the file
loads. An import inside a function hides both: the kit once had 1,446 of them, `tak/core` called up into `driver`,
`source` and `testing` without anyone seeing it, and a misspelt name only showed when that one branch ran in a real
run. They were lifted, and then the kit's folders were put in one order (`LAYERS`), so that a folder can be read
and tested with the folders under it and nothing else. This test keeps both. What it holds:
- the imports at the top of the kit's files form no circle;
- an import of a kit module inside a function is there for a reason this test can check: at the top it would close a
  circle (the comment above it names the way back);
- their number does not grow (`CEILING`);
- no import of the standard library sits inside a function, and the kit imports nothing else but the packages of
  `OPTIONAL`, which it must load without;
- `tak.core.syntax` loads neither the workspace nor the profiles (tests/conftest.py imports it before it points the
  kit at the suite's own profiles and registry);
- every file is in a layer (`LAYERS`, lowest first: a layer is a folder of the kit), and no file imports a file of
  a higher layer, at the top or inside a function;
- a module's name written as a string (`"tak.testing.kept"` in a table that `importlib` reads) counts as an import
  of that module, and a name built from a text that starts `tak.<package>.` sits in a file of that package;
- a package's `__init__.py` imports nothing, but for the packages of `IMPORT_ALL`.

The model (`shape`), read from the files with `ast` and never by importing `tak`:
- an import is "at the top" when no function holds it (a class body or a top-level `if` or `try` is the top);
- a file that imports `tak.p.x` from outside the package `tak.p` also loads `tak/p/__init__.py`, and with it all
  that file imports (five packages of the kit import every part of theirs there). A file inside `tak.p` does not:
  its package is already loading when it runs;
- `importlib.import_module("...")` is a call, not an import statement, and is not read here.

Not covered: `hooks/`, `scripts/` and `tests/` (a hook must load with nothing but the standard library; a script
sets its environment before it imports the kit). A name imported at the top that a test replaces in its own module
(`monkeypatch.setattr(cards, "load_boundary", ...)`): the importing file keeps the real one, so such a name is
called through its module (`cards.load_boundary(...)`); no test here can tell which names those are.
"""

import ast
import functools
import itertools
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
KIT = "tak"
# Imports of a kit module inside a function, counted by statement. Every one left would close a circle at the top,
# between two files of one folder. The number only goes down: when a circle opens, the test below says which
# import to lift, and this number follows. (No name has to be imported where it is used because its value changes
# while a command runs: the one that did, the profiles folder, is asked from tak/profiles/folder.py.)
CEILING = 33
# packages the kit works without: imported where they are used, inside a `try`
OPTIONAL = {"tree_sitter", "tree_sitter_language_pack"}
# the start of a module's name that code builds: f"tak.driver.{name}" -> "tak.driver"
BUILT_NAME = re.compile(r"(tak(?:\.\w+)+)\.$")

# The layers of the kit, lowest first. A file may import files of its own layer and of the layers under it, and of
# no layer above: not at the top, not inside a function, not by a name in a string. Each layer is named by the
# starts of its modules' names (a folder of the kit); the longest start that fits a module wins.
LAYERS: tuple[tuple[str, tuple[str, ...]], ...] = (
    # small helpers that know nothing of a run
    ("core", ("tak.core",)),
    # the language profiles
    ("profiles", ("tak.profiles",)),
    # the workspace and the run's books
    ("run", ("tak.run",)),
    # reading the old repo
    ("source", ("tak.source",)),
    # the plan, and who owns which file
    ("units", ("tak.units",)),
    # old and new code side by side
    ("boundary", ("tak.boundary",)),
    # the measures, and reading the new code
    ("testing", ("tak.testing",)),
    # sending work to agents
    ("driver", ("tak.driver",)),
    # what every phase's brief and step share
    ("phases/common", ("tak.phases.common",)),
    # one folder a group of phases, in the order a run goes through them: a later one may import an earlier one
    ("phases/analyze", ("tak.phases.analyze",)),
    ("phases/gen", ("tak.phases.gen",)),
    ("phases/deps", ("tak.phases.deps",)),
    ("phases/build", ("tak.phases.build",)),
    ("phases/measure", ("tak.phases.measure",)),
    ("phases/modules", ("tak.phases.modules",)),
    ("phases/finish", ("tak.phases.finish",)),
    # every kind of unit and every phase's step, put together; then the loop of `tak next`
    ("phases/table", ("tak.phases.table", "tak.phases.loops")),
    ("phases/machine", ("tak.phases.machine",)),
    # the `tak` commands, the runner's loop, status and REPORT.md
    ("cli", ("tak.cli", "tak.__main__")),
)
BELOW_ALL = ("tak", "tak.phases")       # package files that hold nothing: under every layer
# packages whose `__init__.py` imports their parts (callers reach a part through the package), and the parser's
IMPORT_ALL = {"tak.source.analyze", "tak.testing.deliver", "tak.testing.acceptance", "tak.cli"}


@dataclass(frozen=True)
class Body:
    """One import statement inside a function."""
    module: str                         # the file's module name
    line: int
    kit: tuple[str, ...]                # the kit modules it loads
    names: tuple[str, ...]              # "tak.x.y.name" for each name that is not a module
    foreign: tuple[str, ...]            # the first word of each module that is not the kit's


@dataclass
class Shape:
    files: dict[str, str]                                           # module name -> its path
    top: dict[str, dict[str, int]] = field(default_factory=dict)    # module -> {kit module it imports at the top: line}
    body: list[Body] = field(default_factory=list)
    foreign_top: dict[str, set[str]] = field(default_factory=dict)  # module -> first words of the other imports
    named: dict[str, dict[str, int]] = field(default_factory=dict)  # module -> {kit module named in a string: line}
    built: list[tuple[str, int, str]] = field(default_factory=list)  # (module, line, "tak.p") of f"tak.p.{...}"

    def links(self, module: str, target: str) -> set[str]:
        """What `module` loads when it imports `target`: the target and each package above it that `module` is
        not inside."""
        out, parts = {target}, target.split(".")
        for i in range(1, len(parts)):
            above = ".".join(parts[:i])
            if above in self.files and module != above and not module.startswith(above + "."):
                out.add(above)
        return out - {module}

    def graph(self) -> dict[str, dict[str, tuple[int, str]]]:
        """module -> {module it loads at the top: (line, the name the statement wrote)}."""
        g: dict[str, dict[str, tuple[int, str]]] = {m: {} for m in self.files}
        for m, targets in self.top.items():
            for t, line in targets.items():
                for x in self.links(m, t):
                    g[m].setdefault(x, (line, t))
        return g


def _name(path: str) -> str:
    parts = list(Path(path).with_suffix("").parts)
    return ".".join(parts[:-1] if parts[-1] == "__init__" else parts)


def shape(sources: dict[str, str]) -> Shape:
    """The imports of the files `sources` (path from the repo's root -> text)."""
    files = {_name(p): p for p in sources}
    sh = Shape(files)

    def read(node: ast.stmt, module: str) -> tuple[list[str], list[str], list[str]]:
        kit, names, foreign = [], [], []
        if isinstance(node, ast.Import):
            for a in node.names:
                (kit if a.name.split(".")[0] == KIT else foreign).append(a.name if a.name.split(".")[0] == KIT
                                                                        else a.name.split(".")[0])
            return kit, names, foreign
        assert not node.level, f"{files[module]}:{node.lineno}: a relative import; write the module's full name"
        base = node.module or ""
        if base.split(".")[0] != KIT:
            return kit, names, [base.split(".")[0]]
        for a in node.names:
            if f"{base}.{a.name}" in files:
                kit.append(f"{base}.{a.name}")
            else:
                kit.append(base)
                names.append(f"{base}.{a.name}")
        return kit, names, foreign

    def walk(node: ast.AST, module: str, inside: bool) -> None:
        for ch in ast.iter_child_nodes(node):
            if isinstance(ch, (ast.Import, ast.ImportFrom)):
                kit, names, foreign = read(ch, module)
                if inside:
                    sh.body.append(Body(module, ch.lineno, tuple(dict.fromkeys(kit)), tuple(names), tuple(foreign)))
                else:
                    for t in kit:
                        assert t in files, f"{files[module]}:{ch.lineno}: {t} is no file of the kit"
                        sh.top.setdefault(module, {}).setdefault(t, ch.lineno)
                    sh.foreign_top.setdefault(module, set()).update(foreign)
            walk(ch, module, inside or isinstance(ch, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)))

    for path, text in sources.items():
        tree, module = ast.parse(text, path), _name(path)
        walk(tree, module, False)
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value in files \
                    and node.value != KIT:
                sh.named.setdefault(module, {}).setdefault(node.value, node.lineno)
            elif isinstance(node, ast.JoinedStr) and node.values and isinstance(node.values[0], ast.Constant) \
                    and (m := BUILT_NAME.match(str(node.values[0].value))):
                sh.built.append((module, node.lineno, m.group(1)))
    return sh


def path_between(g: dict[str, dict], a: str, b: str) -> list[str] | None:
    """A chain of top imports from `a` to `b` (both ends in it), or None."""
    prev, todo = {a: ""}, [a]
    while todo:
        x = todo.pop()
        if x == b:
            out = []
            while x:
                out.append(x)
                x = prev[x]
            return out[::-1]
        for y in sorted(g.get(x, ()), reverse=True):
            if y not in prev:
                prev[y] = x
                todo.append(y)
    return None


def a_cycle(sh: Shape) -> list[str] | None:
    """One circle of top imports (first module repeated at the end), or None."""
    g = sh.graph()
    for m in sorted(g):
        for t in sorted(g[m]):
            back = path_between(g, t, m)
            if back:
                return [m, *back]
    return None


def closes(sh: Shape, g: dict[str, dict], module: str, target: str) -> list[str] | None:
    """The circle that an import of `target` at the top of `module` would close, or None."""
    for x in sorted(sh.links(module, target)):
        back = path_between(g, x, module)
        if back:
            return [module, *back]
    return None


def _told(sh: Shape, cycle: list[str]) -> str:
    g = sh.graph()
    lines = []
    for a, b in itertools.pairwise(cycle):
        line, wrote = g[a][b]
        lines.append(f"  {sh.files[a]}:{line} imports {wrote}" + ("" if wrote == b else f", which loads {sh.files[b]}"))
    return "\n".join(lines)


@functools.cache
def kit() -> Shape:
    return shape({p.relative_to(ROOT).as_posix(): p.read_text() for p in sorted((ROOT / KIT).rglob("*.py"))})


FAKE = {
    "tak/__init__.py": "",
    "tak/a.py": "import re\nfrom tak.p import x\n",
    "tak/p/__init__.py": "from tak.p import x, y  # noqa: F401\n",
    "tak/p/x.py": "from tak.p import y\nfrom tak.p.y import late\n",
    "tak/p/y.py": "def late():\n    import json\n    from tak import a\n    from tak.a import thing\n",
}


def test_the_model_reads_a_package_that_imports_its_own_parts():
    sh = shape(FAKE)
    g = sh.graph()
    assert set(g["tak.a"]) == {"tak.p.x", "tak.p"}                      # from outside: the part and its package
    assert set(g["tak.p.x"]) == {"tak.p.y"}                             # from inside: the part only
    assert set(g["tak.p"]) == {"tak.p.x", "tak.p.y"}
    assert a_cycle(sh) is None
    assert [(b.module, b.kit, b.names, b.foreign) for b in sh.body] == [
        ("tak.p.y", (), (), ("json",)), ("tak.p.y", ("tak.a",), (), ()), ("tak.p.y", ("tak.a",), ("tak.a.thing",), ())]
    assert sh.foreign_top["tak.a"] == {"re"}
    # y's import of a, lifted to the top, would close a circle through the package's own file
    assert closes(sh, g, "tak.p.y", "tak.a") == ["tak.p.y", "tak.a", "tak.p", "tak.p.y"]
    assert closes(sh, g, "tak.a", "tak.p.y") is None


def test_the_model_finds_a_circle_and_says_where():
    sh = shape({**FAKE, "tak/p/y.py": "from tak import a\n"})
    cycle = a_cycle(sh)
    assert cycle and cycle[0] == cycle[-1] and {"tak.a", "tak.p.y"} <= set(cycle)
    told = _told(sh, cycle)
    assert "tak/p/y.py:1 imports tak.a" in told and "tak/a.py:2 imports tak.p.x, which loads tak/p/__init__.py" in told


def test_no_import_circle_at_the_top_of_the_kits_files():
    sh = kit()
    cycle = a_cycle(sh)
    assert not cycle, ("these imports at the top of the kit's files form a circle, so which file loads first decides "
                       "whether a name exists yet:\n" + _told(sh, cycle) + "\nMove the import of the lower module "
                       "(the one the others are built on) into the function that uses it, with a comment that says "
                       "which file imports back; or move the shared code down to a module both can import.")


def test_an_import_inside_a_function_would_close_a_circle_at_the_top():
    sh = kit()
    g = sh.graph()
    bad = []
    for b in sh.body:
        bad += [f"  {sh.files[b.module]}:{b.line} imports {t}" for t in b.kit if not closes(sh, g, b.module, t)]
    assert not bad, ("these imports sit inside a function, and no file they load imports the file back, so nothing "
                     "keeps them from the top:\n" + "\n".join(bad) + "\nPut each at the top of its file (and take "
                     "away the comment above it that names a way back, if it has one).")


def test_the_imports_inside_functions_do_not_grow():
    n = sum(1 for b in kit().body if b.kit)
    assert n <= CEILING, (f"{n} statements import a kit module inside a function; there were {CEILING}. A new one is "
                          "right only when the top would close a circle: then move the shared code to a module both "
                          "files can import, or raise CEILING in the same commit and say which circle it is.")


def test_the_standard_library_is_imported_at_the_top_and_nothing_else_is_needed():
    sh = kit()
    inside = [f"  {sh.files[b.module]}:{b.line} imports {w}" for b in sh.body for w in b.foreign
              if w in sys.stdlib_module_names]
    assert not inside, "standard-library imports inside a function (put them at the top):\n" + "\n".join(inside)
    other = [f"  {sh.files[b.module]}:{b.line} imports {w}" for b in sh.body for w in b.foreign
             if w not in sys.stdlib_module_names and w not in OPTIONAL]
    other += [f"  {sh.files[m]} imports {w} at its top" for m, ws in sorted(sh.foreign_top.items()) for w in sorted(ws)
              if w not in sys.stdlib_module_names]
    assert not other, ("the kit runs on the standard library alone (tak/__init__.py); a package it can do without "
                       "is imported inside a function, in a `try`, and named in OPTIONAL:\n" + "\n".join(other))


def test_the_parser_loads_without_the_workspace_and_the_profiles():
    """tests/conftest.py imports tak.core.syntax first, to see that tree-sitter works, and only then points
    TAK_PROFILES_DIR and TAK_REGISTRY at the suite's own folders. tak/profiles/folder.py and tak/run/registry.py
    read those two when they load: loaded by that first import, they would keep the kit's profiles and the user's
    registry for the whole suite."""
    g = kit().graph()
    for early in ("tak.profiles.folder", "tak.run.registry"):
        way = path_between(g, "tak.core.syntax", early)
        assert not way, f"tak.core.syntax loads {early} ({' > '.join(way)}): see this test's docstring"


def layer_of(module: str) -> int | None:
    """The place of `module`'s layer in LAYERS (-1: under every layer), or None when no row names it."""
    if module in BELOW_ALL:
        return -1
    best, at = "", None
    for i, (_, starts) in enumerate(LAYERS):
        for s in starts:
            if (module == s or module.startswith(s + ".")) and len(s) > len(best):
                best, at = s, i
    return at


def upward(sh: Shape) -> tuple[list[str], list[str]]:
    """The imports that go up a layer: (the links at the top of files, the statements inside functions and the
    names in strings), each as one line of text."""
    def up(a: str, b: str) -> str | None:
        if sh.files[b].endswith("__init__.py") and b not in IMPORT_ALL:
            return None                 # a package file that imports nothing: loading it loads no layer
        la, lb = layer_of(a), layer_of(b)
        return f"({LAYERS[la][0]} -> {LAYERS[lb][0]})" if lb > la else None

    top = [f"  {sh.files[m]}:{line} imports {wrote}" + ("" if wrote == t else f", which loads {sh.files[t]}")
           + f"   {way}"
           for m, targets in sorted(sh.graph().items()) for t, (line, wrote) in sorted(targets.items())
           if (way := up(m, t))]
    inside = []
    for b in sh.body:
        ways = {w for t in b.kit for x in sh.links(b.module, t) if (w := up(b.module, x))}
        if ways:
            inside.append(f"  {sh.files[b.module]}:{b.line} imports {', '.join(b.kit)}   {' '.join(sorted(ways))}")
    for m, names in sorted(sh.named.items()):
        inside += [f"  {sh.files[m]}:{line} names {t} in a string   {way}"
                   for t, line in sorted(names.items()) if (way := up(m, t))]
    return top, inside


HOW = ("Move the function that needs it up to a file of that layer, pass the value in from the caller, or move the "
       "small reader it calls down. An import inside a function is no way round: it is counted the same.")


def test_the_model_reads_a_modules_name_in_a_string():
    sh = shape({**FAKE, "tak/a.py": 'import importlib\nBOOK = "tak.p.y"\n\ndef f(n):\n'
                                    '    return importlib.import_module(f"tak.p.{n}")\n'})
    assert sh.named == {"tak.a": {"tak.p.y": 2}}
    assert sh.built == [("tak.a", 5, "tak.p")]


def test_every_file_is_in_a_layer():
    none = sorted(sh_file for m, sh_file in kit().files.items() if layer_of(m) is None)
    assert not none, "these files are in no layer of LAYERS; give each one:\n  " + "\n  ".join(none)
    names = [n for n, _ in LAYERS]
    starts = [s for _, ss in LAYERS for s in ss]
    assert len(set(names)) == len(names) and len(set(starts)) == len(starts)
    gone = sorted(s for s in starts if not any(m == s or m.startswith(s + ".") for m in kit().files))
    assert not gone, f"LAYERS names modules the kit no longer has (take them out): {gone}"


def test_no_import_goes_up_a_layer():
    top, inside = upward(kit())
    order = " < ".join(n for n, _ in LAYERS)
    assert not top and not inside, (f"these imports go up a layer (LAYERS, lowest first: {order}):\n"
                                    + "\n".join(top + inside) + "\n" + HOW)


def test_an_import_inside_a_function_is_of_the_files_own_layer():
    """What is left inside functions are circles between files of one folder (the measures call each other, the
    workspace and its warnings book): none reaches another top-level package."""
    sh = kit()
    far = [f"  {sh.files[b.module]}:{b.line} imports {', '.join(b.kit)}" for b in sh.body
           if any(t.split(".")[:2] != b.module.split(".")[:2] for t in b.kit)]
    assert not far, "imports inside a function that leave their package:\n" + "\n".join(far)


def test_a_modules_name_is_built_in_its_own_package():
    """`importlib.import_module(f"tak.driver.{name}")` loads a file the model cannot name. It is in no layer above
    the file that loads it when both are in one package."""
    bad = [f"  {kit().files[m]}:{line} builds a name of {pkg}" for m, line, pkg in kit().built
           if not (m == pkg or m.startswith(pkg + "."))]
    assert not bad, "a module's name is built outside its package:\n" + "\n".join(bad)


def test_a_package_file_imports_nothing():
    sh = kit()
    bad = sorted(sh.files[m] for m in sh.files if sh.files[m].endswith("__init__.py") and m not in IMPORT_ALL
                 and (sh.top.get(m) or any(b.module == m for b in sh.body)))
    assert not bad, ("these package files import kit modules; only the packages of IMPORT_ALL do (a file that "
                     f"imports a part from outside loads the package file too, and all it imports): {bad}")
