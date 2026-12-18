"""Briefs for the steps before the plan: the source analyst, the module splitter (rounds, re-split), drafted language
profiles and bridges, generator porting, native groups."""

from __future__ import annotations

from tak.core.util import TakError, read_json
from tak.phases.analyze import drafts
from tak.phases.analyze.drafts import PHASE_NOTES, bridge_dir
from tak.phases.common.briefing import (
    _common,
    _paths,
    last_failed,
    layer_rule,
)
from tak.profiles import cards, folder
from tak.profiles.pairs import semantic_keys
from tak.run import hints, modulesjson
from tak.run import hints as H
from tak.source import analyze
from tak.source.analyze.langs import by_ending
from tak.source.repo import repo_files
from tak.source.tree import scc_condense


# ---------------------------------------------------------------- analyze
def _analysis(ws, tree, uid, rnd) -> str:
    """The source analyst's unit `analyze`: the roles of the files, the test suites, the build."""
    f = read_json(analyze.base.facts_path(ws), default={})
    roles = "\n".join(f"| `{r}` | {m} |" for r, m in analyze.base.ROLES.items())
    strat = "\n".join(f"| `{k}` | {m} |" for k, m in analyze.base.STRATEGIES.items())
    hints = []
    for key, title in (("build_files", "Build files"), ("test_like", "Test-looking paths (by name)"),
                       ("generated_hints", "Generated-code hints"), ("vendored_hints", "Vendored-code hints"),
                       ("license_dirs", "Folders with their own licence (copied libraries?)"),
                       ("named_third_party", "Paths a licence or third-party file names (copied libraries?)")):
        v = f.get(key) or {}
        items = [i["path"] + f" ({i.get('why') or i.get('first_line') or i.get('where')})" if isinstance(i, dict)
                 else i for i in v.get("items", [])[:60]]
        if items:
            hints.append(f"{title} ({v.get('count', len(items))}): " + ", ".join(f"`{i}`" for i in items)
                         + (" ..." if v.get("count", 0) > len(items) else ""))
    H.offer(ws, "analyze.facts", hints, "tak/source/analyze/facts.py (regexes on names, file heads, licence files)",
            "What tak's regexes found; they miss what they were not written for.")
    H.offer(ws, "analyze.lang_draft", [f"`{x['ending']}`: {x['files']} files, {x['lang']}"
                                       for x in by_ending(ws, repo_files(ws))[:60]],
            "tak/source/analyze/langs.py by_ending (the endings the kit's profiles claim)",
            "Each file ending of the repo, how many files have it, and the language whose profile claims it (`?`: "
            "none does). A file's language is its ending's unless roles.json says otherwise (`lang`, `langs`).")
    emb = analyze.base.embedded_inputs(ws)
    H.offer(ws, "analyze.gen_draft", [f"`{f}`: {' or '.join(x['tools'])} by its ending"
                                      + (f"; the build lines name {x['tool']}" if x.get("tool") else "")
                                      + (f" ({'; '.join(x['evidence'][:2])})" if x.get("evidence") else "")
                                      for f, x in list(emb.items())[:60]],
            "tak/source/analyze/facts.py _embedded_inputs (the profiles' source.embedded rules)",
            "Files whose ending a code generator reads (a grammar file with code in its rules), the tools it may "
            "mean, and the build lines that name one next to the file. A regex's reading of the build: the "
            "generator is the one the build really runs.")
    look = analyze.facts.must_look(ws)
    H.offer(ws, "analyze.must_look", ", ".join(f"`{p}` ({why})" for p, why in list(look.items())[:60])
            + (" ..." if len(look) > 60 else ""), "tak/source/analyze/facts.py must_look",
            "Paths worth an entry of their own, not only their folder's role: the repo marks them generated or "
            "vendored (.gitattributes), they are very big code files, a script of the repo opens them to write (a "
            "generator that writes its output there), they look like a copied library (a licence file of their own, "
            "a licence or third-party file names them, or a folder's name), or you listed them in `found`. Each may "
            "be `generated` (the target build makes it again from its generator), `vendored` (another project's "
            "code copied in, nearly as it is), `test` (a copied test framework), data, or `migrate` (the project "
            "changed it a lot and maintains it: it includes the project's own headers)." if look else "")
    H.offer(ws, "analyze.boundary_cards", _boundary_cards(ws), "profiles/boundaries/*/boundary.toml (caller_langs; "
            "a card serves a target whose target.toml has an out face of its way, [[target.out_faces]])",
            "The kit's cards for the layer that lets code still in the old language (a kept test suite) call the new "
            "code: the languages that call through each, and whether the kit has notes for this run's target. A "
            "card that does not build for this target, or no card at all, is no reason to give up a suite: the "
            "boundary-designer chooses the layer after the analysis, with a card or without one.")
    return "".join([
        "# Analyze the source repo\n", _common(ws),
        f"\nThis run migrates {ws.profile.source.lang} code to {ws.profile.target.lang}. Before any work starts, say what "
        f"every part of the repo is. The source has {f.get('files', '?')} tracked files.\n\n"
        f"1. Read `{analyze.base.tree_path(ws)}` (directories, sizes, languages, references between directories; on a big "
        f"repo only the top levels: `tak analyze tree <dir> --ws {ws.root}` shows a directory in more depth) and, as "
        "needed, the README, the build files and the code. Facts tak found are in "
        f"`{analyze.base.facts_path(ws)}`; the Hints section (at the end) holds drafts of tak's rules.\n"
        f"2. Write `{analyze.base.roles_path(ws)}`: `{{\"entries\": [{{\"path\", \"role\", \"action\"?, \"reason\", "
        "\"confidence\"}], \"found\": [...]}` (found: below). An entry is a file or a directory (ending with `/`); "
        "the most specific entry wins, so give a directory one role and override single files under it. Every "
        "tracked file needs a role. "
        "`confidence` is high, medium or low: low means a human should look. Optional `\"include_dirs\"`: the "
        "folders the build searches for included files (C's `-I`, e.g. `[\"include/\", \"main/\"]`), so tak finds "
        "which folder an `#include` really names.\n\n"
        "| role | meaning |\n|---|---|\n" + roles + "\n\n"
        "   Code in the run's source language that the project ships is `migrate`. Code in another language is\n"
        "   whatever it really is: build scripts are `build`, the project's own tests in any language are `test`,\n"
        "   a copied library is `vendored`; code in another language the project ships is `migrate` too (the kit\n"
        "   migrates every language; one it has no profile for is read with no hints, so its agents read more).\n"
        "   Each code file's language is its ending's by default (the Hints section has the draft by ending). Where\n"
        "   that is wrong or says nothing, say it: an entry's `\"lang\"` (that file, or every file of that folder),\n"
        "   or a table `\"langs\": {\"<file path>\" or \"<.ending>\": \"<language>\"}` at the top of roles.json\n"
        "   (`{\".def\": \"c\"}`). A `migrate` file whose language nothing names is sent back to you: it is most\n"
        "   likely no code (a licence, a marker file like `py.typed`: `material`).\n"
        f"   Code already in the target language ({', '.join(ws.profile.target.exts)} files) is `target`: `keep` (used as "
        "it is) or `rewrite`.\n"
        "   The public interface files of the code being moved (headers, type stubs, ...) are `migrate`: the target\n"
        "   re-creates what they declare. A spec that wants callers to keep using the original files (the same ABI,\n"
        "   the same API) is a rule for that work, not a reason for `boundary`: `boundary` is only code that runs.\n"
        "   Code the old build does not compile on this machine (another OS: `win32/`; another CPU's asm; a feature\n"
        "   that is off by default) is `unbuilt`: it is left out and listed in the report. Once the kept suites have\n"
        "   built the old code, tak shows you once what that build compiled where it disagrees with your roles.\n"
        "   Generated code: for every file a generator makes, find the generator and the files it reads.\n"
        "   - First, for an outside tool (bison, re2c, flex...): does the repo's default build run it? Read the build\n"
        "     rules: a rule on the normal build path runs it every build; a made file kept in git that the build\n"
        "     compiles or includes as it is, the tool only in a target someone runs by hand (\"regen\", a comment\n"
        "     saying the made file is kept in the repository), means it does not. When it does not, the made file is\n"
        "     `migrate` (code to translate; the input shows its logic) and the input is `material`: the target's\n"
        "     build then needs no tool the old one never ran. Once the kept suites have built the old code, tak\n"
        "     shows you once what that build wrote (a made file written again, or a new file of its name).\n"
        "   - Otherwise the made file is `generated`, with `\"generator\"`: the generator's path in the repo\n"
        "     (`tools/gen_tables.py`) or the outside tool's name (`bison`).\n"
        "   - A file the generator reads that holds code of the source language in it (a bison `.y` or re2c\n"
        "     `.re` file whose rules hold C code, a template of C handlers) is `migrate`, with `\"generator\"`, when\n"
        "     the build runs the generator: the agent translates the code inside and the target makes the same code\n"
        "     with its own tool. A file it reads with no such code (a `.proto`, WebIDL, a list of names: it only\n"
        "     describes) is `interface`. An entry with `\"generator\"` may cite the build lines that run it:\n"
        "     `\"evidence\": [\"Makefile:12\"]` (tak checks the lines are there).\n"
        "   - A generator of the repo itself (a script, a program of the repo) is your choice. Rewrite it in the\n"
        "     target: its inputs give `\"output\"` (below), the files it made are `generated`, and a unit rewrites it\n"
        "     before any module and must make the same files byte for byte. Or translate what it made: the made\n"
        "     files are `migrate`, its inputs `material`, and the target has no generator. Rewrite it when it makes\n"
        "     many files or people edit its inputs; translate when it made a few files kept in git that rarely\n"
        "     change. Say which in the entry's reason.\n"
        "   - An input entry of an in-repo generator also gives `\"output\"`: the paths of the files made from it,\n"
        "     from the repo root (`\"src/ops_table.h\"`, a list when it makes several). A pattern is a short\n"
        "     way to write them when many inputs make files the same way: `{dir}` its folder, `{stem}` its name up\n"
        "     to the first dot, `{name}` its file name (`[\"{dir}/{stem}_table.h\"]`). Each `generated` file of an\n"
        "     in-repo generator is the output of some input, or nothing makes it again: the target rewrites that\n"
        "     generator first and checks it makes the same files.\n"
        "   - No generator the target can use, but the made file is in git: the made file is `migrate`, its input\n"
        "     `material`.\n"
        "   **Find generated and copied code yourself**, and list it in `\"found\"` of the same file. The hints "
        "(`analyze.facts`, at the end) are drafts of tak's regexes (a marker in a file's head, a quoted write mode on the line naming a file, a "
        "licence file in a folder, a path with a `/` in a credits file, a folder named vendor/third_party): they miss "
        "what they were not written for. Search with grep and read the build: in the repo's scripts and build files, "
        "in whatever language they are written, the lines that open a file to write it (also a write mode in a "
        "variable, a path into a sibling folder such as `../src/`), the build rules whose outputs are code files; "
        "files and folders that hold another project's code (a copyright that is not the project's, an upstream "
        "README or VERSION file, a folder a licence or credits file names by its bare name). Each item: "
        "`{\"path\", \"kind\": \"generated\" | \"copied\", \"by\"?, \"evidence\": [\"<file>:<line>\", ...], "
        "\"why\"}`; `by` is the generator of generated code (a file of the repo, or a tool's name); `[]` when you "
        "found none. tak checks each citation is a line of the source, that one is a line of the path itself (a "
        "file under the folder) or a line naming it (its file or folder name as a whole word: the script line, the "
        "build rule, the credits line), and, for a `by` in the repo, that one is a line of that file. Paths the "
        "hints list may be listed too. `found` says what the code is; its role is still its entry (a made "
        "file kept in git that the build never makes again is `migrate`, and `found` as generated): each path of "
        "`found` needs its own entry, not only its folder's `migrate`.\n"
        f"3. Write `{analyze.base.tests_path(ws)}`: `{{\"suites\": [{{\"path\", \"lang\", \"drives\", \"strategy\", "
        "\"runner\"?, \"reason\", \"confidence\"}]}`. A suite is a file or directory of tests that run together; every "
        "`test` file is in exactly one suite. `drives`: how it reaches the code (cli, abi, api, internal, ...). A "
        "`keep` or `both` suite also gives `runner`: the commands that run it as it is (`[\"sh\", \"cc\"]`, "
        "`[\"python3\"]`); tak checks each is on this machine (a missing one is a warning, and the suite is not run). A kept suite is one build and one way of "
        "running, not one test folder: tests in many folders that one runner runs on one build of the code are one "
        "suite (each such suite costs a full build and a harness of its own). tak's draft joins the kept suites "
        "with the same strategy, lang, drives and runner (`tak verify analyze` shows it as `to_join`; `tak analyze "
        "join-kept` writes it into the file): join the ones that are one build, and give `\"build\"` (a name) to a "
        "suite that needs a build of its own (other build settings), so it stays apart.\n"
        "   Tests written in the code files themselves (a test block inside a code file, a part of a file "
        "compiled only for tests, an example in a comment that the language's tool runs) are a suite too: the files "
        "stay code (`migrate`), and the suite lists them in `\"in_code\"` (files or folders) with `\"strategy\": "
        "\"translate\"` (their tests become target tests; they cannot be kept, as they live in the old code the run "
        "replaces) or `\"drop\"` with the reason. Without it their tests are translated by no one and run nowhere.\n"
        "   Also `\"support\"`: the `test` files and folders of a translated suite that hold no test of their own (data "
        "the tests read, helpers, setup and shared fixtures, a test framework's config): `[{\"path\", \"reason\"}]` "
        "(the reason says which tests use them); `[]` when none. Each is translated as it is, before the tests that "
        "use it, and no test is asked of it (tak refuses tests added to it). Read the file: one with test cases of "
        "its own is not support, whatever its name.\n"
        "   Also `\"options\"`: settings of the code to migrate chosen when it is built (C `-D` macros, build tags) "
        "that the tests or their build files set to more than one value: `[{\"name\", \"file\" (the `migrate` file "
        "that reads or defines it), \"default\", \"varied_by\": [the test or build files that set other values], "
        "\"reason\"}]`; `[]` when none. The target builds once, so each becomes a runtime setting.\n\n"
        "| strategy | when |\n|---|---|\n" + strat + "\n\n"
        "   Pick the role and the strategy that fit best, also when the kit has no hints for them (ANALYSIS.md\n"
        "   lists those; the run goes on). Never pick a weaker fit to make the run easier; confidence is about the fit only.\n"
        f"   {analyze.base.KEEP_PRINCIPLE}\n"
        "   Code of the project that stays in its language and runs next to the target (`boundary`) is built in\n"
        "   groups, one per folder; give entries a `\"group\"` (a name) to group them otherwise.\n"
        f"4. Write `{analyze.base.libraries_path(ws)}`: `{{\"libraries\": [{{\"name\", \"evidence\", \"vendored\"?}}]}}`: every\n"
        "   external library the source code uses (not the standard library, not the project's own code; a library\n"
        "   copied into the repo only with `\"vendored\"`, below), each with\n"
        "   `evidence`: a source file, `:`, the line that uses it (`src/io.c: #include \"zlib.h\"`, `Makefile: -lz`,\n"
        "   or with its line number `Makefile:12: -lz`); tak checks those words are in that file (that line).\n"
        "   Read the includes / imports and the build files: also list libraries pulled in by build files (`-lz`,\n"
        "   `find_package`) when the code really uses them. `[]` when the code uses none.\n"
        "   Copied libraries (`vendored`) stay in their language by default, built next to the target code like\n"
        "   `boundary` code (one group per `vendored` entry). To have a package of the target replace one instead,\n"
        "   list it here with `\"vendored\"`: its path (`{\"name\": \"regexlib\", \"evidence\": \"src/match.c:\n"
        "   #include \\\"regexlib.h\\\"\", \"vendored\": \"vendor/regexlib/\"}`); the deps step then picks the package. A\n"
        "   copied library the project changed and maintains as its own is `migrate` (say why).\n",
        _reopen(ws),
        (f"\nThe source repo is `{ws.source}`: read it, never build, run or change it.\n"
        f"Finish: `tak verify analyze --ws {ws.root}` must print \"ok\": true; fix what it lists.\n")])


