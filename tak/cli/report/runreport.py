"""REPORT.md's run log: the table of runlog.json's numbers (`markdown`, from what tak/cli/report/runlog.py `build` made)
and the warning when the kit changed during the run (`kit_section`). tak/cli/report/reportmd.py puts them in REPORT.md.

A cost that is no number is said in words, by why (no price for the model, tokens nobody read), never as $0."""

from __future__ import annotations

from tak.driver import journal
from tak.driver.programs import harness
from tak.run.ws import Workspace


def kit_section(ws: Workspace) -> list[str]:
    """REPORT.md: only when the kit changed during the run."""
    k = journal.kit_summary(ws)
    if not k.get("changed"):
        return []
    out = ["## The kit changed during this run", "",
           ("The kit's code was not the same at every start of this run (`.tak/runlog/kit.jsonl`): its numbers do not "
           "compare with another run's. Runs compare when the kit stays the same from start to end."), "",
           "| first seen | how | version | commit | changes not committed |", "|---|---|---|---|---|"]
    out += [f"| {m['at']} | {m['kind']} | {m.get('version')} | {(m.get('sha') or '?')[:12]} | "
            f"{'yes (' + str(m.get('diff')) + ')' if m.get('dirty') else 'no'} |" for m in k["marks"]]
    return out + [""]


WHY = {"unpriced": "unpriced", "not_measured": "not measured"}      # a cost that is no number, in REPORT's words


def _fmt_usd(v, missing: dict | None = None) -> str:
    """An amount of REPORT.md. None is never $0: it is said in words, by why its parts have no number (`missing`,
    pricing.Usd's: no price for the model, or tokens nobody read). A sum that leaves some parts out names how many."""
    left = [f"{n} {WHY[k]}" for k, n in (missing or {}).items() if n]
    if v is None:
        return next((WHY[k] for k, n in (missing or {}).items() if n), "not known")
    return f"${v:,.2f}" + (f" (+{', '.join(left)})" if left else "")


def _cost_cell(r: dict) -> str:
    """REPORT.md's Cost: the total, what is in it and what is not. A run none of whose parts has a cost has no
    total, not $0.00; one that leaves agents out says so, and gives no cost per 1K lines."""
    c, w = r["cost"], r["wall"]
    cw = c.get("codewiki") or {}
    if not w["driver_runs"] and not cw.get("runs") and not c.get("process_agents"):
        return "not measured (no driver run log was read: `tak runlog ingest`)"
    total, per_1k = c["total_usd"], r["loc"]["usd_per_1k_source_lines"]
    na, nm, pa = c.get("unpriced_agents"), c.get("not_measured_agents"), c.get("process_agents")
    out = "not known" if total is None else _fmt_usd(total) + (" (not the whole run)" if na or nm else "")
    out += " (part estimated)" if c["estimated"] else ""
    if cw.get("runs"):
        out += (f" (CodeWiki {_fmt_usd(cw['cost_usd'])} of it, {cw['calls']} calls)" if cw["cost_usd"] is not None
                else f" (CodeWiki's {cw['calls']} calls have no price)")
    if cw.get("not_measured"):
        out += f" (CodeWiki not measured for {cw['not_measured']} of its runs: no usage in their metadata.json)"
    if c.get("unpriced"):
        out += (f" (no price for {', '.join(c['unpriced'])}: "
                + (f"{na} of {pa} agents have no cost and are not in this sum" if na else
                   "the agent program's guess, or its tokens alone") + "; set config `prices`)")
    if nm:
        out += f" ({nm} of {pa} agents not measured: their program's card reads no tokens)"
    if per_1k is not None:
        out += f"; {_fmt_usd(per_1k)} per 1K source lines"
    if i := c.get("inherited"):
        out += f"; since this clone was made (the original run before it: {_fmt_usd(i['total_usd'])})"
    # what the programs and config `prices` count is the price list's: an account on a plan pays the plan
    return out + ("; at list prices (an account on a plan pays its plan, not this)" if total is not None else "")


