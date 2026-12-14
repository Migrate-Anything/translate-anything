"""Which file uses which (links.json, names.json): the scan, its cached readers, the names that cross a link, and the
tables of parts and links the split rounds show."""

from __future__ import annotations

import posixpath
from collections import defaultdict, deque
from pathlib import Path

from tak.core import lexical, paths
from tak.core.paths import parent
from tak.core.util import TakError, mtime, read_json, write_json
from tak.run import hints
from tak.run.ws import Workspace
from tak.source.analyze.base import (
    KEPT_STRATEGIES,
    adir,
    resolved,
    roles_path,
    test_files,
    tests_path,
)
from tak.source.analyze.imports import Resolver, index_stems, locals_of, refs_of
from tak.source.analyze.langs import file_langs
from tak.source.analyze.names import (
    WORD,
    _declared,
    _reading_rule,
    lang_of,
    name_rules,
    rule_of,
    system_names,
)
from tak.source.repo import repo_files

# ---------------------------------------------------------------- links and parts (the split rounds' facts)
OWN = "(own files)"


def links_path(ws: Workspace) -> Path:
    return adir(ws) / "links.json"


def include_dirs(ws: Workspace) -> tuple[str, ...]:
    """roles.json "include_dirs": the folders the build searches for included files (C's -I), from the analyst."""
    d = read_json(roles_path(ws), default={})
    inc = d.get("include_dirs") if isinstance(d, dict) else None
    return tuple(str(x).rstrip("/") for x in inc if isinstance(x, str)) if isinstance(inc, list) else ()


VERSION = 2          # links.json / names.json with the facts per file (a file can be a part)


def _links_key(ws: Workspace) -> list[int]:
    return [mtime(p) for p in (roles_path(ws), tests_path(ws))] + [VERSION]


def _inventory(ws: Workspace, code: set[str], lang) -> tuple[dict, dict]:
    """The code to migrate counted, per file ({f: {"lines", "lang"}}) and per folder ({d: {"files", "lines", "langs"}}):
    real names and counts, written with hints off too (the split's parts are made of them)."""
    files: dict[str, dict] = {}
    dirs: dict[str, dict] = defaultdict(lambda: {"files": 0, "lines": 0, "langs": defaultdict(int)})
    for f in sorted(code):
        p = ws.source / f
        n = p.read_bytes().count(b"\n") if p.is_file() else 0
        files[f] = {"lines": n, "lang": lang(f)}
        d = dirs[parent(f)]
        d["files"] += 1
        d["lines"] += n
        d["langs"][files[f]["lang"]] += 1
    return files, {k: {**v, "langs": dict(v["langs"])} for k, v in sorted(dirs.items())}


