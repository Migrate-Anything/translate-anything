"""Analyze: the first phase. What each part of the source repo is, and how its tests are handled.

tak gathers cheap facts (no agent); one `source-analyst` agent (unit `analyze`) gives every tracked file a role
and every test suite a strategy; tak checks the answer; a human reviews it in the session (or `--yolo` takes it).

.tak/analyze/
  facts.json     tak (job `tak analyze facts`): files, lines and languages per directory (binary files: one
                 `(binary)` row), build files, test-looking paths, cross-directory references, generated / vendored
                 hints (folder names, .gitattributes, folders with their own licence: license_dirs, paths a licence
                 or third-party file names: named_third_party), the git submodules (`submodules`, when it has any:
                 dependencies checked out in the repo, whose files are no files of the repo)
  TREE.md        tak: one line per directory (files, KB, lines, languages), the analyst's overview
  roles.json     agent: {"entries": [{"path": "src/" | "src/a.c", "role": ROLES, "action": "keep|rewrite" (role
                 `target` only), "lang"? (its language, where the ending's is wrong or none), "reason": "...",
                 "confidence": "high|medium|low"}], "langs"?: {"<path>" | "<.ending>": "<language>"}}
                 An entry is a file or a directory (ends with /); the most specific entry wins. Each code file's
                 language: langs.py
  tests.json     agent: {"suites": [{"path", "lang", "drives": "cli|abi|api|internal|...", "strategy": STRATEGIES,
                 "runner": ["sh", "cc"] (keep / both: the commands that run it), "build"? (keep / both: a build
                 the suite needs of its own), "in_code"? (code files and folders, role `migrate`, whose tests are
                 written in the code file itself: a Zig `test` block, a Rust `#[cfg(test)]` module, a doctest;
                 translate or drop only), "reason", "confidence"}]}; every `test` file is in exactly one suite
                 (keep / both suites: see tak/testing/kept.py). Kept suites of one strategy, lang, drives, runner and build
                 are one suite (tak joins them when the answer passes: "path" their lowest common folder, "paths"
                 the members; one build and one harness, not one per test folder);
                 "options": [{"name", "file", "default", "varied_by": [test or build files], "reason"}]: settings
                 of the code chosen when it is built (C's -D macros, build tags) that the tests build with more
                 than one value; the target makes each a runtime setting (tak/units/plan.py option_items)
  libraries.json agent: {"libraries": [{"name": "zlib", "evidence": "src/io.c: #include "zlib.h""}]}: the external
                 libraries the source code uses (not the standard library, not the project's own code); the
                 evidence starts with a source file (and `:<line>`), then `:` and the words of the line that
                 uses the library, which tak finds in that file (tak/core/evidence.py text_problem). "vendored":
                 "<path>" (a copy in the repo, role `vendored`): a package replaces that copy (no native group)
  links.json     tak (job `tak analyze scan-links`, only for a repo over `analyze.module_budget` lines): the
                 include/import lines between the folders of the code to migrate, at full depth, the `migrate`
                 lines of each folder, and the files each test (to translate, or of a kept suite in a language
                 the run reads) includes and the names of code to migrate it uses ("test_names")
  names.json     tak (same job, same freshness key): {"files": {file: {name: "symbol" | "type"}} (the names each
                 interface file declares, by its language's parser, tak/core/syntax.py), "dirs": {dir: {"uses":
                 the names declared somewhere in the repo that its code uses, "includes": the files of other folders
                 it includes}}, "raw_langs": languages with no parser (every word of their interface files
                 counts), "system": {lang: {"names": how many the platform declares (system_names), "dropped":
                 {name: the first repo file that declares it again}, "error"?}}, "read_as"?: {file: the language
                 a file of a shared ending (`.h`) is read in, when only another one's files include it}}: the
                 names a link carries (no linker fact: tak/boundary/linkage.py names_of reads those), the
                 cost of deferring it (crossing)
  split/<block>.json   agent (unit `split.<block>`, one per block over the budget, top-down): the block's parts
                 (sub-folders, `<dir>/(own files)`; a folder is the smallest piece) grouped into modules:
                 {"open", "groups": [{"id", "parts", "purpose", "reason", "confidence", ...}], "deferred", ...};
                 a group still over the budget is the next round's block (see walk)
  split.json     tak: the final modules as folders (parts), the rounds' blocks, the re-splits
  modules.json   tak: {"modules": [{"id", "paths" (files), "tests", "langs", "loc", "parts", "purpose", ...}],
                 "edges": [{"from" (caller), "to", "surface": [{"name", "file", "kind"?}], "deferred"?, ...}],
                 "order": [called modules first]}; one module `root` when the repo is not split. The surface is
                 the names the called module's interface files declare that the caller uses (the profile's
                 the parser's @decl names); a long one is in surfaces/<from>__<to>.json
  test_owners.json  tak (with modules.json): every test file's module, from a fact (a code file, the split
                 round's choice) or the test-placer's answer (unit `place.<n>`, place/answers.json) from the facts
                 tak laid out: see owners.py
  (imports.py, no file: what each include / import line names, read the same way for facts, links and the
                 dependency scan: own, missing, std, guess or outside)
  ANALYSIS.md    tak: for humans; low-confidence choices first, every table at most analyze.md_rows rows
"""

# callers reach each part through the package: analyze.base.files_with(ws), linkage.surface(ws, e) (tak/boundary/linkage.py)
from tak.source.analyze import (  # noqa: F401
    base,
    check,
    facts,
    imports,
    keptbook,
    langs,
    links,
    names,
    oldbuild,
    owners,
    resplit,
    split,
    split_finish,
    suitereview,
)
