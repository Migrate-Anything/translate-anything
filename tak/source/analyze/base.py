"""The analysis's shared readers: its constants and file paths, each file's language, the roles and test strategies the
analyst gave (roles.json, tests.json), vendored code, libraries, options, generators, and the sizes and modules
(modules.json) the rest reads. What the old build did against the roles is tak/source/analyze/oldbuild.py."""

from __future__ import annotations

import posixpath
import re
from collections import defaultdict
from pathlib import Path

import tomllib

from tak.core.paths import covers, glob_disk, glob_path, lookup, parent, under_any
from tak.core.util import TakError, answer_list, mtime, read_json
from tak.profiles import folder
from tak.profiles.pairs import syntax_table
from tak.run import modulesjson
from tak.run.ws import Workspace
from tak.source.repo import repo_files
from tak.source.tree import ROOT

PHASE = UID = "analyze"
ROLES = {
    "migrate": "code to move to the target language",
    "target": "already in the target language: `keep` (used as is) or `rewrite`",
    "boundary": "code of the project that stays in its language and runs next to the target code (hand-written "
                "asm, code in a generator's language the bridge cannot translate, like DynASM's .dasc): built as it "
                "is, in a native group",
    "interface": "input files of a code generator with no code of the old language inside (WebIDL, .proto, "
                 ".stub.php): kept; the generator is rewritten in the target first",
    "generated": "made by a generator (at build time, or checked in): dropped, made again by the target build",
    "unbuilt": "code the old build does not compile on this machine (another OS or CPU, a feature off by default): "
               "not migrated, listed in the report",
    "build": "build and tool scripts (rewritten for the target build or dropped, in the materials step)",
    "test": "test code, any language: see tests.json",
    "vendored": "another project's code copied into the tree: stays in its language, built next to the target in "
                "a native group (by default), or replaced by a package when libraries.json names it (\"vendored\"); "
                "`migrate` translates it",
    "material": "README, docs, images, licence, examples data (the materials step)",
}
STRATEGIES = {
    "keep": "drives the code from outside through a stable interface: run as is against the new build",
    "translate": "tests internals: translated to the target's tests",
    "both": "outside-interface suite also cheap to translate: kept for checking and translated",
    "drop": "tests of code that is dropped (generated, a platform not built)",
}
# Why a suite that reaches the code from outside is kept, in any pair of languages: said to the
# analyst (protocol, also with hints off) and to the suite reviewer (tak/source/analyze/suitereview.py)
KEEP_PRINCIPLE = (
    "A suite that drives the code through an interface (functions a library exports, a module or package it "
    "imports, a command line, files, a network port) can be kept, whatever the two languages are: after the "
    "analysis an agent (the boundary-designer) builds the layer that lets the old suite call the new code (an "
    "export layer, a binding, a wrapper program), and the target's rules on clean code (none of its forbidden "
    "constructs, no foreign calls, the standard library only) do not apply to that layer's files. \"The target "
    "cannot be called from the old language\" is never a reason. To give such a suite `translate` or `drop`, say in its `reason` which "
    "interface it uses and why no layer can carry it (it reads the old code's private state, calls functions the "
    "old build does not export, tests code that is dropped). That is about most of its tests: a suite that mostly "
    "calls the interface is kept even when some of its tests read private state or import internal helpers; those "
    "tests fail through the layer and are reported, they are no reason to translate the whole suite (give `both` "
    "to also measure them translated); where one test file that does not build stops the whole test build "
    "(a compiled test project), the suite's target build leaves those files out and the rest runs. The classes, types and functions a module gives its users are its "
    "interface too: a test that builds them, checks the type or class of what they return, or replaces one of "
    "their methods with a test double (a stub, a mock, a spy) still calls that interface, since the layer gives "
    "the same names in the old language around the new code; private state is what the old code hides from its "
    "users (fields and functions marked private or internal, read around that mark). A suite is kept for the "
    "answers it checks: one that "
    "checks no answer of the code (it only times it, or prints what changes on every run, like a benchmark) is no "
    "measure to keep: `drop` it and say so.")
