# Review ROOT's program-wide decisions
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

ROOT's planner answered these questions once for the whole program; every unit will follow the answers. A wrong one is wrong in every unit at once, and nothing later checks it. Read each answer, the lines it cites, and search the source (`<source>`) and the spec (`<ws>/.tak/rules/SPEC.md`) for what says otherwise: an option or a flag that turns a check on, a hook or an API that the answer leaves out, a case the answer does not cover, a premise that is not true of the code. You only read: do not change any file of the plan, the source or the target.

## `text`
Question: Bytes or checked text?
The language: A char* is bytes.
ROOT's answer: Input stays bytes everywhere: the lexer reads chars and never checks UTF-8.
source: ['src/lexer.c:1-3']
spec: ['SPEC.md:3']

## `alloc`
Question: Can a caller give its own allocator?
The language: A struct of malloc/free pointers.
ROOT's answer: The engine never calls the caller's allocator; Rust's Vec allocates everything.
absent: searched for allocator structs and malloc hooks
spec_silent: searched for allocator

## `d3`
ROOT's answer: Decision 3 of the whole program: the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. 
source: ['src/lexer.c:1-3']
spec_silent: searched for it

## `d4`
ROOT's answer: Decision 4 of the whole program: the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. 
source: ['src/lexer.c:1-3']
spec_silent: searched for it

## `d5`
ROOT's answer: Decision 5 of the whole program: the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. 
source: ['src/lexer.c:1-3']
spec_silent: searched for it

## `d6`
ROOT's answer: Decision 6 of the whole program: the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. 
source: ['src/lexer.c:1-3']
spec_silent: searched for it

## `d7`
ROOT's answer: Decision 7 of the whole program: the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. 
source: ['src/lexer.c:1-3']
spec_silent: searched for it

## `d8`
ROOT's answer: Decision 8 of the whole program: the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. 
source: ['src/lexer.c:1-3']
spec_silent: searched for it

### Answer
Write <ws>/.tak/decisions/draft/review.json:
```json
{"decisions": {"<id>": {"verdict": "ok"}, "<id>": {"verdict": "conflict", "why": "what the answer gets wrong", "evidence": ["<file>:<line>", ...]}}}
```
One entry per decision above. A conflict needs lines of the source (relative to the source repo) or of the spec
that show it. Say conflict only for what the lines show, not for style or for a choice the code leaves open.
Finish: `tak verify decide decisions.review --ws <ws>` must print "ok": true.

## Where things are
The kit (read only) is `<kit>`: every `tak/...` file this brief names is under it.

## Hints
These are notes of the kit: rules its authors wrote by hand, and drafts its code computed on this repo. They save you a search in the usual cases, and they can be wrong or miss things. A note you set aside goes in `hints_ignored` of the result you hand in, under its id: the name in the note's heading, copied exactly and nothing more (e.g. `rules.files`); what you set aside goes in `part` and `why`. List only a note that is wrong for your work; a note that is right but does not bear on your work (it is about files or a step that are not yours) is not listed. `tak verify` never compares your answer with these notes. No note changes what the run's spec asks for (a signature it pins, a set of names it closes, a use it forbids): the spec is the user's word and wins. (all of them, in full: `<ws>/.tak/hints/decide/decisions.review.json`)

### `decisions.valid_input` (from a premise the code does not enforce)
An answer that assumes the input is always valid (text is always valid UTF-8, an option is always one of its values, a name is always known) is a premise to check: when the target's type can hold what breaks it (the language's fact above says so) and the source has code for a caller that breaks it (a decoder with an error rule, a fallback, an error raised for a bad value), say conflict and cite those source lines. For example, an answer that keeps text as a string "holding valid UTF-8" where the language's string holds any bytes and the source decodes bytes with an error rule: a public function that takes such a string then meets bytes the answer says never come.


## Scratch folder

Put every file you make only to try something (a program that calls the old code to compare, a copy, a build, notes, command output) in `<ws>/.scratch/decide.decisions.review`. It is yours while you work; tak deletes it after you return with your unit passed. `tak verify` fails while a file you made is at the workspace root, in .tak/ or next to the workspace. Start a shell command that writes files with `cd <ws>/.scratch/decide.decisions.review || exit 1` (when a `cd` fails, the files land wherever the shell is). The files you own go where the brief says, not here.
