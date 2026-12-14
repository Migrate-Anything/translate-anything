"""The brief of the master of a fix loop (tak/phases/common/master.py): one agent that owns the whole loop.

The text is the one a trial ran on copies of three old runs (one agent with these words in place of the rule-driven
fix rounds; on the two runs with a strong model every case passed in the end, 122 of 122 and 51 of
51, and no answer was written by hand). What was added to it since has its own comment. It says what the measure is,
the one rule (the answers come from the old code), and how to hand in. It says nothing of how to fix: that is the
agent's.

Every sentence is one an agent reads: a change to it is measured first (the step run again 5 times, before and after
the change).
"""

from __future__ import annotations

from tak.core.util import TakError, one_line
from tak.phases.common import master
from tak.phases.common.briefing import AGAIN, SUB_AGENTS, _common, _pair_prompt
from tak.run import delivercontract, hints, moved
from tak.run.ws import Workspace
from tak.source.analyze import keptbook
from tak.testing import acceptance, deliver, kepttarget, mixedbook
from tak.testing.diff import difftest
from tak.testing.target import buildplace, review
from tak.testing.translated import testunits
from tak.units.plan import build_units

OWNERS_MAX = 40         # failing cases of round 0 shown per unit in the hint of draft owners
REVIEW_MAX = 40         # findings of the code review shown in the test loop's brief; the rest: .tak/review/
REASON_MAX = 300        # characters of a reviewer's reason shown there; the whole of it: .tak/review/
# A master's job is all of it: the build's master (below)
IN_CHARGE = ("You are in charge of the whole job. You decide what to look at, what to fix, in what order, and when "
             "you are done. " + SUB_AGENTS)
# The same for the master of a fix loop, whose job has an end it does not choose: every case. The agent that owned
# the fix loop of a big program stopped with 63 cases failing and wrote of most of them that a part of the old
# program (a file format's reader and writer) was not written in the new code yet: the words then said "you decide
# ... when you are done", and its check asked only for a line per case left. So "and when you are done" is gone
# here, and the brief says whose work an unwritten part is, and that sub agents are the way for a large one.
# Seen in one run; not measured by tries (a try is a whole fix loop of a big program).
ALL_OF_IT = ("You are in charge of the whole job. You decide what to look at, what to fix and in what order. "
             + SUB_AGENTS
             + "The job is every failing case. A case that fails because a part of the old program is not in the "
             "new code yet is one of them: that part is yours to write, however large it is. When it is more than "
             "you can write in one session, split it and have sub agents write the pieces.\n")


def _job(ws: Workspace, phase: str = "testfix") -> str:
    return (
        "\n## Your job\n"
        # The trial's words. "if your program has a tool for that" replaces "with the Agent tool": that is Claude
        # Code's name of it, and the same words go to every agent program. No error behind the change.
        f"A program was rewritten in another language. The new code is in `{ws.target}`. The old code is in "
        f"`{ws.source}` (read-only). A measure compares the new code with the old code, and some of its cases fail. "
        "Make the new code pass the measure.\n\n"
        + ALL_OF_IT
        # Added for the kit: the task every agent gets (tak/driver/task.py) says "only edit files you own" and "never
        # edit files owned by other units". In the trial the agent got no such task. So the brief says, in the task's
        # own word, that all of it is this unit's. No error behind it.
        + f"\nThe files you own: every file under `{ws.target}`, and the measure's own cases, commands and test files "
        "(below). No other unit works while you do.\n"
        + (_mixed_build(ws) if phase == "intfix" else ""))


def _mixed_build(ws: Workspace) -> str:
    """What the measure is in the fix loop of a module's mixed build (a repo split in modules)."""
    return (
        # Added for the kit, no error behind it: what the fixers of a mixed build were told in many words
        # (tak/phases/modules/brief_mixed.py), in a few: where the mixed tree is, that a change of it is saved by its check, and
        # that a done module's files may be changed (the round then runs that module's own tests again).
        f"\nHere the measure is a mixed build: the old build of the whole repo, with the new code of module "
        f"`{ws.module}` in place of its old code. The mixed tree is `{mixedbook.tree(ws)}` (a copy of the old repo, "
        f"already wired to the new code), and `{mixedbook.config_path(ws)}` holds its build commands and its own cases. "
        "Both are yours to change when the wiring is what is wrong. After a change of either, run `tak verify "
        f"hybrid --ws {ws.root}`: it checks the wiring and saves the tree's change as the module's patch. You may "
        "also change the code of a module done before, when the cause of a failing case is there; a round measured "
        "after that runs that module's own tests again, and one that passed before and fails now is a failing case "
        "of the round (`recheck:<module>:...`).\n")


