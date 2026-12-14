# Mixed build: wire module `core` into the old build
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
How the code still in the old language reaches this code (the boundary-designer's answer, `<ws>/.tak/boundary/core.json`):
- `cli`: way `c-abi`. core exports its C functions; cli links them It makes `$TAK_TARGET_DIR/release/lib{package}.a`. The kit has a card of this way: callers link C symbols; its rules (a hint): `<ws>/.tak/rules/profiles/boundaries/c-abi/RULES.md`.

A `tak verify`, a build or a test run can take longer than one shell command may run (a corpus recorded on the old program, builds from a clean copy: 20 to 30 minutes). Run it with a timeout as long as your shell tool allows, or with that tool's own background mode, which tells you when it ends. A process you start with `&`, `nohup` or `setsid` can be stopped from outside without a trace: its log stays empty and no exit line is written. When you wait on such a log, check at each look that the process still runs (`kill -0 <pid>`); when it does not, start the check again, do not go on waiting.
When you run the old or the new program yourself to look at a case, give it a time limit (`timeout`) and cap what you read of its output (`| head -c 1000000`), into a file rather than a shell variable: a program under test can loop or print without end, and a few such runs at once fill the machine's memory.

Module `core` is now in rust (its crate `core` in the target repo). Code still in the old language calls it, so before the next module starts, the old build of the WHOLE repo must work with the new code in place of the old one, and the repo's tests must still pass.

1. Change the mixed tree `<ws>/.tak/hybrid/tree` (a copy of the source with the modules done before already wired in; edit it freely, tak saves your change as this module's patch): delete the module's old source files and take them out of the build files; keep what the callers still need (an interface file they include, a small shim) and name each such old file in `"kept_old": {"<file>": "<why>"}`; link the target's build of the module where the old code was linked, the way the callers reach it (above: the boundary-designer's answer).
### The module's old source files
- <source>/src/core/eval.c
- <source>/src/core/eval.h
- <source>/src/core/lexer.c
- <source>/src/core/lexer.h
- <source>/src/core/parser.c
- <source>/src/core/parser.h
2. Write `<ws>/.tak/modules/core/integrate.json` in the format of a kept test suite (`tak schema kept`) with `"suite": "integrate"`: `source_build` builds the repo and its tests the old way (in a fresh copy of the source), `target_prebuild` builds the module's crate in the target repo (release), `target_build` builds the mixed tree the same way (tak runs it in a fresh copy of the tree), and the cases run the repo's tests and programs that reach this module (its own tests, the callers' tests, programs that use it), one case per test, with the source test files each runs.
   `checks` (optional): `[{"cmd": "<a command>", "why": "<what it tries>"}]`, your own tries of the layer (a small program that calls the module through it); tak runs each in the built copy of the mixed tree, and each must exit 0.

## The repo's build system `make`: running the build of way `c-abi` and linking what it makes

When you write make rules (a Makefile, or the rules of a Makefile.am), a command that writes several files is one
rule, run once. `a b: deps` with a recipe is two rules with the same recipe: a parallel make (`make -j`) that needs
both runs the command twice, at once, into the same files.

Wrong: the target's build command (``) may run twice at once.

```make
$TAK_TARGET_DIR/release/libcore.a <other files the command makes>: $(TARGET_SRCS)
	
```

Right (GNU make 4.3 and later): grouped targets.

```make
$TAK_TARGET_DIR/release/libcore.a <other files the command makes> &: $(TARGET_SRCS)
	
```

Right (any make): a stamp file, and the outputs with an empty recipe.

```make
target.stamp: $(TARGET_SRCS)
	
	touch $@
$TAK_TARGET_DIR/release/libcore.a <other files the command makes>: target.stamp ;
```

In the same way, call the target's build tool from one rule only; every other rule that needs what it makes depends
on that rule's file. Install where the old makefile installed, with its variables (`DESTDIR`, `PREFIX` or
`prefix`, `LIBDIR`...), so a packager's command line still works.
`tak verify deliver` reads make's own database of each makefile (`make -p`, nothing built) and fails a rule that
runs one command once per file.

Linking a ready-made static library into a make build. The target's build makes `$TAK_TARGET_DIR/release/libcore.a` with ``;
the library needs `` on the link line.

- Take the module's old object files (or its old library) out of every list that links them (`OBJS`, `LIBSRCS`, a
  `$(LIB)` rule), and delete the sources, so nothing compiles them again.
- Add `$TAK_TARGET_DIR/release/libcore.a` and `` where the old objects were linked: after the objects on the link line of
  each program and library that used the module (`LDLIBS` or `LIBS` when the link rule uses them; else the rule's
  own command). A static library goes after the objects that need it.
- Make the library with one rule (see above: a stamp file or grouped targets) and make every program and library that
  links it depend on `$TAK_TARGET_DIR/release/libcore.a`, so `make -j` builds it first and once.
- A `make clean` that removed the old objects keeps working: do not make it delete the target's build folder
  unless the old one deleted what it built.

