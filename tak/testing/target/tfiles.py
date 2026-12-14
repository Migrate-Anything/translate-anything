"""Which files of the target repo are the product: tak's own answer, not the answer of the repo's .gitignore.

The target (`<out>/target/`) is a git repo, and tak asks git for its files: to commit a test round, to see what a
measure left behind, to choose what is delivered, to check what an agent changed. git answers by the repo's
.gitignore, and that file is a file of the code: tak writes it once at init (the target profile's `gitignore` lines),
then the integration unit owns it and its agent writes it again as it likes. In 28 saved runs, the agent added lines
in 11 (`.venv/`, `*.class`, a publish folder: right, and useful), dropped the profile's line in 2 (the build
folder, with tak's own symbols tool in it, was committed and delivered), and hid two files of a measure with a line
of its own and `git rm --cached`.

So a path of the target is one of three:

  tak's own (never the product)  the profile's `gitignore` lines (a hint: none with hints off, none for a target the
                                 kit has no profile for), the build folder `out_dir` (the frozen recipe's, else the
                                 profile's: there with hints off too), and the folder tak's own tool is built in
                                 (tak/testing/target/symbols.py out_dir): the fixed lines. And two kinds tak learns from
                                 the target itself, since the fixed lines are for one build folder, at the root, of
                                 the target language (in 97 saved runs, 788 files of build output elsewhere were
                                 committed and delivered):
                                 - a folder its tool tagged as a cache, anywhere below the root (a file CACHEDIR.TAG
                                   with the convention's signature: the build folder of a package inside the target).
                                   A fact on the disk: there with hints off, for any language. It lives as long as
                                   the tag does.
                                 - the ignore lines of the run's source languages (their target profiles': a hint),
                                   said for each folder where the books hold code of that language (the layer of a
                                   mixed build, a shim: an interpreter's cache, a compiler's object folder beside
                                   it), never for the root (`_source_lines`).
                                 `excludes`: gitignore lines, matched by git alone.
  held (on tak's books)          a file a unit of the plan owns (its integration files and `tak own` too), a file of
                                 a measure (a difftest driver, an acceptance snippet), a translated test a test unit
                                 registered, a file the materials step copies or rewrites, code kept as it was.
                                 `held`. It is listed, committed and checked whatever the .gitignore or git's index
                                 says, and the books win over tak's own lines (a unit that owns a file under the
                                 build folder owns a file of the product). A folder on the books (a measure's) only
                                 keeps what git lists under it from being tak's own: it brings in no ignored file,
                                 and a cache folder a tool tagged inside it stays tak's own (`_kept`). A file the
                                 agent of a fix loop moved after its book named it is held under the path it has
                                 now (tak/run/moved.py reads the move in this repo's history): without it, files
                                 a fix loop moved to another package are all called "on no book".
  the rest                       the repo's .gitignore decides, as git reads it: a file no line of it names is
                                 committed and delivered. Many such files are right (a build tool's lock file, a
                                 header a unit wrote and did not list), some are what a command an agent ran in the
                                 target left behind (`2>err.txt`), and no rule tells the two apart: in 95 saved runs,
                                 33 had real code on no book, 11 had such leftovers, and none of 13 leftovers could be
                                 put on one unit (several were at work when it was made). So tak stops none of them:
                                 `unheld` names them, for the people who read the report and for the one agent that
                                 works alone on what is delivered (tak/testing/deliver/place.py).

`sync` keeps tak's lines in the repo's .git/info/exclude, which `git add -A`, `git status`, `git clean` and a
profile's own `git ls-files --exclude-standard` (a packages reader) obey: a repo whose .gitignore still has the lines
runs the very same commands as before. A .gitignore is read before info/exclude, so a `!line` of the agent's opens a
folder again: `snapshot` takes such files out of the index, `status` drops them, by the same lines given on git's
command line (tak/core/git.py `matching`).

The learned lines are found in what git lists anyway: a tag is a path of `status` or of `listed` (once its folder is
a line git lists it no more, so the line must be kept), and the source folders are read off the books where
`listed` and `snapshot` read them. They are kept in that same .git/info/exclude, each kind under a heading, and
nowhere else (`_stored`, `_known`): `excludes` and `status` read them from there with no walk of the target and no
book read, and a target with nothing to learn has the file it always had. `unheld` and `has_product` learn in memory.

`has_product` answers "does this folder hold a file of the product" for a command that only reads (how `tak own`,
`tak who` and `tak own` read a path that starts with the target folder's own name: tak/cli/who.py rel).

Every function takes any workspace of the run and works on the one target repo (a module of a split repo has the top
workspace's).

Not covered: a file nobody holds that an agent left outside the build folder (an output file of a command it ran
there) is still committed, and delivered unless the deliverer deletes it (a run with no delivery contract has no
deliverer: REPORT.md names the files, nobody deletes them); build output in a folder no line of tak's names is on
no book either, and is named with them: the build folder an agent chose for a measure's program and a lone binary
at the root (seen in some runs), a tool that writes no tag
(.NET, javac) when its language is not a source language of the run, a tag at the root (a line for it would take
the whole repo), a source language with no target profile; a real file on no book under a source line (`/F/build`)
is left out, with a word of the warnings only if git tracked it; source code held as a folder only gives no source
line; the watchdog (tak/driver/watch.py) still reads a write in a learned folder as movement; a
profile's packages reader lists by git itself (tak's lines hold there, a manifest hidden by a line and `git rm --cached` is not
seen); the folder of a generator's or a native group's crate is on no book file by file; the delivered repo's own
commits follow the .gitignore copied from the target; a recipe that names a folder of real code as `out_dir` (the
held files stay, the others go); a `!line` still makes `git add -A` hash the build folder's files once before they
are taken out (disk, not a wrong result).

`snapshot` writes two lines of the run's warnings (tak/run/trust.py), for people: `target.held_ignored` (an ignore
rule over a held file) and `target.build_output_tracked` (build output that git tracked).
"""

