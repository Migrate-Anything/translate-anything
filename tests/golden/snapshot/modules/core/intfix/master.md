# Fix loop `intfix`, unit `master`: make the new code pass the measure
Workspace: `<ws>` (always pass `--ws <ws>` to tak)
Source repo (READ-ONLY): `<source>`
Target repo (write here): `<ws>/target`
Languages: c -> rust
Forbidden patterns (`\bunsafe\b`) are allowed only in these target paths (a run setting; the rule files say how to use them there): `core/src/ffi/**`
The target's rules on clean code (none of its forbidden constructs, no foreign-function calls, and every ban of the kit's notes) are about the code translated to the target. The boundary layer (the files the boundary-designer names in `layer_files`, through which code still in the old language, a kept test suite or a caller, reaches the new code) may use what they forbid, in its own files only. None of these rules is a reason to give up a kept suite or a caller.
Dependency decisions of this run (made by the deps step; every unit follows them): `<ws>/.tak/modules/core/deps/DEPS.md` — allowed packages, facades, conventions

This repo is migrated module by module (core → cli). This is module `core` (lexer, parser, evaluator); its code is the source files listed for it. The target repo is one rust workspace with one crate per module; this module's crate is `core`, in the directory `core/` of the target repo (a draft: ROOT's plan may put it elsewhere or name it otherwise with `"package": {"dir": "<folder>", "name": "<name>"}`; tak builds and links it there, by that name).
Modules done before it are already in the target repo: `core` (`core/`), `cli` (`cli/`) (their crates). Use them as dependencies where this module's code calls them. Do not change their files, but in a fix round of the mixed build, when a failing case's cause is in their code (the case runs it and the wrong output comes from there): then fix it there. tak runs their translated tests and difftest again after the round, and a test of theirs that passed and fails now comes back to you as a failure. Their plans and contracts: `<ws>/.tak/modules/core/plan`, `<ws>/.tak/modules/cli/plan`.
Code still in the old language calls this module through a layer (1 callers: a module done later, a kept test suite, a native group, programs outside the repo), and it must keep exporting the names they use: ROOT's plan of this module lists them (`exports`).
How the code still in the old language reaches this code: the boundary-designer's answer, `<ws>/.tak/boundary/core.json` (1 groups of callers; ways `c-abi`). Read it when your work comes near a layer file or a name those callers use.

A `tak verify`, a build or a test run can take longer than one shell command may run (a corpus recorded on the old program, builds from a clean copy: 20 to 30 minutes). Run it with a timeout as long as your shell tool allows, or with that tool's own background mode, which tells you when it ends. A process you start with `&`, `nohup` or `setsid` can be stopped from outside without a trace: its log stays empty and no exit line is written. When you wait on such a log, check at each look that the process still runs (`kill -0 <pid>`); when it does not, start the check again, do not go on waiting.
When you run the old or the new program yourself to look at a case, give it a time limit (`timeout`) and cap what you read of its output (`| head -c 1000000`), into a file rather than a shell variable: a program under test can loop or print without end, and a few such runs at once fill the machine's memory.

## An agent worked on this before you
Its session ended before the job was handed in (it was cut, or it came back without what the check asks). The code and the rounds it measured are as it left them. Read `<ws>/.scratch/core.intfix.master/status.md` first, if it is there: it says what was fixed and what was half done.

## Your job
A program was rewritten in another language. The new code is in `<ws>/target`. The old code is in `<source>` (read-only). A measure compares the new code with the old code, and some of its cases fail. Make the new code pass the measure.

You are in charge of the whole job. You decide what to look at, what to fix and in what order. You may start sub agents, if your program has a tool for that, as many as you want and in whatever way you choose.
The job is every failing case. A case that fails because a part of the old program is not in the new code yet is one of them: that part is yours to write, however large it is. When it is more than you can write in one session, split it and have sub agents write the pieces.

The files you own: every file under `<ws>/target`, and the measure's own cases, commands and test files (below). No other unit works while you do.

Here the measure is a mixed build: the old build of the whole repo, with the new code of module `core` in place of its old code. The mixed tree is `<ws>/.tak/hybrid/tree` (a copy of the old repo, already wired to the new code), and `<ws>/.tak/modules/core/integrate.json` holds its build commands and its own cases. Both are yours to change when the wiring is what is wrong. After a change of either, run `tak verify hybrid --ws <ws>`: it checks the wiring and saves the tree's change as the module's patch. You may also change the code of a module done before, when the cause of a failing case is there; a round measured after that runs that module's own tests again, and one that passed before and fails now is a failing case of the round (`recheck:<module>:...`).

