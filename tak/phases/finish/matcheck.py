"""The checks of the materials step, and what it reads from above the books: the plan's check, the groups a plan
gives, the links and the stray files of a rewrite, the build before and after the manifest's change, the reviews,
and the step's lines in REPORT.md and `tak status`.

The books themselves (the inventory, plan.json and what it resolves to, the paths under .tak/materials/) are
tak/source/materials.py, whose docstring is the schema: the book of the target's files reads them from there.
"""

from __future__ import annotations

import re
from pathlib import Path

from tak.core import checks, git, logs
from tak.core.paths import covers, inside, lookup, under_any
from tak.core.util import file_sha, now, read_json, slug, write_json
from tak.run import trust
from tak.run.build import NO_BUILD, canon, file_errors, problem_text
from tak.run.ws import Workspace
from tak.source import materials, moduletree
from tak.testing import acceptance
from tak.testing.diff import difftest
from tak.testing.diff.difftest import config
from tak.testing.target import tfiles
from tak.testing.target.targetbuild import build
from tak.units.plan import ownership

_LINK = re.compile(r"!?\[[^\]]*\]\(\s*<?([^)\s>]+)>?(?:\s+\"[^\"]*\")?\s*\)|(?:src|href)\s*=\s*[\"']([^\"']+)[\"']")


def programs(ws: Workspace) -> dict[str, str]:
    """Program name -> the target binary (from the difftest harness), for `--help`."""
    try:
        progs = difftest.programs(config(ws))
    except Exception:  # noqa: BLE001
        return {}
    return {n: str((ws.target / p["target"]).resolve()) for n, p in progs.items() if isinstance(p, dict) and p.get("target")}


def evidence(ws: Workspace, srcs: list[str]) -> list[str]:
    """User-facing features whose evidence names one of these source files (from the acceptance feature list)."""
    try:
        feats = acceptance.base.features(ws).get("features", [])
    except Exception:  # noqa: BLE001
        return []
    out = []
    for f in feats:
        ev = str(f.get("evidence", ""))
        if any(s in ev for s in srcs):
            out.append(f"`{f.get('id')}`: {f.get('title', '')} (options: {', '.join(f.get('options', [])) or '—'})")
    return out


def _bad_target(t: str) -> bool:
    return not inside(t) or Path(t).parts[:1] == (".git",)


def verify_plan(ws: Workspace) -> dict:
    """The surveyor's plan as the steps after it read it (protocol, materials.plan_shape): its shape, each path in the
    inventory and once, a verdict, a target inside the target repo, every inventory file covered, no two files to
    one target, no target a code unit owns, no copy over another file; its groups (materials.groups_shape). The rest
    is advice: a reason, what made a regenerated file and how (materials.reason, materials.regen_form)."""
    probs: list[str] = []
    d = read_json(materials.plan_path(ws), default=None)
    if not isinstance(d, dict) or not isinstance(d.get("entries"), list):
        return ws.write_receipt(materials.PHASE, materials.PLAN, False, {"errors": [checks.fail(
            ws, "materials.plan_shape", materials.PLAN, f'{materials.plan_path(ws)} must hold {{"entries": [...]}}')]})

    def bad(case: str, text: str) -> None:
        probs.append(checks.fail(ws, "materials.plan_shape", case, text))
    es = materials.entries(ws)
    files = [f["path"] for f in materials.inventory(ws)["files"]]
    seen: set[str] = set()
    for i, e in enumerate(es):
        p = str(e.get("path", ""))
        if not p:
            bad(f"entries[{i}]", f'entries[{i}]: needs "path"')
            continue
        if p in seen:
            bad(p, f"entries[{i}]: {p} is listed twice")
        seen.add(p)
        if not any(covers(p, f) for f in files):
            bad(p, f"entries[{i}]: {p} is not in the inventory (a directory ends with /)")
        v = e.get("verdict")
        if v not in materials.VERDICTS:
            bad(p, f'entries[{i}] {p}: "verdict" must be one of {"|".join(materials.VERDICTS)}')
        if not str(e.get("reason", "")).strip():
            checks.fail(ws, "materials.reason", p, f'entries[{i}] {p}: give the "reason"', unit=materials.PLAN)
        if v == "regenerate" and not (str(e.get("made_by", "")).strip() and str(e.get("how", "")).strip()):
            checks.fail(ws, "materials.regen_form", p,
                        f'entries[{i}] {p}: regenerate needs "made_by" (what made it) and "how" (how to remake it '
                        "with the target): REPORT.md tells the user", unit=materials.PLAN)
        if v in ("copy", "rewrite", "by_code") and _bad_target(str(e.get("target") or p)):
            bad(p, f'entries[{i}] {p}: "target" must be a path inside the target repo')
    find = lookup(es)
    left = [f for f in files if find(f) is None]
    if left:
        bad("left", f"{len(left)} inventory files have no entry: {left[:20]}")
    owned = _code_owned(ws)
    copied = set(read_json(materials.mdir(ws) / "copied.json", default=[]))
    targets: dict[str, str] = {}
    for r in materials.resolved(ws) if not probs else []:
        t = r["target"]
        if not t:
            continue
        if t in targets and r["verdict"] != "by_code":
            bad(t, f"{r['src']} and {targets[t]} both go to {t}")
        targets[t] = r["src"]
        tp = ws.target / t
        if r["verdict"] == "by_code":
            if not tp.exists():
                bad(t, f"{r['src']}: by_code, but {t} is not in the target")
        elif t in owned:
            bad(t, f"{r['src']} -> {t}: that file belongs to code unit {owned[t]}; use by_code, or another target")
        elif r["verdict"] == "copy" and tp.exists() and t not in copied \
                and tp.read_bytes() != (ws.source / r["src"]).read_bytes():
            bad(t, f"{r['src']} -> {t}: the target already has a different file there; use rewrite to merge them, "
                "or by_code")
    if not probs:
        probs += _group_problems(ws, d.get("groups"))
    n = materials.verdict_counts(materials.resolved(ws)) if not probs else {}
    return ws.write_receipt(materials.PHASE, materials.PLAN, not probs, {"errors": probs, "files": len(files), "verdicts": n})