def scan_links(ws: Workspace) -> dict:
    """`tak analyze scan-links` (a job, after the analysis passes, only for a repo over the budget): the include /
    import lines between the folders of the code to migrate, at full depth (a folder is the smallest piece of a
    module), the lines of `migrate` code in each folder (its own files only), and for each test file to translate
    the files it includes. Writes links.json; made again when roles.json or tests.json change. In the same read:
    names.json, the names each interface file declares and, per folder, the declared names its code uses, the
    files of other folders it includes, and the ones it only reaches through other files (`reach`: _reached), what
    a link between parts carries (crossing). The kept suites' test files in a language the run reads are read too,
    and each test's "test_names" (the names of code to migrate it uses, by declaring file): which module a test
    belongs to (owners.py). A file can be a part too: links.json also has each file's lines
    and language ("files"), the lines from a file to another ("file_links") and to another folder
    ("file_dir_links"); names.json the same per file ("by_file"). With hints off, only the counts ("files",
    "dirs"): no draft of links or names."""
    ws = ws.top
    if hints.off(ws):                   # no draft of links or names (tak/run/hints.py); the counts are no draft
        key = _links_key(ws)
        fl = file_langs(ws)
        files, dirs = _inventory(ws, {f for f, e in resolved(ws).items() if e["role"] == "migrate"},
                                 lambda f: fl.get(f, "?"))
        write_json(names_path(ws), {"key": key, "raw_langs": [], "system": {}, "files": {}, "dirs": {},
                                    "by_file": {}})
        write_json(links_path(ws), {"key": key, "include_dirs": [], "dirs": dirs, "files": files, "links": [],
                                    "file_links": [], "file_dir_links": [], "tests": {}, "test_names": {},
                                    "guessed": []})
        return {"dirs": len(dirs), "links": 0, "tests": 0, "lines": sum(v["lines"] for v in dirs.values()),
                "declared_names": 0}
    res = resolved(ws)
    nr = name_rules(ws)
    tracked = [f for f in repo_files(ws) if (ws.source / f).is_file()]
    index = Resolver(tracked, locals_of(ws.source, nr, tracked), index_stems(nr))
    inc = include_dirs(ws)
    code = {f for f, e in res.items() if e["role"] == "migrate"}
    # the tests to translate, and the kept suites' test files in a language the run reads (their module: owners.py)
    tests = set(test_files(ws, "translate", "both")) | {f for f in test_files(ws, *KEPT_STRATEGIES)
                                                         if lang_of(nr, f) in nr["rules"]}
    skip = tests | {f for f, e in res.items() if e["role"] in ("unbuilt", "test")}
    rd = _read_code(ws.source, nr, index, inc, code, tests, skip)
    dirs, links, per_test, declared, words, includes, reach = (
        rd[k] for k in ("dirs", "links", "tests", "declared", "words", "includes", "reach"))
    out = {"key": _links_key(ws), "include_dirs": list(inc),
           "dirs": {k: {**v, "langs": dict(v["langs"])} for k, v in sorted(dirs.items())},
           "files": rd["files"],
           "links": [{"from_dir": a, "to_dir": b, "count": n} for (a, b), n in sorted(links.items())],
           "file_links": [{"from": a, "to": b, "count": n} for (a, b), n in sorted(rd["flinks"].items())],
           "file_dir_links": [{"from": a, "to_dir": b, "count": n} for (a, b), n in sorted(rd["fdlinks"].items())],
           "tests": {f: dict(v) for f, v in sorted(per_test.items())},
           "test_names": rd["test_names"],
           # an include resolved only as the one file of that name anywhere: checked on the old build's debug info
           # (linksurface.check_guesses)
           "guessed": [{"file": f, "ref": n, "target": x} for (f, n), x in sorted(index.guesses.items()) if f in code]}
    known = {n for x in declared.values() for n in x}
    raw = sorted({lang if (lang := lang_of(nr, f)) in nr["rules"] else nr["lang"]
                  for f in code if rule_of(nr, f)["raw"]})
    system = {}
    for lang in sorted({rule_of(nr, f)["lang"] for f in code}):
        sysn, err = system_names(nr, lang)
        if sysn or err:
            system[lang] = {"names": len(sysn), "dropped": dict(sorted(rd["dropped"].get(lang, {}).items())),
                            **({"error": err} if err else {})}
    write_json(names_path(ws), {"key": out["key"], "raw_langs": raw, "system": system,
                                "files": dict(sorted(declared.items())),
                                **({"read_as": dict(sorted(rd["read_as"].items()))} if rd["read_as"] else {}),
                                "dirs": {d: {"uses": sorted(words[d] & known), "includes": sorted(includes[d]),
                                             **({"reach": dict(sorted(reach[d].items()))} if reach.get(d) else {})}
                                         for d in sorted(set(words) | set(includes))},
                                "by_file": {f: {"uses": sorted(rd["fwords"].get(f, set()) & known),
                                                "includes": sorted(rd["fincludes"].get(f, ())),
                                                **({"reach": dict(sorted(rd["freach"][f].items()))}
                                                   if rd["freach"].get(f) else {})}
                                            for f in sorted(set(rd["fwords"]) | set(rd["fincludes"]))
                                            if rd["fwords"].get(f, set()) & known or rd["fincludes"].get(f)}})
    write_json(links_path(ws), out)
    return {"dirs": len(out["dirs"]), "links": len(out["links"]), "tests": len(out["tests"]),
            "lines": sum(v["lines"] for v in out["dirs"].values()), "declared_names": len(known)}


