"""The facts tak gathers before the analyst works (facts.json, TREE.md): files, writes, licences, third-party code,
embedded code, generator hints; the paths the analyst must decide one by one (must_look); the tree view."""

from __future__ import annotations

import hashlib
import posixpath
import re
import subprocess
from collections import defaultdict
from pathlib import Path

from tak.core import git, paths
from tak.core.paths import glob_name, glob_path, under_any
from tak.core.util import TakError, now, read_json, write_json
from tak.run import hints as hints_
from tak.run.modulesjson import BINARY, NO_EXT
from tak.run.ws import Workspace
from tak.source import repo
from tak.source.analyze.base import (
    COPIED,
    GENERATED,
    _dir_at,
    build_file_globs,
    embedded_specs,
    ext_lang,
    facts_path,
    found,
    lang_exts,
    tree_path,
    write_call_rule,
)
from tak.source.analyze.imports import Resolver, index_stems, locals_of, refs_of
from tak.source.analyze.names import name_rules
from tak.source.repo import repo_files, skip_dirs, submodule_files, submodules

# Words of file and folder names that often mark tests, copied libraries, licences and generated files, in any
# language. They only add entries the analyst must look at; the analyst gives the roles.
TEST_NAME = re.compile(r"(^|[/_.-])(tests?|specs?|testing|testsuite)([/_.-]|$)", re.IGNORECASE)
VENDOR_DIR = re.compile(r"(^|/)(third[_-]party|vendor|vendored|extern|external)/", re.IGNORECASE)
# a folder with a licence of its own is often a copied library (vendored-plan.md 4.1); a doc folder's licence is
# its parent's (tests/unity/docs/license.txt: Unity, copied in)
LICENSE_FILE = re.compile(r"^(LICEN[CS]E|COPYING|NOTICE|COPYRIGHT)", re.IGNORECASE)
DOC_DIRS = {"doc", "docs", "documentation"}
# files that list the third-party code a repo holds (php-src README.REDIST.BINS, Firefox ThirdPartyPaths.txt)
THIRD_PARTY_FILE = re.compile(r"LICEN|COPYING|NOTICE|CREDITS|REDIST|THIRD.?PARTY|ATTRIBUTION|VENDOR", re.IGNORECASE)
GEN_MARK = re.compile(rb"@generated|DO NOT EDIT|[Aa]utomatically generated|[Gg]enerated (?:by|from) |"
                      rb"[Gg]enerated file")
LIST_CAP = 2000
# a line that opens a file to write it: a quoted write mode of an fopen-style call (C, Python, Ruby, PHP, Lua...) or a
# write-file call of a language (its profile's `write_call`; the name is then a token of the line), or a shell
# redirect right before the name (`gen.pl < in.txt > out.h`, `cat > x.c <<EOF`; not `a > b`: the name must be a code
# file of the repo)
WRITE_MODE = re.compile(rb"""["'](?:w|wb|wt|w\+|w\+b|wb\+)["']""")
REDIRECT = re.compile(rb"\S[ \t]+>>?[ \t]*[\"']?([^\s\"'<>|;&()]+)")
PATH_TOKEN = re.compile(rb"[\w.+/-]+")


