# Implement unit `Lexer` (implementation) — node `Lexer`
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
### Read first
- <ws>/.tak/plan/ROOT.md
- <ws>/.tak/plan/Lexer.md
- <ws>/.tak/plan/contracts/Lexer.md
- <ws>/.tak/source_docs/Lexer.md
- <ws>/.tak/rules/SPEC.md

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
### Source files to translate (2)
- <source>/src/lexer.c
- <source>/src/lexer.h
### Files you own (edit only these; a new one goes under your module's folder and is registered first: `tak own Lexer <file> --ws <ws>`)
- calc/src/frontend/lexer.rs

### What is the contract
The target must keep (a) the behaviour a caller sees from outside: results, output, errors, files written; and (b) the public interface the run keeps: the installed interface files or exported API, the programs and their command lines, the names the run's spec pins, the contract files of the plan, and the types a layout table lists (old code reads them straight from memory). Nothing else of the source is a contract: its internal types and structs, how it splits its functions, its variable names, the order of its statements. Do the source's work, and write the code the target language's own way (its usual types, error handling, collections and ownership); keep a shape of the source language (a record laid out its way, an error code, a pointer walk) only where the public interface or a layout table needs it, and only there.

Replace every stub in your files with complete code that does what the source does (every feature, edge case, error
and output), written the target's own way. A body that returns a made-up value, ignores its input or skips the main
branch is not done: it comes back to you.
Keep the contract's public signatures (if a contract is wrong, fix it minimally and note it in your result), but
never one the run's spec pins: the spec wins over a contract and every note.
Loop: edit -> `tak build --unit Lexer --ws <ws>` -> fix errors in YOUR files. Errors elsewhere are
other agents' in-flight work: ignore them.

You may add tests that show your code works (in your files, the target's own way) and list them in `<ws>/.tak/implement/tests/Lexer.json` as `[{"path": "<file of the target>", "name": "<test name as the recipe's test reader gives it>"}]`: `tak verify` runs them too, and the unit is done only when they pass.
Finish: `tak verify implement Lexer --ws <ws>` must print "ok": true: your files build, and the tests the unit declares pass. It also prints advice (`lint`: a stub marker left): advice blocks nothing, but the code-reviewer reads it, so act on each item that is true.

## Where things are
The kit (read only) is `<kit>`: every `tak/...` file this brief names is under it.

## Hints
These are notes of the kit: rules its authors wrote by hand, and drafts its code computed on this repo. They save you a search in the usual cases, and they can be wrong or miss things. A note you set aside goes in `hints_ignored` of the result you hand in, under its id: the name in the note's heading, copied exactly and nothing more (e.g. `rules.files`); what you set aside goes in `part` and `why`. List only a note that is wrong for your work; a note that is right but does not bear on your work (it is about files or a step that are not yours) is not listed. `tak verify` never compares your answer with these notes. No note changes what the run's spec asks for (a signature it pins, a set of names it closes, a use it forbids): the spec is the user's word and wins. (all of them, in full: `<ws>/.tak/hints/implement/Lexer.json`)

### `rules.files` (from the kit's profiles (the target's RULEBOOK.md, the bridge's RULES.md))
The kit's notes on writing rust code from c code; read them before you write code. Order: spec > bridge > target when they disagree.
- `<ws>/.tak/rules/profiles/targets/rust/RULEBOOK.md`
- `<ws>/.tak/rules/profiles/bridges/fake-dec-rust/RULES.md`

### `profile.drafted` (from tak/phases/analyze/drafts.py)
The fake-dec profile and rules were drafted in this run by an agent (the kit has no hand-written ones): they are newer and less tried than the others.


## Scratch folder

Put every file you make only to try something (a program that calls the old code to compare, a copy, a build, notes, command output) in `<ws>/.scratch/implement.Lexer`. It is yours while you work; tak deletes it after you return with your unit passed. `tak verify` fails while a file you made is at the workspace root, in .tak/ or next to the workspace. Start a shell command that writes files with `cd <ws>/.scratch/implement.Lexer || exit 1` (when a `cd` fails, the files land wherever the shell is). The files you own go where the brief says, not here.
