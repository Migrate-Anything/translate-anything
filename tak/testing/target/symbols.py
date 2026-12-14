"""The items the target's code defines, as the target's own tool sees them.

Several checks ask "does target file f define an item named `x`, and how long is its body": a reviewer's
`<file>::<item>` (review), a library gap (tests.record_gap), a test written (tests._written), a test map's name
(testmap), a short function (review.fn_body_lines). A target profile may have `symbols = {cmd, parser}`: a command that asks the language's own tool (Rust: rustdoc's
JSON, read by a script of the kit; Go: a go/ast script of the kit; TS: a script of the kit on the TypeScript
compiler's parser; Java: a script of the kit on the JDK's parser, com.sun.source), and a reader tak has (PARSERS).
Each script sits in its target's folder (symbols/) and prints the table below (tak_json); the Go, TS and Java ones
read syntax only. Every reader gives one table:
    {"files": [target files the tool read], "items": [{name, kind, parent, file, line, col, end_line, end_col}]}
lines and columns 1-based, the end column just past the item; `kind` one of syntax.KINDS; `parent` the type an item belongs
to (the `A` of `impl Display for A`, a Go method's receiver, a TS or Java method's class, a field's struct, a
variant's enum, a TS namespace), else "". A Java constructor is a `fn` named after its class; overloads are items of
one name and parent (an empty one counts as empty, the longest is the size). A module
declared in one file whose code is in another (Rust's `mod x;`) is an item of both; the one in the declaring file has
`child`: the module's own file.

File f defines `x` when the tool puts an item `x` in f; or when a module f declares (at any depth) defines `x` and
f's code names `x` (a re-export: rustdoc's JSON lists a `pub use`, not a `pub(crate) use`). The checks then measure
the real function. For a crate's root file every module is below it, so a name it uses counts (not covered).

The table is made once per state of the target's code (key: the command and every code file's and manifest's
path, size and mtime) and kept in .tak/symbols/table.json. A file the table holds is decided by the table only; a
file it does not hold (Rust: a test file, a file no `mod` brings in), a command that failed (a build broken in a
signature) and a target with no command are read by the parser (tak/core/syntax.py: the target language's
syntax.scm, the same table of items); a failure is logged (`tak show symbols`), warned once per state and listed in
.tak/symbols/runs.jsonl (REPORT.md counts them). An item's size is its code lines (the exact text, comments and
string text left out); its body is where the parser puts it, and it is empty when it holds nothing but its braces.
"""

from __future__ import annotations

import fnmatch
import hashlib
import json
import os
import re
import shlex
import subprocess
import sys
import time
from pathlib import Path

from tak.core import evidence, git, lexical, logs, syntax
from tak.core.util import (
    append_jsonl,
    now,
    read_json,
    read_jsonl,
    run_timed,
    write_json,
)
from tak.run import targetpkgs
from tak.run.codefiles import target_top_dirs
from tak.run.ws import Workspace
from tak.testing.target import tfiles

TIMEOUT = 1800


def sdir(ws) -> Path:
    return ws.top.tak / "symbols"


def out_dir(ws) -> Path:
    """The folder a symbols command writes into ({out}): inside the target's build folder (never code to check),
    apart from the usual build so its flags do not make the usual build start again."""
    prof = ws.profile.target
    return ws.target / (prof.out_dir or ".tak-out") / "tak-symbols"


# ---- readers: (ws, out folder, stdout) -> table; ValueError when the output is not what the reader expects

def _rel(ws, p: str) -> str:
    try:
        q = Path(p)
        return (q if q.is_absolute() else (ws.target / q)).resolve().relative_to(ws.target.resolve()).as_posix()
    except ValueError:
        return ""