from __future__ import annotations

import fnmatch
import os
import stat
from dataclasses import dataclass, replace
from pathlib import Path, PurePosixPath

from tak.core import git, paths
from tak.core.util import TakError, read_json, write_json
from tak.profiles import pairs
from tak.run import moved, trust
from tak.run.modulesjson import modules
from tak.source import materials, moduletree
from tak.testing.translated import testunits
from tak.units import plan as uplan


def repo(ws) -> Path:
    return ws.top.target


def _inside(p: str) -> str:
    """A path from the target's root in one spelling (no `./`, no `a/../`); "" for one that names nothing inside the
    target: empty, `.`, absolute, climbing out with `..`, or holding a line break or a NUL. No line of an ignore file
    can hold the first and no argument of a git command the second, so no path tak hands to git may hold either."""
    p = p.strip()
    if not p or "\n" in p or "\0" in p:
        return ""
    q = PurePosixPath(os.path.normpath(p))
    return "" if q.is_absolute() or ".." in q.parts or str(q) in ("", ".") else str(q)


def _folder(d: str) -> str:
    """A folder of the target as a profile or a recipe names it, from the target's root; "" for a name that is no
    folder inside it (_inside): such a name gives no line, not a line that takes all."""
    return _inside(str(d or ""))


def _line(folder: str) -> str:
    """The gitignore line of one folder at the repo's root (a `*`, `?`, `[` of its name is that character)."""
    return "/" + "".join("\\" + c if c in "\\*?[" else c for c in folder)


# The Cache Directory Tagging convention: a tool that makes a folder only to hold what it can make again writes this
# file in it, and the file starts with these bytes. Such a folder is the tool's own word that nothing in it is the
# product, in any language and with no name of a tool or a folder here.
TAG = "CACHEDIR.TAG"
SIGNED = b"Signature: 8a477f597d28d172789f06886806bc55"
# the heading of the lines tak learned from the target, in its .git/info/exclude (a comment line to git)
H_CACHES = "# tak: folders a tool tagged as its cache (a signed CACHEDIR.TAG in each)"
H_SOURCE = "# tak: the source language's ignore lines, under the folders that hold its code"
HEADS = (H_CACHES, H_SOURCE)


