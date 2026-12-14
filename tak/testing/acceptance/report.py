"""REPORT.md's "Acceptance tests" section: the cases per feature and per module, the round the delivery was measured
on, the memory checker and the two-thread cases of an export layer, the public API names some program calls, and the
cases not checked or failing."""

from __future__ import annotations

from tak.core.util import read_json
from tak.run.ws import Workspace
from tak.testing import acceptance, rounds


def section(ws: Workspace) -> list[str]:
    hist = ws.state["testfix"].get("history", [])
    if not acceptance.base.load_cases(ws) and not acceptance.base.features_path(ws).exists():
        return []
    feats = acceptance.base.features(ws)
    kind = feats.get("kind")
    tables = ([("features", [f["id"] for f in feats.get("features", [])])] if acceptance.base.has_app(kind)
              or kind not in acceptance.base.KINDS else []) \
        + ([("modules", feats.get("modules", []))] if acceptance.base.has_api(kind) else [])
    lib_from = []
    if acceptance.base.has_api(kind):
        if acceptance.base.api_units_path(ws).exists():
            lib_from.append("written from the source repo itself")
        if acceptance.mining.repos(ws):
            lib_from.append("mined from downstream repos")
    what = {"library": "library", "both": "a program and a library", "app": "app"}.get(kind, "app")
    out = ["## Acceptance tests", "",
           f"End-user use cases ({what}"
           + (": one or more per feature" if acceptance.base.has_app(kind) or kind not in acceptance.base.KINDS else "")
           + (f"; API cases {' and '.join(lib_from)}" if lib_from else "") + "). "
           "Skipped and unjudged cases are \"not checked\", never passed.", ""]
    with_acc = [h["round"] for h in hist if "acc_total" in h]
    r = rounds.delivered(ws)
    if r is None or r not in with_acc:
        r = with_acc[-1] if with_acc else None
    fin = acceptance.judge.final(ws, r) if r is not None else {}
    cases = {c["id"]: c for c in acceptance.base.load_cases(ws)}
    if r is not None:
        sm = acceptance.judge.summary(ws, r)
        rate = f"{sm['pass_rate']:.1%}" if sm["pass_rate"] is not None else "—"
        out += [f"Round {r}: {sm['passed']}/{sm['total']} passed ({rate}); {sm['not_checked']} not checked.", ""]
        out += memory_threads_lines(ws, fin, cases)
    out += calls_lines(ws)
    reasons = {f["id"]: f.get("no_case_reason") for f in feats.get("features", [])}
    reasons |= {m: f"skipped: {why}" for m, why in acceptance.checks.skips(ws).get("modules", {}).items()}
    for uid in acceptance.base.api_units(ws) if acceptance.base.api_units_path(ws).exists() else []:
        notes = read_json(acceptance.base.api_notes_path(ws, uid), default={})
        reasons |= {m: str(why) for m, why in (notes.items() if isinstance(notes, dict) else []) if m not in reasons}
    for key, names in tables:
        per: dict[str, list[str]] = {n: [] for n in names}
        for cid, c in cases.items():
            for n in (c.get("covers") or {}).get(key, []):
                per.setdefault(n, []).append(cid)
        out += [f"| {key[:-1]} | cases | passed | not checked |", "|---|---|---|---|"]
        for n, cids in per.items():
            st_ = [fin.get(c, {}).get("status") for c in cids]
            out.append(f"| {n} | {len(cids)} | {st_.count('pass')}/{st_.count('pass') + st_.count('fail')} | "
                       f"{sum(x not in ('pass', 'fail') for x in st_)} |")
        none = [n for n, cids in per.items() if not cids]
        if none:
            out += ["", f"{key.capitalize()} with no case:"] + [f"- `{n}`" + (f": {reasons[n]}" if reasons.get(n) else "")
                                                                for n in none]
        out += [""]
    if out[-1] == "":
        out.pop()
    if nb := acceptance.base.backends_without_live_case(ws, list(cases.values())):
        out += ["", "Backends with no live case (only tested offline, if at all):"] + [f"- `{b}`" for b in nb]
    nc = {cid: x for cid, x in fin.items() if x["status"] not in ("pass", "fail")}
    if nc:
        out += ["", "Not checked:", "", "| case | status | why |", "|---|---|---|"]
        out += [f"| {cid} | {x['status']} | {str(x.get('reason', '')).replace('|', '/')[:200]} |" for cid, x in sorted(nc.items())]
    bad = {cid: x for cid, x in fin.items() if x["status"] == "fail"}
    if bad:
        out += ["", "Failing:", ""] + [f"- `{cid}` (step {x.get('step')}): {str(x.get('reason', ''))[:300]}"
                                        for cid, x in sorted(bad.items())]
    return out + [""]


