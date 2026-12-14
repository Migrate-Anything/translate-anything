"""No condition of the kit's code picks by the name of a language or of a tool (no LLM).

The kit runs on any pair of languages, so what it knows of one language lives in that language's profile
(profiles/langs, profiles/targets), never in an `if` of tak/. A line like `if reader == "cargo"` is only seen
when a real run walks over it with another target, and its other branch then treats every other language as one.
This test reads the code (Python's `ast`) and finds every string that names a language or a tool in a place where
the code decides or cuts with it: a comparison (`==`, `!=`, `in`, `not in`), a `match` case, the string
methods `startswith`, `endswith`, `removeprefix`, `removesuffix`, `replace`, and a set of names taken with or out of
another (`{"a"} & x`, `x -= {"a"}`).

The names come from the kit's own profiles, so a new profile widens the check by itself: the folders of
profiles/langs, targets, builds and grammars, each profile's `tools`, the names a profile picks one of the kit's
readers by (CATALOG), the tools the kit's reader scripts beside a profile read (named after them: runner/,
packages/), the words of `pkg_word`, and a few other spellings (SPELLINGS). A name shorter than SHORT
letters (`c`, `go`, `js`) counts only as a whole string; a longer one also as a word inside a string (`cargo` in
`cargo_json`, `crate` in `crate.`). The file names that stand for their folder (each language profile's
`index_stem`: `__init__`, `index`, `mod`) count as a whole string only, and only where code decides: they are plain
words in a sentence.

ALLOWED holds the places that stay, each with its reason; TO_FIX the places that are wrong and wait for their fix
(its goal is to be empty). The test fails on a place that is not listed (move the fact to the profiles, or list it
and say why) and on a listed place that is gone (delete its line), so the lists only shrink by themselves. It does not see a table keyed by tool names, nor a regex of one language's syntax.

A second check reads the kit's sentences (every string with a space that is not a docstring: briefs, messages,
hints) and counts the names they say, plus SYNTAX and each profile's manifest and lock file names. SAID caps each
(file, word) with its reason; a count only goes down ("no `unsafe`" sat in every brief of every
pair, "crate" in messages of a Go run).
"""
from __future__ import annotations

import ast
import re

import tomllib
from conftest import ROOT

PROFILES = ROOT / "profiles"
FOLDERS = ("langs", "targets", "builds", "grammars")
CATALOG = ("test_parser", "diagnostics", "import_scanner")
WHOLE = ("index_stem",)       # keys whose values are a name only as a whole string (`index`, `mod`: plain words too)
SPELLINGS = {"golang", "typescript", "javascript", "c#"}
# words of a profile's values that name no language and no tool
GENERIC = {"regex", "json", "test", "ast", "include", "list", "package", "module", "library"}
SHORT = 3
METHODS = ("startswith", "endswith", "removeprefix", "removesuffix", "replace", "intersection", "difference",
           "issubset", "issuperset", "isdisjoint", "symmetric_difference")
SET_OPS = (ast.BitAnd, ast.BitOr, ast.Sub, ast.BitXor)    # `{"node_modules"} & set(dirs)`: a set of names decides
CODE = [*sorted((ROOT / "tak").rglob("*.py")), ROOT / "hooks" / "guard.py"]


def _words(s: str) -> list[str]:
    return [w for w in re.split(r"[^a-z0-9+#]+", s.lower()) if w]


def vocabulary() -> set[str]:
    """Every name of a language or a tool the kit's profiles hold, lower case."""
    names = set(SPELLINGS)
    for sub in FOLDERS:
        names |= {d.name.lower() for d in (PROFILES / sub).iterdir() if d.is_dir() and not d.name.startswith("_")}

    def walk(o):
        if isinstance(o, dict):
            for k, v in o.items():
                vs = [x for x in (v if isinstance(v, list) else [v]) if isinstance(x, str)]
                # the packages reader beside the profile ({target_dir}/packages/cargo.py): the package system it
                # reads is its file's name
                names.update(w for x in vs for m in re.findall(r"\{target_dir\}/packages/([\w.-]+)\.\w+", x)
                             for w in _words(m))
                if k == "tools":
                    names.update(x.lower() for x in vs)
                elif k in CATALOG:
                    # a reader script beside the profile (cmd:... {target_dir}/runner/nextest.py): the tool it reads
                    # is its file's name
                    names.update(w for x in vs if x.startswith("cmd:")
                                 for m in re.findall(r"/runner/([\w.-]+)\.\w+", x) for w in _words(m))
                    vs = [x for x in vs if not x.startswith("cmd:")]
                    names.update(x.lower() for x in vs)
                    names.update(w for x in vs for w in _words(x))
                elif k == "pkg_word":
                    names.update(w for x in vs for w in _words(x))
                walk(v)
        elif isinstance(o, list):
            for x in o:
                walk(x)

    for f in sorted(PROFILES.rglob("*.toml")):
        if not any(p.startswith("_") for p in f.relative_to(PROFILES).parts):
            walk(tomllib.loads(f.read_text()))
    return {n for n in names if n and n not in GENERIC}


