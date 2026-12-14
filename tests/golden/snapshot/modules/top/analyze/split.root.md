# Split round `root`: group its parts into modules
Workspace: `<ws>` (always pass `--ws <ws>` to tak)
Source repo (READ-ONLY): `<source>`
Target repo (write here): `<ws>/target`
Languages: c -> rust
The target's rules on clean code (none of its forbidden constructs, no foreign-function calls, the standard library only, and every ban of the kit's notes) are about the code translated to the target. The boundary layer (the files the boundary-designer names in `layer_files`, through which code still in the old language, a kept test suite or a caller, reaches the new code) may use what they forbid, in its own files only. None of these rules is a reason to give up a kept suite or a caller.

A `tak verify`, a build or a test run can take longer than one shell command may run (a corpus recorded on the old program, builds from a clean copy: 20 to 30 minutes). Run it with a timeout as long as your shell tool allows, or with that tool's own background mode, which tells you when it ends. A process you start with `&`, `nohup` or `setsid` can be stopped from outside without a trace: its log stays empty and no exit line is written. When you wait on such a log, check at each look that the process still runs (`kill -0 <pid>`); when it does not, start the check again, do not go on waiting.
When you run the old or the new program yourself to look at a case, give it a time limit (`timeout`) and cap what you read of its output (`| head -c 1000000`), into a file rather than a shell variable: a program under test can loop or print without end, and a few such runs at once fill the machine's memory.

The code to migrate is migrated module by module, called modules first; after each module, the whole repo is built again with that module's new code in place of the old one (a mixed build), and all its tests run. This round sees one block, `root`: 2 parts, 136 lines of code to migrate, over the module budget (125 lines). Group its parts into modules where the code is least tied together. A group still over the budget is split again in a later round (tak does that); you never see the whole repo.

## Rules
- A part is a folder (`dir/`), a folder's own files (`dir/(own files)`), or one file.
- A folder may be opened: list it in `open`, and its parts take its place in this round: its sub-folders with code and its own files, or, for a folder with no sub-folders, each of its files. Open a container folder (one that only holds independent things, like `ext/` or `plugins/`), or a folder whose files belong in different modules. Look first: `tak analyze links <dir> --ws <ws>` shows a folder's parts and their links, `tak analyze tree <dir> --ws <ws>` its tree.
- Every part (after opening) is in exactly one group. Small parts: merge them with the part they belong with, or keep them alone; your call (there is no minimum size). Parts with no links between them may go together; say why in the group's `unlinked`.
- No cycle between groups: parts that use each other go in one group, or one weak link waits to the end (`deferred`, with the reason). The deferred links of this round may carry at most 100 names in all (the names column below: functions, variables, types, macros the caller takes from the files of the called part it includes, or reaches through other files). Until the final wire, the moved code reaches each of them in the old code, so defer links that carry few names, not links with few include lines.
- The links below are a draft: tak read them in the include / import lines with regexes. It misses what they were not written for (a call through a table of function pointers, a name built by a macro, code in a language with no profile): a file of one group that uses a file of another goes in `links_added`, with the lines of the `from` file that show it (tak checks they are there). A link of the draft that is no use (a comment, an include the build never takes) goes in `links_dropped`, with why. The links as you leave them make the edges, the cycles and the order.
- The names are a draft: tak reads them with regexes (a word of the caller's code that the called part's interface files declare). A word can match without being a use of the called part's name: the caller's own local variable or function of that spelling, a field (`obj.init`), another library's name. Look at the links whose names look odd (common words like `get`, `init`, `next`; the column "declared elsewhere too": names other folders declare as well) and at the deferred ones: grep the word in the `from` group's code. A name the link does not carry goes in `not_carried`, with what the word is and the lines that show it; tak checks each line is a line of the `from` group's code holding it, and leaves the name out of the link (and of the deferred names). A C or C++ name the old build links comes back later anyway (its objects are read after this step).
- One group holding every part says the block cannot be split: give `over_budget_reason`.
- `order` (optional): your groups, called first; a group comes after every group it uses over a link that does not wait. Left out, tak orders them by the links.
- tak works out the names that cross each edge from the code (and the names you give on an added link).

## The parts and their links (from the include/import lines)

