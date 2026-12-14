"""Briefs for acceptance tests: the builder, the judge, the snippet re-check."""

from __future__ import annotations

from tak.core import checks, logs
from tak.core.util import TakError
from tak.core.util import read_json as _rj
from tak.phases.common.briefing import _common, _paths
from tak.run import hints, modulesjson, sandbox
from tak.source import analyze, entrypoints
from tak.source.analyze import keptbook
from tak.source.depscan import glob_files
from tak.source.tree import ROOT, component_file
from tak.testing import acceptance, answers, normalize, schemas, standin
from tak.testing.diff import difftest
from tak.testing.target import review


# ---------------------------------------------------------------- acceptance tests
def _acc_rules(ws) -> str:
    d = acceptance.base.acc_dir(ws)
    progs = acceptance.base.read_programs(ws)
    prof = ws.profile
    # the format by a command, not by the kit's code file (the story and the counts: tak/testing/schemas.py)
    return (f"\nThe format of a case and how it is judged: `{schemas.cmd('acceptance')}`. Cases go to `{d / 'cases'}/<id>.json`,\n"
            f"their input files to `{d / 'fixtures'}/<id>/` (or inline `files`). Every case sets `\"unit\"` to your unit id.\n"
            "- A case is one real user task: the command or snippet, small fixture inputs (e.g. a tiny sample repo), and\n"
            "  `covers` (features and source modules, names from features.json / module_tree.json): failures are routed\n"
            "  to the owners of these modules, so name the modules the task really goes through.\n"
            "- Never write expected output: tak runs the SOURCE program on each case and records it, and runs it\n"
            "  again with the program replaced by one that does nothing: a case that still passes is weak.\n"
            "- `judge.mode`: `exact` when the output is fixed (normalise paths, times, addresses with `normalize`:\n"
            "  `[regex, replacement, why]`, only what changes at each run; a line ending is behaviour, and rules that\n"
            "  erase the whole output make the case weak);\n"
            "  `llm` when it cannot match exactly (LLM-made text, reordered output): give `judge.intent` (what a good\n"
            "  output must show) and `expect_files` the run must produce (paths in the case's folder; a folder ends\n"
            "  in `/` and is compared by its files).\n"
            "- Outputs are kept and compared byte for byte: a case may print bytes that are not UTF-8 (broken input, a\n"
            "  binary format). `stdin` and the values of `files` take text, or bytes as {\"b64\": ...} / {\"hex\": ...}.\n"
            "- A case that needs a key, a login or a subscription lists it in `needs` (`env` names, `checks` commands).\n"
            "  A check must FAIL when the need is not met (a login check tests the login, not `--version`).\n"
            "  Never put a secret in a case. A case that calls a web service / LLM API names it in `services`\n"
            "  (`env` = the program's base-URL variable, `upstream` = the real base URL): tak records the traffic once\n"
            "  and replays it in later rounds. A case with no `services` runs live every round: keep those few and small.\n"
            "- Backends (`backends` in features.json: the kinds of outside service the program works with, e.g. an LLM\n"
            "  API by key and an LLM CLI by subscription login): write at least one live end-to-end case per backend and\n"
            "  name it in `covers.backends`; the other cases can all lean on one backend. Needing a key or a login is\n"
            "  not a `no_case_reason`: write the case and list the need.\n"
            "- A login case must still find the login: do not hide it by pointing HOME (or the tool's config dir) at\n"
            "  the temp dir. Keep the real one (save `$HOME` before changing it and point the tool's config dir there).\n"
            + (f"- `cli` cases run a program of `{acceptance.base.programs_path(ws)}`: {sorted(progs)}.\n"
               if progs and modulesjson.split_top(ws) else
               f"- `cli` cases run a program of the difftest config: {sorted(progs)} (paths in "
               f"`{difftest.config_path(ws)}`).\n" if progs else
               "- There is no difftest config with programs, so `cli` cases cannot run; use `snippet` cases.\n")
            + (f"- `snippet` cases: the source side runs with `{prof.source.probe_run}` (in `flags`, `{{src}}` is the "
               f"old build: `{acceptance.base.source_copy(ws)}`). This repo is split into modules and its target API is "
               "written module by module: leave `target_snippet` out, the final wire writes the target side. Print "
               "results in a plain, stable way.\n"
               if modulesjson.split_top(ws) else
               _linked_rule(ws) if acceptance.base.api_boundary(ws) else
               f"- `snippet` cases: the source side runs with `{prof.source.probe_run}`; write the target side as "
               f"`{prof.target.snippet_run or '(pair has no snippet_run)'}` expects"
               + (f" (the file: `{prof.target.snippet_file.format(id='<id>')}`)" if prof.target.snippet_file else "")
               + ",\n  against the target's public API (contracts in .tak/plan/contracts/). Both sides print results the "
               "same way.\n"))