def facts(ws: Workspace) -> dict:
    """Cheap facts about the source repo, safe on a very big one: one read of each file's head and its lines."""
    depth = int(ws.config["analyze"]["tree_depth"])
    exts = lang_exts(ws.profile.source.lang, ws.drafts)
    test_globs = ws.profile.source.tests
    files = repo_files(ws)
    dirs: dict[str, dict] = defaultdict(lambda: {"files": 0, "bytes": 0, "lines": 0, "langs": defaultdict(int)})
    langs: dict[str, dict] = defaultdict(lambda: {"files": 0, "lines": 0})
    build, test_like, gen, vend, big = [], [], [], [], []
    big_n = int(ws.config["analyze"].get("big_file_lines", 20000))
    build_globs = build_file_globs(ws.drafts)
    calls = write_call_rule(ws.drafts)
    write_rx = re.compile(WRITE_MODE.pattern + b"|" + calls.pattern) if calls else WRITE_MODE
    refs: list[tuple[str, object]] = []                              # (file, imports.Ref)
    real: list[str] = []
    nr = name_rules(ws)
    specs = embedded_specs(ws.profile.source.lang, ws.drafts)
    emb_names = {Path(f).name for f in files if Path(f).suffix in specs}
    emb_rx = re.compile("|".join(re.escape(n) for n in sorted(emb_names, key=len, reverse=True)).encode()) \
        if emb_names else None
    named: dict[str, list[tuple[str, str]]] = defaultdict(list)    # a generator's input -> build lines naming it
    code_names = {Path(f).name for f in files if Path(f).suffix in exts}
    writes: list[tuple[str, str, int]] = []                          # (written name, writer, line)
    code_lines: dict[str, int] = {}
    lic: list[tuple[str, str, str]] = []                             # (licence file not at the root, its line, hash)
    root_lic: set[str] = set()
    third: list[tuple[str, bytes]] = []                              # (a file that may list third-party code, data)
    for f in files:
        p = ws.source / f
        if not p.is_file() or p.is_symlink():
            continue
        size = p.stat().st_size
        binary = repo.binary(p)
        lines = 0
        if not binary:
            data = p.read_bytes()
            lines = data.count(b"\n")
            if GEN_MARK.search(data[:2048]):
                gen.append({"path": f, "why": "a generated-code marker in the first lines"})
            elif size > 100_000 and lines < 3:
                gen.append({"path": f, "why": f"{size // 1024} KB on {lines + 1} lines (minified or generated)"})
            if size < 2_000_000:
                refs += [(f, r) for r in refs_of(nr, f, data.decode("utf-8", "replace"))]
                if emb_rx and Path(f).suffix not in exts and emb_rx.search(data):
                    _named_in(f, data, emb_rx, named)
                if not (TEST_NAME.search(f) or any(glob_path(f, g) for g in test_globs)):
                    writes += _writes(f, data, code_names, write_rx)
                if THIRD_PARTY_FILE.search(Path(f).name) and Path(f).suffix not in exts and data[:2] != b"#!":
                    third.append((f, data))                          # a list is text, not a program
            if LICENSE_FILE.match(Path(f).name):
                h = hashlib.sha1(data).hexdigest()
                if "/" in f:
                    lic.append((f, _copyright_line(data), h))
                else:
                    root_lic.add(h)
        if Path(f).suffix in exts:
            code_lines[f] = lines
        lang = BINARY if binary else ext_lang(f, exts)
        if lines > big_n and Path(f).suffix in exts:
            big.append({"path": f, "lines": lines})
        d = dirs[_dir_at(f, depth)]
        d["files"] += 1
        d["bytes"] += size
        d["lines"] += lines
        d["langs"][lang] += 1
        langs[lang]["files"] += 1
        langs[lang]["lines"] += lines
        if glob_name(f, build_globs):
            build.append(f)
        if TEST_NAME.search(f) or any(glob_path(f, g) for g in test_globs):
            test_like.append(f)
        if VENDOR_DIR.search(f):
            vend.append(f)
        real.append(f)
    index = Resolver(real, locals_of(ws.source, nr, real), index_stems(nr))
    odd = {Path(f).name for f in real if Path(f).suffix not in exts}
    ref_exts: dict[str, set[str]] = defaultdict(set)    # a file name in no known language -> who includes it
    edges: dict[tuple[str, str], int] = defaultdict(int)
    seen: set[tuple[str, int, str]] = set()             # one statement naming several things counts once
    for f, r in refs:
        if Path(r.name).name in odd:
            ref_exts[Path(r.name).name].add(Path(f).suffix or NO_EXT)
        here = _dir_at(f, depth)
        rule = nr["rules"].get(ext_lang(f, nr["exts"]))
        for to in {_dir_at(t, depth) for t in index.targets(r, f, rule=rule)} - {here}:
            if (f, r.at, to) not in seen:
                seen.add((f, r.at, to))
                edges[(here, to)] += 1
    vend_dirs = sorted({f[:m.end()] for f in vend if (m := VENDOR_DIR.search(f))})
    attr = _attr_hints(ws.source, real)
    # only the repo's own word (.gitattributes) hides the hints below it; a folder's name is a hint like the others
    # (an `extern/` of the project's own code would hide a copied library inside it)
    hinted = list(attr["vendored"])
    lic_dirs = _license_dirs(lic, code_lines, root_lic, hinted)
    named_tp = _named_third_party(third, real, code_lines, [*hinted, *(x["path"] for x in lic_dirs)])

    def cap(xs: list) -> dict:
        return {"count": len(xs), "items": xs[:LIST_CAP]}
    out = {
        "at": now(), "files": len(files), "tree_depth": depth,
        "langs": dict(sorted(langs.items(), key=lambda kv: -kv[1]["lines"])),
        "dirs": {k: {**v, "langs": dict(v["langs"])} for k, v in sorted(dirs.items())},
        "build_files": cap(build), "test_like": cap(test_like),
        "generated_hints": cap(gen), "vendored_hints": cap(vend_dirs),
        "license_dirs": cap(lic_dirs), "named_third_party": cap(named_tp),
        "edges": [{"from": a, "to": b, "count": n} for (a, b), n in sorted(edges.items(), key=lambda kv: -kv[1])],
        "ref_exts": {k: sorted(v) for k, v in sorted(ref_exts.items())},
        # the analyst must give each of these its own entry (verify: _must_look)
        "big_files": sorted(big, key=lambda x: -x["lines"]),
        "embedded_inputs": _embedded_inputs([f for f in real if Path(f).suffix in specs], specs, named),
        "written_by": _written(writes, [f for f in real if Path(f).suffix in exts]),
        **{f"attr_{k}": v for k, v in attr.items()},
    }
    if subs := submodules(ws.source):        # dependencies checked out in the repo: none of their files is in `files`
        inside = submodule_files(ws.source, skip_dirs(ws))
        out["submodules"] = [{**s, "files": len(inside.get(s["path"], []))} for s in subs]
    write_json(facts_path(ws), out)
    tree_path(ws).write_text(_tree_md(out, max_rows=int(ws.config["analyze"].get("tree_lines", 1500))))
    return {"files": out["files"], "dirs": len(out["dirs"]), "langs": list(out["langs"])[:10],
            "edges": len(out["edges"])}