def _read_code(src: Path, nr: dict, index: Resolver, inc: tuple[str, ...], code: set[str], tests: set[str],
               skip: set[str]) -> dict:
    """scan_links' one read of the code to migrate and the tests to translate: per folder its files, lines and
    languages ("dirs"), the lines between folders ("links"), per test the files it includes ("tests"), the names
    each interface file declares ("declared"; the platform's own left out, in "dropped": system_names), per folder the words of its code ("words"), the files of other
    folders it includes ("includes") and the ones it reaches only through other files ("reach": _reached), each
    file read in its own language (_reading_rule). No linker fact (a name's linkage, a member's class): the boundary
    step reads those, when a caller needs them (tak/boundary/linkage.py names_of)."""
    dirs: dict[str, dict] = defaultdict(lambda: {"files": 0, "lines": 0, "langs": defaultdict(int)})
    files: dict[str, dict] = {}                     # per file: what dirs holds per folder
    links: dict[tuple[str, str], int] = defaultdict(int)
    flinks: dict[tuple[str, str], int] = defaultdict(int)     # file -> another code file: the lines naming it
    fdlinks: dict[tuple[str, str], int] = defaultdict(int)    # file -> another folder: what `links` counts per file
    fwords: dict[str, set[str]] = {}
    fincludes: dict[str, set[str]] = defaultdict(set)         # file -> the code files it names (its folder's too)
    per_test: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    declared: dict[str, dict[str, str]] = {}
    dropped: dict[str, dict[str, str]] = defaultdict(dict)     # language -> a system name -> the first file again
    words: dict[str, set[str]] = defaultdict(set)
    includes: dict[str, set[str]] = defaultdict(set)
    graph: dict[str, set[str]] = {}                 # file -> the files its lines name (no test, no `unbuilt`)
    shared = tuple(nr["shared"])
    later: list[str] = []                           # an ending two languages claim: read once its includers are known
    by: dict[str, set[str]] = defaultdict(set)      # file -> the languages of the files that include it
    twords: dict[str, set[str]] = {}                # test file -> the words of its code (comments, strings left out)

    def declare(f: str, text: str, r: dict) -> None:
        if f.endswith(r["ifx"]) and (names := _declared(text, r, f)):
            sysn = system_names(nr, r["lang"])[0]
            for n in names.keys() & sysn:
                dropped[r["lang"]].setdefault(n, f)
            if names := {n: k for n, k in names.items() if n not in sysn}:
                declared[f] = names
    for f in sorted(code | tests):
        p = src / f
        data = p.read_bytes() if p.is_file() else b""
        here = parent(f)
        text = data.decode("utf-8", "replace")
        if f in code:
            d = dirs[here]
            d["files"] += 1
            d["lines"] += data.count(b"\n")
            d["langs"][lang_of(nr, f)] += 1
            files[f] = {"lines": data.count(b"\n"), "lang": lang_of(nr, f)}
            r = rule_of(nr, f)
            body = lexical.noise(text, r["lexical"])
            if f.endswith(shared):
                later.append(f)
            else:
                declare(f, text, r)
            if len(data) < 2_000_000:
                fwords[f] = set(WORD.findall(body))
                words[here] |= fwords[f]
        if len(data) >= 2_000_000:
            continue
        if f in tests and (tr := nr["rules"].get(lang_of(nr, f))):
            twords[f] = set(WORD.findall(lexical.noise(text, tr["lexical"])))
        rule = nr["rules"].get(lang_of(nr, f))
        seen: set[tuple[int, str]] = set()             # one statement naming several things counts once
        fseen: set[tuple[int, str]] = set()
        for r in refs_of(nr, f, text):
            for t in index.targets(r, f, inc, rule):
                if not f.endswith(shared):
                    by[t].add(lang_of(nr, f))
                if f in code and t not in skip and t != f:
                    graph.setdefault(f, set()).add(t)
                if t not in code or t == f:
                    continue
                if f in tests:
                    per_test[f][t] += 1
                    continue
                fincludes[f].add(t)
                if (r.at, t) not in fseen:
                    fseen.add((r.at, t))
                    flinks[(f, t)] += 1
                if (to := parent(t)) != here:
                    includes[here].add(t)
                    if (r.at, to) not in seen:
                        seen.add((r.at, to))
                        links[(here, to)] += 1
                        fdlinks[(f, to)] += 1
    read_as: dict[str, str] = {}                    # a file of a shared ending read in another language than its own
    for f in later:
        text = (src / f).read_text(errors="replace") if (src / f).is_file() else ""
        r = _reading_rule(nr, f, by[f])
        if r["lang"] != rule_of(nr, f)["lang"]:
            read_as[f] = r["lang"]
        declare(f, text, r)
    reach, freach = _reached(src, nr, index, inc, code, skip, graph, declared, words, includes, fwords, fincludes)
    return {"dirs": dirs, "links": links, "tests": per_test, "declared": declared, "words": words,
            "includes": includes, "dropped": dropped, "read_as": read_as,
            "reach": reach, "freach": freach, "files": files, "flinks": flinks, "fdlinks": fdlinks,
            "fwords": fwords, "fincludes": fincludes, "test_names": _test_names(nr, twords, declared)}