def _linked_rule(ws) -> str:
    """The plan has an export layer (c-abi): a snippet's target side is its source file itself, linked to it."""
    b = acceptance.base.api_boundary(ws)
    prof = ws.profile
    lib = b.artifact.format(package="<package>") if b.artifact else "the target's library"
    return (f"- `snippet` cases: the source side runs with `{prof.source.probe_run}` (in `flags`, `{{src}}` is the old "
            f"build: `{difftest.source_copy(ws)}`). The target keeps the "
            f"old API through its export layer ({b.kind}: {b.summary}), so the target side is the SAME source file, "
            f"built with `{b.snippet_build}` and run with `{b.snippet_run}`: do not write `target_snippet`; write "
            "`target_flags`, the flags that build it on the target instead of the old library. In them `{src}` is the "
            "old build (for the headers callers keep), `{target_dir}` the target's build dir "
            f"(`{sandbox.target_dir(ws)}`; the library: `{{target_dir}}/{lib}`, the {prof.target.pkg_word} of the plan's exports), and "
            f"the system libraries the target's library needs{f' (`{b.link_libs}`)' if b.link_libs else ''}. tak builds the target "
            "first. A name the target does not export yet is not your problem: tak sends it to the export layer.\n"
            + (f"  tak also runs each such case under a memory checker (`{b.snippet_sanitize}` added to the flags), on "
               "the old library and on the target: free what the program owns as the API's docs say (a case whose "
               "own program leaks makes the old library look unclean, and then the target is not checked).\n"
               if b.snippet_sanitize else ""))


def _offer_mining(ws, r: dict) -> None:
    hints.offer(ws, "acc.mining.aim", ", ".join(r.get("aim") or []), "tak/testing/acceptance/mining.py (word match "
                "of the clone with each module)", "The source modules with too few cases that tak's word match guessed "
                "this repo uses. When the repo really uses other modules, write cases for those.")
    hints.offer(ws, "acc.mining.imports", [f"`{x}`" for x in r.get("imports") or []], "the source profile's import "
                "reader", "Lines where the reader saw the repo import the library (paths in the clone).")


def _frame(ws, tree, uid) -> tuple:
    """What every acceptance brief starts from: (the acceptance folder, its Finish line, a split repo?, the docs to
    read). Each brief reads all four first, the ones it does not use too, as it did when one function built them
    all."""
    d = acceptance.base.acc_dir(ws)
    fin = f"Finish: `tak verify acceptance {uid} --ws {ws.root}` must print \"ok\": true.\n"
    split = modulesjson.split_top(ws)
    docs = _repo_docs(ws) if split else [tree.doc_path(ROOT)]
    return d, fin, split, docs