def _writes(f: str, data: bytes, names: set[str], write_rx: re.Pattern = WRITE_MODE) -> list[tuple[str, str, int]]:
    """Lines of file f that open a file named like a code file of the repo to write it: (the name as written, f,
    line). The regexes run on the whole file; only their hits are looked at one by one."""
    out = []
    for m in REDIRECT.finditer(data):
        if posixpath.basename(m.group(1).decode("utf-8", "replace")) in names:
            out.append((m.group(1).decode("utf-8", "replace"), f, data.count(b"\n", 0, m.start()) + 1))
    for m in write_rx.finditer(data):
        a, b = data.rfind(b"\n", 0, m.start()) + 1, data.find(b"\n", m.end())
        line = data[a:b if b >= 0 else len(data)]
        for t in PATH_TOKEN.findall(line) if len(line) <= 400 else []:
            if posixpath.basename(t.decode("utf-8", "replace")) in names:
                out.append((t.decode("utf-8", "replace"), f, data.count(b"\n", 0, a) + 1))
    return out


def _written(writes: list[tuple[str, str, int]], code: list[str]) -> list[dict]:
    """The code files a script of the repo writes: [{"path", "by", "line"}]. A written name is a code file of that
    name in the writer's folder or below it (a generator writes next to itself or into its sub-folders: php-src's
    Zend/zend_vm_gen.php writes Zend/zend_vm_execute.h); the path as written picks among several."""
    by_name: dict[str, list[str]] = defaultdict(list)
    for c in code:
        by_name[posixpath.basename(c)].append(c)
    out: dict[str, dict] = {}
    for name, f, line in writes:
        here = posixpath.dirname(f)
        near = [c for c in by_name[posixpath.basename(name)] if c != f and (not here or c.startswith(here + "/"))]
        tail = name.lstrip("./").split("/")
        fit = [c for c in near if c.split("/")[-len(tail):] == tail] or near
        for c in fit if len(fit) <= 3 else []:
            out.setdefault(c, {"path": c, "by": f, "line": line})
    return sorted(out.values(), key=lambda x: x["path"])


def _copyright_line(data: bytes) -> str:
    """The line of a licence file that says whose it is: the first with "Copyright", else "Licen", else the first
    with words (libmagic's COPYING starts with a CVS tag, `$File: COPYING,v 1.2 ...`)."""
    lines = [x.strip() for x in data[:8192].decode("utf-8", "replace").splitlines() if x.strip()]
    for word in ("copyright", "licen"):
        if hit := next((x for x in lines if word in x.lower()), None):
            return hit[:120]
    return next((x for x in lines if re.search(r"[A-Za-z]{3}", x)), "")[:120]


def _code_under(code_lines: dict[str, int]) -> tuple[dict[str, int], dict[str, int]]:
    """Folder -> the lines and the number of code files under it, at any depth ("" is the root)."""
    lines: dict[str, int] = defaultdict(int)
    count: dict[str, int] = defaultdict(int)
    for f, n in code_lines.items():
        d = f
        while d:
            d = posixpath.dirname(d)
            lines[d] += n
            count[d] += 1
    return lines, count