def _test_names(nr: dict, twords: dict[str, set[str]],
                declared: dict[str, dict[str, str]]) -> dict[str, dict[str, list[str]]]:
    """Per test file, the names of code to migrate its code uses, by the interface file that declares them
    ({test: {file: [names]}}): which module a test calls (tak/source/analyze/owners.py), in any language with a
    parser (tak/core/syntax.py). A file of a language with none (`raw`: every word of it counts, `from`
    and `import` too) declares no name here; its tests are placed by their import lines. Read after every file,
    since a test may come before the files it calls."""
    where: dict[str, list[str]] = defaultdict(list)
    for g, ns in declared.items():
        if rule_of(nr, g)["raw"]:
            continue
        for n in ns:
            where[n].append(g)
    out: dict[str, dict[str, list[str]]] = {}
    for f, ws_ in sorted(twords.items()):
        per: dict[str, list[str]] = defaultdict(list)
        for n in sorted(ws_ & where.keys()):
            for g in where[n]:
                per[g].append(n)
        if per:
            out[f] = dict(sorted(per.items()))
    return out


def _reached(src: Path, nr: dict, index: Resolver, inc: tuple[str, ...], code: set[str], skip: set[str],
             graph: dict[str, set[str]], declared: dict[str, dict[str, str]], words: dict[str, set[str]],
             includes: dict[str, set[str]], fwords: dict[str, set[str]] | None = None,
             fincludes: dict[str, set[str]] | None = None) -> tuple[dict[str, dict[str, str]], dict[str, dict[str, str]]]:
    """Per folder of code: the interface files of code in other folders it reaches only through other files (php-src:
    ext/ctype/ctype.c includes main/php.h, which includes Zend/zend.h...), that declare a name the folder uses and
    does not declare itself -> `via`, the first file on the way out of the folder (main/php.h). The way goes
    through files of any role (a generated config header, a vendored one) but tests and `unbuilt` ones (code the
    old build leaves out: its lines do not happen on this machine), in the languages of the code. And the same per
    file of code (a file as a part: its way out is any other file)."""
    langs = {lang_of(nr, f) for f in code}
    pending = set()

    def out(f: str) -> set[str]:            # the files on the way that are not code: read once, when reached
        if f not in graph and f not in code and f not in pending and lang_of(nr, f) in langs:
            pending.add(f)
            p = src / f
            if p.is_file() and p.stat().st_size < 2_000_000:
                rule = nr["rules"].get(lang_of(nr, f))
                graph[f] = {t for r in refs_of(nr, f, p.read_text(errors="replace"))
                            for t in index.targets(r, f, inc, rule) if t not in skip and t != f}
        return graph.get(f, set())

    def walk(fs: list[str], home, want: set[str], direct: set[str]) -> dict[str, str]:
        via = {f: "" for f in fs}
        todo = deque(sorted(fs))            # sorted: a set's order changes with each process's hash seed, and so
        found = {}                          # would the first file on the way out (`via`)
        while todo:
            u = todo.popleft()
            for t in sorted(out(u)):
                if t in via:
                    continue
                v = via[u] or (t if not home(t) else "")
                via[t] = v
                if v and t in declared and t not in direct and not home(t) and not want.isdisjoint(declared[t]):
                    found[t] = v
                todo.append(t)
        return found
    own: dict[str, set[str]] = defaultdict(set)
    by_dir: dict[str, list[str]] = defaultdict(list)
    for f in code:
        by_dir[parent(f)].append(f)
    for f, ns in declared.items():
        own[parent(f)].update(ns)
    res: dict[str, dict[str, str]] = {}
    for d, fs in by_dir.items():
        if found := walk(fs, lambda t, d=d: (parent(t)) == d, words[d] - own[d], includes[d]):
            res[d] = found
    fres: dict[str, dict[str, str]] = {}
    for f in sorted(fwords or {}):
        if found := walk([f], lambda t, f=f: t == f, fwords[f] - set(declared.get(f, {})),
                         (fincludes or {}).get(f, set())):
            fres[f] = found
    return res, fres


