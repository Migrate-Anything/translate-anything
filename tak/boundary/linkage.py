"""How a linker sees the names that cross an edge between modules, and the boundary kind that carries them.

Each name a module's code declares has a linkage, a fact of its language (profiles/langs/*/lang.toml, tak/profiles/pairs.py Side):
C's `ini_parse` is seen as it is (`c`); C++'s `INIReader::Get` is mangled (`cpp`), and so is any C++ function not
declared `extern "C"`. Each boundary kind says the linkages it carries (profiles/boundaries/<kind>/boundary.toml `linkages`):
c-abi exports C symbols only, so a C++ class cannot cross it. An edge's drafted kind (draft_kind, read at the
boundary step) is the narrowest that carries every linkage of its names; with none, "unknown": a draft the boundary-designer reads, never a stop or a warning (the
agent chooses the way; a card only adds checks when its name is the way). The names' linkages come from the code
(names_of: analyze.names._linked, read only when a caller needs it, never at the split) or from the old build's
objects (of_symbol)."""
from __future__ import annotations

import re
import subprocess

from tak.core.util import mtime, read_json, run_proc
from tak.profiles import cards, folder
from tak.run import modulesjson
from tak.run.ws import Workspace
from tak.source import analyze

UNKNOWN = "unknown"


_BCACHE: dict[tuple, list] = {}


def boundaries() -> list:
    """Every boundary kind the kit has, narrowest first (fewest linkages; one with none listed carries any, so it
    comes last), then by name."""
    fs = sorted((folder.profiles_dir() / "boundaries").glob("*/boundary.toml"))
    key = tuple((str(f), f.stat().st_mtime_ns) for f in fs)
    if key not in _BCACHE:
        _BCACHE.clear()
        _BCACHE[key] = sorted((cards.load_boundary(k) for k in cards.boundary_kinds()),
                              key=lambda b: (len(b.linkages) or 99, b.kind))
    return _BCACHE[key]


def carries(b, linkages: set[str]) -> bool:
    return not b.linkages or set(linkages) <= set(b.linkages)


def edge_kind(ws: Workspace, caller_langs: set[str], linkages: set[str]) -> str:
    """The narrowest boundary kind code in caller_langs (or the run's source language) calls through, that carries
    every one of the linkages; UNKNOWN when none does (a C++ class with only c-abi in the kit)."""
    langs = set(caller_langs) | {_rules(ws)["lang"]}     # (not ws.profile: it reads the analysis each time)
    for b in boundaries():
        if langs & set(b.caller_langs) and carries(b, linkages):
            return b.kind
    return UNKNOWN


def of_entry(ws: Workspace, x: dict) -> set[str]:
    """The linkages of one surface entry ({"name", "file"?, "kind"?, "linkage"?}): its own, else the one its file
    gives it (names_of: the names whose linkage is not the run language's), else the run
    language's for a symbol (a type or a macro is no symbol a linker sees)."""
    if x.get("linkage"):
        return set(x["linkage"]) if isinstance(x["linkage"], list) else {x["linkage"]}
    got = names_of(ws, x.get("file", ""))["linkage"].get(x["name"])
    if got:
        return set(got)
    if x.get("kind") == "type":
        return set()
    own = run_linkage(ws)
    return {own} if own else set()


_NR: dict[str, dict] = {}


def _rules(ws: Workspace) -> dict:
    """analyze.names.name_rules, kept once per run here: these helpers run once per name (300,000 of Firefox's surfaces),
    and name_rules globs the profiles at each call to see a draft change."""
    key = str(ws.top.root)
    if key not in _NR:
        _NR[key] = analyze.names.name_rules(ws)
    return _NR[key]


def run_linkage(ws: Workspace) -> str:
    """The linkage of the run's source language."""
    nr = _rules(ws)
    return nr["rules"][nr["lang"]]["linkage"]


def of_names(ws: Workspace, entries: list[dict]) -> set[str]:
    return {lk for x in entries for lk in of_entry(ws, x)} - {""}


def qualified(ws: Workspace, x: dict) -> list[str]:
    """`Class::name` for a member of a class (names_of "qualified"), else nothing."""
    return x.get("qualified") or names_of(ws, x.get("file", ""))["qualified"].get(x["name"], [])


_FCACHE: dict[tuple, dict] = {}
_EMPTY = {"linkage": {}, "qualified": {}}