def _tak_json(ws, out: Path, stdout: str) -> dict:
    data = json.loads(stdout[stdout.find("{"):] if "{" in stdout else stdout)
    files = sorted({f for x in data["files"] if (f := _rel(ws, x))})
    items = []
    for it in data["items"]:
        f = _rel(ws, it["file"])
        if not f or it.get("kind") not in syntax.KINDS or not it.get("name"):
            continue
        items.append({"name": str(it["name"]), "kind": it["kind"], "parent": str(it.get("parent") or ""), "file": f,
                      **{k: int(it[k]) for k in ("line", "col", "end_line", "end_col")},
                      **({"child": c} if it.get("child") and (c := _rel(ws, it["child"])) else {})})
    return {"files": files, "items": items}


PARSERS = {"tak_json": _tak_json}


# ---- the table of the code as it is now

def _git_ignored_dirs(root: Path) -> set[str]:
    """The folders git ignores in the target repo (paths from its root): what a build tool downloads or writes
    there, as the repo's ignore rules say (its .gitignore, and tak's own lines: tak/testing/target/tfiles.py), in any language
    and with hints off. None outside a git repo."""
    try:
        r = git.out(root, "ls-files", "--others", "--ignored", "--exclude-standard", "--directory", timeout=60)
    except (subprocess.SubprocessError, OSError):
        return set()
    return {ln.rstrip("/") for ln in r.splitlines() if ln.endswith("/")} if r is not None else set()


def _build_files(ws) -> list[str]:
    """The names (or globs) of the target's files that name its packages: the run's `packages` command's `files`
    (its frozen recipe's, else the profile's draft; the profile's `manifest` last of all). Not the lockfile the
    profile names: the build tool writes it again at each run (cargo, with the symbols command itself), and what it
    pins does not change the code's names. With hints off it is not known, and counted: slower, as right."""
    prof = ws.profile.target
    names = [Path(str(f)).name for f in (targetpkgs.package_cmd(ws).get("files") or []) if f]
    lock = Path(prof.lockfile).name if prof.lockfile else ""
    return [n for n in names if n != lock] or ([Path(prof.manifest).name] if prof.manifest else [])


def _state_key(ws) -> str:
    """The command and every code file and build file of the target (path, size, mtime): the table of this state.
    The folders left out: the profile's (its build folder, `skip_dirs`) and what git ignores in the repo, but not a
    folder with a file of tak's books in it (tak/testing/target/tfiles.py `held`: a line of the target's .gitignore over a
    unit's code does not hide a change of it from the table)."""

    prof = ws.profile.target
    top, anyd = target_top_dirs(prof)
    ignored = _git_ignored_dirs(ws.target)
    if ignored:
        held = tfiles.held(ws).files
        ignored = {d for d in ignored if not any(f.startswith(d + "/") for f in held)}
    h = hashlib.sha256(json.dumps(prof.symbols, sort_keys=True).encode())
    builds = _build_files(ws)
    for dp, dns, fns in os.walk(ws.target):
        rel = Path(dp).relative_to(ws.target)
        dns[:] = sorted(d for d in dns if d not in anyd and not (not rel.parts and d in top)
                        and (rel / d).as_posix() not in ignored)
        for fn in sorted(fns):
            if any(fnmatch.fnmatch(fn, b) for b in builds) or any(fn.endswith(e) for e in prof.exts):
                p = Path(dp) / fn
                try:
                    st = p.stat()
                except OSError:
                    continue
                h.update(f"{p.relative_to(ws.target).as_posix()}\0{st.st_size}\0{st.st_mtime_ns}\0".encode())
    return h.hexdigest()[:20]


_MEMO: dict = {}


def table(ws) -> tuple[dict | None, str]:
    """(the table, "") of the target's code as it is now, or (None, why) when the target has no symbols command or
    it failed (the checks then read the parser)."""
    prof = ws.profile.target
    sym = prof.symbols or {}
    if not sym.get("cmd"):
        return None, "the target profile has no symbols command"
    if not ws.target.is_dir():
        return None, "no target tree yet"
    key = _state_key(ws)
    memo = _MEMO.get(str(ws.top.tak))
    if memo and memo[0] == key:
        return memo[1], memo[2]
    d = sdir(ws)
    with ws.top.lock("symbols"):
        cached = read_json(d / "table.json", default={})
        if cached.get("key") == key:
            got = (cached.get("table"), cached.get("why") or "")
        else:
            got = _make(ws, key)
            write_json(d / "table.json", {"key": key, "table": got[0], "why": got[1], "at": now()})
    _MEMO[str(ws.top.tak)] = (key, *got)
    return got


