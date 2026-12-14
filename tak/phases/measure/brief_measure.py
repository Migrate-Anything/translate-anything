"""The brief of the master of the measure (tak/phases/measure/measure.py): one agent that builds what the new code is measured
with, sent twice: early for the half the old code alone gives, late for the half that needs the new code.

The text is the one a trial ran on a copy of an old run (a small program, one agent per half on the cheap tier,
each with these words in place of the tests phase's chain of steps; both built a measure that ran, the early
one touched nothing of the target, no answer was written by hand, and the late one started four sub agents for
twelve test files with no word asking for it). The trial named the program's two languages and the parts of that
one run; here the head every brief has names the languages, and the parts are listed from the run
(`measure.parts`). What was added to the trial's words has its own comment. The brief says what the measure is, the
one rule (an answer comes from the old code), and how to hand in. It says nothing of how to build a measure: that is
the agent's, and the pages it points at (the briefs of the units that wrote each part before: `tak brief tests
<part>`) hold the formats and the commands. They are not copied in: together they are about 48 KB.

Every sentence is one an agent reads: a change to it is measured first (the step run again 5 times, before and after
the change).
"""

from __future__ import annotations

from tak.phases.common import master
from tak.phases.common.briefing import AGAIN, SUB_AGENTS, _common
from tak.phases.measure import measure
from tak.run.ws import Workspace
from tak.source.analyze import keptbook
from tak.testing import acceptance
from tak.testing.diff import difftest

PARTS_MAX = 60          # parts listed one by one in the brief; a run with more is told the count and the command


def _job(ws: Workspace, phase: str) -> str:
    early = phase == measure.EARLY
    return (
        "\n## Your job\n"
        # The trial's words, the two languages left to the head of the brief.
        + ("A program is being rewritten in another language. The old code is in "
           f"`{ws.source}` (read-only). Other agents are writing the new code in `{ws.target}` at this moment; it is "
           "not done, and you do not wait for it. Your job is the measure: the tools that will say, once the new "
           "code is written, whether it does what the old code does. You build the part of the measure that needs "
           "only the old code. Another agent builds the rest when the new code is there, starting from what you "
           "leave.\n\n" if early else
           f"A program was rewritten in another language. The old code is in `{ws.source}` (read-only). The new code "
           f"is in `{ws.target}`: it is written and builds. Your job is the measure: the tools that say whether the "
           "new code does what the old code does. You finish the measure, so that all of it runs on the new "
           "code.\n\n")
        # The trial's words. "if your program has a tool for that": the words of the brief of a fix loop's master
        # (tak/phases/common/brief_master.py), the same for every agent program. The trial also said "and nothing is sent back to
        # you": left out, since the hand-in check may say what tak measured (below).
        + "You are in charge of the whole job: what to build first, how, and when it is good enough. No one reviews "
        "it after you. " + SUB_AGENTS
        # The trial's words (the late half only: the early one has no new code to look at).
        + ("" if early else
           "\nYou do not fix the new code. Another agent does that after you, from what your measure says. A case "
           "that fails because the new code is wrong is a good case: leave it failing. A case that fails because "
           "the measure is wrong (a driver that asks the two programs different things, a wrong build command, a "
           "time limit too short, a test that does not build) is yours to fix.\n")
        # Added for the kit, as in the brief of a fix loop's master: the task every agent gets (tak/driver/task.py)
        # says "only edit files you own", and the trial's agents got no such task. The early half's second sentence
        # is the trial's ("Do not read and do not write anything under the new program's folder ..."); the late
        # half's is the trial's too ("Under the new program's folder you write only the measure's own files ...").
        + (f"\nThe files you own: the measure's own files under `{ws.tak}` (the pages below name them). Do not read "
           f"and do not write anything under `{ws.target}`: it changes under you, and a file you put there breaks "
           "the build of the agents writing it.\n" if early else
           f"\nThe files you own: the measure's own files under `{ws.tak}`, and under `{ws.target}` only the "
           "measure's own files (test files, the drivers and the snippets the pages below name), never the "
           "program's code. No other unit works while you do.\n"))


def _line(ws: Workspace, p: measure.Part) -> str:
    how = f"page `tak brief tests {p.key} --ws {ws.root}`" if p.page else f"`tak {p.check} --ws {ws.root}`"
    return f"- `{p.key}`: {p.what}. {'In place' if p.done else 'To build'}: {how}.\n"