def _failing(lp: master.Loop) -> str:
    """The command (after `tak`) that prints a round's failing cases."""
    return "check failing <n>" + ("" if lp.phase == "testfix" else f" --loop {lp.phase}")


def _mixed(ws: Workspace) -> list:
    """The done modules of a split repo that have a mixed build with recorded answers (tak/phases/modules/hybrid.py)."""
    return [m for m in ws.done_spaces() if mixedbook.config_path(m).exists() and (mixedbook.idir(m) / "baseline.json").exists()]


def _measure_files(ws: Workspace, lp: master.Loop) -> tuple[list, list[str]]:
    """(the files a round's results are in, the measure's own files: its cases and commands), for the parts this
    run's measure has."""
    if lp.phase == "intfix":
        return [mixedbook.idir(ws) / "results_<n>.json"], [f"`{mixedbook.config_path(ws)}`"]
    if lp.phase == "wirefix":
        results, parts = [mixedbook.wdir(ws) / "final_<n>.json"], []
        if keptbook.baselined(ws.top):
            parts.append(f"`{mixedbook.wdir(ws)}/kept/<suite>.json`")
        if mods := _mixed(ws):
            parts.append(f"`{mixedbook.config_path(mods[0]).parent.parent}/<module>/integrate.json`")
    else:
        results = [testunits.tests_dir(ws) / "results_<n>.json", difftest.dt_dir(ws) / "results_<n>.json"]
        parts = [f"`{difftest.dt_dir(ws)}/config.json` and `{difftest.dt_dir(ws)}/cases/`"]
        if kepttarget.ready(ws):
            results.append(keptbook.kdir(ws) / "results_<n>.json")
            parts.append(f"`{keptbook.kdir(ws)}/<suite>/`")
    if acceptance.base.active(ws):
        results.append(acceptance.base.acc_dir(ws) / "results_<n>.json")
        parts.append(f"`{acceptance.base.cases_dir(ws)}/`")
    return results, parts


def _measure(ws: Workspace, lp: master.Loop) -> str:
    w = f"--ws {ws.root}"
    b = master.base(ws, lp)
    results, parts = _measure_files(ws, lp)
    tests_loop = lp.phase == "testfix"
    return (
        "\n## The measure\n"
        # The trial's words; `tak check failing` is the kit's command for what the trial's own script `failing` did.
        f"- `tak {lp.measure('<n>')} {w}` runs the whole measure on the code as it is now and prints "
        f"a summary. `<n>` is a round number. Round {b} has already been run. A round's results are kept, and "
        f"running the same number again only reads them back: use a new number ({b + 1}, {b + 2}, ...) every time "
        "you measure.\n"
        f"- `tak {_failing(lp)} {w}` prints the failing cases of round `<n>`: one key per case, grouped by the "
        "part of the measure it belongs to, and the totals of each part.\n"
        f"- `tak show <key> --round <n> {w}` prints the whole output of one failing case.\n"
        # Added for the kit, no error behind it: an answer recorded once can stop being what the old code gives (a
        # time, a line that depends on load), and the master decides when to ask again. Only the test-fix loop has
        # the command.
        + (f"- `tak check again <n> {w}` runs the failing cases of round `<n>` on the old code once more and prints "
           "the ones the old code now answers otherwise, with both outputs: such a case's recorded answer does not "
           "hold.\n" if tests_loop else "")
        + "- The results of a round are also in files: " + ", ".join(f"`{p}`" for p in results) + ".\n"
        "- To run only a part of the measure yourself, use the commands the measure uses. They are "
        + ("in its own files (" + ", ".join(parts) + ") and " if parts else "") + "in the logs that `tak show` "
        "prints.\n"
        f"- Two facts about `tak {lp.measure('<n>')}`. Only one may run at a time in this workspace. "
        # The second fact is the test round's alone (`tak check run` puts files back and commits; a split repo's
        # final check does neither), so the final check's brief says what holds there. No error behind it.
        + (f"And while it runs, it puts back every file under `{ws.target}` that changes, so an edit made during a "
           f"run is lost. Each run also commits `{ws.target}` (tag `{ws.tag('test-round-<n>')}`).\n" if tests_loop
           else f"And it measures the files under `{ws.target}` as they are while it runs, so an edit made during a "
                "run gives a round of half-changed code.\n"))


