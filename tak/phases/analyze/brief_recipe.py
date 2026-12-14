"""The brief of a recipe-writer unit (`recipe.source`, `recipe.target`): the commands of one side, which tak runs for
every measure of the run (tak/run/recipe.py), checked on a sample program (tak/phases/analyze/recipecheck.py)."""

from __future__ import annotations

from tak.phases.common.briefing import _common, last_said, ran_last
from tak.run import delivercontract, hints, recipe, recipewrong
from tak.testing import deliver as D
from tak.testing import readers

# the shape of each side's recipe (tak/run/recipe.py), with no language in it: a language's own commands come from
# its profile, as a hint (`recipe.draft`)
TARGET = """{
  "exts": ["<the file endings of the target's code>"],
  "tools": ["<the programs these commands run>"],
  "env": {"<VARIABLE>": "<value every command runs with>"},
  "out_dir": "<the folder its builds write into>", "out_dir_env": "<a variable that moves it, if the tools have one>",
  "build": {"cmd": "<builds or checks every file, errors on its output>", "reader": "<a build reader>",
            "scope": "<optional: the same for one package, {scope}>", "how": "<one line: how its output reads>"},
  "release": {"cmd": "<optional: a release build>"},
  "test": {"build": "<optional: builds the tests without running them>", "cmd": "<runs every test>",
           "reader": "<a test reader>", "env": {}, "how": "<one line>"},
  "run_one": {"one": "<a filter of one test: {name} {path}>", "join": "<between two filters>",
              "arg": "<where the joined filters go: {expr}, or {qexpr} shell-quoted>"},
  "list_tests": {"cmd": "<optional: lists the tests without running them, {scope}>", "reader": "<a list reader>",
                 "targets": "<only for a list reader that reads it (The readers): the command it reads too>"},
  "run_program": {"cmd": "<builds and runs one program: {target} {file} {name} {tmp}>",
                  "file": "<where a snippet's code goes in the target: {id}>"},
  "fetch": {"cmd": "<optional: fetches the packages a new project's build file names, before its first build>",
            "env": {"<VARIABLE>": "<optional: value the fetch and the build of such a project run with: {deps}>"}},
  "format": {"cmd": "<optional: formats code files in place, the language's way: {files}>"},
  "packages": {"cmd": "<prints the packages from outside the repo the code uses>", "reader": "<a packages reader>",
               "files": ["<the names of the files that name packages: manifests, lockfiles>"]},
  "sample": {"bad": {"file": "<a file of the sample>", "text": "<that file with a build error>"},
             "package": {"file": "<the sample's manifest>", "text": "<it, naming one package from outside>",
                         "name": "<that package>"},
             "tests": [{"name": "<a test>", "status": "pass"}, {"name": "<a test>", "status": "fail"}],
             "program": {"file": "<the sample program, in the sample folder>", "prints": "<what it prints>",
                         "files": {"<optional: a file put in the case's folder first>": "<its text>"}}}
}"""

SOURCE = """{
  "tools": ["<the programs these commands run>"],
  "env": {"<VARIABLE>": "<value every command runs with, so a program prints the same twice>"},
  "setup": "<optional: installs the source's packages into {env}, from {src}>",
  "refresh": "<optional: cheap, puts back what a later install undid>",
  "installed": ["<optional: globs under {env} where the installed packages' code is>"],
  "run_program": {"cmd": "<runs one program: {env} {file} {tmp} {flags}>",
                  "setup_error": "<optional regex: the program never reached its own code>"},
  "test": {"cmd": "<optional: runs the old tests in {src}>", "reader": "<a test reader>"},
  "list_tests": {"cmd": "<optional: lists them, {files}>", "reader": "<a list reader>"},
  "deliver": {"<only when asked: a build of the delivery contract>": ["<builds and installs into {prefix}>"]},
  "sample": {"program": {"file": "<the sample program, in the sample folder>", "prints": "<what it prints>"}}
}"""

COMMON = """{"tests": [{"name": "adds", "status": "pass", "file": "tests/t.rs", "line": 3, "output": "..."},
           {"name": "fails", "status": "fail", "file": "tests/t.rs", "output": "assertion failed ..."}],
 "build_error": "<text, only when some tests did not build>"}"""


