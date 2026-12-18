"""Third-party dependency phase: inventory, per-package decisions, checks, freeze.

.tak/deps/
  draft.json                the rules' draft of the third-party packages and their used surface (tak, depscan.py)
  list.json                 the full list: each package of the draft answered, the ones the rules missed added
                            (dep-lister agent; checked by verify_list)
  inventory.json            the final list with its used surface, written from the draft and list.json (tak)
  env.json, source_env/     scratch copy of the source + its installed packages, for probes (tak)
  decisions/<pkg>.json      one decision per package (dep-resolver agent; schema in validate_decision)
  spikes/<pkg>/             the agent's spike: its entry file (a target with a spike_template), or a whole
                            small project calling each used API of the chosen packages (agent)
  spikes/_combined/         combined spike (dep-architect; optional when the template has a stub)
  probes/<pkg>/*            source-language scripts calling the real library (agent)
  probes/<pkg>/recorded.json  their recorded output (tak)
  CONVENTIONS.md            shared runtime / error style / framework conventions (dep-architect)
  build/                    spike projects tak builds (tak)
  deps.lock.json, DEPS.md, DROPPED.md, specs/<pkg>.md, vendor/<pkg>/   written on freeze (tak, tak/phases/deps/depsmd.py)
Unit ids: `list` for the lister, `dep.<package>` per package, `consolidate` for the architect. Receipts live in phase `deps`.
Facades are synthetic tree nodes: `deps` (parent of all) and `deps.<package>` (see tree_extra).
The spike's build is tak/source/depspike.py; the review stop, the freeze and DEPS.md are tak/phases/deps/depsmd.py.
"""

from __future__ import annotations

import glob
import hashlib
import json
import tempfile
from pathlib import Path

from tak.core import checks, evidence, itemcheck, logs
from tak.core.util import (
    PLUGIN_ROOT,
    NotJson,
    TakError,
    now,
    read_json,
    rmtree,
    run,
    run_caught,
    slug,
    write_json,
)
from tak.run import hints, sandbox, trust
from tak.run.ws import Workspace
from tak.source import analyze, depspike
from tak.source.depscan import PHASE, build_inventory, norm_pkg, package_entry

# `keep`: the package stays a package of the old language and the facade calls it through that language (a run whose
# callers stay in the old language and hand the package's own objects in and out). It names no target package of
# its own right, so a std_only run may choose it with `"packages": []`.
STRATEGIES = ("std", "swap", "shim", "binding", "keep", "translate", "rewrite", "drop")
FACADE_STRATEGIES = ("swap", "shim", "binding", "keep", "translate", "rewrite")
PACKAGE_STRATEGIES = ("swap", "shim", "binding")
IO_KINDS = ("none", "network", "llm", "process")
FACADE_ROOT = "deps"


# ---------------------------------------------------------------- paths
def deps_dir(ws: Workspace) -> Path:
    return ws.tak / "deps"


def inventory_path(ws: Workspace) -> Path:
    return deps_dir(ws) / "inventory.json"


def draft_path(ws: Workspace) -> Path:
    return deps_dir(ws) / "draft.json"


def list_path(ws: Workspace) -> Path:
    return deps_dir(ws) / "list.json"


def decision_path(ws: Workspace, name: str) -> Path:
    return deps_dir(ws) / "decisions" / f"{slug(name)}.json"


def spike_dir(ws: Workspace, name: str) -> Path:
    return deps_dir(ws) / "spikes" / slug(name)


def probes_dir(ws: Workspace, name: str) -> Path:
    return deps_dir(ws) / "probes" / slug(name)


def recorded_path(ws: Workspace, name: str) -> Path:
    return probes_dir(ws, name) / "recorded.json"


def lock_path(ws: Workspace) -> Path:
    return deps_dir(ws) / "deps.lock.json"


def deps_md(ws: Workspace) -> Path:
    return deps_dir(ws) / "DEPS.md"


def dropped_md(ws: Workspace) -> Path:
    return deps_dir(ws) / "DROPPED.md"


def conventions_md(ws: Workspace) -> Path:
    return deps_dir(ws) / "CONVENTIONS.md"


def spec_md(ws: Workspace, name: str) -> Path:
    return deps_dir(ws) / "specs" / f"{slug(name)}.md"


def vendor_dir(ws: Workspace, name: str) -> Path:
    return deps_dir(ws) / "vendor" / slug(name)


def env_info(ws: Workspace) -> dict | None:
    p = deps_dir(ws) / "env.json"
    return read_json(p, default=None)


