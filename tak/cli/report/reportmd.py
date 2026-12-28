"""The final REPORT.md (where the run is, status(), is tak/cli/report/status.py)."""

from __future__ import annotations

from collections import Counter
from functools import partial

from tak.boundary import design, layout, linkage, linksurface, native
from tak.cli.report.runreport import kit_section, markdown
from tak.cli.report.status import status
from tak.core import lexical
from tak.core.util import TakError, now, one_line, read_json
from tak.driver import frozen
from tak.driver.modulenumbers import module_cost, module_numbers
from tak.phases.analyze import examples
from tak.phases.analyze import reportsection as analyze_report
from tak.phases.build import designreport, verify
from tak.phases.common import master, size
from tak.phases.deps import depsreport
from tak.phases.finish import matcheck
from tak.phases.measure import lead
from tak.phases.measure.loops import TESTFIX
from tak.phases.modules import wire
from tak.phases.modules.loops import INTFIX, WIREFIX
from tak.run import env, hints, modulesjson, recipe, runcopy, trust
from tak.run.codefiles import scan_markers
from tak.run.models import shown
from tak.run.ws import ModuleWorkspace, Workspace
from tak.source import analyze, moduletree
from tak.testing import (
    deliver,
    kepttarget,
    leftout,
    mixedbook,
    modcoverage,
    rounds,
    unmeasured,
)
from tak.testing.acceptance import report as acceptance_report
from tak.testing.acceptance import secretenv
from tak.testing.diff import corpus, reach
from tak.testing.target import symbols
from tak.testing.target.symbols import def_reader
from tak.testing.translated import owntests
from tak.units import decisions, gen
from tak.units.plan import (
    build_units,
    dropped,
    oversized_units,
    unit_files,
)


def _rate(h: dict, digits: int) -> str:
    """A test round's pass rate of its translated tests for a table; in words when the round has none (no test to
    run, or the tests did not build): 0 of 0 tests is no "0%"."""
    if h.get("tests_none"):
        return "no tests"
    return w.removeprefix("translated ") if (w := rounds.no_rate(h)) else format(h["pass_rate"], f".{digits}%")


def _modules_section(ws: Workspace) -> list[str]:
    """A repo split into modules: each module's test rounds and mixed build, the edges, the final check. It is the
    whole run's table, read at the top whichever workspace asks (a module at work is the run's current one, and its
    own state names no module that is done)."""
    ws = ws.top
    done = ws.modules_done
    if not done:
        return []
    md = modulesjson.modules(ws)
    out = ["## Modules", "", f"Migrated one by one: {' → '.join(md.get('order', []))}.", "",
           ("| module | lines | test rounds (last: pass rate, difftest) | mixed build (last round: passed) | hours | "
           "agents' cost | units sent (retries) |"),
           "|---|---|---|---|---|---|---|"]
    loc = {m["id"]: m.get("loc", "") for m in md.get("modules", [])}
    for m in done:
        st = ModuleWorkspace(ws, m).state
        th = st.get("testfix", {}).get("history", [])
        ih = st.get("integrate", {}).get("history", [])
        tl = (f"{len(th)}: {_rate(th[-1], 1)}, "
              f"{th[-1]['diff_matched']}/{th[-1]['diff_total']}") if th else "—"
        il = f"{ih[-1]['passed']}/{ih[-1]['total']} (round {ih[-1]['round']})" if ih else "not needed"
        n = module_numbers(ws, m)
        out.append(f"| `{m}` | {loc.get(m, '')} | {tl} | {il} | {n['hours']} | {module_cost(n)}"
                   f"{'' if n['cost_complete'] or n['agent_cost_usd'] is None else '+'} | {n['units']} ({n['retries']}) |")
    edges = wire.edges(ws)
    out += edge_rows(ws, edges)
    out += ["", linksurface.edges_check(ws, edges)]
    f = read_json(mixedbook.wdir(ws) / "final.json", default={})
    if f:
        out += ["", "Final check: " + "; ".join(wire.final_counts(f, "every module's mixed-build cases")) + "."]
    return out + [""]


# ---- how far to trust the delivery: the warnings ledger (tak/run/trust.py) as REPORT.md says it
MADE_UP = ("tests.map_extra", "tests.map_unknown_target", "tests.support_has_tests")   # a target test the source lacks


