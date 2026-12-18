"""The frozen decisions of the dependency step (tak/source/deps.py): `approve` (the review stop: changed decisions
are verified again), then `freeze`, which writes what the steps after read:

  deps.lock.json            the lock: each source package's decision, the target's packages they chose (deps.assemble)
  DEPS.md                   the decisions in words, the rules every unit follows (`render`; a draft before the
                            review: `preview`)
  DROPPED.md                what no unit needs to read: the packages dropped at listing, each with its reason, and
                            the names that are no package (`render_dropped`)
  specs/<pkg>.md            each facade's spec: its used surface, probes, the slice to translate (`render_spec`)
  vendor/<pkg>/             the installed source of a `translate` decision's slice (`_vendor`)

`summary` is the short text the reviewer reads in the session.
"""

from __future__ import annotations

import shutil
from pathlib import Path

from tak.core.util import now, read_json, rmtree, write_json
from tak.run.ws import Workspace
from tak.source import deps
from tak.source.depscan import PHASE
from tak.testing import unmeasured


def render(ws: Workspace, lock: dict, draft: bool) -> str:
    pk = lock["packages"]
    w = ws.profile.target.pkg_word                      # the target's packages: Rust crates, npm packages...
    facades = [n for n, p in pk.items() if p["facade_node"]]
    s = ["# Third-party dependencies — decisions of this run (every unit follows them)", ""]
    if draft:
        s += [f"> **DRAFT — waiting for review.** Edit `{deps.deps_dir(ws)}/decisions/*.json` if needed, then run",
              f"> `tak deps approve --ws {ws.root}` (changed decisions are re-verified).", ""]
    s += [f"{len(pk)} source packages, {len(facades)} facades, {len(lock['target_packages'])} {w}s. Mode: {lock['mode']}.", "",
          "## Rules", "",
          *([f"1. This run allows no {w} at all (std_only): manifests depend only on the workspace's own {w}s, the",
             "   lockfile lists workspace members only. `tak verify` rejects anything else."]
            if lock.get("std_only") else
            [f"1. Manifests may only depend on the {w}s in the table below, ROOT `extra_packages`, and workspace path",
             "   dependencies. `tak verify` rejects anything else."]),
          f"2. A {w} marked *facade-only* may be used only inside its facade module (`{deps.FACADE_ROOT}.<package>`).",
          f"   All other code calls the facade's public API, never the {w}.",
          "3. Facades with I/O read their base URL / keys from the listed env vars, so tests can point them at a stub.",
          "4. Follow the conventions below for frameworks, the async runtime and errors.", "",
          "## Packages", "", f"| package | category | strategy | {w}s | facade | io | note |", "|---|---|---|---|---|---|---|"]
    for n, p in sorted(pk.items()):
        crates = ", ".join(c["name"] for c in deps.chosen(p)) or "—"
        if deps._listed_drop(p):
            continue
        note = "FALLBACK" if p["fallback"] else ("test-only" if p["test_only"] else ("not imported" if not p["imported"] else ""))
        note += (" " if note else "") + ("added by the dep-lister" if p.get("listed_by") == "agent" else "")
        s.append(f"| {n} | {p.get('category')} | {p.get('strategy')} | {crates} | {p['facade_node'] or '—'} | "
                 f"{p.get('io', 'none')}{(' (' + ', '.join(p.get('env', [])) + ')') if p.get('env') else ''} | {note} |")
    # What every unit reads holds what a unit acts on. The packages dropped at listing and the names that are no
    # package are a line each here and whole in DROPPED.md; the gaps of a package behind a facade are in the facade's
    # spec, which the unit that writes the facade reads. On a project of 174 packages this file was 145 KB, 108 KB
    # of it such gaps and 22 KB the dropped packages, and each of some 700 agents read it whole: a fifth to two
    # fifths of everything it read, the code it had to translate a tenth at most.
    listed = sorted(n for n, p in pk.items() if p.get("by") == deps.LISTER)
    if listed:
        s += ["", (f"Dropped at listing ({len(listed)}; the code never imports them, or only its tests do): each "
                   f"with its reason in `{deps.dropped_md(ws)}`.")]
    added = sorted(n for n, p in pk.items() if p.get("listed_by") == "agent")
    if added:
        s += ["", f"Packages the rules missed, added by the dep-lister ({len(added)}): " + ", ".join(added)]
    inv = read_json(deps.inventory_path(ws), default={})
    if inv.get("not_packages"):
        s += ["", (f"Not packages ({len(inv['not_packages'])}; the rules took them for one): listed in "
                   f"`{deps.dropped_md(ws)}`.")]
    s += ["", f"## Allowed {w}s", "", f"| {w} | version | features | used for | facade-only in |", "|---|---|---|---|---|"]
    for c, spec in sorted(lock["target_packages"].items()):
        feats = ", ".join(spec["features"]) + ("" if spec["default_features"] else " (no default)")
        s.append(f"| {c} | {spec['version']} | {feats or '—'} | {', '.join(spec['used_by'])} | "
                 f"{', '.join(lock['facade_packages'].get(c, [])) or '— (free to use)'} |")
    s += ["", "## Conventions", ""]
    conv = deps.conventions_md(ws)
    if conv.exists():
        s.append(conv.read_text().strip())
    else:
        s += [f"### {n}\n{p['conventions'].strip()}\n" for n, p in sorted(pk.items()) if p.get("conventions", "").strip()]
    gaps = [(n, g) for n, p in sorted(pk.items()) if not p["facade_node"] for g in p.get("gaps", [])]
    if gaps:
        s += ["", "## Behaviour gaps to handle", ""] + [f"- **{n}**: {g}" for n, g in gaps]
    behind = sum(len(p.get("gaps", [])) for p in pk.values() if p["facade_node"])
    s += ["", f"Per-facade specs: `{deps.deps_dir(ws) / 'specs'}/<package>.md`"
              + (f" (each lists the behaviour gaps its facade handles: {behind} in all)." if behind else ".")]
    return "\n".join(s) + "\n"