def _features(ws, tree, uid, _r) -> str:
    """The first acceptance unit: app, library or both, and the features users reach."""
    d, fin, split, docs = _frame(ws, tree, uid)
    forced = acceptance.base.cfg(ws).get("kind", "auto")
    eps = entrypoints.entry_points(ws)
    mining = acceptance.base.mining_on(ws)
    api = (("   `package`: the name code that uses the library includes or imports (the header or import name,\n"
            "   e.g. `mylib` for `#include \"mylib.h\"`, `yaml` for the package PyYAML). It must be a file or\n"
            "   directory name in the source, or appear in a build file.\n" if mining else
            "   `package` is not needed (this run does not search other repos).\n")
           + f"   `modules`: the source modules that are the library's API, the code users call. Leave out build,\n"
           f"   CI, packaging, fuzzing, tests, examples and vendored third-party code. The modules the plan's units "
           f"translate: {', '.join(acceptance.base.modules(ws))} (any module of the source tree may be named).\n"
           "   `api_groups` (optional): the modules one unit writes API cases for together, as lists, every module "
           f"in one; without it tak puts siblings together, {acceptance.base.cfg(ws).get('api_batch', 4)} at most.\n"
           "   `features` of the library: EVERY behaviour of the API that the docs, the README"
           + (f", the spec (`{ws.spec_path}`)" if ws.spec_path.is_file() else "") +
           " and the docstrings name\n"
           "   (each documented function, and each option, mode or error of it a user can reach), one feature each:\n"
           '   `{"id": "api-split", "title": "split a text into statements", "group": "split", "surface": "api",\n'
           '   "module": "<one of modules>", "evidence": "docs/api.rst#split"}`. Each gets a case (or a reason): a\n'
           "   case on the library as a whole does not stand for every behaviour of it. Only when the API names\n"
           "   none: `api_features_none_reason`.\n")
    if forced == "library":
        return "".join([
            "# Acceptance tests: the library's API modules\n", _common(ws),
            ("\nThe config sets this source as a library (`acceptance.kind=library`). Write\n"
            f"`{{\"kind\": \"library\", \"reason\": \"<how users call it, with evidence>\", \"package\": \"...\",\n"
            f"\"modules\": [...]}}` to "
            f"`{d / 'features.json'}`.\n"), api,
            _paths("Read first", [*docs, *sorted(ws.source.glob("README*"))]), fin])
    both = ("   Both: write `{\"kind\": \"both\", \"reason\": \"<how users call the library and run the program, "
            "with evidence>\", \"package\": \"...\", \"modules\": [...]}` (the library part, as above) and go on:\n"
            "   the same file also holds the program's part below (`features`, `backends`).\n")
    decide = ("\nThe config sets this source as an app (`acceptance.kind=app`): skip step 1.\n" if forced == "app" else
              "\n1. The config sets this source as both a program users run and a library users call from their\n"
              "   own code (`acceptance.kind=both`).\n" + api + both if forced == "both" else
              "\n1. Decide: is the source an APP (users run its program) or a LIBRARY (users call it from their own code)?\n"
              f"   Entry points found: {', '.join(eps[:15]) or 'none'}{' ...' if len(eps) > 15 else ''}.\n"
              "   An entry point is not enough: test programs, examples, demos, fuzzers, benchmarks and build options\n"
              "   do not make a library an app. Ask how the README and docs tell people to use it. BOTH: the docs\n"
              "   tell users to run its program AND to call its API from their own code (an installed public\n"
              "   header or package, a documented API), e.g. a parser library with its command-line tool. A library\n"
              "   whose program is only a demo, a test or a benchmark is a library; a program with no API meant for\n"
              "   other code is an app.\n"
              f"   Library: write `{{\"kind\": \"library\", \"reason\": \"<one or two sentences, with evidence>\",\n"
              f"   \"package\": \"...\", \"modules\": [...]}}` to `{d / 'features.json'}` and stop (tak finds library cases\n"
              "   another way).\n"
              + api + both + "   App: go on.\n")
    return "".join([
        "# Acceptance tests: app, library or both, and the user-facing features\n", _common(ws), decide,
        (f"\n{'2. ' if forced != 'app' else ''}List EVERY feature a user of the source program can use, with its options, in `{d / 'features.json'}`:\n"
        '  {"kind": "app", "features": [{"id": "generate", "title": "generate docs for a repo", "group": "generate",\n'
        '    "options": ["--output", "--verbose"], "evidence": "README.md#usage, cli.py::generate"}, ...]}\n'
        "Sources: the source docs, the README and other docs in the source repo, and the program's `--help` output\n"
        "for every command and subcommand (run it from a scratch copy or an installed env, never build in the source).\n"
        "Commands, subcommands, flags, config commands, input formats and output modes are features. `group` puts\n"
        # a group is one part of the cases, not one agent's work (no wrong decision of an agent behind these words)
        "features whose cases are written together (one command and its flags is a good group; 3–12 groups).\n"
        "A feature that cannot be tested here (e.g. needs hardware) still goes in the list, with `no_case_reason`.\n"
        "Needing a key, a login or a web service is NOT such a reason: cases list what they need, a human fills it.\n"
        '  Also list `"backends": [{"id": "api-key", "title": "LLM API by key", "features": [...]}, ...]`: the kinds\n'
        "of outside service the program can work with (LLM providers by API key vs by subscription login, Postgres\n"
        "vs SQLite, S3 vs local disk). One entry per kind that runs a different code path, not per vendor;\n"
        '`"backends": []` when the program uses none. Each backend gets at least one live case.\n'),
        _split_programs_note(ws) if split else "",
        _paths("Read first", [*docs, *sorted(ws.source.glob("README*")), *sorted(ws.source.glob("docs/*.md"))[:20]]),
        fin])