def _round_parts(x: dict) -> list[str]:
    """One test round's measures (a line of testfix's history), counted by groups of failures."""
    # Use counts when there are no translated tests so an unmeasured suite is not reported as a zero pass rate.
    total = x.get("tests_total")
    if why := rounds.no_rate(x):
        tests = why
    elif total is not None:
        tests = f"translated tests {x.get('tests_passed', 0)}/{total} pass"
    else:                                       # a round recorded before rounds kept their counts
        tests = f"translated tests {x.get('pass_rate', 0):.0%} pass"
    parts = [tests]
    if x.get("diff_total"):
        parts.append(f"difftest {x['diff_matched']}/{x['diff_total']} cases match the old program")
    elif x.get("diff_not_run"):
        parts.append(f"difftest not run ({x['diff_not_run']})")
    if "corpus_runs" in x:
        parts.append(f"input corpus: {x['corpus_runs'] - x['corpus_matched']} of {x['corpus_runs']} runs differ, "
                     f"in {x.get('corpus_groups', 0)} groups")
    if "acc_total" in x:
        parts.append(f"acceptance {x['acc_passed']}/{x['acc_total']}")
    if "kept_total" in x:
        parts.append(f"kept suites {x['kept_passed']}/{x['kept_total']}")
    return parts


def _measures(ws: Workspace) -> list[str]:
    """The delivered round's measures (the last round the fix loop's agent measured), by failure group."""
    top = ws.top
    out = []
    w = (top.state.get("wire") or {}).get("history") or []
    h = (top.state.get("testfix") or {}).get("history") or []
    if w:                               # the whole target's last check: no round of it is put back
        x = w[-1]
        out.append(f"- Final check of the whole target (round {x['round']}): build {'ok' if x['build_ok'] else 'FAILED'}, "
                   f"tests {x['tests_passed']}/{x['tests_total']}"
                   + (f", mixed-build cases {x['mixed_passed']}/{x['mixed_total']}" if "mixed_total" in x else "")
                   + (f", kept suites {x['kept_passed']}/{x['kept_total']}" if "kept_total" in x else "")
                   + (f", acceptance {x['acc_passed']}/{x['acc_total']}" if "acc_total" in x else "")
                   + f"; {x['failures']} failures left"
                   + (f", {k} of them pass in the delivered repo's own check"
                      if (k := len(master.passed_later(top, WIREFIX))) else ""))
    elif h:
        x = h[-1]
        parts = _round_parts(x)
        # the round's tests are the translated ones and the ones units wrote for their own code: said apart
        if x.get("tests_total") is not None and (sp := owntests.split(top, x.get("tests_passed", 0), x["tests_total"])):
            parts[0] = f"tests {x.get('tests_passed', 0)}/{x['tests_total']} pass ({sp})"
        out.append(f"- Delivered code (test round {x['round']}, the last one the fix loop's agent measured): "
                   + "; ".join(parts))
    if n := len(master.known(top, TESTFIX)):
        out.append(f"- Delivered with {n} known failures (each a group of failing runs; see Known failures)")
    if h and not w and (k := len(master.passed_later(top, TESTFIX))):
        out.append(f"- {k} failures of test round {h[-1]['round']} pass in the delivered repo's own check: not "
                   "failures of the delivery (see the fix loop)")
    return out


def _in(x: dict) -> str:
    return f" (module {x['module']})" if x.get("module") else ""


def _first(x: dict) -> str:
    return (x.get("errors") or [""])[0][:200]


