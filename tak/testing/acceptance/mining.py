"""Finding downstream repos that use the package, and mapping their use to the repo's modules.

The draft of which files of a clone use the library is the source profile's import reader (the one `deps` uses:
`import_scanner`, the language's parser): a file uses it when one of its imports is the package, is under it (`pkg.x`
in a language of dotted names, else `pkg/x`; `pkg::x` by the profile's `import_sep`), or names a file of the library
the way other code does (`import_name`: `cJSON.h`). A profile with no import reader keeps the
substring search, and status.json says so (`draft`). The modules a repo uses are still guessed from words (only to
rank repos). The final answer is the `acc.repo.*` unit's: each case it writes cites, in `from`, the lines of the clone
where the repo uses the library (`acc.from`: the line is there and holds the package's name or a name of the module
the case covers: a line without the name is advice, `cite.name`); a repo with nothing usable gets notes/<unit>.json
{"why", "seen": [<file>:<line>, ...]}."""

from __future__ import annotations

import re
import shlex
import shutil
import warnings
from pathlib import Path

from tak.core import checks, evidence, logs, syntax
from tak.core.util import (
    PLUGIN_ROOT,
    jsonl_objects,
    now,
    read_json,
    rmtree,
    run,
    slug,
    write_json,
)
from tak.profiles.pairs import scanner_of
from tak.run import modulesjson
from tak.run.modulesjson import split_top
from tak.run.ws import Workspace
from tak.source import analyze, moduletree
from tak.source.analyze.imports import (
    UNREAD,
    folded,
    import_refs,
    joiners,
    local_decls,
    package_langs,
)
from tak.source.repo import repo_files
from tak.source.tree import component_file
from tak.testing.acceptance.base import (
    REPO,
    acc_dir,
    api_notes_path,
    cfg,
    features,
    mined_dir,
    modules,
)
from tak.testing.acceptance.checks import coverage, skips
from tak.units.plan import unplanned_nodes


def package_name(ws: Workspace) -> str:
    """The name downstream code imports: config, else the `acc.features` agent's answer (its check asks for it
    when mining is on: `dateutil`, even when the manifest says `python-dateutil`), else the name the repo's manifest
    declares (the profile's local_names_from), else the source dir's name. No guess from the repo's folders: which
    folder is the package is a habit of each language."""
    if n := cfg(ws).get("package"):
        return n
    if n := str(features(ws).get("package") or "").strip():
        return n

    side = ws.profile.source
    if own := sorted(local_decls(ws.source, side.local_names_from, repo_files(ws), side.skip_dirs, "",  # as written
                                 package_langs(ws.drafts))):
        return own[0]
    return ws.source.name


def import_name(side, f: str) -> str:
    """How other code names the repo file `f` (the profile's `import_form`), or "" when it is not named."""
    exts = tuple(side.import_exts or side.exts)
    if not f.endswith(exts):
        return ""
    form = side.import_form or "basename"
    if form == "basename":
        return Path(f).name
    stem = str(Path(f).parent if form == "dir" else Path(f).with_suffix(""))
    if side.index_stem and Path(stem).name == side.index_stem:
        stem = str(Path(stem).parent)
    roots = [r.rstrip("/") + "/" for r in getattr(side, "import_roots", None) or ()]
    if stem == "." or stem + "/" in roots:
        stem = ""
    else:
        stem = next((stem.removeprefix(r) for r in roots if stem.startswith(r)), stem)
    return stem.replace("/", ".") if form == "dotted" else stem


def _code_files(ws: Workspace) -> list[str]:
    """The library's code files: the docs' components, or (a split repo, no docs) the files to migrate."""
    if split_top(ws):
        return analyze.base.files_with(ws, "migrate")
    return sorted({component_file(c) for n in moduletree.tree(ws).nodes.values() for c in n.components})


def _module_tokens(ws: Workspace) -> dict[str, set[str]]:
    """module -> words that show a repo uses it: dotted import paths, header names, public symbol names (a split
    repo, no docs: the names the module's interface files declare, by the language's parser)."""
    side = ws.profile.source
    if split_top(ws):
        paths = {m["id"]: m.get("paths") or [] for m in modulesjson.modules(ws).get("modules", [])}
        out = {}
        for m in features(ws).get("modules") or modules(ws):
            fs = paths.get(m, [])
            out[m] = {t for f in fs if (t := import_name(side, f))} | \
                     {n for n in analyze.names._decls(ws, fs) if len(n) > 3 and not n.startswith("_")}
        return out
    tree = moduletree.tree(ws)
    out = {}
    for m in features(ws).get("modules") or modules(ws):
        toks = set()
        for comp in tree.subtree_components(m):
            f, _, sym = comp.partition("::")
            if t := import_name(side, f):
                toks.add(t)
            name = sym.split(".")[-1]
            if len(name) > 3 and not name.startswith("_"):
                toks.add(name)
        out[m] = toks
    return out


