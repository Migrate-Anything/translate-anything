# Analyze the source repo
Workspace: `<ws>` (always pass `--ws <ws>` to tak)
Source repo (READ-ONLY): `<source>`
Target repo (write here): `<ws>/target`
Languages: c -> rust
The target's rules on clean code (none of its forbidden constructs, no foreign-function calls, the standard library only, and every ban of the kit's notes) are about the code translated to the target. The boundary layer (the files the boundary-designer names in `layer_files`, through which code still in the old language, a kept test suite or a caller, reaches the new code) may use what they forbid, in its own files only. None of these rules is a reason to give up a kept suite or a caller.

A `tak verify`, a build or a test run can take longer than one shell command may run (a corpus recorded on the old program, builds from a clean copy: 20 to 30 minutes). Run it with a timeout as long as your shell tool allows, or with that tool's own background mode, which tells you when it ends. A process you start with `&`, `nohup` or `setsid` can be stopped from outside without a trace: its log stays empty and no exit line is written. When you wait on such a log, check at each look that the process still runs (`kill -0 <pid>`); when it does not, start the check again, do not go on waiting.
When you run the old or the new program yourself to look at a case, give it a time limit (`timeout`) and cap what you read of its output (`| head -c 1000000`), into a file rather than a shell variable: a program under test can loop or print without end, and a few such runs at once fill the machine's memory.

This run migrates c code to rust. Before any work starts, say what every part of the repo is. The source has 9 tracked files.