def trust_section(ws: Workspace) -> list[str]:
    """REPORT.md, first: what the run took although a check failed, and the measures by groups of failures."""
    ls = trust.lines(ws)
    out = ["## How far to trust this delivery", ""]
    if not ls and (n := sum(1 for x in ws.top.state.get("notes", []) if x.get("level") == "warn")):
        out.append(f"No line in .tak/warnings.jsonl, but {n} [warn] notes (Notes, at the end): read those (a run "
                   "begun before the kit kept this ledger has what it took although a check failed only there).")
    elif not ls:
        out.append("No warnings: every unit's answer passed its checks, and every measure ran.")
    else:
        c = trust.counts(ws)
        out.append(f"{len(ls)} warning{'s' if len(ls) > 1 else ''}: " + ", ".join(f"{c[a]} {trust.SAID[a]}" for a in trust.ACTIONS if c.get(a))
                   + " (every line: .tak/warnings.jsonl).")
        made = [x for x in ls if set(x.get("checks") or []) & set(MADE_UP)]
        if made:
            out += ["", ("Translated tests that may be made up or mapped to the wrong source case (a target test "
                         "the source does not have):"), ""]
            out += [f"- `{x['unit']}`{_in(x)}: {_first(x)}" for x in made[:20]]
        unm = [x for x in ls if x.get("action") == "not_measured"]
        if unm:
            out += ["", ("Measures that cannot run on this target (a field of its profile, or a command of its "
                         "recipe, that they need is missing; what they check is not checked):"), ""]
            out += [f"- `{x['unit']}`{_in(x)}: {_first(x)}" for x in unm[:30]]
        idle = [x for x in ls if x.get("not_run") and x.get("action") != "not_measured"]
        if idle:
            out += ["", "Test suites or measures that did not build or run (what they check is not checked):", ""]
            out += [f"- {x['phase']} `{x['unit']}`{_in(x)}: {_first(x)}" for x in idle[:20]]
        by_check = Counter(k for x in ls for k in (x.get("checks") or [x.get("kind") or "(no named check)"]))
        out += ["", "| check or kind | warnings |", "|---|---|"]
        out += [f"| `{k}` | {n} |" for k, n in by_check.most_common(30)]
        by_mod = Counter(x.get("module") or "(whole repo)" for x in ls)
        if len(by_mod) > 1 or "(whole repo)" not in by_mod:
            out += ["", "| module | warnings |", "|---|---|"] + [f"| {m} | {n} |" for m, n in by_mod.most_common(30)]
        out += ["", "| phase | unit | what tak did | last error | then |", "|---|---|---|---|---|"]
        out += [f"| {x['phase']} | `{(x['module'] + ':') if x.get('module') else ''}{x['unit']}` | {x['action']} | "
                + _first(x).replace("|", "\\|") + f" | {x.get('next', '')} |"
                for x in ls[:100]]
        if len(ls) > 100:
            out.append(f"| … | {len(ls) - 100} more | | | |")
    if m := _measures(ws):
        out += ["", *m]
    out += designreport.report_lines(ws.top)
    if not_kept := analyze.suitereview.report_lines(ws.top):
        out += ["", ("Test suites of the old repo not run as they are on the new code (a kept suite, with the old "
                     "code's own answers, is the strongest measure; these are not):"), ""]
        out += [f"- {x}" for x in not_kept]
    return out + [""]


def _fix_loops(ws: Workspace) -> list[str]:
    """How the agent of each fix loop left it (tak/phases/common/master.py `section`): the run's test-fix loop; in a repo
    split in modules, each module's test-fix loop and mixed build, then the final check."""
    top = ws.top
    out = master.section(top, TESTFIX)
    done = top.modules_done
    for mw in [*top.done_spaces(), *(w for w in top.module_spaces() if w.module not in done)]:
        out += master.section(mw, TESTFIX) + master.section(mw, INTFIX)
    return out + master.section(top, WIREFIX)


def edge_rows(ws: Workspace, edges: list[dict]) -> list[str]:
    """The table of edges between modules: the way the caller reaches the called module (its boundary-designer's
    answer), what checked that way (designreport.checked: the same words whether a card serves the way or not), and the
    final wire's choice."""
    if not edges:
        return []
    out = ["", "| edge | way | checked by | final wire |", "|---|---|---|---|"]
    for e in edges:
        d = read_json(wire.decision_path(ws, wire.uid(e)), default={})
        tag = (" (found only by the old build" + (", against the order" if e.get("late") else "") + ")"
               if e.get("link_pair") else f" (+{len(e['link_names'])} names from the old build)"
               if e.get("link_names") else "")
        way = design.way_into(ws, e["to"], e)
        way = "" if way == linkage.UNKNOWN else way       # a draft with no card fits: nothing said yet
        out.append(f"| `{e['from']}` → `{e['to']}`{tag} | {f'`{way}`' if way else 'none said'}"
                   f"{' (deferred)' if e.get('deferred') else ''} | {designreport.checked(ws, e['to'])}"
                   f" | {d.get('action', '—')}: {d.get('reason', '')} |")
    return out


def _models_section(ws: Workspace, s: dict) -> list[str]:
    out = ["## Models", "", ("Resolved from the `models` config (first try; see `tak models`). A tier that config "
           "`models.map` points at another model shows both: `tier → the model it runs on`."), "",
           "| phase | agent | model | effort |", "|---|---|---|---|"]
    return out + [f"| {r['phase']} | {r['agent']} | {shown(r)}"
                  f"{' → ' + r['runs_on'] if r.get('runs_on') else ''} | {r.get('effort', '(driver)')} |"
                  for r in s["models"]] + [""]


