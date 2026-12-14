"""Materials: the source repo's files that are not code (README, docs, guides, licence, images, GitHub page...).

The files of .tak/materials/ and the format of plan.json are SCHEMA below (`tak schema materials`): the text for the
agent that writes the plan. For who changes this code: the roles that stay as they are are KEPT_ROLES; tak's draft
of the groups is `draft_groups`; a build broken before the unit `manifest` is told apart by `_broken_before`.
"""

from __future__ import annotations

import filecmp
import posixpath
import re
import shutil
from collections.abc import Callable
from pathlib import Path

from tak.core import git
from tak.core.paths import covers, lookup, under_any
from tak.core.util import answer_list, read_json, slug, write_json
from tak.run.ws import Workspace
from tak.source import analyze, repo
from tak.source.repo import repo_files

# The format, as the agent that writes these files reads it: `tak schema <name>` prints this text (tak/testing/schemas.py).
# It names no file and no function of the kit, and it is one of the words an agent reads: a change to it is measured
# first (the step run again 5 times, before and after the change). Notes for who changes the code are in the module
# docstring above.
SCHEMA = r"""Materials: the source repo's files that are not code (README, docs, guides, licence, images, GitHub page...).

Every file git tracks in the source that is not code, not a test and not vendored gets a verdict from one agent,
and so does every file the analysis said stays as it is that no code step put in the target;
tak checks the verdicts, copies what is copied, and sends what is rewritten to writer and reviewer agents.
Runs after the test-fix loop (the code is final, so the docs describe it), before the report.

.tak/materials/
  inventory.json     tak: {"files": [{"path", "size", "binary", "role"?}]}  (files with role material or build in the
                     analysis; with their "role": files of role vendored, unbuilt, interface or boundary that the
                     target does not hold; workspaces made before the analysis: git ls-files, minus code / tests /
                     vendored)
  plan.json          `materials-surveyor` (unit `plan`):
                     {"entries": [{"path": "docs/",               # a file, or a directory (ends with /)
                                   "verdict": "copy|rewrite|regenerate|drop|by_code",
                                   "target": "docs/",             # copy / rewrite / by_code; default: same path
                                   "reason": "why",
                                   "made_by": "codewiki generate",   # regenerate: what made these files
                                   "how": "run `codewiki generate` in the target repo"}],   # regenerate: how to remake
                      "groups": [{"id": "guide", "files": ["docs/guide/", "README.md"]}]}
                     The most specific entry wins (a file beats its directory, a deeper directory a shallower one).
                     "groups" (optional) splits the `rewrite` files into the units of one writer each: a path, or a
                     directory ending with /, of rewrite files; every rewrite file in exactly one group. With none,
                     tak's draft (the README alone, the rest by directory, cut at the budget
                     materials.group_chars) is used and the warnings say so.
  copied.json        tak: target paths it copied
  groups.json        tak: {"plan": <digest of plan.json>, "from": "agent"|"draft", "groups": {group: [[source,
                     target], ...]}}, made again when plan.json changes
  review/<unit>.json `materials-reviewer`: {"files": {"<target path>": {"ok": bool, "problems": ["..."]}}}
  build_before.json  tak (job `tak materials baseline`, before the unit `manifest` goes out): {"head": <the target's
                     commit>, "ok", "files": [files with errors], "fatal"?, "log"?}. The unit's check fails it only
                     for a build it broke: a build broken before it is taken with a warning.

Units (phase `materials`): `plan`; `rw.<group>` and `manifest` (materials-writer); `rv.<group>` (reviewer);
`fx.<group>` (writer, once, when the review found problems) and `rv2.<group>` (reviewer, after the fix).
`regenerate` files are never made by tak: REPORT.md says how the user can make them with the target.
"""

