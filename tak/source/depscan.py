"""Used-surface inventory of third-party packages (`tak deps scan`).

Scripts find facts, agents make choices: this module reads the source repo's
manifests and imports and writes the draft .tak/deps/draft.json (the dep-lister answers it; deps.finalize
writes the final list .tak/deps/inventory.json, the same shape):
  {"at", "scanner", "local": [...], "stdlib": [...], "guessed": [...], "packages": [
     {"name": "networkx", "imports": ["networkx"], "declared_in": ["pyproject.toml"],
      "dev": false, "imported": true, "test_only": false, "files": [...], "n_sites": 14,
      "surface": [{"symbol": "networkx.DiGraph", "count": 5, "examples": ["g = nx.DiGraph()"]}]}]}
Scanners (profile `source.import_scanner`): python_ast | c_include | syntax (the language's parser, tak/core/syntax.py), read by
tak/source/analyze/imports.py, whose resolver also says which imports are the repo's own and which the standard
library (the analysis's links read the same answer). The profile says how an import names its package and where
packages are declared (see tak/profiles/pairs.py, Side).
"""

from __future__ import annotations

import ast
import json
import re
from collections import Counter
from pathlib import Path

from tak.core import syntax
from tak.core.paths import glob_path, rooted_glob, under
from tak.core.util import TakError
from tak.profiles.pairs import scanner_of
from tak.source import repo
from tak.source.analyze import imports as im
from tak.source.analyze.names import side_rule
from tak.source.repo import outside, submodule_files, submodules

# the phase of the dependency step: its receipts and its lines of the warnings book (tak/source/deps.py, depspike.py,
# depsmd.py), named here, below each of them
PHASE = "deps"


def package_entry(name: str, declared_in: list | None = None, dev: bool = False, imported: bool = False,
                  **extra) -> dict:
    """A package of the inventory that no import of the scanned code holds (declared only, a library the analysis
    found, a submodule, one the dep-lister added): no imports, files or surface; `extra` keys after those."""
    return {"name": name, "imports": [], "declared_in": [] if declared_in is None else declared_in, "dev": dev,
            "imported": imported, "test_only": False, "files": [], "n_sites": 0, "surface": [], **extra}


def norm_pkg(name: str) -> str:
    """A package name as tak compares it, in any language: lower case, each run of `-`, `_`, `.` one `-` (no two
    packages of one registry differ only there); blanks around it are not part of it (a scanner may capture
    `" + "` out of a string concatenation, and an agent answering it writes `"+"`). For names of the source side
    only: a target's package names are compared by tak/run/targetpkgs.py norm_name, and no step compares a name of
    one side with a name of the other."""
    return re.sub(r"[-_.]+", "-", name.strip()).lower()


# ---------------------------------------------------------------- manifests
def glob_files(root: Path, glob: str, skip=()) -> list[Path]:
    """Files of the repo a glob matches, outside the language's `skip_dirs` (dependency and build folders)."""
    return [p for p in sorted(root.glob(glob)) if p.is_file()
            and not any(part in skip for part in p.relative_to(root).parts[:-1])]


def declared_deps(root: Path, specs: list[dict], skip=(), files: list[str] | None = None,
                  dev_words=()) -> dict[str, dict]:
    """The profile's `manifest_deps`, any language: declared package -> {"name", "declared_in", "dev"} (dev: only
    ever declared for development). {glob, json_keys = {key = dev}}: the keys of those JSON objects; {glob, regex,
    dev}: one group per name; `block` (a regex, group 1): the names are read only inside its matches (a TOML table,
    a YAML mapping, a Gemfile `group :test do` block), as a block holds Go's imports. A manifest whose file name
    holds one of the language's `dev_words` (requirements-dev.txt) declares for development only. `files`: the
    repo's (tak/source/repo.py, outside `skip`), where the globs are matched."""
    every = [f for f in (repo.listed(root, skip) if files is None else files) if outside(f, skip)]
    out: dict[str, dict] = {}
    for spec in specs:
        for p in [root / f for f in rooted_glob(every, spec["glob"]) if (root / f).is_file()]:
            rel = str(p.relative_to(root))
            text = p.read_text(errors="replace")
            found: list[tuple[str, bool]] = []
            if "json_keys" in spec:
                try:
                    d = json.loads(text)
                except json.JSONDecodeError as e:
                    raise TakError(f"cannot parse manifest {rel}: {e}") from e
                for key, dev in spec["json_keys"].items():
                    found += [(n, bool(dev)) for n in (d.get(key) or {} if isinstance(d, dict) else {})]
            else:
                parts = [b.group(1) or "" for b in re.finditer(spec["block"], text)] if spec.get("block") else [text]
                found += [(m.group(1), bool(spec.get("dev"))) for part in parts for m in re.finditer(spec["regex"], part)]
            dev_file = any(w in p.name for w in dev_words)
            for name, dev in found:
                dev = dev or dev_file
                e = out.setdefault(norm_pkg(name), {"name": name, "declared_in": [], "dev": True})
                if rel not in e["declared_in"]:
                    e["declared_in"].append(rel)
                e["dev"] = e["dev"] and dev
    return out


