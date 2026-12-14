"""One place that reads and checks what an agent cites as evidence.

Three forms:
- `<file>:<line>` or `<file>:<first>-<last>`: lines of a file of the source, the spec or the target (which ones a
  caller allows: `where`). The lines must exist; a caller may ask that they hold a name (`contains`, a whole word):
  `cited` makes that part advice (a lint), not an error.
- `cmd:<id>` or `cmd:<id>:<first>-<last>`: a log tak saved of a command it ran (tak/core/logs.py; `tak show` prints
  the id and numbered lines). The log must be in the index and unchanged since tak wrote it (its sha256).
- `<file>: <text>` (also `<file>:<line>: <text>`): the text of the line that does something (a library's evidence in
  the analysis). The text, without its white space, must be in the file (in the cited lines when given); a note in
  brackets after it is not part of it.

A citation in backticks or quotes is read without them here."""

from __future__ import annotations

import re
from pathlib import Path

from tak.core import checks, logs

REF = re.compile(r"^(?P<path>.+?):(?P<a>\d+)(?:-(?P<b>\d+))?$")
CMD = re.compile(r"^cmd:(?P<id>[^:\s]+)(?::(?P<a>\d+)(?:-(?P<b>\d+))?)?$")
TEXT = re.compile(r"^(?P<path>[^:]+?)(?::(?P<a>\d+)(?:-(?P<b>\d+))?)?:\s*(?P<text>.*)$", re.DOTALL)
QUOTES = "`'\""
ALL = ("source", "spec", "target")


def unquote(s: str) -> str:
    s = s.strip()
    while len(s) >= 2 and s[0] == s[-1] and s[0] in QUOTES:
        s = s[1:-1].strip()
    return s


def lines_of(ref: str) -> tuple[str, int, int] | None:
    """(path, first, last) of a `<file>:<line>` citation, else None."""
    m = REF.match(unquote(str(ref)))
    return (m["path"], int(m["a"]), int(m["b"] or m["a"])) if m else None


def _spec(ws) -> Path | None:
    p = ws.profile.spec_path
    return p if p and p.exists() else None


def resolve(ws, path: str, where: tuple[str, ...] = ALL) -> Path | None:
    """The file a reference names: absolute, or relative to the source (or the target), or the run's spec by name,
    or a file the spec names by its whole path (a spec may hand its exact API over in a file of
    its own, e.g. a JSON contract next to it; it is the user's word as much as the spec's text)."""
    p = Path(path)
    spec = _spec(ws) if "spec" in where else None
    if spec and (p == spec or not p.is_absolute() and p.name == spec.name):
        return spec
    if spec and p.is_absolute() and p.is_file() and attached(ws, p):
        return p
    roots = [r for k, r in (("source", ws.source), ("target", ws.target)) if k in where]
    if ".." in p.parts:          # never a file of a root, however the path starts: `<source>/../x` is outside it
        return None
    if p.is_absolute():
        return p if p.is_file() and any(r in p.parents for r in roots) else None
    return next((r / p for r in roots if (r / p).is_file()), None)


def source_file(ws, ref: str) -> str | None:
    """The file of the source a `<file>:<line>` citation names, as its path from the source root: the name the
    repo's file list has for it, so a caller may compare the two (`./x` and `x//y` are `x` and `x/y`; a link is the
    path cited, not the file it points at). None when `ref` is no such citation or names no file of the source
    (`resolve`: the same files `problem` takes)."""
    loc = lines_of(ref)
    f = resolve(ws, loc[0], ("source",)) if loc else None
    return f.relative_to(ws.source).as_posix() if f else None


def attached(ws, p: Path) -> bool:
    """The spec's text names the file `p` by its whole path: a part of the spec."""
    spec = _spec(ws)
    if spec is None:
        return False
    try:
        return str(p) in spec.read_text(errors="replace")
    except OSError:
        return False


def word(name: str) -> re.Pattern:
    """`name` as a whole word of a text: no letter, digit or `_` stands right before or after it, a letter of any
    script (`caf` is no word of `café = 1`). What "the line holds this name" means wherever tak looks for a name in
    code: a cited line, a file of the target, a component's source."""
    return re.compile(rf"(?<!\w){re.escape(name)}(?!\w)")


def _lines_problem(ref: str, label: str, lines: list[bytes], a: int, b: int,
                   contains: str | list[str] | None) -> str | None:
    n = len(lines)
    if not 1 <= a <= b <= n:
        return f"{ref}: {label} has {n} lines"
    names = [contains] if isinstance(contains, str) else list(contains or [])
    text = b"\n".join(lines[a - 1:b]).decode("utf-8", "replace")
    if names and not any(word(x).search(text) for x in names if x):
        what = f"`{names[0]}`" if len(names) == 1 else "none of " + ", ".join(f"`{x}`" for x in sorted(names)[:12]) \
            + (" ..." if len(names) > 12 else "")
        return f"{ref}: {what} is not on {'line' if a == b else 'lines'} {a}{'' if a == b else f'-{b}'}"
    return None