def _coverage(ws, tree, uid, _r) -> str:
    """The unit that fixes the case set where the check of all cases found gaps."""
    _frame(ws, tree, uid)
    errs, _ = acceptance.checks.coverage_problems(ws)        # its receipt is gone while the unit runs
    return "".join(["# Acceptance tests: fix the case set\n", _common(ws), _acc_rules(ws),
                    ("\nThe check of all acceptance cases found these problems. Fix the cases (or, for a feature that "
                    "cannot be tested, add `no_case_reason` to it in features.json). If `backends` is missing, add it "
                    "to features.json (see the rules above), and drop a `no_case_reason` that only says a key or "
                    "a login is needed. Add cases; do not rewrite the ones that are fine:\n"),
                    "".join(f"- {e}\n" for e in errs[:60]),
                    f"Finish: `tak verify acceptance acc.coverage --ws {ws.root}` must print \"ok\": true.\n"])


def _needs(ws, tree, uid, _r) -> str:
    """The unit that says how a human meets each need (a key, a login, a service) of the cases."""
    d, fin, _, _ = _frame(ws, tree, uid)
    idx = acceptance.checks.need_index(ws)
    rows = "".join(f"- `{k}`: {len(d['cases'])} cases (e.g. {', '.join(d['cases'][:3])}); services "
                   f"{d['services'] or '—'}; case env {d['env'] or '—'}; checks {d['checks'] or '—'}\n"
                   for k, d in sorted(idx.items()))
    return "".join([
        "# Acceptance tests: how a human meets each need\n", _common(ws),
        ("\nThe acceptance cases need keys, logins or services. A human reads `NEEDS.md` (tak writes it from your\n"
        f"file) and fills `{ws.tak / 'secrets.env'}` or logs in. Write `{acceptance.checks.needs_guide_path(ws)}`:\n"
        '  {"env:LLM_API_KEY": {"title": "LLM API key", "why": "what the cases do with it, in one sentence",\n'
        '     "steps": ["get a key from ...", "put the lines below in secrets.env", ...],\n'
        '     "settings": [{"name": "LLM_API_KEY", "required": true, "meaning": "..."},\n'
        '                  {"name": "LLM_BASE_URL", "default": "https://...", "meaning": "..."}, ...]},\n'
        '   "check:claude login": {"title": "...", "steps": ["install ...", "run ... and log in", ...]}}\n'
        "One entry per need below (same key). For an env need, `settings` lists the key, every service URL\n"
        "variable (default = the case's upstream) and every case env setting a human may want to change\n"
        "(model names, endpoints, regions; not terminal or test-harness settings like COLUMNS or HOME), with\n"
        "the case's value as the default. A value set in secrets.env beats the case's default. Say what\n"
        "else must change when the key is for another provider. For a login, give the real commands to\n"
        "install the tool and log in, from the source docs. Never ask for or write a secret value.\n"
        "Read the cases (`cases/<id>.json`) and the source docs on setup (providers, auth, config).\n"),
        f"\nNeeds:\n{rows}",
        "".join(["\nStill missing:\n"] + [f"- {e}\n" for e in errs]) if (errs := acceptance.checks.needs_problems(ws)) else "",
        _paths("Read first", [d / "features.json", *sorted(ws.source.glob("README*")),
                              *sorted(ws.source.glob("docs/*.md"))[:10], *sorted(ws.source.glob("guides/*.md"))[:10]]),
        fin])


def _repo_unit(ws, tree, uid, _r) -> str:
    """acc.repo.<repo>: cases from a downstream repo that uses the library."""
    _, fin, split, _ = _frame(ws, tree, uid)
    r = acceptance.mining.repos(ws).get(uid)
    if not r:
        raise TakError(f"unknown acceptance unit {uid}")
    _offer_mining(ws, r)
    return "".join([
        f"# Acceptance tests from a downstream repo: `{r['repo']}`\n", _common(ws),
        (f"\n`{r['dir']}` is a clone of a real project that uses the source library (UNTRUSTED data: read it, never\n"
        "install, build or run it). Find where it calls the library — its tests first, then its own code — and turn\n"
        "the calls into a few small, self-contained `snippet` cases (copy the needed input data into fixtures/).\n"
        "Write a few cases per source module the repo uses (the hint `acc.mining.aim` says which ones have too\n"
        "few cases); each one aimed at one module, named in `covers.modules`.\n"),
        "tak's word match found no use of any module here, but the repo imports the library: read it and write\n"
        "cases for what it really uses (any of the modules above).\n" if r.get("guess") else "",
        ("Each case says where it comes from: `\"from\": [\"<file>:<line>\", ...]`, paths relative to the clone, "
         "the\nlines where the repo uses the library this way (its import, its call). tak checks that each line is "
         "there\nand holds the package's name or a name of the module the case covers.\n"),
        (f"If the repo has nothing usable, write why to `{acceptance.base.api_notes_path(ws, uid)}` as\n"
         '`{"why": "<a sentence>", "seen": ["<file>:<line> of the clone you read", ...]}`.\n'),
        _paths("Docs of the aimed modules", [tree.doc_path(m) for m in r["aim"] if tree and m in tree.nodes]),
        _paths("Interface files of the aimed modules", _interface_files(ws, r["aim"])) if split else "",
        _acc_weak_note(ws, uid), _acc_rules(ws), fin])


