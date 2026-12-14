"""REPORT.md's "Review of translated functions": what the code review found before the test loop, per unit, and
what the test loop's agent said of each finding (the review itself and its numbers are tak/testing/target/review.py)."""

from __future__ import annotations

from tak.core.util import slug
from tak.phases.common import master
from tak.run.ws import Workspace
from tak.testing.acceptance.base import REVIEW
from tak.testing.target import review


def section(ws: Workspace) -> list[str]:
    """REPORT.md: what the review found, before the test loop. A repo split into modules gets the numbers of the
    whole repo first, then each module's table."""
    parts = [(m, o) for m, w in review.workspaces(ws) if (o := _section(w, "###" if m else "##"))]
    if len(parts) == 1 and not parts[0][0]:
        return parts[0][1]
    if not parts:
        return []
    t = review.totals(ws)
    out = ["## Review of translated functions", "",
           (f"All modules: {t['functions']} functions: {t['done']} done, {t['hollow']} hollow, {t['missing']} missing, "
            f"{t['not_needed']} not needed; {t['units_with_findings']} units with findings"
            + (f", {t['unreviewed_batches']} batches not reviewed" if t.get("unreviewed_batches") else "") + "."), ""]
    for m, o in parts:
        out += [f"### Module `{m}`" if m else "### Repo root", ""] + [x.replace("### ", "#### ", 1) if x.startswith("### ")
                                                                    else x for x in o[2:]]
    return out


def _section(ws: Workspace, h: str = "##") -> list[str]:
    units = review.summary(ws)
    if not units:
        return []
    out = [f"{h} Review of translated functions", "",
           ("A reviewer read each source function next to its target code after the implement step, once, before the "
            "test loop (tak/testing/target/review.py). Hollow: the target item exists but does not do the work; missing: no "
            "target code does it. Nobody read the code again after the test loop: the counts are of the code as the "
            "reviewer read it."), "",
           "| unit | functions | done | hollow | missing | not needed | not reviewed |",
           "|---|---|---|---|---|---|---|"]
    for uid, e in sorted(units.items(), key=lambda x: (-len(x[1]["findings"]), x[0])):
        out.append(f"| `{uid}` | {e['functions']} | {e['done']} | {e['hollow']} | {e['missing']} | {e['not_needed']} | "
                   + (f"{len(e['unreviewed'])} batch(es) |" if e["unreviewed"] else "— |"))
    found = [(uid, f) for uid, e in sorted(units.items()) for f in e["findings"]]
    cased = {f["function"] for fs in review.case_findings(ws).values() for f in fs}
    said = master.lines(master.left_path(ws, "testfix"), [f["function"] for _, f in found])
    if found:
        out += ["", f"{h}# Functions found hollow or missing, and layer items that do the work ({len(found)})", "",
                ("Each went to the test loop's agent as a note; one that names an input is also an acceptance case. "
                 "\"changed since\": the unit's files are not as the reviewer read them (the test loop or a later "
                 "step changed them)."), ""]
        out += [f"- `{f['function']}` ({uid}, {f['verdict']}{', `' + f['target'] + '`' if f.get('target') else ''}): "
                f"{str(f.get('reason', '')).rstrip('. ')}"
                + (f"; acceptance case (`{REVIEW}{slug(uid)}`)" if f["function"] in cased else "; a note only")
                + ("; changed since" if f.get("changed") else "; unchanged since")
                + (f"; the test loop's agent: {said[f['function']]}" if f["function"] in said else "")
                for uid, f in found[:300]]
        if len(found) > 300:
            out.append(f"- … {len(found) - 300} more (.tak/review/)")
    if left := review.left_out(ws):
        out += ["", (f"Not reviewed: {', '.join(f'`{u}`' for u in left)}. Their node is split into units by a plan "
                     "that does not say which source files each unit translates (`sources`), so no function can be "
                     "given to one of them.")]
    nn = [(uid, f) for uid, e in sorted(units.items()) for f in e["not_needed_list"]]
    if nn:
        out += ["", f"{h}# Functions the review says the target needs no code for ({len(nn)})", ""]
        out += [f"- `{f['function']}` ({uid}): {f['reason']}" for uid, f in nn[:200]]
        if len(nn) > 200:
            out.append(f"- … {len(nn) - 200} more (.tak/review/)")
    return out + [""]