def brief(ws, uid: str) -> str:
    side = uid.split(".")[1]
    lang = ws.langs[1] if side == "target" else ws.langs[0]
    batch = int(uid.split(".")[2]) if uid.count(".") >= 2 else None
    reports = recipewrong.batch_reports(ws, side, batch) if batch else []
    draft = recipe.draft(ws, side)
    hints.offer(ws, "recipe.draft", draft, f"the kit's {lang} profile (its command fields and its [sample], read as "
                "a recipe)",
                "The commands tak ran before recipes, from the kit's profile: a good start where they work here."
                + (" Its `sample.files` are a sample program the kit's tests run these commands on: write them in "
                   "the sample folder, and leave `files` out of your recipe." if (draft.get("sample") or {}).get("files")
                   else ""))
    rc = ws.receipt("analyze", uid) or {}
    d, files = recipe.draft_path(ws, side), recipe.files_dir(ws, side, draft=True)
    if side == "target":
        what = (f"the commands that build and test {lang} code in the target repo `{ws.target}` (empty now: the "
                "agents write the new code there later), and run one of its programs")
        uses = ("- `build`: after every unit's code, and as the gate of the scaffold: an error must fail it, and its "
                "reader should say which file the error is in (that file's unit fixes it).\n"
                "- `test`: each test round runs it and reads it with `test.reader`; a failing test goes to a fixer.\n"
                "- `run_one`: a fixer's check runs only the tests it fixed (`{name}` `{path}` of a test as the reader "
                "gives them, `{expr}` the joined filters); leave it out and the whole test command runs.\n"
                "- `list_tests` (optional): lists the tests the runner sees without running them ({scope}: the "
                "files). Some of tak's list readers also read a second command, `list_tests.targets` (The readers "
                "say which, and what it prints): give it with such a reader, or the check sends the recipe back.\n"
                "- `run_program`: runs one acceptance snippet ({target} the repo, {file} {name} the "
                "snippet, {tmp} the case's folder, its cwd: build without changing folder, never `cd {target}` "
                "before the program).\n- `release` (optional): a release build (acceptance, the delivery).\n"
                "- `fetch` (optional): when a package is chosen, an agent writes a small new project that names it (a "
                "spike) and tak builds it with `build`; where the build tool does not fetch a named package by "
                "itself, `fetch.cmd` runs in that project's folder first (tak runs no other command to fetch "
                "packages). `fetch.env`: what the fetch and the build of such a project run with ({deps}: tak's "
                "folder of the run's packages, a cache shared by every spike). tak does not try it on the sample (it "
                "may need the network); the first spike is its try.\n"
                "- `format` (optional): formats the given code files in place the language's way ({files}: the "
                "target's code files, quoted); tak runs it at the start of each test round, so the code it measures "
                "and delivers is formatted (a contract or a reviewer may check `gofmt -l`, `cargo fmt --check`). "
                "Leave it out and nothing is formatted.\n"
                "- `packages`: lists the packages from outside the repo that the target's code uses (run in the "
                "target repo's root, or another folder of target code), read by `packages.reader` into "
                '`{"packages": [{"name", "version"?, "file"?, "direct"?}]}`: `file` the file that names it, '
                "`direct` false for one only pinned, installed or vendored (a lockfile's entry), not named by the "
                "code's own manifest; the repo's own packages left out. tak checks with it that the code uses only "
                "the packages the run chose (and none, when the run allows the standard library only). `files`: "
                "the names (or globs) of the files that name packages: a unit that writes one has its packages "
                "checked. Leave it out only when you cannot list packages: then no "
                "package is checked, and REPORT.md says so.\n")
        sample = (f"a small {lang} project in `{files}/sample/` that builds, with two tests or more, at least one "
                  "that passes and one that fails on purpose, and a program that prints one line. tak copies it and "
                  "runs: `build` (must pass), `build` with `sample.bad` written over its file (must fail), `test` "
                  "read by `test.reader` (each test of `sample.tests` with its status), `run_one` on the failing "
                  "test (only it), `run_program` on `sample.program` (prints `prints`), `packages` on the sample (must not list "
                  "`sample.package.name`) and again with `sample.package.text` written over its file (must list it; "
                  "nothing is built, so the package need not be installed).")
        example = TARGET
    else:
        what = (f"the commands that run the old {lang} code: install its packages in a copy of the source, run one "
                "small program against the source's libraries, and (optional) run and list its tests")
        uses = ("- `setup` (optional): installs the source's packages ({env} a folder to install into, {src} a copy "
                "of the source, {kit} the kit's folder), once.\n- `run_program`: runs one probe or acceptance "
                "snippet ({env}, {file}, {tmp} the case's folder, its cwd, {flags}); `setup_error` (a regex): its "
                "output when the program never reached its own code (a module not found).\n- `env`: set what makes "
                "two runs print the same (a hash seed): every answer tak records from the old code is run twice.\n"
                "- `installed`: globs under {env} where the installed packages' own code is.\n"
                "- `test`, `list_tests` (optional): run the old tests in {src}, list them without running.\n")
        if delivercontract.active(ws) and (need := D.commands.needs_recipe(delivercontract.contract(ws))):
            uses += (f"- `deliver`: the run's delivery contract (`{delivercontract.contract_path(ws)}`) gives no commands for "
                     + ", ".join(f"`{n}`" for n in need) + ": write the commands that build the source as its users "
                     "do and install it into `{prefix}` (a fresh folder, also `$TAK_PREFIX`), as "
                     '`"deliver": {"<build>": ["<command>", ...]}`. tak runs them once on a clean copy of the '
                     "source (they must install something), then on the source and on the delivered repo, to compare "
                     "what they install.\n")
        sample = (f"one small {lang} program in `{files}/sample/` that prints one line (using a package the source "
                  "uses, when it has one). tak runs `setup`, then `run_program` on it twice: both runs print "
                  "`sample.program.prints`. With a `test` command, tak runs it on a copy of the old code: it must "
                  "read tests.")
        example = SOURCE
    reopened = ""
    if reports:
        reopened = (f"\n## The recipe is open again\n\nThe {side} recipe was frozen and the run's units work with it. "
                    "These units report a command of it wrong or missing for their work (`tak recipe wrong`), each "
                    "with the log of what failed:\n\n"
                    + "".join(f"- {r['unit']} on `{r['key']}`: {r['why']} (evidence: {', '.join(r['evidence'])}; "
                              f"`tak show <log id>` prints a log)\n" for r in reports)
                    + f"\nYour draft `{d}` is the frozen recipe as it is now. Change what the reports need and keep "
                    "the rest: `tak verify` runs the whole sample check again (a new command must not break one that "
                    "worked), and a pass is frozen over the old recipe; REPORT.md lists each change and its reason. "
                    "A report that is wrong (the command is right, the unit used it wrong): leave the recipe as it "
                    "is, and say why in your result.\n")
    return "".join([
        f"# The {side} recipe: {what}\n\n", _common(ws), reopened,
        (f"\ntak measures the run by running commands; it does not know {lang}'s tools. You write those commands "
         "once, as a recipe, and a sample program they are tried on. Read the repo (its build files, its CI, its "
         "README) and use the commands that work on this machine: run each one yourself before you write it.\n"),
        f"\n## What each command is for\n\n{uses}",
        ("- `tools`: the programs your commands run (a compiler, a build tool, a test runner), each by the name "
         "found on PATH. `tak verify` checks each one is on this machine; once the recipe is frozen these are the "
         "tools the run needs: `tak doctor` lists them, and a run on a machine without one stops and names it. tak "
         "never reads your commands' words for a program, so a program left out of `tools` is not asked for. One "
         "this machine lacks fails the check: use another way, or (a yolo run) ask for it as said above.\n"),
        ("\n## The readers\n\nA reader is the name of one tak has, or `{\"cmd\": \"...\"}`. The readers tak has "
         f"for the {side} (`tak parse --list` lists them all; `tak parse <reader> <file> --ws {ws.root}` shows what one "
         "reads from a command's output):\n\n" + readers.help_text(side) + "\n\n"
         f"A `{{\"cmd\": ...}}` reader is a script you write in `{files}/` (name it as `{{recipe}}/<file>` in the "
         "recipe) that reads the command's stdout on its stdin (`$TAK_STDERR` names a file with its stderr). A test "
         "reader prints this JSON (a list reader the same, with no status):\n\n```json\n" + COMMON +
         "\n```\n\nA build reader's command prints `[{\"file\", \"line\", \"level\", \"text\"}]`; `text` is a "
         "guess from the build's lines.\n"),
        f"\n## The placeholders\n\nWhat tak fills in each command when it runs it:\n\n{recipe.places_text(side)}\n",
        f"\n## The sample\n\n{sample}\n",
        (f"\n## What to write\n\n`{d}` (JSON), of this shape (a field marked optional may be left out):\n\n"
         f"```json\n{example}\n```\n"),
        ("\nOnce `tak verify` passes, the recipe is frozen: every agent after you is measured with it, and none of "
         "them can change it.\n"),
        last_said(rc),
        f"\nFinish: `tak verify recipe {side} --ws {ws.root}` must print \"ok\": true.\n",
        ran_last(rc)])