1. Read `<ws>/.tak/analyze/TREE.md` (directories, sizes, languages, references between directories; on a big repo only the top levels: `tak analyze tree <dir> --ws <ws>` shows a directory in more depth) and, as needed, the README, the build files and the code. Facts tak found are in `<ws>/.tak/analyze/facts.json`; the Hints section (at the end) holds drafts of tak's rules.
2. Write `<ws>/.tak/analyze/roles.json`: `{"entries": [{"path", "role", "action"?, "reason", "confidence"}], "found": [...]}` (found: below). An entry is a file or a directory (ending with `/`); the most specific entry wins, so give a directory one role and override single files under it. Every tracked file needs a role. `confidence` is high, medium or low: low means a human should look. Optional `"include_dirs"`: the folders the build searches for included files (C's `-I`, e.g. `["include/", "main/"]`), so tak finds which folder an `#include` really names.

| role | meaning |
|---|---|
| `migrate` | code to move to the target language |
| `target` | already in the target language: `keep` (used as is) or `rewrite` |
| `boundary` | code of the project that stays in its language and runs next to the target code (hand-written asm, code in a generator's language the bridge cannot translate, like DynASM's .dasc): built as it is, in a native group |
| `interface` | input files of a code generator with no code of the old language inside (WebIDL, .proto, .stub.php): kept; the generator is rewritten in the target first |
| `generated` | made by a generator (at build time, or checked in): dropped, made again by the target build |
| `unbuilt` | code the old build does not compile on this machine (another OS or CPU, a feature off by default): not migrated, listed in the report |
| `build` | build and tool scripts (rewritten for the target build or dropped, in the materials step) |
| `test` | test code, any language: see tests.json |
| `vendored` | another project's code copied into the tree: stays in its language, built next to the target in a native group (by default), or replaced by a package when libraries.json names it ("vendored"); `migrate` translates it |
| `material` | README, docs, images, licence, examples data (the materials step) |

   Code in the run's source language that the project ships is `migrate`. Code in another language is
   whatever it really is: build scripts are `build`, the project's own tests in any language are `test`,
   a copied library is `vendored`; code in another language the project ships is `migrate` too (the kit
   migrates every language; one it has no profile for is read with no hints, so its agents read more).
   Each code file's language is its ending's by default (the Hints section has the draft by ending). Where
   that is wrong or says nothing, say it: an entry's `"lang"` (that file, or every file of that folder),
   or a table `"langs": {"<file path>" or "<.ending>": "<language>"}` at the top of roles.json
   (`{".def": "c"}`). A `migrate` file whose language nothing names is sent back to you: it is most
   likely no code (a licence, a marker file like `py.typed`: `material`).
   Code already in the target language (.rs files) is `target`: `keep` (used as it is) or `rewrite`.
   The public interface files of the code being moved (headers, type stubs, ...) are `migrate`: the target
   re-creates what they declare. A spec that wants callers to keep using the original files (the same ABI,
   the same API) is a rule for that work, not a reason for `boundary`: `boundary` is only code that runs.
   Code the old build does not compile on this machine (another OS: `win32/`; another CPU's asm; a feature
   that is off by default) is `unbuilt`: it is left out and listed in the report. Once the kept suites have
   built the old code, tak shows you once what that build compiled where it disagrees with your roles.
   Generated code: for every file a generator makes, find the generator and the files it reads.
   - First, for an outside tool (bison, re2c, flex...): does the repo's default build run it? Read the build
     rules: a rule on the normal build path runs it every build; a made file kept in git that the build
     compiles or includes as it is, the tool only in a target someone runs by hand ("regen", a comment
     saying the made file is kept in the repository), means it does not. When it does not, the made file is
     `migrate` (code to translate; the input shows its logic) and the input is `material`: the target's
     build then needs no tool the old one never ran. Once the kept suites have built the old code, tak
     shows you once what that build wrote (a made file written again, or a new file of its name).
   - Otherwise the made file is `generated`, with `"generator"`: the generator's path in the repo
     (`tools/gen_tables.py`) or the outside tool's name (`bison`).
   - A file the generator reads that holds code of the source language in it (a bison `.y` or re2c
     `.re` file whose rules hold C code, a template of C handlers) is `migrate`, with `"generator"`, when
     the build runs the generator: the agent translates the code inside and the target makes the same code
     with its own tool. A file it reads with no such code (a `.proto`, WebIDL, a list of names: it only
     describes) is `interface`. An entry with `"generator"` may cite the build lines that run it:
     `"evidence": ["Makefile:12"]` (tak checks the lines are there).
   - A generator of the repo itself (a script, a program of the repo) is your choice. Rewrite it in the
     target: its inputs give `"output"` (below), the files it made are `generated`, and a unit rewrites it
     before any module and must make the same files byte for byte. Or translate what it made: the made
     files are `migrate`, its inputs `material`, and the target has no generator. Rewrite it when it makes
     many files or people edit its inputs; translate when it made a few files kept in git that rarely
     change. Say which in the entry's reason.
   - An input entry of an in-repo generator also gives `"output"`: the paths of the files made from it,
     from the repo root (`"src/ops_table.h"`, a list when it makes several). A pattern is a short
     way to write them when many inputs make files the same way: `{dir}` its folder, `{stem}` its name up
     to the first dot, `{name}` its file name (`["{dir}/{stem}_table.h"]`). Each `generated` file of an
     in-repo generator is the output of some input, or nothing makes it again: the target rewrites that
     generator first and checks it makes the same files.
   - No generator the target can use, but the made file is in git: the made file is `migrate`, its input
     `material`.
   **Find generated and copied code yourself**, and list it in `"found"` of the same file. The hints (`analyze.facts`, at the end) are drafts of tak's regexes (a marker in a file's head, a quoted write mode on the line naming a file, a licence file in a folder, a path with a `/` in a credits file, a folder named vendor/third_party): they miss what they were not written for. Search with grep and read the build: in the repo's scripts and build files, in whatever language they are written, the lines that open a file to write it (also a write mode in a variable, a path into a sibling folder such as `../src/`), the build rules whose outputs are code files; files and folders that hold another project's code (a copyright that is not the project's, an upstream README or VERSION file, a folder a licence or credits file names by its bare name). Each item: `{"path", "kind": "generated" | "copied", "by"?, "evidence": ["<file>:<line>", ...], "why"}`; `by` is the generator of generated code (a file of the repo, or a tool's name); `[]` when you found none. tak checks each citation is a line of the source, that one is a line of the path itself (a file under the folder) or a line naming it (its file or folder name as a whole word: the script line, the build rule, the credits line), and, for a `by` in the repo, that one is a line of that file. Paths the hints list may be listed too. `found` says what the code is; its role is still its entry (a made file kept in git that the build never makes again is `migrate`, and `found` as generated): each path of `found` needs its own entry, not only its folder's `migrate`.