def render_dropped(ws: Workspace, lock: dict) -> str:
    """DROPPED.md: the packages the dep-lister dropped, each with its reason, and the names the rules took for a
    package. For the person who reviews the decisions; no unit's work depends on it."""
    pk = lock["packages"]
    listed = sorted((n, p) for n, p in pk.items() if p.get("by") == deps.LISTER)
    s = ["# Third-party dependencies: what was left out at listing", "",
         f"## Dropped at listing ({len(listed)}; the code never imports them, or only its tests do)", ""]
    s += [f"- **{n}**: {p.get('rationale', '').removeprefix(deps.LISTER + ': ')}" for n, p in listed]
    inv = read_json(deps.inventory_path(ws), default={})
    if inv.get("not_packages"):
        s += ["", f"## Not packages ({len(inv['not_packages'])}; the rules took them for one)", ""]
        s += [f"- **{x['name']}**: {x.get('why', '')}" + (f" ({', '.join(x['at'][:3])})" if x.get("at") else "")
              for x in inv["not_packages"]]
    return "\n".join(s) + "\n"


def render_spec(ws: Workspace, name: str, p: dict, entry: dict) -> str:
    w = ws.profile.target.pkg_word
    s = [f"# Facade `{p['facade_node']}` — source package `{name}`", "",
         f"- Strategy: **{p.get('strategy')}** ({p.get('category')})",
         f"- {w[:1].upper() + w[1:]}s: {', '.join(c['name'] + ' ' + c['version'] for c in deps.chosen(p)) or 'none'}",
         f"- I/O: {p.get('io', 'none')}" + (f"; read base URL / keys from env: {', '.join(p['env'])}" if p.get("env") else ""),
         f"- Source files that use it: {len(entry['files'])} ({entry['n_sites']} uses)",
         "", "Implement ONLY the surface below, shaped the way the source uses it. Callers depend on this module,",
         f"never on the {w}s directly.", "", f"Rationale: {p.get('rationale', '').strip()}", "",
         "## Used surface", "", "| source symbol | uses | target | notes |", "|---|---|---|---|"]
    counts = {x["symbol"]: x["count"] for x in entry.get("surface", [])}
    for x in p.get("surface", []):
        s.append(f"| `{x['symbol']}` | {counts.get(x['symbol'], '')} | {x.get('target', '')} | {x.get('notes', '')} |")
    if p.get("gaps"):
        s += ["", "## Behaviour gaps", ""] + [f"- {g}" for g in p["gaps"]]
    rec = deps.recorded_path(ws, name)
    pf = deps.probe_files(ws, name)
    if pf:
        s += ["", "## Probes (behaviour recorded from the real library — the oracle)", ""]
        s += [f"- `{f}`" for f in pf]
        if rec.exists():
            s.append(f"- recorded output: `{rec}`")
    if p.get("strategy") == "translate" and p.get("slice"):
        s += ["", "## Source to translate", "", f"Vendored copy: `{deps.vendor_dir(ws, name)}`", ""]
        s += [f"- `{f}`" for f in p["slice"].get("files", [])]
        if p["slice"].get("symbols"):
            s.append(f"- symbols needed: {', '.join(p['slice']['symbols'])}")
    ex = [(x["symbol"], e) for x in entry.get("surface", [])[:20] for e in x.get("examples", [])[:1]]
    if ex:
        s += ["", "## Example call sites (source)", "", "```"] + [e for _, e in ex] + ["```"]
    return "\n".join(s) + "\n"


