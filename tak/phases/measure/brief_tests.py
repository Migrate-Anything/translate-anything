"""Briefs for the tests phase: test translation, the gate, tests that do not apply, library gaps, probes, the difftest
harness, kept suites."""

from __future__ import annotations

from tak.boundary import callers
from tak.core import syntax
from tak.core.util import TakError, read_json
from tak.phases.common.briefing import _common, _pair_prompt, _paths
from tak.run import hints
from tak.source import analyze, deps
from tak.source.tree import ROOT
from tak.testing import answers, schemas
from tak.testing.diff import corpus, difftest, reach, sourceside
from tak.testing.translated import sourcelist, testmap, testunits
from tak.testing.translated import sourcelist as SL
from tak.testing.translated import tests as T
from tak.testing.translated.testunits import registered_unit_files
from tak.units.plan import build_units

# Where the two rules came from: a test that kept only its UTF-8 row no longer told two ways of writing a file
# apart; a translated test swapped an expected value for the one the new code returns.
KEEP_PURPOSE = ("An INPUT of a test that the target cannot take (an encoding, a locale, a platform its library lacks, "
                "by the run's spec or plan) is not the whole test: give the library another input of the same kind "
                "that it can take (another encoding of the same kind, e.g. cp1251 for gbk), so the behaviour the "
                "test checks is still checked (a test that keeps only the one row the target can take no longer "
                "tells two ways of writing a file apart). This is for what the test GIVES the library only: what the "
                "library ANSWERS (an expected value, an error) is never replaced by another.\n")

# Translated tests must preserve source assertions, error distinctions, and comparison semantics.
# Expected values must be independent of the target library under test.
NOT_WEAKER = (
    "YOUR TEST IS NOT WEAKER THAN THE SOURCE TEST: every answer of the library that the source test rejects, yours "
    "rejects too.\n"
    "- An expected value is the source's value, in the target's spelling of THAT value. Never what the new code "
    "returns now, and never a stand-in the target can also return as a real answer: for a missing value (null, nil, "
    "None, undefined) not the zero or default value of a type, its root member, 0, -1, false, an empty text or an "
    "empty object; for a special number (infinity, NaN, -0) not null or another number.\n"
    "- Where the target's type has no spelling for the source's value (no \"no value\", an error with no kind, a "
    "result flatter than the source's), first use everything the target offers to tell that value apart, and check "
    "all of it together: a second result or reader that says which case it is (\"it is a group\" AND its type), "
    "the error's kind by its own test. Only when nothing the target offers tells the source's value from a real "
    "one, do not look for a value that passes. Write the check so that it FAILS, "
    "with a message that names the source's value and line (`<source file>:<line> expects no value; <the reader> "
    "cannot say it`). A failing test is the right answer there: the test rounds send it to the code, which has to "
    "learn to say the value. A test made to pass hides the difference from every measure. This is for a question "
    "the target can be asked (it has the reader). A check on something the target has nothing of and is not meant "
    "to have (the plan leaves it out on purpose, or the target language has no place for it: a hook on memory, the "
    "old runtime's printed form of an object, whether two handles are one object) is left out, with a comment that "
    "says which of the two it is.\n"
    "- A check keeps its strength: exact stays exact (not contains, starts-with, not-empty or a length); \"fails "
    "with this error\" stays this kind of error (and its message where the source checks it), not any error; "
    "\"exactly one\" stays exactly one; every check of the source has its check, and asks the function the source "
    "asks.\n"
    "- A helper you write (a compare, a matcher, a loader of expected data) is as strict as the source's: it tells a "
    "missing key from a null one where the source does, compares the whole value, and never gets the expected value "
    "from the library under test.\n"
    "- The input is the source's input: the same text, bytes, options and defaults (an escape in a text means the "
    "same characters on both sides).\n"
    "- A check the target's types make always true (the source checks that a value is a text; the target's signature "
    "says so) may go, with a comment that says why.\n")

SKIP_NOTE_MAP = ("\nNever mark a translated test as ignored or skipped to get past it: an ignored test counts as a test "
                 "that did not pass. A test the SOURCE skips too (disabled, or for another platform, or expected to "
                 "fail) may be: its case in the unit's map has its tests as `target` and `\"skip\": \"<where and why "
                 "the source skips it>\"`, and the test itself skips in the target's way, so the runner reports it as "
                 "skipped (one that runs and fails is sent back to you). A "
                 "source case the target cannot have (a null reference where the target has none, a run-time missing "
                 "method in a compiled language), or one that needs a name the plan leaves "
                 "out on purpose (a sidecar's \"dropped\"), is a `none` of its unit's map (`tak tests list <unit>`, "
                 "`tak tests map <unit> <file.json>`), never a test left out with no word; a judge reads each one. A "
                 "feature the plan left out with no word is neither: write the test against the source behaviour and "
                 "let it fail.\n" + KEEP_PURPOSE)