def _boundary_cards(ws) -> list[str]:
    """The boundary cards and what they serve, for the analyst (a hint: none with hints off, the cards are not read)."""
    tgt, out = ws.langs[1], []
    for k in cards.boundary_kinds():
        b = cards.load_boundary(k)
        out.append(f"`{k}`: called from {', '.join(b.caller_langs) or 'any language'}; "
                   + (f"the kit has notes for {tgt}" if cards.serves(b, tgt) else f"no notes for {tgt}"))
    return out


# The end of each "what a later step asks" of the analyst (_reopen): the rest of the answer stays
KEEP_REST = "Keep the rest of your answer unless you find it wrong too.\n"
ONCE = "You are shown this once. " + KEEP_REST


def _reopen(ws) -> str:
    """The analysis was approved, then the old build showed facts that disagree with it (tak/phases/analyze/step_analyze.py
    _unbuilt_check): shown once; the analyst decides."""
    ro = analyze.base.state(ws).get("reopen") or {}
    why = ro.get("why")
    if not why:
        return ""
    if ro.get("kind") == "boundary":
        return ("\n## What the boundary step asks\n"
                "Your analysis was approved; then, before the plan, the agent that chooses how the code still in the "
                "old language reaches the new code found that some callers should not stay in the old language "
                "(no layer between them and the target makes sense, or it costs more than moving them):\n"
                + "".join(f"- {w}\n" for w in why)
                + "Change what it names when you agree (a kept suite's `strategy` to `translate` or `drop`, a native "
                "group's files to `migrate`), or keep your entry and say why in its `reason`: then the callers stay "
                "and reach nothing new (the report says so). " + ONCE)
    if ro.get("kind") == "suite_review":
        return ("\n## What the suite reviewer says\n"
                "A second agent read the test suites you did not keep (`translate` or `drop`) and says these can be "
                "kept: they drive the code through an interface a layer can carry, so they can run as they are on the "
                "new code, with the old code's own answers:\n"
                + "".join(f"- {w}\n" for w in why)
                + "Give such a suite `keep` or `both` (with its `runner`) when you agree. Or keep your choice and say "
                "in its `reason` which interface the suite uses and why no layer can carry it: then the report lists "
                "it as not kept, with both words. " + ONCE)
    nb = analyze.oldbuild.not_built_code(ws, analyze.base.answered(ws))
    return ("\n## What the old build shows\n"
            "Your analysis was approved, then the source's own build ran on this machine (the kept test suites' "
            "old build). Where it disagrees with your roles:\n" + "".join(f"- {w}\n" for w in why)
            + "These are facts of one build on this machine, read with rules that can be wrong (a made file is "
            "matched to its input by folder and name). For each, fix the entry, or keep it and say in its "
            "`reason` why the build's reading does not hold (another build setting, a file the build uses "
            "otherwise). You are shown these once; what still disagrees is listed in the report. " + KEEP_REST
            + (f"Also, {len(nb)} code files to migrate are not compiled by that build (another OS's code is "
               f"`unbuilt`; code of an option the build leaves off stays `migrate`): {nb[:20]}\n" if nb else ""))