def _left_out_section(ws: Workspace) -> list[str]:
    """What the target leaves out on purpose, and the tests that are not counted because of it."""
    try:
        gone = dropped(ws, moduletree.tree(ws))
    except TakError:                                    # no docs yet: nothing was planned
        gone = {}
    books = leftout.lines(leftout.rows(ws))      # every book of the workspace and of each module (tak/testing/leftout.py)
    if not (gone or books):
        return []
    out = ["## Left out on purpose", ""] + books
    if gone:
        out += ["Source names the plan leaves out (sidecar `dropped`):", ""]
        out += [f"- `{k}` ({v['node']}): {v['reason']}" for k, v in sorted(gone.items())] + [""]
    return out


def _code_lines(path, style) -> int:
    if not path.is_file():
        return 0
    return sum(1 for ln in lexical.strip(path.read_text(errors="replace"), style).splitlines() if ln.strip())


def _unit_size_section(ws: Workspace) -> list[str]:
    """Lines of code each unit translated against the lines it wrote (comments and blank lines left out), lowest
    share first: a unit given far more source than one agent can translate writes a sketch, and shows up at the
    top. Only to read."""
    try:
        tree = moduletree.tree(ws)
        units = [u for u in build_units(ws, tree) if u.kind == "impl"]
    except TakError:                                     # no docs or plan yet
        return []
    rows = []
    for u in units:
        files = unit_files(ws, tree, u)
        if not files or (u.sources is None and sum(1 for x in units if x.node == u.node) > 1):
            continue                                     # an old plan's units that share their node's files
        src = sum(_code_lines(ws.source / f, ws.profile.source) for f in files)
        tgt = sum(_code_lines(ws.target / f, ws.profile.target) for f in u.owned_files)
        if src:
            rows.append((tgt / src, u.id, len(files), src, tgt))
    if not any(r[4] for r in rows):                      # nothing written yet
        return []
    rows.sort()
    out = ["## Translated size per unit", "",
           ("Lines of code (no comments, no blank lines) of the source files each unit translates, and of the files "
            "it wrote, lowest share first. A unit far below the others may hold a sketch, not a translation."), "",
           "| unit | source files | source lines | target lines | target / source |",
           "|---|---|---|---|---|"]
    out += [f"| `{uid}` | {n} | {src} | {tgt} | {r:.0%} |"
            for r, uid, n, src, tgt in rows[:100]]
    if len(rows) > 100:
        out.append(f"| … {len(rows) - 100} more | | | | |")
    if big := oversized_units(ws, tree):
        out += ["", "Units of one source file bigger than 1.5x the leaf budget (a file is not split further): " +
                ", ".join(f"`{uid}` (`{f}`, ~{t} tokens)" for uid, f, t in big)]
    return out + [""]