PHASE = "materials"
PLAN = "plan"                 # the unit that gives every non-code file a verdict (mat.plan)
MANIFEST = "manifest"         # the unit that changes the target's package manifest
# a group's units, `<kind>.<group>`: its rewrite, the fix of what its review found, the review, the review again
REWRITE, FIX, REVIEW, REVIEW2 = "rw", "fx", "rv", "rv2"
VERDICTS = ("copy", "rewrite", "regenerate", "drop", "by_code")
GROUP_CHARS = 120_000          # the default of config materials.group_chars: a budget, not a rule
# The roles whose files stay as they are: not translated, not made again by the target's build, not tests. A code
# step carries some of them (a native group's crate copies the code it builds, a rewritten generator its inputs);
# the ones the target does not hold when this step starts are in the inventory with their role, so the surveyor says
# what happens to each. Before, no step asked: a copied statistics.py that a copied script imports (cmark), the
# three JavaScript libraries of a docs site (jsonnet, 3,232 files), the docs inside a folder the old build does not
# compile (zlib's win32/) were in no target, and the report said "left as is".
KEPT_ROLES = {"vendored": "another project's code copied into the repo",
              "unbuilt": "code the old build does not compile on this machine, not migrated",
              "interface": "an input file of a code generator",
              "boundary": "code of the project that stays in its language"}


def mdir(ws: Workspace) -> Path:
    return ws.tak / "materials"


def plan_path(ws: Workspace) -> Path:
    return mdir(ws) / "plan.json"


def review_path(ws: Workspace, uid: str) -> Path:
    return mdir(ws) / "review" / f"{slug(uid)}.json"


# ---------------------------------------------------------------- inventory
def inventory(ws: Workspace) -> dict:
    """Non-code files git tracks in the source (built once, cheap)."""
    p = mdir(ws) / "inventory.json"
    if p.exists():
        return read_json(p)
    roles = analyze.base.resolved(ws)          # the analysis says what is material; before it: not code, tests, vendored
    exts = tuple(ws.profile.source.exts)
    vend = analyze.base.vendored(ws)
    replaced = list(analyze.base.vendored_libraries(ws))      # copies a package replaces: not carried, on purpose
    holds = None                                              # the target is listed only when a file asks
    files = []
    for f in repo_files(ws):
        sp = ws.source / f
        if not sp.is_file() or sp.is_symlink():
            continue
        role = roles.get(f, {}).get("role") if roles else None
        if roles and role not in ("material", "build", *KEPT_ROLES):
            continue
        if not roles and (f.endswith(exts) or analyze.base.is_test(ws, f) or under_any(f, vend)):
            continue
        row = {"path": f, "size": sp.stat().st_size, "binary": repo.binary(sp)}
        if role in KEPT_ROLES:
            holds = holds or target_holds(ws)
            if under_any(f, replaced) or holds(f):
                continue
            row["role"] = role
        files.append(row)
    inv = {"files": files}
    write_json(p, inv)
    return inv


def target_holds(ws: Workspace) -> Callable[[str], bool]:
    """A file of the source -> whether the target has it: a file of the same bytes at the same path, or at a path
    that ends with it (a native group's crate keeps its copies under native/<group>/c/<their path in the source>).
    A measure of what the code steps left, so no table says which step carries which file. The path is part of it:
    two empty files, or the same licence text in two folders, are not one file."""
    prof = ws.profile.target
    by: dict[str, list[str]] = {}
    for x in repo.listed(ws.target, tuple(d.strip("/") for d in [prof.out_dir, *prof.skip_dirs] if d)):
        by.setdefault(posixpath.basename(x), []).append(x)

    def holds(f: str) -> bool:
        return any((t == f or t.endswith("/" + f)) and (ws.target / t).is_file()
                   and filecmp.cmp(ws.source / f, ws.target / t, shallow=False) for t in by.get(posixpath.basename(f), ()))
    return holds


def kept(inv: dict) -> list[dict]:
    """The inventory's files of a kept role (KEPT_ROLES) that the target did not hold."""
    return [f for f in inv["files"] if f.get("role")]


def kept_rows(ws: Workspace, inv: dict) -> list[str]:
    """One line per entry of the analysis that holds such files: path, role, file count, size, the analyst's reason.
    Per entry, not per directory: a copied library of a thousand folders is one decision (and one line)."""
    res = analyze.base.resolved(ws)
    by: dict[str, list[dict]] = {}
    why: dict[str, str] = {}
    for f in kept(inv):
        e = res.get(f["path"]) or {}
        p = str(e.get("path") or f["path"])
        by.setdefault(p, []).append(f)
        why[p] = " ".join(str(e.get("reason", "")).replace("|", "/").split())[:200]
    return [f"| `{p}` | {fs[0]['role']} | {len(fs)} | {sum(f['size'] for f in fs) // 1024} KB | {why[p]} |"
            for p, fs in sorted(by.items())]


