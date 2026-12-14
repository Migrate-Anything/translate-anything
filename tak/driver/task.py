"""The task every agent gets when it starts: which unit it is, the command that prints its brief, six steps, how to
hand in its words, four rules on how to work. The brief holds the work of one unit; this text is the same for all.

It lives here, once, for every way of starting an agent. The swarm workflow (workflows/swarm.js, run by Claude Code's
Workflow tool) cannot read a Python file, so `tak next` writes TEXT into the script it makes (`for_script`,
tak/driver/wf.py) and the workflow fills the holes for each unit. Anything that starts an agent itself calls `text`.
Both fill by the same rule, so both give the same words, byte for byte (tests/driver/test_task.py holds them as
golden files, and runs the workflow with `node` to compare).

The fill rule: a `{name}` of lower-case letters is replaced by its value, in ONE pass over TEXT, and only when the
value is a string; anything else stays as written. One pass, so that a value which itself holds `{id}` (a unit's
name, a folder's name) is not filled again. The JSON example of step 6 has braces too: no name follows them, so
they stay.

Each sentence of TEXT is one that agents read: a change to it is measured first (the step run again 5 times, before
and after the change). The comment above a sentence says the error that asked for it and the commit that added it
(its message has the whole story; the words came here from workflows/swarm.js, so `git blame` on these lines no
longer finds it). None of them was measured that way: they are older than that rule. The counts given are those of
the runs read then.
"""
from __future__ import annotations

import re

from tak.core.util import PLUGIN_ROOT
from tak.run.ws import Workspace

HOLE = re.compile(r"\{([a-z]+)\}")
UNIT_HOLES = ("id", "kind", "agent")             # from the unit; the others are the run's (`run_values`)

