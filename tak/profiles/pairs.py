"""Language profiles, composed per run from folders of the kit's profiles/ (or of TAK_PROFILES_DIR):

  langs/<lang>/lang.toml            [source]: facts about one source language (no target in mind); what the language
                                    is in both roles (lexical, idiom, coverage, error_kind, the [semantics] card) and
                                    [syntax], its parser's grammar (tak/core/syntax.py)
  langs/<lang>/syntax.scm           the parser's queries: imports, declared names, test cases, items
  targets/<target>/target.toml      [target]: facts about the target language, same for every source (what the
                                    language is: its lang.toml); [sample]: a small program of it (Target.sample)
  targets/<target>/RULEBOOK.md      rules for every source; prompts/<phase>.md: per-phase notes
  bridges/<lang>-<target>/RULES.md  only how this source maps to this target; prompts/<phase>.md

These files are the only place language facts live: file extensions, build/check/test commands, output
parsers, the queries that read the code, stub markers and forbidden patterns. A run may add its own spec (`tak init --spec`), read last.
Adding a source language = copy langs/_template and bridges/_template and fill them in.
A language the kit has no profile for is drafted in the run (tak/phases/analyze/drafts.py): the same files under the
workspace's .tak/rules/ (`drafts`). The kit's own (hand-written or promoted) files win over a draft.

This file holds the fields of a profile (Language, Side, Target, Profile) and the finding and loading of a pair.
Around it, each a layer that imports only the ones before it: folder.py (which profiles folder a command reads: the
kit's, or a run's own copy), cards.py (the small cards of the same folder: boundaries/, builds/, grammars/,
providers/), profilecheck.py (what is wrong with a profile's tables), then this file.
"""

from __future__ import annotations

import dataclasses
import re
import shlex
from dataclasses import dataclass, field
from pathlib import Path

from tak.core import lexical, syntax
from tak.core.util import PLUGIN_ROOT, TakError
from tak.profiles import folder, profilecheck

PRECEDENCE = "spec > bridge > target when they disagree"


SKIP_WORDS = ("skip", "skipped", "skipping", "ignored", "pending", "xfail")


@dataclass
class Language:
    """What a language is, the same as a source and as a target: its name, file endings, build and tools, how
    its code is read (lexical, the parser) and the texts the agents read about it (idiom, coverage, error_kind,
    its [semantics] card). A target reads these from the lang.toml of its language (_target_file)."""
    lang: str
    exts: list[str] = field(default_factory=list)          # file endings (a language with no profile: the endings
                                     # the analysis gives it, tak/source/analyze/langs.py endings)
    build: str = ""
    tools: list[str] = field(default_factory=list)          # commands the source side needs (doctor checks them)
    lexical: dict = field(default_factory=dict)     # what is a comment and a string here: line and block comments,
                                     # nesting, the forms of string, characters (tak/core/lexical.py); empty: none is
                                     # known, so nothing is read as a comment or a string
    loc_exclude: list[str] = field(default_factory=list)    # globs left out of line counts (vendored, generated)
    run_env: dict = field(default_factory=dict)              # the environment every command of this side runs with
                                     # (Python: PYTHONHASHSEED=0, so a program prints the same twice)
    semantics: dict = field(default_factory=dict)   # the language's card (file table [semantics]): what it does, one
                                     # text per heading of the bridge template; two cards make a bridge (drafts.py)
    syntax: dict = field(default_factory=dict)      # the language's parser (lang.toml table [syntax] and the
                                     # syntax.scm next to it, tak/core/syntax.py); "dir": that folder. A target
                                     # reads its language's lang.toml
    coverage: str = ""               # how a program of this language is built with its coverage tool and how the
                                     # lines (or functions) that ran are printed: the harness's "reach"
    error_kind: str = ""             # how a driver prints the kind of an error (the class, type, variant or code a
                                     # caller can tell apart), so two drivers print the same word for it
    idiom: str = ""                  # how code of this language is usually written (its own types, errors,
                                     # collections, ownership; where it allows the low-level way): a hint in the
                                     # plan and implement briefs when it is the target