def advice_section(ws: Workspace, adv: dict[str, list[str]]) -> list[str]:
    """What tak's rules see in the delivered code (a fresh scan): the contracts a file breaks (forbidden, std_only),
    then the advice per unit (stub markers), and what the
    target's profile gives no way to look for. This is advice, which can be wrong."""
    t = ws.profile.target
    named = {uid: [(getattr(p, "check", ""), p) for p in ps] for uid, ps in adv.items()}
    out = ["", "## Contracts", ""]
    broken = [(uid, p) for uid, ps in sorted(named.items()) for c, p in ps if c in ("forbidden", "std_only")]
    if layer := designreport.contract_lines(ws.top):
        out += ["The ways chosen for the callers still in the old language need packages the run allows none of:",
                *layer, ""]
    if broken:
        out.append(f"{len(broken)} places break a contract of the run (the target's or the run's forbidden "
                   "patterns: advice; std_only: the agent that wrote the code left them):")
        out += [f"- `{uid}`: {p.split('] ', 1)[-1][:300]}" for uid, p in broken[:60]]
        if len(broken) > 60:
            out.append(f"- ... and {len(broken) - 60} more")
    elif not t.forbidden and not ws.top.config.get("std_only"):
        out.append(f"No contract of the run was looked for: the {t.lang} profile gives no forbidden pattern "
                   "(`forbidden`), and the run allows outside packages.")
    else:
        out.append("No unit's code breaks a contract of the run ("
                   + ", ".join([*(["forbidden patterns"] if t.forbidden else []),
                                *(["std_only"] if ws.top.config.get("std_only") else [])]) + ")"
                   + ("" if t.forbidden else f"; the {t.lang} profile gives no forbidden pattern to look for") + ".")
    out += ["", "## Advice left in units' code", "",
            ("A fresh scan with the target profile's rules. This advice decides nothing, and a rule "
             "can be wrong (a marker in a string)."), ""]
    if not t.stub_markers:
        out.append(f"- No stub marker to look for: the {t.lang} profile has no `stub_markers`.")
    if not def_reader(ws):
        out.append(f"- Definitions not read: the {t.lang} profile has no way to read where a name is defined (no "
                   "`symbols` tool, no parser here): the library gaps are taken "
                   "as the test gate agent says (the tests' build after the unit adds them is the check).")
    rest = [(uid, [p for c, p in ps if c not in ("forbidden", "std_only")]) for uid, ps in sorted(named.items())]
    rest = [(uid, ps) for uid, ps in rest if ps]
    by: dict[str, int] = {}
    for _, ps in rest:
        for p in ps:
            k = getattr(p, "check", "") or "protocol"
            by[k] = by.get(k, 0) + 1
    out.append(f"- {len(rest)} units with advice now" + (": " + ", ".join(f"{k} {n}" for k, n in sorted(by.items()))
                                                         if by else "") + ".")
    for uid, ps in rest[:100]:
        out.append(f"  - `{uid}`: " + "; ".join(ps[:4]) + (f"; ... ({len(ps) - 4} more)" if len(ps) > 4 else ""))
    if len(rest) > 100:
        out.append(f"  - ... and {len(rest) - 100} more units")
    try:
        sn = verify.stub_numbers(ws)
    except Exception:  # plan incomplete / conflicts, as status() says  # noqa: BLE001
        sn = None
    if sn and (sn["left"] or sn["wrote"]):
        top = sorted(sn["units"].items(), key=lambda kv: (-kv[1], kv[0]))
        out.append(f"- Stub bodies the scaffold wrote that nobody replaced (a line with the stub marker and the "
                   f"scaffold's tag; such a body only raises when it is called): {sn['left']}"
                   + (f" of {sn['wrote']}" if sn["wrote"] is not None else "")
                   + (f", in {len(top)} units: " + ", ".join(f"`{u}` {n}" for u, n in top[:30])
                      + (f", and {len(top) - 30} more" if len(top) > 30 else "") if top else "") + ".")
    if t.stub_markers:
        m = scan_markers(ws, [*t.stub_markers, "TODO"], code_only=False)
        out.append("- Markers in all target code (comments too): " + ", ".join(f"`{k}` {v}" for k, v in m.items()))
    return out


def _advice(ws: Workspace) -> list[str]:
    """What tak's rules see in each unit's code at the report (none when the plan is not whole)."""
    try:
        adv = verify.code_advice(ws)
    except Exception:  # plan incomplete / conflicts, as status() says  # noqa: BLE001
        adv = {}
    return advice_section(ws, adv)


def _head(ws: Workspace) -> list[str]:
    prof = ws.profile
    return [f"# Migration report — {prof.source.lang} → {prof.target.lang}", "",
            f"- Source: `{ws.state['source']}`", f"- Target: `{ws.target}`", f"- Generated: {now()}",
            *(["- Hints: off (`hints=off`): the run read none of the kit's hand-written knowledge (tak/run/hints.py)"]
              if hints.off(ws) else []), ""]


def _structure(ws: Workspace, s: dict) -> list[str]:
    return ["## Structure", "",
            f"- Source modules: {s.get('modules', '?')} ({s.get('leaves', '?')} leaves)"
            + (f"; {s['plan']['no_code']} hold no code to translate (only tests, docs, copied or kept code), so "
               "they have no plan" if s.get("plan", {}).get("no_code") else ""),
            f"- Implementation/integration units: {s.get('units', '?')}",
            ""]


def _run_log(ws: Workspace, runlog: dict | None) -> list[str]:
    return markdown(runlog) if runlog else []


def _tests_head(ws: Workspace) -> list[str]:
    return ["## Tests", "", *modcoverage.table(ws)]


