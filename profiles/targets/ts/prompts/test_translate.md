- One `test("<source name>", () => { ... })` per source test case, from `node:test` (`import { test, describe } from
  "node:test"`); the assert module as tsconfig allows: `import assert = require("node:assert/strict")` with
  `"module": "commonjs"` and no `esModuleInterop` (a default import is then error TS1259), `import assert from
  "node:assert/strict"` with ES modules or `esModuleInterop`; a source `describe`
  stays a `describe`; equality asserts → `assert.equal` / `assert.deepEqual` with the same expected values; a test that
  expects a throw → `assert.throws` with the same check of the error.
- Files: `test/<name>.test.ts` (only `*.test.ts` files run; helpers go in `test/` with another name). Import the code
  under test by a relative path (`../src/x`).
- Tests run compiled from `.tak-test/`: read data files by a path from the target root (`process.cwd()`), not
  `__dirname`; copy data files the source tests use into `test/` (fixtures).
- A std_only run has no `@types/node`: declare `node:test` and `node:assert/strict` (only what the tests use) in
  `test/node-test.d.ts` once, shared by every test file (the first translator writes it, the others add to it).