def ready_env(ws: Workspace) -> dict | None:
    """The source env, after the source profile's env_refresh put back what a later install may have undone (an
    agent's `npm install` in the copy removed the package's own link: every snippet failed, superstruct)."""
    env = env_info(ws)
    cmd = ws.profile.source.env_refresh
    if env and env.get("ok") and cmd and Path(env.get("src", "")).is_dir():
        r = run(cmd.format(env=env["env"], src=env["src"], kit=PLUGIN_ROOT), cwd=Path(env["src"]).parent, shell=True,
                timeout=600, env=ws.profile.source.run_env)
        if (out := (r.stdout + r.stderr).strip()) or r.returncode:
            (ws.tak / "logs").mkdir(parents=True, exist_ok=True)
            with open(ws.tak / "logs" / "deps_env.log", "a") as log:
                log.write(f"\n[{now()}] env_refresh (exit {r.returncode}): {out[-2000:]}\n")
    return env


PREFIX = "dep."             # + a package: the unit that decides it
CONSOLIDATE = "consolidate"  # the unit that checks the decisions together (dep-architect)


def uid(name: str) -> str:
    return f"{PREFIX}{name}"


def facade_node(name: str) -> str:
    return f"{FACADE_ROOT}.{name}"


def state(ws: Workspace) -> dict:
    return ws.state.setdefault("deps", {})


def std_only(ws: Workspace) -> bool:
    """The run allows the target's standard library only (config std_only): no package from outside the workspace."""
    return bool(ws.top.config.get("std_only"))


STD_ONLY_STRATEGIES = tuple(s for s in STRATEGIES if s not in PACKAGE_STRATEGIES)


# ---------------------------------------------------------------- inventory / env
def _inventory(ws: Workspace, force: dict[str, str] | None = None) -> dict:
    """What the rules see (depscan.py): each source language's scanner, then the libraries the analysis found."""
    # the code the run builds and the tests it translates or keeps, by the analysis's roles (a module: its own);
    # before the roles, every file outside dependency and build folders (depscan.build_inventory)
    code = analyze.base.files_with(ws, "migrate")
    only = set(code) | set(analyze.base.test_files(ws, "translate", *analyze.base.KEPT_STRATEGIES)) if code else None
    mine = only if ws.module else None
    inv = None
    if hints.off(ws):                        # no scanner draft: only the libraries the analysis found (tak/run/hints.py)
        inv = {"at": now(), "scanner": "", "files_scanned": 0, "local": [], "stdlib": [], "errors": [], "packages": []}
    for side in [] if inv else ws.profile.sides:     # each source language with its own scanner (a mixed module)
        one = build_inventory(ws.source, side, now(), lambda f: analyze.base.is_test(ws, f), only=only, force=force,
                              include_dirs=analyze.links.include_dirs(ws))
        if inv is None:
            inv = one
        else:
            have = {p["name"] for p in inv["packages"]}
            inv["packages"] += [p for p in one["packages"] if p["name"] not in have]
            inv["errors"] = inv.get("errors", []) + one.get("errors", [])
    known = {norm_pkg(p["name"]) for p in inv["packages"]}
    copy = {name: path for path, name in analyze.base.vendored_libraries(ws).items()}
    for name, ev in sorted(analyze.base.libraries(ws).items()):
        if mine is not None and ev.partition(":")[0].strip() not in mine:
            continue                         # another module's library
        if norm_pkg(name) not in known:      # e.g. a quoted `#include "zlib.h"` the scanner took for a local header
            inv["packages"].append(package_entry(name, imported=True, evidence=ev))
        if name in copy:                     # a copy in the repo the package replaces (vendored-plan.md 4.4 b)
            for p in inv["packages"]:
                if norm_pkg(p["name"]) == norm_pkg(name):
                    p["vendored"] = copy[name]
    return inv


def scan(ws: Workspace) -> dict:
    """The rules' draft (draft.json). Each package's `draft_action` is what the old rule decided with no agent:
    `drop` for one the code never imports (a transitive pin, a tool) or only tests use, unless the analysis names it
    as a library the code uses; else `resolve`. The dep-lister answers every package (list.json)."""
    inv = _inventory(ws)
    used = {norm_pkg(n) for n in analyze.base.libraries(ws)}
    for p in inv["packages"]:
        p["draft_action"] = ("drop" if (not p["imported"] or p["test_only"]) and norm_pkg(p["name"]) not in used
                             else "resolve")
    write_json(draft_path(ws), inv)
    return inv


def inventory(ws: Workspace) -> dict:
    p = inventory_path(ws)
    if not p.exists():
        raise TakError("no dependency inventory yet; run `tak deps scan`")
    return read_json(p)


def packages(ws: Workspace) -> dict[str, dict]:
    return {p["name"]: p for p in inventory(ws)["packages"]}


