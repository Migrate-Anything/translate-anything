# Place test files in modules, batch `place.1`

Source repo: `<source>`. The repo is split into modules, migrated one after the other in this order: `core` → `cli`. Each test file belongs to one module: a test to translate runs in that module's test round (placed in a module done too early, it fails until the code it calls is migrated); a kept suite's case (run as it is on the new build) is that module's own case in its mixed build, and its failures go to that module's fixers.

The 1 files to place are in the 1 rows of `<ws>/.tak/analyze/place/place.1.json`; a row of a folder holds the files of that folder whose code uses the same modules. Your job: for each file, the module whose code it checks. Do not edit any file, and do not build or run the source repo.

Each row has the facts tak read (`facts`), no answer: `folder` the deepest folder with code above the files and `folder_code` how many code files of each module are in or under it; `uses` (when the analysis read it) per module, how many of its names the files' code uses, how many lines include its files, and a few of the names; `rounds` the split rounds that named these files. A folder of one module's code, or a test that uses one module's names only, often points at the answer, not always: read the files.

### How
- Read the test (a few of a folder's files), see what it calls or runs: functions, types, a program and its options. Find where that is defined in the source (grep).
- The module whose code the test checks is the answer, not the one it only uses on the way (setup, printing, a shared base).
- A kept suite's file that checks no module's code (it tests a part that is not migrated, or only the platform) is `none`, with its reason; a test to translate always has a module.

Answer: `tak place assign <module|none> --files <file or folder/> [...] --why "<what it checks, and why that is this module's code>" --name <name> --evidence <test file>:<line> <module file>:<line> --ws <ws>` (`--match '<glob>'` instead of --files takes every file of your batch it matches; a folder ending in `/` takes the batch's files right in it). Every cited line holds the name as a whole word; one is a line of a file you place (where it calls the name), one a line of a file of the module (where its code has it); for `none`, a line of the test (its reason). A refused call records nothing and says why. You may place a file again to change your answer.

### Modules
- `core`: lexer, parser, evaluator (parts: `src/core/eval.c`, `src/core/eval.h`, `src/core/lexer.c`, `src/core/lexer.h`, `src/core/parser.c`, `src/core/parser.h`; 6 files, e.g. `src/core/eval.c`, `src/core/eval.h`, `src/core/lexer.c`, `src/core/lexer.h`)
- `cli`: the program (parts: `src/cli/`; 1 files, e.g. `src/cli/main.c`)

Finish: `tak verify place place.1 --ws <ws>` (ok once every file of the batch is placed).

## Where things are
The kit (read only) is `<kit>`: every `tak/...` file this brief names is under it.


## Scratch folder

Put every file you make only to try something (a program that calls the old code to compare, a copy, a build, notes, command output) in `<ws>/.scratch/analyze.place.1`. It is yours while you work; tak deletes it after you return with your unit passed. `tak verify` fails while a file you made is at the workspace root, in .tak/ or next to the workspace. Start a shell command that writes files with `cd <ws>/.scratch/analyze.place.1 || exit 1` (when a `cd` fails, the files land wherever the shell is). The files you own go where the brief says, not here.