def names_of(ws: Workspace, f: str) -> dict[str, dict[str, list[str]]]:
    """How a linker sees the names one interface file of the code declares: {"linkage": name -> its linkages, only
    where they are not the run language's own; "qualified": name -> [`Class::name`]}. Read at the boundary step,
    when a caller's way may need it (a card's export check, a facade), not at the split, which reads no linker
    fact: a language whose profile sets no `linkage` (Python, Java, Go...) has none, and costs no read. The file is
    read in the language the split read it in (a `.h` only C++ files include is C++'s: names.json "read_as"), less the names
    the platform declares (system_names), as the split's reading of the names."""
    nr = _rules(ws)
    p = ws.source / f if f else None
    if p is None or not p.is_file():
        return _EMPTY
    r = analyze.names.rule_of(nr, f)
    if not f.endswith(r["ifx"]) or not any(x["linkage"] for x in nr["rules"].values()):
        return _EMPTY
    if (lang := analyze.links.name_data(ws)["read_as"].get(f)) and lang in nr["rules"]:
        r = nr["rules"][lang]                      # the language the split read it in (only C++ files include it)
    key = (str(p), p.stat().st_mtime_ns, r["lang"])
    if key not in _FCACHE:
        text = p.read_text(errors="replace")
        sysn = analyze.names.system_names(nr, r["lang"])[0]
        names = {n: k for n, k in analyze.names._declared(text, r, f).items() if n not in sysn}
        out = {"linkage": {}, "qualified": {}}
        if names and r["linkage"]:
            lk = analyze.names._linked(text, r, f)
            for n, k in names.items():
                ls = lk[n]["linkage"] if n in lk else [r["linkage"]] if k == "symbol" else []
                if ls and set(ls) != {run_linkage(ws)}:
                    out["linkage"][n] = sorted(ls)
                if n in lk and lk[n]["qualified"]:
                    out["qualified"][n] = lk[n]["qualified"]
        _FCACHE[key] = out
    return _FCACHE[key]


def surface(ws: Workspace, e: dict, symbols: bool = False) -> list[dict]:
    """Every name that crosses an edge (modules.json keeps at most analyze.surface_cap of them), and the ones the
    old build links that the code's reading missed (linksurface.all_edges: "link_names"), each with its linkage
    when it is not the run language's own and its `Class::name` (names_of); symbols=True: only the ones the called
    module's crate exports (no types or macros: they cross in the kept interface files), and not the code's names
    the old build does not link when it built both modules ("unlinked": what the linker says is the final word on
    symbols)."""
    out = (read_json(analyze.split_finish.surfaces_dir(ws) / e["surface_file"], default=e.get("surface", []))
           if e.get("surface_file") else e.get("surface", []))
    run_l = run_linkage(ws)
    full = []
    for x in out:
        x = dict(x)
        if x.get("file") and "linkage" not in x and (lk := sorted(of_entry(ws, x) - {""})) and lk != [run_l]:
            x["linkage"] = lk
        if x.get("file") and "qualified" not in x and (q := qualified(ws, x)):
            x["qualified"] = q
        full.append(x)
    out = full
    if symbols and e.get("unlinked"):
        odd = set(e["unlinked"])
        out = [x for x in out if x["name"] not in odd]
    if more := [n for n in e.get("link_names", []) if n not in {x["name"] for x in out}]:
        out = out + symbol_entries(ws, more, link=True)   # a mangled C++ symbol: `INIReader::Get`
    # a type a C++ class's members cross with (its constructor): exported, not only declared in a kept header
    return [x for x in out if x.get("kind") != "type" or x.get("qualified")] if symbols else out


def draft_kind(ws: Workspace, e: dict) -> str:
    """The boundary kind the kit's cards draft for an edge between modules: the narrowest that code of the calling
    module's languages calls through and that carries the linkage of every name of its surface; UNKNOWN when none
    does (no card names the callers' language: a draft the boundary-designer reads, nothing more)."""
    return edge_kind(ws, _module_langs(ws).get(e["from"], set()), of_names(ws, surface(ws, e)))


_MCACHE: dict[tuple, dict] = {}


def _module_langs(ws: Workspace) -> dict[str, set[str]]:
    """Each module's languages (modules.json), read once per version of the file: draft_kind runs once per edge,
    and a big repo's modules.json is megabytes (php-src split to 885 modules: 7,982 edges)."""
    p = modulesjson.modules_path(ws.top)
    key = (str(p), mtime(p))
    if key not in _MCACHE:
        _MCACHE.clear()
        _MCACHE[key] = {m["id"]: set(m.get("langs") or []) for m in modulesjson.modules(ws.top).get("modules", [])}
    return _MCACHE[key]


def of_symbol(ws: Workspace, sym: str) -> str:
    """The linkage of a symbol of an object file (nm): the language whose mangled_regex matches it; else the one
    linkage of the languages that do not mangle (C and asm: `c`); "" when that is not one."""
    rules = _rules(ws)["rules"].values()
    for r in rules:
        if r["mangled"] and r["linkage"] and r["mangled"].search(sym):
            return r["linkage"]
    plain = {r["linkage"] for r in rules if r["linkage"] and not r["mangled"]}
    return next(iter(plain)) if len(plain) == 1 else ""


