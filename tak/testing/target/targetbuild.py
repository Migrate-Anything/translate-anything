"""The target's build, run: one build at a time (the lock `build`), its errors read and put with the caller's
files, a failed layout check given to the file that declares the struct, and a failure no unit's file holds named
(`unplaced`). The readers of a build's output are tak/run/build.py; the run is here because it asks the struct
layouts (tak/boundary/layout.py) and the plan's owners (tak/units/plan.py), which sit above them."""

from __future__ import annotations

from tak.boundary import layout
from tak.core import logs
from tak.core.util import run
from tak.run import trust
from tak.run.build import NO_BUILD, canon, parse_diagnostics, unplaced_of
from tak.run.ws import Workspace
from tak.units import plan as uplan


def _fatal(cmd: str, why: str) -> dict:
    """A build that did not run to its end (no manifest yet, a timeout): every key a finished build has, so each
    reader (`scope_ok`, `errors_total`...) reads it, and nothing in it passes."""
    return {"ok": False, "cmd": cmd, "fatal": why, "returncode": None, "errors_total": 0, "errors_in_scope": [],
            "errors_elsewhere": 0, "warnings_in_scope": 0, "scope_ok": False, "error_index": []}


def build(ws: Workspace, files: list[str] | None = None, scope: str | None = None,
          timeout: int = 1800) -> dict:
    prof = ws.profile.target
    cmd = prof.check_scope.format(scope=scope) if scope and prof.check_scope else prof.check
    if not cmd.strip():                 # never a pass: a measure that cannot run is booked as not run
        trust.record(ws, "build", "build", [NO_BUILD], next="every build check fails until the recipe has one",
                     not_run=True, kind="build.no_build_command")
        return _fatal(cmd, NO_BUILD)
    with ws.lock("build"):
        try:
            res = run(cmd, cwd=ws.target, timeout=timeout, shell=True, env=prof.run_env)
        except Exception as e:   # timeout etc.  # noqa: BLE001
            return _fatal(cmd, str(e))
    diags = parse_diagnostics(ws, prof, res.stdout, res.stderr, res.returncode)
    layout.remap(ws, diags)        # a failed layout check is an error of the file that declares the struct
    errors = [d for d in diags if d["level"] == "error"]
    fileset = {canon(f) for f in files} if files else None
    # a unit's scope holds the errors a reader of the tool's format puts in its files; the text reader's are guesses
    in_scope = [d for d in errors if fileset is None or (d["file"] in fileset and d.get("by") != "text")]
    unattributed = [d for d in errors if not d["file"]]
    out = {
        "ok": res.returncode == 0,
        "cmd": cmd,
        "returncode": res.returncode,
        "errors_total": len(errors),
        "errors_in_scope": [d["text"] for d in in_scope][:30],
        "errors_elsewhere": len(errors) - len(in_scope),
        "warnings_in_scope": sum(1 for d in diags if d["level"] == "warning"
                                 and (fileset is None or d["file"] in fileset)),
    }
    up = unplaced_of(ws, errors, res.returncode, res.stdout + "\n" + res.stderr, uplan.file_owners(ws))
    if res.returncode != 0:              # the whole output, for `tak show` (the record keeps errors, or an excerpt)
        rec = logs.save(ws, "build", f"build:{scope or 'all'}", cmd=cmd, exit=res.returncode, stdout=res.stdout,
                        stderr=res.stderr, also=[up["key"]] if up else None)
        if rec.get("id"):
            out["log"] = rec["id"]
        if not errors:
            out["raw_tail"] = logs.excerpt(res.stdout + res.stderr, 4000, rec, ws)
        if up:
            out["unplaced"] = {**up, "log": rec.get("id")}
    if unattributed and fileset is not None:
        out["unattributed_errors"] = [d["text"] for d in unattributed][:5]
    out["scope_ok"] = not in_scope
    out["error_index"] = [{"file": d["file"], "text": d["text"][:1500], **({"by": d["by"]} if d.get("by") else {})}
                          for d in errors][:2000]
    return out