def _resplit_brief(ws, tree, uid, _r) -> str:
    done = ws.modules_done
    return "".join([
        f"# Module `{ws.module}` failed: split it again\n",
        f"\nModule `{ws.module}` failed: {ws.state.get('resplit_why')}. A module that fails is often cut badly: too "
        "big, or made of parts that do not belong together. Its records are kept aside and its parts start again "
        "as the modules you make of them. Say in each `reason` what failed and why the new cut avoids it. Modules "
        "already done stay as they are" + (f" ({', '.join(f'`{d}`' for d in done)})" if done else "") + ".\n",
        f"\nWhat failed: `tak status --ws {ws.root}`, and the module's records in `{ws.tak}`.\n",
        _split(ws.top, uid, analyze.resplit.resplit_parts(ws.top, ws.module),
               f"`tak verify resplit --ws {ws.root}`", ws.receipt("resplit", uid)).split("\n", 1)[1]])


def _bridge_sections(ws) -> None:
    hints.offer(ws, "bridge.sections", [("Under \"Strings & bytes\": say when the source's strings may be the "
                                         "target's text type and when they must stay bytes (what the source "
                                         "guarantees, not what is usual)."),
                                        ("Under \"Memory & ownership\": say what to do when the source lets the "
                                         "caller give its own allocator.")],
                "tak/phases/analyze/brief_analysis.py (the kit's own advice)",
                "Two questions bridges often leave open; leave one out when the repo's code does not raise it.")