def _top_most(paths: list[str]) -> list[str]:
    out: list[str] = []
    for p in sorted(set(paths)):
        if not any(p.startswith(q) for q in out if q.endswith("/")):
            out.append(p)
    return out


def _license_dirs(lic: list[tuple[str, str, str]], code_lines: dict[str, int], root_lic: set[str],
                  hinted: list[str]) -> list[dict]:
    """Folders with a licence file of their own (vendored-plan.md 4.1): the folder of the file (its parent for a doc
    folder's), when it holds code, its licence is not the root's own copied down, and no other hint names it; only
    the top-most. [{"path": "dir/", "license", "first_line", "lines"}]."""
    lines, count = _code_under(code_lines)
    found: dict[str, tuple[str, str]] = {}
    for f, first, h in sorted(lic):
        d = posixpath.dirname(f)
        if posixpath.basename(d).lower() in DOC_DIRS:
            d = posixpath.dirname(d)
        if d and h not in root_lic and count.get(d) and not under_any(d, hinted):
            found.setdefault(d + "/", (f, first))
    return [{"path": d, "license": found[d][0], "first_line": found[d][1], "lines": lines[d.rstrip("/")]}
            for d in _top_most(list(found))]


PATH_WORD = re.compile(r"[\w.+/-]+")


def _named_third_party(third: list[tuple[str, bytes]], files: list[str], code_lines: dict[str, int],
                       hinted: list[str]) -> list[dict]:
    """Paths of the repo a licence or third-party file names (vendored-plan.md 4.2): a word written with a `/`
    (`ext/hash/xxhash`, `nsprpub/`; a bare word is prose: php-src's LICENSE says "Zend Technologies") that is a
    real file or folder. A word of the same line naming a folder right inside it is the more precise path
    (`3. pcre2lib (ext/pcre)` -> ext/pcre/pcre2lib/). Not the root, not a folder with more than half the repo's code
    files, not a path with no code, not one another hint names; only the top-most.
    [{"path", "where": "file:line", "line"}]."""
    fileset = set(files)
    dirs = {d for f in files for d in _parents(f)}
    _, count = _code_under(code_lines)
    half = len(code_lines) / 2
    found: dict[str, dict] = {}
    for f, data in third:
        for i, line in enumerate(data.decode("utf-8", "replace").splitlines(), 1):
            if len(line) > 1000:
                continue
            raw = PATH_WORD.findall(line)
            words = [w.strip("./") for w in raw]
            for r, w in zip(raw, words, strict=True):
                if not w or "/" not in r or not (w in dirs or w in fileset):
                    continue
                if w in dirs and (inner := next((f"{w}/{x}" for x in words if x and "/" not in x
                                                 and f"{w}/{x}" in dirs), None)):
                    w = inner
                if w in dirs and (not count.get(w) or count[w] > half):
                    continue
                if w in fileset and w not in code_lines or under_any(w, hinted):
                    continue
                found.setdefault(w + "/" if w in dirs else w, {"where": f"{f}:{i}", "line": line.strip()[:160]})
    return [{"path": p, **found[p]} for p in _top_most(list(found))]


def _parents(f: str) -> list[str]:
    out = []
    while "/" in f:
        f = f.rsplit("/", 1)[0]
        out.append(f)
    return out


def _named_in(f: str, data: bytes, rx: re.Pattern, named: dict[str, list[tuple[str, str]]]) -> None:
    """The lines of f (a build file, not code) that name a generator's input file, by its file name."""
    for i, line in enumerate(data.split(b"\n"), 1):
        for m in rx.finditer(line):
            name = m.group(0).decode()
            if len(named[name]) < 8:
                named[name].append((f"{f}:{i}", line.decode("utf-8", "replace").strip()[:200]))


def _embedded_inputs(files: list[str], specs: dict[str, list[dict]],
                     named: dict[str, list[tuple[str, str]]]) -> list[dict]:
    """Each input file of a generator that holds code in its rules (the profiles' source.embedded): the tools its
    ending may mean, the one the build rules name next to it (`tool`; None when they name none or several), and
    those lines (`evidence`)."""
    out = []
    for f in files:
        cands = specs[Path(f).suffix]
        lines = named.get(Path(f).name, [])
        stem = Path(f).name.split(".")[0]                  # src/lex.l: "lex" is not the tool lex
        hits = {c["tool"]: f"{where}: {text}" for c in cands for where, text in lines
                if c["detect"] and re.search(c["detect"], text.replace(stem, " "), re.IGNORECASE)}
        out.append({"path": f, "tools": [c["tool"] for c in cands], "tool": next(iter(hits)) if len(hits) == 1
                    else None, "evidence": sorted(hits.values())[:3] or [f"{w}: {t}" for w, t in lines[:3]]})
    return out


