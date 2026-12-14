"""The repo's include / import lines and what each one names: one reader (import_refs, refs_of)
and one resolver (Resolver.kind) for every step that asks "which file does this line use, and is it the repo's own":
the facts' folder edges, the split rounds' links, the dependency scan's packages.

Each reference gets one kind:
- own: a file (or the files) of the repo it names;
- missing: written as the repo's own (a relative path, the profile's `import_local`, a name the repo declares, a
  quoted `#include`) but no file of the repo is there (generated, or left out of git);
- std: the language's standard library (the profile's `stdlib`, `stdlib_regex`);
- guess: no exact file, but one that fits (the one file of that name anywhere, the one path ending so, a module next
  to the importer) or a name of the repo's own folders or code files: the repo's, as far as the rules can tell;
- outside: none of these, so code from outside the repo (a package)."""

from __future__ import annotations

import ast
import fnmatch
import posixpath
import re
from collections import defaultdict
from pathlib import Path, PurePosixPath
from typing import NamedTuple

from tak.core import syntax
from tak.core.paths import glob_path, under
from tak.core.util import read_json
from tak.run.ws import Workspace
from tak.source.analyze.base import _stem, ext_lang, facts_path, source_tables
from tak.source.analyze.names import lang_of, name_rules

OWN, MISSING, STD, GUESS, OUTSIDE = "own", "missing", "std", "guess", "outside"


# ---------------------------------------------------------------- one file's lines, as its profile reads them
class Ref(NamedTuple):
    name: str          # as written: `a.h`, `./b`, `a.b.C`, `..x.y`
    angle: bool        # a C `#include <...>`: searched in the include folders only
    at: int            # where in the file (one statement may name several things: python `from a import x, y`)
    text: str          # the statement
    full: str = ""     # a more precise name the statement holds past the captured one (`import a.b.Foo;`: a.b)
    form: str = ""     # how it is written: "q" a quoted #include, "a" an angle one, "r" a relative import (looked
                       # for from the importer's folder only), "j" a string joined to a folder the code computes
    line: int = 0      # its line (1-based)


# What the python_ast reader raises for a file it cannot read (code of an older version of the language, a file too
# deep or too large for it): every caller then reads the file with the language's parser, or says it did not.
UNREAD = (SyntaxError, ValueError, RecursionError, MemoryError)