def _skip_note(ws) -> str:
    return SKIP_NOTE_MAP


MAP_NOTE = """
## The map: each source case -> your tests
tak checks your work by a map of the source cases to the tests you write, and the {lang} runner confirms the tests.
Run `tak tests list {uid} --ws {ws}`: `draft` is the source cases of the source file (file:line and name: the ones
the source's runner lists, else, as a hint, what the source language's parser finds); once your files are registered,
`runner` is the tests the runner sees in them, with the exact names to use.
Then write the map as a JSON file (anywhere outside the target tree) and submit it with
`tak tests map {uid} <file.json> --ws {ws}`:
  {{"cases": [{{"source": "<source file>:<line>", "name": "<the case's name, as on that line>",
               "target": ["<a test name as the runner shows it>", ...]}}, ...],
   "support": null}}
- Map every test case of the source file, each once. The draft is where to start, and it can miss or be wrong: add
  a case it missed (cite the line its name is on); a match of the draft that is no test case (a helper, a call in a
  test): `"target": [], "none": "not_a_test", "why": "..."`, so a person can see which rule was wrong.
- One case may become several tests, several cases one test (a table of inputs).
- A case the target cannot have: `"target": [], "none": "na", "why": "<what it checks, why the target cannot have
  it>"`; one that needs a name the plan leaves out on purpose: `"none": "na", "dropped": "<the name>"`. Another
  reason: a `none` word of your own, with why. A judge reads each `none`; if it disagrees, the test is written after
  all.
- A case the source skips (disabled, for another platform, expected to fail): its tests as `target`, written to skip
  themselves the target's way, and `"skip": "<where and why the source skips it>"`.
- A source file that holds no test case of its own (a helper, data, a setup file): `"support": "<what it is>"`; each
  case of the draft in it goes to the judge as not a test. A case the source's runner lists is a test all the same.
- Every test the runner sees in your files is the target of a case: write no test the source does not have.
- The runner lists tests without running them: a test made inside another test's body when it runs (a subtest) is
  not in the list; name the test around it.
If your files do not build yet because of another unit's file or a library item that is missing, the check says
so and passes for now: tak checks your map again when all tests build.
"""


def _confirm_note(ws, uid) -> str:
    """The unit went back after the check of every map once the tests built (tak/testing/translated/testmap.py confirm)."""
    r = ws.receipt("tests", testmap.CONFIRM)
    if not r or uid not in (r.get("bad") or {}):
        return ""
    return ("\n> Once every translated test built, the runner's list showed that your map does not hold: "
            + "; ".join(map(str, r["bad"][uid]))[:3000] + "\nFix the tests or the map, submit the map again and run "
            "the verify step.\n")


def _judge_note(ws, uid) -> str:
    """A verdict refused a `none` of this unit's map (tests.map_refused)."""
    out = ""
    if no := testmap.refused(ws, uid):
        out += ("\n> A test-judge read the cases your map leaves out as not applicable and says these do apply to the "
                "target: " + "; ".join(f"`{e['case']}` (you said: {e.get('reason', '')}; the judge: "
                                        f"{e.get('judge_reason', '')})" for e in list(no.values())[:40])
                + ". Write each against the source behaviour, even if it fails (the fix rounds take it from there; "
                "never mark it ignored), give its case the tests as `target` (no `none`), submit the map and run the "
                "verify step.\n")
    return out


