"""Reading code with a real parser (tree-sitter): one reader for every language, so a profile says what its language
looks like with queries on the syntax tree, not with regexes that try to parse it.

A language's knowledge is two things in its profile folder (profiles/langs/<l>/ or a run's draft):
- the `[syntax]` table of its lang.toml: `grammar` (the name in tree-sitter-language-pack), `by_ext` (an ending read
  by another grammar of the pack: `.tsx`), `regions` (an ending whose code is only part of the file: a .vue file's
  <script>; [{ exts, regex }], group 1 is code);
- its `syntax.scm`: tree-sitter queries whose capture names are the fixed words below. This module reads only those
  words, so no language's name or node type is in tak's code.

The words (a capture's name; a `#set!` property of its pattern):
- `@import` an import or include statement, `@import.name` what it names (one outer pair of quotes, `<>` or
  backticks is dropped), `@import.full` the longer name the statement holds (`import a.b.Foo` when the name is the
  package a.b); properties `form` ("q" a quoted #include, "a" an angle one, "r" a relative import: looked for
  from the importer's folder only, "j" a string joined to a folder the code computes: PHP's `__DIR__ . '/x.php'`)
  and `name` (a regex on the captured text, group 1 is the name: Java's package of `a.b.Foo`, Dart's path after
  `package:`);
- `@decl.symbol` / `@decl.type` the name node of a declaration other code can use (a function, a variable / a type,
  a macro);
- `@scope` a class-like body with `@scope.name`: a declaration inside is its member;
- `@linkage` a block or line of another linkage, property `linkage` (C++'s `extern "C"`: "c");
- `@package` the name a file gives its own code (Java's package, C#'s namespace);
- `@test` a test case with `@test.name` (several are joined by the property `join`);
- `@item.<kind>` an item the code defines (kind: fn type const var field variant module macro) with `@name`,
  optional `@body` (a function's body: the block, braces and all where the language has them; no `@body` for a
  function with none written, such as a signature or an empty Ruby method) and `@parent` (else the innermost
  `@scope` around it);
- `@main` a program's entry function.
A capture whose name starts with `_` is the query's own (for a predicate). Any other word, property or an unknown
predicate (which tree-sitter would accept and ignore, matching everything) makes the query a note, and that language
is read as none.

tree-sitter is optional: when `tree_sitter` and `tree_sitter_language_pack` are not installed, every read gives no
facts (as a run with hints off reads no profile) and `available()` says why."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

from tak.core import lexical

FILE = "syntax.scm"
PIP = "pip install 'tree-sitter<0.26' 'tree-sitter-language-pack<0.9'"
# py-tree-sitter versions that break: 0.26.0 frees memory twice in its query results (a random segfault on php-src's
# headers, 11 runs in 20; 0 in 20 with 0.25.2)
BROKEN = ("0.26.",)
KINDS = ("fn", "type", "const", "var", "field", "variant", "module", "macro")
CAPTURES = frozenset({"import", "import.name", "import.full", "decl.symbol", "decl.type", "scope", "scope.name",
                      "linkage", "package", "test", "test.name", "main", "name", "body", "parent",
                      *(f"item.{k}" for k in KINDS)})
PROPS = frozenset({"form", "name", "linkage", "join"})
# the predicates tree-sitter itself checks (py-tree-sitter: eq, match, any-of and their negations) and sets.
# Not #not-any-of?: py-tree-sitter 0.25 lets every node through it (write #not-match? "^(a|b)$")
PREDICATES = frozenset({"eq?", "not-eq?", "any-eq?", "any-not-eq?", "match?", "not-match?", "any-match?",
                        "any-not-match?", "any-of?", "set!", "is?", "is-not?"})
_PRED = re.compile(r'"(?:[^"\\]|\\.)*"|;[^\n]*|#([\w-]+[?!])')
_CAP = re.compile(r'"(?:[^"\\]|\\.)*"|;[^\n]*|@([\w.-]+)')


def available() -> tuple[bool, str]:
    """Whether the parser can be used here, and why not."""
    try:
        import tree_sitter  # noqa: F401
        import tree_sitter_language_pack  # noqa: F401
    except ImportError as e:
        return False, f"tree-sitter is not installed ({e.name}): code is read with no parser ({PIP})"
    try:
        v = version("tree-sitter")
    except PackageNotFoundError:
        v = ""
    if v.startswith(BROKEN):
        return False, f"tree-sitter {v} crashes on large files: code is read with no parser ({PIP})"
    return True, ""


# ---------------------------------------------------------------- a language's grammar and queries
@dataclass
class Lang:
    name: str
    grammar: str = ""
    by_ext: dict = field(default_factory=dict)
    regions: list = field(default_factory=list)
    text: str = ""                                   # the queries
    notes: list = field(default_factory=list)        # why it reads nothing (or less)
    key: str = ""
    _queries: dict = field(default_factory=dict, repr=False)

    @property
    def ok(self) -> bool:
        return bool(self.grammar and self.text and not self.notes)

    def grammar_of(self, path: str) -> str:
        return next((g for e, g in self.by_ext.items() if path.endswith(e)), self.grammar)

    def query(self, grammar: str):
        """The compiled queries for one grammar (the language's own, or one of by_ext's), or None (a note)."""
        if grammar not in self._queries:
            self._queries[grammar] = _compile(grammar, self.text, self.notes, self.name)
        return self._queries[grammar]


_LANGS: dict[tuple, Lang] = {}


def load(name: str, folder: Path | None, table: dict | None) -> Lang:
    """A language's parser rules: its lang.toml's [syntax] table and its folder's syntax.scm. No grammar, no file
    or a query that breaks the rules above: a Lang that reads nothing, with notes."""
    table = table if isinstance(table, dict) else {}
    f = folder / FILE if folder else None
    stamp = f.stat().st_mtime_ns if f and f.is_file() else 0
    key = (name, str(f), stamp, repr(sorted(table.items(), key=str)))
    if key in _LANGS:
        return _LANGS[key]
    lang = Lang(name, str(table.get("grammar") or ""), dict(table.get("by_ext") or {}),
                list(table.get("regions") or []), f.read_text() if stamp else "", key=str(hash(key)))
    lang.notes += [f"{name}: [syntax] {x}" for x in regions_problems(lang.regions)]
    if not lang.grammar:
        lang.notes.append(f"{name}: no [syntax] grammar: its code is read with no parser")
    elif not lang.text:
        lang.notes.append(f"{name}: no {FILE} next to its lang.toml: its code is read with no parser")
    else:
        lang.notes += rule_problems(lang.text)
        ok, why = available()
        if ok and not lang.notes:
            for g in {lang.grammar, *lang.by_ext.values()}:
                lang.query(g)
        elif not ok:
            lang.notes.append(why)
    _LANGS[key] = lang
    return lang


def regions_problems(regions) -> list[str]:
    """`regions`: [{exts = [".vue"], regex = '...(group 1 = the code)...'}]."""
    if not isinstance(regions, list):
        return ["regions is a list of {exts, regex}"]
    bad: list[str] = []
    for i, r in enumerate(regions):
        if not (isinstance(r, dict) and set(r) == {"exts", "regex"} and isinstance(r["exts"], list) and r["exts"]
                and all(isinstance(e, str) and e.startswith(".") for e in r["exts"]) and isinstance(r["regex"], str)):
            bad.append(f"regions[{i}] is {{exts = [\".x\", ...], regex = '...'}}")
            continue
        try:
            if re.compile(r["regex"]).groups < 1:
                bad.append(f"regions[{i}].regex needs a group: the code")
        except re.error as e:
            bad.append(f"regions[{i}].regex {r['regex']!r} is not a regex: {e}")
    return bad


def rule_problems(text: str) -> list[str]:
    """The query file's words that are not this module's: a capture, a property or a predicate."""
    out = []
    caps = {m.group(1) for m in _CAP.finditer(text) if m.group(1)}
    if bad := sorted(c for c in caps if c not in CAPTURES and not c.startswith("_")):
        out.append(f"{FILE}: captures tak does not read: {', '.join('@' + c for c in bad)} "
                   f"(tak/core/syntax.py names the words)")
    preds = {m.group(1) for m in _PRED.finditer(text) if m.group(1)}
    if bad := sorted(p for p in preds if p not in PREDICATES):
        out.append(f"{FILE}: predicates tree-sitter does not check: {', '.join('#' + p for p in bad)} "
                   f"(it would match everything)")
    for m in re.finditer(r'#set!\s+"?([\w-]+)"?', text):
        if m.group(1) not in PROPS:
            out.append(f"{FILE}: property {m.group(1)!r} is not one tak reads ({', '.join(sorted(PROPS))})")
    return out


def _compile(grammar: str, text: str, notes: list, name: str):
    try:
        import tree_sitter as ts
        from tree_sitter_language_pack import get_language
        language = get_language(grammar)
    except (ImportError, LookupError, ValueError) as e:
        notes.append(f"{name}: grammar {grammar!r} is not in tree-sitter-language-pack ({e})")
        return None
    try:
        q = ts.Query(language, text)
    except Exception as e:  # noqa: BLE001  (tree_sitter.QueryError, and a few others on a broken file)
        notes.append(f"{name}: {FILE} does not compile for grammar {grammar!r}: {e}")
        return None
    # each pattern's properties, read once: py-tree-sitter 0.26's pattern_settings hands back its own dict without
    # a reference of the caller's from the second call on, so reading it per match frees it under the query (a
    # segfault, seen on php-src's headers)
    settings = [dict(q.pattern_settings(i) or {}) for i in range(q.pattern_count)]
    for i, props in enumerate(settings):
        if props.get("name"):
            try:
                re.compile(props["name"])
            except re.error as e:
                notes.append(f"{name}: {FILE} pattern {i}: property name {props['name']!r} is no regex ({e})")
    return (language, q, settings)


# ---------------------------------------------------------------- what one file holds
@dataclass
class Import:
    name: str
    full: str
    form: str
    line: int          # 1-based
    text: str          # the statement's first line
    at: int = 0        # the statement's byte offset (one statement may name several things)


@dataclass
class Decl:
    name: str
    kind: str          # "symbol" | "type"
    line: int
    at: int            # byte offset of its name (to place it in scopes and linkage blocks)


@dataclass
class Facts:
    imports: list = field(default_factory=list)
    decls: list = field(default_factory=list)
    scopes: list = field(default_factory=list)     # (name, start byte, end byte)
    linkage: list = field(default_factory=list)    # (linkage, start byte, end byte)
    packages: list = field(default_factory=list)
    tests: list = field(default_factory=list)      # (line, name)
    items: list = field(default_factory=list)      # the symbols table's rows (tak/testing/target/symbols.py) and "body"
    mains: list = field(default_factory=list)      # lines
    errors: int = 0                                # syntax errors the parser read past
    read: bool = False                             # False: no parser, no rules or no grammar for the file

    def declared(self) -> dict[str, str]:
        """name -> "symbol" | "type" (declared both ways, a macro over a function: a type)."""
        out: dict[str, str] = {}
        for d in self.decls:
            if d.name not in out or d.kind == "type":
                out[d.name] = d.kind
        return out


def _bare(s: str) -> str:
    s = s.strip()
    if len(s) >= 2 and (s[0], s[-1]) in (('"', '"'), ("'", "'"), ("<", ">"), ("`", "`")):
        return s[1:-1]
    return s


def _cut(raw: str, rx: str) -> str:
    if not rx:
        return raw
    m = re.match(rx, raw)
    return (m.group(1) if m.groups() else m.group(0)) if m else raw


_FACTS: dict[tuple, Facts] = {}


def read(lang: Lang | None, text: str, path: str = "") -> Facts:
    """What one file holds, by its language's queries (path: its ending picks the grammar and regions). No parser,
    no rules: Facts with read False."""
    if lang is None or not lang.ok:
        return Facts()
    if lang.regions:
        text = lexical.region_text(path, text, lang.regions)
    grammar = lang.grammar_of(path)
    key = (lang.key, grammar, hash(text), len(text))
    if key in _FACTS:
        return _FACTS[key]
    compiled = lang.query(grammar)
    if compiled is None:
        return Facts()
    if len(_FACTS) > 20000:
        _FACTS.clear()
    _FACTS[key] = out = _read(compiled, text.encode("utf-8", "replace"))
    return out


def read_file(lang: Lang | None, path: Path, rel: str = "") -> Facts:
    if lang is None or not lang.ok:
        return Facts()
    try:
        text = path.read_text(errors="replace")
    except OSError:
        return Facts()
    return read(lang, text, rel or path.name)


def _read(compiled, src: bytes) -> Facts:
    """One parse."""
    import tree_sitter as ts
    language, q, settings = compiled
    tree = ts.Parser(language).parse(src)
    return _collect(ts, q, settings, tree, src)


def _collect(ts, q, settings: list, tree, src: bytes) -> Facts:
    """The facts of one tree, as plain values (no node leaves this function)."""
    root = tree.root_node
    out = Facts(read=True, errors=_errors(root))

    def txt(n) -> str:
        return src[n.start_byte:n.end_byte].decode("utf-8", "replace")

    items = []
    matches = ts.QueryCursor(q).matches(root)      # kept to the end: no node is read once its match list is gone
    for i, caps in matches:
        props = settings[i]

        def one(c, caps=caps):
            ns = caps.get(c)
            return ns[0] if ns else None
        if (n := one("import")) is not None or "import.name" in caps:
            for nm in caps.get("import.name", []):
                raw = _bare(txt(nm))
                name = _cut(raw, props.get("name", ""))
                full = _bare(txt(f)) if (f := one("import.full")) is not None else \
                    (raw if name != raw and raw.startswith(name + ".") else "")     # a dotted name past the cut
                stmt = n if n is not None else nm
                out.imports.append(Import(name, full, props.get("form", ""), stmt.start_point.row + 1,
                                          txt(stmt).splitlines()[0] if txt(stmt) else "", stmt.start_byte))
        for c, kind in (("decl.symbol", "symbol"), ("decl.type", "type")):
            for nm in caps.get(c, []):
                if _made_up_after(nm):
                    continue            # the parser made up what follows it (`API int f(` read as `API int;`)
                out.decls.append(Decl(_bare(txt(nm)), kind, nm.start_point.row + 1, nm.start_byte))
        if (s := one("scope")) is not None:
            nm = one("scope.name")
            out.scopes.append((txt(nm) if nm is not None else "", s.start_byte, s.end_byte))
        if (lk := one("linkage")) is not None:
            out.linkage.append((props.get("linkage", ""), lk.start_byte, lk.end_byte))
        for p in caps.get("package", []):
            out.packages.append(_bare(txt(p)))
        if "test.name" in caps:
            names = [_bare(txt(x)).strip() for x in caps["test.name"]]
            at = one("test") or caps["test.name"][0]
            if name := (props.get("join", " ").join(names) if len(names) > 1 else names[0]).strip():
                out.tests.append((at.start_point.row + 1, name))
        for k in KINDS:
            if (it := one(f"item.{k}")) is not None and (nm := one("name")) is not None:
                body, par = one("body"), one("parent")
                row = {"name": _bare(txt(nm)), "kind": k, "parent": txt(par) if par is not None else None,
                       "line": it.start_point.row + 1, "col": _col(src, it.start_byte, it.start_point.column),
                       "end_line": it.end_point.row + 1, "end_col": _col(src, it.end_byte, it.end_point.column)}
                if body is not None:        # where the body is: line, column, end line, end column (as the item)
                    row["body"] = [body.start_point.row + 1, _col(src, body.start_byte, body.start_point.column),
                                   body.end_point.row + 1, _col(src, body.end_byte, body.end_point.column)]
                items.append((it.start_byte, it.end_byte, row))
        if (m := one("main")) is not None:
            out.mains.append(m.start_point.row + 1)
    for a, b, row in items:
        if row["parent"] is None:
            inside = [s for s in out.scopes if s[1] < a and b <= s[2] and s[0]]
            row["parent"] = min(inside, key=lambda s: s[2] - s[1])[0] if inside else ""
        out.items.append(row)
    del matches
    return out


def _made_up_after(n) -> bool:
    """The parser made up the token right after n (a MISSING `;`): n is a guess, not what the code says.
    (next_sibling does not reach a zero-width MISSING node: look at the parent's children.)"""
    p = n.parent
    if p is None:
        return False
    for i in range(p.child_count):
        c = p.child(i)
        if c.is_missing and c.start_byte == n.end_byte:
            return True
    return False


def _col(src: bytes, at: int, byte_col: int) -> int:
    """A 1-based column in characters (tree-sitter counts bytes; tak slices text)."""
    return len(src[at - byte_col:at].decode("utf-8", "replace")) + 1


def _errors(root) -> int:
    """The syntax errors the parser read past. A cursor walk: py-tree-sitter 0.26 crashes (a segfault while freeing)
    once Node.children has cached its lists on a large tree with errors (seen on php-src's headers)."""
    if not root.has_error:
        return 0
    n, cur = 0, root.walk()
    while True:
        node = cur.node
        if node.is_error or node.is_missing:
            n += 1
        elif node.has_error and cur.goto_first_child():
            continue
        while not cur.goto_next_sibling():
            if not cur.goto_parent():
                return n


# ---------------------------------------------------------------- a profile's language
def of(name: str, table: dict | None) -> Lang:
    """The parser of a profile's side: its `syntax` (pairs.syntax_table: the [syntax] table and "dir")."""
    table = dict(table or {})
    folder = table.pop("dir", "")
    return load(name, Path(folder) if folder else None, table)
