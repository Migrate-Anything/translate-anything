"""Answers to the cases that do not pass on the source.

A test whose expected answer is a run of the old code (a kept suite's case, a difftest case, an acceptance case) needs
that run to mean something: a case that failed, gave two different answers, did not run, or was skipped by its runner
on the old code says nothing about the code. tak never drops such a case by a rule of its own. It saves both runs whole (`tak show`), hands the case back to the agent who wrote it, and that
agent makes it pass or, only when it cannot run here at all, answers it in `cannot_run`:
  {"cases": [ids] | "match": "<a regex every id of the group matches>",
   "kind": "fails_on_source" | "needs" | "changes_each_run", "needs": "network",
   "sign": "<words the saved output of every case of the entry holds>",
   "evidence": ["cmd:<log id>:<first>-<last>"], "why": "<what it needs or why it cannot run, in a sentence>"}
tak checks each entry against the two runs (`settle`): every case it names did not pass (a case that passed twice is
kept, however hard), the sign is in each one's log, a cited log is the log of one of its cases, changes_each_run only
for a case whose two runs differ, each case once. Once the agent's tries are used up, a case not answered is left out
as `unanswered`; the report lists every case left out, by kind, with the agent's reason.

Each caller names its checks by a prefix (`kept.*`, `diff.*`, `acc.*` in tak/core/checks.py) and gives its records:
{id: {"state": ..., "log": <log id>, ...}}; `settle` marks the ones answered with "left_out"."""

from __future__ import annotations

import re
from collections import defaultdict

from tak.core import checks, logs, octets
from tak.core import evidence as ev
from tak.run import dispatched

UNSETTLED = ("fails", "flaky", "did_not_run", "skipped")
NO_RUN = ("exec_error", "timeout", "output_cap", "mem_cap")   # util.run_case: tak could not start the run, or stopped it
SHELL_NO_RUN = (126, 127)       # POSIX sh: the command it was given is not executable, or not found
CANNOT_RUN = ("fails_on_source", "needs", "changes_each_run", "setup")    # the kinds of a case that cannot run at all
# `setup`: its run never reached the old code (the env did not load what it uses); recorded again when the env changes
WHY_MIN = 20

CASE_KEPT = 1500           # characters of each output a failing case keeps in a round's results (the rest: tak show)


def cut_outputs(ws, kind: str, key: str, exp: dict, act: dict, **log) -> tuple[dict, dict, dict | None]:
    """What a failing case's record keeps of its expected and its actual outputs ({field: text}): each cut to
    CASE_KEPT; when one is longer, both are saved whole first, as one log (`kind`, `key`; `log`: logs.save's cmd,
    round, unit). (the expected ones cut, the actual ones cut, the log's record or None)"""
    rec = None
    if any(len(v) > CASE_KEPT for v in (*exp.values(), *act.values())):   # the whole outputs: tak show
        rec = logs.save(ws, kind, key, text="".join(f"--- {side} {f} ---\n{v}\n" for side, d in
                                                    (("expected", exp), ("actual", act)) for f, v in d.items()), **log)
    return ({f: logs.excerpt(v, CASE_KEPT, rec, ws) for f, v in exp.items()},
            {f: logs.excerpt(v, CASE_KEPT, rec, ws) for f, v in act.items()}, rec)

_KINDS = {
    "fails_on_source": "it fails even on the old code on this machine, and no change of the case makes it pass",
    "needs": "it needs what this machine does not have: `\"needs\": \"network\"`, `root`, `hardware`, a service",
    "changes_each_run": "its output changes at each run in a way no `normalize` rule can remove",
    "setup": "its run never reached the old code: the env did not load what it uses, e.g. a module not found; it is "
             "recorded again when the env setup changes"}
SKIPPED_RULE = (
    "- skipped (`\"skipped\"`: a regex of how the suite's runner reports a test it skipped while it still exits "
    "as a pass, e.g. a line `SKIP <test> reason: ...`): give it whenever the runner can skip a test, so a skipped "
    "test is never counted as a pass; a case it skipped because the source build left something out (an extension, "
    "an option) is fixed in `source_build`, not left out. If you do not, tak looks for it: a line with a skip word "
    "that many passing cases print comes back to you as a question; answer it with the regex, or, when it is not a "
    "skip, in `not_a_skip`: [{\"line\": <the line as tak shows it>, \"evidence\": [<file:line of the source>], "
    "\"why\": <a sentence>}].\n")