def _test_list(ws) -> str:
    """The page of the list of the source test files: what each one is (the test units follow it)."""
    files = testunits.candidate_files(ws)
    lst = SL.listing(ws).get("files") or {}
    parser = syntax.of(ws.profile.source.lang, ws.profile.source.syntax).ok
    rows, draft = [], []
    in_code = set(analyze.base.in_code_files(ws))
    for f in files[:400]:
        e = lst.get(f) or {}
        n = len(SL.syntax_cases(ws, f)) if parser else None
        runner = (f"the source's runner lists {len(e.get('cases') or [])} cases" if e.get("ok") else
                  f"the source's runner did not list it: {e['why'][:160]}" if e.get("why") else "")
        rows.append(f"- `{f}` ({(ws.source / f).stat().st_size} bytes)" + (f": {runner}" if runner else "")
                    + (" (a code file whose tests are in the code: only its tests are cases)" if f in in_code else ""))
        sup = analyze.base.support_reason(ws, f)
        users = [g for g in files if g != f and testunits._names_file(SL.source_text(ws, g), f)]
        kind = ("support" if sup is not None else "tests" if (e.get("ok") or n) else "?")
        draft.append(f"`{f}`: {kind}" + (f" (the analysis: {sup})" if sup is not None else "")
                     + (f"; the parser finds {n} test cases" if n is not None else "")
                     + (f"; named in {', '.join(users[:6])}" if users else ""))
    more = f"\n(and {len(files) - 400} more: `tak tests inventory --ws {ws.root}` lists them all)\n" if len(files) > 400 else ""
    hints.offer(ws, "tests.files_draft", draft,
                "tak/phases/measure/brief_tests.py (the analysis's support files, the test cases the source language's parser finds, the files "
                "whose base name another test file names)",
                "what each file may be: `?` where the parser finds no case and no runner lists one.")
    r = ws.receipt("tests", SL.RULE)
    back = ("\n> Your last answer did not pass its check: " + "; ".join(map(str, r.get("errors") or []))[:3000] + "\n"
            if r and not r.get("ok") else "")
    return "".join([
        "# List the source test files: which hold tests, which are helpers, which need no translation\n",
        _common(ws), back,
        (f"\nThe test translators translate the source's tests into {ws.profile.target.lang} tests, one unit per "
         "source test file. Your list says what that work is. Read each file below (not only its name) and say what "
         "it is:\n"
         "- `tests`: it holds test cases of its own (a unit translates it).\n"
         "- `support`: no test case of its own, but tests need it (data the tests read, helpers, fixtures, a setup "
         "file); `used_by` lists the test files that use it. It is translated with the first of them, and the others "
         "wait for that one and import it. With no `used_by` it is a unit of its own, first.\n"
         "- `skip`: nothing to translate (a README, a .gitignore, an expected-output file the tests do not read, a "
         "build file of the test folder). Say why: no one translates it.\n"
         "A file the source's runner lists test cases in is a `tests` file: tak checks that against the runner.\n\n"),
        ("## The test files (paths from the source root " f"`{ws.source}`)\n"), "\n".join(rows), "\n", more,
        ("\n## The answer\n"
         "A JSON file (outside the source and the target trees), submitted with "
         f"`tak tests rule <answer.json> --ws {ws.root}`:\n"
         '  {"files": [{"path": "<file>", "kind": "tests"},\n'
         '             {"path": "<file>", "kind": "support", "used_by": ["<test file>", ...], "why": "<what it is>"},\n'
         '             {"path": "<file>", "kind": "skip", "why": "<what it is, why nothing is translated>"}, ...]}\n'
         "Every file above once.\n"),
        "Do not edit any file of the source or the target.\n",
        f"\nFinish: `tak verify tests {SL.RULE} --ws {ws.root}`.\n"])


def _judge_na(ws, tree, uid, _r) -> str:
    """The judge of the source tests the translator called not applicable to the target (unit `na`)."""
    na = {n: e for n, e in read_json(T.na_path(ws), default={}).items() if not e.get("dropped")}  # plan's call
    return "".join([
        "# Judge: tests called not applicable to the target\n", _common(ws),
        (f"\nThe test translator left these source tests out of the {ws.profile.target.lang} tests, saying the "
        "target cannot have the behaviour they check. A wrong \"agree\" hides a real test, so agree only when NO "
        "caller of the target can reach that behaviour: also callers through an export layer that other languages "
        "still use (a caller in another language can pass a null where the target's own code takes a reference), and not "
        "when the target simply left a source feature out (that is a gap: disagree). Disagree too when the test "
        "could be written against the target with a small change of form (the same check, in the target's "
        "words).\n\n"),
        "".join(f"- `{n}` (source `{ws.source / e['source']}`"
                + (f", case {e['case']}" if e.get("case") else "") + "): "
                + ("NOT A TEST CASE, says the translator (the draft took it for one): "
                   if e.get("kind") == "not_a_test" else "") + e['reason']
                + (f" — your verdict: {e['verdict']}" if e.get("verdict") else "") + "\n" for n, e in na.items()),
        ("\nFor a NOT A TEST CASE entry, agree only when the cited lines hold no test case of their own (a "
         "helper, a fixture, a call inside another test); a real test case left out is a test lost: disagree.\n"
         if any(e.get("kind") == "not_a_test" for e in na.values()) else ""),
        (f"\nRead each source test, the plan (`{ws.plan_dir}`) and the target code. For each: `tak tests verdict <test> agree|disagree "
        f"--reason \"...\" --ws {ws.root}`. Do not edit files. Finish: `tak verify tests {T.NA} --ws {ws.root}`.\n")])


