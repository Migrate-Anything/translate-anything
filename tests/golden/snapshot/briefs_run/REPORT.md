# Migration report — c → rust

- Source: `<source>`
- Target: `<ws>/target`
- Generated: <t>

## How far to trust this delivery

No warnings: every unit's answer passed its checks, and every measure ran.

How the code still in the old language reaches the new code (the boundary-designer's ways):

- the repo: `c-abi` for 1 caller; `none` for 1 caller; only the agents' own commands: the layer is not tested by a kept suite.

## Structure

- Source modules: 5 (4 leaves)
- Implementation/integration units: 6
- Implement step receipts (when that step ended): {'total': 6, 'ok': 6}

## Translated size per unit

Lines of code (no comments, no blank lines) of the source files each unit translates, and of the files it wrote, lowest share first. A unit far below the others may hold a sketch, not a translation.

| unit | source files | source lines | target lines | target / source | hollow or missing |
|---|---|---|---|---|---|
| `Lexer` | 2 | 37 | 2 | 5% | 0 |
| `Parser` | 2 | 53 | 4 | 8% | 0 |
| `CLI` | 1 | 13 | 1 | 8% | 0 |
| `Evaluator` | 1 | 19 | 3 | 16% | 3 |

## Program-wide decisions

ROOT's plan answers these once for the whole program (the questions come from the source language's profile); a reviewer read each against the spec and the source.

| decision | answer | review | changes |
|---|---|---|---|
| `text` | Input stays bytes everywhere: the lexer reads chars and never checks UTF-8. | not reviewed | 0 |
| `alloc` | The engine never calls the caller's allocator; Rust's Vec allocates everything. | not reviewed | 0 |
| `d3` | Decision 3 of the whole program: the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for… | not reviewed | 0 |
| `d4` | Decision 4 of the whole program: the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for… | not reviewed | 0 |
| `d5` | Decision 5 of the whole program: the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for… | not reviewed | 0 |
| `d6` | Decision 6 of the whole program: the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for… | not reviewed | 0 |
| `d7` | Decision 7 of the whole program: the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for… | not reviewed | 0 |
| `d8` | Decision 8 of the whole program: the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for it. the engine keeps one way for… | not reviewed | 0 |

## Review of translated functions

A reviewer read each source function next to its target code after the implement step, once, before the test loop (tak/testing/target/review.py). Hollow: the target item exists but does not do the work; missing: no target code does it. Nobody read the code again after the test loop: the counts are of the code as the reviewer read it.

| unit | functions | done | hollow | missing | not needed | not reviewed |
|---|---|---|---|---|---|---|
| `Evaluator` | 1 | 0 | 3 | 0 | 0 | — |
| `CLI` | 1 | 0 | 0 | 0 | 0 | 1 batch(es) |
| `Lexer` | 2 | 0 | 0 | 0 | 0 | 1 batch(es) |
| `Parser` | 4 | 0 | 0 | 0 | 0 | 1 batch(es) |

### Functions found hollow or missing, and layer items that do the work (3)

Each went to the test loop's agent as a note; one that names an input is also an acceptance case. "changed since": the unit's files are not as the reviewer read them (the test loop or a later step changed them).

- `src/eval.c::f0` (Evaluator, hollow, `calc/src/eval.rs::eval_node`): returns 0 for every node; the source computes the value of each operator returns 0 for every node; the source computes the value of each operator; a note only; changed since
- `src/eval.c::f1` (Evaluator, hollow, `calc/src/eval.rs::eval_node`): returns 0 for every node; the source computes the value of each operator returns 0 for every node; the source computes the value of each operator; a note only; changed since
- `src/eval.c::f2` (Evaluator, hollow, `calc/src/eval.rs::eval_node`): returns 0 for every node; the source computes the value of each operator returns 0 for every node; the source computes the value of each operator; a note only; changed since

## Run log

Machine-readable: `.tak/runlog.json`.

| field | value |
|---|---|
| Lines of code (source → target) | <loc> |
| Cost | not measured (no driver run log was read: `tak runlog ingest`) |
| Cost per model | — |
| Cost per phase | codewiki not measured |
| Wall time | <n> h total, <n> h in 0 driver runs (their waits on workflows in it) |
| Wall time per phase | <hours> |
| Time waiting on the model | not measured (no driver run log was read) |
| Input read from the cache | — |
| Models that answered | not measured (no driver run log was read) |
| Context compactions | not measured (no driver run log was read) |
| Tool calls | not measured (no driver run log was read) |
| API errors | none |
| Agent program | — |
| Interruptions | 0 |
| Human hours | 0.0 (0 entries) |
| Test pass rate | — |
| Difftest | — |
| Acceptance | — |
| Kept source test suites | — |
| Red flags | `unsafe` 0, `unwrap` 0 |
| Leftover stubs | `todo!(` 0; 0 units with advice in their code |
| Review of translated functions | 8 functions: 0 done, 3 hollow, 0 missing, 0 not needed, read once before the test loop; 1 units with findings, 3 batches not reviewed |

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

**Not checked** (no test case ran on their code; they count in no pass rate): `root`

| module |  | passed / total |
|---|---|
| `root` |  | 0/0 |

Pass rate over the 0 checked modules (of 1): —. The 1 modules not checked are left out of it.


## Bridge examples

- 0 of 1 rules have a runnable example; 1 are not checked.


## Contracts

No unit's code breaks a contract of the run (forbidden patterns).

## Advice left in units' code

A fresh scan with the target profile's rules. A unit is done when its files build and its declared tests pass; this advice decides nothing, and a rule can be wrong (a marker in a string). The code-reviewer read it.

- 0 units with advice now.
- Markers in all target code (comments too): `todo!(` 0, `TODO` 0

## Notes

