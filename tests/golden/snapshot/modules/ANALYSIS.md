# Source analysis

Source: `<source>` — 9 files. Decisions: `<ws>/.tak/analyze/roles.json`, `<ws>/.tak/analyze/tests.json`.

## Check first: low-confidence choices

- none

## Roles

| role | files | meaning |
|---|---|---|
| `migrate` | 7 | code to move to the target language |
| `build` | 1 | build and tool scripts (rewritten for the target build or dropped, in the materials step) |
| `test` | 1 | test code, any language: see tests.json |

## Test suites

| suite | lang | drives | strategy | confidence | reason |
|---|---|---|---|---|---|
| `tests/` | c | api | translate | medium | unit tests of eval |

## Third-party libraries (the deps step decides how each is replaced)

| library | evidence | copy in the repo it replaces |
|---|---|---|
| (none) | | |

## Modules

| module | lines | files | parts | calls | called by | purpose / why |
|---|---|---|---|---|---|---|
| `core` | 122 | 6 | `src/core/eval.c`, `src/core/eval.h`, `src/core/lexer.c`, `src/core/lexer.h` ... | 0 | 1 | lexer, parser, evaluator [high: the library] |
| `cli` | 14 | 1 | `src/cli/` | 1 | 0 | the program [high: only calls the library] |

### Tests by module

Test files of the suites kept as they are, by the module they test; a module with none gets a fixed sample of the whole suite in its mixed build.

| module | kept-suite test files | tests to translate |
|---|---|---|
| `core` | 0 (indirect cases only) | 1 |
| `cli` | 0 (indirect cases only) | 0 |

Test files placed: 0 by a fact (a code file, the split round's choice), 1 by the test-placer agent.

### Split rounds

Deferred links carry 0 names in all (a round may defer at most 100; no limit for the whole repo: the rounds go out at once). Each is used through the old code until the final wire.

| round | groups | deferred links | names (types and macros) | share of the round's include lines |
|---|---|---|---|---|
| `root` | 2 | none | 0 (0) | 0.0% |

Order (called modules first): core → cli

Edges: 1, 0 of them deferred or of low confidence (listed first); 0 with no include line, only names reached through another module's file (the reason names it).

| caller | called | deferred | surface | confidence | reason |
|---|---|---|---|---|---|
| `cli` | `core` |  | eval_node, node_free, parse_expr, EVAL_DIV_ZERO, Node | high | 2 include/import lines from cli to core |

## Every entry (low confidence first)

| path | role | confidence | reason |
|---|---|---|---|
| `Makefile` | build | high | builds it |
| `src/` | migrate | high | the calculator |
| `tests/` | test | high | its tests |