def installed_dir(prof, env: Path) -> str:
    """The first folder of the recipe's `installed` globs (under {env}) that exists: where the installed packages'
    own code is (Python: site-packages); "" when the recipe names none."""
    for pat in prof.installed or []:
        hits = sorted(glob.glob(pat.replace("{env}", glob.escape(str(env)))))
        if hits:
            return hits[0]
    return ""


def setup_env(ws: Workspace, prof=None) -> dict:
    """Scratch copy of the source with its packages installed, so probes can call the real libraries. `prof`: the
    source side whose `env_setup` runs (default: the run's; a recipe being checked gives its own)."""
    prof = prof or ws.profile.source
    d = deps_dir(ws) / "source_env"
    rec = {"at": now(), "env": str(d / "venv"), "src": str(d / "src"), "site_packages": ""}
    if not prof.env_setup:
        rec.update(ok=True, skipped="pair has no env_setup; probes run with the plain interpreter")
    else:
        for old in (d / "src", d / "venv"):     # a setup tried again (the recipe's check) starts from nothing
            if old.is_symlink() or old.is_file():
                old.unlink()
            elif old.exists():
                rmtree(old)
        sandbox.copy(ws, d / "src")         # writable: an install may rewrite a tracked file (a lock file)
        cmd = prof.env_setup.format(env=d / "venv", src=d / "src", kit=PLUGIN_ROOT)
        log = ws.tak / "logs" / "deps_env.log"
        log.parent.mkdir(parents=True, exist_ok=True)
        r, err = run_caught(cmd, cwd=d, shell=True, timeout=3600, env=prof.run_env)      # a timeout: its words
        ok, out = (False, err) if r is None else (r.returncode == 0, r.stdout + r.stderr)
        log.write_text(f"$ {cmd}\n{out}")
        rec.update(ok=ok, cmd=cmd, log=str(log))
        if not ok:
            rec["error"] = logs.excerpt(out, 3000, where=str(log))
        rec["site_packages"] = installed_dir(prof, d / "venv")
    write_json(deps_dir(ws) / "env.json", rec)
    return rec


# ---------------------------------------------------------------- decisions
def load_decision(ws: Workspace, name: str) -> dict | None:
    p = decision_path(ws, name)
    if not p.exists():
        return None
    try:
        d = read_json(p)
    except NotJson as e:
        return {"_invalid": f"decision is not valid JSON: {e.why}"}
    # another value than an object: validate_decision's own sentence, and no reader after it meets a list
    return d if isinstance(d, dict) else {"_invalid": "decision must be a JSON object"}


def chosen(dec: dict) -> list:
    """A decision's target packages."""
    v = dec.get("packages", [])
    return v if isinstance(v, list) else []


def decision_hash(ws: Workspace, name: str) -> str:
    """Decision + spike + probe sources: any change means the receipt is stale."""
    h = hashlib.sha256()
    files = [decision_path(ws, name)]
    for d in (spike_dir(ws, name), probes_dir(ws, name)):
        if d.exists():
            files += sorted(p for p in d.rglob("*") if p.is_file() and p.name != "recorded.json")
    for f in files:
        if f.exists():
            h.update(str(f.relative_to(deps_dir(ws))).encode())
            h.update(f.read_bytes())
    return h.hexdigest()[:16]


def validate_decision(dec: dict, entry: dict, std_only: bool = False, word: str = "package") -> list[str]:
    """What the steps after read of a decision (the lock, DEPS.md, the facade specs, the vendored slice), and the
    run's std_only (the user's word); `word` is what the target calls one of its packages (the profile's pkg_word).
    How it is written (a reason, the conventions, the env names) is the brief's to ask."""
    if not isinstance(dec, dict):
        return ["decision must be a JSON object"]
    if dec.get("_invalid"):
        return [dec["_invalid"]]
    e: list[str] = []
    name = entry["name"]
    if dec.get("dep") != name:
        e.append(f'"dep" must be "{name}"')
    cat, st, io = dec.get("category"), dec.get("strategy"), dec.get("io", "none")
    if cat not in ("library", "framework"):
        e.append('"category" must be "library" or "framework"')
    if st not in STRATEGIES:
        e.append(f'"strategy" must be one of {", ".join(STRATEGIES)}')
    crates = dec.get("packages", [])
    if not isinstance(crates, list):
        e.append('"packages" must be a list')
        crates = []
    for c in crates:
        if not isinstance(c, dict) or not isinstance(c.get("name"), str) or not c.get("name") \
                or not isinstance(c.get("version"), str) or not c.get("version"):
            e.append(f"each {word} needs a name and a version string: {c}")
        elif not isinstance(c.get("features", []), list) or not isinstance(c.get("default_features", True), bool):
            e.append(f"{word} {c['name']}: features must be a list, default_features a bool")
    if not isinstance(dec.get("facade"), bool):
        e.append('"facade" must be true or false')
    if std_only and (st in PACKAGE_STRATEGIES or crates):
        e.append(f'this run allows no {word} (std_only): the strategy must be one of {", ".join(STD_ONLY_STRATEGIES)}, '
                 'with "packages": []')
    if not isinstance(dec.get("surface"), list) or any(
            not isinstance(s, dict) or not s.get("symbol") or not isinstance(s.get("target"), str)
            for s in dec.get("surface", [])):
        e.append('"surface" must be a list of {"symbol", "target", "notes"}')
    if not isinstance(dec.get("gaps", []), list):
        e.append('"gaps" must be a list of strings')
    if io not in IO_KINDS:
        e.append(f'"io" must be one of {", ".join(IO_KINDS)}')
    env = dec.get("env", [])
    if not isinstance(env, list) or not all(isinstance(x, str) for x in env):
        e.append('"env" must be a list of env var names')
    if not isinstance(dec.get("conventions", ""), str):
        e.append('"conventions" must be a string')
    if not isinstance(dec.get("rationale", ""), str):
        e.append('"rationale" must be a string')
    if st == "translate":
        sl = dec.get("slice")
        if not isinstance(sl, dict) or not sl.get("files") or not isinstance(sl.get("files"), list):
            e.append('strategy "translate" needs "slice": {"files": [paths relative to site-packages], "symbols": [...]}')
    return e