@dataclass(frozen=True)
class Lines:
    """tak's lines for one target repo."""
    fixed: tuple = ()                   # what the profile and the recipe say (`_fixed`)
    caches: tuple = ()                  # the folders a tool tagged as its cache, the top-most ones, sorted
    source: tuple = ()                  # the source languages' lines, each said for a folder of the target

    def _learned(self) -> tuple[list[str], list[str]]:
        cs = [ln for c in self.caches if (ln := _line(c)) not in self.fixed]
        return cs, [ln for ln in dict.fromkeys(self.source) if ln not in self.fixed and ln not in cs]

    @property
    def pats(self) -> list[str]:
        """The lines as git takes them on a command line (`-x`)."""
        cs, src = self._learned()
        return list(dict.fromkeys([*self.fixed, *cs, *src]))

    @property
    def text(self) -> list[str]:
        """The lines of the repo's .git/info/exclude: with nothing learned, the fixed lines and no more."""
        cs, src = self._learned()
        return [*self.fixed, *([H_CACHES, *cs] if cs else []), *([H_SOURCE, *src] if src else [])]

    def cached(self, p: str) -> bool:
        """This path is in a folder a tool tagged as its cache."""
        return any(p.startswith(c + "/") for c in self.caches)


def _fixed(ws) -> list[str]:
    """The lines the target's profile and the recipe give. The top workspace's reading of the target's profile: one
    repo has one set of lines, whatever module asks."""
    # not at the top: tak.testing.target.symbols imports this file
    from tak.testing.target import symbols
    ws = ws.top
    prof = ws.profile.target
    out = [s for g in prof.gitignore if (s := str(g).strip()) and not s.startswith(("#", "!"))]
    build = _folder(prof.out_dir)
    if build:
        out.append(_line(build))
    try:
        tool = _folder(os.path.relpath(symbols.out_dir(ws), ws.target))
    except ValueError:
        tool = ""
    if tool and not (build and paths.under(tool, build)):
        out.append(_line(tool))
    return list(dict.fromkeys(out))


def _unline(line: str) -> str:
    """The folder a line of `_line` names; "" for any other line."""
    if not line.startswith("/"):
        return ""
    out, i = [], 1
    while i < len(line):
        c = line[i]
        if c == "\\" and i + 1 < len(line):
            out.append(line[i + 1])
            i += 2
            continue
        if c in "\\*?[":
            return ""
        out.append(c)
        i += 1
    f = "".join(out)
    return f if f and _folder(f) == f else ""


def _top(folders) -> tuple:
    """The top-most of these folders, sorted: one inside another is left out."""
    fs = sorted(set(folders))
    return tuple(f for f in fs if not any(f.startswith(g + "/") for g in fs if g != f))


def _tagged(r: Path, folder: str) -> bool:
    """A tool tagged this folder of the target as its cache: it holds a plain file `TAG` that starts with `SIGNED`.
    Never the target's root (a line for it would take the whole repo), nor a folder name a line cannot say."""
    if not folder or _folder(folder) != folder:
        return False
    f = r / folder / TAG
    try:
        if (r / folder).is_symlink() or not stat.S_ISREG(os.lstat(f).st_mode):
            return False
        with open(f, "rb") as fh:
            return fh.read(len(SIGNED)) == SIGNED
    except OSError:
        return False


def _caches(r: Path, paths, have=()) -> tuple:
    """The tagged folders: `have`, and the folder of each of these paths that is a signed `TAG` (paths as git lists
    them, from the target's root). Only a path with that name costs a look at the disk."""
    found, end = set(have), "/" + TAG
    for p in paths:
        if p.endswith(end) and (d := p[:-len(end)]) not in found and _tagged(r, d):
            found.add(d)
    return _top(found)


def _stored(r: Path) -> dict[str, list[str]]:
    """The lines tak learned from the target and kept in its .git/info/exclude, by the heading they stand under.
    That file is the only place they are kept: git reads the very lines tak knows, a copy of the workspace takes
    them along, and a file that was lost or written by another command at the same time costs nothing (the next
    listing shows the tag again)."""
    out: dict[str, list[str]] = {h: [] for h in HEADS}
    try:
        text = (r / ".git" / "info" / "exclude").read_text()
    except (OSError, ValueError):
        return out
    at = None
    for ln in text.splitlines():
        if ln in out:
            at = out[ln]
        elif at is not None and ln.strip() and not ln.startswith("#"):
            at.append(ln)
    return out


def _known(ws) -> Lines:
    """tak's lines as they can be told without listing the target or reading the books: the fixed ones, the
    folders learned before that still hold their tag (a folder whose tag is gone is the product's again), and the
    source languages' lines as the last reading of the books left them. It writes nothing."""
    r = repo(ws)
    kept = _stored(r)
    return Lines(tuple(_fixed(ws)), _top(f for ln in kept[H_CACHES] if (f := _unline(ln)) and _tagged(r, f)),
                 tuple(ln for ln in kept[H_SOURCE] if ln.startswith("/")))