CONFIDENCE = ("high", "medium", "low")
ACTIONS = ("keep", "rewrite")
KEPT_STRATEGIES = ("keep", "both")     # run as they are against the target build (tak/testing/kept.py)
SPLIT = "split"                          # the module-splitter's unit
MODULE_ID = re.compile(r"^[a-z][a-z0-9_]*$")


def adir(ws: Workspace) -> Path:
    return ws.top.tak / "analyze"


def facts_path(ws: Workspace) -> Path:
    return adir(ws) / "facts.json"


def tree_path(ws: Workspace) -> Path:
    return adir(ws) / "TREE.md"


def roles_path(ws: Workspace) -> Path:
    return adir(ws) / "roles.json"


def tests_path(ws: Workspace) -> Path:
    return adir(ws) / "tests.json"


def libraries_path(ws: Workspace) -> Path:
    return adir(ws) / "libraries.json"


def split_path(ws: Workspace) -> Path:
    return adir(ws) / "split.json"


def md_path(ws: Workspace) -> Path:
    return adir(ws) / "ANALYSIS.md"


def state(ws: Workspace) -> dict:
    return ws.top.state.setdefault("analyze", {})


# ---------------------------------------------------------------- facts (tak, no agent)
def source_tables(drafts: Path | None = None) -> list[dict]:
    """The [source] table of every profiles/langs/*/lang.toml the kit has (the profiles hold the facts), then the run's
    drafted ones; each with its "lang"."""
    files = sorted((folder.profiles_dir() / "langs").glob("*/lang.toml"))
    files += sorted(drafts.glob("langs/*/lang.toml")) if drafts else []
    out = []
    for f in files:
        if f.parent.name.startswith("_"):
            continue
        try:
            raw = tomllib.loads(f.read_text())
        except tomllib.TOMLDecodeError:
            continue
        src = raw.get("source", {})
        out.append({**src, "lang": src.get("lang", f.parent.name), "syntax": syntax_table(raw, f)})
    return out


def lang_exts(prefer: str = "", drafts: Path | None = None) -> dict[str, str]:
    """Extension -> language, from every profile, and the run's drafted ones. An extension more than one language
    claims (`.h`: c and cpp) goes to `prefer` (the run's source language) when it is one. A generator's input file
    with code of a language in its rules (`.y`: C, its source.embedded) is that language's."""
    out: dict[str, str] = {}
    emb: dict[str, str] = {}
    for src in source_tables(drafts):
        for d, es in ((out, src.get("exts", [])),
                      (emb, [x for em in src.get("embedded") or [] for x in em.get("exts", [])])):
            for e in es:
                if e not in d or src["lang"] == prefer:
                    d[e] = src["lang"]
    return {**emb, **out}


def embedded_specs(prefer: str = "", drafts: Path | None = None) -> dict[str, list[dict]]:
    """Extension -> the code generators whose input files hold code in their rules (every profile's
    source.embedded: {"lang", "tool", "detect"}), the run's language first (`.l`: re2c or flex)."""
    out: dict[str, list[dict]] = defaultdict(list)
    for src in sorted(source_tables(drafts), key=lambda x: x["lang"] != prefer):
        for em in src.get("embedded") or []:
            for e in em.get("exts", []):
                out[e].append({"lang": src["lang"], "tool": str(em.get("tool", "")),
                               "detect": str(em.get("detect", ""))})
    return dict(out)


def ext_lang(f: str, exts: dict[str, str]) -> str:
    suf = Path(f).suffix
    return exts.get(suf) or suf or modulesjson.NO_EXT


def _stem(p: str) -> str:
    """The path without its extension; a path with no file name (`.` of `from . import x`) stays as it is."""
    return str(Path(p).with_suffix("")) if Path(p).name else p


def _dir_at(f: str, depth: int) -> str:
    parts = Path(f).parent.parts
    return "/".join(parts[:depth]) or "."


def build_file_globs(drafts: Path | None = None) -> list[str]:
    """The build and project files of every language (each profile's `build_files`) and of every build system card
    (its `in_repo` names): a glob with no `/` matches a file's name at any depth."""
    globs = [g for x in source_tables(drafts) for g in x.get("build_files") or [] if isinstance(g, str) and g]
    for f in sorted((folder.profiles_dir() / "builds").glob("*/build.toml")):
        try:
            globs += [g for g in tomllib.loads(f.read_text()).get("build", {}).get("in_repo") or [] if isinstance(g, str)]
        except tomllib.TOMLDecodeError:
            continue
    return list(dict.fromkeys(globs))


