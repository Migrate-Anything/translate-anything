# Plan unit `ROOT` (level 0, internal)
Workspace: `<ws>` (always pass `--ws <ws>` to tak)
Source repo (READ-ONLY): `<source>`
Target repo (write here): `<ws>/target`
Languages: c -> rust
Forbidden patterns (`\bunsafe\b`) are allowed only in these target paths (a run setting; the rule files say how to use them there): `core/src/ffi/**`
The target's rules on clean code (none of its forbidden constructs, no foreign-function calls, the standard library only, and every ban of the kit's notes) are about the code translated to the target. The boundary layer (the files the boundary-designer names in `layer_files`, through which code still in the old language, a kept test suite or a caller, reaches the new code) may use what they forbid, in its own files only. None of these rules is a reason to give up a kept suite or a caller.
Dependency decisions of this run (made by the deps step; every unit follows them): `<ws>/.tak/modules/core/deps/DEPS.md` — allowed packages, facades, conventions

This repo is migrated module by module (core → cli). This is module `core` (lexer, parser, evaluator); its code is the source files listed for it. The target repo is one rust workspace with one crate per module; this module's crate is `core`, in the directory `core/` of the target repo (a draft: ROOT's plan may put it elsewhere or name it otherwise with `"package": {"dir": "<folder>", "name": "<name>"}`; tak builds and links it there, by that name).
Modules done before it are already in the target repo: `core` (`core/`), `cli` (`cli/`) (their crates). Use them as dependencies where this module's code calls them. Do not change their files, but in a fix round of the mixed build, when a failing case's cause is in their code (the case runs it and the wrong output comes from there): then fix it there. tak runs their translated tests and difftest again after the round, and a test of theirs that passed and fails now comes back to you as a failure. Their plans and contracts: `<ws>/.tak/modules/core/plan`, `<ws>/.tak/modules/cli/plan`.
Module `cli` stays in the old language until later and calls this module (way `c-abi`: callers link C symbols). This module must keep exporting what it uses (3 names: eval_node, node_free, parse_expr); the card's rules (a hint): `<ws>/.tak/rules/profiles/boundaries/c-abi/RULES.md`. It also uses 2 types and macros of this module's interface files (they stay as they are in the mixed build): EVAL_DIV_ZERO, Node.

A `tak verify`, a build or a test run can take longer than one shell command may run (a corpus recorded on the old program, builds from a clean copy: 20 to 30 minutes). Run it with a timeout as long as your shell tool allows, or with that tool's own background mode, which tells you when it ends. A process you start with `&`, `nohup` or `setsid` can be stopped from outside without a trace: its log stays empty and no exit line is written. When you wait on such a log, check at each look that the process still runs (`kill -0 <pid>`); when it does not, start the check again, do not go on waiting.
When you run the old or the new program yourself to look at a case, give it a time limit (`timeout`) and cap what you read of its output (`| head -c 1000000`), into a file rather than a shell variable: a program under test can loop or print without end, and a few such runs at once fill the machine's memory.
### Read first
- <ws>/.tak/modules/core/source_docs/overview.md
### Module skeleton (this node + direct children)
```json
[
 {
  "name": "ROOT",
  "level": 0,
  "parent": "",
  "path": "",
  "children": [
   "Expression_Frontend",
   "Evaluator"
  ],
  "n_components": 9,
  "n_files": 5,
  "token_est": 1920,
  "doc": "<ws>/.tak/modules/core/source_docs/overview.md",
  "summary": "tinycalc is a command-line calculator that parses and evaluates arithmetic expressions with + - / and parentheses, printing the result with %g formatting."
 },
 {
  "name": "Evaluator",
  "level": 1,
  "parent": "ROOT",
  "path": "src",
  "children": [],
  "n_components": 1,
  "n_files": 1,
  "token_est": 235,
  "doc": "<ws>/.tak/modules/core/source_docs/Evaluator.md",
  "summary": "Evaluates the syntax tree to a double, detecting division by zero and returning an error code."
 },
 {
  "name": "Expression_Frontend",
  "level": 1,
  "parent": "ROOT",
  "path": "src",
  "children": [
   "Lexer",
   "Parser"
  ],
  "n_components": 8,
  "n_files": 4,
  "token_est": 1685,
  "doc": "<ws>/.tak/modules/core/source_docs/Expression_Frontend.md",
  "summary": "The frontend turns expression text into an abstract syntax tree via a lexer and a recursive-descent parser."
 }
]
```
### Source files covered (5) — read selectively
- <source>/src/core/eval.c
- <source>/src/core/lexer.c
- <source>/src/core/lexer.h
- <source>/src/core/parser.c
- <source>/src/core/parser.h