def kinds(setup: bool) -> tuple[str, ...]:
    """The kinds of an answer. `setup` only where tak records the case again when the env changes (acceptance)."""
    return CANNOT_RUN if setup else tuple(k for k in CANNOT_RUN if k != "setup")


def rules(*, setup: bool = False, skipped: bool = False, named: bool = False) -> str:
    """The rules of `cannot_run`, for a brief. `setup`: the kind is taken (kinds()); `skipped`: the runner's own skips
    (a kept suite's `"skipped"` regex); `named`: an entry names its cases (a config's list, not a case's own answer)."""
    ks = ", ".join(f"`{k}` ({_KINDS[k]})" for k in kinds(setup))
    return (
        "Leave out only a case that is IMPOSSIBLE here, never one that is HARD:\n"
        f"- impossible (`kind`): {ks}.\n" + (SKIPPED_RULE if skipped else "")
        + "- hard, so kept: it runs long (raise its `timeout`), its output is hard to compare or needs `normalize` "
        "(times, addresses, temp paths, pids), the new code may well fail it. A case that is flaky because of a time "
        "or an address gets a `normalize` rule, not an answer; a case that did not run because of a wrong path or a "
        "missing command is fixed (the path, the command, or what it `needs`).\n"
        "An answer: {" + ("\"cases\": [<ids>] or \"match\": \"<a regex every id of the group matches>\", "
                         if named else "")
        + "\"kind\": ..., \"needs\": ... (kind needs), \"sign\": \"<words that the saved output of EVERY case it "
        "answers holds>\" (not needed for changes_each_run), \"evidence\": [\"cmd:<log id>:<first>-<last>\" (the "
        "lines of one of its cases' log that show why; `tak show <log id>` numbers them)], \"why\": \"<what it needs "
        "or why it cannot run, in a sentence>\"}. tak checks: every case it answers did not pass on the source (a case "
        "that passes twice is kept, whatever an answer says), the sign is in each one's log, the cited lines are in "
        "one of their logs. The report lists every case left out, by kind, with your reason.")


def no_run(o: dict | None, shell: bool = False, more: tuple = ()) -> bool:
    """Did this run give nothing to compare: none came out of it (None), tak could not start it or stopped it
    (NO_RUN), or, when tak wrapped the case in a shell (`shell`), the shell could not find or execute what it was
    given (126, 127; a program run directly that exits 127 gives an answer). `more`: an engine's own words (a kept
    suite's split command that printed no case)."""
    if o is None:
        return True
    x = o.get("exit_code")
    return x in NO_RUN or x in more or (shell and x in SHELL_NO_RUN)


def state_of(o: dict | None, o2: dict | None, view, shell: bool = False, more: tuple = ()) -> str | None:
    """What two runs of a case on the source say before an engine's own classes (fails, skipped, weak):
    `did_not_run` when neither gave anything to compare (no_run), `flaky` when one did and the other did not, or
    when what the case compares (`view(run)`) differs, None for one answer. The same rule in every engine."""
    n, n2 = no_run(o, shell, more), no_run(o2, shell, more)
    if n and n2:
        return "did_not_run"
    if n or n2 or view(o) != view(o2):
        return "flaky"
    return None


def out_of_tries(ws, phase: str, unit: str) -> bool:
    """Is this the unit's last try (a check that finds something now cannot send it back)? While its agent is out
    (its dispatch is open) the try it is on is not counted yet: dispatch.close counts it once the agent is back.
    """
    # a part of the measure has no agent of its own: the agent that builds the measure runs its check, and when it is
    # back with the part not in place, the tests phase runs the check once more as the part's last try
    # (tak/phases/measure/step_measure.py `_last`)
    if unit in ((ws.state.get("tests") or {}).get("last") or []):
        return True
    n = ws.attempts(phase, unit) + (1 if dispatched.is_out(ws, phase, unit) else 0)
    return n >= ws.config["max_attempts"]