def _reopened(ws: Workspace, lp: master.Loop) -> str:
    """The loop was opened again by the delivery: which failures it sent."""
    reo = lp.state(ws).get("reopen") or {}
    if not reo.get("keys"):
        return ""
    keys = reo["keys"]
    return (
        "\n## Why this loop runs again\n"
        # Added for the kit, no error behind it: the words the fixers of a reopened loop were given, for one agent.
        "The fix loop ended once already. Then the delivery step (the new code put back inside a copy of the old "
        f"repo, built and installed by the repo's own build) found {len(keys)} failures of its contract that it "
        "says are the code's, not the delivery's: " + ", ".join(_bug(ws, k) for k in keys[:20])
        + (" ..." if len(keys) > 20 else "") + f". Round {reo.get('base')} measured them: they are among its "
        "failing cases.\n"
        + _kept_files(ws))


def _kept_files(ws: Workspace) -> str:
    """The files the deliverer wrote, kept for this loop (tak/testing/deliver/place.py save_overlay): where they
    are, and that they are this agent's to change. "" when none is kept (the deliverer only deleted files)."""
    top = ws.top
    try:
        c = delivercontract.contract(top)
    except TakError:
        return ""
    names = sorted(deliver.place.overlay_files(top, c["ignore"]))
    if not names:
        return ""
    place = c["place"].strip("/")
    return (
        # In a loop the delivery opened again, an agent moved files, and the deliverer's build file, kept and put
        # back on every round's tree, still listed the old paths; the agent took the kept file for not its own and
        # left the round failing. The hook lets it write that folder (tak/core/owned.py).
        # measured: wrong 5 of 5 without this sentence, 0 of 5 with it.
        "Each round runs the contract with the files the delivery step wrote or changed besides the code (its build "
        f"files) put back from `{deliver.place.overlay_dir(top)}/files/` ("
        + ", ".join(f"`{f}`" for f in names[:8]) + (" ..." if len(names) > 8 else "") + ")"
        + (f", on a tree where the new code sits under `{place}/`" if place not in ("", ".") else "")
        + ": they are yours to change in that folder in this loop, when a change you make to the code needs it (one "
        "of them names a file you moved).\n")


def _bug(ws: Workspace, key: str) -> str:
    """A failure the deliverer named (tak/testing/deliver/rounds.py: `<case key>|<file of the target>`), as words.
    The file by the path it has now: an agent sent again into the loop, after the one before it moved the file,
    read a path that was gone (tak/run/moved.py; only the path changes, no word of the sentence)."""
    k, _, f = key.partition("|")
    to = moved.follow(ws, [f]) if f else []
    f = to[0] if len(to) == 1 else f
    return f"`{k}`" + (f" (it names `{f}`)" if f else "")


