"""Reading code by its language's rules: the name and linkage rules of each profile, the names a file declares and
uses, platform names. What an include or import names is imports.py's."""

from __future__ import annotations

import re
import shlex
import subprocess
import sys
from collections import defaultdict
from pathlib import Path

from tak.core import lexical, syntax
from tak.core.util import run_proc
from tak.profiles.pairs import scanner_of
from tak.run.ws import Workspace
from tak.source.analyze.base import ext_lang, lang_exts, source_tables
from tak.source.analyze.langs import file_langs

_RCACHE: dict[tuple, dict] = {}


def name_rules(ws: Workspace) -> dict:
    """How each language's code names things for other code, loaded once per run (on Firefox one ws.profile costs
    0.2 s, too much per file): {"lang": the run's source language, "exts": extension -> language, "rules":
    language -> {"syn": its parser (tak/core/syntax.py), "lexical", "ifx": its interface files (import_exts, else
    exts), "raw": no parser (every word of its interface files counts), "kw": its reserved words (keywords)}}. The
    run's own profile wins for its source language; a file in a language with no profile uses the source's."""
    top = ws.top
    drafts = top.drafts
    key = (str(top.root), tuple(sorted((str(p), p.stat().st_mtime_ns) for p in drafts.glob("langs/*/lang.toml"))))
    if key not in _RCACHE:
        src = top.profile.source
        sides = {s["lang"]: s for s in source_tables(drafts)}
        sides[src.lang] = {k: getattr(src, k) for k in RULE_FIELDS}
        rules = {}
        shared: dict[str, set[str]] = defaultdict(set)     # an ending more than one language claims (`.h`)
        for lang, s in sides.items():
            for e in s.get("exts") or ():
                shared[e].add(lang)
        for lang, s in sides.items():
            rules[lang] = _one_rule(lang, s)
        _RCACHE.clear()
        _RCACHE[key] = {"lang": src.lang, "exts": lang_exts(src.lang, drafts), "rules": rules,
                        "shared": {e: ls for e, ls in shared.items() if len(ls) > 1}}
    _RCACHE[key]["files"] = file_langs(top)       # the analysis's word on each file's language (its own cache)
    return _RCACHE[key]


def side_rule(side) -> dict:
    """The reading rules of one profile's side (a Side), as name_rules gives them per language."""
    return _one_rule(side.lang, {k: getattr(side, k, None) for k in RULE_FIELDS})


def _one_rule(lang: str, s: dict) -> dict:
    """One language's reading rules from its profile's fields (a dict); a language with no profile has none: no
    parser (every word of its interface files counts), no comment table."""
    syn = syntax.of(lang, s.get("syntax"))
    exts = tuple(s.get("exts") or ())
    try:                                # a draft's broken regex: verify profile names it
        std_rx = re.compile(s["stdlib_regex"]) if s.get("stdlib_regex") else None
    except re.error:
        std_rx = None
    try:
        local = re.compile(s["import_local"]) if s.get("import_local") else None
    except re.error:
        local = None
    scanner = scanner_of(_Fields(s))
    std = set(s.get("stdlib") or ())
    # the reader's own interpreter knows its standard library's top modules: those of the kit's Python, not of the
    # repo's (a module an older Python had and this one dropped is then read as an outside package)
    if scanner == "python_ast":
        std |= set(sys.stdlib_module_names) | {"__future__"}
    return {"lang": lang, "syn": syn if syn.ok else None, "lexical": lexical.table(s.get("lexical")),
            "ifx": tuple(s.get("import_exts") or exts), "raw": not syn.ok, "code": exts,
            "scanner": scanner, "std_rx": std_rx,
            "fold": s.get("name_fold") or "", "std": std, "local_rx": local,
            # where a path-like or dotted import starts, besides the repo root: the profile's folders, and none
            # when it names none; a language that names files by their name (C's includes) has its include folders
            "roots": tuple(r.rstrip("/") for r in s.get("import_roots") or ()),
            "form": s.get("import_form") or "basename",
            "sep": s.get("import_sep") or "", "self": tuple(s.get("import_self") or ()),
            "names_from": list(s.get("local_names_from") or []), "sys": s.get("system_decls") or "",
            "kw": frozenset(s.get("keywords") or ()), "index": s.get("index_stem") or "",
            "skip": tuple(s.get("skip_dirs") or ()),
            **_linkage_rules(s)}


class _Fields:
    """A profile's fields as a dict, read as attributes (pairs.scanner_of reads a Side)."""

    def __init__(self, d: dict):
        self.d = d

    def __getattr__(self, k: str):
        return self.d.get(k) or ""


def lang_of(nr: dict, f: str) -> str:
    """The language a file is read in: the analysis's word (tak/source/analyze/langs.py), else its ending's."""
    return nr.get("files", {}).get(f) or ext_lang(f, nr["exts"])


def rule_of(nr: dict, f: str) -> dict:
    """The reading rules of f's language; a language with no profile has none (_one_rule): never another
    language's, which would read it wrong without anyone knowing."""
    lang = lang_of(nr, f)
    if lang not in nr["rules"]:
        nr["rules"][lang] = _one_rule(lang, {})
    return nr["rules"][lang]


LINKAGE_FIELDS = ("linkage", "mangled_regex", "demangle")
# the fields of a profile's side the rules are read from (_one_rule)
RULE_FIELDS = ("syntax", "lexical", "import_exts", "exts", "import_scanner", "name_fold", "import_sep",
               "import_self", "import_form", "import_local", "import_roots", "stdlib", "stdlib_regex",
               "local_names_from", "system_decls", "keywords", "index_stem", "skip_dirs", *LINKAGE_FIELDS)