def _anchor(line: str, folder: str) -> str:
    """A gitignore line written for the root of a project, as the line that says the same for a project in this
    folder of the target: a line tied to the root (`/build`, `vendor/bundle`) is tied to the folder, a line for
    any depth (`__pycache__/`, `*.pyc`, `**/*.bk`) is for any depth under the folder. "" for a line that is none
    (a comment, a `!line`) or that would take the whole folder (`*`)."""
    line = line.strip()
    if not line or line.startswith(("#", "!")):
        return ""
    end = "/" if line.endswith("/") else ""
    core = line[:-1] if end else line
    if not core.strip("*/"):
        return ""
    at = _line(folder)
    if core.startswith("/"):
        return at + core + end
    return f"{at}/{core}{end}" if core.startswith("**/") or "/" in core else f"{at}/**/{core}{end}"


def _source_lines(ws, h: Held) -> tuple:
    """The ignore lines of the run's source languages, each said for the folders of the target where the books
    hold code of that language (a mixed build's layer in the old language, a shim, a bridge): what that language's
    own tools leave beside its code there (an interpreter's cache, a compiler's object folder) is not the product.

    The lines are the ones the kit's target profile of that language gives (a hint: none with hints off, none for
    a language the kit cannot migrate to). A folder is one that holds a held file with an ending of that language
    which is not an ending of the target's too, or a manifest of that language which is not the target language's
    too; of such folders the top-most ones, and never the root: the root of the target is a project of the target
    language, whose lines are the target profile's (a source line there could name a real folder of the product:
    one language's `bin/` or `/vendor` is another's code)."""
    top = ws.top
    prof = top.profile
    tgt = prof.target
    # the run's own languages, then every language the analysis found in a module of the code: a module's own
    # profile is not loaded for this (that reads its whole configuration, at every listing)
    facts = {s.lang: (list(s.exts), list(s.manifests)) for s in prof.sides}
    found = {lang for m in modules(top).get("modules") or [] if isinstance(m, dict)
             for lang in m.get("langs") or [] if isinstance(lang, str)}
    out: list[str] = []
    theirs = None
    for lang in dict.fromkeys([*facts, *sorted(found)]):
        lines = pairs.target_gitignore(lang) if lang != tgt.lang else []
        if not lines:
            continue
        if theirs is None:
            theirs = set(pairs.lang_facts(tgt.lang, top.drafts)[1])
        its_exts, its_mans = facts.get(lang) or pairs.lang_facts(lang, top.drafts)
        exts = tuple(e for e in its_exts if e and e not in tgt.exts)
        mans = [PurePosixPath(m).parts for m in its_mans if m and m not in theirs and "**" not in m]
        folders = set()
        for f in h.files:
            p = PurePosixPath(f).parts
            if exts and f.endswith(exts):
                folders.add("/".join(p[:-1]))
            for m in mans:
                if len(p) >= len(m) and all(fnmatch.fnmatchcase(a, b) for a, b in zip(p[-len(m):], m)):
                    folders.add("/".join(p[:-len(m)]))
        out += [a for d in _top(folders - {""}) for ln in lines if (a := _anchor(ln, d))]
    return tuple(dict.fromkeys(out))


def _lines(ws, h: Held) -> Lines:
    """`_known`, with the source languages' lines as the books say them now; the ones kept before when a book
    could not be read (the folders it holds would lose their lines). It writes nothing."""
    lines = _known(ws)
    return lines if h.unread else replace(lines, source=_source_lines(ws, h))


def _kept(h: Held, lines: Lines, p: str) -> bool:
    """The books win for this path over tak's lines: a held file always; a file under a held folder too, but not
    one in a cache folder that is that held folder or is inside it (the build of a measure's own program is not
    the measure's code). A tag above the held folder changes nothing for it."""
    if p in h.files:
        return True
    return any(p.startswith(d) and not any((c + "/").startswith(d) and p.startswith(c + "/") for c in lines.caches)
               for d in h.dirs)


def excludes(ws) -> list[str]:
    """The gitignore lines of what is never the product in this run's target (module docstring)."""
    return _known(ws).pats


