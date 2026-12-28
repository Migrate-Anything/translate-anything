# Fix loop `wirefix`, unit `master`: make the new code pass the measure
Workspace: `<ws>` (always pass `--ws <ws>` to tak)
Source repo (READ-ONLY): `<source>`
Target repo (write here): `<ws>/target`
Languages: c -> rust
The target's rules on clean code (none of its forbidden constructs, no foreign-function calls, and every ban of the kit's notes) are about the code translated to the target. The boundary layer (the files the boundary-designer names in `layer_files`, through which code still in the old language, a kept test suite or a caller, reaches the new code) may use what they forbid, in its own files only. None of these rules is a reason to give up a kept suite or a caller.

A `tak verify`, a build or a test run can take longer than one shell command may run (a corpus recorded on the old program, builds from a clean copy: 20 to 30 minutes). Run it with a timeout as long as your shell tool allows, or with that tool's own background mode, which tells you when it ends. A process you start with `&`, `nohup` or `setsid` can be stopped from outside without a trace: its log stays empty and no exit line is written. When you wait on such a log, check at each look that the process still runs (`kill -0 <pid>`); when it does not, start the check again, do not go on waiting.
When you run the old or the new program yourself to look at a case, give it a time limit (`timeout`) and cap what you read of its output (`| head -c 1000000`), into a file rather than a shell variable: a program under test can loop or print without end, and a few such runs at once fill the machine's memory.

## An agent worked on this before you
Its session ended before the job was handed in (it was cut, or it came back without what the check asks). The code and the rounds it measured are as it left them. Read `<ws>/.scratch/wirefix.master/status.md` first, if it is there: it says what was fixed and what was half done.

## Your job
A program was rewritten in another language. The new code is in `<ws>/target`. The old code is in `<source>` (read-only). A measure compares the new code with the old code, and some of its cases fail. Make the new code pass the measure.

You are in charge of the whole job. You decide what to look at, what to fix and in what order. You may start sub agents, if your program has a tool for that, as many as you want and in whatever way you choose.
The job is every failing case. A case that fails because a part of the old program is not in the new code yet is one of them: that part is yours to write, however large it is. When it is more than you can write in one session, split it and have sub agents write the pieces.

The files you own: every file under `<ws>/target`, and the measure's own cases, commands and test files (below). No other unit works while you do.

## The measure
- `tak wire check --round <n> --ws <ws>` runs the whole measure on the code as it is now and prints a summary. `<n>` is a round number. Round 0 has already been run. A round's results are kept, and running the same number again only reads them back: use a new number (1, 2, ...) every time you measure.
- `tak check failing <n> --loop wirefix --ws <ws>` prints the failing cases of round `<n>`: one key per case, grouped by the part of the measure it belongs to, and the totals of each part.
- `tak show <key> --round <n> --ws <ws>` prints the whole output of one failing case.
- The results of a round are also in files: `<ws>/.tak/wire/final_<n>.json`.
- To run only a part of the measure yourself, use the commands the measure uses. They are in its own files (`<ws>/.tak/modules/<module>/integrate.json`) and in the logs that `tak show` prints.
- Two facts about `tak wire check --round <n>`. Only one may run at a time in this workspace. And it measures the files under `<ws>/target` as they are while it runs, so an edit made during a run gives a round of half-changed code.

## The one rule
The answers of the measure come from the old code. Never write an answer by hand, and never change the old code. Everything else is yours to change when it is what is wrong: the new code, and also the measure's own cases, commands and test files.

The answers are these files: `<ws>/.tak/modules/<module>/integrate/`.

The expected values inside the translated test files under `<ws>/target` came from the old program's own tests. Change one only when the old code, run by you, shows a different value.

## As you work
Each time a group of work is done, write `<ws>/.scratch/wirefix.master/status.md` again: what you fixed, the last round you measured, and what is half done. If your session is cut, the agent sent after you starts from that file.

## When you stop
You are done when every case passes. A case may be left only when nothing you may change makes it pass; that its fix is large, or not written yet, is no such reason. Write `<ws>/.scratch/wirefix.master/left.json` (`tak schema left` prints its format): the cases that still fail in the last round you measured, in groups by cause, each group with what keeps its cases from passing and the kind of that cause. Then run `tak verify master wirefix --ws <ws>`. It fails while a case is left whose cause is yours to fix by the kind you gave it: go on with those cases, measure again and write the form again. When it passes, or you can make no more cases pass, hand in your result as your task says.

## Where things are
The kit (read only) is `<kit>`: every `tak/...` file this brief names is under it.

## Hints
These are notes of the kit: rules its authors wrote by hand, and drafts its code computed on this repo. They save you a search in the usual cases, and they can be wrong or miss things. A note you set aside goes in `hints_ignored` of the result you hand in, under its id: the name in the note's heading, copied exactly and nothing more (e.g. `rules.files`); what you set aside goes in `part` and `why`. List only a note that is wrong for your work; a note that is right but does not bear on your work (it is about files or a step that are not yours) is not listed. `tak verify` never compares your answer with these notes. No note changes what the run's spec asks for (a signature it pins, a set of names it closes, a use it forbids): the spec is the user's word and wins. (all of them, in full: `<ws>/.tak/hints/wirefix/master.json`)

### `rules.files` (from the kit's profiles (the target's RULEBOOK.md, the bridge's RULES.md))
The kit's notes on writing rust code from c code; read them before you write code. Order: spec > bridge > target when they disagree.
- `<ws>/.tak/rules/profiles/targets/rust/RULEBOOK.md`
- `<ws>/.tak/rules/profiles/bridges/fake-rust/RULES.md`

### `profile.drafted` (from tak/phases/analyze/drafts.py)
The fake profile and rules were drafted in this run by an agent (the kit has no hand-written ones): they are newer and less tried than the others.


## Scratch folder

Put every file you make only to try something (a program that calls the old code to compare, a copy, a build, notes, command output) in `<ws>/.scratch/wirefix.master`. It is yours while you work; tak deletes it after you return with your unit passed. `tak verify` fails while a file you made is at the workspace root, in .tak/ or next to the workspace. Start a shell command that writes files with `cd <ws>/.scratch/wirefix.master || exit 1` (when a `cd` fails, the files land wherever the shell is). The files you own go where the brief says, not here.