def _answers(ws: Workspace, lp: master.Loop) -> tuple[list[str], list[str]]:
    """(the answer files, the tak commands that ask the old code again), for the parts this run's measure has."""
    dt, kd, ad = difftest.dt_dir(ws), keptbook.kdir(ws), acceptance.base.acc_dir(ws)
    w = f"--ws {ws.root}"
    files, cmds = [], []
    if lp.phase == "intfix":
        files = [f"`{mixedbook.idir(ws)}/`"] + ([f"`{kd}/<suite>/baseline.json`"] if keptbook.baselined(ws.top) else [])
        return files, [f"`tak integrate baseline {w}` (the mixed build's own cases)"]
    if lp.phase == "wirefix":
        if mods := _mixed(ws):          # no command of this step records them again: a module's own step did
            files.append(f"`{mixedbook.idir(mods[0]).parent.parent}/<module>/integrate/`")
        has_kept = bool(keptbook.baselined(ws.top))
    else:
        files += [f"`{dt}/corpus/`", f"`{dt}/source_check.json`", f"`{dt}/source_copy/`", f"`{dt}/source_side/`"]
        cmds.append(f"`tak verify harness {w}` (the differential tests)")
        has_kept = kepttarget.ready(ws)
    if acceptance.base.active(ws):
        files += [f"`{ad}/expected/`", f"`{ad}/stubs/`"]
        cmds.append(f"`tak acceptance record <case ids> {w}`")
    if has_kept:
        files += [f"`{kd}/<suite>/baseline.json`", f"`{kd}/<suite>/source/`"]
        cmds.append(f"`tak kept baseline <suite> {w}`")
    return files, cmds


def _rule(ws: Workspace, lp: master.Loop) -> str:
    files, cmds = _answers(ws, lp)
    return (
        "\n## The one rule\n"
        # The trial's words (the list of files and commands holds only the parts this run has).
        "The answers of the measure come from the old code. Never write an answer by hand, and never change the old "
        "code. Everything else is yours to change when it is what is wrong: the new code, and also the measure's own "
        "cases, commands and test files.\n\n"
        + " ".join([*(["The answers are these files: " + ", ".join(files) + "."] if files else []),
                    *(["An answer is only ever written by the tak command that asks the old code again: "
                       + ", ".join(cmds) + ". If one of these commands fails, its part of the measure is switched "
                       "off in later rounds (it reports 0 cases); that is not a pass."] if cmds else [])])
        + ("\n\n" if files or cmds else "")
        + f"The expected values inside the translated test files under `{ws.target}` came from the old program's own "
        "tests. Change one only when the old code, run by you, shows a different value.\n")


def _review_notes(ws: Workspace, lp: master.Loop) -> str:
    """What the code review found after implement (tak/testing/target/review.py), for the test loop only: a module of a repo
    split into modules has its own review and its own test loop, so the loops after it (intfix, wirefix) get none."""
    if lp.phase != "testfix" or not ws.config["review"]["on"]:
        return ""
    units = review.summary(ws)
    found = [(uid, f) for uid, e in sorted(units.items()) for f in e["findings"]]
    if not found:
        return ""
    cased = {f["function"]: k for k, fs in review.case_findings(ws).items() for f in fs}
    rows = [f"- `{f['function']}` (unit `{uid}`, {f['verdict']}" + (f", target `{f['target']}`" if f.get("target")
                                                                    else "")
            + f"): {_cut(str(f.get('reason', '')))}" + (f" Its case: `{cased[f['function']]}`." if f["function"] in cased else "")
            + "\n" for uid, f in found[:REVIEW_MAX]]
    if len(found) > REVIEW_MAX:
        rows.append(f"- ... {len(found) - REVIEW_MAX} more in `{review.rdir(ws)}`\n")
    left = master.scratch_file(ws, lp.phase, master.LEFT)
    return (
        "\n## What a code reviewer found\n"
        # Added for the kit, no error behind it: the reviewer reads each function once, and its findings come here.
        # Not measured (a design choice: a trial would need a run stopped before this loop and many tries of a
        # master). The words say what is true and ask for one line of `left.md`, so the report can show it.
        "After the new code was written, and before the measure was run, a reviewer agent read each function of the "
        "old code next to the new code. It found that these do not do the old code's work. It may be wrong, and the "
        "measure may have no case that reaches them. The ones that name a case are also acceptance cases of the "
        "measure; no case measures the others.\n" + "".join(rows)
        + f"For each one you leave as it is, write one line in `{left}` too: the function as listed above, and why.\n")


def _cut(t: str) -> str:
    t = one_line(t)
    return t if len(t) <= REASON_MAX else t[:REASON_MAX].rstrip() + " ..."