def import_refs(text: str, scanner: str, lang: syntax.Lang | None = None, path: str = "") -> list[Ref]:
    """The include / import lines of one file. python_ast: Python's own parser, which also gives each imported
    name under its module (`from a import x` -> `a.x`: x may be a module) and keeps relative imports with their dots
    (`from ..a import x` -> `..a.x`); a file that does not parse raises SyntaxError. Any other: the language's
    parser (tak/core/syntax.py, its syntax.scm; `path` picks the grammar and the code regions): nothing when there
    is none."""
    if scanner == "python_ast":
        out = []
        for node in ast.walk(ast.parse(text)):
            if isinstance(node, ast.Import):
                out += [Ref(a.name, False, node.lineno, f"import {a.name}", line=node.lineno) for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                base = "." * node.level + (node.module or "")
                sep = "." if node.module else ""
                out += [Ref(base if a.name == "*" else base + sep + a.name, False, node.lineno, f"from {base} import",
                            "", "r" if node.level else "", node.lineno) for a in node.names]
        return out
    return [Ref(i.name, i.form == "a", i.at, i.text, i.full, i.form, i.line)
            for i in syntax.read(lang, text, path).imports]


def refs_of(nr: dict, f: str, text: str) -> list[Ref]:
    """The include / import lines of file f, read by its own language's profile (Python's ast, else the language's
    parser); a file in a language with neither is not read (no guess from the ending); a Python file ast cannot
    parse (Python 2) is read by the parser."""
    r = nr["rules"].get(lang_of(nr, f))
    if not r:
        return []
    if r["scanner"] == "python_ast":
        try:
            return import_refs(text, "python_ast")
        except UNREAD:
            pass
    return import_refs(text, "", r["syn"], f)


# ---------------------------------------------------------------- the names the repo gives itself
def folded(name: str, fold: str) -> set[str]:
    """A name and the form the code writes it in when the build turns these characters into `_` (the profile's
    `name_fold`: Rust's package tiny-calc is `use tiny_calc`)."""
    return {name, "".join("_" if ch in fold else ch for ch in name)} if fold else {name}


def joiners(form: str, sep: str = "") -> tuple[str, ...]:
    """What joins a name to the package or folder it is under, in a language: `.` where its profile says names
    are dotted (`import_form`), else `/`; and the language's own mark (`import_sep`: `::`). A dot joins nothing
    in a language of paths: `lodash.merge` is not under `lodash`."""
    return tuple(dict.fromkeys(["." if form == "dotted" else "/", *([sep] if sep else [])]))


def spec_of(f: str, specs) -> dict | None:
    """The entry of a profile's `local_names_from` that reads file f (f is a manifest: go.mod, package.json), or
    None."""
    name = PurePosixPath(f).name
    return next((s for s in specs if fnmatch.fnmatch(name, PurePosixPath(s["file"]).name) and glob_path(f, s["file"])),
                None)


def local_decls(root: Path, specs: list[dict], files: list[str], skip=(), fold: str = "",
                langs: list[tuple[syntax.Lang, tuple[str, ...]]] = ()) -> dict[str, list[str]]:
    """The names the repo gives itself -> the files of `files` (the repo's) that declare them: the profile's
    `local_names_from` (a manifest's name: go.mod `module`, package.json `name`) and, for each (parser, endings)
    of `langs`, the name a code file gives its own code (the parser's @package: a Java file's `package`, a C#
    file's `namespace`)."""
    out: dict[str, list[str]] = {}

    def kept(f: str) -> bool:
        return not any(part in skip for part in PurePosixPath(f).parts[:-1]) and (root / f).is_file()
    for spec in specs:
        rx = re.compile(spec["regex"])
        for f in files:
            if spec_of(f, [spec]) and kept(f):
                for n in {x for m in rx.finditer((root / f).read_text(errors="replace")) for x in folded(m.group(1), fold)}:
                    out.setdefault(n, []).append(f)
    for lang, exts in langs:
        if lang is None or "@package" not in lang.text:
            continue
        for f in files:
            if f.endswith(exts) and kept(f):
                for n in {x for p in syntax.read_file(lang, root / f, f).packages for x in folded(p, fold)}:
                    out.setdefault(n, []).append(f)
    return out


def package_langs(drafts: Path | None = None) -> list[tuple[syntax.Lang, tuple[str, ...]]]:
    """(parser, code endings) of every language profile whose parser reads a file's own package (@package):
    Kotlin code imports a Java package, so one language's scan reads them all."""
    out = []
    for x in source_tables(drafts):
        lang = syntax.of(x["lang"], x.get("syntax"))
        if lang.ok and "@package" in lang.text and x.get("exts"):
            out.append((lang, tuple(x["exts"])))
    return out


def locals_of(root: Path, nr: dict, files: list[str]) -> dict[str, dict[str, list[str]]]:
    """language -> the names the repo gives itself in it (local_decls) -> the files that declare them. A name a
    code file gives its own code (its package) counts for every language of the repo (Kotlin code imports a Java
    package)."""
    langs = [(r["syn"], r["code"]) for r in nr["rules"].values() if r["syn"] is not None and r["code"]]
    pkgs = local_decls(root, [], files, (), "", langs)
    out = {}
    for lang, r in nr["rules"].items():
        d = local_decls(root, r["names_from"], files, r["skip"], r["fold"]) if r["names_from"] else {}
        for n, fs in pkgs.items():
            for x in folded(n, r["fold"]):
                d.setdefault(x, []).extend(fs)
        if d:
            out[lang] = {k: list(dict.fromkeys(v)) for k, v in d.items()}
    return out


def _machine_path(name: str, rule: dict, form: str) -> bool:
    """A name that starts with `/` and is a path of the machine (`/usr/include/x.h`), so no file of the repo: not a
    string the code joins to a folder it computes (form "j": `__DIR__ . '/x.php'`), nor a name the profile's
    `import_local` calls the repo's own (a web app's `/src/x.js`)."""
    lrx = rule.get("local_rx")
    return name.startswith("/") and form != "j" and not (lrx and lrx.search(name))


def index_stems(nr: dict) -> tuple[str, ...]:
    """The files that stand for their folder in the languages of the run (each language profile's index_stem)."""
    return tuple(sorted({r["index"] for r in nr["rules"].values() if r["index"]}))


# ---------------------------------------------------------------- what a line names
class Resolver:
    """The repo's files, to tell what an include or import names (kind)."""

    def __init__(self, files: list[str], local: dict[str, dict[str, list[str]]] | None = None,
                 index_stems: tuple[str, ...] | list[str] = ()):
        self.files = set(files)
        self.index_stems = tuple(index_stems)                     # the languages' index_stem: __init__, index
        self.stem: dict[str, list[str]] = defaultdict(list)       # path without extension -> files
        self.name: dict[str, list[str]] = defaultdict(list)       # file name -> files
        self.dirs: dict[str, list[str]] = defaultdict(list)       # folder -> the files right in it
        self.ends: dict[str, set[str]] = defaultdict(set)         # last part -> files, stems, folders ending so
        self.local = local or {}                                  # see locals_of
        # (file, name) -> the file the last step of resolve gave (the one file of that name anywhere): a guess the
        # old build's debug info checks (linksurface.check_guesses)
        self.guesses: dict[tuple[str, str], str] = {}
        self._unique = False                                      # the last resolve answered by that step
        self._holders: dict[tuple[str, ...], set[str]] = {}       # code endings -> names of folders and code files
        for f in files:
            self.stem[_stem(f)].append(f)
            self.name[posixpath.basename(f)].append(f)
            self.dirs[posixpath.dirname(f)].append(f)
        for k in [*files, *self.stem, *self.dirs]:
            if k:
                self.ends[posixpath.basename(k)].add(k)

    def kind(self, ref: Ref, f: str, rule: dict, include_dirs: tuple[str, ...] = ()) -> tuple[str, list[str]]:
        """What the reference `ref` of file f names, read with f's language's rule (names.name_rules): (kind, the
        repo files: for own, and for a guess that found one). In this order:
        1. written as the repo's own (a path from f's folder, a relative import (form "r"); a name led by `.` or `/`,
           or the profile's `import_local`): its file; else, but for a path from f's folder, a guess (step 5) that
           finds one; else missing. Not a quoted include: C looks for it in the include folders too (steps 3 to 6);
        2. the standard library by its whole name: std;
        3. an exact file: the more precise name the line holds first (`import a.b.Foo`, whose profile captures the
           package a.b), a name the repo declares (_own; one whose manifest says where its files are and has
           none there is missing, at once), the file from f's folder (not for an angle
           include, nor a dotted name: Python 3 imports are absolute), the root, the profile's `import_roots`
           (none when it names none), the include folders, a folder of the language's code: own;
        4. the standard library by the name's first part (`os.path`): std;
        5. a guess (guesses): a module next to f, the one path ending so, the one file of that name anywhere; with no
           file, a name of the repo's own folders or code files (`import utils` and a utils/ of Python files);
        6. else a quoted include, or a name under one the repo declares (a go.mod module's package no file is in),
           is missing (a file the build makes); anything else outside."""
        name, form = ref.name, ref.form
        lrx = rule.get("local_rx")
        rel = form == "r" or name.startswith(("./", "../")) and form != "q"     # C looks for a quoted one in the
        if rel or (form != "q" and name.startswith((".", "/"))) or (lrx and lrx.search(name)):   # -I folders too
            fs = self._exact(ref, f, include_dirs, rule)
            if fs:
                return OWN, fs
            # a path from the file's folder names that file or none; a name only marked as the repo's (PHP
            # `require 'connect.inc'` found on the include path, `dirname(__DIR__) . '/setup/x.inc'`) may be the one
            # file of that name
            if fs is not None and not rel \
                    and (fs := self._find(name, f, include_dirs, ref.angle, rule, guess=True, form=form)):
                return GUESS, fs
            return MISSING, []
        if form != "q" and self._std(name, rule, top=False):
            return STD, []
        fs = self._exact(ref, f, include_dirs, rule)
        if fs:
            return OWN, fs
        if fs is None:
            return MISSING, []
        if self._std(name, rule, top=True):
            return STD, []
        if ref.full and (fs := self._find(ref.full, f, include_dirs, ref.angle, rule, floor=name, guess=True,
                                          form=form)):
            return GUESS, fs
        if fs := self._find(name, f, include_dirs, ref.angle, rule, guess=True, form=form):
            return GUESS, fs
        if self._anywhere(name, rule):
            return GUESS, []
        return (MISSING if form == "q" or self._declares(name, rule) else OUTSIDE), []

    def targets(self, ref: Ref, f: str, include_dirs: tuple[str, ...] = (), rule: dict | None = None) -> list[str]:
        """The repo files the reference names (kind: own, or a guess that found one); rule None: resolve only."""
        if rule is None:
            t = self.resolve(ref.name, f, include_dirs, ref.angle, form=ref.form)
            return [t] if t else []
        k, fs = self.kind(ref, f, rule, include_dirs)
        return fs if k in (OWN, GUESS) else []

    def _std(self, name: str, rule: dict, top: bool) -> bool:
        """A name of the standard library: the whole name, or (top) its first part when it is not a file name of
        the language (`os.path`, `std::fmt`; not `sys/types.h`, read whole)."""
        std, rx = rule["std"], rule["std_rx"]
        if name in std or (rx and rx.search(name)):
            return True
        if not top or Path(name).suffix in rule["code"] + rule["ifx"]:
            return False
        first = re.split(r"[./:]", name.strip("."), maxsplit=1)[0]
        return bool(first) and first in std

    def _exact(self, ref: Ref, f: str, inc: tuple[str, ...], rule: dict) -> list[str] | None:
        """The files ref names for sure. None: the repo's own name by a manifest that says where its files are, with
        no file there (_own): it names none, and no guess is to be made."""
        if ref.full and (fs := self._find(ref.full, f, inc, ref.angle, rule, floor=ref.name, guess=False,
                                          form=ref.form)):
            return fs
        own = None if ref.form == "r" else self._own(ref.name, rule)     # a relative import names no package
        if own is not None and not own:
            return None
        if own:
            if ref.full:                             # the file of the class the line names, among its package's
                last = re.split(r"[./:]", ref.full)[-1]
                own = [x for x in own if posixpath.basename(_stem(x)) == last] or own
            return own
        return self._find(ref.name, f, inc, ref.angle, rule, guess=False, form=ref.form)

    def _declares(self, name: str, rule: dict) -> bool:
        """name is, or is under (joined as the language joins names: joiners), a name the repo declares itself
        (local_names_from, a code file's @package)."""
        names = self.local.get(rule["lang"]) or {}
        seps = joiners(rule["form"], rule.get("sep") or "")
        return any(under(name, n, s) for n in names for s in seps)

    def _anywhere(self, name: str, rule: dict) -> bool:
        """A name the repo's own files could answer to though none is where it points: a file name (`a.h`, ending
        and all) some file of the repo has; else a name whose first part is a code file of the language or a
        folder that holds some (a script that puts its own folder first on the import path)."""
        if Path(name).suffix:
            if self.name.get(posixpath.basename(name)):
                return True
            if Path(name).suffix in rule["code"] + rule["ifx"] or rule["form"] != "dotted":
                return False
        key = rule["code"]
        if key not in self._holders:
            got = set()
            for f in self.files:
                if f.endswith(key):
                    d = posixpath.dirname(f)
                    got.add(posixpath.basename(_stem(f)))
                    if d:
                        got.add(posixpath.basename(d))
            self._holders[key] = got
        first = re.split(r"[./:]", name.strip("."), maxsplit=1)[0]
        return bool(first) and first in self._holders[key]

    def _path(self, c: str, rule: dict, ok=None) -> list[str]:
        """A path (no extension needed) -> its file (_at, among the files `ok` lets through), or a folder's files in
        the rule's language."""
        c = "" if c == "." else c
        if hit := self._at(c, ok):
            return [hit]
        return [f for f in self.dirs.get(c, ()) if f.endswith(rule["code"])] if c in self.dirs and rule["code"] \
            else []

    def _own(self, name: str, rule: dict) -> list[str] | None:
        """The files of a name the repo declares itself in this language. None: not one, or no file is found for
        it here (the other steps go on). An empty list: a manifest that says where the name's files are (`root`)
        declares it, and none is there (a file the build makes): no other place is to be looked at.
        - a name code files declare (the parser's @package: a Java package, a C# namespace): those files;
        - a name a manifest declares (the profile's `local_names_from`: a go.mod module path, a package.json name),
          whose entry says which folder beside the manifest the name stands for (`root`): the rest of the import
          is a path from that folder (a `root` that is a file stands for the name by itself). A language that
          names code by its folder (import_form "dir") has the folder's code files, any other the file there;
        - a name a manifest declares with no `root` only marks the import as the repo's own: its file is the one
          the whole name leads to under the manifest's folder and the import roots there, as an import is found
          from the repo's root. So a path always holds the name itself: no file that merely sits beside the
          manifest answers."""
        names = self.local.get(rule["lang"])
        if not names:
            return None
        sep = "." if rule["form"] == "dotted" else "/"
        parts = name.split(sep)
        for i in range(len(parts), 0, -1):
            if fs := names.get(sep.join(parts[:i])):
                specs = {f: sp for f in fs if (sp := spec_of(f, rule.get("names_from") or ()))}
                code = [f for f in fs if f not in specs and f.endswith(rule["code"])] if rule["code"] else []
                if code:
                    return code if not parts[i:] else None
                out = sorted({t for m, sp in specs.items()
                              for t in self._by_manifest(posixpath.dirname(m), sp, name, parts, i, rule)})
                return out if out or any(sp.get("root") for sp in specs.values()) else None
        return None

    def _by_manifest(self, d: str, spec: dict, name: str, parts: list[str], i: int, rule: dict) -> list[str]:
        """The files `name` names by the manifest in folder d that declares its first i parts (_own)."""
        def at(*xs: str) -> str:
            c = posixpath.normpath(posixpath.join(d, *xs))
            return "" if c == "." else c
        if spec.get("root"):
            top = at(spec["root"])
            if top in self.files:
                return [top]
            c = at(spec["root"], *parts[i:])
            if rule["form"] == "dir":
                return [f for f in self.dirs.get(c, ()) if f.endswith(rule["code"])]
            cands = [c]
        else:
            cands = [at(r, *parts) for r in ("", *(rule.get("roots") or ()))]
        ok = self._can(name, rule)
        return next(([hit] for c in cands if not c.startswith("..") and (hit := self._at(c, ok))), [])

    def _fit(self, fs: list[str], name: str, rule: dict) -> list[str]:
        """The files of fs a name can name: one written with no extension (a module, a package, `./b`) names code of
        the language only (`import mypy` is not mypy.ini), and never the manifest that declares the repo's names
        (`require "x"` is not x.gemspec, though a gemspec is code); one written with an extension (`a.h`,
        `./data.json`, `pkg/package.json`) names any file."""
        if not (rule.get("form") == "dotted" and "/" not in name) and Path(name).suffix:
            return fs
        keep = tuple(rule.get("code") or ()) + tuple(rule.get("ifx") or ())
        specs = rule.get("names_from") or ()
        return [t for t in fs if (not keep or t.endswith(keep)) and not spec_of(t, specs)]

    def _can(self, name: str, rule: dict):
        """The test of one file: `name` can name it (_fit). A file is picked among those that pass, so one of
        another kind with the same stem hides no module (`import sqlglot` is sqlglot/__init__.py though a
        sqlglot.png sits beside the folder; `./fmt` is fmt.js though fmt.json is there too)."""
        return lambda t: bool(self._fit([t], name, rule))

    def _ending(self, path: str, rule: dict, ok=None) -> list[str]:
        """The one file, stem or folder whose path ends with the last two parts of `path` or more (Java under
        src/main/java, Python under src/): the longest such ending that one of them has."""
        parts = path.split("/")
        for k in range(len(parts), 1, -1):
            end = "/".join(parts[-k:])
            hs = [x for x in self.ends.get(parts[-1], ()) if x == end or x.endswith("/" + end)]
            if len(hs) == 1:
                h = hs[0]
                return [h] if h in self.files else self._path(h, rule, ok)
            if len(hs) > 1:
                return []
        return []

    def _find(self, name: str, f: str, include_dirs: tuple[str, ...], angle: bool, rule: dict,
              floor: str = "", guess: bool = True, form: str = "") -> list[str]:
        """The files a name names: resolve; a folder (its files in the language); a dotted name that names no file,
        by its longest leading part that does (`a.b.x` of `from a.b import x`: x is a name of a/b.py), never
        shorter than `floor`; a path whose ending is one of the language's and names no file, by its stem (TS
        `import "./b.js"` is b.ts; the `.merge` of `lodash.merge` is no ending).
        A name written with no extension (a module, a package, `./b`) names code of the language only (`import
        mypy` is not mypy.ini; _fit); one written with an extension (`a.h`, `./data.json`) any file. `guess`: also from
        f's folder for a dotted name, the one file or folder whose path ends the same way (_ending), the one file
        of that name anywhere, the folder of a shortened dotted name; without it, only exact places (`from
        taskcluster.exceptions import X` is not every file of a taskcluster/ folder at the root when no
        taskcluster/exceptions.py is there: a longer name's ending may be). A path of the machine (_machine_path)
        names none, by no guess either."""
        if _machine_path(name, rule, form):
            return []
        dotted = rule["form"] == "dotted" and "/" not in name
        langs = rule["code"] + rule["ifx"]
        stemmed = False
        whole = name
        while True:
            ok = self._can(name, rule)

            def fit(fs: list[str], name: str = name) -> list[str]:
                return self._fit(fs, name, rule)
            if fs := fit([t] if (t := self.resolve(name, f, include_dirs, angle, rule, form,
                                                   here=guess or not dotted, guess=guess)) else []):
                if self._unique:
                    self.guesses[(f, name)] = fs[0]
                return fs
            path = "" if form == "r" or name.startswith(".") else name.replace(".", "/") if dotted \
                else posixpath.normpath(name)
            rel = posixpath.normpath(posixpath.join(posixpath.dirname(f), name)) if not dotted and not angle else ""
            for c in (rel, path):                # a folder for sure: only the whole name's (a shorter one's
                if c and not c.startswith("..") and c in self.dirs and (guess or name == whole) \
                        and (fs := fit(self._path(c, rule, ok))):          # folder is a guess: below)
                    return fs
            if guess and path and not path.startswith("..") and (fs := fit(self._ending(path, rule, ok))):
                return fs
            if dotted and "." in name.strip(".") and len(short := name.rsplit(".", 1)[0]) > len(floor):
                name = short
            elif rule["form"] == "path" and Path(name).suffix in langs and not stemmed:
                name, stemmed = _stem(name), True
            else:
                return []

    def _at(self, c: str, ok=None) -> str | None:
        """The file at path c: c itself; else the one file whose path without its ending is c; else the one that
        stands for the folder c (the languages' index stems). `ok`: a test of the files the name can name (_can):
        the one file is picked among those."""
        if c in self.files:
            return c
        for k in (c, *(f"{c}/{i}" for i in self.index_stems)) if c else self.index_stems:
            hs = [h for h in self.stem.get(k, ()) if ok is None or ok(h)]
            if len(hs) == 1:
                return hs[0]
        return None

    def resolve(self, ref: str, f: str, include_dirs: tuple[str, ...] = (), angle: bool = False,
                rule: dict | None = None, form: str = "", here: bool = True, guess: bool = True) -> str | None:
        """The file `ref` (written in file f) names. `rule`: f's language's rule (names.name_rules), which says how
        its names are read; with none, `ref` is a plain path. `form`: how the line is written (Ref.form).
        - a relative import (form "r"): from f's folder only; in a language of dotted names (`import_form`), one
          folder up for each leading dot past the first (`from ..x.y import z`), and a name of dots only is that
          folder itself (the file that stands for it);
        - any other: relative to f's folder (`here`; not for C's `#include <...>`), then from the repo root, then
          from the profile's `import_roots` and the include folders. A name whose parts something else than `/`
          joins is also read as a path: the profile's `import_sep` (without a first part that stands for the
          package's own root, `import_self`), and a dot only where the profile says names are dotted (`a.b` is
          a/b; in any other language `util.h` and `lodash.merge` are whole names);
        - a name that starts with `/`: a string the code joins to a folder it computes (form "j") is looked for
          from f's folder, then from the root; one the profile's `import_local` calls the repo's own, from the
          root; any other is a path of the machine (`/usr/include/x.h`), no file of the repo;
        - then (`guess`) the one file with that name (never for a name of the language's standard library: C's
          `locale.h` is not ext/intl/locale/locale.h); that last step is a guess (self._unique), which the old
          build checks.
        None when it is not a file of the repo (or not one)."""
        self._unique = False
        rule = rule or {}
        sep = rule.get("sep") or ""
        at = posixpath.dirname(f)
        cands = []
        if form == "r":
            up, name = at, ref
            if rule.get("form") == "dotted" and ref.startswith(".") and "/" not in ref:
                name = ref.lstrip(".").replace(".", "/")
                for _ in range(len(ref) - len(ref.lstrip(".")) - 1):
                    if not up:                           # above the repo's root: no folder of the repo
                        return None
                    up = posixpath.dirname(up)
            c = posixpath.normpath(posixpath.join(up, name))
            cands.append("" if c == "." else c)
        elif ref.startswith("/"):
            if _machine_path(ref, rule, form):
                return None
            inner = posixpath.normpath(ref.lstrip("/"))
            # joined to a folder the code computes (`__DIR__ . '/Fmt.php'`): the importer's, or the root
            cands += [posixpath.normpath(posixpath.join(at, inner)), inner] if form == "j" else [inner]
        else:
            if not angle and here:
                cands.append(posixpath.normpath(posixpath.join(at, ref)))
            cands.append(posixpath.normpath(ref))
            joined = ""                 # the name as a path, where something else than `/` joins its parts
            if sep and sep in ref:
                parts = [x for x in ref.split(sep) if x]
                joined = "/".join(parts[1:] if parts and parts[0] in (rule.get("self") or ()) else parts)
            elif rule.get("form") == "dotted" and "/" not in ref and "." in ref.strip("."):
                joined = ref.strip(".").replace(".", "/")                        # a dotted module: a.b -> a/b
            if joined:
                cands.append(joined)
            if not ref.startswith(("./", "../")):                                # a path from f's folder has no root
                cands += [posixpath.normpath(posixpath.join(r, x)) for r in rule.get("roots") or ()
                          for x in (ref, joined) if x]
            cands += [posixpath.normpath(posixpath.join(d, ref)) for d in include_dirs]
        ok = self._can(ref, rule) if rule else None
        for c in cands:
            if c.startswith(("..", "/")):
                continue
            if hit := self._at(c, ok):
                return hit
        hs = self.name.get(posixpath.basename(ref), ()) if guess else ()
        if len(hs) == 1 and ref not in (rule.get("std") or ()):
            self._unique = True
            return hs[0]
        return None


def includers(ws: Workspace, files: list[str], exts: dict[str, str], known: set[str]) -> dict[str, set[str]]:
    """File name -> the languages of the files (in a language the kit has) that include or import it: from the
    facts (one read of every file there), or, for facts made before they held it, by reading the files again."""
    f_ = read_json(facts_path(ws.top), default={})
    if "ref_exts" in f_:
        return {n: {lang for x in xs if (lang := ext_lang("f" + x if x.startswith(".") else x, exts)) in known}
                for n, xs in f_["ref_exts"].items()}
    out: dict[str, set[str]] = defaultdict(set)
    for f in files:
        if (lang := ext_lang(f, exts)) in known and (p := ws.source / f).is_file() and p.stat().st_size < 2_000_000:
            for r in refs_of(name_rules(ws), f, p.read_text(errors="replace")):
                out[Path(r.name).name].add(lang)
    return out
