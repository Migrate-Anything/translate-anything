# Plan unit `Lexer` (level 2, leaf)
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
- <ws>/.tak/source_docs/Lexer.md
- <ws>/.tak/plan/ROOT.md
- <ws>/.tak/plan/Expression_Frontend.md
- <ws>/.tak/plan/contracts/ROOT.md
- <ws>/.tak/rules/SPEC.md
### Module skeleton (this node + direct children)
```json
[
 {
  "name": "Lexer",
  "level": 2,
  "parent": "Expression_Frontend",
  "path": "",
  "children": [],
  "n_components": 3,
  "n_files": 2,
  "token_est": 830,
  "doc": "<ws>/.tak/source_docs/Lexer.md",
  "summary": "The lexer tokenizes arithmetic expression text into numbers, operators and parentheses, skipping whitespace and reporting unknown characters as error tokens."
 }
]
```
### Source files covered (2) — read selectively
- <source>/src/lexer.c
- <source>/src/lexer.h

### What is the contract
The target must keep (a) the behaviour a caller sees from outside: results, output, errors, files written; and (b) the public interface the run keeps: the installed interface files or exported API, the programs and their command lines, the names the run's spec pins, the contract files of the plan, and the types a layout table lists (old code reads them straight from memory). Nothing else of the source is a contract: its internal types and structs, how it splits its functions, its variable names, the order of its statements. Do the source's work, and write the code the target language's own way (its usual types, error handling, collections and ownership); keep a shape of the source language (a record laid out its way, an error code, a pointer walk) only where the public interface or a layout table needs it, and only there.
Source size estimate: ~830 tokens; leaf budget 24000.

### Source files and their size (2 files, ~830 tokens of code to translate)
- `src/lexer.c` ~520
- `src/lexer.h` ~310
A unit is what one agent translates in one go. To split the code, write `units`, each with `"sources"`: the source files it translates ("[]" for a unit of new code that translates none, such as an export layer). Every file to migrate goes to exactly one unit (none left out, none twice): tak checks that, and nothing else about the split.

### The units and their order are your answer
Which units there are, which files each one translates, and which unit waits for which are yours to decide. The module tree is a draft. Units are written at the same time: a unit waits for another only where a plan writes it, with `"deps"` on a unit (unit ids, or node names: all the node's units; also between two units of this node) or `depends_on` for every unit of the node. Code that calls other code needs no wait: every signature is in the target before any unit is written. Write a wait only when a unit must read the other's finished code or run its own tests on it; each wait makes this step longer by the time of the unit waited for. A unit's `sources` may take any code file of this node or of the modules below it: a module below whose every file your units take gets no plan of its own (two small modules below that belong in one unit are taken here, by one unit's `sources`). tak checks only that every file to migrate is in exactly one unit, that each id is there, and that no unit waits for itself through a loop.

### Names the target leaves out
A name of the source code (a public name of this code) that the target leaves out on purpose goes to `"dropped": {"<name>": "<why>"}`: a reviewer sees it, and the tests that need it are recorded as not applicable. A part of a package the source never uses is no such name: leave it out of the plan.