def check_decision(ws: Workspace, dec: dict, entry: dict) -> list[str]:
    """validate_decision with the run's std_only and the target's word for a package."""
    return validate_decision(dec, entry, std_only(ws), ws.profile.target.pkg_word)


def decision_states(ws: Workspace, pk: dict, decs: dict | None = None):
    """Each package of `pk`, in order: (name, its decision, "missing" | "fallback" | "current" | "changed"): no
    decision, the kit's fallback, verified as it is now, changed since it was verified or never verified. Read as it
    is reached (a verify of the one before may come first). `decs`: the decisions, read already (all_decisions)."""
    for n in pk:
        d = load_decision(ws, n) if decs is None else decs.get(n)
        yield n, d, ("missing" if d is None else "fallback" if d.get("fallback")
                     else "current" if decision_current(ws, n) else "changed")


def needs_probes(dec: dict) -> bool:
    return bool(dec.get("facade")) and dec.get("strategy") in FACADE_STRATEGIES and not dec.get("fallback")


# ---------------------------------------------------------------- probes
def probe_files(ws: Workspace, name: str) -> list[Path]:
    d = probes_dir(ws, name)
    exts = ws.profile.source.exts
    return sorted(p for p in d.glob("*") if p.is_file() and any(p.name.endswith(e) for e in exts)) if d.exists() else []


def _run_probe(ws: Workspace, f: Path, dec: dict, env: dict) -> dict:
    cmd_t = ws.profile.source.probe_run
    with tempfile.TemporaryDirectory(prefix="tak-probe-") as tmp:
        cmd = cmd_t.format(env=env.get("env", ""), file=f, tmp=tmp, flags=dec.get("probe_flags", ""))
        r, err = run_caught(cmd, cwd=Path(tmp), shell=True, timeout=300, env=ws.profile.source.run_env)
        if r is None:
            return {"stdout": "", "exit_code": "error", "stderr": err}
        return {"stdout": r.stdout[-20000:], "exit_code": r.returncode, "stderr": r.stderr[-2000:]}


def record_probes(ws: Workspace, name: str, dec: dict) -> tuple[list[str], list[str], int]:
    """Run each probe twice against the real library; record the output (tak owns recorded.json)."""
    files = probe_files(ws, name)
    need = needs_probes(dec) and not dec.get("probes_skipped")
    if not files:
        return ([f"write probes in {probes_dir(ws, name)} (or set \"probes_skipped\" with a reason)"]
                if need else []), [], 0
    if not ws.profile.source.probe_run:
        why = "the source's recipe has no run_program: the probes were not run, so nothing checks the wrapper"
        trust.record(ws, PHASE, uid(name), [why], next="the package's probes are not recorded", not_run=True,
                     kind="deps.probes_not_run")
        return [], [why], 0
    env = ready_env(ws)
    if not env or not env.get("ok"):
        return [], ["source env unavailable (see `tak deps env`): probes not recorded"], 0
    errs, rec = [], {}
    for f in files:
        a = _run_probe(ws, f, dec, env)
        b = _run_probe(ws, f, dec, env)
        if a["exit_code"] != 0:
            errs.append(f"probe {f.name} failed (exit {a['exit_code']}): {a['stderr'][-600:]}")
        elif (a["stdout"], a["exit_code"]) != (b["stdout"], b["exit_code"]):
            errs.append(f"probe {f.name} is not deterministic (two runs differ): sort / fix seeds / drop timestamps")
        rec[f.name] = a
    write_json(recorded_path(ws, name), {"at": now(), "package": name, "probes": rec})
    return errs, [], len(files)