def write_call_rule(drafts: Path | None = None) -> re.Pattern | None:
    """A call that writes a file, in any language a profile describes (each profile's `write_call`), on bytes."""
    rxs = []
    for x in source_tables(drafts):
        rx = x.get("write_call")
        if isinstance(rx, str) and rx:
            try:
                re.compile(rx)
                rxs.append(rx)
            except re.error:             # a draft's broken regex: verify profile names it
                continue
    return re.compile("|".join(f"(?:{r})" for r in dict.fromkeys(rxs)).encode()) if rxs else None


def embedded_inputs(ws: Workspace) -> dict[str, dict]:
    """The facts' input files of a generator with code in their rules (path -> {"tools", "tool", "evidence"})."""
    return {x["path"]: x for x in read_json(facts_path(ws.top), default={}).get("embedded_inputs", [])}


# ---------------------------------------------------------------- the agent's answer
def _covers(path: str, f: str) -> bool:
    """An entry covers f as covers does, and the root (`""` or `./`) covers every file."""
    return path in ("", "./") or covers(path, f)


def _covering(paths: list[str]):
    """f -> the indexes of the paths that cover it (as _covers), by walking up f's folders in a dict."""
    by: dict[str, list[int]] = defaultdict(list)
    for i, p in enumerate(paths):
        by["" if p == "./" else p].append(i)

    def find(f: str) -> list[int]:
        out = list(by.get(f, [])) + (list(by.get("", [])) if f else [])
        i = len(f)
        while (i := f.rfind("/", 0, i)) > 0:
            out += by.get(f[:i + 1], [])
        return out
    return find


_CACHE: dict[tuple, dict] = {}


def resolved(ws: Workspace) -> dict[str, dict]:
    """Tracked file -> its role entry (the most specific). {} until the analysis is verified."""
    if not ws.top.is_done(PHASE, UID):
        return {}
    rp = roles_path(ws)
    key = (str(rp), mtime(rp), ws.top.receipt_path(PHASE, UID).stat().st_mtime_ns)
    if key not in _CACHE:
        find = lookup(answer_list(rp, "entries") or [])
        _CACHE.clear()
        _CACHE[key] = {f: e for f in repo_files(ws) if (e := find(f))}
    return _CACHE[key]


def answered(ws: Workspace) -> dict[str, dict]:
    """Tracked file -> its role entry in roles.json as it is now, checked or not (a brief to the analyst)."""
    find = lookup(answer_list(roles_path(ws), "entries") or [])
    return {f: e for f in repo_files(ws) if (e := find(f))}


# what the analyst may say of a path it found itself (roles.json "found")
GENERATED, COPIED = "generated", "copied"
FOUND_KINDS = {GENERATED: "made by a tool or a script (a generator, a build step)",
               COPIED: "another project's code copied in (a library, a test framework)"}


def found(ws: Workspace) -> list[dict]:
    """The analyst's own finds (roles.json "found"): the well-formed items, [] before it wrote any."""
    return [x for x in answer_list(roles_path(ws.top), "found") or []
            if isinstance(x.get("path"), str) and x["path"] and x.get("kind") in FOUND_KINDS]


def role_of(ws: Workspace, f: str) -> str | None:
    e = resolved(ws).get(f)
    return e["role"] if e else None


def kept_target_code(ws: Workspace) -> list[str]:
    """Code already in the target language, used as it is (role `target`): `keep`, and `rewrite` too, which the kit
    does not do yet (a line of tak/phases/analyze/gaps.py gaps): the file is kept, never lost."""
    return _with_roles(resolved(ws), ("target",))


def _with_roles(res: dict[str, dict], roles) -> list[str]:
    """The files of `res` (resolved) with one of `roles`, sorted."""
    return sorted(f for f, e in res.items() if e["role"] in roles)