def memory_threads_lines(ws: Workspace, fin: dict, cases: dict) -> list[str]:
    """API cases linked to an export layer: how their runs under the memory checker went, and the two-thread cases
    (tak/testing/acceptance/run.py, checks.py)."""
    linked = [cid for cid, c in cases.items() if acceptance.run.memory_checked(ws, c)]
    if not linked:
        return []
    mem = [str(fin.get(cid, {}).get("memory") or "") for cid in linked]
    why = next((m.removeprefix("not checked: ") for m in mem if m.startswith("not checked")), "")
    out = [f"Memory checker (`{acceptance.base.api_boundary(ws).snippet_sanitize}`) on the {len(linked)} API cases "
           f"linked to the export layer: {mem.count('clean')} clean, {mem.count('error')} with a leak or a memory "
           f"error the old library does not have, {mem.count('old library not clean')} not judged (the old library "
           f"is not clean either), {sum(m.startswith('not checked') for m in mem)} not run under it"
           + (f" ({why[:200]})" if why else "") + f", {mem.count('')} not run (the case failed or was not checked "
           "first)."]
    thr = [cid for cid in linked if cases[cid].get("threads") is True]
    st_ = [fin.get(cid, {}).get("status") for cid in thr]
    notes = []
    for uid in acceptance.base.api_units(ws) if acceptance.base.api_units_path(ws).exists() else []:
        n = read_json(acceptance.base.api_notes_path(ws, uid), default={})
        if isinstance(n, dict) and str(n.get(acceptance.checks.THREADS_NOTE) or "").strip():
            notes.append(f"`{uid}`: {str(n[acceptance.checks.THREADS_NOTE])[:200]}")
    out.append(f"Two-thread cases (an object made in one thread, used and freed in another): {len(thr)}, "
               f"{st_.count('pass')} passed" + (f"; none for {'; '.join(notes)}" if notes else "") + ".")
    return out + [""]


def calls_lines(ws: Workspace) -> list[str]:
    """The public API kept through an export layer: how many of its names some program calls through the layer
    (tak/testing/acceptance/calls.py), and the ones none does, with the reasons the units gave."""
    got = acceptance.calls.called(ws)
    if not got:
        return []
    names = got["names"]
    by_case = {n for n, who in names.items() if any(not w.startswith("kept suite ") for w in who)}
    by_kept = {n for n, who in names.items() if any(w.startswith("kept suite ") for w in who)}
    none = sorted(n for n, who in names.items() if not who)
    owners = acceptance.calls.owners(ws)
    out = [f"Public API names called through the export layer: {len(names) - len(none)}/{len(names)} (by API cases "
           f"{len(by_case)}, by kept test suites {len(by_kept)})"
           + (f"; the calls of {len(got['errors'])} cases were not read (they did not compile)" if got["errors"] else "")
           + "."]
    if none:
        out += ["", "Called by no program:"]
        for n in none:
            notes = read_json(acceptance.base.api_notes_path(ws, owners.get(n, "")), default={}) if owners.get(n) else {}
            why = str(notes.get(n) or "").strip() if isinstance(notes, dict) else ""
            out.append(f"- `{n}`" + (f": {why[:200]}" if why else ""))
    return out + [""]