# ---------------------------------------------------------------- verify
def verify_dep(ws: Workspace, name: str) -> dict:
    pk = packages(ws)
    if name not in pk:
        raise TakError(f"unknown package '{name}' (see .tak/deps/inventory.json)")
    entry = pk[name]
    u = uid(name)
    dec = load_decision(ws, name)
    if dec is None:
        return ws.write_receipt(PHASE, u, False, {"errors": [f"missing decision {decision_path(ws, name)}"]})
    errs = check_decision(ws, dec, entry)
    warns: list[str] = []
    detail: dict = {}
    if not errs and chosen(dec):
        sp = depspike.spike_build(ws, deps_dir(ws), f"spike_{name}", chosen(dec), spike_dir(ws, name), unit=u)
        detail["spike"] = sp
        depspike.spike_problems(ws, u, sp, errs, warns)
    if not errs and dec.get("strategy") == "translate":
        env = env_info(ws) or {}
        if env.get("site_packages"):
            sp = Path(env["site_packages"])
            miss = [f for f in dec["slice"]["files"] if not (sp / f).is_file()]
            if miss:
                errs.append(f"slice files not found under {sp}: {miss[:10]}")
        else:
            warns.append("no installed source env: slice files not checked")
    if not errs:
        e, w, n = record_probes(ws, name, dec)
        errs += e
        warns += w
        detail["probes"] = n
    return ws.write_receipt(PHASE, u, not errs, {"errors": errs, "warnings": warns,
                                                  "hash": decision_hash(ws, name), **detail})


def decision_current(ws: Workspace, name: str) -> bool:
    r = ws.receipt(PHASE, uid(name))
    return bool(r and r.get("ok") and r.get("hash") == decision_hash(ws, name))


def merged_packages(decs: dict[str, dict], fold: str = "",
                    word: str = "package") -> tuple[dict[str, dict], list[str]]:
    """The target's package -> spec (+ "used_by": the source packages that chose it), and conflicts (the same
    package with a different version or features)."""
    out: dict[str, dict] = {}
    seen: dict[str, set] = {}
    for name, dec in sorted(decs.items()):
        for c in chosen(dec):
            key = (c["version"], tuple(sorted(c.get("features", []))), c.get("default_features", True))
            seen.setdefault(c["name"], set()).add(key)
            e = out.setdefault(c["name"], {"name": c["name"], "version": c["version"],
                                           "features": sorted(c.get("features", [])),
                                           "default_features": c.get("default_features", True),
                                           "lib": depspike.lib_name(c, fold), "used_by": []})
            e["used_by"].append(name)
    conflicts = [f"{word} '{k}' is used with different version/features: "
                 + "; ".join(f"{v} {list(f)}{'' if d else ' no-default'}" for v, f, d in sorted(s))
                 for k, s in seen.items() if len(s) > 1]
    return out, conflicts


def all_decisions(ws: Workspace) -> dict[str, dict]:
    return {n: d for n in packages(ws) if (d := load_decision(ws, n)) is not None}


def verify_consolidate(ws: Workspace) -> dict:
    errs: list[str] = []
    pk = packages(ws)
    decs = all_decisions(ws)
    for n, d, how in decision_states(ws, pk, decs):
        if how == "missing":
            errs.append(f"missing decision for {n}")
        elif how == "fallback":
            errs += [f"{n} (fallback): {e}" for e in check_decision(ws, d, pk[n])]
        elif how == "changed":
            errs.append(f"decision {n} changed or is not verified: run `tak verify dep {n} --ws {ws.root}`")
    crates, conflicts = merged_packages({n: d for n, d in decs.items() if not d.get("_invalid")},
                                      ws.profile.target.manifest_name_fold, ws.profile.target.pkg_word)
    errs += conflicts
    conv = conventions_md(ws)               # DEPS.md falls back on the decisions' own conventions without it
    if not conv.exists() or not conv.read_text().strip():
        checks.fail(ws, "deps.conventions", "CONVENTIONS.md", f"no {conv}: the shared async runtime, error style and "
                    "the framework conventions", unit=CONSOLIDATE)
    else:
        text = conv.read_text().lower()
        for n, d in decs.items():
            if d.get("category") == "framework" and n.lower() not in text:
                checks.fail(ws, "deps.conventions", n, f"CONVENTIONS.md has no section for framework '{n}'",
                            unit=CONSOLIDATE)
    detail: dict = {}
    warns: list[str] = []
    if not errs and crates:
        sp = depspike.spike_build(ws, deps_dir(ws), "combined", list(crates.values()),
                                  deps_dir(ws) / "spikes" / "_combined", unit=CONSOLIDATE)
        detail["spike"] = sp
        depspike.spike_problems(ws, CONSOLIDATE, sp, errs, warns,
                                what=f"combined spike (all {ws.profile.target.pkg_word}s together)")
    return ws.write_receipt(PHASE, CONSOLIDATE, not errs, {"errors": errs, "warnings": warns, **detail})