def whole_names() -> set[str]:
    """The values of the WHOLE keys of the kit's language profiles, as written."""
    names: set[str] = set()
    for f in sorted((PROFILES / "langs").glob("*/lang.toml")):
        if not f.parent.name.startswith("_"):
            src = tomllib.loads(f.read_text()).get("source") or {}
            names |= {src[k] for k in WHOLE if isinstance(src.get(k), str) and src[k]}
    return names


def named(s: str, vocab: set[str], whole: set[str] | frozenset = frozenset()) -> set[str]:
    """The names of the vocabulary a string holds: itself (or a name of `whole`), else its words that are a name
    (long names only)."""
    low = s.lower()
    if s in whole:
        return {s}
    return {low} if low in vocab else {w for w in _words(low) if len(w) >= SHORT and w in vocab}


def _strings(node) -> list[str]:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return [node.value]
    if isinstance(node, (ast.Tuple, ast.List, ast.Set)):
        return [s for e in node.elts for s in _strings(e)]
    return []


class _Finder(ast.NodeVisitor):
    """(function, name) of each place a file decides or cuts with a string that names a language or a tool."""

    def __init__(self, vocab: set[str], whole: set[str] | frozenset = frozenset()):
        self.vocab, self.whole, self.stack, self.hits = vocab, whole, [], set()

    def _in(self, node):
        self.stack.append(node.name)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            # a parameter's default: every caller that passes nothing takes that language's branch
            # (`reader: str = "cargo"`)
            self._hit([s for d in (*node.args.defaults, *node.args.kw_defaults) if d is not None
                       for s in _strings(d)])
        self.generic_visit(node)
        self.stack.pop()

    visit_FunctionDef = visit_AsyncFunctionDef = visit_ClassDef = _in

    def visit_BinOp(self, node):
        if isinstance(node.op, SET_OPS) and (isinstance(node.left, ast.Set) or isinstance(node.right, ast.Set)):
            self._hit(_strings(node.left) + _strings(node.right))
        self.generic_visit(node)

    def visit_AugAssign(self, node):                # `stems -= {"index"}`: the same set of names, taken in place
        if isinstance(node.op, SET_OPS) and isinstance(node.value, ast.Set):
            self._hit(_strings(node.value))
        self.generic_visit(node)

    def _hit(self, strings):
        where = ".".join(self.stack) or "<module>"
        self.hits |= {(where, n) for s in strings for n in named(s, self.vocab, self.whole)}

    def visit_Compare(self, node):
        self._hit(_strings(node.left) + [s for c in node.comparators for s in _strings(c)])
        self.generic_visit(node)

    def visit_Call(self, node):
        if isinstance(node.func, ast.Attribute) and node.func.attr in METHODS:
            self._hit([s for a in node.args for s in _strings(a)])
        self.generic_visit(node)

    def visit_match_case(self, node):
        self._hit([n.value for n in ast.walk(node.pattern) if isinstance(n, ast.Constant) and isinstance(n.value, str)])
        self.generic_visit(node)


def find(text: str, vocab: set[str], whole: set[str] | frozenset = frozenset()) -> set[tuple[str, str]]:
    f = _Finder(vocab, whole)
    f.visit(ast.parse(text))
    return f.hits


READER = ("one of the kit's own readers, picked by the name a recipe or a profile gives it; a name the kit does "
          "not know takes the branch that reads nothing of any language")