def _judge(ws: Workspace, lp: master.Loop) -> str:
    """Cases a judge scores, when the run has one: an acceptance case whose `judge.mode` is `llm`."""
    if lp.phase == "intfix" or not acceptance.base.active(ws):      # a mixed build's round leaves no case waiting
        return ""
    if not any((c.get("judge") or {}).get("mode") == "llm" for c in acceptance.base.load_cases(ws)):
        return ""
    th = acceptance.base.cfg(ws).get("judge_threshold", 0.7)
    return (
        "\n## Cases a judge scores\n"
        # Added for the kit, no error behind it: the rounds are the master's, so the judge is too. "that did not
        # write the fix": a judge of its own output is no judge.
        "Some acceptance cases cannot be compared letter by letter (`\"judge\": {\"mode\": \"llm\"}` in the case's "
        f"file). A round leaves them `not_judged`: neither passed nor failed (`tak {_failing(lp)}` lists them). "
        "Each gets its score from a judge that reads the case's `intent`, the old program's output and the new "
        f"program's output of the round, and runs `tak acceptance verdict <n> <case> --score <0 to 1> --reason "
        f"\"<what matches, what is missing or wrong>\" --ws {ws.root}` (a score under {th} is a failing case). Have "
        "a sub agent that did not write the fix be the judge; if your program has no sub agents, judge it yourself "
        "and say so in your result. An output that did not change since the round before keeps its score.\n")


def _as_you_work(status, what: str) -> str:
    """A master's notes as it works (`what` it writes in them), then the heading of how it stops. Added for the kit.
    In the trial three sessions of one agent died in the middle (a gateway that refused a long session, the account's
    limit, the machine out of memory), and the agent sent after them found no word of what was done: it measured
    again and started over, and the last one left code that did not build."""
    return (f"\n## As you work\nEach time a group of work is done, write `{status}` again: {what} and what is half "
            "done. If your session is cut, the agent sent after you starts from that file.\n\n## When you stop\n")


def _stop(ws: Workspace, phase: str) -> str:
    left, status = master.scratch_file(ws, phase, master.LEFT), master.scratch_file(ws, phase, master.STATUS)
    return (
        _as_you_work(status, "what you fixed, the last round you measured,")
        # The trial's words, with the kit's way to hand in (the trial's agent only replied). The first two sentences
        # came later, with the words of the job above (the same run, not measured by tries): `left.md` was read as
        # a place for the work not done yet.
        + "You are done when every case passes. A case may be left only when nothing you may change makes it pass; "
        "that its fix is large, or not written yet, is no such reason. "
        f"Write `{left}`: one line for each case that still fails in the last round you measured, with its key and "
        f"what keeps it from passing. Then run `tak verify master {phase} --ws {ws.root}`, and hand in your result "
        "as your task says.\n")


def _again(ws: Workspace, phase: str) -> str:
    """For a master sent after another: where that one's notes are, and whether the code builds as it left it."""
    if not ws.tries(phase, master.UID):
        return ""
    status = master.scratch_file(ws, phase, master.STATUS)
    b = master.built(ws, phase)
    how = ""
    if b:
        how = (" tak built the code as it is now: the build passes." if b.get("ok") else
               " tak built the code as it is now: the build FAILS"
               + (f" (`tak show {b['log']} --ws {ws.root}` prints it)" if b.get("log") else "")
               + ", so the agent before you stopped in the middle of a change.")
    return (
        AGAIN
        # Added for the kit: the same three cut sessions as above. The agent sent after a dead one was told only
        # "someone worked before you and left no notes"; it measured again from the start, and the code it found did
        # not build.
        + f"The code and the rounds it measured are as it left them. Read `{status}` first, if it is there: it says "
        f"what was fixed and what was half done.{how}\n")