def _draft(ws, uid) -> str:
    lang, tgt = ws.langs
    code = drafts.code_files(ws)
    tests = analyze.base.files_with(ws.top, "test")
    last = ws.receipt("analyze", uid)
    models = ", ".join(f"`{p}`" for p in sorted((folder.profiles_dir() / "langs").glob("*/lang.toml"))
                       if not p.parent.name.startswith("_"))
    common = "".join([
        (f"\nThe kit has no hand-written profile for **{lang}**, so this run drafts one from the repo itself. A "
        "profile is a set of hints: the agents of every later step read it to work faster, and set a field aside when "
        "it is wrong. Write what holds on this repo, and leave a field empty when you cannot tell: an empty field is "
        "no hint, a wrong one misleads. The drafts are used for this run, and can later be reviewed and added to the "
        "kit.\n"
         if drafts.profile_needed(ws) else
         f"\nThe kit has a profile for **{lang}** and for **{tgt}** but no hand-written bridge between them, so this "
         "run composes one from their two cards (below). Its rules are hints for the agents that translate: used for "
         "this run, and can later be reviewed and added to the kit; a hand-written bridge would win over it.\n"),
        _paths(f"The {lang} code to migrate ({len(code)} files; read a sample: what it really uses)",
               [ws.source / f for f in code[:60]]),
        _paths("The analysis's test files", [ws.source / f for f in tests[:30]]),
        f"\nRead `{analyze.base.md_path(ws)}` (the roles) and the repo's build and package files.\n",
        last_failed(last)])
    if uid == drafts.profile_uid(ws):
        return "".join([
            f"# Draft the {lang} language profile\n", common,
            (f"\nWrite `{drafts.lang_path(ws)}` with a `[source]` table: the source-language facts, with no target "
            f"in mind. Start from `{folder.profiles_dir() / 'langs' / '_template' / 'lang.toml'}`; every field is documented in "
            f"the `Side` class of tak/profiles/pairs.py (in the kit). Hand-written profiles to learn from: {models}.\n"
            "- `exts`, `tests` (globs that find the test files above and no code), `build` (the usual build, a hint), "
            "`tools` (the commands the source side needs: interpreter or compiler).\n"
            "- The parser (tak reads the code with tree-sitter): a top-level `[syntax]` table with `grammar` (the "
            "language's name in tree-sitter-language-pack), and a `syntax.scm` next to the lang.toml with tree-sitter "
            "queries whose capture names are tak's words (the template "
            f"`{folder.profiles_dir() / 'langs' / '_template' / 'syntax.scm'}` lists them; the kit's own syntax.scm files are "
            "models): `@import.name` (what an import names), `@decl.symbol` / `@decl.type` (the names an interface "
            "file declares for other code: exported, public, top level, not locals; they price the links between "
            "modules), `@package` (the name a file gives its own code), `@test.name` (a test case: only a draft the "
            "test translator answers case by case), `@main`, and for a language that is also a target `@item.<kind>` "
            "with `@name` and `@body`. `by_ext` and `regions` in `[syntax]` when a file type needs another grammar or "
            "holds code in one part only (a .vue file's <script>).\n"
            "- Imports: `import_local` / `local_names_from` (a manifest's own name) for the repo's own code, "
            "`stdlib_regex` / `stdlib` for the standard library, `package_regex`, `manifests`, `manifest_deps` "
            "(the package files' declared dependencies, dev ones flagged), `name_fold`, `import_roots`.\n"
            "- `build_files` (globs of the language's build and project files), `write_call` (a regex of a call that "
            "writes a file).\n"
            "- `env_setup` / `probe_run` (how to install the source's packages in a copy and run a small probe "
            "program; leave them empty with a comment if there is no simple, reliable way; tak runs `probe_run` in the "
            "case's folder, where the case's files are: install or build in a subshell `( cd {env} && ... )`, never "
            "`cd` before the program itself), `setup_error` (with "
            "`probe_run`: a regex on a failed snippet's output that means it never reached its own code, a module or "
            "package not found or not loaded, a snippet that did not compile), `test_list` (optional, only when the language has one runner most repos use and it can "
            "list the tests without running them: {cmd, parser, setup?, targets?, only?} with a parser tak reads, "
            "node_list_junit, or cmd:<a reader printing the common form>; else leave it out: the translators read the files "
            "for their cases), `dependents`, `import_form`, `entry_hints`.\n"
            "- `system_decls` (optional): a command that prints the platform's own declarations as code the parser "
            "reads (C: the libc headers through `cc -E -dD`); its names are never links between modules. Set it when "
            "the language links to the system library by name.\n"
            "- Linkage (only for a language that links by symbol, as C and C++ do; else leave them empty): `linkage` "
            "(`c`: a linker sees a name as it is; `cpp`: mangled), in syntax.scm `@linkage` (a block or line that "
            "gives its names another linkage: C++'s `extern \"C\"`) and `@scope` (a class: names inside are its "
            "members), `mangled_regex` and `demangle` (an object file's symbol of this linkage, and a command that "
            "makes it readable). They choose how code left in the old language calls a module already moved (the "
            "boundary kinds of the kit).\n"
            "- `[[decisions]]` (the template's questions, one table each, every common id): `fact`, what the language "
            "itself says on it (are its strings bytes or checked text, and what decodes them; can a caller give an "
            "allocator; how errors travel), and `look`, what to search for in code to answer it. ROOT's planner answers "
            "each once for the whole program from these.\n"
            "Test each fact on THIS repo before you write it. `tak verify profile` says whether the loader reads "
            "the file (a TOML file with `[source] lang`); its `lint` lines are advice from tak's own look at each "
            "field on the repo (the extensions cover the code, the test globs find the test files and no code, the "
            "parser finds imports and names in the interface files, the scan runs, the command "
            "templates fill: tak fills them with str.format, so double any other brace; the tools are installed). "
            "A field the run cannot read is read as empty.\n"
            f"Finish: `tak verify profile --ws {ws.root}` must print \"ok\": true; act on its lint lines where they "
            "are right.\n")])
    _bridge_sections(ws)
    return "".join([
        f"# Draft the {lang} → {tgt} bridge rules\n", common,
        (f"\nWrite `{drafts.bridge_dir(ws) / 'RULES.md'}`: how {lang} code maps to {tgt}, for the agents that "
        f"plan, write and fix the {tgt} code. Use the headings of "
        f"`{folder.profiles_dir() / 'bridges' / '_template' / 'RULES.md'}` (same order); read the target's rulebook "
        f"`{ws.profile.target_dir / 'RULEBOOK.md'}` first (do not repeat it: only what is special about {lang}). "
        "Under each heading: the constructs of this repo's code and the rule for each (what to map it to, the traps "
        "where behaviour differs: errors, numbers and overflow, strings and bytes, collection order, output "
        "format). Ground the rules in the repo: name the constructs it really uses. \"Not used in this repo.\" is a "
        "valid answer under a heading.\n"
        "Which test suites are kept, and how code still in the old language calls the new code, is not yours to "
        "decide: the analysis and the boundary-designer decide it. Do not write that a kept suite or a caller is "
        "\"blocked\" or \"cannot call\" the target. Under \"Tests\", say only how tests that are translated map to "
        f"the target's tests. {layer_rule(ws)}"),
        _cards(ws),
        f"Hand-written bridges to learn from, the nearest first: {', '.join(f'`{p}`' for p in _nearest_bridges(lang, tgt))}.\n",
        _phase_notes(ws, lang, tgt),
        (f"\nA rule a program can show (numbers, strings, errors, output format) gets a runnable example: put it in "
         f"`{drafts.bridge_dir(ws) / 'examples.toml'}` (format: `{folder.profiles_dir() / 'bridges' / '_template' / 'examples.toml'}`) "
         "and end the rule's bullet with `{ex: <id>}`. tak runs the "
         f"{lang} program and the {tgt} program and they must print the same; a wrong example (or rule) comes back to you "
         f"with both outputs. Try them: `tak verify bridge-examples {lang}-{tgt} --ws {ws.root}`. A rule with no example "
         "is allowed and counted as not checked.\n"),
        (f"Finish: `tak verify bridge --ws {ws.root}` must print \"ok\": true (the file is there and its examples "
         "agree); its lint lines (the headings, an empty section, a card copied) are advice.\n")])