# (file, function, name) -> why the kit's code may decide by this name. These stay.
ALLOWED: dict[tuple[str, str, str], str] = {
    ("tak/source/analyze/imports.py", "import_refs", "python_ast"): READER,
    ("tak/source/analyze/imports.py", "refs_of", "python_ast"): READER,
    ("tak/testing/acceptance/mining.py", "reader", "python_ast"): READER,
    ("tak/phases/analyze/drafts.py", "_syntax_problems", "python_ast"): "advice on a drafted profile: the python_ast "
                                                                  "reader reads imports itself, so the parser need "
                                                                  "not find them",
    ("tak/source/depscan.py", "build_inventory", "python_ast"): READER,
    ("tak/source/analyze/names.py", "_one_rule", "python_ast"): "the python_ast reader parses with the kit's own "
                                                                 "interpreter, which knows its standard library's "
                                                                 "top modules (the scan read them so before)",
    ("tak/source/depscan.py", "build_inventory", "c_include"): READER,
    ("tak/phases/analyze/drafts.py", "lang_problems", "c_include"): "advice on a drafted profile: of the kit's import "
                                                              "scanners, this one needs the profile's standard-"
                                                              "library list",
    ("tak/phases/analyze/drafts.py", "lang_problems", "syntax"): "advice on a drafted profile: the parser's scanner "
                                                           "needs the standard-library list too",
    ("tak/driver/docs.py", "codewiki_exts", "python"): "CodeWiki is a Python tool: the first line of its script "
                                                       "names the interpreter; nothing about the repo's language",
}
# The places that are wrong and wait for their fix, each with what is wrong: the fact of one language sits in the
# kit's code, and every other language takes its branch. Empty is the rule (like KNOWN of the smokes): a place goes
# here only when its fix is planned.
TO_FIX: dict[tuple[str, str, str], str] = {}


def test_the_finder_sees_a_name_where_code_decides_or_cuts():
    vocab = vocabulary()
    assert {"rust", "kotlin", "cargo", "npm", "crate", "nextest", "python", "c", "go"} <= vocab
    assert not vocab & GENERIC
    code = ('def f(x, lang):\n'
            '    if lang == "kotlin": pass\n'
            '    if x in ("go", "zig"): pass\n'
            '    y = x.removeprefix("crate.")\n'
            '    if x.startswith("cargo_json"): pass\n'
            '    match x:\n'
            '        case "ruby": pass\n'
            'class K:\n'
            '    def m(self, t):\n'
            '        return "nextest" in t\n'
            'def h(dirs, parser: str = "gomod", *, kind="npm"):\n'
            '    keep = {"Cargo.lock"} | ({"node_modules"} & set(dirs))\n'
            '    return set(dirs).intersection(["vendor", "nextest"])\n')
    assert find(code, vocab) == {("f", "kotlin"), ("f", "go"), ("f", "zig"), ("f", "crate"), ("f", "cargo"),
                                 ("f", "ruby"), ("K.m", "nextest"), ("h", "gomod"), ("h", "npm"), ("h", "cargo"),
                                 ("h", "node"), ("h", "nextest")}
    # not a decision: a message, a table's key, a value; a short name inside a longer word; a generic word
    quiet = ('def g(x):\n'
             '    print("the cargo build of rust")\n'
             '    t = {"cargo": 1, "npm": 2}\n'
             '    kind = "python"\n'
             '    if x == "go_to": pass\n'
             '    if x == "regex" or x == "json": pass\n'
             '    n = 3 | 4\n'
             '    s = "cargo " + x\n'
             '    return t.get(x)\n'
             'def k(word="package", n=2):\n'
             '    return {"cargo": 1} | {"npm": 2}\n')
    assert find(quiet, vocab) == set()
    # a file that stands for its folder: a whole string where code decides, a plain word anywhere else
    whole = whole_names()
    assert {"__init__", "index", "mod"} <= whole
    stems = ('def s(stems, f, x):\n'
             '    stems -= {"", "__init__", "index"}\n'
             '    if f == "mod": pass\n'
             '    if x == "the index of a file": pass\n'
             '    x |= {"cargo"}\n'
             '    return x.endswith("index.html")\n')
    assert find(stems, vocab, whole) == {("s", "__init__"), ("s", "index"), ("s", "mod"), ("s", "cargo")}
    assert find(stems, vocab) == {("s", "cargo")}


