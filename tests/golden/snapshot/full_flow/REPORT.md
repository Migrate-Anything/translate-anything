# Migration report — c → rust

- Source: `<source>`
- Target: `<ws>/target`
- Generated: <t>

## How far to trust this delivery

1 warning: 1 gone on with (every line: .tak/warnings.jsonl).

| check or kind | warnings |
|---|---|
| `target.unheld_files` | 1 |

| phase | unit | what tak did | last error | then |
|---|---|---|---|---|
| report | `target:unheld` | gone_on | 2 file(s) of the target are on no book of tak's (no unit owns them; no measure, test or docs step lists them): `.fake_tests.json`, `bin/tinycalc` | they ship as they are; REPORT.md (Files on no book) lists them |

- Delivered code (test round 1, the last one the fix loop's agent measured): translated tests 2/2 pass; difftest 5/5 cases match the old program

## Structure

- Source modules: 5 (4 leaves)
- Implementation/integration units: 6
- Implement step receipts (when that step ended): {'total': 6, 'ok': 6}

## Translated size per unit

Lines of code (no comments, no blank lines) of the source files each unit translates, and of the files it wrote, lowest share first. A unit far below the others may hold a sketch, not a translation.

| unit | source files | source lines | target lines | target / source | hollow or missing |
|---|---|---|---|---|---|
| `Parser` | 2 | 53 | 1 | 2% | — |
| `Lexer` | 2 | 37 | 1 | 3% | — |
| `Evaluator` | 1 | 19 | 1 | 5% | — |
| `CLI` | 1 | 13 | 1 | 8% | — |

## What the differential test reaches

Runs where the old code fails, by program (its error side is compared only there):

| program | runs | old code fails |
|---|---|---|
| `calc` | 5 | 1 |

## Run log

Machine-readable: `.tak/runlog.json`.

| field | value |
|---|---|
| Lines of code (source → target) | <loc> |
| Cost | not known (CodeWiki not measured for 1 of its runs: no usage in their metadata.json) (2 of 2 agents not measured: their program's card reads no tokens) |
| Cost per model | — |
| Cost per phase | codewiki not measured, testfix not measured, tests not measured |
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
| Test pass rate | 2/2 (100.0%, round 1) |
| Translated tests checked by | each unit's map of source cases: 1 units, 5 tests; confirmed by the runner's list |
| Difftest | 5/5 matched, 0 flaky |
| Acceptance | — |
| Kept source test suites | — |
| Red flags | `unsafe` 0, `unwrap` 0 |
| Leftover stubs | `todo!(` 1; 1 units with advice in their code |
| Review of translated functions | — |

| phase | agent | model | effort | units ok | cost | agent hours |
|---|---|---|---|---|---|---|
| testfix | master-fixer | claude-opus-5-5 | high | 1/1 | not measured | 0.00 |
| tests | measure-master | claude-opus-5-5 | high | 1/1 | not measured | 0.00 |

First try of implementer units, by model and size (to check `models.small_leaf`):

| model | size | passed first try |
|---|---|---|
| claude-sonnet-5-5 | small (<= 6000 tokens) | 3/4 (75%) |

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

## Tests

### Test coverage by module

| module | translated | difftest | passed / total |
|---|---|---|---|
| `root` | 2/2 | 5/5 | 7/7 |

Pass rate over the 1 checked modules (of 1): 7/7 = 100.0%.

| round | pass rate | difftest matched | acceptance passed | kept suites passed |
|---|---|---|---|---|
| 0 | 50.00% | 4/5 | — | — |
| 1 | 100.00% | 5/5 | — | — |

## The fix loop

One agent owned the loop (tak/phases/common/master.py): it chose what to fix, measured when it chose, and said when it was done. It started from round 0 and the last round it measured is round 1; tak measured nothing after it, so code it changed after that round is newer than these numbers.

What it said: done

| part of the measure | round 0: passed / ran | round 1: passed / ran | |
|---|---|---|---|
| tests | 1 / 2 | 2 / 2 |  |
| difftest | 4 / 5 | 5 / 5 |  |

## Materials

Files in the source that are not code (README, docs, licence, images, ...).

drop: 1 (of 1 files).

| source | verdict | target | files | reason |
|---|---|---|---|---|
| `Makefile` | drop | — | 1 | test |

## Files on no book

`<ws>/target` holds 2 files that no unit of the plan owns and no measure, test or docs step lists. tak commits them with the code. Some are real (a file a unit wrote and did not list), some are what a command an agent ran there left behind. Look before you ship:

- `.fake_tests.json`
- `bin/tinycalc`


## Contracts

No unit's code breaks a contract of the run (forbidden patterns).

## Advice left in units' code

A fresh scan with the target profile's rules. A unit is done when its files build and its declared tests pass; this advice decides nothing, and a rule can be wrong (a marker in a string). The code-reviewer read it.

- 1 units with advice now: stub 1.
  - `Lexer`: [stub] calc/src/frontend/lexer.rs still contains stub marker 'todo!(' (1x)
- Markers in all target code (comments too): `todo!(` 1, `TODO` 0

## Notes

- [info] no third-party packages: dependency phase skipped
- [warn] 1 files agents left outside their scratch folders in tests were moved to .scratch/strays/tests_<t>/: map_t.tests_test_eval.c.json
- [info] the measure: every part in place
- [info] the fix loop ended at round 1: nothing fails
- [warn] report target:unheld: gone on with (2 file(s) of the target are on no book of tak's (no unit owns them; no measure, test or docs step lists them): `.fake_tests.json`, `bin/tinycalc`); they ship as they are; REPORT.md (Files on no book) lists them
