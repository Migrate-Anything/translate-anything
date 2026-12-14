"""Delivery: the target put back inside a copy of the source repo, as the run's delivery contract asks.

Many users want the new code in the old repo, not in a folder of its own: the old code gone, the repo's own build
still the one people call (it now builds the target), the same install tree as before. A run gives the contract
with `tak init --deliver contract.toml` (copied to .tak/rules/DELIVER.toml); a run without one skips the phase.

DELIVER.toml
  [deliver]
  place = "."                     where the target's files go, relative to the repo root
  delete = ["**/*.c"]             no file may match these once delivered (keep wins, see below)
  keep = ["include/api.h"]        stays byte for byte as in the source
  abi = false                     the old binary interface is not kept (default true): the target cannot be
                                  called the old way (C -> Java), so a kept header is a document, not an API to
                                  export, and the old libraries' names are not asked of the new build; the spec
                                  says what the new API is (tak/boundary/publicapi.py)
  ignore = ["build-*/"]           not source (build output): left out of the clean copies and of the export
  env = {K = "v"}                 added to the environment of every command
  timeout = 3600                  seconds, per command
  [[deliver.build]]               one per build configuration, each checked on its own
  name = "shared"
  commands = ["... --prefix={prefix}", "..."]   build and install; {prefix} (and $TAK_PREFIX) is a fresh install dir.
                                  Optional: with none, the source's recipe-writer gives
                                  them (`deliver` of .tak/recipes/source.json: {"<build>": [commands]}), and the
                                  delivered repo is built with the same, or the deliverer's (build.json below)
  checks = ["test -x {prefix}/bin/tool"]         more commands, run after the install, that must exit 0
  source = false                  the source has no such build (the target's build is new: npm -> make, autotools
                                  -> cmake): the commands do not run on the source, and the install tree to make is
  install = {"bin/tool" = "exec", "share/doc/tool/README" = "file", "lib/x.so" = "link:x.so.1"}   this one
A pattern with no `/` matches a file or folder name at any depth (as in .gitignore); one with a `/` matches the
path from the repo root, or a folder above it; `**` spans folders.
A file both lists match is kept, with one exception: a `keep` entry with no `/` does not reach into a folder
`delete` removes as a whole (`x`, `x/*` and `x/**` all remove the folder x). With `delete = ["third_party/**"]` and
`keep = ["LICENSE"]` the root's LICENSE stays and third_party/json/LICENSE goes; `keep = ["third_party/json/LICENSE"]`
keeps that one, and `**/LICENSE` keeps them at every depth (tak/run/delivercontract.py `_judge`). `tak init`
refuses a `keep` entry that keeps no file, and says which files a `keep` name matched and the contract deletes.

.tak/deliver/
  baseline/<build>.json  tak: the source's own build, run with the same commands: {ok, errors, tree, exports,
                         needs, imports, loads, texts, unstable, contract}; tree: install path -> "file" | "exec" |
                         "link:<target>"; exports: shared library -> the names it exports (made before the plan:
                         tak/boundary/publicapi.py); needs: shared library -> the libraries it needs at run time;
                         imports: shared library -> the names it takes from them; loads: shared library -> "" (a
                         program loads it) or the loader's error; texts: installed text file -> sha256 of its
                         content as compared (install_texts); unstable: the text files a second build of the source,
                         from another folder, installs with other content (not judged); findings: "<build
                         system>/<check>" -> the lines that check of a build system's profile prints on the build's
                         folders (build_findings); systems: build system -> the folders of the build's copy
                         that are its build folders (the brief gives each one's rules)
  baseline/<build>.texts/  tak: each installed text file of the source's build, as compared
  placed.json            tak: {start, place, files: {delivered path: target path}, replaced, skipped, measure:
                         {delivered path: what measure}, unheld: [delivered path]}; measure: the target's files there
                         only for the kit's measures (a difftest driver, an acceptance snippet: measure_files), left
                         out; the deliverer may put one back, with its reason in deliver_notes.json under its
                         delivered path; unheld: the placed files that are on no book of tak's (tak/testing/target/tfiles.py
                         `unheld`: no unit owns them, no measure, test or docs step lists them). They are placed as
                         every file is: some are real, some are what a command an agent ran in the target left
                         behind, and the deliverer's brief asks it to delete those (tak/phases/finish/brief_deliver.py; `unheld`
                         here says what it deleted, for REPORT.md and one line of the warnings); own_tests:
                         {delivered path: tests}, only when there are some: the placed files that hold tests units
                         wrote for their own code (tak/testing/translated/owntests.py: tests of the delivered round
                         in a file no test unit registered). Placed as every file is, and off `unheld`; the
                         deliverer deletes the ones that hold nothing but such tests (the check lets these be gone)
  overridden.json        tak, when the contract is copied in, only when there are some: {files: [[file, the `keep`
                         name that matches it, the `delete` pattern that removes a folder above it]]}: the
                         source's files the contract deletes although a `keep` name matches them (said by
                         `tak init` and in REPORT.md)
  build.json             the deliverer: {"builds": {"<build>": {"commands"?: [...], "why"?: "...", "checks"?: [...]}}}
                         commands: how the delivered repo builds and installs when the contract gives none (a build
                         the source lacks), or other than the source's (with why: advice, deliver.commands_changed);
                         checks: its own checks of the build system it changed (a parallel build, a second build),
                         run after the install in the delivered build's copy and in the source's: one that passes
                         on the source and fails delivered fails the check (deliver.checks)
  work/, prefix/, logs/  tak: the clean copies the builds run in, their install dirs, the commands' output
  overlay/               tak, when the fix loop runs again for a failure the deliverer said is the code's
                         (place.py save_overlay): overlay.json {files, deleted, sha}: the files of the delivered
                         repo the deliverer wrote or changed that are not the target's code, the ones it deleted,
                         and each kept file's hash as it left it; files/<delivered path>: those files. Every round
                         of that loop and the next delivered repo get what files/ holds then, and the deletes
                         again. files/ is the one folder here an agent may write (tak/core/owned.py): the agent of
                         that loop, when its change of the code needs it; the report names what it changed
                         (overlay_changed)
.tak/deliver_notes.json  the deliverer: {"<name>": "<why>"}, a name the delivered library takes from another
                         library that the source's does not, nor the target's runtime, and the translated code needs;
                         or {"<install path>": "<why>"}, an installed text file whose content rightly differs, or
                         an install path the source's build has not, or has of another kind, or that is rightly gone;
                         or {"<system>/<check>": "<why>"}, a finding of a build system card's check (advice);
                         or {"<delivered path>": "<why>"}, a measure file (placed.json) that ships after all
The build system cards (profiles/builds/) are hints: the brief gives their rules, and what their checks find that
the source's build does not is advice (deliver.findings). A build no card knows is checked by its commands and the
deliverer's checks; with no check of its build system at all, a line of the warnings says so.
<out>/delivered/         the delivered repo; the `deliverer` agent writes here (unit `deliver`), tak does the git
"""

# callers reach each part through the package: deliver.check.verify(ws)
from tak.testing.deliver import (  # noqa: F401
    check,
    commands,
    install,
    libraries,
    place,
    report,
    rounds,
)