@dataclass
class Side(Language):
    keywords: list[str] = field(default_factory=list)       # reserved words: never the name of a free function or a
                                     # type of the code, so never a name its tests call (a member may take one: JS
                                     # `map.delete()`; tak/units/testuse.py, kept_callers, tak/boundary/publicapi.py)
    tests: list[str] = field(default_factory=list)          # globs (relative to repo root)
    codewiki_include: str = ""                               # passed to `codewiki generate -i`
    # third-party dependency scan + probes (source side; see tak/source/depscan.py, tak/source/deps.py)
    manifests: list[str] = field(default_factory=list)      # globs of dependency manifests (pyproject.toml, ...)
    import_scanner: str = ""         # python_ast (Python's own parser) | c_include (the parser; the dependency scan
                                     # reads the build files' -l libraries) | syntax (the parser, tak/core/syntax.py);
                                     # empty: syntax when the language has a [syntax] grammar, else not read
                                     # (scanner_of)
    import_local: str = ""           # an import whose name it matches is the repo's own code (e.g. '^[./]')
    name_fold: str = ""              # characters a name read by local_names_from turns into `_` in the code's imports
                                     # (Rust: "-": package tiny-calc is `use tiny_calc`)
    import_roots: list[str] = field(default_factory=list)   # folders a path-like import starts under (a file's
                                     # import name is its path without the first of these it starts with: Ruby, Dart
                                     # `lib/`; Maven-style `src/main/kotlin/`; Python, Rust `src/`); empty: only the repo root
    build_files: list[str] = field(default_factory=list)    # globs of the build and project files of this language's
                                     # code (Cargo.toml, *.gemspec, build.sbt): the analysis lists them as build files
    write_call: str = ""             # regex of a call that writes a file (Python `.write_text(`, Go `os.Create(`):
                                     # the analysis lists the files that make one (a program's output files)
    local_names_from: list[dict] = field(default_factory=list)  # [{file, regex, root?}]: names (one group) read
                                     # from repo files; an import that is one of them, or starts with one + '/', is
                                     # local. `root`: the folder (or file) beside the manifest the name stands for
                                     # ("." its own folder: go.mod; Dart's `lib`): the rest of the import is a path
                                     # from it. With none the name is itself a path under the manifest's folder and
                                     # its import_roots (Python's package, Ruby's gem)
    stdlib: list[str] = field(default_factory=list)         # extra stdlib module/header names
    stdlib_regex: str = ""           # regex scanner: an import it matches is the standard library
    package_regex: str = ""          # regex scanner: one group = the package an import belongs to
                                     # (used when no declared package is a prefix of the import)
    manifest_deps: list[dict] = field(default_factory=list)  # regex scanner: declared packages, each
                                     # {glob, json_keys = {key = dev}} (keys of those JSON objects) or {glob, regex,
                                     # dev, block?} (block: names only inside its group 1, a TOML table or YAML map)
                                     # or {glob, regex, dev = false} (one group per name)
    skip_dirs: list[str] = field(default_factory=list)      # folder names (no dot: those are never read) a dependency
                                     # scan of this language does not read: environments, installed packages, build
                                     # output (Python: venv, site-packages; JS: node_modules); even when one holds
                                     # real code
    import_aliases: dict = field(default_factory=dict)      # import name -> the package that has another name (Python:
                                     # yaml -> PyYAML); the longest dotted prefix of an import wins; others are
                                     # found from the manifests, else read as written
    dev_words: list[str] = field(default_factory=list)      # words in a manifest's file name that make what it
                                     # lists dev-only (Python requirements-dev.txt: dev, test, lint, doc)
    env_setup: str = ""              # installs the source's packages: {env} venv dir, {src} scratch copy, {kit}
                                     # the kit's folder (its scripts/)
    installed: list[str] = field(default_factory=list)      # where env_setup puts the installed packages' own
                                     # code: globs under {env} (Python: {env}/lib/python*/site-packages); the
                                     # first that exists is read as the packages' source (deps: a slice to translate)
    env_refresh: str = ""            # cheap: puts back what env_setup made that a later install can undo (JS: the
                                     # packages' own node_modules links); prints a line when it had to; {env} {src}
                                     # {kit}
    probe_run: str = ""              # runs one probe: {env} {file} {tmp} {flags}; empty = probes skipped. cwd = {tmp},
                                     # the case's folder with its files: build or install in a subshell `( cd {env} && ..)`,
                                     # never `cd` before the program itself
    setup_error: str = ""            # regex on a failed source run's output: the program never reached its own
                                     # code (a module or package of the run could not be found or loaded, a
                                     # snippet that did not compile). Such a run is a broken setup, never the
                                     # expected output of an acceptance case (JS: MODULE_NOT_FOUND)
    skip_words: list[str] = field(default_factory=list)
                                     # words (whole, any case) a test runner prints when it skips a test and still
                                     # exits as a pass (empty: SKIP_WORDS): a line with one, printed by many
                                     # cases that passed on the source, is asked about (tak/testing/keptskip.py)
    caller_use: str = ""             # what code that calls a library in this language does with the library's
                                     # objects besides calling them (assign or delete a member, subclass, keep an
                                     # object and expect the same one back): a hint for the differential test's
                                     # source driver when old-language code still calls the new code; empty: none
                                     # was measured for the language
    in_faces: list[dict] = field(default_factory=list)      # [[source.in_faces]] {way, summary}: how code of this
                                     # language (a kept test suite, a module still in it) calls code of another
                                     # language: link C symbols, import a native module, ... A pair's layer is one of
                                     # these matched with an out face of the target by the same `way` word (# a hint: the boundary-designer's brief, faces_of)
    test_list: dict = field(default_factory=dict)            # the source's runner lists the tests it sees in the
                                     # test files, without running them, as the draft of their cases
                                     # (tak/testing/translated/sourcelist.py): {"cmd": ({env} {src} {kit} {files}), "setup":
                                     # (optional, once: what the runner needs that env_setup does not install),
                                     # "targets": (go: import path<TAB>folder of each package), "only": (optional:
                                     # a regex a file's text must match to be given to it), "parser":
                                     # node_list_junit | cmd:<reader>}; runs in the copy of the source
                                     # (.tak/deps/source_env/src). A file it does not list falls to the parser's
                                     # @test.name (a hint)
    # acceptance tests of a library source (see tak/testing/acceptance/)
    dependents: str = ""             # prints JSON lines {repo, url|path, stars} of repos that use {pkg}
    entry_hints: list[dict] = field(default_factory=list)   # [{glob, regex?}]: files that show the repo has
                                     # programs (a match, or the file itself when no regex)
    import_form: str = ""            # how other code names one of the repo's files: dotted (a/b.py -> a.b) |
                                     # basename (a/b.h -> b.h) | path (a/b.js -> a/b) | dir (a/b.go -> a); default basename
    import_exts: list[str] = field(default_factory=list)    # the files other code names that way (default: exts)
    index_stem: str = ""             # the file that stands for its folder in dotted/path names (__init__, index)
    import_sep: str = ""             # what joins the parts of a name of another file, where it is no `.` and no `/`
                                     # (Rust `a::b::c`): read as `.` (tak/source/analyze/names.py resolve)
    import_self: list[str] = field(default_factory=list)    # first parts of such a name that stand for the package's
                                     # own root and name no folder (Rust `crate`): left out of the path
    system_decls: str = ""           # prints the platform's own declarations (the standard library, POSIX) as code
                                     # the parser reads (its @decl captures): a name it declares is the system's, not a link between
                                     # modules, even where a repo file declares it again (a Windows getpid);
                                     # {headers}: the standard headers tak knows (C's, and `stdlib`). Empty: none
                                     # (tak/source/analyze/names.py system_names)
    embedded: list[dict] = field(default_factory=list)      # [{exts, tool, detect}]: input files of a code
                                     # generator that hold code of this language in their rules (C: bison .y, re2c
                                     # .re): code to migrate, in this language; tool: the generator the old build
                                     # runs; detect: a regex for it in the build rules (re2c runs php-src's .l)
    native_build: str = ""           # how code that stays in this language is built next to the target (role
                                     # `boundary`, a native group): cc; empty: it cannot stay
    # how a linker sees the names this language declares (tak/boundary/linkage.py): an edge between modules is of a boundary
    # kind that carries every linkage of its names (boundary.toml `linkages`)
    linkage: str = ""                # the linkage of a name this language declares: c (the name as it is) | cpp
                                     # (mangled: classes, methods, overloads); empty: none the boundaries care for
    mangled_regex: str = ""          # an object file's symbol of this language's linkage (C++: `_Z...`)
    demangle: str = ""               # a command that reads symbols on stdin and prints them readable, one a line
    # what a differential test reaches (tak/testing/diff/reach.py): words for the harness-builder,
    # a hint, never run by tak as they are
