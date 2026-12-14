"""The spike of a dependency decision (tak/source/deps.py): the agent's small project that builds the chosen
packages of the target, built by tak with the target recipe's commands, and the packages it names checked against
the decision. The folder `.tak/deps/build/<label>/` is tak's (a copy of the agent's spike).
"""

from __future__ import annotations

import re
import shutil
from pathlib import Path

from tak.core import logs
from tak.core.util import rmtree, run_caught, slug
from tak.run import targetpkgs, trust
from tak.run.build import parse_diagnostics
from tak.run.ws import Workspace
from tak.source.depscan import PHASE


def lib_name(crate: dict, fold: str = "") -> str:
    """How code names a package: its name with each character of `fold` (the target profile's
    `manifest_name_fold`) turned into `_` (Rust's crate `foo-bar` is `foo_bar`); with none (a Go module path, an
    npm name) as it is."""
    return crate.get("lib") or "".join("_" if ch in fold else ch for ch in crate["name"])


def _kept_between_tries(prof) -> set[str]:
    """The top folders and files of a spike's build folder kept from one try to the next: what the profile says
    the build tool resolves, downloads or writes there (its lockfile, `skip_dirs`, `out_dir`). Only to go faster:
    with none (hints off, a target with no profile) every try starts clean, slower and as right."""
    return {n.strip("/") for n in (prof.lockfile, prof.out_dir, *prof.skip_dirs)
            if n and "/" not in n.strip("/") and "*" not in n}


def _spike_run(ws: Workspace, d: Path, what: str, cmd: str, env: dict, unit: str):
    """(the run of one of the recipe's commands in a spike's folder, or None; its saved log, for a report that cites
    it: `tak recipe wrong`, the record's `cmd:` evidence)."""
    r, e = run_caught(cmd, cwd=d, shell=True, env=env, timeout=3600)
    if r is None:
        return None, {"id": None, "error": f"`{cmd[:300]}` did not run: {e}"}
    rec = logs.save(ws, "deps", f"deps:spike:{d.name}:{what}", cmd=cmd, exit=r.returncode, stdout=r.stdout,
                    stderr=r.stderr, unit=unit or None)
    return r, rec


def spike_build(ws: Workspace, folder: Path, label: str, crates: list[dict], src: Path | None, unit: str = "") -> dict:
    """Build the agent's spike, a whole small project in `src` (a build file naming `crates`, the chosen packages,
    and a program that calls them), with the target recipe's commands only: tak copies
    the folder into `folder` (.tak/deps: deps.deps_dir) /build, runs the recipe's `fetch` there when it has one (its
    `fetch.env` too, {deps} = .tak/deps), then its
    `build`, then its `packages` to see that the spike names each chosen package (`spike_packages`). The profile's
    spike_template is a hint the brief shows; tak writes no file of the project. No build command: the spike is not
    run (`not_run`), never passed."""
    prof = ws.profile.target
    if not prof.check.strip():
        return {"ok": False, "not_run": "the target's recipe has no build command: the spike was not built"}
    files = sorted(f for f in src.rglob("*") if f.is_file()) if src and src.exists() else []
    if not files:
        return {"ok": False, "missing": (f"write the spike project in {src}: a build file naming the chosen "
                                         f"{prof.pkg_word}s and a small program calling them; tak builds the folder "
                                         f"as it is with `{prof.check}`")}
    d = folder / "build" / slug(label)
    keep = _kept_between_tries(prof)
    for p in list(d.iterdir()) if d.exists() else []:
        if p.name not in keep:
            rmtree(p) if p.is_dir() else p.unlink()
    d.mkdir(parents=True, exist_ok=True)
    for f in files:
        dst = d / f.relative_to(src)
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(f, dst)
    env = {**prof.run_env, **{k: str(v).replace("{deps}", str(folder)) for k, v in prof.spike_env.items()}}
    out: dict = {"dir": str(d)}
    with ws.lock("spike"):
        if prof.spike_install.strip():
            r, rec = _spike_run(ws, d, "fetch", prof.spike_install, env, unit)
            if r is None or r.returncode != 0:
                why = rec.get("error") or logs.excerpt(r.stderr + r.stdout, 1500, rec, ws)
                return {**out, "ok": False, "fetch": [why], "log": rec.get("id")}
        r, rec = _spike_run(ws, d, "build", prof.check, env, unit)
    out["log"] = rec.get("id")
    if r is None:
        return {**out, "ok": False, "errors": [f"spike build failed to run: {rec['error']}"]}
    out["ok"] = r.returncode == 0
    if not out["ok"]:
        errs = [x["text"] for x in parse_diagnostics(ws, prof, r.stdout, r.stderr, r.returncode)
                if x["level"] == "error"] if prof.diagnostics != "text" else []
        out["errors"] = errs[:10] or [logs.excerpt(r.stdout + r.stderr, 3000, rec, ws)]
        return out
    out["packages"], out["packages_not_measured"] = spike_packages(ws, d, crates)
    return out