def log_key(scope: str, cid: str) -> str:
    """The key of the log of a case's two runs on the source (`tak show source:<scope>:<case>`)."""
    return f"source:{scope}:{cid}"


def unsettled(ws, log_kind: str, key: str, state: str, o: dict, o2: dict | None, *, cmd: str,
              unit: str | None = None) -> dict:
    """A case that gave no answer on the source: its two runs saved whole (`tak show`, what a sign is looked for in)
    for the agent who answers it. {"state", "sig", "log"?}."""
    rec = logs.save(ws, log_kind, key, cmd=cmd, exit=o.get("exit_code"), unit=unit or None, text=two_runs(o, o2))
    return {"state": state, "sig": sig(state, o, o2), **({"log": rec["id"]} if rec.get("id") else {})}


def sig(state: str, o: dict, o2: dict | None) -> str:
    """A short mark of how an unsettled case went, to draft groups of them for the agent: the first line the two runs
    differ on (flaky), else the last line it printed (stderr first), its digits as N."""
    def said(text) -> list[str]:                 # lines with a word or a number (a row of `=` says nothing)
        return [ln.strip() for ln in octets.show(text or "").splitlines() if re.search(r"\w", ln)]

    def lines(x):
        return said(x.get("stderr")) + said(x.get("stdout")) if x else []
    if state == "flaky" and o2 is not None:
        a, b = lines(o), lines(o2)
        diff = next((x for x, y in zip(a, b) if x != y), None)
        line = diff if diff is not None else (a[len(b)] if len(a) > len(b) else b[len(a)] if len(b) > len(a) else "")
    else:
        line = (said(o.get("stderr")) or said(o.get("stdout")) or [""])[-1]
    return re.sub(r"\d+", "N", line)[:120]


def two_runs(o: dict | None, o2: dict | None) -> str:
    """Both runs of a case as one log text (what `tak show` prints, what a sign is looked for in)."""
    def run(n, x):
        if x is None:
            return f"--- run {n}: the case did not come out of this run ---\n"
        return (f"--- run {n}: exit {x.get('exit_code')} ---\n--- stdout ---\n{octets.show(x.get('stdout') or '')}\n"
                f"--- stderr ---\n{octets.show(x.get('stderr') or '')}\n")
    return run(1, o) + run(2, o2)


def open_records(records, states=UNSETTLED) -> list[dict]:
    return [e for e in records if e.get("state") in states and "left_out" not in e]


def drafts(records, states=UNSETTLED) -> list[tuple[str, str, list[dict]]]:
    """The unanswered unsettled cases in groups, a draft for the agent: by state and the line each printed last (or
    the first line its runs differ on), the biggest first."""
    by: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for e in open_records(records, states):
        by[(e["state"], e.get("sig", ""))].append(e)
    return sorted(((st, s, es) for (st, s), es in by.items()), key=lambda g: -len(g[2]))


def drafts_text(ws, records, groups: int = 8, ids: int = 3, states=UNSETTLED) -> str:
    out = []
    ds = drafts(records, states)
    for st, s, es in ds[:groups]:
        show = f"; `{logs.ref(ws, es[0]['log'])}`" if es[0].get("log") else ""
        out.append(f"{len(es)} {st}" + (f" `{s}`" if s else "") + " ("
                   + ", ".join(e["id"] for e in es[:ids]) + (" ..." if len(es) > ids else "") + show + ")")
    more = len(ds) - groups
    return "; ".join(out) + (f"; {more} more groups" if more > 0 else "")


def names_problems(e: dict, at: str) -> list[str]:
    """How an entry names its cases: "cases" (a list of case ids) or "match" (a regex every id of them matches),
    one of them (an answer of `cannot_run`, a kept suite's `not_built`)."""
    if ("cases" in e) == ("match" in e):
        return [f'{at}: give "cases" (a list of case ids) or "match" (a regex of case ids), one of them']
    if "cases" in e and not (isinstance(e["cases"], list) and e["cases"]
                             and all(isinstance(x, str) and x for x in e["cases"])):
        return [f'{at}: "cases" must list case ids']
    if "match" in e:
        try:
            re.compile(str(e["match"]))
        except re.error as x:
            return [f'{at}: "match" does not compile: {x}']
    return []


