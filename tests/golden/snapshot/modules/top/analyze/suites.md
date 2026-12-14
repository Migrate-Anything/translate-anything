# Review the test suites the analysis does not keep
Workspace: `<ws>` (always pass `--ws <ws>` to tak)
Source repo (READ-ONLY): `<source>`
Target repo (write here): `<ws>/target`
Languages: c -> rust
The target's rules on clean code (none of its forbidden constructs, no foreign-function calls, the standard library only, and every ban of the kit's notes) are about the code translated to the target. The boundary layer (the files the boundary-designer names in `layer_files`, through which code still in the old language, a kept test suite or a caller, reaches the new code) may use what they forbid, in its own files only. None of these rules is a reason to give up a kept suite or a caller.

A `tak verify`, a build or a test run can take longer than one shell command may run (a corpus recorded on the old program, builds from a clean copy: 20 to 30 minutes). Run it with a timeout as long as your shell tool allows, or with that tool's own background mode, which tells you when it ends. A process you start with `&`, `nohup` or `setsid` can be stopped from outside without a trace: its log stays empty and no exit line is written. When you wait on such a log, check at each look that the process still runs (`kill -0 <pid>`); when it does not, start the check again, do not go on waiting.
When you run the old or the new program yourself to look at a case, give it a time limit (`timeout`) and cap what you read of its output (`| head -c 1000000`), into a file rather than a shell variable: a program under test can loop or print without end, and a few such runs at once fill the machine's memory.

This run migrates c code to rust. The analyst chose how each test suite of the old repo is handled (`<ws>/.tak/analyze/tests.json`). A kept suite (`keep` or `both`) runs as it is on the new code, with the old code's own answers: it is the strongest measure the run has. These suites are not kept:

- `tests/` (c; drives the code by: api; strategy `translate`): unit tests of eval

The rule the analyst was given: A suite that drives the code through an interface (functions a library exports, a module or package it imports, a command line, files, a network port) can be kept, whatever the two languages are: after the analysis an agent (the boundary-designer) builds the layer that lets the old suite call the new code (an export layer, a binding, a wrapper program), and the target's rules on clean code (none of its forbidden constructs, no foreign calls, the standard library only) do not apply to that layer's files. "The target cannot be called from the old language" is never a reason. To give such a suite `translate` or `drop`, say in its `reason` which interface it uses and why no layer can carry it (it reads the old code's private state, calls functions the old build does not export, tests code that is dropped). That is about most of its tests: a suite that mostly calls the interface is kept even when some of its tests read private state or import internal helpers; those tests fail through the layer and are reported, they are no reason to translate the whole suite (give `both` to also measure them translated); where one test file that does not build stops the whole test build (a compiled test project), the suite's target build leaves those files out and the rest runs. The classes, types and functions a module gives its users are its interface too: a test that builds them, checks the type or class of what they return, or replaces one of their methods with a test double (a stub, a mock, a spy) still calls that interface, since the layer gives the same names in the old language around the new code; private state is what the old code hides from its users (fields and functions marked private or internal, read around that mark). A suite is kept for the answers it checks: one that checks no answer of the code (it only times it, or prints what changes on every run, like a benchmark) is no measure to keep: `drop` it and say so.

For each suite, read its files, the code they call and the analyst's reason, then give a verdict:
- `keepable`: the suite drives the code through an interface a layer can carry (functions it calls by name from a header or a module, the module's public classes and types, also checked by type or replaced by a test double, a command line, files, a port), so it can run as it is against the new code. Name that `interface`. A reason like "the target cannot be called from the old language" or "the target's rules forbid foreign calls" is no reason not to keep it.
- `agree`: the suite cannot run against the new code: most of its tests read the old code's private state or functions the old build does not export (some such tests in a suite that mostly calls the interface make it `keepable`: they fail and are reported), it tests code that is dropped, it checks no answer of the code (a benchmark that only times it), or it needs what this machine and the repo cannot give (say which). A suite the run's spec says to translate or drop is `agree`.

Write `<ws>/.tak/analyze/suite_review.json`: `{"suites": [{"path", "verdict": "keepable" | "agree", "interface" (keepable), "reason"}]}`, one entry per suite above, its path as written above. Your `keepable` suites go back to the analyst once, with your words; the analyst decides.
Do not edit any other file.
Finish: `tak verify analyze suites --ws <ws>` must print "ok": true.

## Where things are
The kit (read only) is `<kit>`: every `tak/...` file this brief names is under it.


## Scratch folder

Put every file you make only to try something (a program that calls the old code to compare, a copy, a build, notes, command output) in `<ws>/.scratch/analyze.suites`. It is yours while you work; tak deletes it after you return with your unit passed. `tak verify` fails while a file you made is at the workspace root, in .tak/ or next to the workspace. Start a shell command that writes files with `cd <ws>/.scratch/analyze.suites || exit 1` (when a `cd` fails, the files land wherever the shell is). The files you own go where the brief says, not here.