# ---------------------------------------------------------------- the full list (dep-lister)
LIST_UID = "list"
ACTIONS = ("resolve", "drop", "not_a_package")
LISTER = "dep-lister"
LIST_FORM = ('list.json is {"packages": [{"name", "action": resolve|drop|not_a_package, "imports": [...], '
             '"at": ["<file>:<line>"], "why"}]}')


def draft(ws: Workspace) -> dict:
    p = draft_path(ws)
    if not p.exists():
        raise TakError("no draft of the third-party packages yet; run `tak deps scan`")
    return read_json(p)


def _items(ws: Workspace) -> list:
    raw = read_json(list_path(ws), default={})
    return raw.get("packages") if isinstance(raw, dict) else None


def list_problems(ws: Workspace) -> list[str]:
    """list.json, the dep-lister's answer (the draft is a hint): what the steps after read (a name, an action, lists
    of strings, a reason for each `drop` and `not_a_package`) and cited lines that are there. All else is advice: a
    package of the draft left out, an added one without its import names or lines, a cited line that does not hold
    the name."""
    dr = draft(ws)
    items = _items(ws)
    if not isinstance(items, list):
        return [checks.fail(ws, "deps.list_shape", "list", f"{list_path(ws)}: missing or not of the form. {LIST_FORM}")]
    by_draft = {norm_pkg(p["name"]): p for p in dr["packages"]}
    owner = {i: p["name"] for p in dr["packages"] for i in p.get("imports", [])}
    gone = {norm_pkg(str(x.get("name", ""))) for x in items if isinstance(x, dict) and x.get("action") == "not_a_package"}
    probs: list[str] = []
    seen: set[str] = set()
    item = itemcheck.ItemCheck(ws, "deps.list_shape", "deps.list_form", unit=LIST_UID)
    for i, x in enumerate(items):
        name = str(x.get("name", "")).strip() if isinstance(x, dict) else ""
        where = f"packages[{i}] ({name or 'no name'})"
        x = x if isinstance(x, dict) else {}
        k = norm_pkg(name) if name else ""
        d = by_draft.get(k)
        shape, form = [], []
        if not name:
            shape.append('"name" is the package\'s name')
        elif k in seen:
            form.append("the same package again; one item per package")
        act = x.get("action")
        if act not in ACTIONS:
            shape.append('"action" is ' + " | ".join(ACTIONS))
        imports, at, why = x.get("imports", []), x.get("at", []), str(x.get("why", "")).strip()
        if imports is not None and not isinstance(imports, list) or imports and not itemcheck.strs(imports):
            shape.append('"imports" lists the names as the code (or a build file) writes them')
        if at and not itemcheck.strs(at):
            shape.append('"at" lists <file>:<line> citations of the source')
        if d is None and act in ACTIONS and act != "not_a_package" and not (imports and at):
            form.append('a package the draft does not have is best given "imports" (as the code or a build file '
                        'writes them) and "at" (the lines that import, link or declare it): its used names are read '
                        'from them')
        if act in ("drop", "not_a_package") and not why:
            shape.append('give the "why" (a sentence)')
        elif (act in ("drop", "not_a_package") or d is None) and len(why) < itemcheck.WHY_MIN:
            form.append(f'give the "why" (a sentence, at least {itemcheck.WHY_MIN} characters)')
        if not item.report(probs, name or f"packages[{i}]", where, shape, form):
            continue
        seen.add(k)
        if d is None and act == "not_a_package":   # a name no draft holds: nothing to take out
            checks.fail(ws, "deps.draft_answered", name, f"{where}: not_a_package for a name that is not in the "
                                                         "draft", unit=LIST_UID)
            continue
        names = [name, *(imports or []), *((d or {}).get("imports") or [])]
        if not item.cited(probs, "deps.list", name, where,
                          [e for c in at or [] if (e := evidence.cited(ws, c, name, where=("source",), contains=names))]):
            continue
        if d is None:
            clash = sorted({f"`{im}` ({owner[im]})" for im in imports if im in owner and norm_pkg(owner[im]) not in gone})
            if clash:
                checks.fail(ws, "deps.draft_answered", name, f"{where}: the draft gives "
                            f"{', '.join(clash)} to another package", unit=LIST_UID)
    left = sorted(p["name"] for kk, p in by_draft.items() if kk not in seen)
    if left:
        checks.fail(ws, "deps.draft_answered", "list", f"{len(left)} packages of the draft are not "
                    f"in the list: {left[:20]}", unit=LIST_UID)
    return probs


