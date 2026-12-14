- The source's test library (tap, jest, mocha, vitest, ava) is not a dependency of the target: rewrite its calls with
  `node:test` + `node:assert/strict` (RULES.md › Tests). Keep the test names and every expected value.