def sync(ws, lines: Lines | None = None) -> list[str]:
    """tak's lines (these, else the known ones) are in the target repo's .git/info/exclude; returns them as git
    takes them on a command line."""
    lines = lines or _known(ws)
    git.set_excludes(repo(ws), lines.text)
    return lines.pats


# ---------------------------------------------------------------- the books
@dataclass(frozen=True)
class Held:
    files: frozenset = frozenset()      # paths from the target's root
    dirs: tuple = ()                    # folders, each ending in `/`
    plan: bool = False                  # a workspace of the run has a plan: its units own files
    unread: tuple = ()                  # the books that could not be read (each holds nothing here)

    def has(self, p: str) -> bool:
        return p in self.files or any(p.startswith(d) for d in self.dirs)


def spaces(ws) -> list:
    """The workspaces whose books name files of this target: the top one, each done module's, and this one when it
    is a module at work (its units own files before it is done)."""
    top = ws.top
    out = [top, *top.done_spaces()]
    return out + [ws] if ws.module and ws.module not in top.modules_done else out


def _rel(f) -> str:
    """A path of the books, from the target's root; "" for one that is not inside it (_inside), and for one in the
    repo's own `.git` (a book must never make tak add git's files)."""
    r = _inside(f) if isinstance(f, str) else ""
    return "" if r.split("/")[0] == ".git" else r


def held(ws) -> Held:
    """The files of the target that are on tak's books (module docstring). A book that cannot be read holds nothing:
    its files are then the .gitignore's to decide, as every file was before."""
    # not at the top: tak.testing.deliver (its part place) imports this file
    from tak.testing import deliver
    top, sp = ws.top, spaces(ws)
    unread: list[str] = []

    def book(name: str, read) -> set:
        try:
            return set(read())
        except Exception:  # noqa: BLE001
            unread.append(name)
            return set()
    names: set = set(top.state.get("target_code_kept") or [])
    plan = False
    for w in sp:
        own = book("plan", lambda w=w: uplan.file_owners(w) or {})
        plan = plan or bool(own)
        names |= own
        names |= book("tests", lambda w=w: testunits.registered_files(w))
    # the materials' book is read once its two files are there (asked before, its inventory would be made here, of a
    # source that may still change: reading the books writes nothing)
    if materials.plan_path(top).exists() and (materials.mdir(top) / "inventory.json").exists():
        names |= book("materials",
                      lambda: [r["target"] for r in materials.resolved(top) if r["verdict"] in ("copy", "rewrite")])
    # a file that was moved after its book named it is held under the path it has now too (tak/run/moved.py; the
    # plans' and the test units' readers give it so themselves). Not a measure's file: one that moved while the
    # measure still names the old path stays on no book, and is named, rather than delivered as the product's.
    if moved.on(top) and moved.table(top):
        names |= set(moved.follow(top, sorted(n for n in names if isinstance(n, str))))
    names |= book("measures", lambda: deliver.place.measure_files(ws, sp))
    files, dirs = set(), set()
    for n in names:
        if r := _rel(n):
            (dirs if isinstance(n, str) and n.strip().endswith("/") else files).add(r)
    return Held(frozenset(files), tuple(sorted(d + "/" for d in dirs)), plan, tuple(dict.fromkeys(unread)))


def moved_files(ws) -> list[dict]:
    """The files that were moved after a plan, the owners book, a test unit or the list of kept code named them,
    as the readers of those books follow them (tak/run/moved.py), for a person who reads the report: [{from, to,
    by, score, what}], by the old path. `by`, `score`: the evidence of the move; `what`: whose file it is in a few
    words. A path another entry writes itself is no move here (what is written wins)."""
    top = ws.top
    written: dict[str, tuple] = {}              # a book's path -> (the workspace whose book it is, whose file)
    for f in top.state.get("target_code_kept") or []:
        if isinstance(f, str):
            written.setdefault(f, (top, "code kept as it was"))
    for w in spaces(ws):
        try:
            if (w.source_docs / "module_tree.json").exists():
                for f, uid in uplan.ownership(w, moduletree.tree(w), strict=False, follow=False)[0].items():
                    written.setdefault(f, (w, f"unit `{uid}`"))
            for f, tid in testunits.registered_written(w).items():
                written.setdefault(f, (w, f"a translated test of `{tid}`"))
        except Exception:  # noqa: BLE001, S112
            continue                            # a book that cannot be read names no moved file
    out, seen = [], set()
    for f, (w, what) in sorted(written.items(), key=lambda x: str(x[0])):
        for row in moved.followed(w, [f]):
            if row["to"] not in written and (row["from"], row["to"]) not in seen:
                seen.add((row["from"], row["to"]))
                out.append({**{k: row[k] for k in ("from", "to", "by", "score")}, "what": what})
    return out