def _make(ws, key: str) -> tuple[dict | None, str]:
    prof = ws.profile.target
    sym = prof.symbols
    out = out_dir(ws)
    out.mkdir(parents=True, exist_ok=True)
    cmd = (sym["cmd"].replace("{target_dir}", shlex.quote(str(ws.profile.target_dir)))
           .replace("{out}", shlex.quote(str(out))))
    t0 = time.time()
    res = run_timed(cmd, TIMEOUT, cwd=ws.target, shell=True)
    why = ""
    tab = None
    if res.returncode != 0:
        why = f"the symbols command exited {res.returncode}"
    else:
        try:
            tab = PARSERS[sym["parser"]](ws, out, res.stdout)
        except (ValueError, KeyError, TypeError, IndexError, OSError) as e:
            why = f"the {sym['parser']} reader could not read the output: {type(e).__name__}: {e}"[:300]
    rec = {}
    if tab is None:
        rec = logs.save(ws, "symbols", "symbols", cmd=cmd, exit=res.returncode, stdout=res.stdout[-200_000:],
                        stderr=res.stderr)
        why += f" (the whole output: tak show {rec.get('id') or 'symbols'})"
        print(f"[warn] {why}: the checks of what the target defines read the parser for this state of the code",
              file=sys.stderr)
    append_jsonl(sdir(ws) / "runs.jsonl", {"key": key, "ok": tab is not None, "why": why, "log": rec.get("id"),
                                           "seconds": round(time.time() - t0, 1),
                                           "items": len(tab["items"]) if tab else 0, "at": now()})
    return tab, why


def runs(ws) -> list[dict]:
    return read_jsonl(sdir(ws) / "runs.jsonl")


def section(ws) -> list[str]:
    """REPORT.md: how the checks of defined items read the target (nothing when the command never ran)."""
    rs = runs(ws)
    if not rs:
        return []
    bad = [r for r in rs if not r.get("ok")]
    out = ["", "## Items the target defines", "",
           (f"The target's symbols command read {len(rs)} states of the code (each a change of the code a check "
           f"looked at); slowest {max(r.get('seconds') or 0 for r in rs)} s.")]
    if bad:
        out[-1] += (f" The symbols command failed on {len(bad)} of them: for those, the review, the library gaps "
                    "and the tests' maps read the parser.")
        whys: dict[str, int] = {}
        for r in bad:
            w = re.sub(r" \(the whole output: .*\)$", "", r.get("why") or "")
            whys[w] = whys.get(w, 0) + 1
        out += [""] + [f"- {n}x {w} (last log: `tak show {next((r['log'] for r in reversed(bad) if r.get('log')), '')}`)"
                       for w, n in sorted(whys.items(), key=lambda x: -x[1])[:5]]
    return out


# ---- what the checks ask

def split(target: str) -> tuple[str, str]:
    """(qualifier, name) of an item as a plan or an answer names it: `A::fmt` -> (A, fmt), `T.Method` -> (T, Method),
    `put` -> ("", put); the name is the last word (plannames.item_name)."""
    words = re.findall(r"\w+", target or "")
    if not words:
        return "", ""
    m = re.search(r"(\w+)\s*(?:::|\.)\s*(\w+)\W*$", target or "")
    return (m[1] if m and m[2] == words[-1] else ""), words[-1]