def _owners_hint(ws: Workspace, tree, lp: master.Loop) -> None:
    """A draft: which unit's files each failing case of the first round points at (the nearest words,
    tak/units/route.py); in a split repo's final check, which module's (tak/phases/modules/wire.py `place`). A place to
    start reading; with hints off the brief does not have it."""
    if hints.off(ws):
        return
    b = master.base(ws, lp)
    by: dict[str, list[str]] = {}
    files: dict[str, list] = {}
    try:
        its = lp.items(ws, b)
        if tree is not None:
            files = {u.id: list(u.owned_files) for u in build_units(ws, tree)}
            for it in its:
                if c := it.get("candidates"):
                    by.setdefault(c[0]["unit"], []).append(it["key"])
        else:
            for it in its:
                if it.get("module"):
                    by.setdefault(it["module"], []).append(it["key"])
    except Exception:  # noqa: BLE001  (a draft: a run whose plan or round cannot be read has none)
        return
    if tree is None and not by:
        return
    data = [{"unit": u, "files": [str(f) for f in files.get(u, [])[:8]], "cases": len(ks), "keys": ks[:OWNERS_MAX]}
            for u, ks in sorted(by.items(), key=lambda x: -len(x[1]))]
    if tree is not None:
        hints.offer(ws, "fix.owners", data, "tak/units/route.py",
                    f"A draft of where each failing case of round {b} may have its cause: the part of the plan (a "
                    "unit, with its files) whose words are nearest the failure's. Many cases often share one cause "
                    "somewhere else.")
    else:
        # The same hint for a split repo's final check, where a case has a module, not a unit. No error behind it.
        hints.offer(ws, "fix.owners", data, "tak/phases/modules/wire.py",
                    f"A draft of where each failing case of round {b} may have its cause: the module a fact (the "
                    "case's package, the files of a build error) or the failure's text names. Many cases often "
                    "share one cause somewhere else.")


def brief(ws: Workspace, tree, uid: str, rnd: str, lp: master.Loop) -> str:
    phase = lp.phase
    _owners_hint(ws, tree, lp)
    text = "".join([
        f"# Fix loop `{phase}`, unit `{uid}`: make the new code pass the measure\n", _common(ws, rules=True),
        _again(ws, phase), _job(ws, phase), _reopened(ws, lp), _measure(ws, lp), _rule(ws, lp),
        _review_notes(ws, lp), _judge(ws, lp),
        _stop(ws, phase)])
    _pair_prompt(ws, "fix")
    return text


def build_brief(ws: Workspace, tree, uid: str, rnd: str) -> str:
    """The brief of the build's master (tak/testing/target/buildplace.py): the build fails with an error that names no file
    of a unit, and one agent owns the whole build."""
    phase = buildplace.PHASE
    es = buildplace.open_for(ws, uid)
    w = f"--ws {ws.root}"
    status = master.scratch_file(ws, phase, master.STATUS)
    fails = "".join(f"- `{k}`: `tak show {k} --ws {ws.top.root}` prints the whole output of the build."
                    + buildplace._words(e) + "\n" for k, e in es.items())
    text = "".join([
        f"# Fix loop `{phase}`, unit `{uid}`: make the new code build\n", _common(ws, rules=True),
        _again(ws, phase),
        ("\n## Your job\n"
         # The words of the fix loops' master (above), for a build: no error behind them. The error names no file
         # of a unit, so one agent owns the whole build (tak/testing/target/buildplace.py).
         f"A program is being rewritten in another language. The new code is in `{ws.target}`. The old code is in "
         f"`{ws.source}` (read-only; never change it). The new code does not build, and the build's errors name no "
         "file of one part of the plan (a linker error, a manifest, a file nobody owns, an error no reader could "
         "place). Make it build.\n\n"
         + IN_CHARGE
         + f"\nThe files you own: every file under `{ws.target}`. No other unit works while you do. Change what the "
         "build needs and keep the rest of the code as it is: other agents wrote it from a plan "
         f"(`{ws.plan_dir}`), and they go on from what you leave.\n"),
        "\n## The failure\n" + (fails or "- (tak has no record of it: build and read the output)\n"),
        ("\n## The measure\n"
         f"- `tak build {w}` builds the workspace as tak does and prints the errors.\n"
         f"- `tak show <key or log id> {w}` prints a whole output tak saved (`--grep`, `--lines <a>-<b>`).\n"),
        (_as_you_work(status, "what you fixed")
         + f"Run `tak verify master {phase} {w}`: it builds once more, and the failure you were sent for must be gone. "
         "Then hand in your result as your task says. If you could not fix it, say in your result what you found.\n")])
    _pair_prompt(ws, "fix")
    return text