3. Write `<ws>/.tak/analyze/tests.json`: `{"suites": [{"path", "lang", "drives", "strategy", "runner"?, "reason", "confidence"}]}`. A suite is a file or directory of tests that run together; every `test` file is in exactly one suite. `drives`: how it reaches the code (cli, abi, api, internal, ...). A `keep` or `both` suite also gives `runner`: the commands that run it as it is (`["sh", "cc"]`, `["python3"]`); tak checks each is on this machine (a missing one is a warning, and the suite is not run). A kept suite is one build and one way of running, not one test folder: tests in many folders that one runner runs on one build of the code are one suite (each such suite costs a full build and a harness of its own). tak's draft joins the kept suites with the same strategy, lang, drives and runner (`tak verify analyze` shows it as `to_join`; `tak analyze join-kept` writes it into the file): join the ones that are one build, and give `"build"` (a name) to a suite that needs a build of its own (other build settings), so it stays apart.
   Tests written in the code files themselves (a test block inside a code file, a part of a file compiled only for tests, an example in a comment that the language's tool runs) are a suite too: the files stay code (`migrate`), and the suite lists them in `"in_code"` (files or folders) with `"strategy": "translate"` (their tests become target tests; they cannot be kept, as they live in the old code the run replaces) or `"drop"` with the reason. Without it their tests are translated by no one and run nowhere.
   Also `"support"`: the `test` files and folders of a translated suite that hold no test of their own (data the tests read, helpers, setup and shared fixtures, a test framework's config): `[{"path", "reason"}]` (the reason says which tests use them); `[]` when none. Each is translated as it is, before the tests that use it, and no test is asked of it (tak refuses tests added to it). Read the file: one with test cases of its own is not support, whatever its name.
   Also `"options"`: settings of the code to migrate chosen when it is built (C `-D` macros, build tags) that the tests or their build files set to more than one value: `[{"name", "file" (the `migrate` file that reads or defines it), "default", "varied_by": [the test or build files that set other values], "reason"}]`; `[]` when none. The target builds once, so each becomes a runtime setting.

| strategy | when |
|---|---|
| `keep` | drives the code from outside through a stable interface: run as is against the new build |
| `translate` | tests internals: translated to the target's tests |
| `both` | outside-interface suite also cheap to translate: kept for checking and translated |
| `drop` | tests of code that is dropped (generated, a platform not built) |

   Pick the role and the strategy that fit best, also when the kit has no hints for them (ANALYSIS.md
   lists those; the run goes on). Never pick a weaker fit to make the run easier; confidence is about the fit only.
   A suite that drives the code through an interface (functions a library exports, a module or package it imports, a command line, files, a network port) can be kept, whatever the two languages are: after the analysis an agent (the boundary-designer) builds the layer that lets the old suite call the new code (an export layer, a binding, a wrapper program), and the target's rules on clean code (none of its forbidden constructs, no foreign calls, the standard library only) do not apply to that layer's files. "The target cannot be called from the old language" is never a reason. To give such a suite `translate` or `drop`, say in its `reason` which interface it uses and why no layer can carry it (it reads the old code's private state, calls functions the old build does not export, tests code that is dropped). That is about most of its tests: a suite that mostly calls the interface is kept even when some of its tests read private state or import internal helpers; those tests fail through the layer and are reported, they are no reason to translate the whole suite (give `both` to also measure them translated); where one test file that does not build stops the whole test build (a compiled test project), the suite's target build leaves those files out and the rest runs. The classes, types and functions a module gives its users are its interface too: a test that builds them, checks the type or class of what they return, or replaces one of their methods with a test double (a stub, a mock, a spy) still calls that interface, since the layer gives the same names in the old language around the new code; private state is what the old code hides from its users (fields and functions marked private or internal, read around that mark). A suite is kept for the answers it checks: one that checks no answer of the code (it only times it, or prints what changes on every run, like a benchmark) is no measure to keep: `drop` it and say so.
   Code of the project that stays in its language and runs next to the target (`boundary`) is built in
   groups, one per folder; give entries a `"group"` (a name) to group them otherwise.
4. Write `<ws>/.tak/analyze/libraries.json`: `{"libraries": [{"name", "evidence", "vendored"?}]}`: every
   external library the source code uses (not the standard library, not the project's own code; a library
   copied into the repo only with `"vendored"`, below), each with
   `evidence`: a source file, `:`, the line that uses it (`src/io.c: #include "zlib.h"`, `Makefile: -lz`,
   or with its line number `Makefile:12: -lz`); tak checks those words are in that file (that line).
   Read the includes / imports and the build files: also list libraries pulled in by build files (`-lz`,
   `find_package`) when the code really uses them. `[]` when the code uses none.
   Copied libraries (`vendored`) stay in their language by default, built next to the target code like
   `boundary` code (one group per `vendored` entry). To have a package of the target replace one instead,
   list it here with `"vendored"`: its path (`{"name": "regexlib", "evidence": "src/match.c:
   #include \"regexlib.h\"", "vendored": "vendor/regexlib/"}`); the deps step then picks the package. A
   copied library the project changed and maintains as its own is `migrate` (say why).

The source repo is `<source>`: read it, never build, run or change it.
Finish: `tak verify analyze --ws <ws>` must print "ok": true; fix what it lists.

## Where things are
The kit (read only) is `<kit>`: every `tak/...` file this brief names is under it.

## Words
Words of the kit this brief uses:
- **way**: how code still in the old language (a kept test suite, a module not yet rewritten) calls the new code, by a short name (`c-abi`, `binding`, ...); the boundary-designer chooses it.
- **card**: a file of the kit's profiles that describes one thing the kit knows how to do (a way, a build system, a tool that makes code, what a language does). A person wrote it, so what it says is a hint.
- **face**: the part of a language's profile that says how that language serves one way: what it builds and how (`[[target.out_faces]]` of a target.toml, `[[source.in_faces]]` of a lang.toml).

## Hints
These are notes of the kit: rules its authors wrote by hand, and drafts its code computed on this repo. They save you a search in the usual cases, and they can be wrong or miss things. A note you set aside goes in `hints_ignored` of the result you hand in, under its id: the name in the note's heading, copied exactly and nothing more (e.g. `rules.files`); what you set aside goes in `part` and `why`. List only a note that is wrong for your work; a note that is right but does not bear on your work (it is about files or a step that are not yours) is not listed. `tak verify` never compares your answer with these notes. No note changes what the run's spec asks for (a signature it pins, a set of names it closes, a use it forbids): the spec is the user's word and wins. (all of them, in full: `<ws>/.tak/hints/analyze/analyze.json`)

### `analyze.facts` (from tak/source/analyze/facts.py (regexes on names, file heads, licence files))
What tak's regexes found; they miss what they were not written for.
- Build files (1): `Makefile`
- Test-looking paths (by name) (1): `tests/test_eval.c`

### `analyze.lang_draft` (from tak/source/analyze/langs.py by_ending (the endings the kit's profiles claim))
Each file ending of the repo, how many files have it, and the language whose profile claims it (`?`: none does). A file's language is its ending's unless roles.json says otherwise (`lang`, `langs`).
- `.c`: 5 files, c
- `.h`: 3 files, c
- `(no extension)`: 1 files, ?

### `analyze.boundary_cards` (from profiles/boundaries/*/boundary.toml (caller_langs; a card serves a target whose target.toml has an out face of its way, [[target.out_faces]]))
The kit's cards for the layer that lets code still in the old language (a kept test suite) call the new code: the languages that call through each, and whether the kit has notes for this run's target. A card that does not build for this target, or no card at all, is no reason to give up a suite: the boundary-designer chooses the layer after the analysis, with a card or without one.
- `c-abi`: called from c; the kit has notes for rust


## Scratch folder

Put every file you make only to try something (a program that calls the old code to compare, a copy, a build, notes, command output) in `<ws>/.scratch/analyze.analyze`. It is yours while you work; tak deletes it after you return with your unit passed. `tak verify` fails while a file you made is at the workspace root, in .tak/ or next to the workspace. Start a shell command that writes files with `cd <ws>/.scratch/analyze.analyze || exit 1` (when a `cd` fails, the files land wherever the shell is). The files you own go where the brief says, not here.
