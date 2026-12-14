# The full list of third-party packages
Workspace: `<ws>` (always pass `--ws <ws>` to tak)
Source repo (READ-ONLY): `<source>`
Target repo (write here): `<ws>/target`
Languages: c -> rust
Forbidden patterns (`\bunsafe\b`) are allowed only in these target paths (a run setting; the rule files say how to use them there): `core/src/ffi/**`
The target's rules on clean code (none of its forbidden constructs, no foreign-function calls, the standard library only, and every ban of the kit's notes) are about the code translated to the target. The boundary layer (the files the boundary-designer names in `layer_files`, through which code still in the old language, a kept test suite or a caller, reaches the new code) may use what they forbid, in its own files only. None of these rules is a reason to give up a kept suite or a caller.
Dependency decisions of this run (made by the deps step; every unit follows them): `<ws>/.tak/modules/core/deps/DEPS.md` — allowed packages, facades, conventions

This repo is migrated module by module (core → cli). This is module `core` (lexer, parser, evaluator); its code is the source files listed for it. The target repo is one rust workspace with one crate per module; this module's crate is `core`, in the directory `core/` of the target repo (a draft: ROOT's plan may put it elsewhere or name it otherwise with `"package": {"dir": "<folder>", "name": "<name>"}`; tak builds and links it there, by that name).
Modules done before it are already in the target repo: `core` (`core/`), `cli` (`cli/`) (their crates). Use them as dependencies where this module's code calls them. Do not change their files, but in a fix round of the mixed build, when a failing case's cause is in their code (the case runs it and the wrong output comes from there): then fix it there. tak runs their translated tests and difftest again after the round, and a test of theirs that passed and fails now comes back to you as a failure. Their plans and contracts: `<ws>/.tak/modules/core/plan`, `<ws>/.tak/modules/cli/plan`.
Code still in the old language calls this module through a layer (1 callers: a module done later, a kept test suite, a native group, programs outside the repo), and it must keep exporting the names they use: ROOT's plan of this module lists them (`exports`).
How the code still in the old language reaches this code: the boundary-designer's answer, `<ws>/.tak/boundary/core.json` (1 groups of callers; ways `c-abi`). Read it when your work comes near a layer file or a name those callers use.

A `tak verify`, a build or a test run can take longer than one shell command may run (a corpus recorded on the old program, builds from a clean copy: 20 to 30 minutes). Run it with a timeout as long as your shell tool allows, or with that tool's own background mode, which tells you when it ends. A process you start with `&`, `nohup` or `setsid` can be stopped from outside without a trace: its log stays empty and no exit line is written. When you wait on such a log, check at each look that the process still runs (`kill -0 <pid>`); when it does not, start the check again, do not go on waiting.
When you run the old or the new program yourself to look at a case, give it a time limit (`timeout`) and cap what you read of its output (`| head -c 1000000`), into a file rather than a shell variable: a program under test can loop or print without end, and a few such runs at once fill the machine's memory.

Every later step works only from this list: a package that is not on it is never replaced, and the code that uses
it is translated with nothing to call. List the third-party packages of the module `core`'s own code and tests (the other modules list their own). tak's rules made a draft
(0 packages: the hint `deps.draft`, at the end); rules miss things silently, so search the code yourself,
do not only read the draft.

## Deliverable
`<ws>/.tak/modules/core/deps/list.json` (the one file you write):
```
{"packages": [
  {"name": "<a package the code uses, named as the draft writes it when the draft has it>", "action": "resolve"},
  {"name": "pytest", "action": "drop", "why": "only the tests import it: the target's own test framework replaces it"},
  {"name": "foo", "action": "not_a_package", "at": ["tests/old/x.c:12"],
   "why": "the include is inside a comment of an old test, no file of the repo or build uses it"},
  {"name": "PyYAML", "action": "resolve", "imports": ["yaml"], "at": ["tools/conf.py:3"],
   "why": "the rules took `yaml` for the repo's own folder examples/yaml/; the code imports the PyPI package"}
]}
```
- Each third-party package the code uses, once: `resolve` (a resolver decides what replaces it), or `drop` (no
  resolver: the code never imports it, or only its tests do; it is a tool, a plugin, a pin of another package, or
  the target's own test framework replaces it).
- A name of the draft that is no package (the repo's own code, the standard library, a name in a comment or a
  string): `not_a_package`, best with the lines that show it (`at`), so a person can see which rule was wrong. A
  name of the draft you leave out of the list is not replaced either.
- A package the draft does not have: give `imports` (the names as the code or the build file writes them: a
  module, a header, an import path, `-lz`), `at` (the lines of the source that import, link or declare it) and
  `why` (which rule hid it). Its used names are then read from the code like any other package's.
- `drop` and `not_a_package` need a `why` of a sentence (20+ characters).
- `resolve` is the safe answer when you are not sure: its resolver reads the call sites and may still drop it. You
  may drop a package the code imports (its use is dead, the target does it another way); say why.

tak checks (`tak verify deps list`): the list's form (each item a name and an action, a `why` for `drop` and
`not_a_package`), and that each line you cite in `at` is there. What it notices beyond that (a package of the draft
left out, a dropped package the code imports, a cited line without the name) is advice, shown with the result.