Cases that do not pass on the source (`cannot_run`). A case that does not pass on the source (it fails, its two runs differ, it did not run, or its runner skipped it) is either made to pass or answered in `cannot_run`. Leave out only a case that is IMPOSSIBLE here, never one that is HARD:
- impossible (`kind`): `fails_on_source` (it fails even on the old code on this machine, and no change of the case makes it pass), `needs` (it needs what this machine does not have: `"needs": "network"`, `root`, `hardware`, a service), `changes_each_run` (its output changes at each run in a way no `normalize` rule can remove).
- skipped (`"skipped"`: a regex of how the suite's runner reports a test it skipped while it still exits as a pass, e.g. a line `SKIP <test> reason: ...`): give it whenever the runner can skip a test, so a skipped test is never counted as a pass; a case it skipped because the source build left something out (an extension, an option) is fixed in `source_build`, not left out. If you do not, tak looks for it: a line with a skip word that many passing cases print comes back to you as a question; answer it with the regex, or, when it is not a skip, in `not_a_skip`: [{"line": <the line as tak shows it>, "evidence": [<file:line of the source>], "why": <a sentence>}].
- hard, so kept: it runs long (raise its `timeout`), its output is hard to compare or needs `normalize` (times, addresses, temp paths, pids), the new code may well fail it. A case that is flaky because of a time or an address gets a `normalize` rule, not an answer; a case that did not run because of a wrong path or a missing command is fixed (the path, the command, or what it `needs`).
An answer: {"cases": [<ids>] or "match": "<a regex every id of the group matches>", "kind": ..., "needs": ... (kind needs), "sign": "<words that the saved output of EVERY case it answers holds>" (not needed for changes_each_run), "evidence": ["cmd:<log id>:<first>-<last>" (the lines of one of its cases' log that show why; `tak show <log id>` numbers them)], "why": "<what it needs or why it cannot run, in a sentence>"}. tak checks: every case it answers did not pass on the source (a case that passes twice is kept, whatever an answer says), the sign is in each one's log, the cited lines are in one of their logs. The report lists every case left out, by kind, with your reason.

Do not change the target repo: a problem in the module's own code (a missing export, a wrong result) is for the fix loop after this step (say what you found in your result).

When the mixed build fails only because the target does not export a name the kept interface files call, finish anyway: the fix loop after this step has it.

Finish: `tak verify hybrid --ws <ws>` must print "ok": true (the old code is out but `kept_old`, the mixed build builds, the first cases pass on the source, your checks pass).

## Where things are
The kit (read only) is `<kit>`: every `tak/...` file this brief names is under it.

## Words
Words of the kit this brief uses:
- **way**: how code still in the old language (a kept test suite, a module not yet rewritten) calls the new code, by a short name (`c-abi`, `binding`, ...); the boundary-designer chooses it.
- **card**: a file of the kit's profiles that describes one thing the kit knows how to do (a way, a build system, a tool that makes code, what a language does). A person wrote it, so what it says is a hint.

## Hints
These are notes of the kit: rules its authors wrote by hand, and drafts its code computed on this repo. They save you a search in the usual cases, and they can be wrong or miss things. A note you set aside goes in `hints_ignored` of the result you hand in, under its id: the name in the note's heading, copied exactly and nothing more (e.g. `rules.files`); what you set aside goes in `part` and `why`. List only a note that is wrong for your work; a note that is right but does not bear on your work (it is about files or a step that are not yours) is not listed. `tak verify` never compares your answer with these notes. No note changes what the run's spec asks for (a signature it pins, a set of names it closes, a use it forbids): the spec is the user's word and wins. (all of them, in full: `<ws>/.tak/modules/core/hints/integrate/hyb.core.json`)

### `build.style` (from tak/phases/common/briefing.py (the kit's own advice))
How to change a build that is not yours: advice, no check reads it.
Follow the repo's own build style: the same commands, the same flags, the target's output linked or installed where the old build's was. Keep the change as small as it can be.

### `mixed.card` (from profiles/boundaries/*/ (keep_globs, hybrid.md))
How the kit's card of each way wires a mixed build. Files its keep_globs match stay without a word in kept_old.
```json
[
 {
  "way": "c-abi",
  "old_files_that_stay": [
   "*.h"
  ],
  "how": "<ws>/.tak/rules/profiles/boundaries/c-abi/hybrid.md"
 }
]
```


## Scratch folder

Put every file you make only to try something (a program that calls the old code to compare, a copy, a build, notes, command output) in `<ws>/.scratch/core.integrate.hyb.core`. It is yours while you work; tak deletes it after you return with your unit passed. `tak verify` fails while a file you made is at the workspace root, in .tak/ or next to the workspace. Start a shell command that writes files with `cd <ws>/.scratch/core.integrate.hyb.core || exit 1` (when a `cd` fails, the files land wherever the shell is). The files you own go where the brief says, not here.