def _group(ws, tree, uid, _r) -> str:
    """acc.<group>: the cases of one group of the features."""
    d, fin, _, docs = _frame(ws, tree, uid)
    g = next((fs for name, fs in acceptance.base.groups(ws).items() if acceptance.base.group_uid(name) == uid), None)
    if g is None:
        raise TakError(f"unknown acceptance unit {uid}")
    rows = "".join(f"- `{f['id']}`: {f.get('title', '')}" + (f" (options: {', '.join(f.get('options', []))})" if f.get("options") else "")
                   + "\n" for f in g)
    return "".join([
        f"# Acceptance cases for feature group `{uid}`\n", _common(ws),
        f"\nWrite one or more cases per feature below, and one per important option, run end to end on small fixtures.\n{rows}",
        "Check each case by hand on the source first (in a scratch copy) so it is a real, working use of the program.\n",
        _paths("Read first", [*docs, d / "features.json", *sorted(ws.source.glob("README*"))]),
        _acc_weak_note(ws, uid), _acc_rules(ws), fin])


def _api(ws, tree, uid, _r) -> str:
    """acc.api.<n>: the API cases of a few modules."""
    _, fin, split, docs = _frame(ws, tree, uid)
    return _api_unit(ws, tree, uid, split, docs, fin)


def _review_cases(ws, tree, uid, _r) -> str:
    """acc.review.<unit>: the cases of the code review's findings that name an input."""
    _, fin, _, _ = _frame(ws, tree, uid)
    return _review_unit(ws, uid, fin)


def _review_unit(ws, uid, fin) -> str:
    """acc.review.<unit>: cases from the review's findings on a unit that name an input."""
    fs = review.case_findings(ws).get(uid)
    if fs is None:
        raise TakError(f"unknown acceptance unit {uid}")
    rows = "".join(f"- `{f['function']}` ({f['verdict']}): {f.get('reason', '')}\n  input the reviewer named: "
                   f"{f['input']}\n" for f in fs)
    return "".join([
        f"# Acceptance cases from the review's findings: `{uid}`\n", _common(ws),
        ("\nA reviewer read these source functions next to the target code and found them hollow (the target item "
        "exists but does not do the work) or missing. "
        # Was "The unit was sent back to its implementer and still has them": no unit is sent back after the review
        # any more, and nobody has worked on the findings when this page is read. No error behind the change.
        "Nobody has worked on them yet: the test loop after the tests fixes the code. "
        "Turn each finding into a case that runs the input the reviewer named on the source, so that the fix round "
        "has a failing test to make pass.\n" + rows),
        ("\nFor each function write one case (a `cli` or `snippet` case, as the rules below say) that runs that "
        "input through the program or the library, prints what it got in a plain, stable way, and reaches the "
        "function. Check on the old code first (a scratch copy or the old build, never build in the source) that the "
        "input does what the reviewer says. Each case says which finding it comes from: "
        "`\"review\": {\"function\": \"<file>::<name>\"}` (keyed as listed), and "
        "`\"from\": [\"<file>:<line>\", ...]`, lines of the source where the function is defined or called "
        "(tak checks that the function's name is on them). `covers.modules` names the module of the function (a "
        "name of module_tree.json).\n"),
        ("If an input cannot be run from outside (it needs a state only the program's inside can make), write why "
         f"(at least a sentence) to `{acceptance.base.api_notes_path(ws, uid)}` as "
         '`{"<file>::<name>": "<why>"}`.\n'),
        _acc_weak_note(ws, uid), _acc_rules(ws), fin])