def forced(mod: str, force: dict[str, str] | None, seps: str = "./") -> str | None:
    """The package an import belongs to by the dep-lister's word (`force`: an import name as the code writes it ->
    the package it added), the longest name that holds it (`yaml` holds `yaml.safe_load`); None when none does."""
    best = None
    for k, name in (force or {}).items():
        if k and (mod == k or any(mod.startswith(k + s) for s in seps)) and (best is None or len(k) > len(best[0])):
            best = (k, name)
    return best[1] if best else None


# ---------------------------------------------------------------- python scanner
class _Uses(ast.NodeVisitor):
    """Collect imports and the dotted names used through them."""

    def __init__(self):
        self.imports: list[tuple[str, int]] = []     # (module path, lineno); level>0 imports are skipped
        self.bind: dict[str, str] = {}               # local name -> dotted target
        self.uses: list[tuple[str, int]] = []        # (dotted symbol, lineno)

    def visit_Import(self, node):
        for a in node.names:
            self.imports.append((a.name, node.lineno))
            if a.asname:
                self.bind[a.asname] = a.name
            else:
                top = a.name.split(".")[0]
                self.bind[top] = top

    def visit_ImportFrom(self, node):
        if node.level or not node.module:
            return
        self.imports.append((node.module, node.lineno))
        for a in node.names:
            if a.name == "*":
                self.uses.append((f"{node.module}.*", node.lineno))
                continue
            self.bind[a.asname or a.name] = f"{node.module}.{a.name}"
            self.uses.append((f"{node.module}.{a.name}", node.lineno))


def _dotted(n: ast.AST) -> list[str] | None:
    parts = []
    while isinstance(n, ast.Attribute):
        parts.append(n.attr)
        n = n.value
    if isinstance(n, ast.Name):
        return [n.id, *reversed(parts)]
    return None


def scan_python_file(text: str) -> tuple[list[tuple[str, int]], list[tuple[str, int]]]:
    """-> (imports, uses): module paths imported, and dotted symbols used (resolved through import aliases)."""
    tree = ast.parse(text)
    v = _Uses()
    v.visit(tree)     # generic_visit recurses, so imports inside functions count too
    parents: dict[int, ast.AST] = {}
    for node in ast.walk(tree):
        for ch in ast.iter_child_nodes(node):
            parents[id(ch)] = node
    for node in ast.walk(tree):
        if not isinstance(node, (ast.Name, ast.Attribute)):
            continue
        par = parents.get(id(node))
        if isinstance(par, ast.Attribute) and par.value is node:
            continue    # the outer attribute chain is counted instead
        parts = _dotted(node)
        if not parts or parts[0] not in v.bind:
            continue
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
            continue
        sym = ".".join([v.bind[parts[0]], *parts[1:]])
        v.uses.append((sym, getattr(node, "lineno", 0)))
    return v.imports, v.uses


def py_package_of(module: str, declared: dict[str, dict], aliases: dict[str, str]) -> str:
    parts = module.split(".")
    for i in range(len(parts), 0, -1):
        pre = ".".join(parts[:i])
        if pre in aliases:
            return aliases[pre]
    if len(parts) > 1 and norm_pkg("-".join(parts[:2])) in declared:     # namespace packages: google.genai
        return declared[norm_pkg("-".join(parts[:2]))]["name"]
    if norm_pkg(parts[0]) in declared:
        return declared[norm_pkg(parts[0])]["name"]
    return parts[0].replace("_", "-")


# ---------------------------------------------------------------- C scanner
def c_package_of(header: str) -> str:
    """The package an included file of no repo and no standard library stands for: its first folder
    (`boost/asio.hpp` -> boost), else its name without its ending, whatever the ending is (`foo.hxx`, `zlib.h`,
    `tables.inc`): no list of one language's header endings."""
    if "/" in header:
        return header.split("/")[0]
    return Path(header).stem or header