# Words of the vocabulary that are also the kit's own words or plain English in its sentences (a graph's node, the
# make of a thing, a profile's syntax table, a public item), so a sentence saying them names no language.
KIT_WORDS = {"node", "make", "syntax", "pub"}
# Words of one language's syntax or one tool that no profile lists as a tool, but that a sentence of the kit must
# not say either ("no `unsafe`" was in every brief of every pair).
SYNTAX = {"unsafe", "no_mangle", "cflags", "dwarfdump", "rustc"}


def sentence_words() -> tuple[set[str], set[str]]:
    """(words, file names) a sentence of the kit must not say: the vocabulary's long names, SYNTAX, and each
    profile's manifest and lock file names (`Cargo.toml`, `go.mod`), the latter seen anywhere in the sentence."""
    files: set[str] = set()
    for f in sorted(PROFILES.rglob("*.toml")):
        if any(p.startswith("_") for p in f.relative_to(PROFILES).parts):
            continue
        for side in tomllib.loads(f.read_text()).values():
            if isinstance(side, dict):
                files |= {side[k].lower() for k in ("manifest", "lockfile")
                          if isinstance(side.get(k), str) and "." in side[k] and "/" not in side[k]}
    return {w for w in vocabulary() if len(w) >= SHORT} - KIT_WORDS | SYNTAX, files