def _translate(ws, tree, uid, _r) -> str:
    """A source test file's unit: translate it (a package's facade: its probe tests)."""
    inv = testunits.inventory(ws)
    t = next((x for x in inv["units"] if x["id"] == uid), None)
    if not t:
        raise TakError(f"unknown test unit {uid}")
    if t.get("package"):
        return _probe_tests(ws, tree, t)
    units = {x.id: x for x in build_units(ws, tree)}
    cands = [c["unit"] for c in t["candidates"] if c["unit"] in units]
    prof = ws.profile.target
    mapped = testmap.runner_checked(ws)
    refuses = ("tak refuses a test the runner sees in a support unit's files; your map is `{\"cases\": [], "
               "\"support\": \"<what the file is>\"}` (a match of the draft: none = not_a_test)")
    helpers = t.get("helpers") or []
    what = ("Translate every test case, 1:1, keeping every assertion. Each assertion checks what the library call "
            "returns, as the source test does: never put a value you chose (a constant, a flag of the test) where the "
            "source asks the library, or the test passes whatever the library answers.\n"
            + (f"This unit also translates the helper files {', '.join(f'`{h}`' for h in helpers)}: no test case of "
               # the list of the source test files has no agent of its own (no wrong decision of an agent behind
               # these words)
               "their own (the list of the source test files), so translate them as they are (every data row, helper and "
               # the units of the tests are parts of one agent's work, none waits for an agent (no wrong decision
               # of an agent behind these words)
               "value, same names), as the module the tests import, with no test in them. The test units that use "
               "them are written after this one and import your translation: register it with your files.\n"
               if helpers else "")
            if "support" not in t else
            f"This is a SUPPORT file: it holds no test of its own (the analysis: {t['support']}). Translate it as it "
            "is (every data row, helper and value, same names), as the module the tests import. Write no test in it "
            f"and no new test file for it ({refuses}): the tests "
            "that use it are other units, they import your translation. If the source file does have test cases of "
            "its own, translate them as tests and say so in your result, with the lines that hold them (`tak lint` will say a "
            "support file holds tests: that is advice only).\n")
    listed = ""
    d = sourcelist.draft(ws, t)
    ran = [c for c in d if c["by"] == "runner"]
    hints.offer(ws, "tests.source_cases", [f"`{c['source']}` `{c['name']}`" for c in d if c["by"] != "runner"][:400],
                "tak/testing/translated/sourcelist.py (the test cases the source language's parser finds, on the files the source's runner "
                "did not list)", "a draft of the test cases of the source file: where to start your map.")
    if ran:
        listed = (f"\n## The source's runner lists these {len(ran)} test cases\nThe map answers each (its tests, or "
                  "`none` with why):\n" + "".join(f"- `{c['source']}` `{c['name']}`\n" for c in ran[:400])
                  + (f"(and {len(ran) - 400} more: `tak tests list {uid} --ws {ws.root}`)\n" if len(ran) > 400
                     else ""))
    s = [f"# Translate test unit `{uid}`\n", _common(ws, rules=True),
         _paths("Source test files", [ws.source / f for f in t["source_files"]]),
         _in_code_note(ws, t), what, NOT_WEAKER, _support_used(ws, inv, t),
         _paths("Likely target modules under test (contracts + files)",
                [p for c in cands for p in [ws.contract_md(units[c].node), *units[c].owned_files[:6]]]),
         (f"\nTarget test conventions: tests under {prof.test_globs}.\n"
         "Do NOT change production code. If a test needs an API that does not exist, write the test against the\n"
         "contract anyway and note it in your result.\n"
         f"Register every test file you create: `tak tests register {uid} <files...> --ws {ws.root}`.\n"),
         MAP_NOTE.format(lang=prof.lang, uid=uid, ws=ws.root), listed,
         "" if mapped else (f"The {prof.lang} recipe lists no tests: tak looks for each target name of your map where "
                            "a test is defined in your files, so give the names as your tests define them.\n"),
         _skip_note(ws), _confirm_note(ws, uid), _judge_note(ws, uid),
         f"Finish: `tak verify tests {uid} --ws {ws.root}`.\n"]
    _pair_prompt(ws, "test_translate")
    return "".join(s)