Finish: `tak verify deps list --ws <ws>` must print "ok": true.

## Where things are
The kit (read only) is `<kit>`: every `tak/...` file this brief names is under it.

## Hints
These are notes of the kit: rules its authors wrote by hand, and drafts its code computed on this repo. They save you a search in the usual cases, and they can be wrong or miss things. A note you set aside goes in `hints_ignored` of the result you hand in, under its id: the name in the note's heading, copied exactly and nothing more (e.g. `rules.files`); what you set aside goes in `part` and `why`. List only a note that is wrong for your work; a note that is right but does not bear on your work (it is about files or a step that are not yours) is not listed. `tak verify` never compares your answer with these notes. No note changes what the run's spec asks for (a signature it pins, a set of names it closes, a use it forbids): the spec is the user's word and wins. (all of them, in full: `<ws>/.tak/modules/core/hints/deps/list.json`)

### `deps.draft` (from tak/source/depscan.py (scanner: c_include, 7 files read))
tak's rules made a draft of 0 packages. The whole draft, with the files and lines that use each package and the manifests that declare it, is `<ws>/.tak/modules/core/deps/draft.json`. `draft_action` is what the old rule would do with no agent: drop one the code never imports or only its tests use.
| package | imports | files | tests only | declared in | draft_action |
|---|---|---|---|---|---|

### `deps.local` (from tak/source/depscan.py)
Names the rules took for the repo's own code.
../src/core/eval.h, ../src/core/parser.h, eval.h, lexer.h, parser.h

### `deps.stdlib` (from tak/source/depscan.py)
Names the rules took for the standard library.
assert.h, ctype.h, stdio.h, stdlib.h

### `deps.blind_spots` (from tak/phases/deps/brief_deps.py BLIND_SPOTS)
Where the scan's rules go wrong: search the code for these.
- An import that names no file of the repo for sure but one its files could answer to (a file of that name
  anywhere, a folder of code of that name) is taken for the repo's own unless a manifest declares a package of it
  (the hint `deps.guessed` lists them); a quoted `#include "x.h"` that names no file is too (a generated header).
- Only the files git tracks are read, and of them only the code the analysis says the run builds and the tests it
  translates or keeps: vendored, generated or dropped files are not; manifests and build files in folders named like
  build output or environments (none named, and dot folders) are not either.
- A file that does not parse is not read (its imports are missing; see the hint `deps.unread`).
- An import whose package has another name than the import is named by the profile's short table of such names
  (`import_aliases`), else by the import's first part.
- Manifests are read only where the profile's patterns find them (its `manifest_deps`); a language with none
  declares no package, so only its imports make the draft. Build files are not read for the libraries they link
  or find, and a library loaded at run time (dlopen, a foreign-function call, a subprocess calling a tool the code
  needs) is not seen.
- An include or import of no standard module and no file of the repo becomes a package named by its first part
  (any unknown header is taken for a package, and a library with several header folders shows up several times).


## Scratch folder

Put every file you make only to try something (a program that calls the old code to compare, a copy, a build, notes, command output) in `<ws>/.scratch/core.deps.list`. It is yours while you work; tak deletes it after you return with your unit passed. `tak verify` fails while a file you made is at the workspace root, in .tak/ or next to the workspace. Start a shell command that writes files with `cd <ws>/.scratch/core.deps.list || exit 1` (when a `cd` fails, the files land wherever the shell is). The files you own go where the brief says, not here.