def names_path(ws: Workspace) -> Path:
    return adir(ws) / "names.json"


def links_fresh(ws: Workspace) -> bool:
    return all(read_json(p, default={}).get("key") == _links_key(ws.top) for p in (links_path(ws.top),
                                                                                   names_path(ws.top)))


def _links(ws: Workspace) -> dict:
    ws = ws.top
    key = ("links", str(links_path(ws)), mtime(links_path(ws)))
    if key not in _LCACHE:
        _LCACHE.clear()
        _LCACHE[key] = read_json(links_path(ws), default={"dirs": {}, "links": [], "tests": {}})
    return _LCACHE[key]


_LCACHE: dict[tuple, dict] = {}


def name_data(ws: Workspace) -> dict:
    """names.json, with "by_dir": folder -> its interface files that declare names, and "where": name -> the
    folders that declare it."""
    p = names_path(ws.top)
    key = (str(p), mtime(p))
    if key not in _NCACHE:
        _NCACHE.clear()
        n = read_json(p, default={})
        by_dir: dict[str, list[str]] = defaultdict(list)
        where: dict[str, set[str]] = defaultdict(set)
        where_f: dict[str, set[str]] = defaultdict(set)
        for f, ns in n.get("files", {}).items():
            by_dir[parent(f)].append(f)
            for x in ns:
                where[x].add(parent(f))
                where_f[x].add(f)
        _NCACHE[key] = {"files": n.get("files", {}), "dirs": n.get("dirs", {}), "raw_langs": n.get("raw_langs", []),
                        "system": n.get("system", {}), "by_file": n.get("by_file", {}),
                        "read_as": n.get("read_as", {}),
                        "by_dir": dict(by_dir), "where": dict(where), "where_f": dict(where_f), "path": key}
    return _NCACHE[key]


_NCACHE: dict[tuple, dict] = {}


def crossing(ws: Workspace, sides: dict[str, list[str]], pairs) -> dict[tuple[str, str], dict[str, str]]:
    """The names each link (x, y) of `pairs` carries -> "symbol" | "type" (see _carried)."""
    return {k: {n: d["kind"] for n, d in v.items()} for k, v in _carried(ws, sides, pairs).items()}