def _parts(ws: Workspace, phase: str) -> str:
    ps = measure.parts(ws, phase)
    early = phase == measure.EARLY
    todo = [p for p in ps if not p.done]
    shown = todo[:PARTS_MAX] + [p for p in ps if p.done][:max(0, PARTS_MAX - len(todo))]
    return (
        "\n## What the measure is made of\n"
        # The trial listed the parts of its one run by hand, with the same three kinds. Here the list is the run's.
        "Three kinds of measure: the differential test (the old and the new program run on the same inputs, and "
        "what the old one prints is the answer), the acceptance cases (what a user does with the program, one "
        "command and its right result per case), and the source's own tests (translated, or kept and run as they "
        "are against the new code). The parts of this run's measure that tak can name now, and whether each is in "
        "place (its check passed):\n"
        + "".join(_line(ws, p) for p in ps if p in shown)
        + (f"(and {len(ps) - len(shown)} more in place)\n" if len(ps) > len(shown) else "")
        # Added for the kit, no error behind it: the groups of acceptance cases are named by the features the
        # master itself writes, so the list of the first reading does not have them (the trial's brief said "then,
        # once features.json is written, ... for each group of cases it names").
        + f"The list is made again each time this brief is printed (`tak brief {phase} {measure.UID} --ws "
        f"{ws.root}`): the groups of acceptance cases are on it once the features are written, and a part that "
        "passed reads \"in place\".\n"
        + ("" if early else
           # The trial's words, with the kit's commands. The two facts are those of the brief of a fix loop's
           # master (tak/phases/common/brief_master.py), true of the same command.
           f"\nThen run the whole measure on the new code: `tak check run <n> --ws {ws.root}` (`<n>` is a round "
           "number, 0 first; a number is measured once, so use a new one each time), and read what fails with "
           f"`tak check failing <n> --ws {ws.root}` (`tak show <key> --round <n> --ws {ws.root}` prints one case "
           "whole). For each failure decide: the code's (leave it) or the measure's (fix it, then measure again). "
           f"Only one such run at a time; while it runs it puts back every file under `{ws.target}` that changes, "
           "and it commits that folder.\n")
        + "\n## The pages that say how each part is written\n"
        # The sentence says what a page gives and where a format is printed (`tak schema`). A page that sent its
        # reader to the kit's code for a format ("see the module docstring of <kit file>") had the agent read that
        # code too: the story and the counts are in tak/testing/schemas.py.
        "tak has a page for each part: the files to write, the command that prints their format (`tak schema "
        "<name>`: the keys, how tak uses each one, what the check refuses) and the command that checks them. A page "
        "calls its part a unit, by the id on the list above; a unit it says is written before or after it is another "
        "part of your own job"
        + (" or of the agent after you.\n" if early else ".\n"))


def _answers(ws: Workspace) -> tuple[list[str], list[str]]:
    """(the answer files, the tak commands that record them), for the kinds of measure this run has."""
    dt, kd, ad = difftest.dt_dir(ws), keptbook.kdir(ws), acceptance.base.acc_dir(ws)
    w = f"--ws {ws.root}"
    files = [f"`{dt}/source_check.json`", f"`{dt}/source_copy/`", f"`{dt}/corpus/`", f"`{dt}/source_side/`"]
    cmds = [f"`tak verify harness source {w}`"]
    if acceptance.base.detect_kind(ws) != "off":
        files.append(f"`{ad}/expected/`")
        cmds.append(f"`tak acceptance record {w}`")
    if keptbook.suites(ws):
        files.append(f"`{kd}/<suite>/baseline.json`")
        cmds.append(f"`tak kept baseline <suite> {w}`")
    return files, cmds


def _rule(ws: Workspace) -> str:
    files, cmds = _answers(ws)
    return (
        "\n## The one rule\n"
        # The trial's words (the list of files and commands holds only the kinds this run has).
        "An answer comes from the old code, never from you. You do not write, edit or delete a recorded answer by "
        "hand (" + ", ".join(files) + "). When an answer looks wrong, change the case or the driver that asks, then "
        "let tak's command record again (" + ", ".join(cmds) + ").\n")