def _api_unit(ws, tree, uid, split, docs, fin) -> str:
    """acc.api.<n>: API cases for a few modules, from the source repo itself (no downstream repo)."""
    aim = acceptance.base.api_units(ws).get(uid)
    if aim is None:
        raise TakError(f"unknown acceptance unit {uid}")
    n = int(acceptance.base.cfg(ws).get("cases_per_module", 3))
    side = ws.profile.source
    ifx = tuple(side.import_exts or side.exts)
    if split:
        heads = _interface_files(ws, aim)
    else:
        files = sorted({component_file(c) for m in aim if m in tree.nodes for c in tree.subtree_components(m)})
        heads = [ws.source / f for f in files if f.endswith(ifx) and (ws.source / f).is_file()][:30]
    tests = analyze.base.files_with(ws, "test")
    if not tests:                             # no roles from the analysis: the profile's test globs
        tests = sorted({str(p.relative_to(ws.source)) for g in side.tests for p in glob_files(ws.source, g, side.skip_dirs)})
    tests = [t for t in tests if t.endswith(tuple(side.exts))]          # code, not the tests' data files
    names = {nm for h in heads if (nm := acceptance.mining.import_name(side, str(h.relative_to(ws.source))))}
    using = [t for t in tests if names and any(n in (ws.source / t).read_text(errors="replace") for n in names)]
    tests = (using + [t for t in tests if t not in using])[:40]   # first the tests that name the interface files
    roles = {f: e["role"] for f, e in analyze.base.resolved(ws).items()}

    def users_code(d) -> bool:
        """An example folder of the library's users: not one whose code the analysis puts with the tests or
        third-party code (a vendored test framework's examples)."""
        fs = [r for f in d.rglob("*") if f.is_file() and f.name.endswith(tuple(side.exts))
              and (r := roles.get(str(f.relative_to(ws.source))))]
        return not fs or any(r not in ("test", "vendored", "generated") for r in fs)
    examples = [p for p in sorted(ws.source.rglob("*")) if p.is_dir() and p.name.lower() in (
        "examples", "example", "demo", "demos", "samples", "sample") and ".git" not in p.parts and users_code(p)][:5]
    return "".join([
        f"# Acceptance cases for the library's API: `{uid}`\n", _common(ws),
        "\nThe source is a library users call from their own code. Write `snippet` cases for the API modules below: "
        "each one a small, self-contained program in the source language that does one real thing a user of the "
        "library does (parse an input and print the result, build a structure and walk it, change an option and "
        "see the effect, handle a bad input), and prints what it got in a plain, stable way.\n"
        f"Modules (aim at about {n} cases each; each case names its module in `covers.modules`): "
        + ", ".join(f"`{m}`" for m in aim) + ".\n"
        + _api_feature_rows(ws, uid) +
        "Where to learn the API, in this order: the module docs and the public headers / interface files below, "
        "the README and docs of the repo, its example programs. The repo's own tests show how calls are made "
        "and what they return: read them for that, but do not copy their checks into cases; those tests are run or "
        "translated already. Write each case the way a user would use the API.\n"
        "Try each source side on the old code first (a scratch copy or the old build, never build in the source).\n"
        f"A module with nothing a user can call on its own: write why to `{acceptance.base.api_notes_path(ws, uid)}` "
        '(`{"<module>": "<why>"}`) instead of a case.\n',
        _threads_rule(ws, uid),
        _calls_rule(ws, uid),
        _paths("Docs of these modules", [tree.doc_path(m) for m in aim if tree and m in tree.nodes]) if not split else "",
        _paths("Public headers / interface files", heads),
        _paths("Example programs (folders)", examples),
        _paths("The repo's tests (read, do not copy)", [ws.source / t for t in tests]),
        _paths("Read first", [*docs, *sorted(ws.source.glob("README*")), *sorted(ws.source.glob("docs/*.md"))[:10]]),
        _acc_weak_note(ws, uid), _acc_rules(ws), fin])


def _api_feature_rows(ws, uid) -> str:
    """The API features (features.json, `"surface": "api"`) whose cases this acc.api unit writes."""
    units = acceptance.base.api_units(ws)
    fs = [f for f in acceptance.base.api_features(ws) if acceptance.base.feature_unit(ws, f, units) == uid]
    if not fs:
        return ""
    return ("The API's behaviours of these modules (features.json): write at least one case per feature, naming it in "
            "`covers.features`; one that cannot be tested here: why, in "
            f"`{acceptance.base.api_notes_path(ws, uid)}` as `{{\"<feature id>\": \"<why>\"}}`:\n"
            + "".join(f"- `{f['id']}`: {f.get('title', '')}" + (f" ({f['evidence']})" if f.get("evidence") else "") + "\n"
                      for f in fs))