def _carried(ws: Workspace, sides: dict[str, list[str]], pairs=None) -> dict[tuple[str, str], dict[str, dict]]:
    """The names each link (x, y) carries, x and y keys of `sides` (a side: its parts, the sides apart; pairs None:
    every pair x uses) -> {"kind": "symbol" | "type", "file": the file of y that declares it, "via"?}:
    - the names declared in the files of y that x's code includes and uses, less the names x declares itself (by
      a parser: a file of a language with none "declares" every word it holds).
      Counted in the files x really includes, not every file of y: a header of y that declares its own MAX or
      snprintf is not what x takes from y;
    - the names x uses that it reaches only through other files (names.json `reach`: ext/ctype includes
      main/php.h, which includes Zend/zend.h; "via": main/php.h), when no other side and no folder outside the
      sides declares them too (a MIN of many headers proves nothing; a folder outside the sides is another
      block's, so another module)."""
    nm = name_data(ws)
    key = (nm["path"], tuple(sorted((s, tuple(ps)) for s, ps in sides.items())),
           None if pairs is None else tuple(sorted(pairs)))
    if key in _CCACHE:
        return _CCACHE[key]
    ffind, side = side_finder(sides)
    whole = _whole_dirs(ws, lambda f: side.get(ffind(f)))      # by side: a folder all in one side reads as before
    acc = {s: {"uses": set(), "decl": set(), "inc": set(), "reach": {}} for s in sides}

    def take(a: dict, v: dict) -> None:
        a["uses"].update(v.get("uses", []))
        a["inc"].update(v.get("includes", []))
        for t, via in (v.get("reach") or {}).items():
            a["reach"].setdefault(t, via)
    for d, v in nm["dirs"].items():            # a folder in one side: its folder's facts
        if (x := whole.get(d)) is not None:
            take(acc[x], v)
    for f, v in nm["by_file"].items():         # a folder cut between sides (a file is a part): its files' facts
        d = parent(f)
        if d not in whole and (p := ffind(f)) is not None:
            take(acc[side[p]], v)
    nr = name_rules(ws)
    for f, ns in nm["files"].items():
        if (p := ffind(f)) is not None and not rule_of(nr, f)["raw"]:
            acc[side[p]]["decl"].update(ns)     # every word of a file with no parser: not what it declares

    def owner(f: str) -> str | None:
        p = ffind(f)
        return side[p] if p is not None else None

    def only(n: str, y: str) -> bool:
        return all((p := ffind(f)) is not None and side[p] == y for f in nm["where_f"].get(n, ()))
    want = None if pairs is None else set(pairs)
    out: dict[tuple[str, str], dict[str, dict]] = {k: {} for k in want or () if k[0] in acc and k[1] in acc}
    for x, a in acc.items():
        for t in sorted(a["inc"]) + sorted(set(a["reach"]) - a["inc"]):
            y = owner(t)
            if y is None or y == x or (want is not None and (x, y) not in want):
                continue
            via = a["reach"].get(t) if t not in a["inc"] else None
            got = out.setdefault((x, y), {})
            for n, k in nm["files"].get(t, {}).items():
                if n not in a["uses"] or n in a["decl"] or (via and (n in got or not only(n, y))):
                    continue
                if n not in got or (k == "type" and got[n]["kind"] != "type"):
                    got[n] = {"kind": k, "file": t, **({"via": via} if via else {})}
    res = {k: {n: v[n] for n in sorted(v)} for k, v in out.items() if want is not None or v}
    if len(_CCACHE) > 16:
        _CCACHE.clear()
    _CCACHE[key] = res
    return res


_CCACHE: dict[tuple, dict] = {}


def indirect(ws: Workspace, sides: dict[str, list[str]]) -> dict[tuple[str, str], dict[str, dict]]:
    """The links (x, y) between sides whose names all come through other files (see _carried): what a link with no
    include / import line from x to y carries."""
    return {k: v for k, v in _carried(ws, sides).items() if v and all("via" in d for d in v.values())}


def _examples(names: dict[str, str], n: int = 5) -> str:
    """A few names of a link, functions and variables first."""
    xs = sorted(names, key=lambda x: (names[x] == "type", x))
    return ", ".join(f"`{x}`" for x in xs[:n]) + (" ..." if len(xs) > n else "")


def _dkey(part: str) -> str:
    """A folder part's directory as links.json names it ("ext/standard"; the root is ".")."""
    return part.rstrip("/") or "."


def part_label(d: str) -> str:
    """The own files of directory d (links.json form) as a part."""
    return OWN if d == "." else f"{d}/{OWN}"


def parts_of_dir(ws: Workspace, d: str) -> list[str]:
    """The parts of a folder (links.json form, "." the root): each sub-folder that holds code to migrate (at any
    depth), plus its own files when it has `migrate` files directly in it."""
    dirs = _links(ws)["dirs"]
    pre = "" if d == "." else d + "/"
    subs = sorted({pre + x[len(pre):].split("/")[0] + "/" for x in dirs if x != d and x.startswith(pre) and x != "."})
    return ([part_label(d)] if d in dirs else []) + subs


def has_subfolders(ws: Workspace, part: str) -> bool:
    return not part.endswith(OWN) and any(p != part_label(_dkey(part)) for p in parts_of_dir(ws, _dkey(part)))


def _part_finder(parts: list[str]):
    """links.json directory -> the part of `parts` that holds its own files (None: outside them)."""
    own = {(p[:-len(OWN)].rstrip("/") or "."): p for p in parts if p.endswith(OWN)}
    folders = {p.rstrip("/"): p for p in parts if not p.endswith(OWN)}

    def find(d: str) -> str | None:
        if d in own:
            return own[d]
        x = d
        while x and x != ".":
            if x in folders:
                return folders[x]
            x = posixpath.dirname(x)
        return None
    return find


def is_folder_part(part: str) -> bool:
    """A part that stands for a folder (`dir/`) or a folder's own files (`dir/(own files)`), not one file."""
    return part.endswith(("/", OWN))