def reader(side) -> tuple[str, object] | None:
    """The source profile's import reader (scanner, parser), as `deps` picks it; None when it has none."""
    scanner = scanner_of(side)
    lang = syntax.of(side.lang, getattr(side, "syntax", None))
    if scanner == "python_ast":
        return scanner, None
    return ("syntax", lang) if lang.ok else None


def own_names(ws: Workspace) -> set[str]:
    """How other code names the library's own files (`import_name`: `cJSON.h`, `dateutil.parser`)."""
    side = ws.profile.source
    return {t for f in _code_files(ws) if (t := import_name(side, f))}


def _names_lib(name: str, pkgs: set[str], own: set[str], seps: tuple[str, ...]) -> bool:
    """An import names the library: the package or a name under it (joined by one of `seps`, what joins names in
    the language: imports.joiners), or (a path, even a relative one: a repo that keeps a copy of the library and
    includes `../../vendor/cjson/cJSON.h`) a file of the library by its name."""
    n = name.strip().strip("'\"<>")
    if not n:
        return False
    if any(n == p or n.startswith(tuple(p + s for s in seps)) for p in pkgs):
        return True
    return any(n == t or n.endswith("/" + t) for t in own)


def uses(ws: Workspace, d: Path, pkg: str, own: set[str] | None = None, vendored: set[str] | None = None) -> dict:
    """Which code files of the clone `d` use the library, by the profile's import reader (else the package's name,
    as code writes it, as a substring): {"files": [...], "imports": ["<file>:<line>", ...] (the first lines found), "text": their text,
    "draft": "imports" | "substring", "unreadable": files the reader could not read (the substring decides
    for them)}."""
    side = ws.profile.source
    rd = reader(side)
    own = own_names(ws) if own is None else own
    vendored = vendored or set()
    # the name as the manifest writes it and as code writes it (the profile's name_fold: Rust's package tiny-calc is
    # `use tiny_calc`); a language that folds nothing has one name, and `left_pad` is no use of `left-pad`
    pkgs = folded(pkg, getattr(side, "name_fold", "") or "")
    seps = joiners(side.import_form, getattr(side, "import_sep", "") or "")
    sub = re.compile(re.escape(min(pkgs - {pkg} or pkgs)))        # the substring: the form code writes
    files, cites, text, bad = [], [], [], 0
    for f in sorted(d.rglob("*")):
        if not (f.is_file() and f.suffix in tuple(side.exts) and ".git" not in f.parts
                and f.stat().st_size < 500_000 and f.name not in vendored and f"/{pkg}/" not in f.as_posix()):
            continue
        t = f.read_text(errors="replace")
        rel = str(f.relative_to(d))
        if rd is None:
            if sub.search(t):
                files.append(rel)
                text.append(t)
            continue
        try:
            with warnings.catch_warnings():               # its code's own warnings (`"\d"` in a str) are not ours
                warnings.simplefilter("ignore")
                refs = import_refs(t, rd[0], rd[1], rel)
        except UNREAD:                                        # a file the reader cannot read (Python 2 code):
            bad += 1                                          # the substring, for this file only
            if sub.search(t):
                files.append(rel)
                text.append(t)
            continue
        hit = [x for x in refs if _names_lib(x.name, pkgs, own, seps)]
        if hit:
            files.append(rel)
            text.append(t)
            line = hit[0].line
            if len(cites) < 8:
                cites.append(f"{rel}:{line}")
    return {"files": files, "imports": cites, "text": "\n".join(text),
            "draft": "imports" if rd else "substring", "unreadable": bad}


