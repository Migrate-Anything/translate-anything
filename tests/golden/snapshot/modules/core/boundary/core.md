# How the code still in fake reaches module `core` once it is in rust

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

Only part of the repo moves to rust; what stays in fake still calls the code that moves. Before the plan, you decide, for each caller below, how it reaches the new code. The planner then puts the layer you describe in a unit, the implementers write it, and the mixed build (the old build with the new code in place of the old) runs the repo's own tests through it: their cases must pass as they did on the old code. That run is the measure of your choice, not this answer.

## The callers

- `cli`: module `cli`, still in the old language until it is migrated later

Read each caller's code in the source repo: what it calls, how it is built and run. Group callers that reach the new code the same way.

## What to decide

- `way`: how the group reaches the new code. Examples: the target exports the same C functions (`c-abi`: a C test suite links them as before), cgo `//export`, a C++ bridge, JNI, a Python extension module (PyO3), the callers run a program of the target and talk to it on stdin and stdout (`subprocess`, below). Pick what the target can really build on this machine and what keeps the callers unchanged.
- `migrate_callers`: no layer; the callers should move to rust too (a small test suite cheaper to translate than to bridge). A kept test suite moved this way no longer runs as it is: the run loses its strongest measure (the old code's own answers), so pick it for one only when most of its tests cannot run through any layer; some tests reading private state fail through the layer and are reported, they are no reason to move the whole suite. In a repo split into modules the module order already places the other parts: this is taken as `none`.
- `none`: these callers need no layer (they run the program the target build makes anyway, not its functions; they only include a header of constants), with `why`. Never because no layer seems possible: the program way below always is.
- `layer_files`: the layer's files in the target repo; ROOT's plan gives them to a unit, and they are the only place the target's forbidden patterns are allowed for the layer.
- `needs`: packages the layer needs (ROOT's plan lists them in its extra_packages).
- `notes`: how the layer works and how the old build uses it, in plain words: the planner, the implementers and the mixed build's agent read them.
- `build_cmd`, `artifact`, `link_flags`: how the layer is built, when it is built into a file the callers load, link or run (a library, a module, a program): the command, run in the target repo; the file, under the target's build folder `$TAK_TARGET_DIR`; what a link line adds. The mixed build, the kept suites' build and the export checks use these words. Their commands get `$TAK_TARGET`: the target repo (the new code and the layer's own files, as written there); `$TAK_TARGET_DIR`: the folder the target's build writes into (a built library or program, never a file someone wrote); a kept suite's command also gets `$TAK_SUITE_DIR`, the suite's own folder.

## When no way of the callers' language fits: run a program of the target

This way works for every pair of languages, with no card and no package: use it when nothing above fits, rather than
giving up the callers. The layer is two parts, both in `layer_files`:

1. A small program in the target language, built by the target build (`build_cmd`, `artifact`: its path under
   `$TAK_TARGET_DIR`, which every kept suite and mixed build command gets; a kept suite's command also gets its
   suite's folder as `$TAK_SUITE_DIR`). It reads one JSON object per line on
   stdin, `{"call": "<the old name>", "args": [...]}`, calls the new code, and writes one JSON object per line on
   stdout: `{"ok": <the result>}`, or `{"error": {"kind": "<the error's kind, as the old code named it>",
   "message": "<its text>"}}`. It runs until stdin ends, so the callers start it once, not once a call.
2. A thin shim in the callers' language that keeps the old names and signatures: each call writes one request line
   to the program and reads one reply, turns `ok` into the old return value and `error` into the old exception or
   error code.

The shim only converts and forwards; the work is the new code's. Values JSON cannot carry (a callback, a pointer the
caller keeps, a handle) need their own convention in your notes (e.g. a handle id the program keeps in a table).
"No layer can be built for this pair" is never a reason for `none` or `migrate_callers`.

## What to write

`<ws>/.tak/boundary/core.json` (JSON):

```json
{"groups": [
  {"callers": ["<a caller's name, as listed below>", "..."],
   "way": "<how they reach the new code: c-abi, cgo-export, pyo3, jni, subprocess, ... | migrate_callers | none>",
   "why": "<only for none: why no layer is needed>",
   "layer_files": ["<a file of the layer, path in the target repo>"],
   "needs": ["<a package the layer needs, e.g. pyo3>"],
   "notes": "<how the layer works, for the planner and the implementers>",
   "build_cmd": "<the command, run in the target repo, that builds what the callers load, link or run>",
   "artifact": "<that file, relative to the target's build folder $TAK_TARGET_DIR; {package}: the package's name>",
   "link_flags": "<what a link line of the callers adds besides it, e.g. -lpthread>"}
]}
```

Every caller above is in exactly one group, by its name as written above.

Finish: `tak verify boundary --ws <ws>` must print "ok": true. You write only the answer file: never change the target or the source.

Your last answer: `[{"callers": ["cli"], "way": "c-abi", "notes": "core exports its C functions; cli links them"}]`

## Where things are
The kit (read only) is `<kit>`: every `tak/...` file this brief names is under it.

## Words
Words of the kit this brief uses:
- **way**: how code still in the old language (a kept test suite, a module not yet rewritten) calls the new code, by a short name (`c-abi`, `binding`, ...); the boundary-designer chooses it.
- **card**: a file of the kit's profiles that describes one thing the kit knows how to do (a way, a build system, a tool that makes code, what a language does). A person wrote it, so what it says is a hint.
- **face**: the part of a language's profile that says how that language serves one way: what it builds and how (`[[target.out_faces]]` of a target.toml, `[[source.in_faces]]` of a lang.toml).

## Hints
These are notes of the kit: rules its authors wrote by hand, and drafts its code computed on this repo. They save you a search in the usual cases, and they can be wrong or miss things. A note you set aside goes in `hints_ignored` of the result you hand in, under its id: the name in the note's heading, copied exactly and nothing more (e.g. `rules.files`); what you set aside goes in `part` and `why`. List only a note that is wrong for your work; a note that is right but does not bear on your work (it is about files or a step that are not yours) is not listed. `tak verify` never compares your answer with these notes. No note changes what the run's spec asks for (a signature it pins, a set of names it closes, a use it forbids): the spec is the user's word and wins. (all of them, in full: `<ws>/.tak/modules/core/hints/boundary/core.json`)

### `boundary.draft` (from tak/boundary/callers.py callers, tak/boundary/linkage.py edge_kind)
For each caller: the kind of the kit's cards that the draft gives it (the narrowest card whose callers' languages and linkages fit), the linkage of the names it uses (`c`: a C symbol; `cpp`: a mangled C++ name), and the names, read from the code's graph, the old build's objects and the public API. The names can miss some (a macro, a table the build writes) or hold a few too many.
```json
{
 "cli": {
  "kind": [
   "c-abi"
  ],
  "linkages": [],
  "names": [
   "eval_node",
   "node_free",
   "parse_expr",
   "EVAL_DIV_ZERO",
   "Node"
  ]
 }
}
```

### `boundary.cards` (from profiles/boundaries/*/boundary.toml, the target's out face of the way)
The ways the kit has checks for. Naming one as your `way` gives the planner and the implementers its rules and the mixed build its checks (export lists, struct layouts), as advice. A way of your own is as good: your notes are then all they have.
```json
[
 {
  "way": "c-abi",
  "summary": "callers link C symbols",
  "callers_in": [
   "c"
  ],
  "carries": "any",
  "builds_for_this_target": true,
  "rules": "<ws>/.tak/rules/profiles/boundaries/c-abi/RULES.md",
  "mixed_build": "<ws>/.tak/rules/profiles/boundaries/c-abi/hybrid.md",
  "packages": [
   "libc"
  ],
  "with_no_package": "fake: core::ffi, malloc declared by hand"
 }
]
```


## Scratch folder

Put every file you make only to try something (a program that calls the old code to compare, a copy, a build, notes, command output) in `<ws>/.scratch/core.boundary.core`. It is yours while you work; tak deletes it after you return with your unit passed. `tak verify` fails while a file you made is at the workspace root, in .tak/ or next to the workspace. Start a shell command that writes files with `cd <ws>/.scratch/core.boundary.core || exit 1` (when a `cd` fails, the files land wherever the shell is). The files you own go where the brief says, not here.