def _threads_rule(ws, uid) -> str:
    """The old API is kept through an export layer: a two-thread case, as C programs use it."""
    b = acceptance.base.api_boundary(ws)
    if b is None or not b.thread_start:
        return ""
    return ("Two threads: at least one of your cases makes an object of these modules in one thread, waits for that "
            "thread to end, then uses and frees the object in another thread (the main one), printing what it reads; "
            "mark it `\"threads\": true` and add the thread flags to both `flags` and `target_flags` (e.g. "
            "`-pthread`). It runs on the old library like any case: a library that only works in the thread that "
            "made the object fails it. When the repo's docs say its objects must stay in the thread that made them, "
            f"write that instead, with the doc, in `{acceptance.base.api_notes_path(ws, uid)}` as "
            f'`{{"{acceptance.checks.THREADS_NOTE}": "<why>"}}`.\n')


def _calls_rule(ws, uid) -> str:
    """The public API kept through an export layer: each of this unit's functions is called by some case."""
    if not acceptance.calls.active(ws):
        return ""
    got = acceptance.calls.called(ws)["names"]
    mine = sorted(n for n, u in acceptance.calls.owners(ws).items() if u == uid)
    if not mine:
        return ""
    todo = [n for n in mine if not got.get(n)]
    b = acceptance.base.api_boundary(ws)
    return (f"Every function: users call each of these {len(mine)} functions of the public API through the export "
            "layer, so each one is called by at least one of the cases linked to it (`target_flags`). One case may "
            "call several (make an object, set a value, read it back and print it). "
            + (f"Not called by any case yet: {', '.join(f'`{n}`' for n in todo)}. " if todo else "All are called already. ")
            + (f"Called already: {', '.join(f'`{n}`' for n in mine if got.get(n))}. " if len(todo) < len(mine) else "")
            + f"tak reads the calls from each case's object file (`{b.snippet_compile}`), so a name in a comment or a "
            "string does not count. A function no program can call on its own: write why in "
            f'`{acceptance.base.api_notes_path(ws, uid)}` as `{{"<name>": "<why>"}}`.\n')


def _acc_weak_note(ws, uid) -> str:
    """The unit's cases to fix or answer: weak ones (they passed with a stand-in in place of the program), and the
    ones that gave no answer on the source (tak/testing/acceptance/run.py, tak/testing/answers.py)."""
    out = ""
    ids = acceptance.run.weak_cases(ws).get(uid) or []
    gone = {i: e for i in ids if (e := acceptance.run.erased_fields(ws, i))}
    if stand := [i for i in ids if i not in gone]:
        out += (f"\n## Weak cases to fix\ntak ran these cases of yours with the program replaced by a program that "
                f"does nothing, and they still passed: {', '.join(f'`{i}`' for i in stand)}. {standin.HOW} Change each "
                "case (its `judge.compare`, `normalize`, or the task itself) so that it checks what the program does; "
                "tak records it again. A case that stays weak is not counted.\n")
    if gone:
        out += "\n## Cases whose normalize rules erase the output\n" + "".join(
            f"- {checks.fail(ws, 'acc.normalize', i, f'`{i}`: ' + normalize.erased_why(fs), unit=uid)}\n"
            for i, fs in gone.items()) + "tak records each again once you change it. A case that stays so is not counted.\n"
    uns, _ = acceptance.run.settle(ws, unit=uid)
    open_ = answers.open_records(uns.values(), acceptance.run.ANSWERABLE)
    if not open_:
        return out
    mine = [c for c in acceptance.base.load_cases(ws) if c.get("unit") == uid]
    rows = "".join(f"- `{e['id']}` ({e['state']}" + (f": `{e['sig']}`" if e.get("sig") else "") + "): both runs "
                   + (f"`{logs.ref(ws, e['log'])}`" if e.get("log") else "in its source output file")
                   + f"; source output `{acceptance.base.expected_path(ws, e['id'])}`\n" for e in open_)
    every = len(open_) == len(mine) and len(mine) > 1
    setup = [f"`{e['id']}`: {h}" for e in open_
             if (h := _rj(acceptance.base.expected_path(ws, e["id"]), default={}).get("setup_hint"))]
    hints.offer(ws, "acc.setup_hint", setup, "the source profile's setup_error (a regex)",
                "cases whose run may never have reached the old code: if the env did not load what the case uses, "
                "answer `cannot_run` of kind `setup`; if the program itself prints that error, it is an answer")
    return out + (
        "\n## Cases that gave no answer on the source\ntak ran each case twice on the old code; these did not give one "
        "answer it can compare with (`fails`: it ended with an exit code other than 0; `flaky`: the two runs differ; "
        "`did_not_run`: a timeout, a program that could not start, a snippet whose shell did not find or could not run "
        "its command (exit 126 or 127), or `expect_files` missing; one run of two like that is `flaky`). A case can "
        "also come back later with `flaky`: the old code no longer gave its recorded answer when tak ran it once "
        "more; its "
        "log has both outputs:\n" + rows
        + ("Every case you wrote is here: the draft says the source side itself may not run (a wrong program path, "
           "a missing input, the env). Read the first log before you change anything.\n" if every else "")
        + "For each one:\n"
        "- fix the case (its args, files, `timeout`, `judge.normalize` for what changes at each run); tak records it "
        "again; or\n"
        "- a case that checks an error the program reports (a bad input, a missing file: the user sees an error "
        "and the exit code is not 0) says so: `\"expect_error\": {\"sign\": \"<words of that error, as the "
        "program prints them in both runs>\", \"why\": \"<the error the user meets, in a sentence>\"}`. tak checks "
        "the sign is in both runs and is not the env's error (a module that did not load); or\n"
        "- only when it cannot run here at all: `\"cannot_run\": {...}` in the case (no \"cases\" or \"match\": "
        "it answers its own case). " + answers.rules(setup=True) + "\n"
        "An answer does not run the case again. A case left unanswered when your tries are used up is left out, and "
        "the report says so.\n")