# ---------------------------------------------------------------- the target as tak reads it
def status(ws) -> dict[str, str]:
    """tak/core/git.py `status` of the target, without what is tak's own (a build's output is no file a measure left
    behind, whatever the repo's .gitignore says). The books are read only when a path is tak's own by its lines."""
    r = repo(ws)
    lines = _known(ws)
    sync(ws, lines)
    st = git.status(r)
    if not st:
        return st
    if (found := _caches(r, st, lines.caches)) != lines.caches:     # git listed a tag: its folder is a line from now on
        lines = replace(lines, caches=found)
        sync(ws, lines)
    pats = lines.pats
    if not pats:
        return st
    own = git.matching(r, pats, paths=list(st))
    if not own:
        return st
    h = held(ws)
    return {p: c for p, c in st.items() if p not in own or _kept(h, lines, p)}


def listed(ws, strict: bool = False) -> list[str]:
    """The target's files as tak reads them, sorted: what git lists (tracked or new, by the repo's ignore rules),
    without what is tak's own, with every held file that is there. `strict`: TakError when git cannot list."""
    r = repo(ws)
    if strict and not (r / ".git").exists():
        raise TakError(f"the target {r} is not a git repo")
    h = held(ws)
    lines = _lines(ws, h)
    sync(ws, lines)
    out, found = _listing(ws, lines, strict, h=h)
    if found != lines:
        sync(ws, found)
    return sorted(out)


def _listing(ws, lines: Lines, strict: bool = False, under: str | None = None,
             h: Held | None = None) -> tuple[set[str], Lines]:
    """`listed` by these lines of tak's own, and the lines with the cache folders this listing showed (a tag git
    listed; for `under`, a tag in that folder or above it); `under`: only what is in this folder of the target. It
    writes nothing."""
    r = repo(ws)
    h = h or held(ws)
    paths = [under] if under else None
    got = git.files(r, lines.pats, strict=strict, paths=paths)
    up = [f"{a}/{TAG}" for a in (under, *map(str, PurePosixPath(under).parents)) if a != "."] if under else []
    if (found := _caches(r, [*got, *up], lines.caches)) != lines.caches:
        lines = replace(lines, caches=found)
    out = {f for f in got if not lines.cached(f)} if lines.caches else set(got)
    if h.dirs and lines.pats:           # under a held folder a file git lists is not tak's own
        out |= {f for f in git.files(r, strict=strict, paths=paths)
                if any(f.startswith(d) for d in h.dirs) and _kept(h, lines, f)}
    out |= {f for f in h.files if f not in out and (not under or f.startswith(under + "/"))
            and ((r / f).is_file() or (r / f).is_symlink())}
    return out, lines


def unheld(ws, files=None) -> list[str]:
    """The target's files that are on no book of tak's (module docstring, "the rest"), the ones nearest the root
    first; of `files` when given (paths from the target's root), else of every file `listed` would name. It writes
    nothing (no `sync`): a brief and a report ask.
    Left out: the root .gitignore (tak writes it at init), and the build tool's lock file by the name the target's
    profile gives it, at any depth (a hint: with none, a lock file is named with the others).
    [] when "on no book" would mean nothing, since an agent is told it may delete such a file: the target is no git
    repo, no workspace of the run has a plan yet (no unit owns a file), or a book could not be read (the files it
    holds would read as nobody's)."""
    r = repo(ws)
    if not (r / ".git").exists():
        return []
    h = held(ws)
    if not h.plan or h.unread:
        return []
    lock = PurePosixPath(ws.top.profile.target.lockfile or "").name
    fs = _listing(ws, _lines(ws, h), h=h)[0] if files is None else files
    out = {f for f in fs if not h.has(f) and f != ".gitignore" and not (lock and PurePosixPath(f).name == lock)}
    return sorted(out, key=lambda f: (f.count("/"), f))


