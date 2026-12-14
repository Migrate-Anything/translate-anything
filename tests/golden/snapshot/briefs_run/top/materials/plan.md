# Non-code files: what happens to each one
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

The code is migrated. The source also has 1 files that are not code, not tests and not
vendored (README, docs, guides, licence, images, web pages, config...). They are listed in
`<ws>/.tak/materials/inventory.json`. Give every one a verdict in `<ws>/.tak/materials/plan.json`
(its format: `tak schema materials`). One entry may cover a directory (path ends with /);
the most specific entry wins.

| verdict | when |
|---|---|
| `copy` | the file does not depend on the source language or its tools (licence, security policy, images) |
| `rewrite` | people read it, and it talks about the source language, its tools, install steps, commands, flags,
  file paths or code (README, guides, changelog, web page, dev hooks, editor or agent config) |
| `regenerate` | a tool made it (generated docs, built sites, lock files); give `made_by` and `how` the user
  can make it again with the target. tak does not run it; the report tells the user |
| `drop` | junk (OS files, caches), or replaced by the target's own files (a package list the target manifest
  replaces; package metadata goes to the manifest in another unit) |
| `by_code` | the code phases already put it in the target (give that `target`) |

Open a file when its name does not tell you. Keep the source layout unless the target's conventions need
another place. A file the code owns in the target cannot be a copy or rewrite target.

Then split the `rewrite` files into groups, one writer agent each, in `"groups"`: `[{"id": "guide",
"files": ["docs/guide/", "README.md"]}]` (a file, or a directory ending with / for every rewrite file
in it; every rewrite file in exactly one group; an id of letters, digits, - and _). Put together what a
writer should see at once (a guide and the pages it links), and keep a group under about 120000 characters
of source so one agent can hold it. With no groups, tak uses its draft (in the hints).

| directory | files | size | kinds |
|---|---|---|---|
| ./ | 1 | 0 KB | Makefile |

Non-code files already in the target (3): .gitignore, Cargo.toml, calc/Cargo.toml

The source repo is `<source>`: read it, never change it.
Finish: `tak verify materials plan --ws <ws>` must print "ok": true.

## Where things are
The kit (read only) is `<kit>`: every `tak/...` file this brief names is under it.

## Hints
These are notes of the kit: rules its authors wrote by hand, and drafts its code computed on this repo. They save you a search in the usual cases, and they can be wrong or miss things. A note you set aside goes in `hints_ignored` of the result you hand in, under its id: the name in the note's heading, copied exactly and nothing more (e.g. `rules.files`); what you set aside goes in `part` and `why`. List only a note that is wrong for your work; a note that is right but does not bear on your work (it is about files or a step that are not yours) is not listed. `tak verify` never compares your answer with these notes. No note changes what the run's spec asks for (a signature it pins, a set of names it closes, a use it forbids): the spec is the user's word and wins. (all of them, in full: `<ws>/.tak/hints/materials/plan.json`)

### `materials.groups` (from tak/source/materials.py draft_groups)
the groups tak uses when the plan gives none
the README alone; the other rewrite files by their directory, a directory cut in parts of up to 120000 characters of source


## Scratch folder

Put every file you make only to try something (a program that calls the old code to compare, a copy, a build, notes, command output) in `<ws>/.scratch/materials.plan`. It is yours while you work; tak deletes it after you return with your unit passed. `tak verify` fails while a file you made is at the workspace root, in .tak/ or next to the workspace. Start a shell command that writes files with `cd <ws>/.scratch/materials.plan || exit 1` (when a `cd` fails, the files land wherever the shell is). The files you own go where the brief says, not here.