def verify_list(ws: Workspace) -> dict:
    errs = list_problems(ws)
    items = _items(ws) or []
    acts = [x.get("action") for x in items if isinstance(x, dict)]
    return ws.write_receipt(PHASE, LIST_UID, not errs, {"errors": errs, **{a: acts.count(a) for a in ACTIONS}})


def finalize(ws: Workspace, draft_only: bool = False) -> dict:
    """The final list (inventory.json) from the draft and the dep-lister's verified list: not_a_package left out (its
    imports are the repo's own), the added packages scanned again with their import names forced to them (their
    used surface, as for a package the rules saw; one only a build file names is declared there), a `drop` decision
    with the lister's reason for each drop. It is also the list's reader: a list it cannot read after the lister's tries raises, and the run takes
    the draft alone (`draft_only`: each package as its draft_action says; tak/run/trust.py)."""
    dr = draft(ws)
    items = {} if draft_only else {norm_pkg(x["name"]): x for x in _items(ws) or []}
    in_draft = {norm_pkg(p["name"]) for p in dr["packages"]}
    added = {k: x for k, x in items.items() if k not in in_draft}
    force = {i: x["name"] for x in added.values() for i in x.get("imports") or []}
    inv = _inventory(ws, force=force) if force else json.loads(json.dumps(dr))
    out = []
    for p in inv["packages"]:
        k = norm_pkg(p["name"])
        x = items.get(k) or {"action": p.get("draft_action") or "resolve",
                             **({"why": "the rules' draft (the list could not be read)"} if draft_only else {})}
        if x["action"] == "not_a_package":
            inv["local"] = sorted({*inv.get("local", []), *p.get("imports", [])})
            continue
        p.pop("draft_action", None)
        p.update(listed_by="agent" if k in added else "rule", action=x["action"])
        if x.get("why"):
            p["why"] = x["why"]
        if x.get("at"):
            p["at"] = x["at"]
        out.append(p)
    have = {norm_pkg(p["name"]) for p in out}
    for k, x in added.items():
        if k not in have:                    # named only by a build file (`-lz`, a dependency() line)
            at = x.get("at") or []
            out.append(package_entry(x["name"], sorted({f for c in at if (f := evidence.source_file(ws, c))}), listed_by="agent",
                                     action=x["action"], why=x.get("why", ""), at=at))
    inv["packages"] = out
    inv["not_packages"] = [{"name": x["name"], "why": x.get("why", ""), "at": x.get("at") or []}
                           for _, x in sorted(items.items()) if x["action"] == "not_a_package"]
    inv["listed"] = now()
    write_json(inventory_path(ws), inv)
    for p in out:
        if p["action"] == "drop" and not decision_path(ws, p["name"]).exists():
            write_json(decision_path(ws, p["name"]), _decision(
                p["name"], "drop", False, [{"symbol": s["symbol"], "target": "dropped (only tests use it, or the "
                                            "code never imports it)", "notes": ""} for s in p["surface"]],
                [], f"{LISTER}: {p.get('why', '')}", by=LISTER))
            verify_dep(ws, p["name"])
    st = state(ws)
    st["listed"] = now()
    ws.save()
    return {"packages": len(out), "added": sorted(x["name"] for x in added.values()),
            "dropped": sorted(p["name"] for p in out if p["action"] == "drop"),
            "not_packages": sorted(x["name"] for x in items.values() if x["action"] == "not_a_package")}


# ---------------------------------------------------------------- fallback
def _decision(name: str, strategy: str, facade: bool, surface: list, gaps: list, rationale: str, **extra) -> dict:
    """A decision tak writes itself (the dep-lister's drop, the fallback): no package, no I/O; `extra` keys last
    (the decision's bytes are its hash: decision_hash)."""
    return {"dep": name, "category": "library", "strategy": strategy, "packages": [], "facade": facade,
            "surface": surface, "gaps": gaps, "io": "none", "env": [], "conventions": "", "slice": None,
            "rationale": rationale, **extra}