def _in_code_note(ws, t: dict) -> str:
    """A source file that is code with its tests written in it (the analysis: a suite's "in_code"; a Zig `test` block,
    a Rust `#[cfg(test)]` module, a doctest). Its code is the code units' and is already translated; this unit
    translates its tests only."""
    mine = [f for f in t.get("source_files") or [] if f in set(analyze.base.in_code_files(ws))]
    if not mine:
        return ""
    return (f"\n{', '.join(f'`{f}`' for f in mine)} is code with its tests written in it (the analysis: a suite's "
            "\"in_code\"). Its code is translated by the code units (it is already in the target): translate only "
            "its tests, every one of them, into test files of the target that call the translated code, as the "
            "target's tests are written. Leave the code itself to its units.\n")


def _support_used(ws, inv: dict, t: dict) -> str:
    """The support files (data, helpers) a test names: their own units translate them first; the test imports those
    translations instead of writing its own copy."""
    byid = {u["id"]: u for u in inv["units"]}
    rows = []
    for sid in t.get("uses", []):
        if s := byid.get(sid):
            done = registered_unit_files(ws, sid)
            rows.append(f"- {', '.join(f'`{h}`' for h in s.get('helpers') or s['source_files'][:1])} (unit `{sid}`): "
                        + (", ".join(f"`{f}`" for f in done) if done else "not translated (its unit failed): translate "
                           "it yourself as it is, register it with your unit, add no test to it"))
    if not rows:
        return ""
    return ("\nSupport files this test uses (data, helpers), translated by an earlier unit; import these, do not "
            "copy or rewrite them:\n" + "\n".join(rows) + "\n")


def _probe_tests(ws, tree, t) -> str:
    name = t["package"]
    prof = ws.profile.target
    units = {x.id: x for x in build_units(ws, tree)}
    fac = [units[c["unit"]] for c in t["candidates"] if c["unit"] in units]
    uid = t["id"]
    text = "".join([
        f"# Facade tests from recorded probes: `{name}`\n", _common(ws, rules=True),
        (f"\nThe probes below called the REAL `{name}` library; `{t['probes']}` holds their recorded output.\n"
        f"Translate each probe ({t['est_cases']}) into one {prof.lang} test of the facade's public API, with the recorded\n"
        "output as the expected value (exact, byte for byte, after the same printing). Keep every case.\n"),
        _paths("Probes", deps.probe_files(ws, name)),
        _paths("Facade under test (spec, contract, files)",
               [deps.spec_md(ws, name), *[p for u in fac for p in [ws.contract_md(u.node), *u.owned_files[:6]]]]),
        (f"\nPut the tests in ONE integration test file named `{t['test_name']}` (test conventions: {prof.test_globs}),\n"
        "so failures are routed back to the facade. Do NOT change production code.\n"
        f"Register the file: `tak tests register {uid} <file> --ws {ws.root}`. Finish: `tak verify tests {uid} --ws {ws.root}`.\n")])
    _pair_prompt(ws, "test_translate")
    return text


def _h_cases(ws) -> str:
    return (f"2. `cases/*.json`: >= {ws.config['difftest']['min_cases']} cases covering the features in the source docs, derived from source tests' inputs (a budget: a program with less to cover may have fewer, saying why in config.json `\"budget\": {{\"min_cases\": \"<why>\"}}`),\n"
            "   README/usage examples and edge cases (errors, empty input, large input). Normalise nondeterminism.\n"            "   `stdin` and `files` take text, or bytes as {\"b64\": ...} / {\"hex\": ...}; outputs are compared byte for byte,\n"
            "   so a case may feed or print bytes that are not UTF-8.\n")


def _h_corpus() -> str:
    # the format by a command, not by the kit's code file (the story and the counts: tak/testing/schemas.py)
    return (f"3. `corpus` in config.json (required; its format: `{schemas.cmd('corpus')}`): the inputs to run both\n"
            "   programs on AT SCALE, beyond the hand-written cases: a glob of input files of the repo, or a command that cuts\n"
            "   the inputs out of a spec or test file (one file each into $TAK_CORPUS_OUT), the option sets that matter\n"
            "   (each input runs with each), and how the input is fed. tak adds byte variants of each input (bytes that are\n"
            "   not UTF-8, NUL, BOM, a cut character; leave them on), records the source's answers once, and compares the\n"
            "   target with them in every round, thousands of runs. Use every example the repo has (spec examples, test\n"
            "   inputs, sample files). Only when the program reads no input to vary: `corpus_none_reason`.\n"
            "   Declare EVERY option of the program in the entry's \"params\" (its docs, its usage text, the API's\n"
            "   parameters), each with its values as argument lists, [] for not given and a wrong value too, e.g.\n"
            "   {\"encoding\": [[], [\"--encoding\", \"cp1251\"], [\"--encoding\", \"nope\"]], \"output\": [[], [\"-o\", \"out.txt\"]]}:\n"
            "   tak runs every pair of values of two options (and of an option set) together; one flag at a time never\n"
            "   shows a fault that needs two. A driver takes the API's options from its argv, so the corpus can vary them.\n"
            "   A result written to a file is behaviour like stdout: list each file a run writes in its folder in\n"
            "   \"expect_files\" (of the entry, and of a case); tak counts the files the old program writes that nothing\n"
            "   compares and sends them back to you (or say why one is not behaviour in its program's\n"
            "   \"files_not_compared\").\n")