## Program-wide decisions (ROOT's plan; every unit follows them)
ROOT decided these once for the whole program; every unit follows them (they win over a contract that says otherwise; a signature the run's spec pins wins over them). Where one is wrong for the code in front of you, do not work around it in your files: say where and why in your result.
- **`text`** (Bytes or checked text?): Input stays bytes everywhere: the lexer reads chars and never checks UTF-8. [src/lexer.c:1-3, SPEC.md:3]
- **`alloc`** (Can a caller give its own allocator?): The engine never calls the caller's allocator; Rust's Vec allocates everything.
- **`d3`**: Decision 3 of the whole program: the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it.  [src/lexer.c:1-3]
- **`d4`**: Decision 4 of the whole program: the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it.  [src/lexer.c:1-3]
- **`d5`**: Decision 5 of the whole program: the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it.  [src/lexer.c:1-3]
- **`d6`**: Decision 6 of the whole program: the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it.  [src/lexer.c:1-3]
- **`d7`**: Decision 7 of the whole program: the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it.  [src/lexer.c:1-3]
- **`d8`**: Decision 8 of the whole program: the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it.  [src/lexer.c:1-3]
**Your target_module is your choice:** follow where ROOT.md's "Module mapping" puts this module, under your parent's `calc/src/frontend`. All your files live under it; a file another plan owns is sent back to one of the two.

## Deliverables
1. `<ws>/.tak/plan/Lexer.md`, for example with headings ## Overview, ## Target files, ## Interfaces, ## Translation notes.
2. `<ws>/.tak/plan/contracts/Lexer.md`: the PUBLIC interface of this node in rust: every public type, function
   signature, constant, error type, with one-line doc each. Siblings and parents code against this before your code exists.
3. `<ws>/.tak/plan/Lexer.json` sidecar, schema:
   {"node": "Lexer", "target_module": "<dir or file>", "owned_files": [...], "integration_files": [...],
    "units": [{"id": "Lexer__<part>", "sources": [...], "owned_files": [...], "summary": "...",
               "deps": [<units or nodes it waits for>],                            # to split the code
               "tests": [{"path": "<target test file>", "name": "<test>"}]}],      # optional, see below
    "tests": [{"path": "<target test file>", "name": "<test>"}],                   # optional: owned_files' tests
    "depends_on": [<other module names>],                                           # optional ("ROOT": only its
                                                                                    #   "base" units, see ROOT's plan)
    "skip": {<vendored child>: "<why it is not translated>"},                      # optional
    "dropped": {<source name>: "<why the target leaves it out>"},
    "decisions_used": [<ids of ROOT's program-wide decisions above that this node's code relies on (its units read those word for word in their briefs, the others in a line each); [] when none>]}       # optional, see above
   - Leaf: list owned_files (implementation files), or split the code into `units` (see "Source files and their
     size" above).
   - Internal: integration_files (module wiring); units only for code of the modules below that you take (each
     with its `sources`). Each module below (n/a) picks its own place under your target_module.
   - Paths are relative to the target repo root; never overlap another node's files.
   - `tests` (optional): target tests that show a unit works, named as the recipe's test reader gives them. A unit
     is done when its files build and these pass (`tak verify` runs them with the recipe's test command); its
     implementer may add its own. Name only tests that exist by the end of implement (in the unit's own files).
4. The api map (sidecar key "api", required when the node owns implementation files, may be empty):
   [{"source": "<public name in the source>", "target": "<the item that replaces it, e.g. Type::method>",
     "file": "<one of this node's own implementation files that defines it>"}]
   One entry per public item of the source code this node translates: what other code or users call (names the
   interface files declare, exported functions, classes, constants). Contracts that say another node writes an
   item put the entry in that node's plan. The implementers write each item in its file, and the review reads it
   next to its source. A target is an item path, no prose: a source method that becomes a trait implementation or
   a derive (equals, toString, hashCode, __eq__, operator==) maps to its type.

Finish: `tak verify plan Lexer --ws <ws>` must print "ok": true.

## Where things are
The kit (read only) is `<kit>`: every `tak/...` file this brief names is under it.

## Hints
These are notes of the kit: rules its authors wrote by hand, and drafts its code computed on this repo. They save you a search in the usual cases, and they can be wrong or miss things. A note you set aside goes in `hints_ignored` of the result you hand in, under its id: the name in the note's heading, copied exactly and nothing more (e.g. `rules.files`); what you set aside goes in `part` and `why`. List only a note that is wrong for your work; a note that is right but does not bear on your work (it is about files or a step that are not yours) is not listed. `tak verify` never compares your answer with these notes. No note changes what the run's spec asks for (a signature it pins, a set of names it closes, a use it forbids): the spec is the user's word and wins. (all of them, in full: `<ws>/.tak/hints/plan/Lexer.json`)

### `rules.files` (from the kit's profiles (the target's RULEBOOK.md, the bridge's RULES.md))
The kit's notes on writing rust code from c code; read them before you write code. Order: spec > bridge > target when they disagree.
- `<ws>/.tak/rules/profiles/targets/rust/RULEBOOK.md`
- `<ws>/.tak/rules/profiles/bridges/fake-dec-rust/RULES.md`

### `profile.drafted` (from tak/phases/analyze/drafts.py)
The fake-dec profile and rules were drafted in this run by an agent (the kit has no hand-written ones): they are newer and less tried than the others.

### `plan.files` (from tak/phases/build/brief_plan.py (the kit's own advice))
How to cut the target's files: a taste, no check reads it.
Prefer fewer, cohesive target files over many tiny ones.

### `plan.size` (from config leaf_token_budget)
How big a unit may be: a guess of the kit (tak lint says when a unit is over it).
A unit of more than ~36000 tokens of source (1.5x the budget of 24000) is often more than one agent translates well in one go; a single file bigger than that is one unit on its own. Keep files that work together in one unit.

### `prompt.plan` (from the kit's profiles (c-rust: prompts/plan.md of the target and the bridge))
Notes for this phase; later sections win.
### target (rust)
- fake target rule


## Scratch folder

Put every file you make only to try something (a program that calls the old code to compare, a copy, a build, notes, command output) in `<ws>/.scratch/plan.Lexer`. It is yours while you work; tak deletes it after you return with your unit passed. `tak verify` fails while a file you made is at the workspace root, in .tak/ or next to the workspace. Start a shell command that writes files with `cd <ws>/.scratch/plan.Lexer || exit 1` (when a `cd` fails, the files land wherever the shell is). The files you own go where the brief says, not here.