### What is the contract
The target must keep (a) the behaviour a caller sees from outside: results, output, errors, files written; and (b) the public interface the run keeps: the installed interface files or exported API, the programs and their command lines, the names the run's spec pins, the contract files of the plan, and the types a layout table lists (old code reads them straight from memory). Nothing else of the source is a contract: its internal types and structs, how it splits its functions, its variable names, the order of its statements. Do the source's work, and write the code the target language's own way (its usual types, error handling, collections and ownership); keep a shape of the source language (a record laid out its way, an error code, a pointer walk) only where the public interface or a layout table needs it, and only there.
### Files to migrate that CodeWiki's code graph has nothing of (1)
- <source>/src/core/eval.h
No module of the tree holds them (a header of macros and types, a language CodeWiki does not read), so they are ROOT's unless a unit of a module below takes one (any unit may name it in `sources`, e.g. the one that translates the code that uses it); each goes to exactly one unit.
Source size estimate: ~1920 tokens; leaf budget 24000.

### Source files and their size (1 files, ~35 tokens of code to translate)
- `src/core/eval.h` ~35
A unit is what one agent translates in one go. To split the code, write `units`, each with `"sources"`: the source files it translates ("[]" for a unit of new code that translates none, such as an export layer). Every file to migrate goes to exactly one unit (none left out, none twice): tak checks that, and nothing else about the split.

### The units and their order are your answer
Which units there are, which files each one translates, and which unit waits for which are yours to decide. The module tree is a draft. Units are written at the same time: a unit waits for another only where a plan writes it, with `"deps"` on a unit (unit ids, or node names: all the node's units; also between two units of this node) or `depends_on` for every unit of the node. Code that calls other code needs no wait: every signature is in the target before any unit is written. Write a wait only when a unit must read the other's finished code or run its own tests on it; each wait makes this step longer by the time of the unit waited for. A unit's `sources` may take any code file of this node or of the modules below it (ROOT: of the whole repo): a module below whose every file your units take gets no plan of its own (two small modules below that belong in one unit are taken here, by one unit's `sources`). tak checks only that every file to migrate is in exactly one unit, that each id is there, and that no unit waits for itself through a loop.

### Names the target leaves out
A name of the source code (a public name of this code) that the target leaves out on purpose goes to `"dropped": {"<name>": "<why>"}`: a reviewer sees it, and the tests that need it are recorded as not applicable. A part of a package the source never uses is no such name: leave it out of the plan.

## Deliverables
1. `<ws>/.tak/modules/core/plan/ROOT.md`, for example with headings ## Architecture, ## Layout, ## Conventions, ## Module mapping.
   Decide the whole target layout (packages, modules, dirs) — you are free to restructure; justify it.