def problem(ws, ref, where: tuple[str, ...] = ALL, contains: str | list[str] | None = None,
            root: Path | None = None) -> str | None:
    """What is wrong with a citation `<file>:<line>` / `<file>:<first>-<last>` (the file one of `where`: "source",
    "spec", "target"; or, with `root`, a file under that folder only: a downstream repo's clone), or
    `cmd:<id>[:<first>-<last>]` when `where` has "cmd"; None when it holds. `contains`: a name, or names one of
    which, the lines hold as a whole word."""
    s = unquote(ref) if isinstance(ref, str) else None
    if s is not None and "cmd" in where and (c := CMD.match(s)):
        return _cmd_problem(ws, s, c, contains)
    if s is None or not (m := REF.match(s)):
        alt = " or cmd:<log id>[:<first>-<last>]" if "cmd" in where else ""
        return f"{ref!r} is not <file>:<line> (or <file>:<first>-<last>){alt}"
    files = tuple(w for w in where if w != "cmd")
    if root is not None:
        rel = Path(m["path"])
        f = root / rel if not rel.is_absolute() and ".." not in rel.parts and (root / rel).is_file() else None
        if f is None:
            return f"{s}: no such file in {root}"
    elif (f := resolve(ws, m["path"], files)) is None:
        return f"{s}: no such file in the {' or the '.join(files)}"
    try:
        lines = f.read_bytes().splitlines()
    except OSError as e:
        return f"{s}: {e}"
    a = int(m["a"])
    return _lines_problem(s, f.name, lines, a, int(m["b"] or a), contains)


def cited(ws, ref, case: str, where: tuple[str, ...] = ALL, contains: str | list[str] | None = None,
          root: Path | None = None, unit: str = "") -> str | None:
    """`problem` for a citation an answer gives as evidence: a file or a line that is not there is an error; lines
    that are there but do not hold the name are advice (the check `cite.name`, a lint: tak/core/checks.py), since a
    name built at run time or split over lines is not on the line that shows it."""
    if p := problem(ws, ref, where, root=root):
        return p
    if contains and (p := problem(ws, ref, where, contains=contains, root=root)):
        checks.fail(ws, "cite.name", case, p, unit=unit)
    return None


def _cmd_problem(ws, s: str, c: re.Match, contains: str | None) -> str | None:
    hits = logs.find(ws, c["id"])
    if not hits or hits[-1].get("id") != c["id"]:
        return f"{s}: no log {c['id']} (`tak show <key> --list` lists a failure's logs)"
    e = hits[-1]
    if not logs.intact(e):
        return f"{s}: the log {c['id']} is not the one tak wrote (it changed or is gone)"
    if c["a"] is None:
        return None if not contains or word(contains).search(logs.text_of(e)) else \
            f"{s}: `{contains}` is not in the log"
    a = int(c["a"])
    return _lines_problem(s, f"log {c['id']}", logs.read(e).splitlines(), a, int(c["b"] or a), contains)


def _squash(s: str) -> str:
    return re.sub(r"\s+", "", s)


def text_problem(ws, ev: str, root: str = "source") -> str | None:
    """What is wrong with `<file>: <text>` / `<file>:<line>[-<last>]: <text>` / `<file>:<line>` (the file in `root`);
    None when the file is there and holds the text (in the cited lines, when given)."""
    ev = str(ev or "").strip()
    r = lines_of(ev)                        # `<file>:<line>`: the line itself, no words
    m = TEXT.match(f"{r[0]}:{r[1]}-{r[2]}:" if r else ev)
    if not m:
        return "not a file of the source, \":\" and the line"
    path = m["path"].strip()
    base = ws.source if root == "source" else ws.target
    p = Path(path)
    if not path or p.is_absolute() or ".." in p.parts or not (base / p).is_file():
        return f"{path or ev[:80]!r} is not a file of the {root}"
    lines = (base / p).read_bytes().splitlines()
    if m["a"]:
        a, b = int(m["a"]), int(m["b"] or m["a"])
        if not 1 <= a <= b <= len(lines):
            return f"{path} has {len(lines)} lines, not {a}{'' if a == b else f'-{b}'}"
        lines = lines[a - 1:b]
    text = (m["text"] or "").strip()
    if not text:
        return None if m["a"] else "give the line too: a file, \":\" and the line that does it"
    hay = _squash(b"\n".join(lines).decode("utf-8", "replace"))
    bare = re.sub(r"\s+\(.*$", "", text, flags=re.DOTALL)                     # a note in brackets after it
    tries = {text, bare, unquote(text), unquote(bare)}
    if any(_squash(t) and _squash(t) in hay for t in tries):
        return None
    where = f"line{'s' if m['b'] and m['b'] != m['a'] else ''} {m['a']}{'-' + m['b'] if m['b'] else ''} of {path}" \
        if m["a"] else path
    return f"{unquote(text)[:120]!r} is not in {where}"
