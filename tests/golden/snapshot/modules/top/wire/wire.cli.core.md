# Final wire: edge `cli` → `core` (c-abi)
Workspace: `<ws>` (always pass `--ws <ws>` to tak)
Source repo (READ-ONLY): `<source>`
Target repo (write here): `<ws>/target`
Languages: c -> rust
The target's rules on clean code (none of its forbidden constructs, no foreign-function calls, the standard library only, and every ban of the kit's notes) are about the code translated to the target. The boundary layer (the files the boundary-designer names in `layer_files`, through which code still in the old language, a kept test suite or a caller, reaches the new code) may use what they forbid, in its own files only. None of these rules is a reason to give up a kept suite or a caller.

A `tak verify`, a build or a test run can take longer than one shell command may run (a corpus recorded on the old program, builds from a clean copy: 20 to 30 minutes). Run it with a timeout as long as your shell tool allows, or with that tool's own background mode, which tells you when it ends. A process you start with `&`, `nohup` or `setsid` can be stopped from outside without a trace: its log stays empty and no exit line is written. When you wait on such a log, check at each look that the process still runs (`kill -0 <pid>`); when it does not, start the check again, do not go on waiting.
When you run the old or the new program yourself to look at a case, give it a time limit (`timeout`) and cap what you read of its output (`| head -c 1000000`), into a file rather than a shell variable: a program under test can loop or print without end, and a few such runs at once fill the machine's memory.

Every module of the repo is now in rust. While `cli` was still in the old language, `core` exported an extra layer for it (way `c-abi`: callers link C symbols): `core/src/ffi.rs`.
Decide: **keep** the layer when something outside the migrated code still needs it (users of the library's C API, a kept test suite or boundary code that links it, a rule of the run's spec), or **drop** it (delete its files, take them out of the crate, and set its library types back to what it needs now; tak removes its own layout file then). Callers in rust use the module's crate API directly.
Write `<ws>/.tak/wire/cli.core.json`: {"action": "drop" | "keep" | "wired", "files": [...], "reason", "confidence"}. Do not change the modules' own logic.
Finish: `tak verify wire wire.cli.core --ws <ws>` must print "ok": true (the target builds; a dropped layer's files are gone).

## Where things are
The kit (read only) is `<kit>`: every `tak/...` file this brief names is under it.


## Scratch folder

Put every file you make only to try something (a program that calls the old code to compare, a copy, a build, notes, command output) in `<ws>/.scratch/wire.wire.cli.core`. It is yours while you work; tak deletes it after you return with your unit passed. `tak verify` fails while a file you made is at the workspace root, in .tak/ or next to the workspace. Start a shell command that writes files with `cd <ws>/.scratch/wire.wire.cli.core || exit 1` (when a `cd` fails, the files land wherever the shell is). The files you own go where the brief says, not here.