def mine(ws: Workspace) -> dict:
    """Find repos that use the library, clone them (data only), and map what each uses to source modules."""
    prof = ws.profile.source
    status_p = mined_dir(ws) / "status.json"
    if not prof.dependents:
        rec = {"ok": False, "at": now(), "error": "the pair profile has no source.dependents command"}
        write_json(status_p, rec)
        return rec
    cmd = prof.dependents.format(pkg=shlex.quote(package_name(ws)), kit=PLUGIN_ROOT)
    try:
        r = run(cmd, shell=True, timeout=1800)
    except Exception as e:  # noqa: BLE001
        r, err = None, str(e)
    if r is None or r.returncode != 0:
        rec = {"ok": False, "at": now(), "cmd": cmd, "error": err if r is None else logs.excerpt(
            r.stdout + r.stderr, 2000, logs.save(ws, "acceptance", "acc:dependents", cmd=cmd, exit=r.returncode,
                                                 stdout=r.stdout, stderr=r.stderr), ws)}
        write_json(status_p, rec)
        return rec
    cands = [o for o in jsonl_objects(r.stdout) if o.get("repo") and (o.get("url") or o.get("path"))]
    cands.sort(key=lambda o: -int(o.get("stars") or 0))
    cands = cands[: int(cfg(ws).get("max_candidates", 60))]
    toks = _module_tokens(ws)
    pkg = package_name(ws)
    exts = tuple(prof.exts)
    # a vendored copy of the library is not a use of it: skip files named like the library's own files
    vendored = {Path(f).name for f in _code_files(ws)}
    own = own_names(ws)
    draft, unreadable = "imports" if reader(prof) else "substring", 0
    max_kb = int(cfg(ws).get("max_repo_mb", 0)) * 1024
    out, skipped, unmatched = [], [], []
    for o in cands:
        d = mined_dir(ws) / slug(o["repo"])
        if max_kb and int(o.get("size_kb") or 0) > max_kb:
            skipped.append(f"{o['repo']}: {int(o['size_kb']) // 1024} MB > max_repo_mb")
            continue
        if not d.exists() and not _fetch(o, d, exts):
            skipped.append(f"{o['repo']}: clone failed")
            continue
        u = uses(ws, d, pkg, own, vendored)
        unreadable += u["unreadable"]
        blob = u["text"]
        words = set(re.findall(r"[A-Za-z_][A-Za-z0-9_]*", blob))
        used = sorted(m for m, ts in toks.items() if any((t in blob) if "." in t else (t in words) for t in ts))
        if not u["files"]:               # nothing imports the library outside vendored copies: free the space
            rmtree(d, ignore_errors=True)
            skipped.append(f"{o['repo']}: no use found")
            continue
        if not used:                     # names the library, but no match word hit: the words can miss a use,
            unmatched.append(o["repo"])  # so keep it for `pick_repos` to try last; its agent says what it uses
        out.append({"repo": o["repo"], "stars": int(o.get("stars") or 0), "dir": str(d), "modules": used,
                    "files_using": len(u["files"]), "imports": u["imports"]})
    write_json(mined_dir(ws) / "candidates.json", out)
    rec = {"ok": True, "at": now(), "cmd": cmd, "candidates": len(out), "skipped": skipped, "unmatched": unmatched,
           "draft": draft, **({"unreadable": unreadable} if unreadable else {}),
           **({"draft_why": "the source profile has no import reader (import_scanner, a parser): a file uses the "
                            "library when the package's name is anywhere in it"} if draft == "substring" else {})}
    write_json(status_p, rec)
    return rec


DATA_GLOBS = ["*.json", "*.yml", "*.yaml", "*.toml", "*.txt", "*.cfg", "*.ini", "*.csv", "*.md", "*.rst"]


def _fetch(o: dict, d: Path, exts: tuple) -> bool:
    """Copy a candidate repo as data: a local path, or a shallow, sparse git clone that fetches only source
    and small text files (a downstream repo can be gigabytes of assets)."""
    if o.get("path"):
        shutil.copytree(o["path"], d, ignore=shutil.ignore_patterns(".git"), symlinks=True)
        return True
    pats = [f"*{e}" for e in exts] + DATA_GLOBS
    steps = [["git", "clone", "-q", "--depth", "1", "--filter=blob:none", "--no-checkout", o["url"], str(d)],
             ["git", "-C", str(d), "sparse-checkout", "set", "--no-cone", *pats],
             ["git", "-C", str(d), "checkout", "-q"]]
    for cmd in steps:
        try:
            ok = run(cmd, timeout=600).returncode == 0
        except Exception:  # noqa: BLE001
            ok = False
        if not ok:
            rmtree(d, ignore_errors=True)
            return False
    return True


def repos(ws: Workspace) -> dict:
    return read_json(acc_dir(ws) / "repos.json", default={})