@dataclass
class Target(Language):
    manifest: str = ""               # the package's manifest, a path from the target root (Cargo.toml,
                                     # src/main/java/module-info.java); the dependency checks read every file of
                                     # that name
    manifest_metadata: bool = True   # the manifest holds the package's metadata (description, licence, links): the
                                     # materials phase copies it there from the source's build files (not go.mod,
                                     # module-info.java)
    module_dir: bool = False         # a module file x.rs keeps its submodules in the folder x/ (plan ownership)
    check: str = ""                  # whole-workspace check, machine-readable diagnostics
    check_scope: str = ""            # optional {scope} placeholder
    diagnostics: str = "text"        # how check/build output is read: regex (diag_regex) | cmd:<a command
                                     # printing [{file, line, level, text}], tak/run/recipe.py> | text (blocks
                                     # with the word "error": a guess, never a unit's error; tak/run/build.py)
    diag_regex: str = ""             # diagnostics = regex: one diagnostic per matching line (named groups file, line,
                                     # text; level optional), indented lines after it belong to it (tak/run/build.py)
    diag_levels: dict = field(default_factory=dict)          # the words of diag_regex's `level` group that are an
                                                             # error or a warning ({"error": [...], "warning": [...]},
                                                             # default ["error"], ["warning"]); any other word (tsc's
                                                             # `message`) is a note: neither
    test_build: str = ""
    test: str = ""
    test_parser: str = ""            # junit (JUnit XML) | cmd:<a command that reads the runner's stdout and prints
                                     # the common form, tak/run/recipe.py: a recipe's, or the kit's script beside
                                     # the profile, {target_dir}/runner/...);
                                     # empty: no reader, a round is not read (never "0 tests")
    test_path: list[str] = field(default_factory=list)       # [regex, replacement]: turns a test's path as the
                                                             # runner reports it (relative to the target root) into
                                                             # the test file the agents edit (TS: the compiled
                                                             # .tak-test/x.test.js -> x.test.ts)
    test_env: dict = field(default_factory=dict)
    test_filter: dict = field(default_factory=dict)          # runs some tests only: {"one": a filter of one test
                                                             # ({path}: its test file
                                                             # as the results say, {name}, {leaf_re}: the
                                                             # last part of a nested name as a regex), "join":
                                                             # between two, "arg": ({expr}, {qexpr}: it shell-quoted)
                                                             # put where `test` says {filter}, else at its end}; none:
                                                             # the whole `test` command runs
                                                             # (tak/testing/translated/testcmd.py filter_arg)
    stub_markers: list[str] = field(default_factory=list)
    fmt_fix: str = ""                # formats the code files {files} (shell-quoted, from the target root) the
                                     # language's own way, in place: `gofmt -w {files}`; tak runs it on every code
                                     # file before each test round (tak/testing/target/fmt.py); empty: the language has no
                                     # standard formatter. A hint: a contract's format check still routes back
    forbidden: list[str] = field(default_factory=list)       # regexes that must not appear in production code
    forbidden_raw: list[str] = field(default_factory=list)   # the same, on the text as written: comments that
                                                             # change what the compiler checks (TS: @ts-nocheck)
    red_flags: dict = field(default_factory=dict)            # name -> regex, counted in the run log
    red_flag_cmds: dict = field(default_factory=dict)        # name -> {cmd, count?, timeout?}: commands run in
                                                             # target/ for the run log (see runlog.command_flags)
    test_globs: list[str] = field(default_factory=list)      # where translated tests live
    test_list: dict = field(default_factory=dict)            # the runner lists the tests it sees, without running
                                                             # them: {"cmd": ({scope}: what to list), "targets": a
                                                             # command whose output tells which file each test
                                                             # binary or package is (or which files a round runs),
                                                             # "parser": node_list_junit | junit_list |
                                                             # cmd:<reader>}; the translated
                                                             # tests' names are checked against it
                                                             # (tak/testing/translated/testmap.py). None: each name of a
                                                             # map is looked for where tests are defined
    gitignore: list[str] = field(default_factory=list)
    binaries: str = ""               # glob (relative to target root) of built executables
    out_dir: str = "target"          # the folder the target's builds write into (Rust: target, Go: bin), relative to
                                     # the target root: never code to check; kept suites get it as $TAK_TARGET_DIR
    out_dir_env: str = ""            # an environment variable that moves it when set (Rust: CARGO_TARGET_DIR)
    skip_dirs: list[str] = field(default_factory=list)       # folders, at any depth, that hold no code of the
                                                             # translation (TS: node_modules, installed packages)
    tool_build: str = ""             # builds a helper program of its own crate ({dir}: its folder, {name}: its
                                     # package, {target_dir}): a code generator rewritten in the target (tak/units/gen.py)
    tool_run: str = ""               # the command that runs it (same placeholders)
    tool_archive: str = ""           # a glob of the static library a native group's crate builds from the code that
                                     # stays in its language (same placeholders; tak/boundary/native.py checks its symbols)
    snippet_run: str = ""            # runs one acceptance snippet: {target} {file} {name} {tmp}; cwd = {tmp}, the case's
                                     # folder with its files: build in a subshell `( cd {target} && ..)`, never `cd` before
                                     # the program itself (it would read and write the target repo: tak verify target)
    snippet_file: str = ""           # where an acceptance snippet's code goes in the target tree ({id}, the only
                                     # name in it: Go examples/acc_{id}/main.go)
    example_files: dict = field(default_factory=dict)   # a bridge example: the files of a throwaway project
                                     # that builds and runs one program of this target (Cargo.toml, go.mod...)
    example_file: str = ""           # where the example's code goes in that project (Rust: src/main.rs)
    example_run: str = ""            # builds and runs it, program output on stdout: {dir} {file}
    # third-party dependencies (target side)
    packages: dict = field(default_factory=dict)   # [target.packages]: the draft of the recipe's `packages` command
                                     # {cmd, reader, files}: lists the packages the code uses (tak/run/targetpkgs.py
                                     # list_packages; the allowed-packages and std_only checks); a frozen recipe's
                                     # own (or none) is put over it. A reader the kit ships beside the profile
                                     # (packages/<tool>.py) is named in cmd with {target_dir}
    spike_template: str = ""         # a hint only, shown in the dep-resolver's brief: the build file of a small spike
                                     # project of this target ({name} {deps}); the agent writes the whole project
    spike_env: dict = field(default_factory=dict)            # the draft of the recipe's `fetch.env`: env of a
                                     # spike's fetch and build; {deps} = .tak/deps
    spike_install: str = ""          # the draft of the recipe's `fetch.cmd`: fetches the packages a new project's
                                     # build file names (npm install), run in a spike's folder before its build
    crate_use_regex: str = ""        # use of a crate in code: {crate} = escaped lib name
    pkg_word: str = "package"        # what the text people read calls one of its packages (Rust: crate)
    lockfile: str = ""               # the file that pins the resolved packages (Cargo.lock)
    std_only_rule: str = ""          # a std_only run (config): what agents may use instead of packages
    std_only_native: str = ""        # a std_only run: how a native group's crate builds its code without a
                                     # package (the build script runs the compiler itself); empty: the usual way
    symbols: dict = field(default_factory=dict)              # {cmd, parser}: the items the code defines, as the
                                     # language's own tool sees them (tak/testing/target/symbols.py; cmd: {target_dir} the
                                     # profile's folder, {out} a folder to write into; parser: one of
                                     # symbols.PARSERS); the checks of defined items read it first, the parser
                                     # (the language's syntax.scm) for a file it does not hold or a failed run
    grammar_tools: list[str] = field(default_factory=list)   # the parser and lexer generators the target's build can
                                     # run (cards in profiles/grammars/<tool>/tool.toml): a grammar file of the
                                     # source is rewritten for one of the same kind, the first one listed the default
                                     # (tak/units/grammar.py)
    manifest_names: list[str] = field(default_factory=list)  # dotted keys of the manifest that name the package (Cargo:
                                     # package.name, lib.name; .toml or .json): in a mixed build each must be the
                                     # module's name (tak/phases/build/plancheck.py crate_name_problems); none = not checked
    manifest_name_fold: str = ""     # characters the build treats as `_` when it turns the package name into the name
                                     # tak links (Cargo: "-")
    layout: dict = field(default_factory=dict)   # the C export layer of a module moved to this target and the file tak
                                     # writes there to check what C reads from memory (tak/boundary/layout.py); keys
                                     # in profilecheck.LAYOUT_KEYS; empty = this target has no such layer yet, tak
                                     # writes none
    out_faces: list[dict] = field(default_factory=list)   # [[target.out_faces]]: how code of another language calls
                                     # code of this one (C symbols in a library, a Python module, ...), keys in
                                     # profilecheck.FACE_KEYS. The face whose `way` names a card
                                     # (profiles/boundaries/<way>) is that card's target half (cards.load_boundary);
                                     # empty = the boundary-designer finds the way
    gen_out_ext: str = ""            # the file ending of what a code generator rewritten in the target writes for
                                     # its modules: `--emit <target>` writes <out>/<input>.<gen_out_ext> (tak/units/gen.py)
    generator: dict = field(default_factory=dict)   # [target.generator]: how a module's build uses that generator
                                     # (keys in profilecheck.GENERATOR_KEYS); needed when gen_out_ext is set
    sample: dict = field(default_factory=dict)   # the file's table [sample] (not [target]): a small program of the
                                     # target; the recipe drafted from this profile carries part of it
                                     # (tak/run/recipe.py sample_of), `tak verify target` tries the profile on it

    def fold(self, name: str) -> str:
        """A package's name as the target's build turns it into the name code and files use: each character of
        `manifest_name_fold` becomes `_` (Cargo: `foo-bar` is `foo_bar`); with none, as it is."""
        return "".join("_" if c in self.manifest_name_fold else c for c in name)