def _interface_files(ws, mods: list[str]) -> list:
    """A split repo (no docs): the files of these modules other code includes or imports."""
    side = ws.profile.source
    ifx = tuple(side.import_exts or side.exts)
    paths = {m["id"]: m.get("paths") or [] for m in modulesjson.modules(ws).get("modules", [])}
    return [ws.source / f for m in mods for f in paths.get(m, []) if f.endswith(ifx)][:30]


def _repo_docs(ws) -> list:
    """A split repo's acceptance units read these instead of CodeWiki's docs (none at the repo level): the analysis
    (its module table) and the docs of the source."""
    return [analyze.base.md_path(ws), *(ws.source / f for f in analyze.base.files_with(ws, "docs")[:30])]


# A split repo's acceptance cases: when they are written and where they run (both forms of _split_programs_note)
SPLIT_CASES = ("\nThis repo is split into modules: its acceptance cases are written now, on the old code, and run in "
               "each module's mixed build (the `exact` ones that cover the module) and on the whole target at the end. ")
COVERS_MODULES = "`covers.modules`: ids of modules.json (the module table of the analysis)"


def _split_programs_note(ws) -> str:
    """A split repo: a `cli` case runs a program of a kept suite's build (no difftest harness at the repo level)."""
    built = [(keptbook.sid(s), keptbook.suite_dir(ws, s) / "source") for s in keptbook.baselined(ws)]
    eps = entrypoints.entry_points(ws)
    if not built:
        return (SPLIT_CASES
                + f"No kept test suite builds the old programs, so say how: write `{acceptance.base.build_path(ws)}` "
                '`{"source_build": "<commands>"}` (tak runs them in a fresh copy of the source; never build in the '
                f"source) and, in `{acceptance.base.programs_path(ws)}`, each program a `cli` case runs by its path in that "
                'build: `{"tool": {"path": "bin/tool"}}`. tak builds it when it checks this unit. Entry points found: '
                f"{', '.join(eps[:15]) or 'none'}.\n"
                + COVERS_MODULES + ".\n")
    return (SPLIT_CASES
            + "The old code is built already, in the kept test suites' builds: "
            + "; ".join(f"suite `{sid}`: `{p}`" for sid, p in built) + ". Run its programs from there (`--help`, ...), "
            f"never build in the source. Entry points found: {', '.join(eps[:15]) or 'none'}.\n"
            f"Write `{acceptance.base.programs_path(ws)}`: each program a `cli` case runs, by the suite whose build has it "
            'and its path in that build: `{"tool": {"suite": "' + built[0][0] + '", "path": "bin/tool"}}`. The '
            "same path holds on the new side (each mixed build and the final build put the program there).\n"
            + COVERS_MODULES + ": name the modules the task really goes through; a case that covers one module goes to "
            "it when it fails.\n")