class Defs:
    """What the target defines, for one check: the tool's table, read once; the parser (tak/core/syntax.py, the
    target language's syntax.scm) for a file the table does not hold, a target with no symbols command or a
    command that failed. `by`: "symbols" (the tool), "syntax" (the parser: the target has no tool) or
    "syntax: <why the tool failed>", "" (neither: no parser here, every name is taken as defined)."""

    def __init__(self, ws):
        self.ws = ws
        self._tab: dict | None = None
        self._why = ""
        self._loaded = False
        self._lang = None
        self._parsed: dict[str, list[dict] | None] = {}
        self.syntax_files: set[str] = set()          # files the parser read while the tool's table stood

    @property
    def tool(self) -> bool:
        return bool((self.ws.profile.target.symbols or {}).get("cmd"))

    def _load(self):
        if not self._loaded:
            self._tab, self._why = table(self.ws)
            self._loaded = True
            if self._tab is not None:
                by: dict[str, list[dict]] = {}
                kids: dict[str, set[str]] = {}
                for it in self._tab["items"]:
                    by.setdefault(it["file"], []).append(it)
                    if it.get("child") and it["child"] != it["file"]:
                        kids.setdefault(it["file"], set()).add(it["child"])
                self._by_file = by
                self._kids = kids
                self._files = set(self._tab["files"])
        return self._tab

    def parser(self):
        """The target language's parser rules, or None (no tree-sitter, no syntax.scm)."""
        if self._lang is None:
            t = self.ws.profile.target
            self._lang = syntax.of(t.lang, t.syntax)
        return self._lang if self._lang.ok else None

    @property
    def by(self) -> str:
        if self.tool and self._load() is not None:
            return "symbols"
        if self.parser() is None:
            return ""
        return f"syntax: {self._why}" if self.tool else "syntax"

    def receipt(self) -> dict:
        """What a receipt says of how its checks read the target's items (nothing when no check asked)."""
        if not (self._loaded or self._parsed):
            return {}
        b = self.by
        out = {"defs_by": b} if b else {}
        if b == "symbols" and self.syntax_files:
            out["defs_by_syntax"] = sorted(self.syntax_files)
        return out

    def covered(self, f: str) -> bool:
        """The tool's table holds f."""
        return self.tool and self._load() is not None and f in self._files

    def _syntax(self, f: str) -> list[dict] | None:
        """The items the parser reads in target file f; None when it cannot read it (no parser, a file of another
        language, no such file: then nobody knows)."""
        if f not in self._parsed:
            lang, p = self.parser(), self.ws.target / f
            exts = {e.lower() for e in self.ws.profile.target.exts or ()} | set(lang.by_ext if lang else ())
            if lang is None or exts and p.suffix.lower() not in exts or not p.is_file():
                self._parsed[f] = None              # no file yet: nothing to read (defines() says no itself)
            else:
                facts = syntax.read_file(lang, p, f)
                self._parsed[f] = [{**it, "file": f} for it in facts.items] if facts.read else None
        return self._parsed[f]

    def file_items(self, f: str) -> list[dict] | None:
        """Every item of target file f (the tool's, else the parser's); None when neither reads it."""
        if self.covered(f):
            return self._by_file.get(f, [])
        got = self._syntax(f)
        if got is not None and self.tool:
            self.syntax_files.add(f)
        return got

    def items(self, f: str, target: str, kind: str | None = None) -> list[dict] | None:
        """The items of file f the plan's `target` names (a qualifier keeps those of that parent, when there are
        any); None when nothing reads f (the caller takes the name as there)."""
        qual, name = split(target)
        if not self.covered(f):
            rows = self.file_items(f)
            if rows is None:
                return None
            hits = [it for it in rows if it["name"] == name and (kind is None or it["kind"] == kind)]
            return [it for it in hits if it["parent"] == qual] or hits if qual else hits

        def named(g):
            return [it for it in self._by_file.get(g, []) if it["name"] == name and (kind is None or it["kind"] == kind)
                    and not it.get("child")]
        hits = named(f) + [it for it in self._by_file.get(f, []) if it.get("child") and it["name"] == name
                           and kind in (None, "module")]
        if not hits and (below := self.below(f)) and self.names(f, name):
            hits = [it for g in sorted(below) for it in named(g)]      # a module of f defines it, f names it
        if qual and (own := [it for it in hits if it["parent"] == qual]):
            hits = own
        return hits

    def below(self, f: str) -> set[str]:
        """The files of the modules f declares (`mod x;`), at any depth (the tool's table)."""
        if not self.covered(f):
            return set()
        out, todo = set(), [f]
        while todo:
            for k in self._kids.get(todo.pop(), ()):
                if k not in out and k != f:
                    out.add(k)
                    todo.append(k)
        return out

    def names(self, f: str, name: str) -> bool:
        """f's code (comments and string text left out) holds `name` as a word: a re-export (`pub(crate) use
        m::{name}`), which rustdoc's JSON lists only when it is `pub`."""
        try:
            code = lexical.strip((self.ws.target / f).read_text(errors="replace"), self.ws.profile.target)
        except OSError:
            return False
        return evidence.word(name).search(code) is not None

    def _text(self, f: str, line: int, col: int, end_line: int, end_col: int) -> str:
        p = self.ws.target / f
        try:
            lines = p.read_text(errors="replace").splitlines(keepends=True)
        except OSError:
            return ""
        a, b = line - 1, end_line - 1
        if a < 0 or a >= len(lines):
            return ""
        part = lines[a:b + 1]
        if not part:
            return ""
        if len(part) == 1:
            part = [part[0][col - 1:end_col - 1]]
        else:
            part[0] = part[0][col - 1:]
            part[-1] = part[-1][:end_col - 1]
        return lexical.strip("".join(part), self.ws.profile.target)

    def code(self, it: dict) -> str:
        """The item's exact text, comments and string text left out."""
        return self._text(it["file"], it["line"], it["col"], it["end_line"], it["end_col"])

    def _body_of(self, it: dict) -> list | None:
        """Where an item's body is: the parser's, for an item of the tool's table (the parser's item of that name
        that starts on its line)."""
        if it.get("body"):
            return it["body"]
        rows = self._syntax(it["file"]) or []
        same = [r for r in rows if r["name"] == it["name"] and r.get("body") and r["line"] <= it["line"] <= r["end_line"]]
        return min(same, key=lambda r: r["end_line"] - r["line"])["body"] if same else None

    def body(self, it: dict) -> tuple[int, bool | None]:
        """(code lines, empty) of an item: the lines that hold code, and whether its body holds nothing but its
        braces (None: no body the parser finds: a declaration with no body, a macro's call, no parser)."""
        n = sum(1 for line in self.code(it).splitlines() if line.strip())
        b = self._body_of(it)
        if not b:
            return n, None
        inner = self._text(it["file"], *b).strip()
        if inner[:1] == "{" and inner[-1:] == "}":
            inner = inner[1:-1]
        return n, not inner.strip()