def _again(ws: Workspace, phase: str) -> str:
    """For a master sent after another: where that one's notes are. The late send reads the early one's first."""
    out = ""
    if phase == measure.LATE and (ws.tries(measure.EARLY, measure.UID) or ws.receipt(measure.EARLY, measure.UID)):
        files = measure.notes(ws, measure.EARLY)
        out += (
            "\n## An agent built the first half before you\n"
            # The trial's words ("An agent before you built the part of the measure that needs only the old code;
            # read its notes first"), with where the kit keeps the notes once that agent's folder is gone.
            "It built the part of the measure that needs only the old code. "
            + ("Read its notes first: " + " and ".join(f"`{f}`" for f in files) + " (what is built, what it left "
               "undone and what you must know). " if files else "It left no notes. ")
            + "What it left undone is yours now.\n")
    if ws.tries(phase, measure.UID):
        out += (
            AGAIN
            # The words of the brief of a fix loop's master (tak/phases/common/brief_master.py `_again`), for the same case.
            + f"What it built is as it left it. Read `{master.scratch_file(ws, phase, measure.STATUS)}` "
            "first, if it is there: it says what was built and what was half done.\n")
    return out


def _found(ws: Workspace, phase: str) -> str:
    """For a late master sent after one that was told what tak's measures found: the same findings, as they stood
    at that one's last check (it may have died before it read them)."""
    fs = (measure.found(ws, phase) or measure.told(ws, phase) or []) if measure.last_send(ws, phase) else []
    if not fs:
        return ""
    return (
        "\n## What tak measured in the measure\n"
        # Added for the kit, no error behind it: the words of the hand-in check (tak/phases/measure/measure.py `verify`), for
        # an agent whose session did not see them.
        f"When the agent before you handed in, tak ran its own measures of the measure and found {len(fs)} things:\n"
        + "".join(f"- `{f['id']}`: {f['text']}\n" for f in fs[:measure.FOUND_SHOWN])
        + (f"(and {len(fs) - measure.FOUND_SHOWN} more: `{measure.found_path(ws, phase)}`)\n"
           if len(fs) > measure.FOUND_SHOWN else "")
        + "Fix what you agree with. For each one you leave, write a line in your `left.md`: its name as printed "
        "here, then why.\n")


def _stop(ws: Workspace, phase: str) -> str:
    left, status = (master.scratch_file(ws, phase, n) for n in (measure.LEFT, measure.STATUS))
    early = phase == measure.EARLY
    return (
        "\n## As you work\n"
        # The trial's words; the reason is the one of a fix loop's master (sessions cut in the middle).
        f"Keep `{status}` up to date: what is built and checked, what is half done. If your session is cut, the "
        "agent sent after you starts from it.\n"
        "\n## When you stop\n"
        # The trial's words, with the kit's way to hand in (the trial's agents only replied). In the trial the late
        # agent wrote both files into the early agent's folder (once, in one try: no word was added for it); the
        # check reads this folder and says so when the file is not there.
        + ("Stop when every part the old code alone can give is in place and you would trust this measure to judge "
           "the new code, or when what is left cannot be built from the old code alone. " if early else
           "Stop when the measure runs on the new code and you would trust what it says, or when what is left "
           "cannot be built. ")
        + f"Write `{left}`: one line for each part that is not in place, "
        "with its name from the list above and why"
        + ("; and one line for each thing the agent after you, the one that has the new code, must know. " if early
           else "; and one line for each failure of the last round that you say is the measure's and could not "
                "fix. ")
        + f"Then run `tak verify master {phase} --ws {ws.root}`"
        # Added for the kit, a design choice with no wrong decision of an agent behind it: the trial's
        # late agent ran neither the runner's check of the maps nor the reach measure, so the check runs them.
        + (" (it also runs tak's own measures of your measure, which can take as long as a round, and prints "
           "what they find, once)" if measure.last_send(ws, phase) else "")
        + ", and hand in your result as your task says"
        + (": what you built, and what is left.\n" if early else
           ": what you built, the last round you measured and its numbers.\n"))


def brief(ws: Workspace, tree, uid: str, rnd: str, phase: str = measure.LATE) -> str:
    early = phase == measure.EARLY
    return "".join([
        f"# The measure, unit `{uid}`: " + ("build what the old code alone gives of it\n" if early else
                                            "finish it on the new code\n"),
        _common(ws, rules=not early), _again(ws, phase), _job(ws, phase), _parts(ws, phase), _found(ws, phase),
        _rule(ws), _stop(ws, phase)])