def _group_problems(ws: Workspace, gs) -> list[str]:
    """The surveyor's groups (optional) can be read (materials.groups_shape): a list of {"id", "files"} with ids a
    unit id can hold, once each; each path names rewrite files; every rewrite file in exactly one group."""
    if gs is None:
        return []
    probs = []

    def bad(case: str, text: str) -> None:
        probs.append(checks.fail(ws, "materials.groups_shape", case, text))
    if not isinstance(gs, list) or not all(isinstance(g, dict) and isinstance(g.get("files"), list) for g in gs):
        bad("groups", '"groups" is a list of {"id": "<name>", "files": ["<rewrite file, or a directory/>", ...]}')
        return probs
    rw = materials.rewrites(ws)
    ids = [str(g.get("id") or "") for g in gs]
    for i in ids:
        if not i or slug(i) != i or "." in i:
            bad(i or "groups", f"groups: id {i!r}: letters, digits, - and _ only (it names the units rw.<id>, rv.<id>)")
    if dup := sorted({i for i in ids if ids.count(i) > 1}):
        bad("groups", f"groups: ids listed twice: {dup}")
    for g in gs:
        for x in g["files"]:
            x = str(x)
            if not any(covers(x, f) for f in rw):
                bad(x, f"groups: {g.get('id')}: {x} names no `rewrite` file of the plan")
    got = materials.answer_groups(ws, gs)
    where: dict[str, list[str]] = {}
    for g, fs in got.items():
        for f in fs:
            where.setdefault(f, []).append(g)
    if twice := {f: g for f, g in where.items() if len(g) > 1}:
        bad("groups", "groups: rewrite files in more than one group: "
            + "; ".join(f"{f} ({', '.join(g)})" for f, g in list(twice.items())[:10]))
    if left := sorted(set(rw) - set(where)):
        bad("groups", f"groups: {len(left)} rewrite files are in no group: {left[:20]}")
    return probs


def _code_owned(ws: Workspace) -> dict[str, str]:
    try:
        owners, _ = ownership(ws, moduletree.tree(ws), strict=False)
        return owners
    except Exception:  # noqa: BLE001
        return {}


def _plan_digest(ws: Workspace) -> str:
    p = materials.plan_path(ws)
    return file_sha(p, 16) if p.is_file() else ""