def files_with(ws: Workspace, *roles: str) -> list[str]:
    """Files with these roles; in a module of a split repo, only its own code (`migrate`) and tests (`test`)."""
    res = resolved(ws)
    fs = _with_roles(res, roles)
    if ws.module:
        m = module_entry(ws)
        mine = set(m["paths"]) | set(m.get("tests", []))
        fs = [f for f in fs if res[f]["role"] not in ("migrate", "test") or f in mine]
    return fs


def module_entry(ws: Workspace) -> dict:
    for m in modulesjson.modules(ws).get("modules", []):
        if m["id"] == ws.module:
            return m
    raise TakError(f"no module {ws.module} in {modulesjson.modules_path(ws)}")


def suites(ws: Workspace) -> list[dict]:
    return answer_list(tests_path(ws), "suites") or []


def suite_paths(s: dict) -> list[str]:
    """The files and folders a suite's tests are in: "paths" (suites tak joined), else its "path"."""
    ps = s.get("paths")
    return [str(p) for p in ps] if isinstance(ps, list) and ps else [str(s.get("path", ""))]


def suite_covers(s: dict, f: str) -> bool:
    return any(_covers(p, f) for p in suite_paths(s))


def _suite_finder(ss: list[dict]):
    """f -> the indexes of the suites that cover it (each index once)."""
    idx = [i for i, s in enumerate(ss) for _ in suite_paths(s)]
    find = _covering([p for s in ss for p in suite_paths(s)])
    return lambda f: sorted({idx[k] for k in find(f)})


def _common_dir(paths: list[str]) -> str:
    """The lowest folder holding every path (`./` for the root)."""
    parts = [p.rstrip("/").split("/")[:-1] if not p.endswith("/") else p.rstrip("/").split("/") for p in paths]
    common = []
    for xs in zip(*parts):
        if len(set(xs)) > 1 or xs[0] in ("", "."):
            break
        common.append(xs[0])
    return "/".join(common) + "/" if common else "./"


def join_kept_suites(ss: list[dict]) -> tuple[list[dict], dict[str, int]]:
    """tak's draft (the analyst decides: check.py asks, `tak analyze join-kept` writes it): kept suites that run the
    same way on one build are one suite: one source copy, one build, one harness, not
    one per test folder. Same strategy (keep, both: never mixed), lang, drives, runner (as a set) and "build" (the analyst
    names a build a suite needs of its own); the joined suite's "path" is the lowest folder holding them, "paths"
    its members; when another suite already has that path (it is the suite's id), the group is joined per sub-folder
    of it instead. Other suites keep their place. Returns (suites, {joined path: suites in it})."""
    groups: dict[tuple, list[int]] = defaultdict(list)
    for i, s in enumerate(ss):
        if s.get("strategy") in KEPT_STRATEGIES:
            groups[(s.get("strategy"), str(s.get("lang") or ""), str(s.get("drives") or ""),
                    tuple(sorted(set(s.get("runner") or []))), str(s.get("build") or ""))].append(i)
    many = sorted((g for g in groups.values() if len(g) > 1), key=len, reverse=True)    # the biggest gets its path
    used = {str(s.get("path", "")) for i, s in enumerate(ss) if not any(i in g for g in many)}

    def place(g: list[int]) -> list[tuple[str, list[int]]]:
        if len(g) == 1:
            return [(str(ss[g[0]].get("path", "")), g)]
        cd = _common_dir([p for k in g for p in suite_paths(ss[k])])
        if cd not in used:
            used.add(cd)
            return [(cd, g)]
        depth = 0 if cd == "./" else cd.count("/")
        by: dict[str, list[int]] = defaultdict(list)
        for k in g:                                  # a member's folder (or file) right under cd
            by["/".join(str(ss[k].get("path", "")).split("/")[:depth + 1])].append(k)
        if len(by) == 1:                             # no sub-folder tells them apart: left as they are
            return [(str(ss[k].get("path", "")), [k]) for k in g]
        return [x for sub in by.values() for x in place(sub)]

    at: dict[int, tuple[str, list[int]]] = {}       # a joined suite takes its first member's place
    skip: set[int] = set()
    for g in many:
        for path, sub in place(g):
            if len(sub) > 1:
                at[sub[0]] = (path, sub)
                skip.update(sub)
    out: list[dict] = []
    joined: dict[str, int] = {}
    rank = {c: k for k, c in enumerate(CONFIDENCE)}
    for i, s in enumerate(ss):
        if i in at:
            path, sub = at[i]
            ms = [ss[k] for k in sub]
            out.append({**s, "path": path, "paths": sorted({p for m in ms for p in suite_paths(m)}),
                        "confidence": max((m.get("confidence") for m in ms), key=lambda c: rank.get(c, -1)),
                        "reason": f"{len(ms)} suites that run the same way on one build, joined (one build, one "
                                  f"harness): {s.get('reason', '')}"})
            joined[path] = len(ms)
        elif i not in skip:
            out.append(s)
    return out, joined