def _nearest_bridges(lang: str, tgt: str) -> list:
    """Hand-written bridges, those of the same source language first, then of the same target, then the rest."""
    ps = [p for p in sorted((folder.profiles_dir() / "bridges").glob("*/RULES.md")) if not p.parent.name.startswith("_")]
    return sorted(ps, key=lambda p: (not p.parent.name.startswith(f"{lang}-"), not p.parent.name.endswith(f"-{tgt}")))


def _cards(ws) -> str:
    """The two [semantics] cards, as they are, for the writer of a bridge: what each language does, per heading."""
    p = ws.profile
    out = []
    for name, side in ((p.source.lang, p.source), (p.target.lang, p.target)):
        if side.semantics:
            out.append(f"\n## Card of {name} (what the language does; a fact, not a rule)\n" + "\n".join(
                f"- **{k}**: {side.semantics[k]}" for k in semantic_keys() if k in side.semantics) + "\n")
    return "".join(out)


def _phase_notes(ws, lang: str, tgt: str) -> str:
    return (f"\nAlso write, only where the repo needs it, short notes for the phases that read them, as "
            f"`{bridge_dir(ws) / 'prompts'}/<phase>.md` ({', '.join(PHASE_NOTES)}): what an agent in that phase must "
            f"remember when it moves {lang} code to {tgt}. The tools that read grammars are chosen by the planner "
            f"from the {tgt} profile's `grammar_tools`; do not choose them here. Look at the same files of the "
            "bridges above.\n")