def _h_reach() -> str:
    # the format by a command, not by the kit's code file (the story and the counts: tak/testing/schemas.py)
    return (f"4. A library: \"reach\" in config.json (its format: `{schemas.cmd('reach')}`), how to build the programs "
            "with the\n"
            "   target's coverage tool and print what ran: tak runs every case and corpus run with it once the harness\n"
            "   passes, and names each public function of the plan's api rows that no run reaches. Call every entry point\n"
            "   the plan maps (both a text and a bytes form of one source function, validators, lookups by name), or say\n"
            "   in \"not_called\" why no driver can call one. Only when the target's runs cannot be measured:\n"
            "   `reach_none_reason`.\n")


def _harness_source(ws, tree) -> str:
    """The source side of the harness: the old code's programs, the inputs, and so the answers. No target in it."""
    hints.offer(ws, "harness.error_kind.source", ws.profile.source.error_kind,
                f"the {ws.profile.source.lang} profile's error_kind", "How a driver of this side can print an error's kind.")
    # Libraries whose callers stay in the old language (the new code loaded as a module of that language): the
    # source's own tests can all pass on the new code while tests no run saw fail, many for what a caller does to
    # an object and not for a value (a member with no setter, a class that is no base type, a copy handed back for
    # the object stored). The drivers printed only what the functions return: no member assigned or deleted, no
    # weak reference taken. measured: wrong 4 of 4 without the hint (a fifth try wrote no driver), 2 of 5 with it
    # (right = a driver that does two kinds of these things to the library's objects, and a case uses them); kept
    # by a design choice, the two wrong tries being the cheap tier's. A driver that asked found real differences.
    if (use := ws.profile.source.caller_use) and callers.callers(ws):
        hints.offer(ws, "harness.caller_use", use, f"the {ws.profile.source.lang} profile's caller_use",
                    "What code that calls a library in this language does with its objects besides calling them. A "
                    "driver can do each to the objects it builds and print what happened (done, or the error's kind; "
                    "the language's own test for \"the same object\"), so the new code is asked the same.")
    dt = difftest.dt_dir(ws)
    return (f"# Differential-test harness: the source side\n{_common(ws)}\n"
            "The differential test runs the old and the new program on the same inputs; what the old code prints is the\n"
            "answer. The harness is written in two parts. You write the SOURCE side: how the old code is built and run,\n"
            # One agent writes both sides, the target side once the new code is there, and a later change of this
            # side is taken and said in the report (no wrong decision of an agent behind these words).
            "the inputs, and so the answers. The target side is written after it, once the new code is there, to what\n"
            "this side prints. tak holds this side from the moment it passes (a change of it after that is said in the\n"
            "run's report), so write it as the\n"
            "old code is, not as the new code will be: do not read the target folder or the plan's target names to decide\n"
            "what to print. Leave the target's keys out (`target_build`, a program's \"target\", \"target_files\", a\n"
            "driver's \"target\", \"reach\"): your check builds and runs the old code only.\n"
            # the format by a command, not by the kit's code file (the story and the counts: tak/testing/schemas.py)
            f"Write it in `{dt}` (the format of each file: `{schemas.cmd('difftest')}`):\n"
            "1. `config.json`: `source_build`, how to build the source (it runs in a scratch COPY of the source; never build\n"
            "   inside the source repo), and `programs`: each with its \"source\" (a path relative to the copy).\n"
            + (f"   The usual {ws.profile.source.lang} build is `{ws.profile.source.build}`; use the repo's own way when it has one.\n"
               if ws.profile.source.build else "") +
            "   If the source is a library with no executable, write a tiny driver program of the old library (built in the\n"
            "   copy by the build command) that exercises the public API from argv/stdin, and say where its code is:\n"
            # one agent builds both sides: the new library's driver is written from this one (no wrong decision of
            # an agent behind these words)
            "   \"driver\": {\"source\": [<files>]} (absolute, or relative to the run folder). The driver of the new library\n"
            "   is written from this one and asks the same things in the same order, so call every reader\n"
            "   on every object, with no condition, and print exactly what each returns (a null, nil, None or an error\n"
            "   included). A driver never writes a value its library did not return.\n"
            + sourceside.RULE
            + _h_cases(ws) +
            _h_corpus() +
            "4. A library (users call its API from their code): a driver program in `programs` with \"api_dump\": true\n"
            "   that reads an input on stdin, builds it with the public API and prints EVERYTHING the API can\n"
            "   read back (every reader function of every object, walking the whole structure, each printed as it returns,\n"
            "   never a value the driver chose), and a corpus entry running it. The program's output alone can hide what\n"
            "   the API returns. Only when that cannot be done: `api_dump_none_reason`.\n"
            "5. The error side. When the library raises or returns an error, a driver prints its KIND with its message\n"
            "   (the source's own name of it: the class, type or code a caller tells apart) and exits non-zero. Give the\n"
            "   corpus and the cases inputs and options that make the old code fail (a wrong option, an unknown name or\n"
            "   encoding, an input it rejects): tak counts the runs where the old code fails, per program, and a program\n"
            "   with none has its error side never compared (or say why none can, in its program's \"no_errors_reason\").\n"
            "   A source side you write (a driver, a twin) answers EVERY input that is not empty: one it cannot read gets\n"
            "   a line that says so, never nothing. tak counts its runs that print nothing and exit 0 on such an input\n"
            "   and sends them back (or say why nothing is the old code's own answer there: `\"silent_reason\":\n"
            "   {\"<program>\": \"<why>\"}`).\n"
            + reach.harness_note(ws) +
            f"Read `{tree.doc_path(ROOT)}` and the source tests for inputs.\n"
            + _io_facades(ws) + _diff_answers(ws) +
            f"Finish: `tak verify harness source --ws {ws.root}` must print \"ok\": true (source builds, its programs exist, cases are deterministic).\n"
            + _verify_time(ws))