def _docstrings(tree) -> set[int]:
    return {id(n.body[0].value) for n in ast.walk(tree)
            if isinstance(n, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and n.body
            and isinstance(n.body[0], ast.Expr) and isinstance(n.body[0].value, ast.Constant)}


def said(text: str, words: set[str], files: set[str]) -> dict[str, int]:
    """word -> how many strings of the code (not docstrings) that read as words (a space in them) say it."""
    tree = ast.parse(text)
    skip, out = _docstrings(tree), {}
    for n in ast.walk(tree):
        if isinstance(n, ast.Constant) and isinstance(n.value, str) and " " in n.value and id(n) not in skip:
            low = n.value.lower()
            seen = {*_words(low), *(w for w in re.split(r"[^a-z0-9+#_]+", low) if w)}   # `no_mangle` whole too
            for w in {w for w in seen if w in words} | {f for f in files if f in low}:
                out[w] = out.get(w, 0) + 1
    return out


# (file, word) -> how many sentences of that file may still say the word, each with why. A count only goes down:
# the test fails when one grows or a word turns up in a new file, and when a listed count is higher than what is
# there (lower it). It sees whole words and file names only, not short ones (`C struct`, `NULL`, `.o`, `-g`).
EG = "an example (`e.g.`, one of several) of what an agent or the user picks or writes; no rule hangs on it"
CPP = ("the c-abi card's own callers: C and C++ code (the card's `caller_langs`); said only in the briefs and "
       "checks of a way with facade headers or C++ names")
KIT = "a tool the kit itself runs (CodeWiki, tree-sitter), not one of the repo's languages"
NEXT = "a fact of one target still in shared code: the next commits take it away"
SAID: dict[tuple[str, str], tuple[int, str]] = {
    ('tak/phases/build/brief_boundary.py', 'c++'): (2, EG),
    ('tak/phases/build/brief_boundary.py', 'cpp'): (1, EG),
    ('tak/phases/build/brief_boundary.py', 'python'): (1, EG),
    ('tak/phases/deps/brief_deps.py', 'golang'): (1, EG),
    ('tak/phases/deps/brief_deps.py', 'pypi'): (1, EG),
    ('tak/phases/common/brief_env.py', 'java'): (1, EG),
    ('tak/phases/common/brief_env.py', 'pip'): (1, EG),
    ('tak/phases/modules/brief_mixed.py', 'c++'): (1, CPP),
    ('tak/phases/build/brief_plan.py', 'c++'): (1, CPP),
    ('tak/phases/analyze/brief_recipe.py', 'cargo'): (1, EG),
    ('tak/phases/analyze/brief_recipe.py', 'gofmt'): (1, EG),
    ('tak/phases/analyze/brief_analysis.py', 'asm'): (1, EG),
    ('tak/phases/analyze/brief_analysis.py', 'bison'): (1, EG),
    ('tak/phases/analyze/brief_analysis.py', 'c++'): (2, EG),
    ('tak/phases/analyze/brief_analysis.py', 'cpp'): (1, EG),
    ('tak/phases/analyze/brief_analysis.py', 'junit'): (1, EG),
    ('tak/phases/analyze/brief_analysis.py', 'python3'): (1, EG),
    ('tak/phases/analyze/brief_analysis.py', 're2c'): (1, EG),
    ('tak/phases/analyze/brief_kept.py', 'c++'): (2, CPP),
    ('tak/cli/__init__.py', 'python'): (1, EG),
    ('tak/cli/__init__.py', 'rust'): (2, EG),
    ('tak/cli/agent.py', 'rust'): (1, EG),
    ('tak/core/checks_table.py', 'c++'): (1, CPP),
    ('tak/core/checks_table.py', 'cmake'): (1, EG),
    ('tak/run/recipe.py', 'python'): (1, EG),
    ('tak/core/syntax.py', 'pip'): (1, KIT),
    ('tak/cli/doctor.py', 'pip'): (1, KIT),
    ('tak/testing/unmeasured.py', 'crate'): (2, NEXT),
    ('tak/profiles/pairs.py', 'rust'): (1, EG),
    ('tak/profiles/profilecheck.py', 'crate'): (1, NEXT),
    ('tak/profiles/profilecheck.py', 'rust'): (1, EG),
    ('tak/phases/analyze/recipecheck.py', 'cargo'): (1, NEXT),
    ('tak/phases/analyze/recipecheck.py', 'nextest'): (1, NEXT),
    ('tak/source/analyze/base.py', 'asm'): (1, EG),
    ('tak/source/analyze/base.py', 'php'): (1, EG),
    ('tak/source/analyze/check.py', 'bison'): (3, EG),
    ('tak/testing/translated/testmap.py', 'javascript'): (1, EG),
}


def test_the_sentence_counter_sees_tool_words_but_not_docstrings():
    words, files = sentence_words()
    assert {"cargo", "crate", "unsafe", "rust"} <= words and not words & KIT_WORDS
    assert {"cargo.toml", "go.mod"} <= files
    code = ('"""the cargo doc"""\n'
            'def f():\n'
            '    """a crate"""\n'
            '    x = "no `unsafe` here"\n'
            '    y = f"build the crate with {x} and Cargo.toml"\n'
            '    z = "cargo"\n'
            '    return "a node of the graph"\n')
    assert said(code, words, files) == {"unsafe": 1, "crate": 1, "cargo": 1, "cargo.toml": 1}


def test_no_sentence_of_the_kit_names_a_language_or_a_tool():
    words, files = sentence_words()
    found = {(str(p.relative_to(ROOT)), w): k for p in CODE for w, k in said(p.read_text(), words, files).items()}
    cap = {key: k for key, (k, _) in SAID.items()}
    more = sorted((key, k, cap.get(key, 0)) for key, k in found.items() if k > cap.get(key, 0))
    assert not more, ("a sentence of the kit (a brief, a message, a hint) names a language or a tool; say it in "
                      "plain words or take the word from the profile (pkg_word, a card's key), or raise SAID with "
                      f"why. (file, word), count, allowed: {more}")
    less = sorted((key, found.get(key, 0), k) for key, k in cap.items() if found.get(key, 0) < k)
    assert not less, f"lower these counts of SAID to what the code holds now: (file, word), now, listed: {less}"


def test_no_condition_of_the_kit_names_a_language_or_a_tool():
    vocab, whole = vocabulary(), whole_names()
    found = {(str(p.relative_to(ROOT)), fn, name) for p in CODE for fn, name in find(p.read_text(), vocab, whole)}
    listed = set(ALLOWED) | set(TO_FIX)
    assert not set(ALLOWED) & set(TO_FIX)
    new = sorted(found - listed)
    assert not new, ("kit code that decides by the name of a language or a tool (move the fact to the profiles, or "
                     f"add the place to ALLOWED with its reason): {new}")
    gone = sorted(listed - found)
    assert not gone, f"listed places that are gone (delete their lines from ALLOWED or TO_FIX): {gone}"