# How a demangled name reads (readable, bare, covers below): the words of the linkage a profile picks by name,
# `linkage = "cpp"` (parameters in brackets, `::` between a class and its member, the demangler's thunk and ABI
# marks). A name of plain C linkage has none of these and passes through as it is.
_PCACHE: dict[str, str] = {}
_ABI = re.compile(r"\[abi:[^\]]*\]")


def readable(name: str) -> str:
    """`INIReader::Get(std::string const&) const` -> `INIReader::Get`: the parameters and GCC's ABI tags left out."""
    name = _ABI.sub("", name.strip())
    for pre in ("non-virtual thunk to ", "virtual thunk to "):
        name = name.removeprefix(pre)
    depth = 0
    for i, c in enumerate(name):
        if c == "<":
            depth += 1
        elif c == ">":
            depth -= 1
        elif c == "(" and depth == 0 and i:
            return name[:i].strip()
    return name


def bare(name: str) -> str:
    """The last part of a qualified name, template arguments left out however deep: `ns::Calc<int>::add` -> `add`,
    `a::B<C<D<int>>>::f` -> `f`."""
    while (short := re.sub(r"<[^<>]*>", "", name)) != name:
        name = short
    return name.rsplit("::", 1)[-1]


def pretty(ws: Workspace, syms: list[str]) -> dict[str, str]:
    """Mangled symbol -> its readable qualified name (`ns::Class::m`), by the demangle command of the language that
    mangled it; a symbol no language mangled, or that the command could not read, is itself."""
    out = {s: _PCACHE[s] for s in syms if s in _PCACHE}
    todo: dict[str, list[str]] = {}
    for s in syms:
        if s in out:
            continue
        r = next((r for r in _rules(ws)["rules"].values()
                  if r["mangled"] and r["demangle"] and r["mangled"].search(s)), None)
        if r is None:
            out[s] = s
        else:
            todo.setdefault(r["demangle"], []).append(s)
    for cmd, xs in todo.items():
        try:
            p = run_proc(cmd, shell=True, input="\n".join(xs) + "\n", timeout=120)
            lines = p.stdout.splitlines() if p.returncode == 0 else []
        except (subprocess.TimeoutExpired, OSError):
            lines = []
        for s, line in zip(xs, lines if len(lines) == len(xs) else xs, strict=True):
            out[s] = _PCACHE[s] = readable(line)
    return out


def covers(names: set[str], want: str) -> bool:
    """A name of `names` is `want`, or one ends with the other after `::` (`calc::Calc::add` and `Calc::add`: the
    code's reading, CodeWiki and the demangler need not agree on namespaces)."""
    return want in names or any(n.endswith("::" + want) or want.endswith("::" + n) for n in names)


def symbol_entries(ws: Workspace, syms: list[str], **extra) -> list[dict]:
    """Surface entries for symbols of object files: a mangled one by its readable name (`Get`, qualified
    `INIReader::Get`) and its linkage; a plain one as it is."""
    read = pretty(ws, syms)
    return [{"name": bare(read[s]), "qualified": [read[s]], "linkage": [of_symbol(ws, s)], **extra} if read[s] != s
            else {"name": s, **extra} for s in syms]


_DCACHE: dict[tuple, dict] = {}


def declared(ws: Workspace, files: list[str]) -> dict[str, set[str]]:
    """Name -> the linkages its declarations in these files (their interface files) give it, each file read in its
    own language (analyze.names._reading_rule, _linked): the linkages of a module's own code where no names.json was
    written (a repo of one module)."""
    nr = analyze.names.name_rules(ws)
    ifx = [f for f in files if f.endswith(analyze.names.rule_of(nr, f)["ifx"]) and (ws.source / f).is_file()]
    key = (str(ws.source), tuple((f, (ws.source / f).stat().st_mtime_ns) for f in sorted(ifx)))
    if key not in _DCACHE:
        incl = analyze.imports.includers(ws, sorted(files), nr["exts"], set(nr["rules"])) \
            if any(f.endswith(tuple(nr["shared"])) for f in ifx) else {}
        out: dict[str, set[str]] = {}
        for f in ifx:
            r = analyze.names._reading_rule(nr, f, incl.get(f.rsplit("/", 1)[-1]) or set())
            for n, d in analyze.names._linked((ws.source / f).read_text(errors="replace"), r, f).items():
                out.setdefault(n, set()).update(d["linkage"])
        _DCACHE.clear()
        _DCACHE[key] = out
    return _DCACHE[key]


def own(ws: Workspace, f: str) -> str:
    """The linkage of a name a file of the code defines, by the file's language (a C++ method: cpp)."""
    return analyze.names.rule_of(_rules(ws), f)["linkage"]