def named_ids(e: dict, ids) -> list[str]:
    """The ids of `ids` an entry names: the listed ones that are there, or every one its "match" fullmatches."""
    if isinstance(e.get("cases"), list):
        have = set(ids)
        return [str(x) for x in e["cases"] if str(x) in have]
    try:
        rx = re.compile(str(e.get("match", "")))
    except re.error:
        return []
    return [x for x in ids if rx.fullmatch(x)]


def entry_problems(e, at: str, named: bool = True, setup: bool = False) -> list[str]:
    """The shape of one answer. `named`: it names its cases ("cases" or "match"; an acceptance case's own answer
    does not); `setup`: that kind is taken (kinds())."""
    if not isinstance(e, dict):
        return [f"{at}: an answer is an object ({{\"kind\", \"sign\", \"evidence\", \"why\"}})"]
    probs = names_problems(e, at) if named else []
    if e.get("kind") not in kinds(setup):
        probs.append(f'{at}: "kind" must be one of {", ".join(kinds(setup))}')
    if e.get("kind") == "needs" and not str(e.get("needs") or "").strip():
        probs.append(f'{at}: "needs" says what the cases need (network, root, hardware, a service)')
    if e.get("kind") in ("fails_on_source", "needs", "setup") and not (isinstance(e.get("sign"), str)
                                                                        and e["sign"].strip()):
        probs.append(f'{at}: "sign" gives the words every case of the entry printed (in its log)')
    if len(str(e.get("why") or "").strip()) < WHY_MIN:
        probs.append(f'{at}: "why" says in a sentence why these cases cannot run here (at least {WHY_MIN} '
                     "characters)")
    evs = e.get("evidence")
    if not (isinstance(evs, list) and evs and all(isinstance(x, str) for x in evs)):
        probs.append(f'{at}: "evidence" lists citations, at least one `cmd:<log id>:<first>-<last>` of the log '
                     "of one of its cases")
    elif not any(ev.CMD.match(ev.unquote(x)) for x in evs):
        probs.append(f'{at}: "evidence" needs one `cmd:<log id>:<first>-<last>`: lines of the log of one of its '
                     "cases")
    return probs


def shape_problems(crs, key: str = "cannot_run") -> list[str]:
    """The shape of a list of answers (`cannot_run` of a config); checked against the runs by settle()."""
    if crs is None:
        return []
    if not isinstance(crs, list) or not all(isinstance(e, dict) for e in crs):
        return [f'"{key}" must be a list of entries ({{"cases" or "match", "kind", "sign", "evidence", "why"}})']
    return [p for k, e in enumerate(crs) for p in entry_problems(e, f"{key}[{k}]")]


def log_has(ws, log_id: str | None, text: str) -> bool | None:
    """Is `text` in the saved log `log_id`? None when there is no such log (nothing to check against)."""
    hits = logs.find(ws, log_id) if log_id else []
    return text in logs.text_of(hits[-1]) if hits else None


