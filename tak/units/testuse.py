"""The words of the source tests' code: which names of the code to migrate a kept test suite calls
(tak/boundary/callers.py kept_callers), and whether a component is named by a reserved word.

Only the test's code counts: comments and the text of strings are left out by the profile's own comment style
(tak/core/lexical.py noise), and only in a language that names the code: the language of code to
migrate, or one that calls it through a boundary (both in a boundary kind's `caller_langs`: c-abi's C and C++). Code
in another language reaches the code through a program (an interpreter, a CLI), never by its names; a file of a
language with no profile (`.lua`, `.sh`) gives none.
"""

from __future__ import annotations

from tak.core import lexical
from tak.profiles import cards
from tak.run.ws import Workspace
from tak.source import analyze
from tak.source.analyze.names import WORD, lang_of, name_rules, rule_of
from tak.units.plannames import item_name

AT_MAX = 3                      # lines kept per name


def _rules(ws: Workspace) -> dict:
    return name_rules(ws)


def _lang_of(nr: dict, f: str) -> str | None:
    """The language of a file (the analysis's word, else its ending's), when a profile has it."""
    lang = lang_of(nr, f)
    return lang if lang in nr["rules"] else None


def naming_langs(ws: Workspace) -> set[str]:
    """The languages whose code names the code to migrate: its own, and each that calls it through a boundary (the
    language and the code's both in a boundary kind's caller_langs)."""
    nr = _rules(ws)
    code = {lang for f in analyze.base.files_with(ws, "migrate") if (lang := _lang_of(nr, f))} | {nr["lang"]}
    out = set(code)
    for k in cards.boundary_kinds():
        callers = set(cards.load_boundary(k).caller_langs)
        if code & callers:
            out |= callers
    return out


def keyword(ws: Workspace, f: str, sym: str, nr: dict | None = None) -> bool:
    """A component `sym` of file `f` named by a reserved word of its language (the profile's keywords): a free
    function or a type only (CodeWiki read inih's `else if (...)` as a function `if`); a member may take one.
    `nr`: the name rules, read once by a caller that asks for many components."""
    return "." not in sym and item_name(sym) in rule_of(nr or _rules(ws), f).get("kw", ())


_OCC: dict = {}


def occurrences(ws: Workspace) -> dict[str, dict]:
    """name -> {"at": its first lines in the tests' code, "files": the test files whose code names it}: every test
    file (the analysis's `test` role) in a language that names the code (naming_langs), comments and strings left
    out. A file whose language has no comment style (no `lexical` in its profile: a run with hints off keeps only each
    profile's name and endings, a draft without one) names nothing: its comments and strings cannot be told from its
    code."""
    files = analyze.base.files_with(ws, "test")
    key = (str(ws.tak), tuple(files))
    if key in _OCC:
        return _OCC[key]
    nr = _rules(ws)
    langs = naming_langs(ws) if files else set()
    occ: dict[str, dict] = {}
    for f in files:
        lang = _lang_of(nr, f)
        p = ws.source / f
        lex = nr["rules"][lang]["lexical"] if lang in langs else lexical.NONE
        if lex is lexical.NONE or not p.is_file() or p.stat().st_size >= 2_000_000:
            continue
        code = lexical.noise(p.read_text(errors="replace"), lex)
        for i, line in enumerate(code.split("\n"), 1):
            for w in set(WORD.findall(line)):
                o = occ.setdefault(w, {"at": [], "files": set()})
                o["files"].add(f)
                if len(o["at"]) < AT_MAX:
                    o["at"].append(f"{f}:{i}")
    _OCC.clear()
    _OCC[key] = occ
    return occ