def file_finder(parts: list[str]):
    """A file of code -> the part of `parts` that holds it (None: outside them): the file itself, else its folder's
    own files, else the nearest folder above it (a file is the smallest part)."""
    single = {p for p in parts if not is_folder_part(p)}
    find = _part_finder([p for p in parts if is_folder_part(p)])

    def ff(f: str) -> str | None:
        return f if f in single else find(parent(f))
    return ff


def side_finder(sides: dict[str, list[str]]):
    """(find, side): the part of a file (file_finder over every part of `sides`), and the side of each part
    (`sides`: side -> its parts)."""
    side = {p: s for s, ps in sides.items() for p in ps}
    return file_finder(list(side)), side


def code_files(ws: Workspace) -> dict[str, dict]:
    """links.json "files": each file of code to migrate -> {"lines", "lang"}."""
    return _links(ws).get("files") or {}


def _by_dir(ws: Workspace) -> dict[str, list[str]]:
    """Folder -> its code files (links.json "files"; cached with links.json)."""
    lk = _links(ws)
    if "_by_dir" not in lk:
        out: dict[str, list[str]] = defaultdict(list)
        for f in lk.get("files") or {}:
            out[parent(f)].append(f)
        lk["_by_dir"] = dict(out)
    return lk["_by_dir"]


def _whole_dirs(ws: Workspace, ffind) -> dict[str, str | None]:
    """Folder (links.json form) -> the one part all its code files are in (None: all outside the parts); a folder
    cut into several parts (a file is a part) is left out: its facts are read per file."""
    out: dict[str, str | None] = {}
    for d, fs in _by_dir(ws).items():
        got = {ffind(f) for f in fs}
        if len(got) == 1:
            out[d] = next(iter(got))
    return out


def files_of_part(ws: Workspace, part: str) -> list[str]:
    """The code files a part holds: a folder's (at any depth), a folder's own files, or the file itself."""
    ff = file_finder([part])
    return sorted(f for f in code_files(ws) if ff(f) == part)


def part_stats(ws: Workspace, parts: list[str]) -> dict[str, dict]:
    """part -> {"files", "lines", "langs"} of its `migrate` code."""
    ffind = file_finder(parts)
    out = {p: {"files": 0, "lines": 0, "langs": defaultdict(int)} for p in parts}
    for f, v in code_files(ws).items():
        if (p := ffind(f)) is not None:
            out[p]["files"] += 1
            out[p]["lines"] += v["lines"]
            out[p]["langs"][v["lang"]] += 1
    return {p: {**v, "langs": dict(v["langs"])} for p, v in out.items()}


def part_links(ws: Workspace, parts: list[str], through: bool = True
               ) -> tuple[dict[tuple[str, str], int], dict[str, list[int]]]:
    """Links between the parts ((from, to) -> include lines; through=True: a link only through other files too,
    weighed in its names: indirect) and, per part, [lines going out of the parts, lines coming in from outside]."""
    inner: dict[tuple[str, str], int] = defaultdict(int)
    outer = {p: [0, 0] for p in parts}
    for (a, b), n in file_pairs(ws, file_finder(parts)).items():
        if a and b and a != b:
            inner[(a, b)] += n
        elif a and not b:
            outer[a][0] += n
        elif b and not a:
            outer[b][1] += n
    if through:
        for k, v in indirect(ws, {p: [p] for p in parts}).items():
            inner.setdefault(k, len(v))
    return dict(inner), outer


def file_pairs(ws: Workspace, ffind) -> dict[tuple[str | None, str | None], int]:
    """The include / import lines between the parts a file finder knows ((from part, to part) -> lines; None: outside
    them), counted as before by folder (a statement naming two files of a folder counts once) where the folder is in
    one part, and file by file where a folder is cut into parts."""
    lk = _links(ws)
    whole = _whole_dirs(ws, ffind)
    out: dict[tuple[str | None, str | None], int] = defaultdict(int)
    for e in lk.get("file_dir_links") or []:
        if e["to_dir"] in whole:
            out[(ffind(e["from"]), whole[e["to_dir"]])] += e["count"]
    for e in lk.get("file_links") or []:
        if (parent(e["to"])) not in whole:
            out[(ffind(e["from"]), ffind(e["to"]))] += e["count"]
    return dict(out)