def _linkage_rules(s: dict) -> dict:
    """A language's linkage facts (tak/profiles/pairs.py Side), compiled; a draft's broken regex is left out (verify profile
    names it)."""
    def comp(x: str):
        try:
            return re.compile(x, re.MULTILINE) if x else None
        except re.error:
            return None
    return {"linkage": s.get("linkage") or "", "mangled": comp(s.get("mangled_regex") or ""),
            "demangle": s.get("demangle") or ""}


def _reading_rule(nr: dict, f: str, langs: set[str]) -> dict:
    """The language a file is read in: its ending's (rule_of); a file whose ending more than one language claims
    (`.h`: C and C++) that only files of one of the others include (langs: their languages) is that one's (inih, a
    C run: cpp/INIReader.h is included by .cpp files only, so its names are C++'s)."""
    r = rule_of(nr, f)
    if len(langs) == 1 and (x := next(iter(langs))) != r["lang"] and x in nr["shared"].get(Path(f).suffix, ()) \
            and x in nr["rules"]:
        return nr["rules"][x]
    return r


def _linked(text: str, r: dict, path: str = "") -> dict[str, dict]:
    """How a linker sees each symbol one interface file declares, for a language with a linkage (C++): name ->
    {"linkage": [the linkages it is declared with], "qualified": [`Class::name`, a member of a class]}. A
    declaration in a block or on a line of another linkage (the parser's @linkage: `extern "C"`) has that one; a
    member of a class (inside a @scope) has the language's own."""
    if not r.get("linkage") or r.get("syn") is None:
        return {}
    facts = syntax.read(r["syn"], text, path or "x" + (r["ifx"] or ("",))[0])
    if not facts.linkage and not facts.scopes:
        return {}                                # every name has the language's own linkage, no class
    out: dict[str, dict] = {}
    for d in facts.decls:
        if d.kind != "symbol":
            continue
        cls = [n for n, a, b in sorted(facts.scopes, key=lambda x: x[1]) if a < d.at < b and n]
        inner = min(((b - a, k) for k, a, b in facts.linkage if a <= d.at < b), default=None)
        lk = r["linkage"] if cls else (inner[1] if inner else r["linkage"])
        e = out.setdefault(d.name, {"linkage": [], "qualified": []})
        if lk not in e["linkage"]:
            e["linkage"].append(lk)
        if cls and (q := "::".join(cls + [d.name])) not in e["qualified"]:
            e["qualified"].append(q)
    return out


def _declared(text: str, r: dict, path: str = "") -> dict[str, str]:
    """Names one interface file declares -> "symbol" | "type" (declared both ways, a macro over a function: a
    type): its language's parser; a language with none (`raw`): every word of its code, comments left out."""
    if r.get("syn") is None:
        return {n: "symbol" for n in WORD.findall(lexical.noise(text, r["lexical"]))}
    return syntax.read(r["syn"], text, path or "x" + (r["ifx"] or ("",))[0]).declared()


_SYSCACHE: dict[str, tuple[frozenset[str], str]] = {}


def system_names(nr: dict, lang: str) -> tuple[frozenset[str], str]:
    """The names the platform itself declares in this language: its profile's system_decls (C: the standard headers
    through the preprocessor), read by the same parser as the repo's code. Never a link between modules, even
    where a repo file declares one again (a Windows stand-in for getpid, its own MIN). -> (names, why there are
    none: "" when they were read or the profile has no command)."""
    r = nr["rules"].get(lang)
    if not r or not r["sys"] or r["raw"]:
        return frozenset(), ""
    heads = sorted(r["std"])
    try:
        cmd = r["sys"].format(headers=" ".join(shlex.quote(h) for h in heads))
    except (KeyError, IndexError, ValueError) as e:
        return frozenset(), f"{lang}'s system_decls does not fill: {e}"
    if cmd not in _SYSCACHE:
        try:
            p = run_proc(cmd, shell=True, errors="replace", timeout=300)
            last = (p.stderr.strip().splitlines() or ["no output"])[-1][:200]
            out, err = (p.stdout, "") if p.returncode == 0 and p.stdout.strip() else \
                ("", f"{lang}'s system_decls failed (exit {p.returncode}): {last}")
        except subprocess.TimeoutExpired:
            out, err = "", f"{lang}'s system_decls ran over 300 s"
        _SYSCACHE[cmd] = (frozenset(_declared(out, r)) if out else frozenset(), err)
    return _SYSCACHE[cmd]


def _decls(ws: Workspace, files: list[str]) -> dict[str, tuple[str, str]]:
    """Names these files declare for other code -> (file, "symbol" | "type"): each file's language's parser on its
    interface files; with none, every word of them (as symbols).
    Declared both ways (a macro over a function, in any file): a type. The platform's own names left out
    (system_names)."""
    nr = name_rules(ws)
    out: dict[str, tuple[str, str]] = {}
    for f in files:
        r = rule_of(nr, f)
        if not f.endswith(r["ifx"]):
            continue
        sysn = system_names(nr, r["lang"])[0]
        for n, k in _declared((ws.source / f).read_text(errors="replace"), r, f).items():
            if n in sysn:
                continue
            if n not in out or (k == "type" and out[n][1] == "symbol"):
                out[n] = (f, k)
    return out


WORD = re.compile(r"\b[A-Za-z_]\w*")