def fill_readers(prof) -> None:
    """A reader or runner the kit ships beside a profile (profiles/targets/<t>/runner/ and packages/,
    profiles/langs/<l>/runner/) is named in it with {target_dir} or {kit}: in a reader (cmd:<command>), the packages
    command, a spike's fetch, the build commands, a snippet's run, and the test and list commands. Filled here, once,
    so every place that runs one, and the recipe drafted from the profile, has the script's path: the recipe-writer
    reads no name only the profile knows. The commands a shell runs whole (build, test, list, a snippet's run) get
    the folder shell-quoted, as tak/testing/translated/testcmd.py test_command fills it."""
    vals = {"kit": str(PLUGIN_ROOT), "target_dir": str(prof.target_dir)}
    quoted = {"kit": shlex.quote(str(PLUGIN_ROOT)), "target_dir": shlex.quote(str(prof.target_dir))}
    t = prof.target
    if t is not None:
        def plain(cmd: str, v: dict = vals) -> str:
            return folder.filled("cmd:" + cmd, v).removeprefix("cmd:")
        pk = t.packages
        if isinstance(pk, dict) and isinstance(pk.get("cmd"), str):
            pk = {**pk, "cmd": plain(pk["cmd"])}
        tl = dict(t.test_list or {})
        if tl.get("parser"):
            tl["parser"] = folder.filled(tl["parser"], vals)
        for k in ("cmd", "targets"):
            if isinstance(tl.get(k), str):
                tl[k] = plain(tl[k], quoted)
        prof.target = dataclasses.replace(
            t, test_parser=folder.filled(t.test_parser, vals), diagnostics=folder.filled(t.diagnostics, vals),
            test=plain(t.test, quoted) if isinstance(t.test, str) else t.test,
            check=plain(t.check, quoted), build=plain(t.build, quoted), snippet_run=plain(t.snippet_run, quoted),
            test_list=tl if t.test_list else t.test_list, packages=pk, spike_install=plain(t.spike_install))

    def with_kit(s):
        """A source side whose list parser names the kit ({kit}), with the path filled; any other as it is."""
        if s is None or not (s.test_list or {}).get("parser"):
            return s
        parser = folder.filled(s.test_list["parser"], {"kit": str(PLUGIN_ROOT)})
        return dataclasses.replace(s, test_list={**s.test_list, "parser": parser})
    prof.source, prof.own = with_kit(prof.source), with_kit(prof.own)
    prof.also = [with_kit(s) for s in prof.also]


