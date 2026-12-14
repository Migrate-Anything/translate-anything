# The measure, unit `master`: finish it on the new code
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
A program was rewritten in another language. The old code is in `<source>` (read-only). The new code is in `<ws>/target`: it is written and builds. Your job is the measure: the tools that say whether the new code does what the old code does. You finish the measure, so that all of it runs on the new code.

You are in charge of the whole job: what to build first, how, and when it is good enough. No one reviews it after you. You may start sub agents, if your program has a tool for that, as many as you want and in whatever way you choose.

You do not fix the new code. Another agent does that after you, from what your measure says. A case that fails because the new code is wrong is a good case: leave it failing. A case that fails because the measure is wrong (a driver that asks the two programs different things, a wrong build command, a time limit too short, a test that does not build) is yours to fix.

The files you own: the measure's own files under `<ws>/.tak`, and under `<ws>/target` only the measure's own files (test files, the drivers and the snippets the pages below name), never the program's code. No other unit works while you do.

## What the measure is made of
Three kinds of measure: the differential test (the old and the new program run on the same inputs, and what the old one prints is the answer), the acceptance cases (what a user does with the program, one command and its right result per case), and the source's own tests (translated, or kept and run as they are against the new code). The parts of this run's measure that tak can name now, and whether each is in place (its check passed):
- `difftest.source`: the differential test, its source side: how the old program is built and run, the programs, the cases, the corpus. To build: page `tak brief tests difftest.source --ws <ws>`.
- `acc.features`: the acceptance cases: a program users run or a library they call, and its user-facing features. To build: page `tak brief tests acc.features --ws <ws>`.
- `source_rule`: what each source test file is: it holds tests, it is a helper of some of them, or it needs no translation. To build: page `tak brief tests source_rule --ws <ws>`.
- `difftest.harness`: the differential test, its target side: how the new program is built, its programs, the drivers that ask the new code what the old drivers ask the old. To build: page `tak brief tests difftest.harness --ws <ws>`.
- `t.tests_test_eval.c`: the translated tests of `tests/test_eval.c`. To build: page `tak brief tests t.tests_test_eval.c --ws <ws>`.
- `gate`: the translated tests build with the new code. To build: `tak verify tests gate --ws <ws>`.
The list is made again each time this brief is printed (`tak brief tests master --ws <ws>`): the groups of acceptance cases are on it once the features are written, and a part that passed reads "in place".

Then run the whole measure on the new code: `tak check run <n> --ws <ws>` (`<n>` is a round number, 0 first; a number is measured once, so use a new one each time), and read what fails with `tak check failing <n> --ws <ws>` (`tak show <key> --round <n> --ws <ws>` prints one case whole). For each failure decide: the code's (leave it) or the measure's (fix it, then measure again). Only one such run at a time; while it runs it puts back every file under `<ws>/target` that changes, and it commits that folder.

## The pages that say how each part is written
tak has a page for each part: the files to write, the command that prints their format (`tak schema <name>`: the keys, how tak uses each one, what the check refuses) and the command that checks them. A page calls its part a unit, by the id on the list above; a unit it says is written before or after it is another part of your own job.

## The one rule
An answer comes from the old code, never from you. You do not write, edit or delete a recorded answer by hand (`<ws>/.tak/difftest/source_check.json`, `<ws>/.tak/difftest/source_copy/`, `<ws>/.tak/difftest/corpus/`, `<ws>/.tak/difftest/source_side/`, `<ws>/.tak/acceptance/expected/`). When an answer looks wrong, change the case or the driver that asks, then let tak's command record again (`tak verify harness source --ws <ws>`, `tak acceptance record --ws <ws>`).

## As you work
Keep `<ws>/.scratch/tests.master/status.md` up to date: what is built and checked, what is half done. If your session is cut, the agent sent after you starts from it.

## When you stop
Stop when the measure runs on the new code and you would trust what it says, or when what is left cannot be built. Write `<ws>/.scratch/tests.master/left.md`: one line for each part that is not in place, with its name from the list above and why; and one line for each failure of the last round that you say is the measure's and could not fix. Then run `tak verify master tests --ws <ws>` (it also runs tak's own measures of your measure, which can take as long as a round, and prints what they find, once), and hand in your result as your task says: what you built, the last round you measured and its numbers.

## Where things are
The kit (read only) is `<kit>`: every `tak/...` file this brief names is under it.

## Hints
These are notes of the kit: rules its authors wrote by hand, and drafts its code computed on this repo. They save you a search in the usual cases, and they can be wrong or miss things. A note you set aside goes in `hints_ignored` of the result you hand in, under its id: the name in the note's heading, copied exactly and nothing more (e.g. `rules.files`); what you set aside goes in `part` and `why`. List only a note that is wrong for your work; a note that is right but does not bear on your work (it is about files or a step that are not yours) is not listed. `tak verify` never compares your answer with these notes. No note changes what the run's spec asks for (a signature it pins, a set of names it closes, a use it forbids): the spec is the user's word and wins. (all of them, in full: `<ws>/.tak/hints/tests/master.json`)

### `rules.files` (from the kit's profiles (the target's RULEBOOK.md, the bridge's RULES.md))
The kit's notes on writing rust code from c code; read them before you write code. Order: spec > bridge > target when they disagree.
- `<ws>/.tak/rules/profiles/targets/rust/RULEBOOK.md`
- `<ws>/.tak/rules/profiles/bridges/fake-dec-rust/RULES.md`

### `profile.drafted` (from tak/phases/analyze/drafts.py)
The fake-dec profile and rules were drafted in this run by an agent (the kit has no hand-written ones): they are newer and less tried than the others.


## Scratch folder

Put every file you make only to try something (a program that calls the old code to compare, a copy, a build, notes, command output) in `<ws>/.scratch/tests.master`. It is yours while you work; tak deletes it after you return with your unit passed. `tak verify` fails while a file you made is at the workspace root, in .tak/ or next to the workspace. Start a shell command that writes files with `cd <ws>/.scratch/tests.master || exit 1` (when a `cd` fails, the files land wherever the shell is). The files you own go where the brief says, not here.