# ---------------------------------------------------------------- inventory
class _Pkg:
    def __init__(self, name):
        self.name = name
        self.imports: set[str] = set()
        self.files: dict[str, bool] = {}           # file -> is test file
        self.sym: Counter = Counter()
        self.examples: dict[str, list[str]] = {}

    def use(self, sym: str, line: str):
        self.sym[sym] += 1
        ex = self.examples.setdefault(sym, [])
        line = line.strip()[:160]
        if line and line not in ex and len(ex) < 3:
            ex.append(line)


def build_inventory(root: Path, side, at: str, is_test=None, only: set[str] | None = None,
                    force: dict[str, str] | None = None, include_dirs: tuple[str, ...] = ()) -> dict:
    """side = profile.source (Side). `is_test(rel)`: the analysis's test files; default: the pair's test globs.
    `only`: scan just these files (the analysis's roles). `force`: import name -> package, the packages the
    dep-lister added (the rules missed them): those imports are that package's whatever the rules say. The files
    are the repo's (tak/source/repo.py); with `only`, the code is those of them, else every one outside dot folders
    and the language's `skip_dirs`, which also bound the manifests and build files read. Whether an import is the
    repo's own is the resolver's answer (analyze/imports.py Resolver.kind, the one the analysis's links read;
    `include_dirs`: the analyst's): own or missing is local, std the standard library, outside a package; a guess
    (no exact file, a name the repo's files could answer to) is local unless a manifest declares a package of that
    name (the profile's `manifest_deps`; a language with none, like C's includes, declares nothing), and is listed
    in "guessed". A git submodule of the repo is a dependency checked out in it (tak/source/repo.py submodules), in
    any language: an import no file of the repo answers that names a file inside one is that submodule's package
    (`"vendored"`: its folder), and one the code never names is declared and not imported, like a manifest's."""
    scanner = scanner_of(side)          # none: the language's imports are not read (the dep-lister reads them)
    every = repo.listed(root, side.skip_dirs)
    tree = [f for f in every if outside(f, side.skip_dirs)]      # the repo's own folders: no dependency, no build
    files = [f for f in (tree if only is None else every) if f.endswith(tuple(side.exts))
             and (only is None or f in only) and (root / f).is_file()]

    if is_test is None:
        def is_test(f):
            return any(glob_path(f, g) for g in side.tests)

    pkgs: dict[str, _Pkg] = {}
    stdlib_seen: set[str] = set()
    local_seen: set[str] = set()
    guessed: set[str] = set()
    declared: dict[str, dict] = {}
    errors: list[str] = []
    rule = side_rule(side)
    fold = getattr(side, "name_fold", "")
    lang = syntax.of(side.lang, getattr(side, "syntax", None))
    lang = lang if lang.ok else None
    own = im.local_decls(root, side.local_names_from, every, side.skip_dirs, fold, im.package_langs())
    stems = (side.index_stem,) if getattr(side, "index_stem", "") else ()
    index = im.Resolver(every, {side.lang: own} if own else {}, stems)
    subs = {s["path"]: s for s in submodules(root)}
    dep_at = {f: p for p, fs in (submodule_files(root, side.skip_dirs) if subs else {}).items() for f in fs}
    dep_index = im.Resolver(sorted(dep_at), {}, stems) if dep_at else None     # the files inside the submodules
    sep = "." if side.import_form == "dotted" else "/"     # how a name sits under a package (a.b.C, a/b/c)

    def pkg(name):
        return pkgs.setdefault(name, _Pkg(name))

    def top(mod: str) -> str:
        return re.split(r"[./:]", mod.strip("."), maxsplit=1)[0]

    if scanner == "python_ast":
        declared = declared_deps(root, side.manifest_deps, side.skip_dirs, tree, side.dev_words)

        def package(mod: str) -> str:
            return py_package_of(mod, declared, side.import_aliases)

        def is_declared(mod: str) -> bool:
            return norm_pkg(package(mod)) in declared
        seps, std_name, local_name = ".", top, top
    elif scanner == "c_include":         # no manifest: a library a build file links is the dep-lister's to find
        def package(mod: str) -> str:
            return c_package_of(mod)

        def is_declared(mod: str) -> bool:
            return False
        seps, std_name, local_name = "/", str, str
    else:
        pkg_rx = re.compile(side.package_regex) if side.package_regex else None
        declared = {k: d for k, d in declared_deps(root, side.manifest_deps, side.skip_dirs, tree,
                                                   side.dev_words).items() if d["name"] not in own}
        names = sorted((d["name"] for d in declared.values()), key=len, reverse=True)

        def package(mod: str) -> str:
            pm = pkg_rx.search(mod) if pkg_rx else None
            return next((n for n in names if under(mod, n, sep)), None) or (pm and pm.group(1)) or top(mod)

        def is_declared(mod: str) -> bool:
            return any(under(mod, n, sep) for n in names)
        seps, std_name, local_name = "./:", top, str

    def place(r, f: str) -> str | None:
        """The package an import of f is of; None when it is the repo's own or the standard library."""
        mod = r.name
        if fn := forced(mod, force, seps):
            return fn
        kind, _ = index.kind(r, f, rule, include_dirs)
        if kind == im.STD:
            stdlib_seen.add(std_name(mod))
            return None
        if dep_index is not None and kind in (im.MISSING, im.OUTSIDE):     # no file or name of the repo's own
            there = dep_index.kind(r, f, rule, include_dirs)[1]
            if there:
                return subs[dep_at[there[0]]]["name"]
        if kind == im.OUTSIDE or (kind == im.GUESS and is_declared(mod)):
            return package(mod)
        local_seen.add(local_name(mod))
        if kind == im.GUESS:
            guessed.add(mod)
        return None

    def by_parser(f: str, text: str) -> None:
        """f's imports as the language's parser reads them (tak/core/syntax.py): each one's package, with the import
        line as its example."""
        for r in im.import_refs(text, "", lang, f):
            if name := place(r, f):
                p = pkg(name)
                p.imports.add(r.name)
                p.files[f] = is_test(f)
                p.use(r.name, r.text)

    if scanner == "python_ast":
        for f in files:
            text = (root / f).read_text(errors="replace")
            try:
                imports, uses = scan_python_file(text)
            except im.UNREAD as e:          # the parser reads its imports (as analyze/imports.py refs_of does); with
                if lang is not None:        # no parser the file is not read, and the dep-lister is told which
                    by_parser(f, text)
                else:
                    errors.append(f"{f}: {e.msg} (line {e.lineno})" if isinstance(e, SyntaxError) else f"{f}: {e!r}")
                continue
            lines = text.splitlines()
            mine: dict[str, str] = {}                  # an imported module -> its package
            for mod, ln in imports:
                if name := place(im.Ref(mod, False, ln, ""), f):
                    p = pkg(name)
                    p.imports.add(mod)
                    p.files[f] = is_test(f)
                    mine[mod] = name
            for sym, ln in uses:                       # a name used through an import of a package
                m = max((k for k in mine if sym == k or sym.startswith(k + ".")), key=len, default=None)
                if m:
                    pkg(mine[m]).use(sym, lines[ln - 1] if 0 < ln <= len(lines) else "")
    elif lang is not None:                        # the language's parser (tak/core/syntax.py); none: not read
        for f in files:
            by_parser(f, (root / f).read_text(errors="replace"))

    out = []
    for name, p in pkgs.items():
        d = declared.get(norm_pkg(name)) or declared.get(name) or {}
        out.append({
            "name": name, "imports": sorted(p.imports), "declared_in": d.get("declared_in", []),
            "dev": d.get("dev", False), "imported": True,
            "test_only": bool(p.files) and all(p.files.values()),
            "files": sorted(p.files), "n_sites": sum(p.sym.values()),
            "surface": [{"symbol": s, "count": c, "examples": p.examples.get(s, [])}
                        for s, c in sorted(p.sym.items(), key=lambda kv: (-kv[1], kv[0]))][:300],
        })
    known = {norm_pkg(p["name"]) for p in out}
    for key, d in declared.items():
        if norm_pkg(key) not in known:     # declared but never imported (CLI tools, plugins, dev tools)
            out.append(package_entry(d["name"], d["declared_in"], d["dev"]))
    manifest = [".gitmodules"] if (root / ".gitmodules").is_file() else []
    by_name = {norm_pkg(e["name"]): e for e in out}
    for path, sub in subs.items():           # each submodule is a declared dependency with its copy in the repo
        e = by_name.get(norm_pkg(sub["name"]))
        if e is None:
            e = package_entry(sub["name"])
            out.append(e)
        e["declared_in"] = sorted({*e["declared_in"], *manifest})
        e["vendored"] = path
    out.sort(key=lambda e: (not e["imported"], -e["n_sites"], e["name"].lower()))
    return {"at": at, "scanner": scanner, "files_scanned": len(files), "local": sorted(local_seen),
            "stdlib": sorted(stdlib_seen), "guessed": sorted(guessed), "errors": errors, "packages": out}