def _offer_order(ws, order: list[str], back: float) -> None:
    hints.offer(ws, "split.order", f"{' → '.join(f'`{x}`' for x in order[:60])}{' ...' if len(order) > 60 else ''}; "
                f"with every part its own group, {back:.0%} of the link weight would point backwards (that much "
                "would have to be merged or deferred).", "tak/source/analyze/split.py backward_order",
                "The best order of the parts tak finds (called first), from the links above.")


def _place(ws, uid: str) -> str:
    ws = ws.top
    rows = analyze.owners.batch_rows(ws, uid)
    if not rows:
        raise TakError(f"no rows in test-placer batch {uid}")
    md = modulesjson.modules(ws)
    order = md.get("order", [])
    mlines = []
    for m in sorted(md.get("modules", []), key=lambda m: order.index(m["id"]) if m["id"] in order else len(order)):
        fs = m.get("paths") or []
        mlines.append(f"- `{m['id']}`{': ' + m['purpose'] if m.get('purpose') else ''} (parts: "
                      + ", ".join(f"`{p}`" for p in (m.get("parts") or [])[:8]) + f"; {len(fs)} files, e.g. "
                      + ", ".join(f"`{f}`" for f in fs[:4]) + ")")
    nf = sum(len(r["files"]) for r in rows)
    rc = ws.receipt(analyze.owners.PHASE, uid) or {}
    again = ("\n### Your last check\n" + "\n".join(f"- {e}" for e in rc["errors"][:20]) + "\n"
             if rc and not rc.get("ok") and rc.get("errors") else "")
    return "".join([
        f"# Place test files in modules, batch `{uid}`\n\n",
        (f"Source repo: `{ws.source}`. The repo is split into modules, migrated one after the other in this order: "
        f"{' → '.join(f'`{m}`' for m in order)}. Each test file belongs to one module: a test to translate runs in "
        "that module's test round (placed in a module done too early, it fails until the code it calls is "
        "migrated); a kept suite's case (run as it is on the new build) is that module's own case in its mixed "
        "build, and its failures go to that module's fixers.\n\n"),
        (f"The {nf} files to place are in the {len(rows)} rows of `{analyze.owners.pdir(ws) / (uid + '.json')}`; a row of a folder "
        "holds the files of that folder whose code uses the same modules. Your job: for each file, the module whose "
        "code it checks. Do not edit any file, and do not build or run the source repo.\n"),
        ("\nEach row has the facts tak read (`facts`), no answer: `folder` the deepest folder with code above the "
         "files and `folder_code` how many code files of each module are in or under it; `uses` (when the analysis "
         "read it) per module, how many of its names the files' code uses, how many lines include its files, and a "
         "few of the names; `rounds` the split rounds that named these files. A folder of one module's code, or a "
         "test that uses one module's names only, often points at the answer, not always: read the files.\n"),
        ("\n### How\n"
        "- Read the test (a few of a folder's files), see what it calls or runs: functions, types, a program and its "
        "options. Find where that is defined in the source (grep).\n"
        "- The module whose code the test checks is the answer, not the one it only uses on the way (setup, "
        "printing, a shared base).\n"
        "- A kept suite's file that checks no module's code (it tests a part that is not migrated, or only the "
        "platform) is `none`, with its reason; a test to translate always has a module.\n"
        f"\nAnswer: `tak place assign <module|none> --files <file or folder/> [...] --why \"<what it checks, and why "
        f"that is this module's code>\" --name <name> --evidence <test file>:<line> <module file>:<line> --ws "
        f"{ws.root}` (`--match '<glob>'` instead of --files takes every file of your batch it matches; a folder "
        "ending in `/` takes the batch's files right in it). Every cited line holds the name as a whole word; one is "
        "a line of a file you place (where it calls the name), one a line of a file of the module (where its code "
        "has it); for `none`, a line of the test (its reason). A refused call records nothing and says why. You may "
        "place a file again to change your answer.\n"),
        "\n### Modules\n" + "\n".join(mlines) + "\n", again,
        (f"\nFinish: `tak verify place {uid} --ws {ws.root}` (ok once every file of the batch is placed).\n")])