def _rounds(ws: Workspace, s: dict) -> list[str]:
    """The test rounds' table, after the Tests section's parts of other fields."""
    out = []
    if s["testfix"]["history"]:
        out += ["| round | pass rate | difftest matched | acceptance passed | kept suites passed |",
                "|---|---|---|---|---|"]
        rates = {h["round"]: _rate(h, 2) for h in ws.state["testfix"].get("history", [])}
        out += [f"| {r} | {rates.get(r) or format(pr, '.2%')} | {dm} | {ap} | {kp} |"
                for r, pr, dm, ap, kp in s["testfix"]["history"]]
    return out + [""]


def _interruptions(ws: Workspace, s: dict) -> list[str]:
    if not s.get("interruptions"):
        return []
    out = ["", "## Interruptions", "",
           ("Runs cut short (killed, stuck, session limit, crash), and agents that did not return. They did not "
            "count as tries; each unit cut counted one interruption, unless the driver run, or the job that "
            "ran the agents, was cut by a cause outside the run (a usage limit, the model's API down or "
            "refusing). The last column is the first error an agent of the run printed, if any."), "",
           "| phase | when | why | units affected | first agent error |", "|---|---|---|---|---|"]
    for i in s["interruptions"]:
        us = ", ".join(f"`{u}`" for u in i["units"][:10]) + (f" … ({len(i['units'])})" if len(i["units"]) > 10 else "")
        err = next(iter((i.get("errors") or {}).values()), "")
        err = one_line(err, 200).replace("|", "/")
        out.append(f"| {i['phase']} | {i['at']} | {i['reason']} | {us or '—'} | {err or '—'} |")
    return out


def _deaths(ws: Workspace, s: dict) -> list[str]:
    if not s.get("agent_deaths"):
        return []
    out = ["", "## Agents that ended without a result", "",
           ("The agent itself ended the run (a reply over the output cap, no valid result, or none at all). "
            "Each counted as a try; the unit's next brief said why."), "",
           "| phase | when | unit | why |", "|---|---|---|---|"]
    for d in s["agent_deaths"]:
        why = one_line(d["why"], 160).replace("|", "/")
        out.append(f"| {d['phase']} | {d['at']} | `{d['unit']}` | {why} |")
    return out


def _notes(ws: Workspace) -> list[str]:
    return ["", "## Notes", "", *(f"- [{n['level']}] {n['msg']}" for n in ws.state.get("notes", []))]


def write_report(ws: Workspace, runlog: dict | None = None) -> str:
    """REPORT.md: its parts in order, each a function of the workspace that gives its lines (a part starts or ends
    with its own blank line). The status is read first, then the measures this target cannot run are put in the
    ledger, which "How far to trust" reads."""
    s = status(ws)
    unmeasured.note(ws)
    parts = (
        _head,
        lead.report,                            # the run ended before the new code was done
        deliver.report.headline,                # a delivery that failed its check says so before anything else
        trust_section,                          # first: what the run took although a check failed
        kit_section,                            # only when the kit changed during the run
        partial(_structure, s=s),
        _unit_size_section,
        decisions.section,
        reach.section,
        partial(_run_log, runlog=runlog),
        partial(_models_section, s=s),
        analyze_report.section,
        depsreport.section,
        _modules_section,
        _tests_head,
        gen.section,
        native.section,
        layout.section,
        partial(_rounds, s=s),
        corpus.section,
        _left_out_section,
        acceptance_report.section,
        _fix_loops,
        kepttarget.not_built_section,
        hints.report_section,                   # the kit's notes agents said were wrong for their work
        size.report_section,                    # how big the briefs were, and how many the shell tool cut
        examples.section,                       # how many rules of the bridge have a runnable example
        runcopy.section,                        # where the run's profile differs from the kit's
        recipe.section,                         # the commands of each side, and who wrote them
        env.section,                            # the tools an agent installed for the run (--yolo)
        matcheck.section,
        deliver.report.section,
        deliver.report.measure_section,
        deliver.report.own_tests_section,
        deliver.report.unheld_section,
        deliver.report.moved_section,           # the files a fix loop's agent moved, and the books that follow
        symbols.section,
        _advice,
        partial(_interruptions, s=s),
        partial(_deaths, s=s),
        frozen.section,
        _notes,
    )
    lines = [line for part in parts for line in part(ws)]
    text = secretenv.redact("\n".join(lines) + "\n", secretenv.values(ws))
    (ws.root / "REPORT.md").write_text(text)
    return text
