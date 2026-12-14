# The measure, unit `master`: build what the old code alone gives of it
Workspace: `<ws>` (always pass `--ws <ws>` to tak)
Source repo (READ-ONLY): `<source>`
Target repo (write here): `<ws>/target`
Languages: c -> rust
The run's spec (the user's words: a requirement, it wins over every note of the kit): `<ws>/.tak/rules/SPEC.md`
Forbidden patterns (`\bunsafe\b`) are allowed only in these target paths (a run setting; the rule files say how to use them there): `calc/src/capi.rs`, `**/src/ffi/**`
The target's rules on clean code (none of its forbidden constructs, no foreign-function calls, the standard library only, and every ban of the kit's notes) are about the code translated to the target. The boundary layer (the files the boundary-designer names in `layer_files`, through which code still in the old language, a kept test suite or a caller, reaches the new code) may use what they forbid, in its own files only. None of these rules is a reason to give up a kept suite or a caller.

How the code still in the old language reaches this code: the boundary-designer's answer, `<ws>/.tak/boundary/root.json` (2 groups of callers; ways `c-abi`; layer files `calc/src/capi.rs`). Read it when your work comes near a layer file or a name those callers use.

A `tak verify`, a build or a test run can take longer than one shell command may run (a corpus recorded on the old program, builds from a clean copy: 20 to 30 minutes). Run it with a timeout as long as your shell tool allows, or with that tool's own background mode, which tells you when it ends. A process you start with `&`, `nohup` or `setsid` can be stopped from outside without a trace: its log stays empty and no exit line is written. When you wait on such a log, check at each look that the process still runs (`kill -0 <pid>`); when it does not, start the check again, do not go on waiting.
When you run the old or the new program yourself to look at a case, give it a time limit (`timeout`) and cap what you read of its output (`| head -c 1000000`), into a file rather than a shell variable: a program under test can loop or print without end, and a few such runs at once fill the machine's memory.

## Your job
A program is being rewritten in another language. The old code is in `<source>` (read-only). Other agents are writing the new code in `<ws>/target` at this moment; it is not done, and you do not wait for it. Your job is the measure: the tools that will say, once the new code is written, whether it does what the old code does. You build the part of the measure that needs only the old code. Another agent builds the rest when the new code is there, starting from what you leave.

You are in charge of the whole job: what to build first, how, and when it is good enough. No one reviews it after you. You may start sub agents, if your program has a tool for that, as many as you want and in whatever way you choose.

The files you own: the measure's own files under `<ws>/.tak` (the pages below name them). Do not read and do not write anything under `<ws>/target`: it changes under you, and a file you put there breaks the build of the agents writing it.

## What the measure is made of
Three kinds of measure: the differential test (the old and the new program run on the same inputs, and what the old one prints is the answer), the acceptance cases (what a user does with the program, one command and its right result per case), and the source's own tests (translated, or kept and run as they are against the new code). The parts of this run's measure that tak can name now, and whether each is in place (its check passed):
- `difftest.source`: the differential test, its source side: how the old program is built and run, the programs, the cases, the corpus. To build: page `tak brief tests difftest.source --ws <ws>`.
- `acc.features`: the acceptance cases: a program users run or a library they call, and its user-facing features. To build: page `tak brief tests acc.features --ws <ws>`.
- `source_rule`: what each source test file is: it holds tests, it is a helper of some of them, or it needs no translation. To build: page `tak brief tests source_rule --ws <ws>`.
The list is made again each time this brief is printed (`tak brief measure master --ws <ws>`): the groups of acceptance cases are on it once the features are written, and a part that passed reads "in place".

## The pages that say how each part is written
tak has a page for each part: the files to write, the command that prints their format (`tak schema <name>`: the keys, how tak uses each one, what the check refuses) and the command that checks them. A page calls its part a unit, by the id on the list above; a unit it says is written before or after it is another part of your own job or of the agent after you.

## The one rule
An answer comes from the old code, never from you. You do not write, edit or delete a recorded answer by hand (`<ws>/.tak/difftest/source_check.json`, `<ws>/.tak/difftest/source_copy/`, `<ws>/.tak/difftest/corpus/`, `<ws>/.tak/difftest/source_side/`, `<ws>/.tak/acceptance/expected/`). When an answer looks wrong, change the case or the driver that asks, then let tak's command record again (`tak verify harness source --ws <ws>`, `tak acceptance record --ws <ws>`).

## As you work
Keep `<ws>/.scratch/measure.master/status.md` up to date: what is built and checked, what is half done. If your session is cut, the agent sent after you starts from it.

## When you stop
Stop when every part the old code alone can give is in place and you would trust this measure to judge the new code, or when what is left cannot be built from the old code alone. Write `<ws>/.scratch/measure.master/left.md`: one line for each part that is not in place, with its name from the list above and why; and one line for each thing the agent after you, the one that has the new code, must know. Then run `tak verify master measure --ws <ws>`, and hand in your result as your task says: what you built, and what is left.

## Where things are
The kit (read only) is `<kit>`: every `tak/...` file this brief names is under it.


## Scratch folder

Put every file you make only to try something (a program that calls the old code to compare, a copy, a build, notes, command output) in `<ws>/.scratch/measure.master`. It is yours while you work; tak deletes it after you return with your unit passed. `tak verify` fails while a file you made is at the workspace root, in .tak/ or next to the workspace. Start a shell command that writes files with `cd <ws>/.scratch/measure.master || exit 1` (when a `cd` fails, the files land wherever the shell is). The files you own go where the brief says, not here.