LINES = (
    # No error behind it. The agent files are one per tool set and do not say which job this is, so the first line
    # does.
    "You are work unit `{id}` ({kind}, role `{agent}`) in phase `{phase}` of an automated {pair} repository migration.",
    "Workspace: {ws}",
    # No text said where the kit is, and briefs named its files by a relative path: agents searched the whole disk
    # for them (`find / -name kept.py`, some 24 times in 8 runs, on a 938 GB disk; one search still ran hours after
    # its run had stopped).
    "Kit (read only): {kit}",
    "",
    # The first text said "Do exactly what the brief asks", and the briefs mixed the kit's drafts in as facts: an
    # agent that saw a draft was wrong (a scan that took `+` and `and` for package names) and said so still failed
    # its check; the same was behind 58 + 55 failed tries counted on 45 runs. So: the brief gives the work and how to
    # hand it in (steps 1, 2), the notes may be wrong (step 3), verify says whether the next step can read the answer
    # and runs the measures (step 4).
    ("1. Run `tak brief {phase} {id} --ws {ws}` and read it fully. It says the work to do, the files you own and "
     "how to hand in your answer (its verify command)."),
    "2. Do the work. Only edit files you own (or files the brief explicitly allows).",
    # "its id exactly as in the note's heading": the book of notes set aside counted the agents' own words, 161 lines
    # under 145 names in 8 runs, so the most wrong note looked wrong once. "List only a note that is
    # wrong": about half of the 205 lines on one note came from units it was not about ("this unit writes no code"),
    # and that noise hid the wrong notes. "When the brief ends with": with hints off there is no such section.
    ('3. When the brief ends with a "Hints" section, it holds notes of the kit (hand-written rules, drafts its code '
     "computed): they may be wrong. Use a note where it is right for the code; where it is wrong, set it aside and "
     "list it in `hints_ignored` of your result (step 6): its id exactly as in the note's heading, the part you set "
     "aside if only a part, and one sentence why. List only a note that is wrong for your work: a note that is right "
     "but does not bear on your work (it is about files or a step that are not yours) is not listed."),
    ("4. The verify command says whether the next step can read your answer, and runs the measures (the build, the "
     'tests against the old code). Iterate until it prints "ok": true. If after three honest attempts it still '
     "fails, stop and report the blockers (step 6)."),
    # Many checks were rules of the kit (a draft to match, a marker, a reason long enough), wrong on a repo their
    # author never saw, and they failed the answer: they became advice that never fails it. "with the
    # advice's `[id]`": advice set aside was booked under the agent's own words, such as
    # `lint plan.exports (exports miss 'run')`, and could not be counted.
    ("5. The `lint` list the verify command prints (the same words as `tak lint` with the verify command's "
     "arguments, which you may run any time) is advice from rules that may be wrong: it never fails your answer. "
     "Act on what is right; set aside what is wrong and say why in `hints_ignored`, with the advice's `[id]` as the "
     "hint."),
    # An agent's words went back through the driver, a model, which typed them again: of 4,014 results in 67 runs,
    # 93% were typed inline, 65 came out changed, and 48 workflows were never reported (85 agents that had ended
    # were counted as cut short). So each agent hands in its own words, and nothing reads its last reply.
    ("6. Last of all, hand in your result, also when you stop with the verify command still failing. It is the one "
     "place your words are kept (for the next try at this work, and for the report); the reply you end with is not "
     "read:"),
    "   ```",
    "   tak say {phase} {id} --ws {ws} <<'EOF'",
    '   {"summary": "<one or two sentences on what was done>",',
    '    "blockers": ["<anything that stopped you, incl. problems in files you do not own>"],',
    ('    "hints_ignored": [{"hint": "<the id of the note or the [id] of the lint advice, nothing more>", '
     '"part": "<optional: the key or line, when only a part>", "why": "<one sentence>"}]}'),
    "   EOF",
    "   ```",
    ("   `blockers` and `hints_ignored` are left out or empty when there are none. What the brief asks you to say "
     '"in your result" or "in your summary" goes in `summary` or `blockers`. Then end with one line.'),
    # No error behind it.
    "Never edit the source repo, generated docs, or files owned by other units.",
    # The searches from `/` above. Said here once for every brief, with how to find a tool (`command -v`).
    ("Look for files only in the folders the brief names and in the kit: never search from /, ~ or $HOME (it reads "
     "the whole machine and does not end). To find a tool, ask it (`command -v <tool>`, or the tool's own option "
     "that prints where it lives), not the disk."),
    # Agents had no place for try-out files: one run left six of them in .tak/ (tak's own records), another a folder
    # at the workspace root, and 53 units of one run called /tmp 693 times in 8,970 tool calls (on many machines
    # /tmp is RAM shared by every user).
    ("Try-out files (test programs, copies, builds, notes) go only in the scratch folder the brief names: never in "
     "/tmp, the workspace root or .tak/."),
    # An agent drafted a whole file in its head: one reply was a single thinking block of about 108,000 characters,
    # cut at the output limit, four times, then the agent died with nothing on disk; 26 agents on 9 runs died
    # this way. "Small steps", not "one part per Edit": 17 roles have no Edit tool.
    ("Write big files in small steps (a short skeleton, then one function or one part at a time, building as you "
     "go). Never draft a whole file in your thinking or in one reply: a reply over the output limit is cut and all "
     "of it is lost."),
)
TEXT = "\n".join(LINES)


def run_values(ws: Workspace, phase: str) -> dict[str, str]:
    """What fills the holes that are the same for every unit of one dispatch."""
    return {"phase": phase, "pair": ws.state["pair"], "ws": str(ws.root), "kit": str(PLUGIN_ROOT)}


def fill(run: dict, unit: dict) -> str:
    """TEXT for one unit: `run` as `run_values` gives it, `unit` with its `id`, `kind` and `agent` (the role)."""
    v = {**run, **{k: unit.get(k) for k in UNIT_HOLES}}
    return HOLE.sub(lambda m: v[m[1]] if isinstance(v.get(m[1]), str) else m[0], TEXT)


def text(ws: Workspace, phase: str, unit: dict) -> str:
    """The task of one unit of a dispatch phase of this run, for whatever starts its agent."""
    return fill(run_values(ws, phase), unit)


def for_script(ws: Workspace, phase: str) -> dict:
    """What the swarm workflow needs to give the same words: TEXT once (not one filled copy per unit, a script of
    400 units would grow by a megabyte) and the run's values; it adds each unit's own."""
    return {"text": TEXT, "run": run_values(ws, phase)}