def _calls_rows(r: dict) -> list[tuple[str, str]]:
    """REPORT.md's rows of how the calls to the model went. A row nothing of the run measured says so (a run with
    no driver log read, an agent program whose log does not say it); it never reads 0. One that some agents of the
    process route did not say names how many."""
    k, c, drivers = r["calls"], r["cost"], r["wall"]["driver_runs"]
    agents = c.get("process_agents") or 0
    none = ("not measured (the agent program's log does not say)" if agents else
            "not measured (no driver run log was read)")

    def cell(key: str, text) -> str:
        if k.get(key) is None:
            return none
        n = (k.get("not_measured") or {}).get(key)
        return text() + (f"; not measured for {n} of {agents} agents" if n else "")
    asked = set(k["requested"])
    other = [m for m in k["answered"] or {} if asked and m not in asked]
    who = "the driver's and its agents'" if drivers else "the agents'"
    where = "transcripts and agent logs" if drivers and agents else "agent logs" if agents else "transcripts"
    return [
        ("Time waiting on the model", cell("api_hours", lambda: f"{k['api_hours']:.1f} h ({who} summed: they run side "
                                                                "by side)")),
        ("Input read from the cache", ", ".join(f"{m} {v:.0%}" for m, v in c.get("cache_read_share", {}).items())
         or "—"),
        ("Models that answered", cell("answered", lambda: (
            ", ".join(f"{m} ({n} messages)" for m, n in k["answered"].items()) or "—")
            + (f"; not the model asked ({', '.join(sorted(asked))}): {', '.join(other)}" if other else ""))),
        ("Context compactions", cell("compactions",
                                     lambda: f"{k['compactions']} in {k['compacted_transcripts']} {where}")),
        ("Tool calls", cell("tools", lambda: f"{sum(k['tools'].values()):,} ({k['tool_errors']} failed)")),
        ("API errors", ", ".join(f"{e} {n}" for e, n in sorted(k["api_errors"].items())) or "none"),
        ("Agent program", _programs(k)),
    ]


def _programs(k: dict) -> str:
    """The agent programs of the run, with their versions: the driver's, whose agents run inside it, and each card's
    of the process route (a runlog.json made before it named them: Claude Code's versions alone)."""
    h = k.get("harnesses")
    if h is None:
        v = k.get("claude_code_versions") or []
        return f"{harness.DRIVER} {', '.join(v)}" if v else "—"
    out = []
    for name, g in h.items():
        who = (["driver, with its workflows' agents"] if g.get("driver") else []) + \
            ([f"{g['agents']} agents, each a process of its own"] if g.get("agents") else [])
        out.append(f"{name} {', '.join(g.get('versions') or []) or '(version not known)'} ({'; '.join(who)})")
    return "; ".join(out) or "—"