def _harness_target(ws, tree) -> str:
    """The target side of the harness, written to the source side tak holds."""
    hints.offer(ws, "harness.error_kind.target", ws.profile.target.error_kind,
                f"the {ws.profile.target.lang} profile's error_kind", "How a driver of this side can print an error's kind.")
    hints.offer(ws, "harness.coverage", ws.profile.target.coverage, f"the {ws.profile.target.lang} profile's coverage",
                "How the target's programs can be built with a coverage tool and what it prints (\"reach\").")
    dt = difftest.dt_dir(ws)
    return (f"# Differential-test harness: the target side\n{_common(ws, rules=True)}\n"
            f"The source side of the harness is written and checked (`{dt / 'config.json'}`: `source_build`, each program's\n"
            "\"source\", the corpus; the cases, the twins, the source drivers): the old code's answers are recorded from it,\n"
            # one agent owns both sides: a change of the source side is said in the report, not put back (no wrong
            # decision of an agent behind these words)
            "and they are THE ANSWER. tak holds that side: a change of it after it passed is said in the run's report.\n"
            "You write the TARGET side to it\n"
            # the format by a command, not by the kit's code file (the story and the counts: tak/testing/schemas.py)
            f"(the format of each file: `{schemas.cmd('difftest')}`):\n"
            "1. `config.json`: `target_build` (how the target's programs are built, run in the target) and each program's\n"
            "   \"target\" (a path relative to the target). A real program of the product (the repo's own CLI) has no file\n"
            "   of yours: give its path.\n"
            "2. A program whose source side is a driver (a small program that calls the old library) needs a driver of\n"
            "   the new library: write it as an extra bin in the target, and list its files in the program's\n"
            "   \"target_files\" (relative to the target, a folder ends in `/`, e.g. [\"<the driver's folder>/\"]; [] when none\n"
            "   of it is in the target): they are only for this measure, they stay in the target for the rounds and the\n"
            "   delivery leaves them out. Add where its code is: \"driver\": {\"source\": [as it is], \"target\": [<files>]}\n"
            "   (the same file on both sides when one driver is built against both libraries).\n"
            "   The two drivers must ASK the same things: call every reader the source driver calls, on every object, with\n"
            "   no condition the other side does not have, in the same order, and print exactly what the new library\n"
            "   returns (a null, nil, None or an error included).\n"
            "   The two outputs are compared as text, so your driver prints each answer of the new library in the words\n"
            "   the source side uses for that answer (its word for a missing value, the source's name of an error's\n"
            "   kind: the plan's api rows map the old error classes to the new types). That is all your driver changes:\n"
            "   how an answer is written, never what the answer is. A driver never writes a\n"
            "   value its library did not return (a null for a kind of object you think has none, a default): then both\n"
            "   sides print the same while the new library is never asked. Where the new library cannot say what the\n"
            "   old one says (its type has no \"missing\", two answers of the old code come back as one), print what it\n"
            "   returns and let the outputs differ: that is a real difference, and the test rounds send it to the code.\n"
            # Item 3 said the source side was another agent's ("not yours to change ... say it in config.json
            # source_side_wrong: the list goes to its builder one time only"), and item 2 ended with a reviewer of
            # the two drivers. Neither is true any more; the rule itself (never to make the two agree) stays. No
            # wrong decision of an agent is behind the change.
            "3. The source side is not changed to fit what the new code prints. Change it only when it is wrong itself\n"
            "   (it does not pass the old code's input or answer through as it is, it cannot run, it asks what no caller\n"
            f"   can), and then run `tak verify harness source --ws {ws.root}` again before this check.\n"
            + _h_reach()
            + reach.harness_note(ws) + sourceside.target_note(ws) +
            f"Finish: `tak verify harness --ws {ws.root}` must print \"ok\": true (both sides build, programs exist).\n"
            + _verify_time(ws))