def write_fallback(ws: Workspace, name: str) -> dict:
    entry = packages(ws)[name]
    p = decision_path(ws, name)
    old = load_decision(ws, name)
    if old and old.get("fallback"):
        return old
    if p.exists():
        p.replace(p.with_suffix(".failed.json"))
    used = entry["imported"] and not entry["test_only"]
    dec = _decision(name, "rewrite" if used else "drop", used,
                    [{"symbol": s["symbol"], "target": "rewrite by hand (fallback)", "notes": ""}
                     for s in entry["surface"]],
                    ["the resolver failed: rewrite the used surface from the source library's behaviour"] if used else [],
                    "fallback: no verified decision after the maximum number of attempts",
                    probes_skipped="fallback decision", fallback=True)
    write_json(p, dec)
    fb = state(ws).setdefault("fallback", [])
    if name not in fb:
        fb.append(name)
        ws.save()
    return dec


# ---------------------------------------------------------------- lock (written on freeze: tak/phases/deps/depsmd.py)
def assemble(ws: Workspace) -> dict:
    pk = packages(ws)
    decs = all_decisions(ws)
    out: dict = {}
    for n, entry in pk.items():
        d = decs.get(n) or write_fallback(ws, n)
        out[n] = {**{k: v for k, v in d.items() if not k.startswith("_")},
                  "facade_node": facade_node(n) if d.get("facade") else None,
                  "fallback": bool(d.get("fallback")), "files": entry["files"],
                  "listed_by": entry.get("listed_by", "rule"),
                  "test_only": entry["test_only"], "imported": entry["imported"], "n_sites": entry["n_sites"]}
    tp, _ = merged_packages(out, ws.profile.target.manifest_name_fold)
    facades: dict[str, list[str]] = {}
    for c, spec in tp.items():
        users = [out[p] for p in spec["used_by"]]
        if all(u["facade_node"] for u in users):
            facades[c] = sorted({u["facade_node"] for u in users})
    return {"at": now(), "mode": "yolo" if ws.config.get("yolo") else "review", "std_only": std_only(ws),
            "packages": out, "target_packages": tp, "facade_packages": facades}


def _listed_drop(d: dict) -> bool:
    """Dropped before any resolver, by the dep-lister."""
    return d.get("by") == LISTER


def load_lock(ws: Workspace) -> dict | None:
    """The frozen lock: `packages` (the decision of each source package), `target_packages` (the target's packages
    they chose, each with the source packages it is `used_by`), `facade_packages` (the ones only facades may use)."""
    p = lock_path(ws)
    if not p.exists():
        return None
    lock = read_json(p)
    lock.setdefault("target_packages", {})
    lock.setdefault("facade_packages", {})
    return lock


def status(ws: Workspace) -> dict:
    if not inventory_path(ws).exists():
        return {"scanned": draft_path(ws).exists(), "listed": ws.is_done(PHASE, LIST_UID)}
    pk = packages(ws)
    out = {"scanned": True, "packages": len(pk), "decided": 0, "verified": 0, "auto": 0, "fallback": [], "strategies": {}}
    for n in pk:
        d = load_decision(ws, n)
        if d:
            out["decided"] += 1
            out["strategies"][d.get("strategy", "?")] = out["strategies"].get(d.get("strategy", "?"), 0) + 1
            if d.get("fallback"):
                out["fallback"].append(n)
            out["auto"] += _listed_drop(d)
        if ws.is_done(PHASE, uid(n)):
            out["verified"] += 1
    out["consolidated"] = ws.is_done(PHASE, CONSOLIDATE)
    out["approved"] = state(ws).get("approved")
    out["frozen"] = lock_path(ws).exists()
    return out


# ---------------------------------------------------------------- tree integration
def tree_extra(ws: Workspace) -> dict | None:
    """Synthetic facade nodes for ModuleTree: `deps` + one `deps.<pkg>` per facade."""
    lock = load_lock(ws)
    if not lock:
        return None
    facades = {n: p for n, p in lock["packages"].items() if p.get("facade_node")}
    if not facades:
        return None
    nodes = [{"name": FACADE_ROOT, "parent": "ROOT", "children": [p["facade_node"] for p in facades.values()],
              "doc": str(deps_md(ws)), "tokens": 0}]
    uses: dict[str, list[str]] = {}
    for n, p in sorted(facades.items()):
        if p.get("vendor"):
            tokens = max(400, p["vendor"]["bytes"] // 4)
        else:
            tokens = 300 + 150 * len(p.get("surface", []))
        nodes.append({"name": p["facade_node"], "parent": FACADE_ROOT, "children": [],
                      "doc": str(spec_md(ws, n)), "tokens": tokens})
        uses[p["facade_node"]] = p.get("files", [])
    return {"nodes": nodes, "uses": uses}


def facade_package(node: str) -> str | None:
    return node[len(FACADE_ROOT) + 1:] if node.startswith(FACADE_ROOT + ".") else None


def extra_list(sc: dict) -> list:
    """ROOT's helper packages (`extra_packages`)."""
    return sc.get("extra_packages") or []