def _suite_review(ws) -> str:
    by = {s["path"]: s for s in analyze.base.suites(ws.top) if isinstance(s.get("path"), str)}
    rows = []
    for p in analyze.suitereview.to_review(ws):
        s = by.get(p, {"path": p})
        rows.append(f"- `{p}` ({s.get('lang', '?')}; drives the code by: {s.get('drives', '?')}; strategy "
                    f"`{s.get('strategy', '?')}`): {str(s.get('reason', '')).strip()}"
                    + (f" (files: {', '.join(f'`{x}`' for x in analyze.base.suite_paths(s))})" if s.get("paths") else ""))
    return "".join([
        "# Review the test suites the analysis does not keep\n", _common(ws),
        f"\nThis run migrates {ws.profile.source.lang} code to {ws.profile.target.lang}. The analyst chose how each "
        f"test suite of the old repo is handled (`{analyze.base.tests_path(ws)}`). A kept suite (`keep` or `both`) runs as "
        "it is on the new code, with the old code's own answers: it is the strongest measure the run has. These "
        "suites are not kept:\n\n" + "\n".join(rows) + "\n\n"
        f"The rule the analyst was given: {analyze.base.KEEP_PRINCIPLE}\n\n"
        "For each suite, read its files, the code they call and the analyst's reason, then give a verdict:\n"
        "- `keepable`: the suite drives the code through an interface a layer can carry (functions it calls by "
        "name from a header or a module, the module's public classes and types, also checked by type or replaced "
        "by a test double, a command line, files, a port), so it can run as it is against the new "
        "code. Name that `interface`. A reason like \"the target cannot be called from the old language\" or \"the "
        "target's rules forbid foreign calls\" is no reason not to keep it.\n"
        "- `agree`: the suite cannot run against the new code: most of its tests read the old code's private state "
        "or functions the old build does not export (some such tests in a suite that mostly calls the interface "
        "make it `keepable`: they fail and are reported), it tests code that is dropped, it checks no answer of the code "
        "(a benchmark that only times it), or it needs what this machine and the repo cannot give (say which). A "
        "suite the run's spec says to translate or drop is `agree`.\n\n"
        f"Write `{analyze.suitereview.answer_path(ws)}`: `{{\"suites\": [{{\"path\", \"verdict\": \"keepable\" | \"agree\", "
        "\"interface\" (keepable), \"reason\"}]}`, one entry per suite above, its path as written above. Your "
        "`keepable` suites go back to the analyst once, with your words; the analyst decides.\n"
        "Do not edit any other file.\n"
        f"Finish: `tak verify analyze {analyze.suitereview.UID} --ws {ws.root}` must print \"ok\": true.\n"])


