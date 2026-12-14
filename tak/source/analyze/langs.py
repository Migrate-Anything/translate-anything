"""Each code file's language: the analyst says it in roles.json; the
file ending is only a draft.

roles.json may say a file's language in two ways, both optional, written only where the draft is wrong or says
nothing:
  an entry's "lang"          that file's language (an entry of a folder: every file under it)
  a table "langs"            {"src/tpl.skl": "c", ".def": "c"}: by file path, then by file ending
The draft (`draft`), in order: the language whose profile claims the file's ending (analyze.base.lang_exts); else,
for a file only one language's code includes or imports (inih's `config.def`, included by C), that language; else,
for the input a code generator fills (a template: php's `zend_vm_execute.skl`), the language of the files that
generator makes. A `migrate` file with no language from either is sent back to the analyst (`analyze.lang_missing`):
it is most likely no code (`LICENSE`, `py.typed`).

A language with no profile is read with no hints: its name, and the endings of its files (`endings`), which the
profile loader gives it (Workspace.profile_hints)."""

from __future__ import annotations

from collections import defaultdict
from pathlib import Path

from tak.core.util import mtime, read_json
from tak.profiles.pairs import lang_folders
from tak.run.modulesjson import NO_EXT
from tak.run.ws import Workspace
from tak.source.analyze.base import ext_lang, lang_exts, resolved, roles_path

CODE_ROLES = ("migrate", "test", "boundary", "vendored")


def table(ws: Workspace) -> dict:
    """roles.json's "langs" table (path or ending -> language); {} when it has none."""
    t = read_json(roles_path(ws.top), default={})
    t = t.get("langs") if isinstance(t, dict) else None
    return {k: v for k, v in t.items() if isinstance(k, str) and isinstance(v, str) and v} \
        if isinstance(t, dict) else {}


def answer(e: dict, f: str, tab: dict) -> str:
    """The analyst's word on f's language: its entry's "lang", else the table by path, then by ending; "" when none."""
    v = e.get("lang")
    if isinstance(v, str) and v.strip():
        return v.strip()
    suf = Path(f).suffix
    return tab.get(f) or (tab.get(suf, "") if suf else "")


def draft(ws: Workspace, res: dict[str, dict]) -> dict[str, str]:
    """The draft language of each code file of `res` (file -> its role entry) the kit can name (module doc)."""
    # not at the top: tak.source.analyze.imports imports tak.source.analyze.names, which imports this file
    from tak.source.analyze.imports import includers
    exts = lang_exts(ws.langs[0], ws.drafts)
    known = set(lang_folders(ws.drafts)) | set(exts.values())
    code = [f for f, e in res.items() if e.get("role") in CODE_ROLES]
    out = {f: exts[Path(f).suffix] for f in code if Path(f).suffix in exts}
    left = [f for f in code if f not in out]
    if not left:
        return out
    inc = includers(ws, [f for f in code if f in out], exts, known)
    made = {g: exts[Path(f).suffix] for f, e in res.items() if e.get("role") == "generated"
            and isinstance(g := e.get("generator"), str) and g and Path(f).suffix in exts}
    for f in left:
        if len(by := inc.get(Path(f).name, ())) == 1:
            out[f] = next(iter(by))
        elif (g := res[f].get("generator")) and made.get(g):
            out[f] = made[g]
    return out


def of(ws: Workspace, res: dict[str, dict], tab: dict | None = None) -> dict[str, str]:
    """Code file -> its language: the analyst's word, else the draft; a file with neither is left out."""
    tab = table(ws) if tab is None else tab
    d = draft(ws, res)
    out = {}
    for f, e in res.items():
        if e.get("role") in CODE_ROLES and (lang := answer(e, f, tab) or d.get(f)):
            out[f] = lang
    return out


_CACHE: dict[tuple, dict] = {}
_BUSY: list[bool] = []          # file_langs is being computed: the draft reads includes with the endings' languages


def file_langs(ws: Workspace) -> dict[str, str]:
    """Every code file of the checked analysis -> its language (`of`), once per answer. While it is computed (the
    draft reads who includes what, by the name rules, which ask for it), {}: the endings' languages."""
    if _BUSY:
        return {}
    ws = ws.top
    res = resolved(ws)
    rp = roles_path(ws)
    key = (str(rp), mtime(rp), len(res))
    if key not in _CACHE:
        _BUSY.append(True)
        try:
            got = of(ws, res)
        finally:
            _BUSY.pop()
        _CACHE.clear()
        _CACHE[key] = got
    return _CACHE[key]


def file_lang(ws: Workspace, f: str, exts: dict[str, str] | None = None) -> str:
    """f's language (file_langs); a file it does not name: the language of its ending, else the ending itself."""
    return file_langs(ws).get(f) or ext_lang(f, exts if exts is not None else lang_exts(ws.langs[0], ws.drafts))


def shape_problems(ws: Workspace, entries: list[dict]) -> list[str]:
    """What the reader cannot read in the answer's languages: a "lang" that is no text, a "langs" table that is no
    {path or ending: language}, a key of it that is neither an ending nor a file of the source."""
    out = []
    for i, e in enumerate(entries):
        if "lang" in e and not (isinstance(e["lang"], str) and e["lang"].strip()):
            out.append(f'entries[{i}] ({e.get("path")}): "lang" names the language of the file (a word, e.g. "c")')
    raw = read_json(roles_path(ws.top), default={})
    t = raw.get("langs") if isinstance(raw, dict) else None
    if t is None:
        return out
    if not isinstance(t, dict):
        return [*out, '"langs" is a table {"<file path>" or "<.ending>": "<language>"}']
    for k, v in t.items():
        if not (isinstance(v, str) and v.strip()):
            out.append(f'"langs".{k}: the language is a word (e.g. "c")')
        if not (isinstance(k, str) and (k.startswith(".") and "/" not in k or (ws.source / k).is_file())):
            out.append(f'"langs" key {k!r} is neither a file ending (".def") nor a file of the source')
    return out


def endings(langs: dict[str, str]) -> dict[str, list[str]]:
    """Language -> the endings of its files (a file with none: its name is no ending, so it adds none)."""
    out: dict[str, set[str]] = defaultdict(set)
    for f, lang in langs.items():
        if Path(f).suffix:
            out[lang].add(Path(f).suffix)
    return {k: sorted(v) for k, v in sorted(out.items())}


def by_ending(ws: Workspace, files: list[str]) -> list[dict]:
    """The draft by ending, for the analyst's brief: each ending of the files, how many, and the language whose
    profile claims it ("?" when none does: the analyst says it, or the files are no code)."""
    exts = lang_exts(ws.langs[0], ws.drafts)
    by: dict[str, dict] = {}
    for f in files:
        k = Path(f).suffix or NO_EXT
        x = by.setdefault(k, {"ending": k, "files": 0, "lang": exts.get(Path(f).suffix, "?")})
        x["files"] += 1
    return sorted(by.values(), key=lambda x: -x["files"])