def has_product(ws, folder: str) -> bool:
    """A folder of the target holds a file of the product (a file `listed` would name): asked by a command that
    reads only, so tak's lines are given to git and not written to the repo (no `sync`). A folder that is not there
    holds none; a build folder holds none, however full it is; a file on tak's books counts when it is there (an
    entry of the books that names no file makes no folder a folder of the product). A target that is no git repo:
    nothing can tell build output from code, so a folder that is there is taken as the product's."""
    r = repo(ws)
    d = _folder(folder)
    if not d or not (r / d).is_dir():
        return False
    if not (r / ".git").exists():
        return True
    h = held(ws)
    return bool(_listing(ws, _lines(ws, h), under=d, h=h)[0])


def snapshot(ws, message: str, tag: str | None = None) -> str:
    """The target committed (and tagged): every file but what is tak's own and what the repo's .gitignore leaves
    out, and every held file. A file of tak's own that git tracks (an earlier commit took it, a `!line` let it in)
    is tracked no more; it stays on the disk. A held file an ignore rule hides, or that was taken out of git's index
    (`git rm --cached`), is committed all the same."""
    r = repo(ws)
    git.ensure_repo(r)
    h = held(ws)
    lines = _lines(ws, h)
    # the tags are asked for before `git add -A` reads the files (a cache folder can hold thousands), and in git's
    # index too: an earlier commit may have taken a cache folder with its tag
    lines = replace(lines, caches=_caches(r, git.named(r, TAG), lines.caches))
    with git.writing(r):                 # one opening of a locked history for the whole commit
        pats = sync(ws, lines)
        git.git(r, "add", "-A")
        out = sorted(p for p in git.matching(r, pats, cached_only=True) if not _kept(h, lines, p))
        git.untrack(r, out)
        git.force_add(r, h.files)
        _say(ws, pats, h, out)
        sha = git.commit_staged(r, message, tag)
    renote(ws)                           # a commit of tak's own, made while agents work, is no agent's
    return sha


def _say(ws, pats: list[str], h: Held, untracked: list[str]) -> None:
    """Two lines of the run's warnings, for the people who read the report (nothing is stopped, nothing sent back):
    an ignore rule of the target over a held file (tak reads the file all the same; the rule is still in the
    .gitignore that is delivered), and build output git tracked that tak took out of its index."""
    r = repo(ws)
    phase = ws.state.get("phase") or "target"
    hid = {f: w for f, w in git.ignored_by(r, [f for f in h.files if (r / f).is_file()]).items()
           if w[2] not in pats}             # one of tak's own lines over a held file is no agent's: the books win
    if hid:
        some = "; ".join(f"`{f}` ({src} line {n}: `{pat}`)" for f, (src, n, pat) in sorted(hid.items())[:5])
        trust.record(ws, phase, "target:ignored",
                     f"an ignore rule of the target hides {len(hid)} file(s) that are on tak's books (a unit owns "
                     f"them, or a measure or a test reads them): {some}",
                     next="tak lists, commits and checks them all the same; the rule is still in the target's "
                          ".gitignore", kind="target.held_ignored")
    if untracked:
        trust.record(ws, phase, "target:build_output",
                     f"git tracked {len(untracked)} file(s) of the target's build folders (its .gitignore has no "
                     f"line for them, or opens them with a `!line`): {', '.join(f'`{f}`' for f in untracked[:5])}",
                     next="tak took them out of git's index (they stay on the disk) and out of what is delivered",
                     kind="target.build_output_tracked")


def renote(ws) -> None:
    """One of tak's own commands moved the target's history while a dispatch is open (the agent that owns a fix loop
    measures a round itself: `tak check run <n>` commits and tags the code it measures, `snapshot`): the refs each
    open dispatch noted (tak/driver/frozen.py: .tak/guard/<label>/index.json) become the ones of now, so the check
    after does not take tak's commit for an agent's, put the refs back and fail the unit. Refs an agent moved before
    that commit are taken with it: the lock on the history (tak/core/git.py) is what holds those."""
    top = ws.top
    for p in (top.tak / "guard").glob("*/index.json"):
        idx = read_json(p, default=None)
        if isinstance(idx, dict) and idx.get("git"):
            idx["git"] = git.refs(top.target)
            write_json(p, idx)