def pick_repos(ws: Workspace) -> list[str]:
    """Next repos to mine: ranked by modules with too few cases they touch, then stars. Picks are kept in
    repos.json. When no repo adds a module, repos that name the library but matched no module are tried
    (`guess`: aimed at every low module; the agent finds what they really use). Stops when every module has
    enough cases, no repo is left, or at max_repos."""
    c = cfg(ws)
    picked = repos(ws)
    if len(picked) >= int(c.get("max_repos", 20)):
        return []
    cov = coverage(ws)
    need = int(c.get("cases_per_module", 3))
    aimed = {m for p in picked.values() if not ws.is_done("tests", p["unit"]) and not ws.is_failed("tests", p["unit"])
             for m in p["aim"]}
    low = {m for m, v in cov.items() if len(v) < need and m not in skips(ws)["modules"]} - aimed \
        - (set() if split_top(ws) else unplanned_nodes(ws, moduletree.tree(ws)))
    if not low:
        return []
    used = {p["repo"] for p in picked.values()}
    cands = [o for o in read_json(mined_dir(ws) / "candidates.json", default=[]) if o["repo"] not in used]
    ranked = sorted(((len(low & set(o["modules"])), o["stars"], o) for o in cands), key=lambda t: (-t[0], -t[1]))
    new = []
    for gain, _, o in ranked:
        if gain == 0 or len(picked) >= int(c.get("max_repos", 20)) or len(new) >= int(c.get("repos_per_round", 4)):
            break
        aim = sorted(low & set(o["modules"]))   # `low` shrinks as repos are picked: the rank above is stale
        if not aim:
            continue
        uid = f"{REPO}{slug(o['repo'])}"
        picked[uid] = {"unit": uid, "repo": o["repo"], "dir": o["dir"], "aim": aim, "stars": o["stars"],
                       "imports": o.get("imports") or []}
        low -= set(aim)
        new.append(uid)
    if not new and low:
        rest = sorted((o for o in cands if not o["modules"]), key=lambda o: (-o["stars"], -o.get("files_using", 0)))
        for o in rest[: max(0, min(int(c.get("repos_per_round", 4)), int(c.get("max_repos", 20)) - len(picked)))]:
            uid = f"{REPO}{slug(o['repo'])}"
            picked[uid] = {"unit": uid, "repo": o["repo"], "dir": o["dir"], "aim": sorted(low), "stars": o["stars"],
                           "guess": True, "imports": o.get("imports") or []}
            new.append(uid)
    write_json(acc_dir(ws) / "repos.json", picked)
    return new


# ---------------------------------------------------------------- the acc.repo unit's answer
def _names_of(ws: Workspace, mods: list[str]) -> set[str]:
    """The names a line that uses the library may hold: the package's, and the module names' and public names of
    `mods` (the words that rank repos)."""
    toks = _module_tokens(ws)
    return {package_name(ws), *(t for m in mods for t in toks.get(m, ()))}


def repo_problems(ws: Workspace, uid: str, mine: list[dict]) -> list[str]:
    """A downstream repo's unit: each case cites in `from` the lines of the clone it comes from, each line there and
    holding the package's name or a name of a module the case covers (acc.from); no case: notes/<unit>.json with the
    reason."""
    r = repos(ws).get(uid)
    if not r:
        return [f"unknown acceptance unit {uid}"]
    root = Path(r["dir"])
    probs = []
    for c in mine:
        refs = c.get("from")
        mods = list((c.get("covers") or {}).get("modules") or []) or list(r.get("aim") or [])
        if not (isinstance(refs, list) and refs and all(isinstance(x, str) for x in refs)):
            probs.append(checks.fail(ws, "acc.from", c["id"], f"{c['id']}: give \"from\": [\"<file>:<line>\", ...], "
                                     f"the lines of {root} where the repo uses the library that this case is made "
                                     "from (an import, a call)", unit=uid))
            continue
        names = sorted(_names_of(ws, mods))
        bad = [p for x in refs if (p := evidence.cited(ws, x, c["id"], root=root, contains=names))]
        if bad:
            probs.append(checks.fail(ws, "acc.from", c["id"], f"{c['id']}: `from` does not hold: " + "; ".join(bad[:5])
                                     + " (cite lines of the clone that use the library: the package's name or a "
                                       "name of the module the case covers is on them)", unit=uid))
    if not mine:
        p = api_notes_path(ws, uid)
        n = read_json(p, default=None)
        if not (isinstance(n, dict) and len(str(n.get("why") or "").strip()) >= 20):
            probs.append(f'no cases with "unit": "{uid}": write them, or why the repo has nothing usable in {p} as '
                         '{"why": "<a sentence>", "seen": ["<file>:<line> of the clone you read", ...]}')
        else:
            seen = n.get("seen") or []
            probs += [f"{p.name}: seen: {e}" for x in (seen if isinstance(seen, list) else [seen])
                      if (e := evidence.problem(ws, str(x), root=root))]
    return probs
