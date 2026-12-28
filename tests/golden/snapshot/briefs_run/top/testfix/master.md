# The new code, unit `master`: write it until it does what the old code does
Workspace: `<ws>` (always pass `--ws <ws>` to tak)
Source repo (READ-ONLY): `<source>`
Target repo (write here): `<ws>/target`
Languages: c -> rust
The run's spec (the user's words: a requirement, it wins over every note of the kit): `<ws>/.tak/rules/SPEC.md`
Forbidden patterns (`\bunsafe\b`) are allowed only in these target paths (a run setting; the rule files say how to use them there): `calc/src/capi.rs`, `**/src/ffi/**`
The target's rules on clean code (none of its forbidden constructs, no foreign-function calls, and every ban of the kit's notes) are about the code translated to the target. The boundary layer (the files the boundary-designer names in `layer_files`, through which code still in the old language, a kept test suite or a caller, reaches the new code) may use what they forbid, in its own files only. None of these rules is a reason to give up a kept suite or a caller.

How the code still in the old language reaches this code: the boundary-designer's answer, `<ws>/.tak/boundary/root.json` (2 groups of callers; ways `c-abi`; layer files `calc/src/capi.rs`). Read it when your work comes near a layer file or a name those callers use.

A `tak verify`, a build or a test run can take longer than one shell command may run (a corpus recorded on the old program, builds from a clean copy: 20 to 30 minutes). Run it with a timeout as long as your shell tool allows, or with that tool's own background mode, which tells you when it ends. A process you start with `&`, `nohup` or `setsid` can be stopped from outside without a trace: its log stays empty and no exit line is written. When you wait on such a log, check at each look that the process still runs (`kill -0 <pid>`); when it does not, start the check again, do not go on waiting.
When you run the old or the new program yourself to look at a case, give it a time limit (`timeout`) and cap what you read of its output (`| head -c 1000000`), into a file rather than a shell variable: a program under test can loop or print without end, and a few such runs at once fill the machine's memory.

## Your job
A program is being rewritten in another language. The old code is in `<source>` (read-only). The new code is in `<ws>/target`: now a skeleton, files with the signatures the parts call each other by and a stub in place of each body. You own the writing of it, until the new program does what the old one does.

You are in charge of the whole job. You decide what to write first, what to give to others and in what order. Nobody comes after you to finish it.

Get the program to build, start and answer one real input early, before most bodies are written, and keep it so. What breaks between two parts shows only when the whole runs, and it is yours whichever part it is in.

The files you own: every file under `<ws>/target`, and the measure's own cases, commands and test files. The skeleton and the plan are a start, not a contract: change a signature, a file's place or the split when they are what is wrong.

## What is there
- The plan of each part, with what it must keep of the old code: `<ws>/.tak/plan/`.
- What the old program does, module by module: `<ws>/.tak/source_docs/`.
- The map of the work, `<ws>/.tak/work/map.json`: each part, the source files it translates, its target files, who is at it. `tak map show --ws <ws>` prints it, with the stub bodies and missing files tak counts in each part now. Keep it true: `tak map set --ws <ws> <<'EOF'` with `{"parts": {"<id>": {"state": "done"}}}` changes the fields you give (`sources`, `files`, `who`, `state`: open, doing or done, `note`), adds a part with a new id, and takes one away with `null`. A source file must be in a part, or in `dropped` with why (`{"dropped": {"<source file>": "<why>"}}`).
- `tak build --ws <ws>` builds the whole and prints the errors.

## Your team
Write yourself what holds the parts together. Give the rest to agents that work at the same time as you:
- `tak team give <name> [--part <id> ...] [--after <name> ...] --ws <ws> <<'EOF'` with the work in your words. tak starts an agent for it. It sees this text, the parts you name, and the repos; it does not see your session. Say what to write, what it must hold to, and how it knows it is done. `--after`: it starts when that one has ended.
- `tak team wait --ws <ws>` waits until one ends and prints what it said. It comes back after a short while with `running` when none did: run it again, or do work of your own.
- `tak team list --ws <ws>` prints them all; `tak team stop <name> --ws <ws>` stops one. `give` with the name of one that has ended goes on in its session: use it to send work back to the agent that knows it.
At most 10 work at once; more wait in line. Give two agents no file in common. Read what they wrote before you build on it: an agent's word that a thing works is not a measure.
Use this team, not sub agents of your own program, for work that writes files.

## The parts of the measure still to build
Another agent built what the old code alone gives of the measure. These parts need the new code, or were left. They are yours to build or to give. A page says which files to write and the command that checks them. Build the ones that run the whole program first: they tell you the most.
- `difftest.source`: the differential test, its source side: how the old program is built and run, the programs, the cases, the corpus: page `tak brief tests difftest.source --ws <ws>`.
- `acc.features`: the acceptance cases: a program users run or a library they call, and its user-facing features: page `tak brief tests acc.features --ws <ws>`.
- `source_rule`: what each source test file is: it holds tests, it is a helper of some of them, or it needs no translation: page `tak brief tests source_rule --ws <ws>`.
- `difftest.harness`: the differential test, its target side: how the new program is built, its programs, the drivers that ask the new code what the old drivers ask the old: page `tak brief tests difftest.harness --ws <ws>`.
- `t.tests_test_eval.c`: the translated tests of `tests/test_eval.c`: page `tak brief tests t.tests_test_eval.c --ws <ws>`.
- `gate`: the translated tests build with the new code: `tak verify tests gate --ws <ws>`.
The list is made again each time this brief is printed (`tak brief testfix master --ws <ws>`).