def _split(ws, bid: str, parts: list[str] | None = None, verify_cmd: str = "", last: dict | None = None) -> str:
    """One split round: one block over the budget and its direct parts (never the whole repo)."""
    ws = ws.top
    budget = int(ws.config["analyze"]["module_budget"])
    cap = int(ws.config["analyze"].get("max_deferred_names", 100))
    parts = parts if parts is not None else analyze.split.walk(ws)["rounds"].get(bid, [])
    last = last if last is not None else ws.receipt("analyze", analyze.split.round_uid(bid))
    verify_cmd = verify_cmd or f"`tak verify split {bid} --ws {ws.root}`"
    again = read_json(analyze.split.reopened_path(ws, bid), default={})
    inner, _ = analyze.links.part_links(ws, parts)
    graph = {p: {b for (a, b) in inner if a == p} for p in parts}
    _, comps = scc_condense(parts, graph)
    cycles = [sorted(c) for c in comps if len(c) > 1]
    order, back = analyze.split.backward_order(parts, inner)
    lines = sum(v["lines"] for v in analyze.links.part_stats(ws, parts).values())
    own = analyze.links.OWN
    draft = not H.off(ws)
    _offer_order(ws, order, back)
    return "".join([
        f"# Split round `{bid}`: group its parts into modules\n", _common(ws),
        f"\nThe code to migrate is migrated module by module, called modules first; after each module, the whole repo "
        "is built again with that module's new code in place of the old one (a mixed build), and all its tests run. "
        f"This round sees one block, `{bid}`: {len(parts)} parts, {lines} lines of code to migrate, over the module "
        f"budget ({budget} lines). Group its parts into modules where the code is least tied together. A group still "
        "over the budget is split again in a later round (tak does that); you never see the whole repo.\n\n"
        "## Rules\n"
        f"- A part is a folder (`dir/`), a folder's own files (`dir/{own}`), or one file.\n"
        "- A folder may be opened: list it in `open`, and its parts take its place in this round: its sub-folders "
        "with code and its own files, or, for a folder with no sub-folders, each of its files. Open a container "
        "folder (one that only holds independent things, like `ext/` or `plugins/`), or a folder whose files belong "
        "in different modules. Look first: `tak analyze links <dir> --ws " + str(ws.root) + "` shows a folder's "
        f"parts and their links, `tak analyze tree <dir> --ws {ws.root}` its tree.\n"
        "- Every part (after opening) is in exactly one group. Small parts: merge them with the part they belong "
        "with, or keep them alone; your call (there is no minimum size). Parts with no links between them may go "
        "together; say why in the group's `unlinked`.\n"
        "- No cycle between groups: parts that use each other go in one group, or one weak link waits to the end "
        f"(`deferred`, with the reason). The deferred links of this round may carry at most {cap} names in all "
        "(the names column below: functions, variables, types, macros the caller takes from the files of the "
        "called part it includes, or reaches through other files). Until the final wire, the moved code reaches "
        "each of them in the old code, "
        "so defer links that carry few names, not links with few include lines.\n"
        + ("- The links below are a draft: tak read them in the include / import lines with regexes. It misses "
           "what they were not written for (a call through a table of function pointers, a name built by a macro, "
           "code in a language with no profile): a file of one group that uses a file of another goes in "
           "`links_added`, with the lines of the `from` file that show it (tak checks they are there). A link of "
           "the draft that is no use (a comment, an include the build never takes) goes in `links_dropped`, with "
           "why. The links as you leave them make the edges, the cycles and the order.\n" if draft else
           "- tak has no draft of the links here (hints are off): read the code, and list every use of a file of "
           "one group by a file of another in `links_added`, with the lines of the `from` file that show it (tak "
           "checks they are there). These links make the edges between the modules, the cycles and the order, so "
           "a link left out is a module migrated before what it calls.\n") +
        "- The names are a draft: tak reads them with regexes (a word of the caller's code that the called part's "
        "interface files declare). A word can match without being a use of the called part's name: the caller's own "
        "local variable or function of that spelling, a field (`obj.init`), another library's name. Look at the "
        "links whose names look odd (common words like `get`, `init`, `next`; the column \"declared elsewhere too\": "
        "names other folders declare as well) and at the deferred ones: grep the word in the `from` group's code. "
        "A name the link does not carry goes in `not_carried`, with what the word is and the lines that show it; tak "
        "checks each line is a line of the `from` group's code holding it, and leaves the name out of the link (and "
        "of the deferred names). A C or C++ name the old build links comes "
        "back later anyway (its objects are read after this step).\n"
        "- One group holding every part says the block cannot be split: give `over_budget_reason`.\n"
        "- `order` (optional): your groups, called first; a group comes after every group it uses over a link "
        "that does not wait. Left out, tak orders them by the links.\n"
        "- tak works out the names that cross each edge from the code (and the names you give on an added link).\n\n"
        "## The parts and their links (from the include/import lines)\n\n",
        analyze.links.links_table(ws, parts),
        "\nCycles among the parts (each must end up inside one group, or be cut by a deferred link): "
        + ("; ".join(", ".join(f"`{x}`" for x in c) for c in cycles) if cycles else "none") + "\n\n",
        ("## Answer\n\n"
        f"Write `{analyze.split.answer_path(ws, bid)}`:\n\n"
        "```json\n"
        '{"open": ["<container folder>/"],\n'
        ' "groups": [{"id": "core", "parts": ["main/", "lib/"], "purpose": "what it does",\n'
        '             "reason": "why these parts go together", "confidence": "high|medium|low",\n'
        '             "over_budget_reason": "only when one group holds every part",\n'
        '             "unlinked": "only when its parts do not use each other: why together",\n'
        '             "tests": ["only when tak cannot tell from the includes: test files or folders"]}],\n'
        ' "deferred": [{"from": "<group id>", "to": "<group id>", "reason": "why it can wait", "confidence": "low"}],\n'
        ' "not_carried": [{"from": "<group id>", "to": "<group id>", "name": "<a name of that link>",\n'
        '                  "why": "what the word is in the from code and why it is not the to group\'s name",\n'
        '                  "at": ["<file of the from group>:<line>"]}],\n'
        ' "links_added": [{"from_file": "<a file of one group>", "to_file": "<a file of another>",\n'
        '                  "at": ["<from_file>:<line>"], "why": "how it uses it, and why the draft missed it",\n'
        '                  "names": ["<optional: the names it uses>"]}],\n'
        ' "links_dropped": [{"from": "<group id>", "to": "<group id>", "why": "what the draft read, and why it is no use"}],\n'
        ' "order": ["<group id, called first>", "..."]}\n'
        "```\n\n"
        f"Ids: lower case letters, digits and `_`, new (not used by another round; one group holding every part may "
        f"keep this block's id, `{bid}`). Give every choice a reason and a "
        "confidence (low when you guess: a human checks those first).\n"),
        last_failed(last),
        f"\nThis round passed before; after the names were read again ({again['at']}) its answer no longer passes: "
        f"{again['errors']}. The old answer is in `{analyze.split.answer_path(ws, bid)}`: fix it.\n" if again else "",
        (f"\nThe source repo is `{ws.source}`: read it, never build, run or change it.\n"
        f"Finish: {verify_cmd} must print \"ok\": true; fix what it lists.\n")])