def markdown(r: dict) -> list[str]:
    loc_s, loc_t = r["loc"]["source"] or {}, r["loc"]["target"] or {}
    c, w, t, d = r["cost"], r["wall"], r["tests"], r["difftest"]
    rows = [
        ("Lines of code (source → target)", (f"{loc_s.get('code', '—')} → {loc_t.get('code', '—')} "
                                            f"({loc_s.get('tool') or 'tokei missing'}; no tests)")),
        ("Cost", _cost_cell(r)),
        ("Cost per model", ", ".join(f"{m} {_fmt_usd(v, {'unpriced': 1} if v is None else None)}"
                                     for m, v in c["per_model_usd"].items()) or "—"),
        ("Cost per phase", ", ".join(f"{p} {_fmt_usd(v, (c.get('per_phase_missing') or {}).get(p))}"
                                     for p, v in c["per_phase_usd"].items()) or "—"),
        ("Wall time", f"{w['total_hours']:.1f} h total, {w['driver_hours']:.1f} h in {w['driver_runs']} driver runs"
                      " (their waits on workflows in it)"
                      + (f", {w['jobs_hours']:.1f} h in {w['jobs']} jobs" if w.get("jobs") else "")
                      + "".join(f", {k} waits {v:.1f} h" for k, v in w["waits_hours"].items())
                      + "".join(f", commands waited {v:.1f} h for the {k} lock" for k, v in
                                w.get("lock_wait_hours", {}).items() if v >= 0.05)
                      # from 0.05 h, as the lock's cell: a restart's few seconds would read "stopped 0.0 h"
                      + (f", runner stopped {s:.1f} h (not in the phases)"
                         if (s := w.get("stopped_hours") or 0) >= 0.05 else "")),
        ("Wall time per phase", ", ".join(f"{p} {h:.1f} h" for p, h in w["per_phase_hours"].items())
                                + "".join(f"; beside the phases, {p} {h:.1f} h (in the hours of the phases it ran "
                                          "beside)" for p, h in (w.get("side_hours") or {}).items())),
        *(_calls_rows(r) if r.get("calls") else []),
        ("Interruptions", str(len(w["interruptions"]))),
        ("Human hours", f"{r['human']['total_hours']:.1f} ({len(r['human']['entries'])} entries)"),
        ("Test pass rate", f"none ({t['none']})" if t and t.get("none") else
                           f"{t['not_run']} (round {t['round']})" if t and t.get("not_run") else
                           f"{t['passed']}/{t['total']} ({t['pass_rate']:.1%}, round {t['round']}"
                           + (f"; {t['ignored']} marked ignored, counted as not passed" if t.get("ignored") else "")
                           + (f"; {t['not_written']} the judge says apply were never written, counted as not passed"
                              if t.get("not_written") else "")
                           + ")" if t else "—"),
        *([("Translated tests checked by",
            f"each unit's map of source cases: {b['units']} units, {b['tests']} tests"
            + (f", {b['none']} source cases left out for the test-judge" if b["none"] else "")
            + (f"; {b['by_name']} units by name only (the recipe lists no tests)" if b["by_name"] else
               "; confirmed by the runner's list")
            + (f"; source cases drafted by the source's runner in {sd['runner']} files, by the parser in "
               f"{sd.get('syntax', sd.get('regex', 0))}" if (sd := b.get("draft")) else ""))]
          if t and (b := t.get("checked_by")) and b.get("units") else []),
        *([("Source test files", (f"{f['tests']} with tests, {f['helpers']} helpers (translated as they are), "
                                  f"{f['skipped']} with nothing to translate (the list of the source test files; "
                                  ".tak/tests/inventory.json)"))]
          if t and (f := (t.get("checked_by") or {}).get("files")) else []),
        ("Difftest", f"not run: {d['skipped']}" if d and isinstance(d.get("skipped"), str) and not d["total"] else
         f"{d['matched']}/{d['total']} matched, {d['flaky']} flaky"
         + (f", {d['source_did_not_run']} left out (the source program did not run)" if d.get("source_did_not_run")
            else "")
         + (f", {d['weak']} weak left out (they pass on a program that does nothing)" if d.get("weak") else "")
         + (f", {d['left_out']} left out by the harness-builder's `cannot_run` or unanswered (see Left out on "
            "purpose)" if d.get("left_out") else "")
         + (f"; fewer cases than min_cases, the harness-builder says: {d['fewer_cases'][:200]}"
            if d.get("fewer_cases") else "")
         if d else "—"),
        ("Acceptance", f"{a['passed']}/{a['total']} passed, {a['not_checked']} not checked ({a['skipped']} skipped)"
         if (a := r.get("acceptance")) else "—"),
        ("Kept source test suites", f"{k['passed']}/{k['total']} passed (round {k['round']})"
         + (f"; {k['weak']} weak cases left out (they pass on a program that does nothing)" if k.get("weak") else "")
         + (f"; {cr['cases']} of {cr['of']} cases cannot run on the source ("
            + ", ".join(f"{n} {kind}" for kind, n in sorted(cr["kinds"].items(), key=lambda x: -x[1]))
            + "; see Left out on purpose)" if (cr := k.get("cannot_run")) else "")
         + (f"; not checked with a program that does nothing (no `programs`): {', '.join(k['not_checked_with_standin'])}"
            if k.get("not_checked_with_standin") else "") if (k := r.get("kept")) else "—"),
        ("Red flags", ", ".join(f"`{k}` {'error (see .tak/logs)' if v is None else v}"
                                for k, v in r["red_flags"].items()) or "—"),
        ("Leftover stubs", ", ".join(f"`{k}` {v}" for k, v in r["stubs"]["markers"].items())
         + f"; {r['stubs'].get('advice_units', r['stubs'].get('unfinished_units', 0))} units with advice in their "
           "code"),
        ("Review of translated functions",
         f"{v['functions']} functions: {v['done']} done, {v['hollow']} hollow, {v['missing']} missing, "
         f"{v['not_needed']} not needed, read once before the test loop; {v['units_with_findings']} units with "
         "findings" + (f", {v['unreviewed_batches']} batches not reviewed" if v["unreviewed_batches"] else "")
         + (f", {v['units_left_out']} units left out (no `sources` in their plan)" if v.get("units_left_out") else "")
         if (v := r.get("review")) else "—"),
    ]
    out = ["## Run log", "", "Machine-readable: `.tak/runlog.json`.", "",
           "| field | value |", "|---|---|"] + [f"| {k} | {v} |" for k, v in rows]
    if c["per_phase_agent_model"]:
        out += ["", "| phase | agent | model | effort | units ok | cost | agent hours |", "|---|---|---|---|---|---|---|"]
        out += [f"| {g['phase']} | {g['agent']} | {g['model']} | {', '.join(g['effort'])} | "
                f"{g['units_ok']}/{g['units']} | {_fmt_usd(g['cost_usd'], {k: g.get(k) for k in WHY})} | "
                f"{g['agent_hours']:.2f} |"
                for g in c["per_phase_agent_model"]]
    if r.get("first_try"):
        out += ["", "First try of implementer units, by model and size (to check `models.small_leaf`):", "",
                "| model | size | passed first try |", "|---|---|---|"]
        out += [f"| {g['model']} | {g['size']} | {g['first_try_ok']}/{g['units']} ({g['rate']:.0%}) |"
                for g in r["first_try"]]
    return out + [""]
