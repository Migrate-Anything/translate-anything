# Migration report — c → rust

- Source: `<source>`
- Target: `<ws>/target`
- Generated: <t>

## How far to trust this delivery

3 warnings: 3 gone on with (every line: .tak/warnings.jsonl).

Test suites or measures that did not build or run (what they check is not checked):

- integrate `tests` (module cli): no test case ran on its code (no translated test, no mixed-build case)

| check or kind | warnings |
|---|---|
| `hybrid.checks` | 1 |
| `integrate.module_unchecked` | 1 |
| `target.unheld_files` | 1 |

| module | warnings |
|---|---|
| core | 1 |
| cli | 1 |
| (whole repo) | 1 |

| phase | unit | what tak did | last error | then |
|---|---|---|---|---|
| integrate | `core:hyb.core` | gone_on | [hybrid.checks] your check `false` (a try that fails) exits 1 on the mixed build: | the mixed build goes on to its rounds (the kept suites' cases are the measure) |
| integrate | `cli:tests` | gone_on | no test case ran on its code (no translated test, no mixed-build case) | the module is done, but not checked |
| report | `target:unheld` | gone_on | 10 file(s) of the target are on no book of tak's (no unit owns them; no measure, test or docs step lists them): `.fake_tests.json`, `core/csrc/eval.c`, `core/csrc/eval.h`, `core/csrc/eval.o`, `core/cs | they ship as they are; REPORT.md (Files on no book) lists them |

- Final check of the whole target (round 1): build ok, tests 1/1, mixed-build cases 6/6; 0 failures left

How the code still in the old language reaches the new code (the boundary-designer's ways):

- module `core`: `c-abi` for 1 caller; mixed build 6/6 cases pass (round 1).

Test suites of the old repo not run as they are on the new code (a kept suite, with the old code's own answers, is the strongest measure; these are not):

- `tests/` (c) is `translate`, not run as it is on the new code: unit tests of eval. The suite reviewer agreed.

## Structure

- Source modules: 5 (4 leaves)
- Implementation/integration units: 0
- Implement step receipts (when that step ended): {'total': 0}

## Review of translated functions

All modules: 1 functions: 0 done, 0 hollow, 0 missing, 0 not needed; 0 units with findings, 1 batches not reviewed.

### Module `core`

A reviewer read each source function next to its target code after the implement step, once, before the test loop (tak/testing/target/review.py). Hollow: the target item exists but does not do the work; missing: no target code does it. Nobody read the code again after the test loop: the counts are of the code as the reviewer read it.

| unit | functions | done | hollow | missing | not needed | not reviewed |
|---|---|---|---|---|---|---|
| `ROOT` | 1 | 0 | 0 | 0 | 0 | 1 batch(es) |

## Run log

Machine-readable: `.tak/runlog.json`.

| field | value |
|---|---|
| Lines of code (source → target) | <loc> |
| Cost | not known (CodeWiki not measured for 3 of its runs: no usage in their metadata.json) (2 of 2 agents not measured: their program's card reads no tokens) |
| Cost per model | — |
| Cost per phase | codewiki not measured, integrate not measured, testfix not measured |
| Wall time | <n> h total, <n> h in 0 driver runs (their waits on workflows in it) |
| Wall time per phase | <hours> |
| Time waiting on the model | not measured (the agent program's log does not say) |
| Input read from the cache | — |
| Models that answered | not measured (the agent program's log does not say) |
| Context compactions | not measured (the agent program's log does not say) |
| Tool calls | not measured (the agent program's log does not say) |
| API errors | none |
| Agent program | fake (version not known) (2 agents, each a process of its own) |
| Interruptions | 0 |
| Human hours | 0.0 (0 entries) |
| Test pass rate | — |
| Difftest | — |
| Acceptance | — |
| Kept source test suites | — |
| Red flags | `unsafe` 0, `unwrap` 0 |
| Leftover stubs | `todo!(` 0; 0 units with advice in their code |
| Review of translated functions | 1 functions: 0 done, 0 hollow, 0 missing, 0 not needed, read once before the test loop; 0 units with findings, 1 batches not reviewed |

| phase | agent | model | effort | units ok | cost | agent hours |
|---|---|---|---|---|---|---|
| integrate | master-fixer | claude-opus-5-5 | high | 1/1 | not measured | 0.00 |
| testfix | master-fixer | claude-opus-5-5 | high | 1/1 | not measured | 0.00 |

## Models

Resolved from the `models` config (first try; see `tak models`). A tier that config `models.map` points at another model shows both: `tier → the model it runs on`.

| phase | agent | model | effort |
|---|---|---|---|
| * | driver | (driver) | high |
| analyze | source-analyst | claude-opus-5-5 | high |
| analyze | module-splitter | claude-opus-5-5 | high |
| analyze | test-placer | claude-opus-5-5 | high |
| analyze | lang-profiler | claude-opus-5-5 | high |
| analyze | recipe-writer | claude-sonnet-5-5 | high |
| analyze | bridge-writer | claude-opus-5-5 | high |
| analyze | test-judge | claude-opus-5-5 | high |
| gen | generator-porter | claude-opus-5-5 | high |
| gen | integrator | claude-sonnet-5-5 | high |
| deps | dep-lister | claude-opus-5-5 | high |
| deps | dep-resolver | claude-opus-5-5 | high |
| deps | dep-architect | claude-opus-5-5 | high |
| boundary | boundary-designer | claude-opus-5-5 | high |
| env | env-installer | claude-sonnet-5-5 | high |
| plan | planner | claude-opus-5-5 | high |
| decide | decision-reviewer | claude-opus-5-5 | high |
| decide | planner | claude-opus-5-5 | high |
| scaffold | scaffolder | claude-sonnet-5-5 | medium |
| scaffold | integrator | claude-sonnet-5-5 | high |
| implement | implementer | claude-opus-5-5 | high |
| implement | integrator | claude-sonnet-5-5 | high |
| complete | implementer | claude-opus-5-5 | high |
| complete | integrator | claude-sonnet-5-5 | high |
| complete | master-fixer | claude-opus-5-5 | high |
| review | code-reviewer | claude-opus-5-5 | high |
| tests | harness-builder | claude-opus-5-5 | high |
| tests | measure-master | claude-opus-5-5 | high |
| testfix | master-fixer | claude-opus-5-5 | high |
| integrate | hybrid-builder | claude-opus-5-5 | high |
| integrate | master-fixer | claude-opus-5-5 | high |
| resplit | module-splitter | claude-opus-5-5 | high |
| materials | materials-surveyor | claude-sonnet-5-5 | high |
| materials | materials-writer | claude-sonnet-5-5 | high |
| materials | materials-reviewer | claude-opus-5-5 | high |
| deliver | deliverer | claude-opus-5-5 | high |
| * | retry after 1 tries | claude-opus-5-5 | high |
| implement | implementer, units <= 6000 tokens | claude-sonnet-5-5 | high |
| complete | implementer, units <= 6000 tokens | claude-sonnet-5-5 | high |

## Source analysis

Roles (reviewed; `<ws>/.tak/analyze/ANALYSIS.md`): migrate 7, build 1, test 1

## Modules

Migrated one by one: core → cli.

| module | lines | test rounds (last: pass rate, difftest) | mixed build (last round: passed) | hours | agents' cost | units sent (retries) |
|---|---|---|---|---|---|---|
| `core` | 122 | — | 6/6 (round 1) | <n> | not measured | 5 (0) |
| `cli` | 14 | — | not needed | <n> | $0.0 | 2 (0) |

| edge | way | checked by | final wire |
|---|---|---|---|
| `cli` → `core` | `c-abi` | mixed build 6/6 cases pass (round 1) | drop: only cli called it |

No old-build check of the edges: no kept test suite built the source, or no boundary reads object files, so the edges are only what the code's include / import lines show.

Final check: build ok; tests 1/1; every module's mixed-build cases 6/6.

## Tests

### Test coverage by module

**Not checked** (no test case ran on their code; they count in no pass rate): `cli`

| module | integrate | passed / total |
|---|---|---|
| `core` | 6/6 | 6/6 |
| `cli` | — | 0/0 |

Pass rate over the 1 checked modules (of 2): 6/6 = 100.0%. The 1 modules not checked are left out of it.


## The fix loop of the mixed build, module `core`

One agent owned the loop (tak/phases/common/master.py): it chose what to fix, measured when it chose, and said when it was done. It started from round 0 and the last round it measured is round 1; tak measured nothing after it, so code it changed after that round is newer than these numbers.

What it said: done

| part of the measure | round 0: passed / ran | round 1: passed / ran | |
|---|---|---|---|
| mixed build | 2 / 6 | 6 / 6 |  |

## The fix loop of the final check

One agent owned the loop (tak/phases/common/master.py): it chose what to fix, measured when it chose, and said when it was done. It started from round 0 and the last round it measured is round 1; tak measured nothing after it, so code it changed after that round is newer than these numbers.

What it said: done

| part of the measure | round 0: passed / ran | round 1: passed / ran | |
|---|---|---|---|
| tests | 0 / 1 | 1 / 1 |  |
| mixed build | 6 / 6 | 6 / 6 |  |

## Materials

Files in the source that are not code (README, docs, licence, images, ...).

drop: 1 (of 1 files).

| source | verdict | target | files | reason |
|---|---|---|---|---|
| `Makefile` | drop | — | 1 | test |

## Files on no book

`<ws>/target` holds 10 files that no unit of the plan owns and no measure, test or docs step lists. tak commits them with the code. Some are real (a file a unit wrote and did not list), some are what a command an agent ran there left behind. Look before you ship:

- `.fake_tests.json`
- `core/csrc/eval.c`
- `core/csrc/eval.h`
- `core/csrc/eval.o`
- `core/csrc/lexer.c`
- `core/csrc/lexer.h`
- `core/csrc/lexer.o`
- `core/csrc/parser.c`
- `core/csrc/parser.h`
- `core/csrc/parser.o`


## Contracts

No unit's code breaks a contract of the run (forbidden patterns).

## Advice left in units' code

A fresh scan with the target profile's rules. A unit is done when its files build and its declared tests pass; this advice decides nothing, and a rule can be wrong (a marker in a string). The code-reviewer read it.

- 0 units with advice now.
- Markers in all target code (comments too): `todo!(` 0, `TODO` 0

## Notes

- [info] module core starts (1 of 2)
- [warn] module core: integrate hyb.core: gone on with ([hybrid.checks] your check `false` (a try that fails) exits 1 on the mixed build:); the mixed build goes on to its rounds (the kept suites' cases are the measure)
- [info] module core: mixed build round 1 (the last one measured): it passes
- [info] module core done
- [info] module cli starts (2 of 2)
- [warn] module cli: integrate tests: gone on with (no test case ran on its code (no translated test, no mixed-build case)); the module is done, but not checked
- [info] module cli done
- [info] final check round 1 (the last one measured): build ok, tests 1/1, mixed-build cases 6/6
- [warn] report target:unheld: gone on with (10 file(s) of the target are on no book of tak's (no unit owns them; no measure, test or docs step lists them): `.fake_tests.json`, `core/csrc/eval.c`, `core/csrc/eval.h`, `core/csrc/eval.o`, `core/cs); they ship as they are; REPORT.md (Files on no book) lists them