def _attr_hints(src: Path, files: list[str]) -> dict[str, list[str]]:
    """Files and folders the repo itself marks `linguist-generated` / `linguist-vendored` in .gitattributes (GitHub's
    convention): {"generated": [...], "vendored": [...]}; a folder ends with /."""
    out: dict[str, list[str]] = {"generated": [], "vendored": []}
    try:
        r = git.out(src, "check-attr", "-z", "--stdin", "linguist-generated", "linguist-vendored",
                    input="\0".join(files), timeout=600)
        bits = r.split("\0") if r is not None else []
    except (OSError, subprocess.SubprocessError):
        bits = []
    for i in range(0, len(bits) - 2, 3):
        if bits[i + 2] in ("set", "true"):
            out[bits[i + 1].removeprefix("linguist-")].append(bits[i])
    # git applies a pattern that names a folder to no file inside it; linguist (and the author) mean the folder
    ga = src / ".gitattributes"
    for line in ga.read_text(errors="replace").splitlines() if ga.is_file() else []:
        words = line.split()
        if len(words) < 2 or words[0].startswith("#"):
            continue
        pat = words[0].strip("/")
        if not pat or any(c in pat for c in "*?[") or not (src / pat).is_dir():
            continue
        for a in words[1:]:
            name, _, val = a.partition("=")
            if name in ("linguist-generated", "linguist-vendored") and val in ("", "true"):
                out[name.removeprefix("linguist-")].append(pat + "/")
    return {k: sorted(set(v)) for k, v in out.items()}


COPY_ASK = ("a copied library (`vendored`), this project's own code (`migrate` with the reason), or a copied test "
            "framework (`test`)?")


def hints(ws: Workspace) -> dict[str, list[tuple[str, str]]]:
    """The facts' hints of paths the analyst must decide one by one: path (a folder ends with /) -> [(kind, why)];
    kind is what the hint says the path may be: `generated`, `copied`, or "" (a big file: code, data, generated or
    copied; a generator's input with code in its rules). Drafts of rules (regexes, sizes, names): the analyst checks
    them and finds what they miss (roles.json "found"). None with hints off (tak/run/hints.py)."""
    if hints_.off(ws):
        return {}
    f = read_json(facts_path(ws.top), default={})
    out: dict[str, list[tuple[str, str]]] = defaultdict(list)
    for p in f.get("attr_generated", []):
        out[p].append((GENERATED, ".gitattributes: linguist-generated"))
    for p in f.get("attr_vendored", []):
        out[p].append((COPIED, ".gitattributes: linguist-vendored"))
    for x in (f.get("generated_hints") or {}).get("items", []):
        if isinstance(x, dict) and x.get("path"):
            why = f"{x.get('why', 'a generated-code marker')}: made by which generator, from what?"
            out[x["path"]].append((GENERATED, why))
    for x in f.get("big_files", []):
        out[x["path"]].append(("", f"{x['lines']} lines: code, data, generated or a copied library?"))
    for x in f.get("written_by", []):
        out[x["path"]].append((GENERATED, (f"{x['by']} line {x['line']} opens it to write: generated (with its "
                                           "\"generator\"), a copy that script brings in (vendored), or code to "
                                           "migrate (say why)?")))
    for x in f.get("embedded_inputs", []):
        out[x["path"]].append(("", (f"input of {' or '.join(x['tools'])}, with code in its rules: code to migrate "
                                    "(\"generator\": the tool), a doc example, or not built here?")))
    for x in (f.get("license_dirs") or {}).get("items", []):
        out[x["path"]].append((COPIED, f"own licence file `{x['license']}` ('{x['first_line']}'): {COPY_ASK}"))
    for x in (f.get("named_third_party") or {}).get("items", []):
        out[x["path"]].append((COPIED, f"named in {x['where']} ('{x['line']}'): {COPY_ASK}"))
    for p in (f.get("vendored_hints") or {}).get("items", []):
        if isinstance(p, str) and p:
            out[p].append((COPIED, f"its folder's name: {COPY_ASK}"))
    return out