@dataclass
class Profile:
    source: Side
    target: Target
    target_dir: Path
    bridge_dir: Path
    spec_path: Path | None = None
    drafted: list[str] = field(default_factory=list)        # languages whose profile or bridge is a draft
    pending: bool = False                                   # the source language's profile is not drafted yet
    bridge_pending: bool = False                            # no bridge file yet: the run composes it from two cards
    also: list[Side] = field(default_factory=list)          # more source languages (a mixed module), each with
    also_bridges: list[Path] = field(default_factory=list)  # its bridge
    own: Side | None = None                                 # the main language alone (source holds them all)
    decisions: list[dict] = field(default_factory=list)     # the lang.toml's [[decisions]] (every source language's,
                                                            # by id): what ROOT's plan answers once for the whole
                                                            # program (tak/units/decisions.py)
    notes: list[str] = field(default_factory=list)          # what the loader left out of a profile (a key it does
                                                            # not know, a field that fails its check): read as empty

    def __post_init__(self):
        fill_readers(self)

    @property
    def sides(self) -> list[Side]:
        """Every source language of this profile, each with only its own facts: the main one first."""
        return [self.own or self.source, *self.also]

    @property
    def name(self) -> str:
        return f"{self.source.lang}-{self.target.lang}"

    def side(self, name: str) -> Side:
        """The target for "target", else the source."""
        return self.target if name == "target" else self.source

    def _layers(self) -> list[tuple[str, Path]]:
        return [("target", self.target_dir), ("bridge", self.bridge_dir), *(("bridge", b) for b in self.also_bridges)]

    def prompt(self, name: str) -> str:
        """Per-phase notes of every layer that has them, each under its own heading, target first."""
        parts = []
        for layer, d in self._layers():
            p = d / "prompts" / f"{name}.md"
            txt = p.read_text().strip() if p.exists() else ""
            if txt:
                parts.append(f"### {layer} ({d.name})\n{txt}")
        return "\n\n".join(parts)

    @property
    def rule_files(self) -> list[Path]:
        """The kit's rule files (notes for the agents, a hint: tak/run/hints.py), then the run's spec (the user's
        requirement), in reading order (later ones win, see PRECEDENCE)."""
        return self.rule_notes + self.spec_files

    @property
    def rule_notes(self) -> list[Path]:
        """The kit's rule files: the target's RULEBOOK.md and each bridge's RULES.md (hints)."""
        fs = [self.target_dir / "RULEBOOK.md", self.bridge_dir / "RULES.md", *(b / "RULES.md" for b in self.also_bridges)]
        return [f for f in fs if f.exists()]

    @property
    def spec_files(self) -> list[Path]:
        """The run's spec (`tak init --spec`): the user's words, a requirement."""
        return [self.spec_path] if self.spec_path and self.spec_path.exists() else []