def test_files(ws: Workspace, *strategies: str) -> list[str]:
    """`test` files whose suite has one of these strategies (all strategies when none given)."""
    ss = suites(ws)
    find = _suite_finder(ss)
    out = []
    for f in files_with(ws, "test"):
        hits = find(f)
        if len(hits) == 1 and (not strategies or ss[hits[0]].get("strategy") in strategies):
            out.append(f)
    return out


def in_code_paths(s: dict) -> list[str]:
    """A suite's "in_code": the code files and folders whose tests are written in the code file itself (a Zig
    `test` block, a Rust `#[cfg(test)]` module, a doctest). Those files are code (role `migrate`), so no `test`
    role can name them."""
    ps = s.get("in_code")
    return [str(p) for p in ps if isinstance(p, str) and p] if isinstance(ps, list) else []


def in_code_files(ws: Workspace, *strategies: str) -> list[str]:
    """`migrate` files whose own tests a suite with one of these strategies (all when none given) lists in
    "in_code": their code is translated by the code units, their tests by a test unit each."""
    ss = [s for s in suites(ws) if not strategies or s.get("strategy") in strategies]
    return [f for f in files_with(ws, "migrate") if any(_covers(p, f) for s in ss for p in in_code_paths(s))]


def source_test_files(ws: Workspace) -> list[str]:
    """Every file of the source that holds the project's tests: the `test` files and the code files whose tests are
    in the code itself (a suite's "in_code")."""
    return sorted({*files_with(ws, "test"), *in_code_files(ws)})


def support_entries(ws: Workspace) -> list[dict]:
    """tests.json "support": files and folders of a test suite that hold no test of their own (data the tests read,
    helpers, setup files), each with the analyst's reason. They are translated, but as what they are: no test is
    asked of them (one would be made up), and the tests that use them wait for them."""
    return [e for e in answer_list(tests_path(ws), "support") or [] if e.get("path")]


def support_reason(ws: Workspace, f: str) -> str | None:
    """The analyst's reason when the test file `f` is a support file (holds no test of its own), else None."""
    for e in support_entries(ws):
        if _covers(str(e["path"]), f):
            return str(e.get("reason", "")) or "support file"
    return None


def tests_to_translate(ws: Workspace) -> list[str]:
    """The project's own test files to translate: `test` files of `translate` / `both` suites, and the code files
    whose tests are in the code itself (a `translate` suite's "in_code"). With no verified analysis (unit-test
    fixtures only: a run stops until the analysis passes), the pair's test globs stand in."""
    if resolved(ws):
        return sorted({*test_files(ws, "translate", "both"), *in_code_files(ws, "translate")})
    # not at the top: tak.testing.translated.tests imports tak.source.analyze, which imports this file
    return [str(p.relative_to(ws.source)) for p in glob_disk(ws.source, ws.profile.source.tests)]


def is_test(ws: Workspace, rel: str) -> bool:
    """A file of the project's own tests, of any strategy (it is not code to migrate, nor a material)."""
    if resolved(ws):
        return role_of(ws, rel) == "test"
    return any(glob_path(rel, g) for g in ws.profile.source.tests)


def _vendored(ws: Workspace) -> dict[str, str]:
    """Vendored (and generated) paths -> reason, from the roles."""
    if not resolved(ws):
        return {}
    es = answer_list(roles_path(ws), "entries") or []
    return {str(e["path"]).rstrip("/"): str(e.get("reason", "")) for e in es
            if e.get("role") in ("vendored", "generated") and e.get("path")}