def groups(ws: Workspace) -> dict[str, list[list[str]]]:
    """Rewrite group id -> [[source, target], ...]: the surveyor's groups, else the kit's draft (a line of the
    warnings); made again when plan.json changes."""
    p = materials.mdir(ws) / "groups.json"
    key = _plan_digest(ws)
    old = read_json(p, default={}) if p.is_file() else {}
    if isinstance(old, dict) and old.get("plan") == key and isinstance(old.get("groups"), dict):
        return old["groups"]
    d = read_json(materials.plan_path(ws), default={})
    gs = d.get("groups") if isinstance(d, dict) else None
    with checks.capture():                 # its advice was the plan check's; here only whether it reads
        readable = gs is not None and not _group_problems(ws, gs)
    if readable:
        rw = materials.rewrites(ws)
        out = {g: [[f, rw[f]] for f in fs] for g, fs in materials.answer_groups(ws, gs).items() if fs}
        how = "agent"
    else:
        out, how = materials.draft_groups(ws), "draft"
        if out:
            trust.record(ws, materials.PHASE, "plan:groups",
                         [(f"the plan gives no rewrite groups: the kit's draft is used (the README alone, the rest by "
                           f"directory up to {materials.budget_chars(ws)} characters)")],
                         next="one writer per draft group", action="draft", kind="materials.groups_draft")
    write_json(p, {"plan": key, "from": how, "groups": out})
    return out


def broken_links(ws: Workspace, rel: str) -> tuple[list[str], list[str]]:
    """Relative links and images in a target md/html file: (missing, pointing at a regenerate path)."""
    p = ws.target / rel
    if p.suffix.lower() not in (".md", ".markdown", ".html", ".htm", ".rst", ".txt") or not p.is_file():
        return [], []
    planned = {r["target"] or r["src"]: r["verdict"] for r in materials.resolved(ws)}
    regen = set(materials.regenerated(ws))
    missing, later = [], []
    text = re.sub(r"(?s)```.*?```|`[^`\n]*`", "", p.read_text(errors="replace"))   # code holds examples, not links
    for m in _LINK.finditer(text):
        link = (m.group(1) or m.group(2) or "").strip()
        if not link or re.match(r"^([a-zA-Z][\w+.-]*:|#|//|\{|\$)", link):
            continue
        path = link.split("#", 1)[0].split("?", 1)[0]
        if not path:
            continue
        q = (Path(rel).parent / path) if not path.startswith("/") else Path(path.lstrip("/"))
        q = Path(*[x for x in q.parts if x != "."])
        parts: list[str] = []
        for x in q.parts:
            if x == "..":
                if parts:
                    parts.pop()
            else:
                parts.append(x)
        t = "/".join(parts)
        if (ws.target / t).exists():
            continue
        if t in regen or any(under_any(r, [t]) for r in regen):
            later.append(link)
        elif planned.get(t) in ("copy", "rewrite") or any(under_any(k, [t]) and v in ("copy", "rewrite")
                                                          for k, v in planned.items()):
            continue            # another group writes it; the report checks again at the end
        else:
            missing.append(link)
    return sorted(set(missing)), sorted(set(later))


def stray(ws: Workspace) -> list[str]:
    """New files in the target that no materials unit makes (e.g. output of a command an agent ran there).
    The target was committed at `tak restore`, so anything new since then is someone's side effect."""
    planned = {r["target"] for r in materials.resolved(ws) if r["verdict"] in ("copy", "rewrite")}
    news = [p for p, c in tfiles.status(ws).items() if c == "??"]      # not a build's output: that is nobody's stray
    return sorted(f for f in news if f not in planned)


# ---------------------------------------------------------------- verify units
def verify_unit(ws: Workspace, uid: str) -> dict:
    if uid == materials.PLAN:
        return verify_plan(ws)
    if uid == materials.MANIFEST:
        return _verify_manifest(ws)
    kind, g = uid.split(".", 1) if "." in uid else (uid, "")
    pairs = groups(ws).get(g)
    if pairs is None:
        return ws.write_receipt(materials.PHASE, uid, False, {"errors": [f"unknown materials unit {uid}"]})
    if kind in (materials.REWRITE, materials.FIX):
        return _verify_rewrite(ws, uid, pairs)
    if kind in (materials.REVIEW, materials.REVIEW2):
        return _verify_review(ws, uid, pairs)
    return ws.write_receipt(materials.PHASE, uid, False, {"errors": [f"unknown materials unit {uid}"]})


def _verify_rewrite(ws: Workspace, uid: str, pairs: list[list[str]]) -> dict:
    probs, later = [], []
    for src, tgt in pairs:
        p = ws.target / tgt
        if not p.is_file() or not p.read_text(errors="replace").strip():
            probs.append(f"{tgt}: missing or empty (rewrite of {src})")
            continue
        miss, lat = broken_links(ws, tgt)
        for x in miss:               # a regex's reading of the links: advice (REPORT.md lists them too)
            checks.fail(ws, "materials.links", tgt, f"{tgt}: link to a file that is not in the target: {x}", unit=uid)
        later += [f"{tgt}: {x}" for x in lat]
    probs += _stray_errors(ws)
    return ws.write_receipt(materials.PHASE, uid, not probs, {"errors": probs, "files": [t for _, t in pairs],
                                                    "links_to_regenerate": later})