## The measure
- `tak integrate run <n> --ws <ws>` runs the whole measure on the code as it is now and prints a summary. `<n>` is a round number. Round 0 has already been run. A round's results are kept, and running the same number again only reads them back: use a new number (1, 2, ...) every time you measure.
- `tak check failing <n> --loop intfix --ws <ws>` prints the failing cases of round `<n>`: one key per case, grouped by the part of the measure it belongs to, and the totals of each part.
- `tak show <key> --round <n> --ws <ws>` prints the whole output of one failing case.
- The results of a round are also in files: `<ws>/.tak/modules/core/integrate/results_<n>.json`.
- To run only a part of the measure yourself, use the commands the measure uses. They are in its own files (`<ws>/.tak/modules/core/integrate.json`) and in the logs that `tak show` prints.
- Two facts about `tak integrate run <n>`. Only one may run at a time in this workspace. And it measures the files under `<ws>/target` as they are while it runs, so an edit made during a run gives a round of half-changed code.

## The one rule
The answers of the measure come from the old code. Never write an answer by hand, and never change the old code. Everything else is yours to change when it is what is wrong: the new code, and also the measure's own cases, commands and test files.

The answers are these files: `<ws>/.tak/modules/core/integrate/`. An answer is only ever written by the tak command that asks the old code again: `tak integrate baseline --ws <ws>` (the mixed build's own cases). If one of these commands fails, its part of the measure is switched off in later rounds (it reports 0 cases); that is not a pass.

The expected values inside the translated test files under `<ws>/target` came from the old program's own tests. Change one only when the old code, run by you, shows a different value.

## As you work
Each time a group of work is done, write `<ws>/.scratch/core.intfix.master/status.md` again: what you fixed, the last round you measured, and what is half done. If your session is cut, the agent sent after you starts from that file.

## When you stop
You are done when every case passes. A case may be left only when nothing you may change makes it pass; that its fix is large, or not written yet, is no such reason. Write `<ws>/.scratch/core.intfix.master/left.json` (`tak schema left` prints its format): the cases that still fail in the last round you measured, in groups by cause, each group with what keeps its cases from passing and the kind of that cause. Then run `tak verify master intfix --ws <ws>`. It fails while a case is left whose cause is yours to fix by the kind you gave it: go on with those cases, measure again and write the form again. When it passes, or you can make no more cases pass, hand in your result as your task says.

## Where things are
The kit (read only) is `<kit>`: every `tak/...` file this brief names is under it.

## Hints
These are notes of the kit: rules its authors wrote by hand, and drafts its code computed on this repo. They save you a search in the usual cases, and they can be wrong or miss things. A note you set aside goes in `hints_ignored` of the result you hand in, under its id: the name in the note's heading, copied exactly and nothing more (e.g. `rules.files`); what you set aside goes in `part` and `why`. List only a note that is wrong for your work; a note that is right but does not bear on your work (it is about files or a step that are not yours) is not listed. `tak verify` never compares your answer with these notes. No note changes what the run's spec asks for (a signature it pins, a set of names it closes, a use it forbids): the spec is the user's word and wins. (all of them, in full: `<ws>/.tak/modules/core/hints/intfix/master.json`)

### `fix.owners` (from tak/units/route.py)
A draft of where each failing case of round 0 may have its cause: the part of the plan (a unit, with its files) whose words are nearest the failure's. Many cases often share one cause somewhere else.
```json
[
 {
  "unit": "ROOT",
  "files": [
   "core/src/ffi.rs"
  ],
  "cases": 3,
  "keys": [
   "integrate:integrate:calc0",
   "integrate:integrate:calc1",
   "integrate:integrate:calc2"
  ]
 },
 {
  "unit": "Evaluator",
  "files": [
   "core/src/eval.rs"
  ],
  "cases": 1,
  "keys": [
   "integrate:integrate:eval"
  ]
 }
]
```

### `rules.files` (from the kit's profiles (the target's RULEBOOK.md, the bridge's RULES.md))
The kit's notes on writing rust code from c code; read them before you write code. Order: spec > bridge > target when they disagree.
- `<ws>/.tak/rules/profiles/targets/rust/RULEBOOK.md`
- `<ws>/.tak/rules/profiles/bridges/fake-rust/RULES.md`

### `profile.drafted` (from tak/phases/analyze/drafts.py)
The fake profile and rules were drafted in this run by an agent (the kit has no hand-written ones): they are newer and less tried than the others.


## Scratch folder

Put every file you make only to try something (a program that calls the old code to compare, a copy, a build, notes, command output) in `<ws>/.scratch/core.intfix.master`. It is yours while you work; tak deletes it after you return with your unit passed. `tak verify` fails while a file you made is at the workspace root, in .tak/ or next to the workspace. Start a shell command that writes files with `cd <ws>/.scratch/core.intfix.master || exit 1` (when a `cd` fails, the files land wherever the shell is). The files you own go where the brief says, not here.