def lang_folders(drafts: Path | None = None) -> dict[str, str]:
    """A source language (the `lang` of a lang.toml) -> its folder of langs/ (the kit's, then the drafts')."""
    out = {}
    for base in (folder.profiles_dir(), *([drafts] if drafts else [])):
        for name in folder.names("langs", "lang.toml", base):
            try:
                out.setdefault(folder.read_toml(folder.lang_toml(name, base)).get("source", {}).get("lang", name), name)
            except TakError:
                continue
    return out


def has_profile(lang: str, drafts: Path | None = None) -> bool:
    return _lang_file(lang, drafts, False) is not None


def has_bridge(lang: str, target: str, drafts: Path | None = None) -> bool:
    """The kit can translate this language to the target (a language with a profile and no bridge, asm, can only
    stay as it is: role `boundary`)."""
    return _bridge(lang, target, drafts, False) is not None


def bridge_headings() -> list[str]:
    """The headings of a bridge's RULES.md (profiles/bridges/_template), in order; none when the kit has no template
    (a run with hints off: its copy of the profiles has no bridges)."""
    f = folder.profiles_dir() / "bridges" / "_template" / "RULES.md"
    return re.findall(r"(?m)^## (.+)$", f.read_text()) if f.is_file() else []


def scanner_of(side) -> str:
    """How a language's imports are read: the profile's `import_scanner` (python_ast: Python's own parser;
    c_include: the parser, an include of no file and no standard header named by its first folder); `syntax` (the language's
    parser, tak/core/syntax.py) when it has a [syntax] grammar; else "" (not read: the kit does not guess a
    reader from the file endings)."""
    syn = getattr(side, "syntax", None) or {}
    return getattr(side, "import_scanner", "") or ("syntax" if isinstance(syn, dict) and syn.get("grammar") else "")


def semantic_keys() -> list[str]:
    """The keys of a [semantics] card: the first word of each bridge heading (Memory & ownership -> memory, I/O &
    output format -> io). One source: the template, so a new heading asks every card for a new key."""
    return [re.sub(r"\W", "", h.split()[0]).lower() for h in bridge_headings()]


def semantics_problems(sem: object) -> list[str]:
    """What is wrong with a [semantics] card: a key missing, a key the template has no heading for, a text empty."""
    if not isinstance(sem, dict) or not sem:
        return ["has no [semantics] card"]
    keys = semantic_keys()
    bad = [f"[semantics].{k} is missing" for k in keys if k not in sem]
    bad += [f"[semantics].{k} is not a key (one of {', '.join(keys)})" for k in sem if k not in keys]
    bad += [f"[semantics].{k} must be a text" for k in keys if k in sem and not (isinstance(sem[k], str) and sem[k].strip())]
    return bad


def _card(f: Path) -> dict:
    return folder.read_toml(f).get("semantics", {})


def card_problems(lang: str, target: str) -> list[str]:
    """Why the kit cannot compose the bridge lang -> target from two cards (empty: it can). A language's card is in
    its lang.toml, the target's too (one card per language)."""
    out = []
    for f in (folder.lang_toml(lang), folder.lang_toml(target)):
        if f.exists():
            out += [f"{f.relative_to(folder.profiles_dir().parent)} {p}" for p in semantics_problems(_card(f))]
    return out


def composable(lang: str, target: str) -> bool:
    """A bridge for this pair can be composed in the run: the kit has the source profile, and both cards are whole."""
    return folder.lang_toml(lang).exists() and folder.target_toml(target).exists() \
        and folder.lang_toml(target).exists() and not card_problems(lang, target)


def _kit_or_draft(kit: Path, draft: Path | None, prefer_draft: bool, marker: str = "") -> Path | None:
    """The kit's file or the run's draft of it, whichever is there: the kit's first, unless `prefer_draft`.
    `marker`: the two are folders, and one is there when it holds this file."""
    order = [draft, kit] if prefer_draft else [kit, draft]
    return next((p for p in order if p and (p / marker if marker else p).exists()), None)


def _lang_file(lang: str, drafts: Path | None, prefer_draft: bool) -> Path | None:
    return _kit_or_draft(folder.lang_toml(lang), folder.lang_toml(lang, drafts) if drafts else None, prefer_draft)


def syntax_table(raw: dict, lf: Path | None) -> dict:
    """A lang.toml's [syntax] table and the folder its syntax.scm is in (tak/core/syntax.py)."""
    t = raw.get("syntax", {}) if isinstance(raw.get("syntax", {}), dict) else {}
    return {**t, "dir": str(lf.parent)} if lf is not None else {}


def _bridge(lang: str, target: str, drafts: Path | None, prefer_draft: bool) -> Path | None:
    name = f"{lang}-{target}"
    return _kit_or_draft(folder.profiles_dir() / "bridges" / name, drafts / "bridges" / name if drafts else None,
                         prefer_draft, "RULES.md")


def _target_file(target: str, tf: Path, notes: list[str] | None = None, drafts: Path | None = None) -> Target:
    """A target's profile, or none: a target the kit has no profile for runs with no hint of it (its name only);
    its commands and file endings come from the run's recipe (tak/run/recipe.py)."""
    t = Target(lang=target, exts=[]) if not tf.exists() else \
        _lenient(Target, folder.read_toml(tf).get("target", {}), target, tf,
                 lambda t: profilecheck.target_problems(t, tf), notes if notes is not None else [])
    if tf.exists() and isinstance(s := folder.read_toml(tf).get("sample"), dict):
        t.sample = s
    return _shared(t, target, drafts)