def _stray_errors(ws: Workspace) -> list[str]:
    st = stray(ws)
    return [(f"new files in the target that no doc unit makes (output of a command run there?); delete them and run "
            f"commands in a temp directory: {st[:20]}")] if st else []


def _head(ws: Workspace) -> str:
    try:
        return git.git(ws.target, "rev-parse", "HEAD", check=False) or ""
    except Exception:  # noqa: BLE001
        return ""


def needs_baseline(ws: Workspace) -> bool:
    """The unit `manifest` is still to be sent and the target's build has not been measured on this code yet: the job
    `tak materials baseline` comes first, so its check can tell a build it broke from one that was broken already."""
    return (materials.has_manifest(ws) and bool(ws.profile.target.check.strip()) and build_before(ws) is None
            and ws.receipt(materials.PHASE, materials.MANIFEST) is None and not ws.attempts(materials.PHASE, materials.MANIFEST))


def build_before(ws: Workspace) -> dict | None:
    """The target's build as the code step left it (`tak materials baseline`), or None: not measured, or measured on
    another commit (the fix loop ran again since, and `tak restore` committed its code)."""
    d = read_json(materials.before_path(ws), default={})
    return d if isinstance(d, dict) and d and d.get("head") == _head(ws) else None


def baseline(ws: Workspace) -> dict:
    """Build the target before the manifest is changed (a job: a build may take long) and keep what it gave."""
    res = build(ws)
    rec = {"head": _head(ws), "ok": res["ok"], "files": sorted(file_errors(res)), "at": now(),
           **({"fatal": res["fatal"]} if res.get("fatal") else {}), **({"log": res["log"]} if res.get("log") else {})}
    write_json(materials.before_path(ws), rec)
    return rec


def _broken_before(ws: Workspace, res: dict) -> dict | None:
    """The build failed after the manifest change; the measure taken before it, when it shows the build was broken
    already and this failure is no sign of the manifest's own: the manifest file has no error, and the tool did not
    stop before it compiled anything (no error in a file now, where there were some before). None: the failure is
    the manifest's."""
    before = build_before(ws)
    if not before or before.get("ok") is not False or before.get("fatal") or res.get("fatal"):
        return None
    now_files = set(file_errors(res))
    if canon(ws.profile.target.manifest) in now_files or (before.get("files") and not now_files):
        return None
    return before


def _verify_manifest(ws: Workspace) -> dict:
    cmd = ws.profile.target.check
    if not materials.has_manifest(ws):
        return ws.write_receipt(materials.PHASE, materials.MANIFEST, True, {"errors": [], "note": "no target manifest"})
    if not cmd.strip():                 # not checked, and the ledger says so (never a silent pass)
        trust.record(ws, materials.PHASE, materials.MANIFEST, [NO_BUILD], next="the manifest change is not checked by a build",
                     not_run=True, kind="materials.manifest_unchecked")
        return ws.write_receipt(materials.PHASE, materials.MANIFEST, True, {"errors": []})
    res = build(ws)
    if res["ok"]:
        return ws.write_receipt(materials.PHASE, materials.MANIFEST, True, {"errors": []})
    if before := _broken_before(ws, res):
        files = before.get("files") or []
        trust.record(ws, materials.PHASE, materials.MANIFEST,
                     [f"`{cmd}` failed before the manifest change too, on the code the test-fix loop left"
                      + (f" (errors in {len(files)} files: {', '.join(files[:10])}{' ...' if len(files) > 10 else ''})"
                         if files else "")],
                     next="the manifest change is taken; the build's own failure is delivered as it is (REPORT.md)",
                     action="accepted", kind="materials.build_broken_before")
        return ws.write_receipt(materials.PHASE, materials.MANIFEST, True, {"errors": [], "build_broken_before": files[:50],
                                                          **({"log": res["log"]} if res.get("log") else {}),
                                                          **({"log_before": before["log"]} if before.get("log")
                                                             else {})})
    text = "\n".join(res.get("errors_in_scope") or []) or res.get("raw_tail") or problem_text(res)
    rec = {"id": res["log"]} if res.get("log") else None
    errs = [f"`{cmd}` failed after the manifest change:\n{logs.excerpt(text, 2000, rec, ws)}"]
    return ws.write_receipt(materials.PHASE, materials.MANIFEST, False, {"errors": errs})