2. `<ws>/.tak/modules/core/plan/ROOT.json` sidecar: {"node": "ROOT", "target_module": "", "integration_files": [workspace-level
   wiring: manifests, the package roots' module declarations and re-exports, .gitignore]}
   integration_files hold no logic: the integrator only wires. Code with logic that belongs to no module (a C-ABI
   or language-binding layer, a CLI entry point) goes in ROOT's own "owned_files" (or "units" to split it, ids
   "ROOT__<part>", each with its "sources" and "deps") with its signatures in `<ws>/.tak/modules/core/plan/contracts/ROOT.md`; in the
   draft order it is implemented after every module.
   ROOT.md's "Module mapping" gives each top-level module whose files your units do not take its own place in
   the target, none inside another's: Expression_Frontend, Evaluator (except
   vendored ones in `skip`; the ones with no code to translate above are left out). Each module's planner sets its
   target_module from it.
   Optional "extra_packages": ["thiserror", ...] — small helper packages of the target allowed in addition to the dependency lock.
   How the code still in the old language reaches this code (the boundary-designer's answer, `<ws>/.tak/boundary/core.json`):
   - `cli`: way `c-abi`. core exports its C functions; cli links them It makes `$TAK_TARGET_DIR/release/lib{package}.a`. The kit has a card of this way: callers link C symbols; its rules (a hint): `<ws>/.tak/rules/profiles/boundaries/c-abi/RULES.md`.
   "exports": [{"name": "<the name the callers use>", "file": "<a file of ROOT's own code>"}]: every
   name the callers still in the old language use (listed above), each exported by an export layer in
   ROOT's own owned_files or units (implemented after every module of the tree); the way above says how.
   "api" says where the code of a name is; "exports" says which file of the export layer hands it to
   the callers (often another file, wrapping the code). The mixed build sends a name it cannot link to
   the unit owning that file.
   If ROOT owns files, it also lists their public items in "api" (see below), and the names the tests use
   that the target leaves out on purpose in "dropped": {"<name>": "<why>"}.
   (`deps`, if listed, is the subtree of dependency facades: one module per third-party library.)
3. `<ws>/.tak/modules/core/plan/contracts/ROOT.md` (needed if ROOT owns files; else optional): cross-cutting shared types/errors every module
   may use (and assign their files to a child), and the interface of ROOT's own files.
4. The api map (sidecar key "api", required when the node owns implementation files, may be empty):
   [{"source": "<public name in the source>", "target": "<the item that replaces it, e.g. Type::method>",
     "file": "<one of this node's own implementation files that defines it>"}]
   One entry per public item of the source code this node translates: what other code or users call (names the
   interface files declare, exported functions, classes, constants). Contracts that say another node writes an
   item put the entry in that node's plan. The implementers write each item in its file, and the review reads it
   next to its source. A target is an item path, no prose: a source method that becomes a trait implementation or
   a derive (equals, toString, hashCode, __eq__, operator==) maps to its type.

Finish: `tak verify plan ROOT --ws <ws>` must print "ok": true.

## Where things are
The kit (read only) is `<kit>`: every `tak/...` file this brief names is under it.

## Words
Words of the kit this brief uses:
- **way**: how code still in the old language (a kept test suite, a module not yet rewritten) calls the new code, by a short name (`c-abi`, `binding`, ...); the boundary-designer chooses it.
- **card**: a file of the kit's profiles that describes one thing the kit knows how to do (a way, a build system, a tool that makes code, what a language does). A person wrote it, so what it says is a hint.

## Hints
These are notes of the kit: rules its authors wrote by hand, and drafts its code computed on this repo. They save you a search in the usual cases, and they can be wrong or miss things. A note you set aside goes in `hints_ignored` of the result you hand in, under its id: the name in the note's heading, copied exactly and nothing more (e.g. `rules.files`); what you set aside goes in `part` and `why`. List only a note that is wrong for your work; a note that is right but does not bear on your work (it is about files or a step that are not yours) is not listed. `tak verify` never compares your answer with these notes. No note changes what the run's spec asks for (a signature it pins, a set of names it closes, a use it forbids): the spec is the user's word and wins. (all of them, in full: `<ws>/.tak/modules/core/hints/plan/ROOT.json`)

### `rules.files` (from the kit's profiles (the target's RULEBOOK.md, the bridge's RULES.md))
The kit's notes on writing rust code from c code; read them before you write code. Order: spec > bridge > target when they disagree.
- `<ws>/.tak/rules/profiles/targets/rust/RULEBOOK.md`
- `<ws>/.tak/rules/profiles/bridges/fake-rust/RULES.md`

### `profile.drafted` (from tak/phases/analyze/drafts.py)
The fake profile and rules were drafted in this run by an agent (the kit has no hand-written ones): they are newer and less tried than the others.

### `plan.files` (from tak/phases/build/brief_plan.py (the kit's own advice))
How to cut the target's files: a taste, no check reads it.
Prefer fewer, cohesive target files over many tiny ones.

### `plan.size` (from config leaf_token_budget)
How big a unit may be: a guess of the kit (tak lint says when a unit is over it).
A unit of more than ~36000 tokens of source (1.5x the budget of 24000) is often more than one agent translates well in one go; a single file bigger than that is one unit on its own. Keep files that work together in one unit.

### `plan.order` (from tak/units/plan.py draft_edges)
Which code calls which, from the source graph. A note: no unit waits for another because of it.
- `Evaluator` calls `Parser` (1 uses)
- `Parser` calls `Lexer` (2 uses)

### `prompt.plan` (from the kit's profiles (c-rust: prompts/plan.md of the target and the bridge))
Notes for this phase; later sections win.
### target (rust)
- fake target rule

### bridge (fake-rust)
- fake bridge rule


## Scratch folder

Put every file you make only to try something (a program that calls the old code to compare, a copy, a build, notes, command output) in `<ws>/.scratch/core.plan.ROOT`. It is yours while you work; tak deletes it after you return with your unit passed. `tak verify` fails while a file you made is at the workspace root, in .tak/ or next to the workspace. Start a shell command that writes files with `cd <ws>/.scratch/core.plan.ROOT || exit 1` (when a `cd` fails, the files land wherever the shell is). The files you own go where the brief says, not here.
