# A piece of the new code, unit `team.lexer`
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

## Your work
A program is being rewritten in another language. One agent leads the writing of the new code in `<ws>/target`, and gave you this piece:

Write the part Lexer.

## The parts it is about
- `Lexer`: translates `src/lexer.c`, `src/lexer.h` into `calc/src/frontend/lexer.rs` (its plan: `<ws>/.tak/plan/Lexer.md`)

## Program-wide decisions (ROOT's plan; every unit follows them)
ROOT decided these once for the whole program; every unit follows them (they win over a contract that says otherwise; a signature the run's spec pins wins over them). Where one is wrong for the code in front of you, do not work around it in your files: say where and why in your result.
The ones your node's plan says its code relies on (`decisions_used`), word for word:
- **`text`** (Bytes or checked text?): Input stays bytes everywhere: the lexer reads chars and never checks UTF-8. [src/lexer.c:1-3, SPEC.md:3]
- **`d3`**: Decision 3 of the whole program: the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it.  [src/lexer.c:1-3]
The others, in short (each one's full answer and the lines it rests on: key `decisions` of `<ws>/.tak/plan/ROOT.json`; read the one your code comes near before you write that code):
- `alloc`: Can a caller give its own allocator?
- `d4`: Decision 4 of the whole program: the engine keeps one way for it. the engine keeps one way for it. t ...
- `d5`: Decision 5 of the whole program: the engine keeps one way for it. the engine keeps one way for it. t ...
- `d6`: Decision 6 of the whole program: the engine keeps one way for it. the engine keeps one way for it. t ...
- `d7`: Decision 7 of the whole program: the engine keeps one way for it. the engine keeps one way for it. t ...
- `d8`: Decision 8 of the whole program: the engine keeps one way for it. the engine keeps one way for it. t ...

## How you work
The files you own: the ones this work is about. Other agents write other files at this moment, so the build can fail in theirs: read the errors in yours. When you need a change in a file that is not yours, say so in `blockers` of your result.
The old code says what is right. Where the words above and the old code differ, do as the old code does and say it in your result. Write every body whole: a body that only pretends (a fixed answer, an error "not done yet") is worse than one you name as not written.
The answers of the measure come from the old code: never write one by hand.
- `tak build --ws <ws>` builds the whole and prints the errors.
Do not run the whole measure: the agent that leads does.

## When you stop
Run `tak verify member team.lexer --ws <ws>`: your parts' files build and hold no stub body. In the summary of your result say what you wrote, how you saw it work, and what is left: the agent that leads reads that and nothing else of your session.

## Where things are
The kit (read only) is `<kit>`: every `tak/...` file this brief names is under it.

## Hints
These are notes of the kit: rules its authors wrote by hand, and drafts its code computed on this repo. They save you a search in the usual cases, and they can be wrong or miss things. A note you set aside goes in `hints_ignored` of the result you hand in, under its id: the name in the note's heading, copied exactly and nothing more (e.g. `rules.files`); what you set aside goes in `part` and `why`. List only a note that is wrong for your work; a note that is right but does not bear on your work (it is about files or a step that are not yours) is not listed. `tak verify` never compares your answer with these notes. No note changes what the run's spec asks for (a signature it pins, a set of names it closes, a use it forbids): the spec is the user's word and wins. (all of them, in full: `<ws>/.tak/hints/testfix/team.lexer.json`)

### `rules.files` (from the kit's profiles (the target's RULEBOOK.md, the bridge's RULES.md))
The kit's notes on writing rust code from c code; read them before you write code. Order: spec > bridge > target when they disagree.
- `<ws>/.tak/rules/profiles/targets/rust/RULEBOOK.md`
- `<ws>/.tak/rules/profiles/bridges/fake-dec-rust/RULES.md`

### `profile.drafted` (from tak/phases/analyze/drafts.py)
The fake-dec profile and rules were drafted in this run by an agent (the kit has no hand-written ones): they are newer and less tried than the others.


## Scratch folder

Put every file you make only to try something (a program that calls the old code to compare, a copy, a build, notes, command output) in `<ws>/.scratch/testfix.team.lexer`. It is yours while you work; tak deletes it after you return with your unit passed. `tak verify` fails while a file you made is at the workspace root, in .tak/ or next to the workspace. Start a shell command that writes files with `cd <ws>/.scratch/testfix.team.lexer || exit 1` (when a `cd` fails, the files land wherever the shell is). The files you own go where the brief says, not here.