| part | files | lines | languages | sub-folders | links out of these parts | links in from outside |
|---|---|---|---|---|---|---|
| `src/cli/` | 1 | 14 | c 1 | no | 0 | 0 |
| `src/core/` | 6 | 122 | c 6 | no | 0 | 0 |

Links between the parts (include / import lines; `from` uses `to`; both ways are listed, so a pair in both directions is a cycle). Names: what the link carries, the names declared in the files of `to` that `from` includes and uses (functions and variables first): the cost of deferring it. A link "through" a file has no include line: `from` reaches the files of `to` through other files (the first one is named) and uses names only `to` declares; it ties the parts as any link does. Declared elsewhere too: names of the link that folders other than `to`'s declare as well (a common word, a platform stand-in): the first to look at when a name may not be a use of `to`'s code.

| from | to | lines | back (to → from) | names | some of them | declared elsewhere too |
|---|---|---|---|---|---|---|
| `src/cli/` | `src/core/` | 2 | 0 | 5 | `eval_node`, `node_free`, `parse_expr`, `EVAL_DIV_ZERO`, `Node` | 0 |

Cycles among the parts (each must end up inside one group, or be cut by a deferred link): none

## Answer

Write `<ws>/.tak/analyze/split/root.json`:

```json
{"open": ["<container folder>/"],
 "groups": [{"id": "core", "parts": ["main/", "lib/"], "purpose": "what it does",
             "reason": "why these parts go together", "confidence": "high|medium|low",
             "over_budget_reason": "only when one group holds every part",
             "unlinked": "only when its parts do not use each other: why together",
             "tests": ["only when tak cannot tell from the includes: test files or folders"]}],
 "deferred": [{"from": "<group id>", "to": "<group id>", "reason": "why it can wait", "confidence": "low"}],
 "not_carried": [{"from": "<group id>", "to": "<group id>", "name": "<a name of that link>",
                  "why": "what the word is in the from code and why it is not the to group's name",
                  "at": ["<file of the from group>:<line>"]}],
 "links_added": [{"from_file": "<a file of one group>", "to_file": "<a file of another>",
                  "at": ["<from_file>:<line>"], "why": "how it uses it, and why the draft missed it",
                  "names": ["<optional: the names it uses>"]}],
 "links_dropped": [{"from": "<group id>", "to": "<group id>", "why": "what the draft read, and why it is no use"}],
 "order": ["<group id, called first>", "..."]}
```

Ids: lower case letters, digits and `_`, new (not used by another round; one group holding every part may keep this block's id, `root`). Give every choice a reason and a confidence (low when you guess: a human checks those first).

The source repo is `<source>`: read it, never build, run or change it.
Finish: `tak verify split root --ws <ws>` must print "ok": true; fix what it lists.

## Where things are
The kit (read only) is `<kit>`: every `tak/...` file this brief names is under it.

## Hints
These are notes of the kit: rules its authors wrote by hand, and drafts its code computed on this repo. They save you a search in the usual cases, and they can be wrong or miss things. A note you set aside goes in `hints_ignored` of the result you hand in, under its id: the name in the note's heading, copied exactly and nothing more (e.g. `rules.files`); what you set aside goes in `part` and `why`. List only a note that is wrong for your work; a note that is right but does not bear on your work (it is about files or a step that are not yours) is not listed. `tak verify` never compares your answer with these notes. No note changes what the run's spec asks for (a signature it pins, a set of names it closes, a use it forbids): the spec is the user's word and wins. (all of them, in full: `<ws>/.tak/hints/analyze/split.root.json`)

### `split.order` (from tak/source/analyze/split.py backward_order)
The best order of the parts tak finds (called first), from the links above.
`src/core/` → `src/cli/`; with every part its own group, 0% of the link weight would point backwards (that much would have to be merged or deferred).


## Scratch folder

Put every file you make only to try something (a program that calls the old code to compare, a copy, a build, notes, command output) in `<ws>/.scratch/analyze.split.root`. It is yours while you work; tak deletes it after you return with your unit passed. `tak verify` fails while a file you made is at the workspace root, in .tak/ or next to the workspace. Start a shell command that writes files with `cd <ws>/.scratch/analyze.split.root || exit 1` (when a `cd` fails, the files land wherever the shell is). The files you own go where the brief says, not here.
