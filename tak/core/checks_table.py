"""The table of `tak verify`'s named checks: each one's name, phase, layer and what it checks. The layers and the
rules that read them are tak/core/checks.py."""

from __future__ import annotations

from dataclasses import dataclass

LAYERS = ("protocol", "outcome", "lint")


@dataclass(frozen=True)
class Check:
    id: str
    phase: str
    layer: str
    what: str                   # what it checks and why it exists


CHECKS = {c.id: c for c in [
    Check("recipe.shape", "analyze", "protocol",
          "A recipe of commands (tak/run/recipe.py) has what every measure of the run reads: the target's build, test "
          "and run_program commands, a test reader, its file endings; the source's run_program; each side's sample "
          "program and, on the target, its sample tests (one passing, one failing) and a build error."),
    Check("recipe.placeholder", "analyze", "protocol",
          "Each command of a recipe uses only the placeholders tak fills in it (recipe.PLACES): one it does not fill "
          "stays in the command as text, and the command fails or runs on the wrong folder."),
    Check("recipe.reader", "analyze", "protocol",
          "A reader a recipe names is one tak has for that kind and side (tak/testing/readers.py), or the recipe's own "
          "command: a name tak does not have reads nothing."),
    Check("recipe.build_ok", "analyze", "outcome",
          "The target recipe's build command passes on the recipe's sample program, run by tak."),
    Check("recipe.build_bad", "analyze", "outcome",
          "The target recipe's build command fails once the sample holds a build error: a build that does nothing, "
          "or always exits 0, would pass every unit's broken code."),
    Check("recipe.tests_read", "analyze", "outcome",
          "The test command, read by the recipe's test reader, gives every sample test with the status the recipe "
          "says, a failing one too (the stand-in of the test command: a command that runs no test, or a reader "
          "that reads none, would make every round green); on the source, the test command reads tests of the old "
          "code."),
    Check("recipe.run_one", "analyze", "outcome",
          "The recipe's run_one runs the failing sample test alone: a fixer's check runs only the tests it fixes."),
    Check("recipe.list_tests", "analyze", "outcome",
          "The recipe's list command (a command reader) lists every sample test."),
    Check("recipe.list_names", "analyze", "outcome",
          "The recipe's list command (a command reader) and its test command give each sample test the same "
          "(path, name): a unit's own test is found by the pair the list gives, in the round's results."),
    Check("recipe.list_beside", "analyze", "protocol",
          "A list command that names $TAK_SLOT tells tak that calls of it may run at once (tak then runs the test "
          "translators' lists side by side). On the sample, a call given a slot lists what the command lists alone, "
          "and makes, changes or removes only files named with its slot, also when the program does not build: a "
          "call that built or wiped what another reads would give that agent an error of someone else's call."),
    Check("recipe.packages", "analyze", "outcome",
          "The recipe's `packages` command reads on the sample: it does not list the package of `sample.package`, "
          "and lists it once `sample.package.text` is put in (a command that lists nothing is seen here)."),
    Check("recipe.program", "analyze", "outcome",
          "The recipe's run_program runs the sample program in a case folder of its own and it prints what the "
          "recipe says (twice the same on the source: an answer recorded from the old code must be stable)."),
    Check("recipe.tools", "analyze", "outcome",
          "Each program a recipe's `tools` names is on this machine (on PATH, or installed for this run): once the "
          "recipe is frozen these names are what `tak doctor` lists, what a yolo run installs and what stops a run "
          "when missing; tak never reads a command's words for a program."),
    Check("recipe.setup", "analyze", "outcome",
          "The source recipe's setup installs the source's packages (it exits 0)."),
    Check("recipe.install", "analyze", "outcome",
          "The source recipe's commands of a delivery build the contract gives none of (`deliver`) build a clean "
          "copy of the source and install something: the delivered repo is compared with that install."),
    Check("recipe.count", "analyze", "lint",
          "The source's list command counts about as many cases as its test command runs. A runner may list cases "
          "it skips here, or a case a parameter makes many of."),
    Check("env.shape", "env", "protocol",
          "An env-installer's answer (tak/phases/analyze/envcheck.py) reads, and every tool of its unit has an entry: what was "
          "run to install it, where from, the folders it puts on PATH."),
    Check("env.no_sudo", "env", "protocol",
          "No install command uses sudo: a yolo run installs tools as the user, in env.prefix."),
    Check("env.paths", "env", "protocol",
          "Every folder an install puts on PATH is under env.prefix or env.work_dir, the two folders the user gave the "
          "run's tools."),
    Check("env.tool_runs", "env", "outcome",
          "With the run's book of tools and this answer applied, the tool is on PATH and its check command (the "
          "agent's, else `<tool> --version`) exits 0: the tool really runs on this machine."),
    Check("bridge.example", "analyze", "outcome",
          "A bridge's runnable example (examples.toml): the program in the source language and the one in "
          "the target language print the same stdout and exit with the same code, so a rule of the bridge that says "
          "'write this to get that' is true. Both outputs are measured by running the two programs."),
    Check("tests.map_refused", "tests", "protocol",
          "A `none` case of the map the test-judge refused (it does apply to the target) has its tests now: the "
          "judge's verdict goes back to the unit's translator once, who writes them (a failing test is a right "
          "answer) or answers it another way."),
    Check("tests.map_name", "tests", "lint",
          "On a target whose recipe lists no tests: each target name of a map is in the unit's files, outside "
          "comments. A name in the text is no proof of a test, and a test a macro or a table names is missed: "
          "advice; the test rounds run what is there."),
    Check("tests.probe_tests", "tests", "outcome",
          "The runner sees at least one test in the file of a probe unit (a facade's recorded probes, no source "
          "file): the probes are translated into tests, not into nothing."),
    Check("tests.support_has_tests", "tests", "lint",
          "A support unit (a file the analysis says holds no test of its own: data, helpers, setup) must translate "
          "into files with no test (no test marker; on a target whose runner lists its tests, none it lists), so no "
          "test is made up. It trusts the analysis's word that the source "
          "file has no test case of its own."),
    Check("tests.map_source", "tests", "protocol",
          "Every source case of a test unit's map is cited as <file>:<line> of the unit's own source file, with its "
          "name on that line, once."),
    Check("tests.map_draft", "tests", "lint",
          "Every case of the draft that no runner of the source lists (the test cases the source language's "
          "parser finds, a hint) is in the map (its target tests, or a none with a reason). The draft can be "
          "wrong both ways: the translator's reading of the file stands."),
    Check("tests.map_runner", "tests", "outcome",
          "Every test case the source's runner lists in the unit's test files (its own listing of the old code's "
          "tests) is in the map: its target tests, or a none with a reason the test-judge reads. A count by the "
          "runner, not by a rule, so a test is not lost unseen."),
    Check("tests.map_form", "tests", "lint",
          "A `none` of the map is one of the kinds the kit knows (na, not_a_test) and its reason is WHY_MIN "
          "characters or more. The judge reads any kind and any reason: this is advice on the wording."),
    Check("tests.list_shape", "tests", "protocol",
          "The list of the source test files (`tak tests rule`) reads: each entry a path, a kind (tests, support, skip), "
          "a reason for support and skip, `used_by` a list of files. The inventory of test units is built from it."),
    Check("tests.list_files", "tests", "protocol",
          "The list has every test file to translate (the analysis's `test` files of translated suites) once, and no "
          "other file; a support file's `used_by` names `tests` files of the list. Real names counted, so no test "
          "file is lost and no unit points at nothing."),
    Check("tests.list_runner", "tests", "outcome",
          "A file in which the source's runner lists test cases (its own listing of the old code's tests) is a "
          "`tests` file of the list, not a helper or a file left out."),
    Check("tests.list_draft", "tests", "lint",
          "The list follows the draft: a file the parser finds test cases in is a `tests` file, and a "
          "file the analysis calls a support file is not. The parser takes helpers for tests, and the analysis reads "
          "folders, not files: the lister's word stands."),
    Check("tests.map_unknown_target", "tests", "outcome",
          "Every target test a unit's map names is a test the target's runner lists in the unit's files (test_list): "
          "a name in a comment, a string or a helper is no test."),
    Check("tests.map_extra", "tests", "outcome",
          "Every test the target's runner lists in a unit's files is in its map, under the source case it "
          "translates: no test the source does not have."),
    Check("kept.unanswered", "tests", "protocol",
          "Every case of a kept suite (the source's own tests, run as they are) that fails, is flaky, did not run "
          "or was skipped by its runner on the source is made to pass or answered in the config's cannot_run: no case is left out unseen."),
    Check("kept.cannot_run", "tests", "protocol",
          "An entry of a kept suite's cannot_run has a kind (fails_on_source, needs, changes_each_run), a reason and "
          "a citation of the log of one of its cases on the source; it names only cases of the suite, each once."),
    Check("kept.can_run", "tests", "outcome",
          "A case that passed twice on the source can run here, so it is kept: only a case that cannot run at all "
          "may be left out, never a hard one."),
    Check("kept.sign", "tests", "outcome",
          "The sign of a cannot_run entry (the words its cases printed) is in the saved output of every case of it "
          "on the source."),
    Check("kept.skip", "tests", "lint",
          "A line that looks like a skipped test (it holds a skip word of the source profile) and is printed by "
          "many cases that passed on the source is either matched by the config's `skipped` regex (those cases are "
          "then left out: a skipped test is no pass) or answered in `not_a_skip` with a citation of the source "
          "that shows the line is not a skip."),
    Check("kept.not_a_skip", "tests", "protocol",
          "An entry of a kept suite's not_a_skip has a line, citations of the source that are there and a reason."),
    Check("kept.files", "tests", "protocol",
          "The files of a kept-suite case are files of the source (the test files it runs)."),
    Check("diff.unanswered", "tests", "protocol",
          "Every difftest case that is flaky or did not run on the source (both runs at `verify harness`) is made "
          "to pass or answered in the config's cannot_run: no case is left out of the rounds unseen."),
    Check("diff.cannot_run", "tests", "protocol",
          "An entry of the difftest config's cannot_run has a kind, a reason and a citation of the log of one of its "
          "cases on the source; it names only difftest cases, each once."),
    Check("diff.can_run", "tests", "outcome",
          "A difftest case that gave the same answer twice on the source can run here, so it is kept."),
    Check("diff.sign", "tests", "outcome",
          "The sign of a difftest cannot_run entry is in the saved output of every case of it on the source."),
    Check("diff.copy_gone", "tests", "protocol",
          "The harness's programs stay in tak's copy of the old code while the check runs them: a program gone from a "
          "copy just built, twice in one check, leaves the cases with no answer to read."),
    Check("acc.unanswered", "tests", "protocol",
          "Every acceptance case that failed (exit not 0 with no expect_error), was flaky or did not run on the "
          "source is fixed by the unit that wrote it, or answered (expect_error, cannot_run): no case is left out "
          "unseen, and no error is recorded as the right answer unseen."),
    Check("acc.cannot_run", "tests", "protocol",
          "An acceptance case's cannot_run has a kind, a reason and a citation of the case's log on the source."),
    Check("acc.can_run", "tests", "outcome",
          "An acceptance case that passed twice on the source can run here, so it is kept."),
    Check("acc.sign", "tests", "outcome",
          "The sign of an acceptance case's cannot_run is in the case's saved output on the source."),
    Check("acc.expect_error", "tests", "outcome",
          "An acceptance case that declares expect_error ends with an exit code other than 0 on the source, its sign "
          "is in the output of both runs, and it is not the source profile's setup_error (a module that did not "
          "load is the env's error, not the program's)."),
    Check("kept.normalize", "tests", "outcome",
          "The normalize rules of a kept-suite case do not erase the source's output (after them it is not the same as "
          "an empty output, or as the same output with every letter and digit changed): a check any program passes "
          "is weak."),
    Check("diff.normalize", "tests", "outcome",
          "The normalize rules of a difftest case or corpus entry do not erase the source's output (after them it is "
          "not the same as an empty output, or as the same output with every letter and digit changed)."),
    Check("acc.module_name", "tests", "lint",
          "The API modules a library's cases aim at are modules the plan's units translate (a node an implementation "
          "unit holds). The acc.features agent may name any module of the source tree: this is the plan's draft."),
    # Advice, not an error: it was born from one run (an export layer that looked C's pointers up per thread); a
    # case the agent judges does not apply passes with this advice in the receipt.
    Check("acc.threads", "tests", "lint",
          "Where the old API is kept through an export layer whose boundary can start a thread, each acc.api unit has "
          "a case that makes an object in one thread and uses and frees it in another (a source snippet that starts "
          "a thread), or the reason it has none in its notes file."),
    Check("acc.api_cover", "tests", "protocol",
          "Every API module of an acc.api unit's batch has a case aimed at it, or a reason in its notes file: no "
          "module is left out unseen (the batch is the agent's api_groups, else the draft's)."),
    Check("acc.normalize", "tests", "outcome",
          "The normalize rules of an acceptance case (any kind, any judge) do not erase the source's output (after "
          "them it is not the same as an empty output, or as the same output with every letter and digit changed)."),
    Check("acc.from", "tests", "protocol",
          "Each case of a downstream repo's unit cites where that repo uses the library (`from`: <file>:<line> of its "
          "clone), and the line holds the package's name or a name of the module the case covers."),
    Check("hybrid.kept_tests", "integrate", "protocol",
          "Every test file of a kept suite that is in the module is run by a case of the mixed build (in its "
          "\"files\"), or \"left_out\" says why the mixed build does not run it (the file, or its whole suite). On "
          "the hybrid-builder's last try what is left is a warning."),
    Check("hybrid.old_code", "integrate", "protocol",
          "The mixed tree no longer holds the module's old code (a mixed build that still compiles it checks nothing), "
          "but the files integrate.json's \"kept_old\" names with a reason (and, for a way that is one of the kit's "
          "cards, the files its keep_globs match). On the last try what is left is a warning."),
    Check("hybrid.checks", "integrate", "outcome",
          "Each of integrate.json's \"checks\" (the agent's own tries of the layer) exits 0 when tak runs it in the "
          "built copy of the mixed tree. On the last try a failing one is a warning."),
    Check("hybrid.facade", "integrate", "lint",
          "Each facade header the binding card asks for is in the target repo."),
    Check("hybrid.exports", "integrate", "lint",
          "The module's library exports every name the callers use that the old build exported (the card's export "
          "check, nm); a name really missing fails the mixed build's link."),
    Check("hybrid.layout", "integrate", "lint",
          "The mixed build was built with the struct layouts the old build's debug info shows (the card's "
          "layout_dump); a wrong layout shows in the kept suites' cases."),
    Check("analyze.lang_shape", "analyze", "protocol",
          "The languages roles.json gives (an entry's \"lang\", the \"langs\" table) can be read: each a word, each "
          "key of the table a file ending or a file of the source (tak/source/analyze/langs.py)."),
    Check("analyze.lang_missing", "analyze", "protocol",
          "Every `migrate` file has a language: the analyst's word, or the draft (its ending's profile, the one language "
          "that includes it, its generator's). The profile, the module's languages and every brief of the file read "
          "it; a file nothing names is most likely no code (LICENSE, py.typed), so it goes back to the analyst."),
    Check("profile.reads", "analyze", "protocol",
          "A drafted lang.toml is a TOML file with [source] lang: the profile loader reads it (every other field is a "
          "hint it reads leniently, profile.field)."),
    Check("profile.field", "analyze", "lint",
          "Each field of a drafted (or the kit's) language profile holds on this repo: its regexes compile and find "
          "what they are for, its lists are not empty, its decisions are answered (tak/phases/analyze/drafts.py "
          "lang_problems). Advice: a field that fails is read as empty by the run."),
    Check("bridge.file", "analyze", "protocol",
          "A drafted bridge has its RULES.md: the rule files of the briefs read it."),
    Check("bridge.form", "analyze", "lint",
          "A drafted bridge's RULES.md has the template's headings in order, none empty, the cards' facts and the "
          "phase notes it was asked for (tak/phases/analyze/drafts.py verify_bridge)."),
    Check("analyze.suite_review_shape", "analyze", "protocol",
          "The suite reviewer's answer (tak/source/analyze/suitereview.py) gives one verdict, `keepable` or `agree`, "
          "with a reason, for each suite the analyst did not keep, and names the interface of each `keepable` one: "
          "the analyst is shown those words."),
    Check("analyze.kept_join", "analyze", "lint",
          "Kept suites that run the same way (same strategy, lang, drives, runner and no build of their own) are one "
          "suite: one source build and one harness, not one per test folder. The analyst joins them, or gives a "
          "suite that needs a build of its own a `build` name."),
    Check("analyze.must_look", "analyze", "lint",
          "An input file of a code generator with code in its rules (a grammar file) that the facts mark has an "
          "entry of its own, not only its folder's role."),
    Check("analyze.gen_tool", "analyze", "lint",
          "A grammar file (an input whose rules hold code: the profile's source.embedded) that is `migrate` names the "
          "generator the build runs on it, and the one the build lines next to it name when the rules find exactly "
          "one: a regex's reading of the build, so advice."),
    Check("analyze.gen_form", "analyze", "lint",
          "The generator fields sit where a step reads them: \"generator\" on interface, generated or migrate, "
          "\"output\" on an input entry, and an `interface` lists what its generator makes from it."),
    Check("analyze.gen_evidence", "analyze", "protocol",
          "An entry's \"evidence\" (optional: the build lines that run its generator) cites <file>:<line> of the "
          "source that are there."),
    Check("gen.commands_shape", "gen", "protocol",
          "A rewritten generator's or a native group's commands (.tak/commands/<unit>.json) can be run: every command "
          "it needs is there (generator: build, old, target, target_out with {input}; native group: build, archive). "
          "The profile's tool_build, tool_run, gen_out_ext, tool_archive only draft them."),
    Check("gen.build", "gen", "outcome", "The agent's build command of the package passes, run again by tak."),
    Check("gen.run", "gen", "outcome", "The agent's `old` and `target` commands run on every input (exit 0)."),
    Check("gen.same", "gen", "outcome",
          "`old` makes every file the old generator made from the inputs (in git, else in the old build), byte for "
          "byte: the old code's answer."),
    Check("gen.target_out", "gen", "protocol",
          "`target` writes, for every input, the file `target_out` names: the modules' builds read it."),
    Check("gen.manifest", "gen", "lint",
          "The package has the target profile's manifest: a profile's word on what a package holds."),
    Check("gen.answer_named", "gen", "lint",
          "The `old` or `target` command does not name the old generator's files or the old build's folders: a "
          "command that copies the answer would pass the byte check without running the new generator. A guess on "
          "the command's text; REPORT.md prints every `old` command."),
    Check("native.names", "gen", "outcome",
          "A native group's library defines every name the modules call in it (read from the old build's objects), "
          "read with the boundary's export_check; with no such reader it is not checked (a line of the warnings)."),
    Check("materials.plan_shape", "materials", "protocol",
          "The materials plan can be read and carried out: its shape, each path in the inventory and once, a verdict "
          "of the five, a target inside the target repo, every inventory file covered, no two files to one target, "
          "no target a code unit owns, no copy over a different file."),
    Check("materials.groups_shape", "materials", "protocol",
          "The plan's rewrite groups (optional) can be read: ids a unit id holds, once each; each path names rewrite "
          "files; every rewrite file in exactly one group."),
    Check("materials.reason", "materials", "lint", "Each entry of the materials plan gives its reason."),
    Check("materials.regen_form", "materials", "lint",
          "A `regenerate` entry says what made the files and how the user makes them with the target (REPORT.md's "
          "\"For you to do\")."),
    Check("materials.links", "materials", "lint",
          "The relative links and images of a rewritten doc point at files in the target (a regex's reading of the "
          "file; REPORT.md lists the broken ones)."),
    Check("deliver.build_shape", "deliver", "protocol",
          "The deliverer's build.json can be read ({\"builds\": {<a build of the contract>: {commands?, why?, "
          "checks?}}}) and every build has commands: the contract's, the source recipe's, or the deliverer's."),
    Check("deliver.deleted", "deliver", "protocol", "No file the delivery contract deletes is left: the user's word."),
    Check("deliver.kept", "deliver", "protocol", "Every file the delivery contract keeps is there, byte for byte."),
    Check("deliver.code", "deliver", "protocol",
          "The target's code files are in the delivered repo as the migration made them: a delivery changes only "
          "the build."),
    Check("deliver.commands_changed", "deliver", "lint",
          "The delivered repo builds with the source's commands (users call the repo's build the same way); the "
          "deliverer's other commands carry its reason. Commands given over the contract's are not run."),
    Check("deliver.measure_file", "deliver", "lint",
          "The delivered repo holds none of the target's files that are there only for the kit's measures (a "
          "difftest driver, an acceptance snippet), unless the deliverer says why it ships."),
    Check("deliver.build", "deliver", "outcome",
          "Each build's commands, and the contract's checks after the install, exit 0 on a clean copy of the "
          "delivered repo."),
    Check("deliver.tree", "deliver", "outcome",
          "The delivered build installs the paths the source's build installs, the same kinds, or the deliverer's "
          "reason; or the contract's install list, which no reason passes."),
    Check("deliver.texts", "deliver", "outcome",
          "The installed text files have the source's content, or the deliverer's reason."),
    Check("deliver.exports", "deliver", "outcome",
          "A shared library the source's build installs exports the same names once delivered."),
    Check("deliver.needs", "deliver", "outcome",
          "A shared library the source's build installs needs no more libraries at run time once delivered."),
    Check("deliver.imports", "deliver", "outcome",
          "A shared library the source's build installs takes no more names from other libraries once delivered, "
          "but the target runtime's and names with the deliverer's reason."),
    Check("deliver.imports_group", "deliver", "lint",
          "A name of a group the old library takes none of (running programs, looking up functions: the boundary "
          "card's library_imports_groups), let in by the deliverer's reason: a rule of the kit, so advice that "
          "REPORT.md shows with the reason."),
    Check("deliver.load", "deliver", "outcome",
          "A shared library a program loads on this machine from the source's build loads once delivered too."),
    Check("deliver.findings", "deliver", "lint",
          "What a build system card's check (profiles/builds/<system>: make's recipes, cmake's parallel) finds on "
          "the delivered build and not on the source's, with the deliverer's reason when it gives one: a hint's "
          "rule, so advice."),
    Check("deliver.checks", "deliver", "outcome",
          "The deliverer's own checks of a build (build.json) pass on the delivered build when they pass on the "
          "source's: the source's build is the answer."),
    Check("analyze.old_build", "analyze", "lint",
          "What the old build compiled on this machine (its object files, read after the kept suites' baselines) "
          "agrees with the roles: an `unbuilt` file it compiles, a `boundary` group it compiles nothing of. A fact "
          "shown to the analyst once; the analyst may keep its answer and say why."),
    Check("analyze.remade", "analyze", "lint",
          "What the old build wrote agrees with the generator roles: made files it used from git as they are are "
          "code to migrate; made files it wrote again are `generated`. Read by file times and a guess on names "
          "(the same folder and name up to the first dot), so advice."),
    Check("analyze.found_form", "analyze", "lint",
          "roles.json \"found\" is written as the brief asks: each path once, a reason, \"by\" only for generated "
          "code (its shape is analyze.found_shape)."),
    Check("analyze.found", "analyze", "protocol",
          "Each citation of a \"found\" item is a <file>:<line> of the source that is there; one is a line of the path "
          "itself (a file under the folder) or a line of another file holding the path's name as a whole word (a "
          "script that writes it, a build rule, a credits file); with an in-repo \"by\", one is a line of that file: "
          "the analyst read where it comes from (tak/source/analyze/check.py _found_problems)."),
    Check("deps.list_form", "deps", "lint",
          "list.json is written as the brief asks: one item per package, a reason of a sentence for a drop, a "
          "not_a_package and an added package, the import names and lines of an added package (its shape is "
          "deps.list_shape)."),
    Check("deps.draft_answered", "deps", "lint",
          "list.json answers every package of the scan's draft, not_a_package only a package of the draft, and a "
          "name the draft gives another package through that package."),
    Check("deps.list", "deps", "protocol",
          "Each line list.json cites is a line of the source that is there (the file, the line): the lister read "
          "it. Whether it holds the name is cite.name, a lint."),
    Check("decisions.shape", "plan", "protocol",
          "ROOT's \"decisions\" is a list the briefs and the reviewer read: each entry a new id and an answer, each "
          "line it cites in the source or the spec there, decisions_used naming its own ids (tak/units/decisions.py)."),
    Check("decisions.form", "plan", "lint",
          "Each of ROOT's decisions is written as the brief asks: a sentence or more, the source lines it rests on "
          "(or \"absent\"), and, when the run has a spec, its lines (or \"spec_silent\")."),
    Check("deps.conventions", "deps", "lint",
          "The architect's CONVENTIONS.md is there and has a section for each framework (DEPS.md falls back on the "
          "decisions' own conventions)."),
    Check("split.not_carried_form", "analyze", "lint",
          "A split round's \"not_carried\" is written as the brief asks: a name once per link, a reason of a sentence "
          "(its shape is split.not_carried_shape)."),
    Check("split.not_carried", "analyze", "protocol",
          "Each citation of a name a split round says a link does not carry is a <file>:<line> of the `from` group's "
          "code that holds the name as a whole word: the agent looked at how that code uses the word "
          "(tak/source/analyze/split.py _not_carried)."),
    Check("split.not_carried_draft", "analyze", "lint",
          "A name a split round says a link does not carry is one the code's reading gave that link (the brief's "
          "hints, `tak analyze links`)."),
    Check("split.link_added", "analyze", "protocol",
          "A link a split round adds (the draft missed it) is from a file of code of one of its groups to a file of "
          "another, and cites <file>:<line> of the from file that are there: the agent read where the code uses it."),
    Check("split.link_dropped", "analyze", "protocol",
          "A link a split round drops is a link of the draft between two of its groups."),
    Check("split.link_form", "analyze", "lint",
          "An added or dropped link says why, in a sentence (what the code does, what the draft read)."),
    Check("split.unlinked", "analyze", "lint",
          "The parts of a group are tied by the draft's links, or the group says why they go together (\"unlinked\")."),
    Check("split.deferred_cap", "analyze", "lint",
          "The deferred links of a round carry at most analyze.max_deferred_names names (the draft's names): each "
          "is used through the old code until the final wire."),
    Check("split.group_form", "analyze", "lint",
          "A group has a purpose and a reason; one group holding a whole block over the budget says why it cannot "
          "be split (\"over_budget_reason\")."),
    Check("place.key", "analyze", "protocol",
          "A test file the test-placer places is one of a batch that is out now: only the agent tak sent answers."),
    Check("place.module", "analyze", "protocol",
          "A test file is placed in a module of the split; `none` (no module) only for a kept suite's file, since a "
          "test to translate runs in the module it tests."),
    Check("place.evidence", "analyze", "protocol",
          "An answer names one name and cites lines that hold it as a whole word: one of a file it places (the test "
          "calls it) and, unless the answer is `none`, one of a code file of the module it names (its code has it)."),
    Check("place.why", "analyze", "lint", "An answer says what the test checks and why that is the module's code."),
    Check("place.unanswered", "analyze", "protocol",
          "Every file of a test-placer batch is placed or its draft confirmed: none is left to the draft unseen."),
    Check("plan.md", "plan", "protocol", "The node's plan.md is there and not empty: the briefs of its units read it."),
    Check("plan.headings", "plan", "lint",
          "plan.md has the suggested headings (ROOT: Architecture, Layout, Conventions, Module mapping; a node: "
          "Overview, Target files, Interfaces, Translation notes) and some substance (200 bytes)."),
    Check("plan.units_shape", "plan", "protocol",
          "The sidecar's units are what the steps after read: an id starting with `<node>__` that names no node, a "
          "list of target files, `sources` and `deps` as lists of strings, `tests` as a list of {path, name}."),
    Check("plan.shape", "plan", "protocol",
          "The sidecar is one JSON object named for its node, with a string target_module, lists where lists are "
          "read (owned_files, integration_files, depends_on, api, extra_packages) and maps where maps are read "
          "(skip, dropped)."),
    Check("plan.paths", "plan", "protocol",
          "Every file of the plan is a relative path inside the target repo (no absolute path, no `..`, no `target/` "
          "prefix): scaffold writes there."),
    Check("plan.skip", "plan", "protocol",
          "`skip` names only children of this node: a skipped node's whole subtree is left out."),
    Check("plan.contract", "plan", "protocol",
          "A node with code writes its contract, which the units of other nodes code against."),
    Check("plan.leaf_files", "plan", "protocol",
          "A leaf with no source file of its own (a dependency facade) writes a file or a unit of its own: a node's "
          "contract is what other units code against and only its own units write it, so a facade that leaves its "
          "items to another node's unit has no writer (seen in a run: the package's probe test then did not build)."),
    Check("plan.stage_owned", "plan", "protocol",
          "The plan owns no file in the package of a generator or a native group: those stages write it first."),
    Check("plan.owned_once", "plan", "protocol",
          "No file is owned by two units: scaffold writes each file once, for one unit "
          "(tak/phases/build/plancheck.py _owned_twice says which plan is sent back)."),
    Check("plan.sources", "plan", "protocol",
          "Every file to migrate is in exactly one unit: a unit's `sources` are code files of its node's subtree (ROOT: "
          "of the repo), no file is in two units, and each file of the node no other plan took is in one of its units "
          "(a node with no split: its owned_files take them all)."),
    Check("plan.deps", "plan", "protocol",
          "Each id in a unit's `deps` or the node's `depends_on` is a node or a unit of a plan that is there."),
    Check("plan.cycle", "plan", "protocol",
          "No unit waits for itself through the order the plans write (depends_on, deps): a loop has no unit to "
          "start with. A loop left after the tries is cut by file order (tak/units/plan.py _cut_cycles)."),
    Check("plan.size", "plan", "lint",
          "A unit translates at most 1.5x leaf_token_budget of source (a guess at what one agent writes well); a unit "
          "of one file may be bigger."),
    Check("plan.root_dep", "plan", "lint",
          "A node that names ROOT in depends_on waits for ROOT's \"base\" units: ROOT has some."),
    Check("plan.options", "plan", "lint",
          "Each build-time option the tests vary (the analysis) that this node's code reads is a runtime setting in "
          "\"api\", or in \"dropped\" with a reason."),
    Check("plan.dropped", "plan", "lint", "A name in \"dropped\" is a name of the source code, with a reason."),
    Check("plan.package_shape", "plan", "protocol",
          "ROOT's `package` of a module ({dir, name}: where its package is in the target repo and its name, which the "
          "mixed build builds and links) is a relative folder of the target and a name, in no folder of a module "
          "done before."),
    Check("plan.package_dir", "plan", "lint",
          "ROOT's integration_files hold the module's package manifest in its folder (`<dir>/<manifest>`, the target "
          "profile's manifest name: a hint)."),
    Check("scaffold.package_name", "scaffold", "lint",
          "The module's manifest names its package as ROOT's `package` says (the target profile's manifest_names: a "
          "rule of the profile; the mixed build is what shows a wrong name)."),
    Check("layout.draft", "scaffold", "lint",
          "The C layout checks file is tak's draft (the target's `layout` table on the old build's debug info), "
          "declared in the export layer: an agent that changes or drops a check leaves a struct C code reads "
          "unchecked at build time."),
    Check("layout.owned", "plan", "lint",
          "A unit owns the C layout checks file (the draft's path), so a scaffolder writes it."),
    Check("boundary.shape", "boundary", "protocol",
          "The boundary-designer's answer (tak/boundary/design.py) can be read: groups, each with its callers, a way "
          "(words), \"why\" for `none`, lists of layer files and packages, notes as text."),
    Check("boundary.callers", "boundary", "protocol",
          "Every caller the brief lists is in exactly one group, and every name a group lists is a caller: the plan "
          "and the mixed build read how each caller reaches the new code."),
    Check("boundary.files", "boundary", "protocol",
          "A layer file is a relative path inside the target repo."),
    Check("boundary.kind", "boundary", "lint",
          "A way that is the kit's card carries the linkage of the callers' names as the draft reads them (the c-abi "
          "card carries no C++ class)."),
    Check("boundary.card_target", "boundary", "lint",
          "A way that is the kit's card builds for this target: the target has an out face of that way "
          "([[target.out_faces]] of its target.toml)."),
    Check("boundary.std_only", "boundary", "protocol",
          "In a std_only run (the user's word: tak init --set std_only=true) no way of the answer needs a package "
          "from outside the workspace, by its `needs` or by the kit's card of the way."),
    Check("boundary.migrate_split", "boundary", "lint",
          "`migrate_callers` in a repo split into modules: the module order already places the other parts; the "
          "callers are taken as reaching nothing."),
    Check("plan.exports", "plan", "lint",
          "When callers in the old language still reach the code, ROOT lists \"exports\": [{name, file}], every name "
          "they use (the drafts: the code's graph, the old build's symbols, the public API), each facade header, and "
          "the types C code reads from memory in the export layer. Advice: without it the mixed build sends a name "
          "it cannot link to the owner of the layer files the boundary-designer named, and the mixed build and the "
          "kept suites show a name really missing."),
    Check("plan.layer_owned", "plan", "protocol",
          "A unit owns each layer file the boundary-designer named, so someone writes it (after the tries the kit "
          "gives the rest to ROOT's integration unit)."),
    Check("plan.owners_book", "plan", "lint",
          "Each record of the book of files a unit owns beyond its plan (`.tak/owners`) reads: "
          "a JSON object with a unit and a list of files. Advice: a record written by hand that does not read is "
          "left out by every reader (the files it lists then have no owner), and the run goes on with the others."),
    Check("plan.skip_used", "plan", "lint",
          "A vendored child the plan skips is used by no code the run keeps (the source graph's edges, a draft)."),
    Check("plan.skip_form", "plan", "lint",
          "A skipped child has a reason and is vendored code (the analysis's answer); a skip of other code leaves its "
          "files to no unit (the warnings book names them)."),
    Check("plan.api", "plan", "lint",
          "A node with code lists its public items in `api`, each with a source name of the source, an item path as "
          "target and one of the node's implementation files."),
    Check("plan.root_wiring", "plan", "lint",
          "ROOT owns the workspace-level wiring (manifests, the package roots' module declarations) as "
          "integration_files."),
    Check("plan.delivery", "plan", "lint",
          "No file of the plan matches a `delete` pattern of the delivery contract (the delivered repo would lose "
          "it)."),
    Check("plan.place", "plan", "lint",
          "A node's files are under its target_module, and that is under its parent's (the node picks its own place; "
          "ROOT.md's Module mapping says where each top-level module goes)."),
    Check("decisions.used", "plan", "lint",
          "A node with code lists in decisions_used the ids of ROOT's decisions it relies on (without the list it is "
          "planned again when any decision changes)."),
    Check("stub.left", "", "protocol",
          "No stub body the scaffold wrote is left in the unit's files: a line that holds a stub marker of the "
          "target and the scaffold's own tag. The tag is the scaffold's word that a body is not written, so the "
          "steps after would read code that only raises. The marker without the tag is the lint `stub`."),
    Check("stub", "", "lint",
          "No stub marker of the target (its profile's stub_markers: the text a scaffold's stub body holds) is left "
          "in the unit's files. It guesses that a marker in code is an unfinished stub; code of the repo that "
          "legitimately holds the same text is flagged too."),
    Check("forbidden", "", "lint", "No pattern the target or the run forbids (`forbidden`)."),
    Check("std_only", "", "protocol",
          "No package from outside the workspace when the run allows none (std_only: the user's word, tak init --set "
          "std_only=true). Each unit answers for the packages it adds (its manifests, its code's uses; ROOT also for "
          "a manifest no unit holds; the delivery for what it adds to the code's), as deps.lock does in a run that "
          "allows packages. Taken after its tries, it stays in the warnings book and REPORT.md."),
    Check("grammar.plan_shape", "plan", "protocol",
          "A plan's \"grammars\" can be read by the steps after it: each entry is a grammar file to migrate that one "
          "of this plan's units takes in its \"sources\", names a tool and writes one of the plan's files."),
    Check("grammar.entry", "plan", "lint",
          "A grammar file a unit of the plan takes has a \"grammars\" entry (its tool and target): REPORT.md names "
          "the tools a build of the delivered code needs from it."),
    Check("grammar.tool", "plan", "lint",
          "The tool of a grammar entry is on the target's grammar_tools of the kind of the old tool (a card of the "
          "kit's: profiles/grammars/), the first one unless a reason says why: a hint of the profile, so advice; "
          "another tool is measured by the tests."),
    Check("master.left", "", "protocol",
          "The master of a fix loop (tak/phases/common/master.py) whose last measured round still has failing cases hands in "
          "the form `left.json` (tak/testing/leftform.py): the cases in groups, each with its cause and the kind of "
          "that cause. The report prints them, and tak measures nothing after it."),
    Check("master.left_form", "", "protocol",
          "The form can be read: each group has a kind of the list, a reason and its cases' keys, and a group of "
          "kind `outside` names the file the cause is in. A group that cannot be read counts for no case."),
    Check("master.left_own", "", "protocol",
          "No case is left whose cause is the master's to fix by its own form: one under `code` or `measure`, one in "
          "no group, one under `outside` whose file the master may change. While one is, the master is not done: it "
          "goes on in its session, and one that comes back so is sent again (tak/phases/common/fixloop.py). A reason "
          "is not read: the master says the kind, the check counts."),
    Check("lead.team", "", "protocol",
          "The agent that owns the writing of the code (tak/phases/measure/lead.py) hands in with no agent of its team "
          "still at work: they end with its session, in the middle of what they write."),
    Check("lead.build", "", "outcome",
          "The new code builds, when the agent that owns the writing of it hands in."),
    Check("lead.stubs", "", "protocol",
          "No stub body the scaffold wrote is left in any code file of the target (as `stub.left`, for the whole)."),
    Check("lead.round", "", "protocol",
          "The last round of the measure ran on the code as it is now: the numbers the run ends with are those of the "
          "code it delivers, not of an older one."),
    Check("lead.judge", "", "protocol",
          "No case of the last round waits for a judge's score: such a case is neither passed nor failed, and the "
          "code would be called done with it unread."),
    Check("member.files", "", "protocol",
          "The target files of the parts an agent of a team was given (tak/driver/team.py) are there."),
    Check("member.stubs", "", "protocol",
          "No stub body the scaffold wrote is left in those files."),
    Check("member.build", "", "outcome",
          "The build has no error in those files. Errors in files of others, at work at the same time, count for "
          "nothing."),
    Check("measure.left", "", "protocol",
          "The master of the measure (tak/phases/measure/measure.py) that leaves parts of the measure not in place hands in "
          "`left.md`, a line per part with its reason: the agent sent after it and the report read them."),
    Check("measure.left_keys", "", "lint",
          "Each part of the measure that is not in place has a line of its own in the master's `left.md`: a part "
          "with none is in the report with no reason."),
    Check("measure.found", "", "protocol",
          "When the agent that writes the code hands in, tak runs its own measures of the measure once (the "
          "runner's list against the maps, what the differential test reaches, the coverage of the acceptance "
          "cases) and says what they find, this one time, while the master is in its session: a flaw found in an "
          "agent's work goes back to that agent with the reason."),
    Check("measure.found_left", "", "lint",
          "Each thing tak's measures still find after that has a line of its own in the master's `left.md`: one "
          "with none is in the report with no reason."),
    Check("files", "", "protocol",
          "Each file a unit owns is there and not empty (a folder it owns holds a file): the next step reads it."),
    Check("deps.lock", "", "protocol",
          "A manifest names only packages of the frozen deps lock, ROOT's extra_packages or the export layer's kind, "
          "and a facade-only package is used only inside its facade: what ROOT and the dep agents agreed."),
    Check("deps.list_shape", "deps", "protocol",
          "list.json is a list of items the steps after read: each a package's name, an action (resolve, drop or "
          "not_a_package), imports and citations as lists of strings, a reason for a drop and a not_a_package "
          "(tak/source/deps.py list_problems)."),
    Check("analyze.found_shape", "analyze", "protocol",
          "roles.json \"found\" is a list of items the steps after read: each a path of the source that is there (a "
          "folder ends with /), a kind (generated or copied), citations as a list, and an in-repo generator (`by`) "
          "that is a file of the source."),
    Check("split.not_carried_shape", "analyze", "protocol",
          "A split round's \"not_carried\" is a list of {from, to, name, at}: a link of the round, a name, citations as "
          "a list."),
    Check("cite.name", "", "lint",
          "A cited line holds the name the answer says it shows, as a whole word (a name built at run time, or "
          "split over lines, is not on it)."),
]}