def kept_counts(fs: list[dict]) -> str:
    """`vendored 9, unbuilt 4`: how many of these files have each kept role, in the order of KEPT_ROLES."""
    return ", ".join(f"{r} {n}" for r in KEPT_ROLES if (n := sum(f.get("role") == r for f in fs)))


def summary(inv: dict) -> list[str]:
    """One line per directory: file count, size, extensions (the surveyor's overview)."""
    dirs: dict[str, list[dict]] = {}
    for f in inv["files"]:
        dirs.setdefault(str(Path(f["path"]).parent), []).append(f)
    out = []
    for d, fs in sorted(dirs.items()):
        exts = sorted({Path(f["path"]).suffix or Path(f["path"]).name for f in fs})
        out.append(f"| {d}/ | {len(fs)} | {sum(f['size'] for f in fs) // 1024} KB | {', '.join(exts[:8])} |")
    return out


def source_remote(ws: Workspace) -> str:
    """The source repo's web address (git remote `origin`), or ''."""
    url = (git.out(ws.source, "remote", "get-url", "origin") or "").strip()
    m = re.match(r"^git@([^:]+):(.+?)(\.git)?$", url)
    if m:
        return f"https://{m.group(1)}/{m.group(2)}"
    return re.sub(r"\.git$", "", url) if url.startswith("http") else ""


def target_noncode(ws: Workspace) -> list[str]:
    """Files already in the target that are not code (the code phases may have carried some over)."""
    t = ws.profile.target
    skip = tuple(d.strip("/") + "/" for d in [t.out_dir, *t.skip_dirs] if d)
    return [f for f in repo.listed(ws.target) if not f.endswith(tuple(t.exts)) and not f.startswith(skip)
            and not any(f"/{d}" in f for d in skip)]


# ---------------------------------------------------------------- plan
def entries(ws: Workspace) -> list[dict]:
    return answer_list(plan_path(ws), "entries") or []


def _target_of(f: str, e: dict) -> str:
    p, t = str(e["path"]), str(e.get("target") or e["path"])
    if p.endswith("/"):
        return t.rstrip("/") + "/" + f[len(p):] if t.rstrip("/") else f[len(p):]
    return t


def resolved(ws: Workspace) -> list[dict]:
    """Every inventory file with its entry: {src, verdict, target, reason, entry}."""
    find = lookup(entries(ws))
    out = []
    for f in inventory(ws)["files"]:
        e = find(f["path"])
        if e is None or e.get("verdict") not in VERDICTS:
            continue
        tgt = _target_of(f["path"], e) if e["verdict"] in ("copy", "rewrite", "by_code") else ""
        out.append({"src": f["path"], "verdict": e["verdict"], "target": tgt, "reason": str(e.get("reason", "")),
                    "entry": e["path"]})
    return out


def verdict_counts(rs: list[dict]) -> dict[str, int]:
    """How many files of `rs` (resolved) have each verdict, in the order of VERDICTS."""
    return {v: sum(r["verdict"] == v for r in rs) for v in VERDICTS}


def kept_note(ws: Workspace) -> str:
    """REPORT.md's sentence on the files of a kept role that no code step carried: what the surveyor's plan did with
    them, or that nothing carried them (no verified plan). '': the step did not start, or there is no such file."""
    p = mdir(ws) / "inventory.json"
    ks = kept(read_json(p)) if p.exists() else []
    if not ks:
        return ""
    head = (f"{len(ks)} files that the analysis said stay as they are were not in the target after the code steps "
            f"({kept_counts(ks)})")
    if not ws.is_done(PHASE, PLAN):
        return f"{head}, and they are not there now: the materials step has no verified plan."
    names = {f["path"] for f in ks}
    n = verdict_counts([r for r in resolved(ws) if r["src"] in names])
    return (f"{head}. The materials step gave each a verdict: " + ", ".join(f"{v} {c}" for v, c in n.items() if c)
            + " (the table under Materials has the reasons).")