SHARED_TEXTS = ("lexical", "idiom", "coverage", "error_kind")   # a target's, from its language's lang.toml


def _shared(t: Target, target: str, drafts: Path | None = None, kit: Path | None = None) -> Target:
    """A target with what its language is in both roles, read from its lang.toml (the kit's, else a run's draft):
    the comment and string table, the texts the agents read (idiom, coverage, error_kind), the [semantics] card and
    the parser. One copy per language: two had drifted apart (kotlin, scala, ts). `kit`: the profiles folder the
    target.toml is in (else the run's)."""
    own = folder.lang_toml(target, kit) if kit is not None else None
    lf = own if own is not None and own.is_file() else _lang_file(target, drafts, False)
    try:
        raw = folder.read_toml(lf) if lf is not None else {}
    except TakError:
        raw = {}
    src = raw.get("source", {}) if isinstance(raw.get("source", {}), dict) else {}
    for k in SHARED_TEXTS:
        if not getattr(t, k) and src.get(k) and (k != "lexical" or not lexical.problems(src[k])):
            setattr(t, k, src[k])
    t.semantics = raw.get("semantics", {}) if isinstance(raw.get("semantics", {}), dict) else {}
    t.syntax = syntax_table(raw, lf)
    return t


def pending_profile(source_lang: str, target: str, drafts: Path, spec: Path | str | None = None) -> Profile:
    """The profile of a language that is to be drafted: the target's facts, no source facts yet."""
    tf, notes = folder.target_toml(target), []
    tgt = _target_file(target, tf, notes, drafts)
    return Profile(source=Side(lang=source_lang, exts=[]), target=tgt,
                   target_dir=tf.parent, bridge_dir=drafts / "bridges" / f"{source_lang}-{target}",
                   spec_path=Path(spec) if spec else None, drafted=[source_lang], pending=True, notes=notes)


def target_gitignore(lang: str) -> list[str]:
    """The ignore lines of this language's target profile in the profiles in use: what its tools leave in a project
    of that language. [] for a language the kit has no target profile for, and for a run with hints off (its copy
    keeps no such line)."""
    tf = folder.target_toml(lang) if lang else None
    try:
        g = folder.read_toml(tf).get("target", {}).get("gitignore") if tf and tf.is_file() else None
    except TakError:
        return []
    return [x for x in g if isinstance(x, str)] if isinstance(g, list) else []


def lang_facts(lang: str, drafts: Path | None = None) -> tuple[list[str], list[str]]:
    """The file endings and the manifest globs of a language as its lang.toml gives them (the kit's, or a draft);
    ([], []) for a language with no profile."""
    try:
        lf = _lang_file(lang_folders(drafts).get(lang, lang), drafts, False) if lang else None
        raw = folder.read_toml(lf).get("source", {}) if lf else {}
    except TakError:
        return [], []
    exts, mans = raw.get("exts"), raw.get("manifests")
    return ([x for x in exts if isinstance(x, str)] if isinstance(exts, list) else [],
            [x for x in mans if isinstance(x, str)] if isinstance(mans, list) else [])


def target_of(raw: dict, tf: Path) -> Target:
    """A target.toml's [target], with its readers checked: a name tak has no reader for would read nothing
    (every build "fails" with no error in a file, every test round counts 0 tests). Strict (the check of a target
    profile, `tak verify target`); a run loads it leniently (`_lenient`)."""
    t = Target(**raw.get("target", {}))
    if isinstance(raw.get("sample"), dict):
        t.sample = raw["sample"]
    if bad := profilecheck.target_problems(t, tf):
        raise TakError(f"invalid profile {tf}: " + "; ".join(bad))
    kit = tf.parents[2] if tf.name == "target.toml" and len(tf.parents) > 2 else None
    return _shared(t, t.lang, kit=kit)


def _field_of(problem: str, names) -> str:
    """The field a problem of side_problems / target_problems (tak/profiles/profilecheck.py) is about (each leads
    with its field's name)."""
    return next((n for n in sorted(names, key=len, reverse=True)
                 if problem == n or problem.startswith((n + " ", n + ".", n + "[", n + ":", n + "'"))), "")


def _lenient(cls, raw: dict, lang: str, where: Path | str, problems, notes: list[str]):
    """A profile's table as a `cls` (Side, Target) for a run: every field is a hint, so a key the kit does not know is left out, and a field that fails its check is read as empty; each is
    one note (the run's warnings: Workspace.profile_hints). Nothing here stops a run."""
    fs = {f.name: f for f in dataclasses.fields(cls)}
    keep = {}
    for k, v in (raw if isinstance(raw, dict) else {}).items():
        if k not in fs:
            notes.append(f"{where}: `{k}` is no field of a profile: left out")
        else:
            keep[k] = v
    if not (isinstance(keep.get("lang"), str) and keep["lang"]):
        keep["lang"] = lang
    obj = cls(**keep)
    for _ in range(3):              # a field set back to empty may clear (or show) another field's problem
        bad = problems(obj)
        hit = {f for p in bad if (f := _field_of(p, fs)) and f != "lang"}
        for p in bad:
            notes.append(f"{where}: {p}" + (" (the field is read as empty)" if _field_of(p, fs) in hit else ""))
        if not hit:
            break
        for f in hit:
            d = fs[f]
            setattr(obj, f, d.default_factory() if d.default_factory is not dataclasses.MISSING else d.default)
    return obj


