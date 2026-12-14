"""Acceptance tests: can a user still do task X with option Y?

The files of .tak/acceptance/ and the format of a case are SCHEMA below (`tak schema acceptance`): the text for the
agent that writes them. For who changes this code: the public API a run keeps is tak/boundary/publicapi.py; which
case calls which name is read from each case's object file (tak/testing/acceptance/calls.py: the boundary's
snippet_compile and link_undefined); the stubs are tak/testing/stub.py; bytes are kept by tak/core/octets.py; the
check of a case's `from` is tak/testing/acceptance/mining.py (acc.from); the answers of a case are
tak/testing/answers.py; the stand-in is tak/testing/standin.py and `normalize` tak/testing/normalize.py.
"""

# callers reach each part through the package: acceptance.run.run_cases(ws, ...), acceptance.judge.final(ws)
from tak.testing.acceptance import base, calls, checks, judge, mining, run  # noqa: F401

# The format, as the agent that writes these files reads it: `tak schema <name>` prints this text (tak/testing/schemas.py).
# It names no file and no function of the kit. It is one of the words an agent reads: a change to it is measured
# first (the step run again 5 times, before and after). Notes for who changes the code are in the module docstring.
SCHEMA = r"""Acceptance tests: can a user still do task X with option Y?

Built in the tests phase, run and fixed in testfix. Three ways to find the cases (acceptance.kind app | library |
both, or auto: the `acc.features` agent picks one):
  kind               a source with no entry point is a library; else the `acc.features` unit decides (a test
                     program or a fuzzer with a `main` does not make a library an app)
  app / CLI source   one `acc.features` unit lists every user-facing feature and option (source docs, README,
                     --help) into features.json, then one `acc.<group>` unit per feature group writes cases.
  library source     tak lists the source modules (tree leaves); the API cases come from the source repo itself:
                     one `acc.api.<n>` unit per few API modules (api_batch; siblings of the tree together) reads
                     their docs, public headers, the README and examples (the repo's own tests: read, not copied)
                     and writes snippet cases, each module a case or a reason in notes/<unit>.json.
                     With acceptance.mining=true (off by default), `tak acceptance mine` instead finds repos that use
                     the library (pair profile `source.dependents`), clones them as data and maps what they use to
                     modules; one `acc.repo.<slug>` unit per picked repo turns its tests / calling code into cases;
                     mining skipped (by a human, or by --yolo after it failed) falls back to the acc.api units.
  both               a program users run AND a library users call (a parser library with its CLI): the app's
                     feature groups, plus the acc.api units, plus (mining on) downstream repos for the modules still
                     short of cases_per_module.
A snippet's target side: in the target language (`target_snippet`), or, when the plan of a one-module repo has an
export layer whose boundary profile has snippet_build / snippet_run (c-abi), the SAME source file built against the
target's library (`target_flags`): it checks the very API the callers keep, with nothing translated. A name the layer
does not export yet fails the link; that failure goes to the layer's unit with the names.
Such a linked case runs once more under the boundary's memory checker (snippet_sanitize), on the old library when
recorded ("memory" in its expected file) and on the target each round (round_<r>/out/<id>.memory.json): clean on
the old library and not on the target fails it at step "memory", routed to the layer's unit. Each acc.api unit of
such a plan writes a case marked "threads" (made in one thread, used and freed in another; its source starts a
thread, the boundary's thread_start), or the reason in notes/<unit>.json under "#threads" (advice: lint acc.threads).
Each name of the public API the run keeps is called by some linked case or kept C suite,
or its owning acc.api unit gives the reason in notes/<unit>.json under the name (tak reads the names a case calls
from its object file).
A repo split into modules: the same units run at the repo level, right after the
analysis and the kept suites' baselines, with no CodeWiki docs: entry points the parser finds (@main), modules
are the ids of modules.json, and a `cli` case's program is a file of a kept suite's build (programs.json), so the
source side runs it from that build, a module's mixed build from the mixed copy (its `exact` cases that cover the
module), and the final wire from the wire's copy (every case, `llm` ones judged). A repo with no kept suite: the
acc.features unit says how to build the programs on the source (build.json; tak builds it in .tak/acceptance/source),
each mixed build builds them too, and a wire unit `wire.acc.build` builds them against the whole target. A library:
mining maps a downstream repo's use to modules by the names each module's interface files declare (the profile's
the parser's @decl names) instead of the docs; snippet cases are written with their source side only, and a wire unit
`wire.snip.<builder unit>` writes the target side once the target's API is final (target_snippets.json).

.tak/acceptance/
  programs.json        split repo: {"<name>": {"suite": "<kept suite id>", "path": "build/bin/tool"}}: a `cli`
                       program is that file of the suite's build (written by acc.features); {"path": ...} with no
                       suite: a file of the acceptance build below
  build.json           split repo with no kept suite: {"source_build": "make"}, how the programs build in a fresh
                       copy of the source (tak: .tak/acceptance/source)
  target_snippets.json split repo: {case id: the target side's snippet file, relative to target/} (wire.snip units)
  wrong_snippets.json  tak: snippets a fixer reported as translated wrong, and the re-check's answer (see below)
                       (also a snippet's target side sent back whole: it did not build, or a unit's fix needs it)
  features.json        app:     {"kind": "app", "features": [{id, title, group, options, evidence, no_case_reason}],
                                         "backends": [{id, title, features}]}
                       library: {"kind": "library", "reason": "...", "package": "yaml", "modules": [...],
                                 "features": [{id, title, group, "surface": "api", module, evidence}]}
                                (the API's behaviours the docs, README or spec name, each with its module; its acc.api
                                unit writes a case per feature or a reason; or "api_features_none_reason")
                       both:    both of the above in one object, "kind": "both"
                                (`package`: the name downstream code includes or imports, for mining; `modules`: the
                                API modules cases aim at; written by acc.features, or by tak when it failed: every leaf)
  cases/<id>.json      one case (schema below), written by builder units
  fixtures/<id>/...    input files of a case (a tiny sample repo, a snippet, ...)
                       backends: the kinds of outside service the program can work with (an LLM API by key, an LLM
                                CLI by subscription login, Postgres, S3, ...); [] when none. App: each one needs a
                                live case (`covers.backends` + `needs` or `services`); library: optional, reported.
  needs.json           `acc.needs`: how a human meets each need, for NEEDS.md:
                       {"env:KEY" | "check:<name>": {title, why, steps: [...],
                                                     settings: [{name, required, default, meaning}]}}
  notes/<unit>.json    an acc.repo unit's reason for writing no case: {"why", "seen": [<file>:<line> of the clone]}
  notes/<unit>.json    an acc.api unit's reasons per module it wrote no case for: {"<module>": "<why>"}
  api_units.json       tak: acc.api.<n> -> the API modules it writes cases for
  skips.json           `tak acceptance skip`: {all, unmet, mining, cases{}, features{}, modules{}} -> reason
  NEEDS.md             unmet needs, for the human review stop
  expected/<id>.json   the source's output (tak runs it: `tak acceptance record`)
  stubs/<id>/*.json    HTTP traffic recorded on the first live run, replayed later (`tak schema stub`)
  results_<r>.json     test round r on the target; round_<r>/out/<id>.json its outputs
  round_<r>/judge/     batches.json and <case>.json verdicts (`tak acceptance verdict`)
  mined/               candidates.json, status.json, <repo>/ shallow clones (untrusted data; never built or run);
                       a clone uses the library when the profile's import reader finds an import of it (`draft`)
  repos.json           picked repos: unit id -> {repo, dir, aim}

Case (`cases/<id>.json`):
  {"id": "generate-basic", "unit": "acc.generate", "task": "generate docs for a tiny repo",
   "kind": "cli",                                    # cli: a program from .tak/difftest/config.json
   "program": "codewiki", "args": ["generate"], "stdin": null, "env": {},
   "kind": "snippet",                                # snippet: code that uses the library
   "source_snippet": "fixtures/<id>/use.py",         #   source side, relative to .tak/acceptance (pair probe_run)
   "target_snippet": "examples/acc_x.<ext>",        #   target side, relative to target/ (pair snippet_run), or
   "target_flags": "-I{src}/include {target_dir}/release/libx.a -lm",  # the source file itself on the target's
                                                     #   export layer (boundary snippet_build; {src}, {target_dir})
   "flags": "",                                      #   {flags} of probe_run ({src} = scratch copy of the source)
   "threads": true,                                  #   an object made in one thread, used and freed in another
   "files": {"in.txt": "..."} | "fixture": "fixtures/<id>/repo",   # inputs, copied into the run's temp dir
                                     # stdin and files: text, or bytes as {"b64": ...} / {"hex": ...}; outputs are
                                     # kept and compared byte for byte
   "covers": {"features": ["generate"], "modules": ["CLI"],        # failures are routed through these
              "backends": ["subscription"]},                       # the backends of features.json it uses
   "needs": {"env": ["ANTHROPIC_API_KEY"],                          # a check must FAIL when the need is not met
             "checks": [{"name": "claude login", "cmd": "test -s "$HOME/.claude/.credentials.json""}]},
   "services": [{"env": "ANTHROPIC_BASE_URL", "upstream": "https://api.anthropic.com"}],
   "judge": {"mode": "exact" | "llm", "compare": ["stdout", "exit_code"], "normalize": [["rx", "rep", "why"]],
             "expect_files": ["docs/overview.md"], "intent": "the overview names every module"},
   "timeout": 600,
   "from": ["src/app.py:12"],                        # an acc.repo.* case: the lines of the repo's clone it comes
                                                     #   from (tak checks that each line is there)
   "expect_error": {"sign": "...", "why": "..."}, "cannot_run": {...}}   # the unit's answers, see below
Judging: step 1 (hard) the run succeeds: same exit code as the source, no timeout, `expect_files` exist (paths in the
case's folder, no `..`; a folder is read as each of its files, as difftest reads it).
Step 2: `exact` compares `compare` fields after `normalize` (stdout whole, by a hash: a run keeps its last 20,000
characters for a fixer to read); `llm` is scored by an acceptance-judge agent
against the source's output; a case passes at score >= acceptance.judge_threshold.
Recording runs each case twice on the source and keeps what it did ("state" in its expected file): `fails` (it ends
with an exit code other than 0), `flaky` (the two runs differ, or one of them did not run), `did_not_run` (both: a
timeout, a program that could not start, a snippet whose shell exits 126/127; or expect_files missing), `setup` (a snippet that never reached the source's code: the profile's setup_error;
recorded again when the env setup changes). Nothing stops the recording. Each case that is not `setup` goes back to the unit that wrote it with both runs (`tak show
source:acc:<id>`), which fixes it or answers it in the case: an error path says so,
  "expect_error": {"sign": "<words of the error, in both runs>", "why": "<the error the user meets>"}
(the sign may not be the setup_error), and a case that cannot run here at all gets "cannot_run": {"kind", "sign",
"evidence": ["cmd:<log>:<a>-<b>"], "why"}. Answers are left out of the case's hash: they are
checked against the runs, not recorded again. Out of the unit's tries, an unanswered case is left out (status
`unanswered`); an answered one is `left_out`; REPORT.md lists both.
Recording also runs each `cli` + `exact` case with the program replaced by a stand-in that does nothing:
a case that still passes is weak ("weak" in its expected file) and goes back to the unit that
wrote it; after that unit's tries it is not counted (status `weak`). A case of any kind and any judge whose
`judge.normalize` rules erase the source's output is weak the same way ("weak": "erased").
"""