# One version, after the marks several package systems put before one. What a mark allows differs by system, so
# only what they all agree on is read: `^` and `~` (`~>`, `~=`) allow no other first part, and may allow any later
# one; `<`, `>` and `!` say nothing two versions can be compared by. A complaint here goes back to an agent, so a
# pair is "different" only when it is so under every reading.
_VERSION = re.compile(r"([\^~=v<>!\s]*)([0-9][0-9A-Za-z.+*-]*)")


def _same_version(listed: str, chosen: str) -> bool | None:
    """The version a spike names agrees with the decision's: one is the other cut at a dot (1 and 1.0.217), a part
    `x` or `*` standing for any (1.x and 1.5.0); with a `^` or `~` mark on either, their first parts agree (^1.2.0
    and 1.9.0, `~> 1.2` and 1.3.0). None, not compared: either is no single version (`*`, a git ref, two bounds),
    or bears a `<`, `>` or `!` mark."""
    a, b = _VERSION.fullmatch(listed or ""), _VERSION.fullmatch(chosen or "")
    if not (a and b):
        return None

    def parts(v: str) -> list[str]:
        ps = v.split(".")
        return ps[:next((i for i, p in enumerate(ps) if p in ("x", "X", "*")), len(ps))]
    marks = set(a.group(1) + b.group(1))
    x, y = parts(a.group(2)), parts(b.group(2))
    if marks & {"^", "~"}:
        x, y = x[:1], y[:1]
    elif marks & {"<", ">", "!"}:
        return None
    n = min(len(x), len(y))
    return x[:n] == y[:n]


def spike_packages(ws: Workspace, d: Path, crates: list[dict]) -> tuple[list[str], str]:
    """(errors, why not measured): the recipe's `packages` on a spike that built lists each chosen package (by its
    name as the package system writes it, `norm_name`), at the chosen version where the reader gives one. This is
    what the profile's template once made sure of (it wrote the packages itself); the agent's own build file is
    checked by the run's command. No `packages` command: not measured, never passed."""
    got, why = targetpkgs.list_packages(ws, d, targetpkgs.package_cmd(ws))
    if got is None:
        return [], why
    named: dict[str, list[str]] = {}
    for e in got:
        if not e.get("note"):
            named.setdefault(targetpkgs.norm_name(e["name"]), []).append(e.get("version") or "")
    word, errs = ws.profile.target.pkg_word, []
    for c in crates:
        vs = named.get(targetpkgs.norm_name(c["name"]))
        if vs is None:
            errs.append(f"the spike does not name the chosen {word} `{c['name']}`: the recipe's `packages` on it "
                        f"lists {sorted(named)[:15]}")
        elif (seen := [v for v in vs if v]) and all(_same_version(v, c["version"]) is False for v in seen):
            errs.append(f"the spike names `{c['name']}` at {', '.join(sorted(set(seen)))}; the decision chose "
                        f"{c['version']}")
    return errs, ""


def spike_problems(ws: Workspace, uid_: str, sp: dict, errs: list[str], warns: list[str], what: str = "spike") -> None:
    """A spike's result as a receipt's errors and warnings: one it could not build (no build command) or whose
    packages it could not list is a line of the warnings book, never a pass; a failed `fetch` is said apart from a
    failed build (the agent sees which step failed)."""
    if sp.get("not_run"):
        warns.append(sp["not_run"])
        trust.record(ws, PHASE, uid_, [sp["not_run"]], next="the chosen packages are first built with the target's "
                     "code", not_run=True, kind="deps.spike_not_run")
    elif sp.get("missing"):
        errs.append(sp["missing"])
    elif sp.get("fetch"):
        errs += [f"fetch failed (the recipe's `fetch`, run in the {what}'s folder before its build): {x[:1500]}"
                 for x in sp["fetch"]]
    elif not sp.get("ok"):
        errs += [f"{what} does not compile: {x[:1500]}" for x in sp.get("errors", [])][:5]
    else:
        errs += [f"{what}: {x}" for x in sp.get("packages") or []]
        if why := sp.get("packages_not_measured"):
            warns.append(f"{what}: which packages it names is not measured: {why}")
            trust.record(ws, PHASE, uid_, [why], next="the spike's packages are not compared with the decision",
                         not_run=True, kind="deps.spike_packages_not_measured")