def parse_pair(pair: str) -> tuple[str, str]:
    """`c-rust` -> ("c", "rust"): the shortcut for --source-lang/--target (the target is after the last '-')."""
    src, sep, tgt = pair.rpartition("-")
    if not sep or not src or not tgt:
        raise TakError(f"--pair must look like <source-lang>-<target>, e.g. c-rust (got '{pair}')")
    return src, tgt


def load_profile(source_lang: str, target: str, spec: Path | str | None = None, also: list[str] | tuple = (),
                 drafts: Path | None = None, prefer_draft: bool = False,
                 endings: dict[str, list[str]] | None = None) -> Profile:
    """The profile of one source language to the target; `also`: more source languages in the same code (a mixed
    module): their extensions, test globs and tools are added to the main side, their bridges to the rules.
    `drafts`: a workspace's .tak/rules/, where languages the kit has no profile for are drafted. `endings`: a
    language's file endings as the analysis gives them, for a language with no profile.

    Every field is a hint: a language with no profile or no bridge
    loads with none (its name and endings only), a key the kit does not know or a field that fails its check is left
    out with a note (`Profile.notes`). Loading never stops a run."""
    main = _load_one(source_lang, target, spec, drafts, prefer_draft, endings)
    for lang in also:
        if lang == source_lang:
            continue
        main.own = main.own or dataclasses.replace(main.source)
        other = _load_one(lang, target, None, drafts, prefer_draft, endings)
        main.drafted += other.drafted
        main.notes += [n for n in other.notes if n not in main.notes]
        # an ending an earlier language reads is that language's (`.vue`: js and ts both claim it), as the analysis
        # gives a file to the run's language first (analyze.base.lang_exts): no file is read by two sides
        taken = {e for x in [main.own, *main.also] for e in x.exts}
        other.source.exts = [e for e in other.source.exts if e not in taken]
        main.also.append(other.source)
        main.also_bridges.append(other.bridge_dir)
        have = {d["id"]: d for d in main.decisions}       # one question each; every language's own fact on it
        for d in other.decisions:
            if d["id"] in have:
                have[d["id"]]["fact"] += f" {lang}: {d['fact']}" if d["fact"] else ""
            else:
                main.decisions.append(dict(d))
        s = main.source
        s.exts = [*s.exts, *(e for e in other.source.exts if e not in s.exts)]
        s.tests = [*s.tests, *(g for g in other.source.tests if g not in s.tests)]
        s.tools = [*s.tools, *(t for t in other.source.tools if t not in s.tools)]
    return main


def _decisions(raw, where: Path, notes: list[str]) -> list[dict]:
    """The [[decisions]] of a lang.toml: each needs an id and an ask (text); one that has not is left out."""
    if not isinstance(raw, list):
        notes.append(f"{where}: [[decisions]] is a list of tables: left out")
        return []
    out = []
    for i, d in enumerate(raw):
        if isinstance(d, dict) and isinstance(d.get("id"), str) and d["id"] and isinstance(d.get("ask"), str):
            out.append({k: str(d.get(k, "")) for k in ("id", "ask", "fact", "look")})
        else:
            notes.append(f"{where}: [[decisions]] #{i + 1} needs an id and an ask (text): left out")
    return out


def _load_one(source_lang: str, target: str, spec: Path | str | None = None, drafts: Path | None = None,
              prefer_draft: bool = False, endings: dict[str, list[str]] | None = None) -> Profile:
    lf = _lang_file(source_lang, drafts, prefer_draft)
    tf = folder.target_toml(target)
    notes: list[str] = []
    bridge = _bridge(source_lang, target, drafts, prefer_draft)
    bridge_pending = False
    if bridge is None and lf is not None and lf.is_relative_to(folder.profiles_dir()) and composable(source_lang, target):
        # composed in the run from the two cards (without a run, a folder that does not exist: the profile is only read)
        bridge = (drafts or folder.profiles_dir()) / "bridges" / f"{source_lang}-{target}"
        bridge_pending = True
    if bridge is None:      # no rules for this pair: the run reads none (a folder with no RULES.md: rule_notes)
        bridge = (drafts or folder.profiles_dir()) / "bridges" / f"{source_lang}-{target}"
    try:
        raw_l = folder.read_toml(lf) if lf is not None else {}
    except TakError as e:           # a draft that is no TOML (yet): read as none
        notes.append(f"{e}: read as no profile")
        raw_l, lf = {}, None
    raw_s = dict(raw_l.get("source", {})) if isinstance(raw_l.get("source", {}), dict) else {}
    if lf is None:          # no profile: its name, and the endings the analysis gives it
        raw_s = {"lang": source_lang, "exts": list((endings or {}).get(source_lang, []))}
    src = _lenient(Side, raw_s, source_lang, lf or source_lang, profilecheck.side_problems, notes)
    tgt = _target_file(target, tf, notes, drafts)
    decisions = _decisions(raw_l.get("decisions", []), lf, notes) if lf is not None else []
    drafted = [source_lang] if drafts and (lf is not None and drafts in lf.parents
                                           or drafts in bridge.parents and (bridge / "RULES.md").exists()) else []
    src.semantics = raw_l.get("semantics", {})
    src.syntax = syntax_table(raw_l, lf)
    if (src.syntax.get("grammar") or tgt.syntax.get("grammar")) and not (ok := syntax.available())[0]:
        notes.append(ok[1])
    drafted = drafted or ([source_lang] if bridge_pending else [])
    return Profile(source=src, target=tgt, target_dir=tf.parent, bridge_dir=bridge, bridge_pending=bridge_pending,
                   spec_path=Path(spec) if spec else None, drafted=drafted, pending=lf is None, decisions=decisions,
                   notes=notes)