def rewrites(ws: Workspace) -> dict[str, str]:
    """Each rewrite file of the plan -> its target."""
    return {r["src"]: r["target"] for r in resolved(ws) if r["verdict"] == "rewrite"}


def answer_groups(ws: Workspace, gs) -> dict[str, list[str]]:
    """The surveyor's groups, read: group id -> the rewrite files it holds (a directory: every rewrite file in it)."""
    rw = rewrites(ws)
    out: dict[str, list[str]] = {}
    for g in gs:
        fs = []
        for x in g.get("files") or []:
            x = str(x)
            fs += [f for f in rw if covers(x, f)]
        out[str(g.get("id"))] = sorted(dict.fromkeys(fs))
    return out


def budget_chars(ws: Workspace) -> int:
    try:
        return int((ws.config.get("materials") or {}).get("group_chars") or GROUP_CHARS)
    except (TypeError, ValueError):
        return GROUP_CHARS


def copy(ws: Workspace) -> list[str]:
    """Copy the `copy` files into the target (again on every call: cheap, and it repairs a partial copy)."""
    done = []
    for r in resolved(ws):
        if r["verdict"] != "copy":
            continue
        src, dst = ws.source / r["src"], ws.target / r["target"]
        if dst.exists() and dst.read_bytes() == src.read_bytes():
            done.append(r["target"])
            continue
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dst)
        done.append(r["target"])
    write_json(mdir(ws) / "copied.json", sorted(done))
    return done


# ---------------------------------------------------------------- rewrite groups
def _is_readme(f: str) -> bool:
    return "/" not in f and Path(f).stem.lower() == "readme"


def draft_groups(ws: Workspace) -> dict[str, list[list[str]]]:
    """The kit's draft of the rewrite groups: the README alone, the rest by directory, cut at the budget."""
    by_dir: dict[str, list[list[str]]] = {}
    out: dict[str, list[list[str]]] = {}
    budget = budget_chars(ws)
    for r in resolved(ws):
        if r["verdict"] != "rewrite":
            continue
        if _is_readme(r["src"]):
            out.setdefault("readme", []).append([r["src"], r["target"]])
        else:
            by_dir.setdefault(str(Path(r["src"]).parent), []).append([r["src"], r["target"]])
    for d, pairs in sorted(by_dir.items()):
        base = "root" if d == "." else slug(d.replace("/", "-").lstrip("."))
        chunk, size, n = [], 0, 1
        for pr in pairs:
            s = (ws.source / pr[0]).stat().st_size
            if chunk and size + s > budget:
                out[base if n == 1 else f"{base}-{n}"] = chunk
                chunk, size, n = [], 0, n + 1
            chunk.append(pr)
            size += s
        if chunk:
            out[base if n == 1 else f"{base}-{n}"] = chunk
    return out


def has_manifest(ws: Workspace) -> bool:
    """The target has a manifest that holds the package's metadata (unit `manifest` copies it there)."""
    t = ws.profile.target
    return bool(t.manifest) and t.manifest_metadata and (ws.target / t.manifest).is_file()


def regenerated(ws: Workspace) -> dict[str, dict]:
    """Planned paths no one makes during the migration (regenerate) -> their entry."""
    es = {str(e["path"]): e for e in entries(ws)}
    return {r["src"]: es[r["entry"]] for r in resolved(ws) if r["verdict"] == "regenerate"}


def before_path(ws: Workspace) -> Path:
    return mdir(ws) / "build_before.json"


def review_problems(ws: Workspace, uid: str) -> dict[str, list[str]]:
    """Target file -> problems, from a verified review unit."""
    if not ws.is_done(PHASE, uid):
        return {}
    fs = read_json(review_path(ws, uid), default={}).get("files", {})
    return {t: v.get("problems", []) for t, v in fs.items() if isinstance(v, dict) and not v.get("ok")}


def last_review(ws: Workspace, g: str) -> tuple[str, dict[str, list[str]]] | None:
    for uid in (f"{REVIEW2}.{g}", f"{REVIEW}.{g}"):
        if ws.is_done(PHASE, uid):
            return uid, review_problems(ws, uid)
    return None