def _verify_time(ws) -> str:
    """How long `tak verify harness` can run, from this run's corpus budget: when the corpus
    is not recorded for the config as it is, the check records the old program's answers first, each run twice, for
    up to twice `corpus_budget.seconds` (tak/testing/diff/corpus.py record)."""
    try:
        s = corpus.budget(difftest.config(ws) or {})["seconds"]
    except (TakError, ValueError, TypeError, OSError):   # no config yet, or one being written: the kit's default
        s = corpus.DEFAULT_BUDGET["seconds"]
    return (f"The check can take long: when the corpus or the old side changed since its answers were recorded, it "
            f"records them again first, for up to {max(1, round(2 * s / 60))} minutes (twice `corpus_budget.seconds`, "
            f"{s} now), on top of the builds. See the note above on long commands.\n")


def _diff_answers(ws) -> str:
    """Cases that give no answer on the source: the rules of `cannot_run`, and the last check's open ones in draft
    groups (tak/testing/diff/difftest.py source_check, tak/testing/answers.py)."""
    out = ("tak runs every case twice on the source at the verify step. A case whose two runs differ in what it "
           "compares (`flaky`), or whose program could not start or never ended (`did_not_run`), is no answer: fix it "
           "(a `normalize` rule for a time, an address, a temp path; a longer `timeout`; a right path), or, only when "
           "it cannot run here at all, answer it in `cannot_run` of config.json: a list of entries, each with "
           "\"cases\": [ids] or \"match\": \"<a regex of ids>\". A case can also come back later: the old code no "
           "longer gave the answer recorded for it when tak ran it once more before a fixer; its log has both outputs. "
           "Treat it as `flaky`. " + answers.rules(named=True) + "\n")
    d = read_json(difftest.check_path(ws), default={}) or {}
    open_ = answers.open_records((d.get("cases") or {}).values(), ("flaky", "did_not_run"))
    if open_:
        out += (f"The last check ({difftest.check_path(ws)}) found {len(open_)} such cases not answered yet, in "
                "groups (a draft by what each printed last, or the first line its two runs differ on): "
                + answers.drafts_text(ws, open_, groups=30, ids=5, states=("flaky", "did_not_run")) + ".\n")
    return out


def _io_facades(ws) -> str:
    lock = deps.load_lock(ws) or {}
    io = [(n, p) for n, p in sorted(lock.get("packages", {}).items()) if p.get("io", "none") in ("network", "llm")]
    if not io:
        return ""
    rows = "\n".join(f"- `{n}` ({p['io']}): env {', '.join(p.get('env', [])) or '?'}" for n, p in io)
    return (f"\nThe program talks to external services through these dependencies:\n{rows}\n"
            f"Make cases offline and deterministic: write canned responses to `{difftest.dt_dir(ws) / 'stubs'}/*.json`\n"
            # the format by a command, not by the kit's code file (the story and the counts: tak/testing/schemas.py)
            f"(their format: `{schemas.cmd('stub')}`) and add to config.json\n"
            '  "stub_server": {"env": {"<ENV_VAR>": "http://127.0.0.1:{port}/<base path>"}}\n'
            "tak starts the stub server and sets these env vars for both the source and the target run.\n")
