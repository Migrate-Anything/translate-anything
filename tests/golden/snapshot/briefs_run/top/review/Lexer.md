# Review `Lexer`: does the target do the work of each source function?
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

Unit `Lexer` (node `Lexer`) was translated and builds. Builds is not enough: a body that returns a made-up value, ignores or throws away its input, still holds a stub, or leaves out the main branch compiles too. Read each source function below and the target code that replaces it, and say what the target does. You only read: do not change any file of the target or the source.
### The unit's target files (start here; the work may also be elsewhere in the target: search it)
- <ws>/target/calc/src/frontend/lexer.rs
### Plan and contract of the node
- <ws>/.tak/plan/Lexer.md
- <ws>/.tak/plan/contracts/Lexer.md

### Source functions to judge (2; source lines, code lines)
- `src/lexer.c::lexer_init` (<source>/src/lexer.c:, 1 lines)
- `src/lexer.c::lexer_next` (<source>/src/lexer.c:, 1 lines)

### How to judge
- `done`: translated: the target does what the source does
- `hollow`: the target item exists but does not do the source's work (made-up value, input ignored or thrown away, main branch left out)
- `missing`: no target code does this function's work
- `not_needed`: the target needs no code for it (the language or a library does it); say why

Judge the work, not the style: other names, types, idioms and a different split into functions are fine when the
target does the same thing for every input the source handles (same results, same errors, same side effects). A
source function that itself returns a constant or does nothing is `done`. Code that only logs, returns a default,
discards what it read, or is never called where the source calls it, is `hollow`. When the work is spread over
several target items, give the main one.

### Answer
Write <ws>/.tak/review/draft/Lexer.json:
```json
{"functions": {"<file>::<name>": {"verdict": "hollow", "target": "<target file>::<item>", "reason": "what the source does that the target does not"}}}
```
One entry per function above, keyed exactly as listed. `target` (for done and hollow): a file path relative to
`<ws>/target`, then `::`, then the item (e.g. `src/x.rs::Type::method`, `lexer/lexer.go::Lexer.Next`; with its
type, a method is that type's own); tak checks the file defines it (`tak symbols <file> --ws <ws>` lists
what tak sees there). `reason`: required
for hollow, missing and not_needed. A `done` function whose target body is under 0.5 of the source's
code lines (source of 10+ lines) also needs `"short_ok"`: how the shorter code does the same work.
For hollow and missing, add `"input"` when you know an input (a command line, a call with its arguments, a text) on
which the source and the target give different results: it is turned into a test run on the source and the target.
Say what to run and the input, not the result you expect.
Finish: `tak verify review Lexer --ws <ws>` must print "ok": true.

## Where things are
The kit (read only) is `<kit>`: every `tak/...` file this brief names is under it.


## Scratch folder

Put every file you make only to try something (a program that calls the old code to compare, a copy, a build, notes, command output) in `<ws>/.scratch/review.Lexer`. It is yours while you work; tak deletes it after you return with your unit passed. `tak verify` fails while a file you made is at the workspace root, in .tak/ or next to the workspace. Start a shell command that writes files with `cd <ws>/.scratch/review.Lexer || exit 1` (when a `cd` fails, the files land wherever the shell is). The files you own go where the brief says, not here.