def summary(ws: Workspace) -> str:
    """The short text a reviewer reads in the session: one line per package, hand-rewrite fallbacks first."""
    pk = deps.assemble(ws)["packages"]

    def crates(p: dict) -> str:
        cs = deps.chosen(p)
        return (", ".join(str(c.get("name", c)) if isinstance(c, dict) else str(c) for c in cs)
                or f"no {ws.profile.target.pkg_word}")
    rows = sorted(pk.items(), key=lambda kv: (not kv[1].get("fallback"), kv[0]))
    lines = [f"{len(pk)} third-party packages:"]
    lines += [f"- `{n}`: {p.get('strategy')} → {crates(p)}{' (facade)' if p.get('facade_node') else ''}"
              f"{' — FALLBACK: no verified decision, hand rewrite' if p.get('fallback') else ''}"
              for n, p in rows[:40]]
    return "\n".join(lines + ([f"... and {len(rows) - 40} more (see DEPS.md)"] if len(rows) > 40 else []))


def preview(ws: Workspace) -> Path:
    """Draft DEPS.md for the human review stop."""
    lock = deps.assemble(ws)
    deps.deps_md(ws).write_text(render(ws, lock, draft=True))
    deps.dropped_md(ws).write_text(render_dropped(ws, lock))
    return deps.deps_md(ws)


def _vendor(ws: Workspace, name: str, p: dict) -> list[str]:
    env = deps.env_info(ws) or {}
    sp = Path(env["site_packages"]) if env.get("site_packages") else None
    missing = []
    d = deps.vendor_dir(ws, name)
    if d.exists():
        rmtree(d)
    for f in p["slice"].get("files", []):
        src = sp / f if sp else None
        if src and src.is_file():
            (d / f).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, d / f)
        else:
            missing.append(f)
    return missing


def freeze(ws: Workspace) -> dict:
    lock = deps.assemble(ws)
    pk = deps.packages(ws)
    for n, p in lock["packages"].items():
        if p.get("strategy") == "translate" and p.get("slice"):
            miss = _vendor(ws, n, p)
            files = [f for f in p["slice"].get("files", []) if f not in miss]
            p["vendor"] = {"dir": str(deps.vendor_dir(ws, n)), "files": files, "missing": miss,
                           "bytes": sum((deps.vendor_dir(ws, n) / f).stat().st_size for f in files)}
        if p["facade_node"]:
            deps.spec_md(ws, n).parent.mkdir(parents=True, exist_ok=True)
            deps.spec_md(ws, n).write_text(render_spec(ws, n, p, pk[n]))
    write_json(deps.lock_path(ws), lock)
    deps.deps_md(ws).write_text(render(ws, lock, draft=False))
    deps.dropped_md(ws).write_text(render_dropped(ws, lock))
    unmeasured.note(ws)                         # the package checks have a lock to check against now
    st = deps.state(ws)
    st["frozen"] = now()
    ws.save()
    return {"ok": True, "packages": len(lock["packages"]), "target_packages": len(lock["target_packages"]),
            "facades": sum(1 for p in lock["packages"].values() if p["facade_node"]), "lock": str(deps.lock_path(ws))}


def approve(ws: Workspace) -> dict:
    if deps.lock_path(ws).exists():
        return {"ok": True, "already_frozen": True}
    pk = deps.packages(ws)
    errors: dict[str, list[str]] = {}
    changed = False
    for n, d, how in deps.decision_states(ws, pk):
        if how == "missing":
            errors[n] = ["missing decision"]
        elif how == "fallback":
            if (e := deps.check_decision(ws, d, pk[n])):
                errors[n] = e
        elif how == "changed":
            changed = True
            r = deps.verify_dep(ws, n)
            if not r["ok"]:
                errors[n] = r["errors"]
    if not errors and (changed or not ws.is_done(PHASE, deps.CONSOLIDATE)):
        r = deps.verify_consolidate(ws)
        if not r["ok"]:
            errors[deps.CONSOLIDATE] = r["errors"]
    if errors:
        return {"ok": False, "errors": errors, "fix": "fix the decisions and run `tak deps approve` again"}
    deps.state(ws)["approved"] = now()
    ws.save()
    return {**freeze(ws), "approved": True}


def review(ws: Workspace) -> dict:
    """The review action for the dependency decisions; `tak review` prints the same summary."""
    root = ws.root
    md = preview(ws)
    return {"action": "review", "kind": "deps", "file": str(md), "summary": summary(ws),
            "decisions": [str(deps.deps_dir(ws) / "decisions") + "/<package>.json"],
            "verify": f"tak verify dep <package> --ws {root}", "approve": f"tak deps approve --ws {root}",
            "why": "review the third-party dependency decisions"}