def file_items(ws, f: str) -> dict:
    """`tak symbols <file>`: what tak sees in a target file."""
    d = Defs(ws)
    rows = d.file_items(f)
    if rows is None:
        return {"by": "", "why": "no symbols tool reads it and no parser for its language here", "items": []}
    by = "symbols" if d.covered(f) else "syntax"
    return {"by": by, "items": [{k: it[k] for k in ("name", "kind", "parent", "line", "end_line")}
                                for it in sorted(rows, key=lambda x: (x["line"], x["col"]))]}


def defines(ws: Workspace, f: str, name: str, defs=None) -> bool:
    """Target file f defines an item called `name` (`A::fmt`: the `fmt` of A when the reader knows parents): the
    target's symbols tool for a file it read, else the parser (Defs). True when nothing reads
    f (no parser here, a file in another language): nobody can tell it is missing."""
    defs = defs or Defs(ws)
    if not (ws.target / f).is_file():
        return False
    hits = defs.items(f, name)
    return True if hits is None else bool(hits)


def def_reader(ws: Workspace) -> bool:
    """The target has a way to read where a name is defined (its symbols tool or the parser): without one,
    `defines` says yes to every name, so the review and the tests' maps cannot tell a missing one (REPORT.md says
    so)."""
    t = ws.profile.target
    return bool((t.symbols or {}).get("cmd")) or Defs(ws).parser() is not None