def _verify_review(ws: Workspace, uid: str, pairs: list[list[str]]) -> dict:
    d = read_json(materials.review_path(ws, uid), default=None)
    fs = d.get("files") if isinstance(d, dict) else None
    if not isinstance(fs, dict):
        return ws.write_receipt(materials.PHASE, uid, False,
                                {"errors": [f'{materials.review_path(ws, uid)} must hold {{"files": {{"<target>": {{...}}}}}}']})
    probs = []
    for _, tgt in pairs:
        v = fs.get(tgt)
        if not isinstance(v, dict) or not isinstance(v.get("ok"), bool) or not isinstance(v.get("problems", []), list):
            probs.append(f'{tgt}: needs {{"ok": true|false, "problems": [...]}}')
        elif not v["ok"] and not v.get("problems"):
            probs.append(f"{tgt}: ok is false: list the problems")
        elif v["ok"] and v.get("problems"):
            probs.append(f"{tgt}: ok is true but problems are listed")
    probs += _stray_errors(ws)
    return ws.write_receipt(materials.PHASE, uid, not probs, {"errors": probs})


# ---------------------------------------------------------------- report
def section(ws: Workspace) -> list[str]:
    if not materials.plan_path(ws).exists():
        return []
    ks = materials.kept(materials.inventory(ws))
    out = ["## Materials", "", "Files in the source that are not code (README, docs, licence, images, ...)"
           + (f", and {len(ks)} files that the analysis said stay as they are and that no code step put in the target "
              f"({materials.kept_counts(ks)})." if ks else "."), ""]
    if not ws.is_done(materials.PHASE, materials.PLAN):
        errs = (ws.receipt(materials.PHASE, materials.PLAN) or {}).get("errors", [])
        return out + [f"The plan was not verified, so nothing was carried over: {errs[:5]}", ""]
    rs = materials.resolved(ws)
    count = materials.verdict_counts(rs)
    out += [", ".join(f"{v}: {n}" for v, n in count.items() if n) + f" (of {len(rs)} files).", "",
            "| source | verdict | target | files | reason |", "|---|---|---|---|---|"]
    per = {}
    for r in rs:
        per.setdefault(r["entry"], []).append(r)
    for e in materials.entries(ws):
        p = str(e["path"])
        if p not in per:
            continue
        tgt = str(e.get("target") or p) if e.get("verdict") in ("copy", "rewrite", "by_code") else "—"
        out.append(f"| `{p}` | {e['verdict']} | {tgt if tgt == '—' else f'`{tgt}`'} | {len(per[p])} | "
                   f"{str(e.get('reason', '')).replace('|', '/')[:200]} |")
    regen = [e for e in materials.entries(ws) if e.get("verdict") == "regenerate" and str(e["path"]) in per]
    if regen:
        out += ["", "### For you to do", "",
                "These files were made by a tool, not written by hand. The migration does not remake them:"]
        out += [f"- `{e['path']}` (made by {e.get('made_by')}): {e.get('how')}" for e in regen]
    left, notes = [], []
    for g, pairs in groups(ws).items():
        if not ws.is_done(materials.PHASE, f"{materials.REWRITE}.{g}") and not ws.is_done(materials.PHASE, f"{materials.FIX}.{g}"):
            left.append(f"- rewrite group `{g}` failed its checks: " + ", ".join(f"`{t}`" for _, t in pairs[:5]))
        lr = materials.last_review(ws, g)
        if lr is None:
            notes.append(f"- group `{g}`: not reviewed")
            continue
        for t, ps in lr[1].items():
            left += [f"- `{t}`: {x}" for x in ps[:5]]
    written = [r["target"] for r in rs if r["verdict"] in ("copy", "rewrite")]
    broken, later = [], []
    for t in written:
        m, lat = broken_links(ws, t)
        broken += [f"- `{t}`: `{x}`" for x in m]
        later += [f"- `{t}`: `{x}`" for x in lat]
    if left or notes:
        out += ["", "### Problems the review found that are still there", ""] + left + notes
    if broken:
        out += ["", "### Broken links", ""] + broken
    if st := stray(ws):
        out += ["", "### New files no doc unit made (left by a command run in the target; check them)", ""] + \
               [f"- `{f}`" for f in st[:50]]
    if later:
        out += ["", "### Links to files you make later (see above)", ""] + later
    return out + [""]


def status(ws: Workspace) -> dict:
    if not materials.plan_path(ws).exists():
        return {}
    rs = materials.resolved(ws)
    return {"files": len(materials.inventory(ws)["files"]), **materials.verdict_counts(rs),
            "groups": len(groups(ws)) if ws.is_done(materials.PHASE, materials.PLAN) else 0}