def settle(ws, prefix: str, entries: list[dict], uns: dict[str, dict], ran: set[str], name: str,
           unit: str | None = None, full: bool = True, last: bool = False, labels: list[str] | None = None,
           fix: str = "fix its command, `needs`, `normalize`", every: str = "",
           states: tuple = UNSETTLED) -> list[str]:
    """Check the answers `entries` against what the cases did on the source, and mark the unsettled records of `uns`
    they answer ("left_out" in the record). `ran`: every case id that ran (passing ones too). `full`: every case ran,
    so an entry that names a case that does not exist, or matches none, is wrong too. `last`: the agent's tries are
    used up, so a case not answered is left out as `unanswered`. `labels`: how each entry is named in an error
    (default `cannot_run[<k>]`). Problems: the named checks' errors (`<prefix>.cannot_run`, `.can_run`, `.sign`,
    `.unanswered`)."""
    probs: list[str] = []
    taken: dict[str, int] = {}
    labels = labels or [f"cannot_run[{k}]" for k in range(len(entries))]
    for k, en in enumerate(entries):
        bad: list[str] = []
        lab = labels[k]

        def say(check: str, text: str, bad: list[str] = bad, lab: str = lab) -> None:     # bound to this round
            bad.append(text)
            if p := checks.fail(ws, f"{prefix}.{check}", f"{name}:{lab}", f"{lab}: {text}", unit=unit or ""):
                probs.append(p)
        if "cases" in en and isinstance(en["cases"], list):
            ids = [str(x) for x in en["cases"]]
            if full and (gone := [x for x in ids if x not in ran]):
                say("cannot_run", f"no such case here: {', '.join(gone[:5])}")
            if runs := [x for x in ids if x in ran and x not in uns]:
                say("can_run", f"{', '.join(runs[:5])}{' ...' if len(runs) > 5 else ''} passed twice on the source "
                    "(or is weak): a case that runs here is kept, even a hard one; take it out of the entry")
            members = [x for x in ids if x in uns]
        else:
            try:
                rx = re.compile(str(en.get("match", "")))
            except re.error:
                continue                                   # shape_problems says so
            members = [x for x in uns if rx.fullmatch(x)]
            if full and not members:
                say("cannot_run", f'"match" `{en.get("match")}` matches no case that failed, was flaky or did '
                                  "not run, or was skipped, on the source")
        if not members:
            continue
        if twice := [x for x in members if x in taken]:
            say("cannot_run", f"{', '.join(twice[:5])} is in {labels[taken[twice[0]]]} too")
        if en.get("kind") == "changes_each_run" and (same := [x for x in members if uns[x]["state"] != "flaky"]):
            say("cannot_run", f"{', '.join(same[:5])} gave the same answer twice ({uns[same[0]]['state']}): "
                              "changes_each_run is for a case whose two runs differ")
        if sign := str(en.get("sign") or ""):
            nosign = [x for x in members if log_has(ws, uns[x].get("log"), sign) is False]
            if nosign:
                say("sign", f"the sign `{sign}` is not in the log of {', '.join(nosign[:5])}"
                    + (f" (and {len(nosign) - 5} more)" if len(nosign) > 5 else "")
                    + f": `{logs.ref(ws, uns[nosign[0]]['log'])}`; split the entry, or fix those cases")
        mine = {uns[x].get("log") for x in members} - {None}
        for e in en.get("evidence") or []:
            if not isinstance(e, str):
                continue
            if why := ev.problem(ws, e, where=("source", "cmd")):
                say("cannot_run", f"evidence {why}")
            elif (m := ev.CMD.match(ev.unquote(e))) and m["id"] not in mine:
                say("cannot_run", f"evidence {e}: that log is not one of this entry's cases' logs on the source")
        if not bad:
            for x in members:
                taken[x] = k
    for x, e in uns.items():
        if x in taken:
            en = entries[taken[x]]
            e["left_out"] = {"kind": en["kind"], **({"needs": en["needs"]} if en.get("kind") == "needs" else {}),
                             "why": en.get("why", ""), "entry": taken[x]}
    open_ = [e for e in uns.values() if "left_out" not in e and e.get("state") in states]
    if open_ and last:
        for e in open_:
            e["left_out"] = {"kind": "unanswered", "why": "not answered in the unit's tries"}
    elif open_ and (p := checks.fail(
            ws, f"{prefix}.unanswered", name,
            f"{len(open_)} cases fail, are flaky, did not run or were skipped on the source, and no "
            f'entry of "cannot_run" answers them; in groups (a draft, by what each printed last): '
            f"{drafts_text(ws, open_, states=states)}. Make each one pass ({fix}), or, only when it "
            'cannot run here at all, answer it in "cannot_run" (the brief says how'
            + (f"; {every}" if every else "") + ")", unit=unit or "")):
        probs.append(p)
    return probs


def kind_of(lo: dict) -> str:
    return lo["kind"] if lo["kind"] != "needs" else f"needs {lo.get('needs', '?')}"
