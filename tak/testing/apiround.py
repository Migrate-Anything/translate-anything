"""The public API a run keeps (tak/boundary/publicapi.py), as a measure of each test round: the target's release
build must export every name of it. What a round found is kept for the fix round, and goes to the unit that owns
the export layer."""

from __future__ import annotations

import glob
from pathlib import Path

from tak.boundary import design, exportlayer, publicapi
from tak.boundary.linkage import covers
from tak.core.util import read_json, write_json
from tak.run import sandbox, trust
from tak.run.ws import Workspace
from tak.testing import acceptance
from tak.testing.translated import testunits


# ---------------------------------------------------------------- after the code is written
def results_path(ws: Workspace, r: int):
    return testunits.tests_dir(ws) / f"exports_{r}.json"


def check_round(ws: Workspace, r: int) -> dict:
    """Test round r: the target's static library exports every name of the public API (the boundary's export_check
    on its artifact, built by the target's release build). {"missing", "error"}, kept for the fix round."""
    out = exports_now(ws)
    write_json(results_path(ws, r), out)
    return out


def exports_now(ws: Workspace) -> dict:
    """The target's release build, then the public API names it does not export: {"missing", "error", "checked"}
    (nothing written: a test round keeps it)."""
    out = {"missing": [], "error": "", "checked": 0}
    if want := publicapi.names(ws):
        bs = [b for e in publicapi.callers(ws) if (b := design.card_of(ws, e)) is not None and b.export_check and b.artifact]
        if not bs:                           # a way of the agent's own: no card says how to list the exports
            out["not_checked"] = ("the ways chosen for the public API's callers have no card of the kit with an "
                                  "export check: the exports are not listed (the kept suites and acceptance cases "
                                  "that call them are the measure)")
            trust.record(ws, "tests", "public_api", [out["not_checked"]], not_run=True,
                         next="the kept suites and acceptance cases that call the API measure it",
                         kind="tests.public_api_unchecked")
            return out
        err = acceptance.run.build_target(ws)
        have: set[str] = set()
        for b in bs:
            arts = [exportlayer.artifact(ws, b)] if ws.module else \
                [Path(p) for p in glob.glob(str(sandbox.target_dir(ws) / b.artifact.format(package="*")))]
            for a in arts:
                if a.exists():
                    have |= exportlayer._exported(b, a, ws)
        out["checked"] = len(want)
        if err:
            out["error"] = f"the target's release build failed, so its exports could not be read: {err}"
        elif not have:
            out["error"] = (f"no static library of the target lists any name ({', '.join(b.artifact for b in bs)} "
                            f"in {sandbox.target_dir(ws)}): build the package as {', '.join(bs[0].build_types)}")
        out["missing"] = sorted(n for n in want if not covers(have, n)) if have else sorted(want)
    return out


def failures(ws: Workspace, r: int) -> list[dict]:
    """Round r's public API the target does not export: one item, to the unit that owns the export layer."""
    d = read_json(results_path(ws, r), default=None)
    if not d or not d.get("missing"):
        return []
    a = publicapi.required(ws)
    unit = exportlayer.export_unit(ws)
    detail = (f"the target's library does not export {len(d['missing'])} names of the public API this run keeps "
              f"(kept headers {a['headers'][:5]}, the old build's libraries {a['libraries'][:3]}): users of the "
              f"library call them although no test of the repo does: {d['missing'][:publicapi.SHOWN]}"
              + (f" ... ({len(d['missing']) - publicapi.SHOWN} more in {results_path(ws, r)})" if len(d["missing"]) > publicapi.SHOWN else "")
              + (f"\n{d['error']}" if d.get("error") else "")
              + "\nExport each from the export layer (ROOT's \"exports\"), as its boundary's rules say.")
    return [{"key": "exports:public_api", "kind": "exports", "detail": detail,
             "candidates": [{"unit": unit, "score": 1.0, "exports": d["missing"]}] if unit else [],
             **({"blocked": "build"} if d.get("error") else {})}]