## The measure
It compares the new program with the old one: the differential test, the acceptance cases, the source's own tests.
- `tak check run <n> --ws <ws>` runs all of it on the code as it is. `<n>` is a round number, 0 first; use a new one every time you measure. It takes long: while you work on one thing, run that thing alone.
- `tak check failing <n> --ws <ws>` prints the failing cases of a round; `tak show <key> --round <n> --ws <ws>` one case whole.
- `tak check again <n> --ws <ws>` runs a round's failing cases on the old code once more: a case the old code answers otherwise now has an answer that does not hold.
- The commands and cases of each part, to run one alone, are in `<ws>/.tak/difftest/config.json` and `<ws>/.tak/difftest/cases/`; the results of a round in `<ws>/.tak/tests/results_<n>.json`, `<ws>/.tak/difftest/results_<n>.json`.
- One round runs at a time, and it puts back every file under `<ws>/target` that changes while it runs, so tak starts none while an agent of your team is at work. Each round commits the target.

## The one rule
The answers of the measure come from the old code. Never write an answer by hand, and never change the old code. Everything else is yours to change when it is what is wrong: the new code, and also the measure's own cases, commands and test files.

The answers are these files: `<ws>/.tak/difftest/corpus/`, `<ws>/.tak/difftest/source_check.json`, `<ws>/.tak/difftest/source_copy/`, `<ws>/.tak/difftest/source_side/`. An answer is only ever written by the tak command that asks the old code again: `tak verify harness --ws <ws>` (the differential tests). If one of these commands fails, its part of the measure is switched off in later rounds (it reports 0 cases); that is not a pass.

The expected values inside the translated test files under `<ws>/target` came from the old program's own tests. Change one only when the old code, run by you, shows a different value.

## As you work
Each time a group of work is done, write `<ws>/.scratch/testfix.master/status.md` again: what works, what you found out that the code does not say, and what is half done. If your session is cut, the agent sent after you starts from that file.

## When you stop
You are done when `tak verify master testfix --ws <ws>` prints "ok": true. It looks for itself: the new code builds, no stub body is left, every part of the measure is in place, the last round ran on the code as it is, and no case fails.
The cases are a sample. When all of them pass, run the old and the new program side by side on inputs no case has: wrong arguments, a missing or broken file, an empty input, options together. A difference is work left: fix it, and add it as a case.
A case, or a part of the measure, may be left only when nothing you may change makes it pass; that its fix is large, or not written yet, is no such reason. Name those in `<ws>/.scratch/testfix.master/left.json` (`tak schema left` prints its format): the failing cases by their keys and the parts as `part:<id>`, in groups by cause, each with why and the kind of that cause.
When to stop is your choice: once you hand in, tak sends nobody on with this job, and the code is delivered as it is. When the check still fails then, the run is reported as not finished.

## Where things are
The kit (read only) is `<kit>`: every `tak/...` file this brief names is under it.

## Hints
These are notes of the kit: rules its authors wrote by hand, and drafts its code computed on this repo. They save you a search in the usual cases, and they can be wrong or miss things. A note you set aside goes in `hints_ignored` of the result you hand in, under its id: the name in the note's heading, copied exactly and nothing more (e.g. `rules.files`); what you set aside goes in `part` and `why`. List only a note that is wrong for your work; a note that is right but does not bear on your work (it is about files or a step that are not yours) is not listed. `tak verify` never compares your answer with these notes. No note changes what the run's spec asks for (a signature it pins, a set of names it closes, a use it forbids): the spec is the user's word and wins. (all of them, in full: `<ws>/.tak/hints/testfix/master.json`)

### `rules.files` (from the kit's profiles (the target's RULEBOOK.md, the bridge's RULES.md))
The kit's notes on writing rust code from c code; read them before you write code. Order: spec > bridge > target when they disagree.
- `<ws>/.tak/rules/profiles/targets/rust/RULEBOOK.md`
- `<ws>/.tak/rules/profiles/bridges/fake-dec-rust/RULES.md`

### `profile.drafted` (from tak/phases/analyze/drafts.py)
The fake-dec profile and rules were drafted in this run by an agent (the kit has no hand-written ones): they are newer and less tried than the others.


## Scratch folder

Put every file you make only to try something (a program that calls the old code to compare, a copy, a build, notes, command output) in `<ws>/.scratch/testfix.master`. It is yours while you work; tak deletes it after you return with your unit passed. `tak verify` fails while a file you made is at the workspace root, in .tak/ or next to the workspace. Start a shell command that writes files with `cd <ws>/.scratch/testfix.master || exit 1` (when a `cd` fails, the files land wherever the shell is). The files you own go where the brief says, not here.