def vendored(ws: Workspace) -> list[str]:
    return list(_vendored(ws))


def vendored_nodes(ws: Workspace, tree) -> dict[str, str]:
    """Top-most tree nodes whose source files are all under one of the vendored paths -> its reason."""
    vend = _vendored(ws)
    out: dict[str, str] = {}
    if not vend:
        return out
    for name in tree.nodes:
        files = tree.files(name) if name != ROOT else []
        if not files or not all(under_any(f, vend) for f in files):
            continue
        out[name] = "; ".join(sorted({r for p, r in vend.items() if any(under_any(f, [p]) for f in files)}))
    for name in list(out):                       # tree.nodes is not in top-down order: drop the inner ones
        if any(a in out for a in tree.ancestors(name)):
            del out[name]
    return out


def vendored_libraries(ws: Workspace) -> dict[str, str]:
    """The copies in the repo a package replaces (libraries.json "vendored"): path (no trailing /) -> library."""
    if not ws.top.is_done(PHASE, UID):
        return {}
    return {str(x["vendored"]).strip().rstrip("/"): str(x["name"]) for x in answer_list(libraries_path(ws), "libraries")
            or [] if x.get("name") and str(x.get("vendored") or "").strip()}


def libraries(ws: Workspace) -> dict[str, str]:
    """External library -> evidence, from the verified analysis ({} before)."""
    if not ws.top.is_done(PHASE, UID):
        return {}
    return {str(x["name"]): str(x.get("evidence", "")) for x in answer_list(libraries_path(ws), "libraries") or []
            if x.get("name")}


def options(ws: Workspace) -> list[dict]:
    """tests.json "options": settings chosen when the code is built that the tests build with more than one value."""
    return [o for o in answer_list(tests_path(ws), "options") or [] if isinstance(o.get("name"), str)]


# ---------------------------------------------------------------- generators
def _patterns(o) -> list[str]:
    return [o] if isinstance(o, str) else [x for x in o if isinstance(x, str)] if isinstance(o, list) else []


def outputs_of(e: dict, f: str) -> list[str]:
    """The files input f makes, by its entry's "output" patterns: {dir} (its folder), {stem} (its file name up to
    the first dot: json.stub.php -> json), {name} (its file name)."""
    d, n = parent(f), posixpath.basename(f)
    out = []
    for p in _patterns(e.get("output")):
        try:
            out.append(posixpath.normpath(p.format(dir=d, stem=n.split(".")[0], name=n)))
        except (KeyError, IndexError, ValueError):
            continue
    return out


def in_repo(ws: Workspace, g: str) -> bool:
    """A generator that is a file of the repo (build/gen_stub.php), not an outside tool (bison)."""
    return "/" in g or (ws.source / g).is_file()


def generator_inputs(ws: Workspace, res: dict[str, dict] | None = None) -> dict[str, dict[str, list[str]]]:
    """Generator -> its input files (entries with "output") -> the outputs of each that are in git."""
    res = resolved(ws) if res is None else res
    out: dict[str, dict[str, list[str]]] = defaultdict(dict)
    for f, e in res.items():
        if e.get("output") is not None and isinstance(e.get("generator"), str) and e["generator"]:
            out[e["generator"]][f] = [x for x in outputs_of(e, f) if x in res]
    return dict(out)


def line_count(ws: Workspace, f: str) -> int:
    return (ws.source / f).read_bytes().count(b"\n")


def code_lines(ws: Workspace) -> int:
    """Lines of the code to migrate (cached on the verified roles)."""
    ws = ws.top
    res = resolved(ws)
    key = next(iter(_CACHE), None) if res else None
    if key is None:
        return 0
    if key not in _LINES:
        _LINES.clear()
        _LINES[key] = sum(line_count(ws, f) for f, e in res.items() if e["role"] == "migrate")
    return _LINES[key]


_LINES: dict[tuple, int] = {}


def needs_split(ws: Workspace) -> bool:
    """The code to migrate is over the module budget: it is split into modules, top-down (split rounds)."""
    return code_lines(ws) > int(ws.top.config["analyze"]["module_budget"])