def must_look(ws: Workspace) -> dict[str, str]:
    """Paths the analyst must decide one by one (its own entry, not a folder's role): the facts' hints (what
    .gitattributes marks generated or vendored, files with a generated-code marker, very big code files, code files
    a script of the repo opens to write, the input files of a code generator with code in their rules, folders with
    a licence of their own, paths a licence or third-party file names, folders named like a copied library), and
    what the analyst found itself (roles.json "found"). Path (a folder ends with /) -> why."""
    out: dict[str, list[str]] = defaultdict(list)
    for p, xs in hints(ws).items():
        out[p] += [why for _, why in xs]
    for x in found(ws):
        ev = x.get("evidence") or []
        out[x["path"]].append(f"you found it {x['kind']}"
                              + (f" ({ev[0]})" if isinstance(ev, list) and ev and isinstance(ev[0], str) else ""))
    return {p: "; ".join(w) for p, w in out.items()}


def _up(d: str, depth: int) -> str:
    return "/".join(d.split("/")[:depth]) if d != "." else "."


def rollup(f: dict, depth: int, under: str = "") -> tuple[dict, list[dict]]:
    """The facts' directories and references, counted at `depth` levels (only those under `under`)."""
    dirs: dict[str, dict] = defaultdict(lambda: {"files": 0, "bytes": 0, "lines": 0, "langs": defaultdict(int)})
    pre = under.strip("/")
    for d, v in f["dirs"].items():
        if pre and not paths.under(d, pre):
            continue
        k = _up(d, depth)
        for x in ("files", "bytes", "lines"):
            dirs[k][x] += v[x]
        for lang, n in v["langs"].items():
            dirs[k]["langs"][lang] += n
    edges: dict[tuple[str, str], int] = defaultdict(int)
    for e in f["edges"]:
        a, b = _up(e["from"], depth), _up(e["to"], depth)
        if a != b and (not pre or paths.under(a, pre) or paths.under(b, pre)):
            edges[(a, b)] += e["count"]
    return dict(sorted(dirs.items())), [{"from": a, "to": b, "count": n}
                                       for (a, b), n in sorted(edges.items(), key=lambda kv: -kv[1])]


def _tree_md(f: dict, max_rows: int = 1500, under: str = "", depth: int | None = None) -> str:
    """The tree for the analyst: the facts' depth, or fewer levels until it fits `max_rows` directories."""
    depth = depth or f["tree_depth"]
    if under:
        depth += len(under.strip("/").split("/"))
    dirs, edges = rollup(f, depth, under)
    while len(dirs) > max_rows and depth > 1:
        depth -= 1
        dirs, edges = rollup(f, depth, under)
    title = f"`{under}`" if under else f"Source tree ({f['files']} tracked files)"
    rows = [f"# {title}: directories {depth} levels deep (deeper ones are counted in their ancestor"
            + ("; `tak analyze tree <dir>` shows a directory in more depth" if depth < f["tree_depth"] or under else "")
            + ")\n", "| directory | files | KB | lines | languages (files) |", "|---|---|---|---|---|"]
    for d, v in dirs.items():
        ls = ", ".join(f"{k} {n}" for k, n in sorted(v["langs"].items(), key=lambda kv: -kv[1])[:6])
        rows.append(f"| {d}/ | {v['files']} | {v['bytes'] // 1024} | {v['lines']} | {ls} |")
    if not under:
        rows += ["", "## Languages (all files)", "| language | files | lines |", "|---|---|---|"]
        rows += [f"| {k} | {v['files']} | {v['lines']} |" for k, v in f["langs"].items()]
    if edges:
        rows += ["", "## References between directories (include/import lines; most first)",
                 "| from | to | lines |", "|---|---|---|"]
        rows += [f"| {e['from']}/ | {e['to']}/ | {e['count']} |" for e in edges[:200]]
    return "\n".join(rows) + "\n"


def tree_of(ws: Workspace, under: str, depth: int = 2, max_rows: int = 1500) -> str:
    """`tak analyze tree <dir>`: one part of the tree, deeper than TREE.md shows (from facts.json, no new scan)."""
    f = read_json(facts_path(ws))
    if (pre := under.strip("/")) and not any(paths.under(d, pre) for d in f["dirs"]):
        raise TakError(f"no directory {under} in {facts_path(ws)} (facts count directories {f['tree_depth']} levels "
                       "deep)")
    return _tree_md(f, max_rows=max_rows, under=under, depth=depth)