def links_table(ws: Workspace, parts: list[str]) -> str:
    """The parts' sizes and the links between them, for a round's brief and `tak analyze links <dir>`."""
    st = part_stats(ws, parts)
    inner, outer = part_links(ws, parts, through=False)
    through = {k: v for k, v in indirect(ws, {p: [p] for p in parts}).items() if k not in inner}
    rows = ["| part | files | lines | languages | sub-folders | links out of these parts | links in from outside |",
            "|---|---|---|---|---|---|---|"]
    rows += [f"| `{p}` | {st[p]['files']} | {st[p]['lines']} | "
             f"{', '.join(f'{k} {n}' for k, n in sorted(st[p]['langs'].items(), key=lambda kv: -kv[1])[:4])} | "
             f"{'yes' if has_subfolders(ws, p) else 'no'} | {outer[p][0]} | {outer[p][1]} |" for p in parts]
    names = crossing(ws, {p: [p] for p in parts}, list(inner) + list(through))
    rows += ["", ("Links between the parts (include / import lines; `from` uses `to`; both ways are listed, so a "
             "pair in both directions is a cycle). Names: what the link carries, the names declared in the files of "
             "`to` that `from` includes and uses (functions and variables first): the cost of deferring it. A link "
             "\"through\" a file has no include line: `from` reaches the files of `to` through other files (the "
             "first one is named) and uses names only `to` declares; it ties the parts as any link does. Declared "
             "elsewhere too: names of the link that folders other than `to`'s declare as well (a common word, a "
             "platform stand-in): the first to look at when a name may not be a use of `to`'s code."), "",
             "| from | to | lines | back (to → from) | names | some of them | declared elsewhere too |",
             "|---|---|---|---|---|---|---|"]
    where = name_data(ws)["where"]

    def elsewhere(ns: dict[str, str]) -> str:
        xs = {n: k for n, k in ns.items() if len(where.get(n, ())) > 1}
        return f"{len(xs)}: {_examples(xs, 4)}" if xs else "0"

    def via(k: tuple[str, str]) -> str:
        vs = sorted(d["via"] for d in through[k].values())
        return max(vs, key=vs.count)
    rows += [f"| `{a}` | `{b}` | {n if (a, b) in inner else f'through `{via((a, b))}`'} | "
             f"{inner.get((b, a), 0)} | {len(names.get((a, b), {}))} | {_examples(names.get((a, b), {}))} | "
             f"{elsewhere(names.get((a, b), {}))} |"
             for (a, b), n in sorted({**inner, **{k: 0 for k in through}}.items(), key=lambda kv: -kv[1])] \
        or ["| (none) | | | | | | |"]
    if raw := name_data(ws)["raw_langs"]:
        rows += ["", (f"Names of {', '.join(raw)} code are counted roughly (no parser for it: every word "
                 "of its interface files), so they may be too many.")]
    if note := _system_note(ws):
        rows += ["", note]
    return "\n".join(rows) + "\n"


def links_of(ws: Workspace, under: str) -> str:
    """`tak analyze links <dir>`: the parts of a folder and the links between them (from links.json)."""
    if not links_path(ws.top).exists():
        raise TakError(f"no {links_path(ws.top)} yet (`tak analyze scan-links --ws {ws.top.root}` makes it)")
    d = under.strip("/") or "."
    if d != "." and not any(paths.under(x, d) for x in _links(ws)["dirs"]):
        raise TakError(f"{under}: no code to migrate under this folder")
    parts = parts_of_dir(ws, d)
    return f"# Parts of `{d}/`\n\n" + links_table(ws, parts)


def _system_note(ws: Workspace) -> str:
    """One line on the names left out as the platform's (names.json "system"), or why they could not be read."""
    sysd = name_data(ws)["system"]
    dropped = sorted({n for v in sysd.values() for n in v.get("dropped", {})})
    errs = [v["error"] for v in sysd.values() if v.get("error")]
    s = (f"{len(dropped)} names the repo declares again are the system library's too ("
         + ", ".join(f"`{x}`" for x in dropped[:8]) + (" ..." if len(dropped) > 8 else "")
         + "): they are not counted as links between modules." if dropped else "")
    return " ".join([s] + [f"System names not read ({e}): a repo file that declares one again counts it as its own."
                           for e in errs]).strip()
