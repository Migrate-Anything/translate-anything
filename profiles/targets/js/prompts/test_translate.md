- One file `test/<name>.test.js` per source test file, with `node:test` (`test("<source case name>", ...)`, a
  source group → `describe`) and `node:assert/strict` (`assert.equal`, `assert.deepEqual`, `assert.throws`,
  `assert.rejects`). No Jest/Mocha/Vitest globals (`expect`, `beforeEach` come from node:test as `beforeEach`).
- Import the package as a caller does (by its path from the test file, in the package's module system); data files by
  a path from the target root or `__dirname`.
- Never call `process.exit` in a test, never print instead of checking.
